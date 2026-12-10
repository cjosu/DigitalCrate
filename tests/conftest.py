"""Every test runs on throwaway folders: the paths below are set before anything imports digitalcrate (config.py
reads them once), and a guard fails any test that opens, lists or writes the real library, music or Live folders."""
import atexit
import os
import shutil
import sys
import tempfile
import tomllib
from pathlib import Path

_SCRATCH = Path(tempfile.mkdtemp(prefix="digitalcrate-tests-"))
_REAL = {Path("/Volumes/X9"), Path("~/Music").expanduser(), Path("~/.config/digitalcrate").expanduser(),
         Path("~/SampleLibrary").expanduser()}
for _f in (Path(os.environ.get("DIGITALCRATE_CONFIG", Path(__file__).resolve().parent.parent / "digitalcrate.toml")),
           Path("~/.config/digitalcrate/digitalcrate.toml").expanduser()):  # wherever this machine's config points
    try:
        _cfg = tomllib.loads(_f.read_text())
    except (OSError, ValueError):
        continue
    _REAL |= {Path(str(_cfg[k])).expanduser() for k in ("music", "library", "found_sounds", "ableton_samples", "mashups")
              if _cfg.get(k)}
for _k in ("LIBRARY", "MUSIC", "FOUND", "ABLETON_SAMPLES", "MASHUPS"):
    os.environ[f"DIGITALCRATE_{_k}"] = str(_SCRATCH / _k.lower())
(_SCRATCH / "digitalcrate.toml").write_text("")
os.environ["DIGITALCRATE_CONFIG"] = str(_SCRATCH / "digitalcrate.toml")  # exists, so ~/.config's is never read either
os.environ.setdefault("DIGITALCRATE_NO_SCOUT", "1")
os.environ.setdefault("DIGITALCRATE_NO_VCLEAN", "1")  # (a song a test deals is never run through the vocal models)
os.environ.setdefault("DIGITALCRATE_NO_DIALOG", "1")
os.environ.setdefault("DIGITALCRATE_NO_MEMWAIT", "1")  # (subprocess jobs never sit waiting for memory)
_REAL = tuple(sorted({str(p) for p in _REAL} | {os.path.realpath(p) for p in _REAL}))
_HITS = []
_EVENTS = {"open", "sqlite3.connect", "os.mkdir", "os.rename", "os.remove", "os.rmdir", "os.listdir", "os.scandir",
           "shutil.rmtree", "shutil.move", "shutil.copyfile", "os.truncate", "os.symlink", "os.link", "os.utime",
           "os.chmod", "glob.glob"}


def _real(p):
    if isinstance(p, int) or p is None:
        return False
    try:
        s = os.path.abspath(os.fsdecode(p))
    except (TypeError, ValueError):
        return False
    return any(s == r or s.startswith(r + os.sep) for r in _REAL)


def _guard(ev, args):
    if ev in _EVENTS and any(_real(a) for a in args[:2] if isinstance(a, (str, bytes, os.PathLike))):
        _HITS.append(f"{ev} {args[0]}")
        raise PermissionError(f"tests: no real library ({ev} {args[0]})")


atexit.register(shutil.rmtree, _SCRATCH, ignore_errors=True)
sys.addaudithook(_guard)  # (an audit hook can't be removed: it stays for the whole run, subprocesses get the paths above)

import numpy as np
import pytest

try:   # (a libsamplerate built for another architecture: librosa imports it lazily, and the first test to start
    import samplerate  # noqa: F401  Playwright after one that used librosa would fail there; it is optional to librosa)
except OSError:
    sys.modules["samplerate"] = None

SR = 44100


def pytest_addoption(parser):
    parser.addoption("--slow", action="store_true", help="also run the end-to-end pipeline test (loads models)")
    parser.addoption("--ui", action="store_true", help="also run the browser tests (Playwright; builds a throwaway library)")


def pytest_collection_modifyitems(config, items):
    for opt, mark in (("--slow", "slow"), ("--ui", "ui")):
        if config.getoption(opt):
            continue
        skip = pytest.mark.skip(reason=f"run with {opt}")
        for it in items:
            if mark in it.keywords:
                it.add_marker(skip)


def pytest_configure(config):
    config.addinivalue_line("markers", "slow: end-to-end test that loads the separation and CLAP models")
    config.addinivalue_line("markers", "ui: browser test (Playwright) on a throwaway library")


def add_track(page, role="drums"):
    """The mixer's ＋ (under the tracks) as a hand does it: the button opens the kinds of track; a click on one adds it."""
    page.click("#mxadd")
    page.click(f'#mxaddmodal [data-mxaddpick="{role}"]')


def tone(freqs, secs=4.0, sr=SR):
    """A soft stereo chord: sum of sines with a gentle attack and release."""
    t = np.arange(int(secs * sr)) / sr
    y = sum(np.sin(2 * np.pi * f * t) for f in np.atleast_1d(freqs)) / len(np.atleast_1d(freqs))
    env = np.minimum(1, t / 0.05) * np.minimum(1, (secs - t) / 0.2)
    y = (0.3 * y * env).astype(np.float32)
    return np.stack([y, y])


@pytest.fixture(autouse=True)
def _no_real_library():
    """Fails a test that reached a real folder, even when the code it called swallowed the error."""
    n = len(_HITS)
    yield
    if _HITS[n:]:
        pytest.fail("touched the real library: " + "; ".join(dict.fromkeys(_HITS[n:])), pytrace=False)


