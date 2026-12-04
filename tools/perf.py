"""How fast the app is: page load, every tab, the Mashup tab and opening a saved mashup, timed in headless Chromium.

    .venv/bin/python tools/perf.py run [URL] [--n 5]          # time a server (default: the mirror's, http://localhost:8790/)
    .venv/bin/python tools/perf.py mirror LIBRARY DIR          # a copy to time against, without touching LIBRARY
    .venv/bin/python tools/perf.py serve DIR [--port 8790]     # a server on that copy (writes to LIBRARY are refused)

A run clicks around like you would (the Mashup tab, the most recent saved mashup), so it writes what the app writes:
impressions, the Mashup's renders, a draft. Point it at a mirror, not at the server you use. The mirror is the
database copied consistently (sqlite's backup, from a read-only connection) into DIR/_data, the small files under _data
copied, its folders rebuilt with links to the files in them (cached renders are read, new ones land in DIR), and the
library's other folders linked. `serve` runs the app on it inside a macOS sandbox that refuses every write under
LIBRARY (and your music, Found Sounds and Live folders), so a file reached through a link is still read-only; downloads
land in DIR/_out. Audio is muted; the medians of --n runs are printed.
"""
import argparse
import json
import os
import re
import shutil
import sqlite3
import statistics
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
QUIET_IGNORE = re.compile(r"api/dragpad|api/activity|api/ping")  # long polls and pollers: never "quiet"
SKIP_DATA = {"samples.sqlite-wal", "samples.sqlite-shm", "slot-jobs.lock", "slot-passes.lock"}
SKIP_DIRS = {"loop_backup", "recut_backup"}  # backups: nothing the app reads


# ---------------------------------------------------------------- the mirror

def _farm(src, dst):
    """dst/ mirrors src/: real folders, each file a link to the original."""
    dst.mkdir(parents=True, exist_ok=True)
    for e in os.scandir(src):
        d = dst / e.name
        if e.is_dir(follow_symlinks=False):
            _farm(Path(e.path), d)
        elif not d.exists() and not d.is_symlink():
            d.symlink_to(e.path)


def mirror(lib, dest):
    lib, dest = Path(lib).resolve(), Path(dest).resolve()
    data, ddata = lib / "_data", dest / "_data"
    if dest == lib or lib in dest.parents:
        sys.exit("the mirror goes outside the library")
    ddata.mkdir(parents=True, exist_ok=True)
    (dest / ".mirror_of").write_text(str(lib))
    for e in os.scandir(lib):  # the library's own folders and files: linked (read only, as the sandbox makes sure)
        d = dest / e.name
        if e.name != "_data" and not d.exists() and not d.is_symlink():
            d.symlink_to(e.path)
    t = time.time()
    for f in ("samples.sqlite", "samples.sqlite-wal", "samples.sqlite-shm"):
        (ddata / f).unlink(missing_ok=True)
    src = sqlite3.connect(f"file:{data / 'samples.sqlite'}?mode=ro", uri=True)
    out = sqlite3.connect(ddata / "samples.sqlite")
    src.backup(out)
    out.close(), src.close()
    print(f"database copied in {time.time() - t:.1f} s")
    for e in os.scandir(data):
        d = ddata / e.name
        if e.name in SKIP_DATA or e.name in SKIP_DIRS or e.name.startswith("samples."):
            continue
        if e.is_dir(follow_symlinks=False):
            _farm(Path(e.path), d)
        elif not e.name.endswith(".log"):  # (logs are read where they are: jobs.json names them)
            shutil.copy2(e.path, d)
    print(f"mirror of {lib} ready in {dest}")


