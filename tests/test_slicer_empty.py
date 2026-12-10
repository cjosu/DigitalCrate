"""The Step Slicer's empty chops, in a real browser against a real server: three synthetic songs whose vocals and drums
have real silence in known steps of every bar (a phrase with a reverb tail and stem bleed; hits that die away), so
randomize, density, Shuffle its chops and the die never light a silent chop, and a step put on one by hand stays,
drawn hollow. No mining or models."""
import json
import os
import socket
import subprocess
import sys
import time
import urllib.request

import pytest

from conftest import set_dens, dens_val, set_run, run_val, add_track, set_sknum, sknum_val

pytestmark = pytest.mark.ui

# the steps of each bar (16ths at 120 bpm) where each song's vocals and drums sound; elsewhere: a tail, bleed, or nothing.
# Song 4 sings all through, a syllable a beat (an attack on steps 0, 4, 8 and 12), and its drums hit every 16th
VOX = {1: set(range(0, 8)), 2: set(range(4, 12)), 3: {0, 1} | set(range(8, 16)), 4: set(range(16))}
HITS = {1: {0, 4, 8, 12}, 2: {2, 6, 10, 14}, 3: set(range(1, 16, 2)), 4: set(range(16))}


@pytest.fixture(scope="module")
def empty_site(tmp_path_factory):
    root = tmp_path_factory.mktemp("slicerempty")
    (root / "music").mkdir()
    (root / "config.toml").write_text(f'music = "{root / "music"}"\nlibrary = "{root / "lib"}"\n')
    env = dict(os.environ, DIGITALCRATE_CONFIG=str(root / "config.toml"),
               DIGITALCRATE_LIBRARY=str(root / "lib"), DIGITALCRATE_MUSIC=str(root / "music"),
               DIGITALCRATE_NO_SCOUT="1", DIGITALCRATE_NO_DIALOG="1")
    setup = r'''
import json, numpy as np, soundfile as sf
from digitalcrate import config as C
from digitalcrate.db import connect
from digitalcrate.browser import write_browser
con = connect()
sr, dur, step = 44100, 48, 0.125
VOX = %r
HITS = %r
rng = np.random.default_rng(7)
t = np.arange(dur * sr) / sr
pos = t %% 2.0                                   # (a bar: 2 s, 16 steps of 125 ms)
for tid, hz in ((1, 220), (2, 247), (3, 262), (4, 294)):
    con.execute("INSERT INTO tracks(id,path,artist,title,duration,status) VALUES(?,?,?,?,48,'done')",
                (tid, f'synthetic{tid}.wav', f'Singer {tid}', f'Song {tid}'))
    d = C.DATA_DIR / f'stems/t{tid}'
    d.mkdir(parents=True)
    # a sung voice in its steps (faded 10 ms in after the first line, out 15 ms before the last), a reverb tail of
    # -22 dB dying over 40 ms after each phrase, and bleed 40 dB under the voice everywhere
    on = np.isin(np.floor(pos / step).astype(int), sorted(VOX[tid]))
    inst = hz * 2 ** (0.3 * np.sin(2 * np.pi * 5.5 * t) / 12)
    ph = 2 * np.pi * np.cumsum(inst) / sr
    voice = sum(np.sin(h * ph) / h for h in range(1, 7)) * 0.2
    core = np.roll(on, int(0.010 * sr)) & np.roll(on, -int(0.015 * sr))
    k = int(0.005 * sr)
    env = np.convolve(core.astype(np.float64), np.ones(k) / k, mode="same")
    tail = np.zeros_like(env)
    ends = np.flatnonzero(core[:-1] & ~core[1:])
    for e in ends:
        n = min(int(0.3 * sr), len(t) - e)
        tail[e:e + n] = np.maximum(tail[e:e + n], 10 ** (-22 / 20) * np.exp(-np.arange(n) / sr / 0.04))
    if tid == 4:   # (a syllable a beat: up from -10 dB in 5 ms, dying back to it)
        u = (t + 0.5 - 0.004) %% 0.5
        env, tail = 0.3 + 0.7 * np.minimum(u / 0.005, 1) * np.exp(-u / 0.12), 0 * t
    v = (voice * np.maximum(env, tail) + 0.001 * rng.standard_normal(len(t))).astype(np.float32)
    # drums: a hit 8 ms after the line of each of its steps, dying away over ~15 ms
    y = np.zeros(len(t))
    for bar in range(dur // 2):
        for s in HITS[tid]:
            a = int((bar * 2 + s * step + 0.008) * sr)
            n = int(0.1 * sr)
            u = np.arange(n) / sr
            y[a:a + n] += 0.5 * (0.6 * rng.standard_normal(n) * np.exp(-u / 0.006) + np.sin(2 * np.pi * 70 * u) * np.exp(-u / 0.015))
    y = y.astype(np.float32)
    b = (0.1 * np.sin(2 * np.pi * 55 * t)).astype(np.float32)
    sf.write(d / 'drums.flac', np.stack([y, y], axis=1), sr)
    sf.write(d / 'bass.flac', np.stack([b, b], axis=1), sr)
    sf.write(d / 'vocals.flac', np.stack([v, v], axis=1), sr)
    meta = dict(track=tid, artist=f'Singer {tid}', title=f'Song {tid}', bpm=120, pc=0, scale='major', camelot='8B',
                bars=list(range(0, 49, 2)), act={'drums': [1] * 24, 'bass': [1] * 24, 'vocals': [1] * 24},
                chroma=[[1] + [0] * 11] * 24, stems=['drums', 'bass', 'vocals'],
                level={'drums': -12, 'bass': -12, 'vocals': -12}, separated=False)
    (d / 'meta.json').write_text(json.dumps(meta))
    np.save(d / 'emb.npy', np.zeros((4, 512), np.float16))
con.commit()
write_browser({'rows': []}, [], [], [])
''' % ({k: sorted(v) for k, v in VOX.items()}, {k: sorted(v) for k, v in HITS.items()})
    subprocess.run([sys.executable, "-c", setup], env=env, check=True, capture_output=True, text=True)
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    log = (root / "server.log").open("w")
    server = subprocess.Popen([sys.executable, "-m", "digitalcrate", "serve", "--port", str(port), "--no-browser"],
                              env=env, stdout=log, stderr=subprocess.STDOUT)
    base = f"http://127.0.0.1:{port}/"
    try:
        for _ in range(100):
            try:
                urllib.request.urlopen(base + "api/ping", timeout=1).close()
                break
            except OSError:
                time.sleep(.1)
        else:
            pytest.fail((root / "server.log").read_text())
        yield base
    finally:
        server.terminate()
        server.wait(timeout=10)
        log.close()