def pytest_sessionfinish(session, exitstatus):
    if _HITS and session.exitstatus == 0:
        session.exitstatus = 1  # (one reached outside any test: at import or collection time)


@pytest.fixture(autouse=True)
def _reco_live_isolated(tmp_path, monkeypatch):
    """The served models (reco/live.py) never reach a real library from a test: settings in a temporary file, no
    background fits (a test that wants a fit makes one with live.refit on its own database)."""
    from digitalcrate.reco import live
    monkeypatch.setenv("DIGITALCRATE_NO_SLOT", "1")  # a test never waits on (or yields to) a real job that happens to be running
    live.reset()
    monkeypatch.setattr(live, "SETTINGS", tmp_path / "reco_settings.json")
    monkeypatch.setattr(live, "CHECK_EVERY", 1e12)
    monkeypatch.setattr(live, "_con", lambda: (_ for _ in ()).throw(RuntimeError("tests: no library")))
    live._S["checked"] = 1e12
    yield
    live.reset()


def reset_stems_caches(stems):
    """Forget everything stems.py keeps between calls (its song list, embeddings, sample pools, chroma, scoring)."""
    stems._LIB.update(at=0, n=-1, lib={})
    for name in ("_OS", "_PADS"):
        getattr(stems, name, {})["n"] = -1
    if hasattr(stems, "_BYPATH"):
        stems._BYPATH.update(key=None, rows={})
    for name in ("_EMB", "_STASH", "_CHROMA", "_SCORING"):
        getattr(stems, name, {}).clear()


@pytest.fixture
def stems_scratch(tmp_path, monkeypatch):
    """The stem mixer on throwaway folders, with its own database (stems.connect() opens it): -> the stems module."""
    import sqlite3
    from digitalcrate import stems

    def _con():
        c = sqlite3.connect(tmp_path / "t.sqlite")
        c.row_factory = sqlite3.Row
        return c
    monkeypatch.setattr(stems, "DIR", tmp_path / "stems")
    monkeypatch.setattr(stems, "CACHE", tmp_path / "stems" / "cache")
    monkeypatch.setattr(stems, "connect", _con)
    reset_stems_caches(stems)
    yield stems
    reset_stems_caches(stems)


@pytest.fixture(scope="session")
def _twelve_songs(tmp_path_factory):
    """12 prepared songs, made once with their levels measured, then read-only: each test gets links to them."""
    from digitalcrate import stems
    from test_units import _fake_stem_song
    root = tmp_path_factory.mktemp("twelve") / "stems"
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(stems, "DIR", root)
        mp.setattr(stems, "CACHE", root / "cache")
        reset_stems_caches(stems)
        for t in range(1, 13):
            _fake_stem_song(None, t, 96 + t, 0, "major", (t * 5) % 12)
        assert len(stems.library()) == 12  # (measures each song's levels into its meta.json)
        reset_stems_caches(stems)
    shutil.rmtree(root / "cache", ignore_errors=True)
    for f in root.rglob("*"):
        if f.is_file() and f.suffix != ".json":
            f.chmod(0o444)  # a test that writes into a linked file fails, instead of changing the next test's song
    return root


@pytest.fixture
def twelve_songs(stems_scratch, _twelve_songs):
    """stems_scratch with 12 prepared songs (tracks 1-12: 96 + t bpm, C major, each playing its own triad)."""
    def link(src, dst):  # (meta.json is copied: it is rewritten in place)
        return shutil.copy2(src, dst) if src.endswith(".json") else os.link(src, dst)
    shutil.copytree(_twelve_songs, stems_scratch.DIR, copy_function=link)
    return stems_scratch


def set_sknum(page, kind, sid, v, scope=""):
    """A Step Slicer header number (kind: sklen, skcount, skres) set as a hand does: click it, type the value, Enter."""
    sel = f'{scope}[data-{kind}="{sid}"]'
    for attempt in range(4):                       # (a redraw in the middle takes the box away: click again)
        try:
            page.click(sel)
            page.fill(f"{sel} input", str(v), timeout=3000)
            page.press(f"{sel} input", "Enter", timeout=3000)
            return
        except Exception:
            if attempt == 3:
                raise
            page.wait_for_timeout(500)


def sknum_val(page, kind, sid):
    """The value a Step Slicer header number shows now (a string, as the select's input_value was)."""
    return page.evaluate("([k,id])=>{const e=document.querySelector(`[data-${k}=\"${id}\"]`);return e.dataset.skvals.split('|')[+e.dataset.skix].split('=')[0]}", [kind, sid])


def dens_key(page, sid):
    """The header's density number of a slicer ("skdens") or a chopper ("vcdens")."""
    return page.evaluate(f"(()=>{{const p=CRATE.MX.slots['{sid}'];return p&&p.from==='vocals'?'vcdens':'skdens'}})()")


def set_dens(page, sid, v):
    """A slicer's or chopper's density (0..1) set as its header number takes it (CRATE.TR.set: as typed)."""
    page.evaluate(f"CRATE.TR.set('{sid}','{dens_key(page, sid)}',{float(v) * 100})")


def dens_val(page, sid):
    return page.evaluate(f"CRATE.MX.slots['{sid}'].density")


def set_run(page, sid, i, v):
    page.evaluate(f"CRATE.TR.set('{sid}','skrun{int(i)}',{int(v)})")


def run_val(page, sid, i):
    return page.evaluate(f"(()=>{{const r=CRATE.MX.slots['{sid}'].run;return Array.isArray(r)?r[{int(i)}]:[1,3][{int(i)}]}})()")