def serve(dest, port):
    dest = Path(dest).resolve()
    lib = Path((dest / ".mirror_of").read_text().strip())
    scratch = dest / "_out"
    scratch.mkdir(exist_ok=True)
    sys.path.insert(0, str(ROOT))
    from digitalcrate import config as C  # (this machine's real folders: the mirror may read them, never write)
    deny = [lib, Path.home() / ".config/digitalcrate", ROOT / "digitalcrate.toml", Path.home() / "Music", C.LIB_ROOT,
            C.MUSIC_ROOT, C.FOUND_DIR, C.ABLETON_SAMPLES, C.MASHUPS_DIR]
    deny = [p for p in dict.fromkeys(deny) if not (dest == p.resolve() or p.resolve() in dest.parents)]  # (the mirror writes)
    prof = dest / "nowrite.sb"
    prof.write_text("(version 1)\n(allow default)\n" + "".join(
        f'(deny file-write* (subpath "{p.resolve() if p.exists() else p}"))\n' for p in deny))
    env = dict(os.environ, DIGITALCRATE_LIBRARY=str(dest), DIGITALCRATE_ABLETON_SAMPLES=str(scratch / "ableton"),
               DIGITALCRATE_MASHUPS=str(scratch / "mashups"), DIGITALCRATE_FOUND=str(scratch / "found"),
               DIGITALCRATE_MUSIC=str(C.MUSIC_ROOT), DIGITALCRATE_NO_SCOUT="1", DIGITALCRATE_NO_DIALOG="1")
    cmd = ["sandbox-exec", "-f", str(prof), sys.executable, "-m", "digitalcrate", "serve", "--port", str(port),
           "--no-browser"]
    print(f"serving the mirror at http://localhost:{port}/ (writes under {lib} refused)", flush=True)
    os.execvpe(cmd[0], cmd, env)


def _grow(dest):
    """A copy of the newest sample (new id and path) in a mirror's database."""
    f = Path(dest) / "_data" / "samples.sqlite"
    if not (Path(dest) / ".mirror_of").exists():
        sys.exit(f"{dest} isn't a mirror")
    con = sqlite3.connect(f, timeout=60)
    cols = [r[1] for r in con.execute("PRAGMA table_info(samples)")]
    r = dict(zip(cols, con.execute("SELECT * FROM samples ORDER BY rowid DESC LIMIT 1").fetchone()))
    k = int(time.time() * 1000)
    r.update(id=f"perf{k}", path=r["path"].rsplit(".", 1)[0] + f" perf{k}.wav")
    con.execute(f"INSERT INTO samples({','.join(cols)}) VALUES ({','.join('?' * len(cols))})", [r[c] for c in cols])
    con.commit()
    con.close()


# ---------------------------------------------------------------- the run

class Net:
    """Every request the page makes: its time, and whether the page is waiting on any."""

    def __init__(self, page):
        self.t0, self.open, self.done, self.last = {}, set(), [], time.perf_counter()
        page.on("request", self._start)
        # answered = done: a fetch whose body the page never reads (fire and forget) never "finishes"
        page.on("response", lambda r: self._end(r.request, r.ok))
        page.on("requestfailed", lambda r: self._end(r, False))

    def _start(self, r):
        self.t0[r] = time.perf_counter()
        if not QUIET_IGNORE.search(r.url):
            self.open.add(r)

    def _end(self, r, ok):
        t = time.perf_counter()
        self.open.discard(r)
        self.last = t
        if r in self.t0:
            self.done.append((r.method, _short(r.url), (t - self.t0.pop(r)) * 1000, ok))

    def quiet(self, page, gap=0.6, limit=60):
        """Wait until nothing has been asked for gap seconds -> seconds waited (to the last answer)."""
        t = time.perf_counter()
        while time.perf_counter() - t < limit:
            page.wait_for_timeout(100)
            if not self.open and time.perf_counter() - self.last >= gap:
                break
        else:
            print("  still waiting on:", sorted(_short(r.url) for r in self.open)[:6], file=sys.stderr)
        return max(self.last, t) - t

    def take(self):
        out, self.done = self.done, []
        return out