@pytest.fixture
def page(empty_site):
    from playwright.sync_api import sync_playwright
    with sync_playwright() as pw:
        browser = pw.chromium.launch(args=["--autoplay-policy=no-user-gesture-required"])
        page = browser.new_page(viewport={"width": 1440, "height": 1000})
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto(empty_site)
        page.click("#tabM")
        page.wait_for_selector("#mxadd")
        yield page
        browser.close()
        assert not errors, errors


SKIP_ID = "Object.keys(CRATE.MX.slots).find(k=>CRATE.MX.roles[k]==='skip')"
MELODY = [{"n": 0}, {"n": 0}, {"n": 4}, {"n": 4}, None, {"n": -3}, {"n": -3}, None,
          {"n": 2}, {"n": 2}, None, None, {"n": 0}, {"n": 0}, None, None]


def js(v):
    """v as the page's JSON.stringify writes it."""
    return json.dumps(v, separators=(",", ":"))


def loaded(sid, frm):
    return (f"(()=>{{const p=CRATE.MX.slots['{sid}'];return p&&p.from==='{frm}'&&p.loops.length===4&&"
            f"p.loops.every(l=>l._buf&&String(l._bk).startsWith('{frm}|'))&&!p._loading}})()")   # (rendered as that stem: the old layers stay a moment)