def _short(url):
    u = re.sub(r"^https?://[^/]+/", "", url)
    if u.startswith("api/") or u.startswith("studio/"):
        return re.sub(r"=[^&]*", "=", u)[:80]
    return "(audio)" if re.search(r"\.(wav|mp3|flac|aif+|m4a|ogg)(\?|$)", u, re.I) else "(file)"


LT = """window.__lt=[];new PerformanceObserver(l=>{for(const e of l.getEntries())window.__lt.push(e.duration)})
.observe({type:'longtask',buffered:true});"""


def _lt(page):
    v = page.evaluate("(()=>{const x=window.__lt||[];window.__lt=[];return x})()")
    return dict(lt_total=sum(v), lt_max=max(v, default=0))


def _paint(page):
    page.evaluate("new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(r)))")


def one_run(pw, url, tabs, tabs_only=None):
    b = pw.chromium.launch(args=["--mute-audio", "--autoplay-policy=no-user-gesture-required"])
    ctx = b.new_context(viewport={"width": 1600, "height": 1000})
    page = ctx.new_page()
    page.add_init_script(LT)
    net, res, reqs = Net(page), {}, {}
    t = time.perf_counter()
    page.goto(url, wait_until="load", timeout=180000)
    res["load event"] = time.perf_counter() - t
    nav = page.evaluate("JSON.stringify(performance.getEntriesByType('navigation')[0])")
    nav = json.loads(nav)
    res["html received"] = nav["responseEnd"] / 1000
    res["dom interactive"] = nav["domInteractive"] / 1000
    page.wait_for_function("typeof TASTE!=='undefined'&&TASTE.loaded", timeout=120000)
    res["taste ranked"] = time.perf_counter() - t
    page.wait_for_timeout(max(0, 10 - (time.perf_counter() - t)) * 1000)  # what the page asks for by itself (new samples at 8 s)
    net.quiet(page, gap=1.0)
    res["load settled"] = net.last - t
    res.update({f"load {k}": v / 1000 for k, v in _lt(page).items()})
    res["heap MB"] = page.evaluate("performance.memory?performance.memory.usedJSHeapSize/1e6:0")
    reqs["load"] = net.take()

    def tab(name, sel, ready=None):
        if not page.locator(sel).is_visible():
            return
        page.wait_for_timeout(300)
        net.take(), _lt(page)
        t = time.perf_counter()
        page.click(sel)
        if ready:
            page.wait_for_function(ready, timeout=120000)
            res[f"{name} ready"] = time.perf_counter() - t
        net.quiet(page)
        _paint(page)
        res[f"{name} settled"] = time.perf_counter() - t
        res[f"{name} long tasks"] = _lt(page)["lt_total"] / 1000
        reqs[name] = net.take()
        print(f"  {name}: {res[f'{name} settled']:.2f} s", file=sys.stderr, flush=True)

    for name, sel in tabs:
        tab(name, sel)
    tab("Mashup", "#tabM", "document.querySelector('#mxall')&&CRATE.MX.n!=null")
    names = page.evaluate("[...document.querySelectorAll('#mxload option')].map(o=>o.value).filter(Boolean)")
    if names:  # the most recent (the list is newest first)
        net.take(), _lt(page)
        t = time.perf_counter()
        page.select_option("#mxload", names[0])
        page.wait_for_function("n=>CRATE.MX.name===n", arg=names[0], timeout=120000)
        net.quiet(page, gap=1.0, limit=120)
        _paint(page)
        res["open saved mashup"] = time.perf_counter() - t
        res["open long tasks"] = _lt(page)["lt_total"] / 1000
        reqs["open saved"] = net.take()
        page.evaluate("CRATE.mxPlay&&CRATE.mxPlay(false)")
    for name, path in (("Processing", "activity"), ("Taste", "taste")):  # pages of their own (the tabs link there)
        if tabs_only and name not in tabs_only:
            continue
        net.take()
        t = time.perf_counter()
        page.goto(url.rstrip("/") + "/" + path, wait_until="load")
        net.quiet(page, gap=1.0)
        _paint(page)
        res[f"{name} page"] = time.perf_counter() - t
        reqs[name] = net.take()
    b.close()
    return res, reqs


def run(url, n, tabs_only=None, listen=False, grow=None):
    from playwright.sync_api import sync_playwright
    tabs = [("Samples", "#tabS"), ("Artists", "#tabA"), ("Kits", "#tabK"), ("Favorites", "#tabF"), ("Recent", "#tabR"),
            ("Crate", "#tabC"), ("Galaxy", "#tabG"), ("Scout", "#tabY")]
    if tabs_only:
        tabs = [t for t in tabs if t[0] in tabs_only]
    runs, reqs = [], {}
    with sync_playwright() as pw:
        for k in range(n):
            if grow:  # one more sample, as while a mining run or ingest adds them: the library's key changes
                _grow(grow)
            if listen:  # one more listen, as when you browse between reloads: the taste models' input changes
                import urllib.request
                fav = json.load(urllib.request.urlopen(url + "api/favs"))[k % 5]["path"]
                urllib.request.urlopen(urllib.request.Request(url + "api/event", method="POST", data=json.dumps(
                    dict(path=fav, type="listen", value=1.0)).encode()))
            r, q = one_run(pw, url, tabs, tabs_only)
            runs.append(r)
            for stage, got in q.items():
                for m, u, ms, ok in got:
                    reqs.setdefault((stage, m, u), [[] for _ in range(n)])[k].append(ms if ok else None)
            print(f"run {k + 1}/{n}: load {r['load event']:.2f} s, settled {r['load settled']:.2f} s", flush=True)
    load = os.getloadavg()
    print(f"\n{url} · {n} runs · load average {load[0]:.1f} {load[1]:.1f} {load[2]:.1f}\n")
    print(f"{'measure':34} {'median':>8} {'min':>8} {'max':>8}")
    for k in runs[0]:
        v = [r[k] for r in runs if k in r]
        unit = "" if k == "heap MB" else " s"
        print(f"{k:34} {statistics.median(v):8.2f} {min(v):8.2f} {max(v):8.2f}{unit}")
    print(f"\n{'stage':12} {'request':58} {'n/run':>5} {'median ms':>10} {'max ms':>8}")
    for (stage, m, u), per in sorted(reqs.items(), key=lambda kv: -statistics.median(
            [x for p in kv[1] for x in p if x is not None] or [0])):
        allv = [x for p in per for x in p if x is not None]
        failed = sum(x is None for p in per for x in p)
        if not allv or statistics.median(allv) < 40 and len(allv) < 3 * n:
            continue
        print(f"{stage:12} {(m + ' ' + u)[:58]:58} {statistics.median(len(p) for p in per):5.0f} "
              f"{statistics.median(allv):10.0f} {max(allv):8.0f}" + (f"  ({failed} failed)" if failed else ""))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("url", nargs="?", default="http://localhost:8790/")
    r.add_argument("--n", type=int, default=5)
    r.add_argument("--tabs", nargs="*", help="only these tabs (names as printed)")
    r.add_argument("--listen", action="store_true", help="log a listen before each run (writes: a mirror only)")
    r.add_argument("--grow", metavar="DIR", help="add a sample to this mirror's database before each run")
    m = sub.add_parser("mirror")
    m.add_argument("library"), m.add_argument("dir")
    s = sub.add_parser("serve")
    s.add_argument("dir"), s.add_argument("--port", type=int, default=8790)
    a = ap.parse_args()
    if a.cmd == "run":
        run(a.url.rstrip("/") + "/", a.n, a.tabs, a.listen, a.grow)
    elif a.cmd == "mirror":
        mirror(a.library, a.dir)
    else:
        serve(a.dir, a.port)


if __name__ == "__main__":
    main()