def add_slicer(page, frm):
    add_track(page, "skip")
    page.wait_for_function(f"(()=>{{const id={SKIP_ID};const p=id&&CRATE.MX.slots[id];"
                           "return p&&p.loops&&p.loops.length===4&&p.loops.every(l=>l._buf)&&!p._loading})()", timeout=60000)
    sid = page.evaluate(SKIP_ID)
    if frm != "drums":
        page.select_option(f'[data-skfrom="{sid}"]', frm)
        page.wait_for_function(loaded(sid, frm), timeout=90000)
    if page.evaluate("CRATE.MX.on"):
        page.click("#mxplay")   # (adding a slot starts the mashup; these tests want it quiet)
    page.wait_for_function("!CRATE.MX.on")
    time.sleep(0.7)   # (saves within 600 ms of each other are one undo step)
    return sid


def song(page, sid, j):
    return int(page.evaluate(f"CRATE.MX.slots['{sid}'].loops[{j}].track"))


def empties(page, sid):
    return page.evaluate(f"CRATE.MX.slots['{sid}'].loops.map((l,j)=>CRATE.skEmpty('{sid}',j))")


def lit(page, sid):
    """[(step, layer, the chop it plays)] of every lit step."""
    return page.evaluate(f"""(()=>{{const p=CRATE.MX.slots['{sid}'];return p.seq.map((j,s)=>j>=0?[s,j,p.loops[j].order?p.loops[j].order[s]:s]:null).filter(Boolean)}})()""")


def silent(page, sid):
    em = empties(page, sid)
    return [(s, j) for s, j, c in lit(page, sid) if c < 0 or em[j][c]]


def sounding(page, sid):
    em = empties(page, sid)
    return [(s, j) for s, j, c in lit(page, sid) if c >= 0 and not em[j][c]]


def coverage(page, sid):
    """The steps where at least one layer sounds (its own chop there)."""
    em = empties(page, sid)
    return {s for s in range(16) if any(not e[s] for e in em)}


def settle(page, sid, frm):
    page.wait_for_function(loaded(sid, frm), timeout=90000)
    time.sleep(0.3)


@pytest.mark.parametrize("frm,truth", [("drums", HITS)])   # (vocals: the Vocal Chopper's, tests/test_vocal_chopper.py)
def test_the_empty_chops_are_where_each_layer_is_silent(page, frm, truth):
    """Gaps, the reverb tail after a phrase and the bleed under it are empty; the sung steps and the hits sound."""
    sid = add_slicer(page, frm)
    em = empties(page, sid)
    for j in range(4):
        want = truth[song(page, sid, j)]
        assert {c for c in range(16) if not em[j][c]} == want, (frm, j, song(page, sid, j), em[j])
    # the server's twin (mix/slicer_live.empty_map, the Live export's) finds the same on the same render
    import io
    import soundfile as sf
    from digitalcrate.mix.slicer_live import empty_map
    base = page.url.split("#")[0].rsplit("/", 1)[0] + "/"
    for j in range(4):
        rq = page.evaluate(f"CRATE.MX.slots['{sid}'].loops[{j}]._rq")
        r = json.loads(urllib.request.urlopen(urllib.request.Request(base + "api/stems/render", json.dumps(rq).encode(), {"Content-Type": "application/json"})).read())
        y, _ = sf.read(io.BytesIO(urllib.request.urlopen(base + r["url"]).read()), dtype="float32", always_2d=True)
        py = empty_map(y.T, 16, frm)
        assert py == em[j], (frm, j, py, em[j])


@pytest.mark.parametrize("frm", ["drums"])
def test_randomize_never_lights_an_empty_chop_and_density_counts_what_sounds(page, frm):
    sid = add_slicer(page, frm)
    if frm == "vocals":
        page.evaluate(f"CRATE.skTune.set('{sid}', {json.dumps(MELODY)})")
    mel = page.evaluate(f"JSON.stringify(CRATE.MX.slots['{sid}'].pitch||null)")
    cov = coverage(page, sid)
    for dens, target in (("0.5", 8), ("1", 16), ("0.25", 4)):
        set_dens(page, sid, dens)
        page.wait_for_function(f"CRATE.MX.slots['{sid}'].density==={dens}")
        for _ in range(12):
            page.click(f'[data-skrand="{sid}"]')
            assert silent(page, sid) == [], (dens, page.evaluate(f"CRATE.MX.slots['{sid}'].seq"))
            assert len(sounding(page, sid)) == min(target, len(cov)), (dens, len(cov))   # (as much as sounds, when it can't reach the target)
    assert page.locator(f'[data-sklane="{sid}"] .mxskc.mt').count() == 0
    assert page.evaluate(f"JSON.stringify(CRATE.MX.slots['{sid}'].pitch||null)") == mel             # the melody stays


def test_shuffle_draws_only_the_sounding_chops(page):
    sid = add_slicer(page, "drums")
    page.evaluate(f"(()=>{{const p=CRATE.MX.slots['{sid}'];p.seq=Array(16).fill(0);CRATE.mxSave()}})()")   # (layer 0 on every step)
    snd = [c for c, e in enumerate(empties(page, sid)[0]) if not e]
    page.click(f'[data-skmenu="{sid}:0"]')
    page.click(f'[data-skshuf="{sid}:0"]')
    page.wait_for_function(f"!!CRATE.MX.slots['{sid}'].loops[0].order")
    o = page.evaluate(f"CRATE.MX.slots['{sid}'].loops[0].order")
    assert set(o) <= set(snd)                                                          # every place plays a chop that sounds
    assert sorted(o[:len(snd)]) == sorted(snd)                                         # each once while there are enough...
    assert all(o.count(c) <= -(-16 // len(snd)) for c in snd)                          # ...then again, evenly
    assert silent(page, sid) == []


def test_a_deal_moves_steps_off_empty_chops_in_its_own_undo_step(page):
    sid = add_slicer(page, "drums")
    page.evaluate(f"CRATE.skTune.set('{sid}', {json.dumps(MELODY)})")
    set_dens(page, sid, "1")
    page.wait_for_function(f"CRATE.MX.slots['{sid}'].density===1")
    time.sleep(0.7)
    for k in range(16):                                                                 # layer 0 on every step, by hand
        if page.evaluate(f"CRATE.MX.slots['{sid}'].seq[{k}]") != 0:
            page.locator(f'[data-skcell="{sid}:0:{k}"]').click()
    assert page.evaluate(f"CRATE.MX.slots['{sid}'].seq") == [0] * 16
    assert len(silent(page, sid)) == 16 - len(HITS[song(page, sid, 0)])                 # (his: they stay, hollow)
    time.sleep(0.7)
    before = page.evaluate(f"CRATE.MX.slots['{sid}'].loops.map(l=>[l.track,l.bar0])")
    mel = page.evaluate(f"JSON.stringify(CRATE.MX.slots['{sid}'].pitch)")
    undos = page.evaluate("CRATE.MX.hpos['%s']" % sid)
    page.evaluate(f"window.__p=CRATE.MX.slots['{sid}']")
    page.click(f'[data-mxroll="{sid}"]')                                                # the track's die
    page.wait_for_function(f"(()=>{{const p=CRATE.MX.slots['{sid}'];return p&&p!==window.__p&&p.loops.length===4&&p.loops.every(l=>l._buf&&!l._deal)&&!p._loading}})()", timeout=90000)
    time.sleep(0.5)
    after = page.evaluate(f"CRATE.MX.slots['{sid}'].loops.map(l=>[l.track,l.bar0])")
    s1 = page.evaluate(f"CRATE.MX.slots['{sid}'].seq")
    assert silent(page, sid) == []                                                      # every lit step sounds
    assert len(sounding(page, sid)) == len(coverage(page, sid))                         # (density 1: all that can sound does)
    assert page.evaluate(f"JSON.stringify(CRATE.MX.slots['{sid}'].pitch)") == mel       # the melody stays
    assert page.evaluate("CRATE.MX.hpos['%s']" % sid) == undos + 1                      # one ↶ step
    saved = json.loads(page.evaluate("localStorage.getItem('dcStems')"))["slots"][sid]
    assert saved["seq"] == s1
    page.keyboard.press("Meta+z")                                                       # one ⌘Z: the deal and its repair go together
    page.wait_for_function(f"(()=>{{const p=CRATE.MX.slots['{sid}'];return p&&JSON.stringify(p.loops.map(l=>[l.track,l.bar0]))==={json.dumps(js(before))}}})()", timeout=60000)
    settle(page, sid, "drums")
    assert page.evaluate(f"CRATE.MX.slots['{sid}'].seq") == [0] * 16
    page.keyboard.press("Meta+Shift+z")
    page.wait_for_function(f"(()=>{{const p=CRATE.MX.slots['{sid}'];return p&&JSON.stringify(p.loops.map(l=>[l.track,l.bar0]))==={json.dumps(js(after))}}})()", timeout=60000)
    settle(page, sid, "drums")
    assert page.evaluate(f"CRATE.MX.slots['{sid}'].seq") == s1
    page.click(f'[data-mxhist="{sid}:-1"]')                                             # ↶: back past the deal, as it was
    page.wait_for_function(f"(()=>{{const p=CRATE.MX.slots['{sid}'];return p&&JSON.stringify(p.loops.map(l=>[l.track,l.bar0]))==={json.dumps(js(before))}}})()", timeout=60000)
    settle(page, sid, "drums")
    assert page.evaluate(f"CRATE.MX.slots['{sid}'].seq") == [0] * 16


def test_a_row_die_repairs_its_own_steps_and_leaves_the_other_layers_chops(page):
    sid = add_slicer(page, "drums")
    page.evaluate(f"(()=>{{const p=CRATE.MX.slots['{sid}'];p.seq=[0,0,0,0,0,0,0,0,1,1,1,1,1,1,1,1];CRATE.mxSave()}})()")
    page.click(f'[data-skmenu="{sid}:1"]')
    page.click(f'[data-skshuf="{sid}:1"]')                                              # layer 1 re-cut
    page.wait_for_function(f"!!CRATE.MX.slots['{sid}'].loops[1].order")
    o1 = page.evaluate(f"CRATE.MX.slots['{sid}'].loops[1].order")
    others = page.evaluate(f"CRATE.MX.slots['{sid}'].seq.map((j,s)=>j>0?[s,j]:null).filter(Boolean)")
    time.sleep(0.7)
    was = page.evaluate(f"[CRATE.MX.slots['{sid}'].loops[0].track,CRATE.MX.slots['{sid}'].loops[0].bar0]")
    for _ in range(6):                                                                  # (until it deals another place)
        page.evaluate(f"window.__l=CRATE.MX.slots['{sid}'].loops[0]")
        page.click(f'[data-skdie="{sid}:0"]')
        page.wait_for_function(f"(()=>{{const p=CRATE.MX.slots['{sid}'];return p.loops[0]!==window.__l&&p.loops.every(l=>l._buf&&!l._deal)&&!p._loading}})()", timeout=60000)
        if page.evaluate(f"[CRATE.MX.slots['{sid}'].loops[0].track,CRATE.MX.slots['{sid}'].loops[0].bar0]") != was:
            break
    assert all(j != 0 for _, j in silent(page, sid))                                     # row 0's steps sound
    assert page.evaluate(f"CRATE.MX.slots['{sid}'].loops[1].order") == o1                 # layer 1's chops as they were
    s = page.evaluate(f"CRATE.MX.slots['{sid}'].seq")
    assert all(s[k] == j for k, j in others)                                              # and its steps


@pytest.mark.parametrize("frm", ["drums"])
def test_a_step_put_on_an_empty_chop_by_hand_stays_and_is_drawn_hollow(page, frm):
    sid = add_slicer(page, frm)
    if frm == "vocals":
        page.evaluate(f"CRATE.skTune.set('{sid}', {json.dumps(MELODY)})")
    mel = page.evaluate(f"JSON.stringify(CRATE.MX.slots['{sid}'].pitch||null)")
    em = empties(page, sid)
    s0 = page.evaluate(f"CRATE.MX.slots['{sid}'].seq")
    j, k = next((j, k) for j in range(4) for k in range(16) if em[j][k] and s0[k] != j)
    c = page.locator(f'[data-skcell="{sid}:{j}:{k}"]')
    c.click()
    page.wait_for_function(f"CRATE.MX.slots['{sid}'].seq[{k}]==={j}")
    page.keyboard.press("Escape")                                                       # (the selection off, to see it as it is)
    c = page.locator(f'[data-skcell="{sid}:{j}:{k}"]')
    assert "mt" in c.get_attribute("class").split() and "on" in c.get_attribute("class").split()
    assert "nothing sounds here" in c.get_attribute("title")
    assert page.evaluate(f"getComputedStyle(document.querySelector('[data-skcell=\"{sid}:{j}:{k}\"]')).backgroundColor") in ("rgba(0, 0, 0, 0)", "transparent")
    snd = sounding(page, sid)
    if snd:
        sk, sj = snd[0]
        lc = page.locator(f'[data-skcell="{sid}:{sj}:{sk}"]')
        assert "mt" not in lc.get_attribute("class").split() and "nothing sounds here" not in lc.get_attribute("title")
    assert page.locator(f'[data-sklane="{sid}"] .mxskc.mt').count() == len(silent(page, sid))
    time.sleep(0.7)
    set_dens(page, sid, "0.5")                                    # density leaves it where it is
    page.wait_for_function(f"CRATE.MX.slots['{sid}'].density===0.5")
    assert page.evaluate(f"CRATE.MX.slots['{sid}'].seq[{k}]") == j
    assert page.evaluate(f"JSON.stringify(CRATE.MX.slots['{sid}'].pitch||null)") == mel


def test_a_slicer_saved_before_the_check_is_repaired_once_on_load_and_a_hand_placed_step_then_stays(page, empty_site):
    sid = add_slicer(page, "drums")
    page.evaluate(f"CRATE.skTune.set('{sid}', {json.dumps(MELODY)})")
    time.sleep(0.7)
    em = empties(page, sid)
    J = max(range(4), key=lambda j: sum(em[j]))                                         # (the layer with the most silence)
    for k in range(16):                                                                 # that layer on every step, by hand
        if page.evaluate(f"CRATE.MX.slots['{sid}'].seq[{k}]") != J:
            page.locator(f'[data-skcell="{sid}:{J}:{k}"]').click()
    assert silent(page, sid)                                                            # (some of them on silent chops)
    mel = page.evaluate(f"JSON.stringify(CRATE.MX.slots['{sid}'].pitch)")
    page.evaluate(f"(()=>{{delete CRATE.MX.slots['{sid}'].ck;CRATE.mxSave()}})()")      # as a mix saved before the check
    assert "ck" not in json.loads(page.evaluate("localStorage.getItem('dcStems')"))["slots"][sid]
    page.reload()
    page.click("#tabM")
    page.wait_for_function(f"(()=>{{const p=CRATE.MX.slots['{sid}'];return p&&p.ck===1&&p.loops.every(l=>l._buf)&&!p._loading}})()", timeout=90000)
    time.sleep(0.3)
    assert silent(page, sid) == []                                                      # repaired once, on load
    assert page.evaluate(f"JSON.stringify(CRATE.MX.slots['{sid}'].pitch)") == mel
    assert json.loads(page.evaluate("localStorage.getItem('dcStems')"))["slots"][sid]["ck"] == 1
    em = empties(page, sid)
    s0 = page.evaluate(f"CRATE.MX.slots['{sid}'].seq")
    j, k = next((j, k) for j in range(4) for k in range(16) if em[j][k] and s0[k] != j)
    page.locator(f'[data-skcell="{sid}:{j}:{k}"]').click()                              # one put there by hand now...
    page.wait_for_function(f"CRATE.MX.slots['{sid}'].seq[{k}]==={j}")
    time.sleep(0.7)
    page.reload()
    page.click("#tabM")
    page.wait_for_function(f"(()=>{{const p=CRATE.MX.slots['{sid}'];return p&&p.loops.every(l=>l._buf)&&!p._loading}})()", timeout=90000)
    time.sleep(0.5)
    assert page.evaluate(f"CRATE.MX.slots['{sid}'].seq[{k}]") == j                     # ...stays through a reload, hollow
    assert "mt" in page.locator(f'[data-skcell="{sid}:{j}:{k}"]').get_attribute("class").split()


# ---------------------------------------------------------------- randomize: a seeded motif, nested density, phrases
def run_starts(seq):
    return [s for s, j in enumerate(seq) if j >= 0 and (s == 0 or seq[s - 1] != j)]


def test_randomize_is_seeded_and_its_density_nests(page):
    sid = add_slicer(page, "drums")
    P = f"CRATE.MX.slots['{sid}']"
    assert page.evaluate(f"JSON.stringify(CRATE.skGen('{sid}',123))") == page.evaluate(f"JSON.stringify(CRATE.skGen('{sid}',123))")
    assert len({page.evaluate(f"JSON.stringify(CRATE.skGen('{sid}',{k}))") for k in range(1, 9)}) > 1    # (another seed, another pattern)
    set_dens(page, sid, "1")
    page.wait_for_function(f"{P}.density===1")
    time.sleep(0.7)
    page.click(f'[data-skrand="{sid}"]')
    seed, full = page.evaluate(f"{P}.rseed"), page.evaluate(f"{P}.seq")
    assert seed > 0 and page.evaluate(f"JSON.stringify(CRATE.skGen('{sid}',{seed}))") == json.dumps(full, separators=(",", ":"))
    seen = {}
    for d in ("0.75", "0.5", "0.25", "0.5", "0.75", "1"):                                   # down, then back up
        set_dens(page, sid, d)
        page.wait_for_function(f"{P}.density==={d}")
        s = page.evaluate(f"{P}.seq")
        assert silent(page, sid) == []
        assert all(j < 0 or j == full[k] for k, j in enumerate(s))                         # (always a part of the full pattern)
        if d in seen:
            assert s == seen[d], d                                                          # the same pattern back
        seen[d] = s
    lit = lambda s: {k for k, j in enumerate(s) if j >= 0}
    assert lit(seen["0.25"]) <= lit(seen["0.5"]) <= lit(seen["0.75"]) <= lit(full)          # nested
    assert seen["1"] == full
    time.sleep(0.7)
    page.click(f'[data-skrand="{sid}"]')                                                    # another press: another seed
    assert page.evaluate(f"{P}.rseed") != seed
    other = page.evaluate(f"{P}.seq")
    page.keyboard.press("Meta+z")                                                           # undo: the press before, its seed too
    page.wait_for_function(f"JSON.stringify({P}.seq)==={json.dumps(json.dumps(full, separators=(',', ':')))}", timeout=30000)
    assert page.evaluate(f"{P}.rseed") == seed
    page.keyboard.press("Meta+Shift+z")
    page.wait_for_function(f"JSON.stringify({P}.seq)==={json.dumps(json.dumps(other, separators=(',', ':')))}", timeout=30000)


def test_randomize_repeats_a_motif_over_the_bars_and_ends_in_a_fill(page):
    sid = add_slicer(page, "drums")
    P = f"CRATE.MX.slots['{sid}']"
    set_sknum(page, "sklen", sid, 4)
    page.wait_for_function(f"(()=>{{const p={P};return p.n===4&&p.loops.every(l=>l._buf&&l._bn===4)&&!p._loading}})()", timeout=90000)
    set_dens(page, sid, "1")
    page.wait_for_function(f"{P}.density===1")
    for _ in range(6):
        page.click(f'[data-skrand="{sid}"]')
        s = page.evaluate(f"{P}.seq")
        bars = [s[b * 16:(b + 1) * 16] for b in range(4)]
        assert bars[0] == bars[2], bars                                                     # A ... A
        assert sum(a != b for a, b in zip(bars[0], bars[1])) <= 6, bars                     # A': two runs on other layers at most
        assert silent(page, sid) == []


def streaks(seq):
    """The lengths of the runs of one layer (rests break them)."""
    out, k = [], 0
    for i, j in enumerate(seq):
        if j < 0:
            k = 0
            continue
        k = k + 1 if i and seq[i - 1] == j else 1
        if i == len(seq) - 1 or seq[i + 1] != j:
            out.append(k)
    return out


def test_with_two_layers_and_runs_of_one_the_sound_mostly_changes_but_not_always(page):
    """Colin: no strict alternation between two samples, and "a slight probabilistic preference for changing the sound"
    so no clusters of six of one sample."""
    sid = add_slicer(page, "drums")
    P = f"CRATE.MX.slots['{sid}']"
    set_sknum(page, "skcount", sid, 2)
    page.wait_for_function(f"{P}.loops.length===2")
    page.evaluate(f"""(()=>{{const p={P};p.loops=[4,10].map(b=>({{track:4,bar0:b,n:1,k:1,semis:0,artist:'Singer 4',title:'Song 4'}}));CRATE.mxSave();CRATE.mxSync()}})()""")
    page.wait_for_function(f"(()=>{{const p={P};return p.loops.length===2&&p.loops.every(l=>l.track===4&&l._buf&&l._bn===1)&&!p._loading}})()", timeout=60000)
    assert all(not e for em in empties(page, sid) for e in em)                          # (both sound on every step)
    for i in (0, 1):
        set_run(page, sid, i, 1)
    page.wait_for_function(f"{P}.run[0]===1&&{P}.run[1]===1")
    set_dens(page, sid, "1")
    page.wait_for_function(f"{P}.density===1")
    seqs = page.evaluate(f"Array.from({{length:400}},(_,k)=>CRATE.skGen('{sid}',k+1))")
    same = sum(s[i] == s[i - 1] for s in seqs for i in range(1, 16))
    pairs = 15 * len(seqs)
    st = [k for s in seqs for k in streaks(s)]
    long_ = sum(k >= 6 for k in st)
    print(f"P(same) {same / pairs:.3f}, streaks >= 6: {long_}/{len(st)} = {long_ / len(st):.4f}")
    assert 0.15 <= same / pairs <= 0.45                                                 # not an alternation, not a coin toss
    assert long_ / len(st) < 0.02                                                       # long clusters rare


def test_while_it_plays_the_cell_sounding_now_is_lit_and_its_row_shows_where_in_the_song_its_chop_comes_from(page):
    sid = add_slicer(page, "drums")
    P = f"CRATE.MX.slots['{sid}']"
    page.evaluate(f"(()=>{{const p={P};p.seq=Array(16).fill(0);CRATE.mxSave()}})()")
    page.click(f'[data-skmenu="{sid}:0"]')
    page.click(f'[data-skshuf="{sid}:0"]')                                              # (moved chops: the source is not the step)
    page.wait_for_function(f"!!{P}.loops[0].order")
    order = page.evaluate(f"{P}.loops[0].order")
    assert any(c != k for k, c in enumerate(order))
    page.click("#mxplay")
    page.wait_for_function("CRATE.MX.on")
    seen = set()
    for _ in range(40):
        r = page.evaluate(f"""(()=>{{const ln=document.querySelector('[data-sklane="{sid}"]'),now=[...ln.querySelectorAll('.mxskc.now')].map(e=>e.dataset.skcell),
          hs=[...ln.querySelectorAll('.skrh')].filter(e=>e.style.display!=='none').map(e=>[e.dataset.skrh,+e.dataset.chop,+e.style.getPropertyValue('--x')]);return {{now,hs}}}})()""")
        time.sleep(0.04)
        if not r["now"]:
            continue
        assert len(r["now"]) == 1 and len(r["hs"]) == 1, r                                 # one cell, one marker
        _, j, k = r["now"][0].split(":")
        h, c, x = r["hs"][0]
        assert j == "0" and h == f"{sid}:0"                                                 # in the row that sounds
        if c != order[int(k)]:                                                              # (a frame between the two reads: the next step's)
            assert c == order[(int(k) + 1) % 16], (r, order)
            continue
        assert c / 16 - 1e-3 <= x <= (c + 1) / 16 + 1e-3, (r, order)                        # at its source chop, moving through it
        seen.add(int(k))
    assert len(seen) >= 4, seen
    page.click("#mxplay")
    page.wait_for_function("!CRATE.MX.on")
