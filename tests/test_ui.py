"""The app in a real browser (Playwright), on a throwaway library built once per run:

  two synthetic songs mined by the real pipeline (pads, keys, melodies), plus a synthetic drum kit (kick, snare, hats,
  clap, tom, shaker one-shots, each with ~25 ms before the hit, as real drum hits have) written into the library with
  real CLAP embeddings, then `build`, then a server on a spare port. Everything the tests do (stars, deletes, sketches,
  collections) happens in that library; nothing touches yours.

    pip install playwright && playwright install chromium
    pytest --ui tests/test_ui.py          (first run downloads the separation and CLAP models)
"""
import itertools
import json
import os
import shutil
import socket
import subprocess
import sys
import time
from pathlib import Path
import urllib.request

import numpy as np
import pytest
import soundfile as sf

from conftest import SR, add_track, tone, set_sknum

pytestmark = pytest.mark.ui

DRUMS = r'''
import json, numpy as np, soundfile as sf
from digitalcrate import config as C
from digitalcrate.db import connect
from digitalcrate import models
SR = 44100
rng = np.random.default_rng(0)
def hit(kind, k):
    n = int(0.6 * SR); t = np.arange(n) / SR; pre = int(0.025 * SR)  # 25 ms before the hit
    if kind == "Kick":
        f = 55 + 70 * np.exp(-t * 30) + 4 * k; y = np.sin(2 * np.pi * np.cumsum(f) / SR) * np.exp(-t * 9)
    elif kind == "Tom":
        f = 110 + 40 * np.exp(-t * 20) + 15 * k; y = np.sin(2 * np.pi * np.cumsum(f) / SR) * np.exp(-t * 7)
    else:
        noise = rng.standard_normal(n)
        if kind == "Hat Closed": noise = np.diff(np.r_[0, noise]); y = noise * np.exp(-t * 60)
        elif kind == "Shaker & Tamb": y = np.diff(np.r_[0, noise]) * np.exp(-((t - 0.05) / 0.04) ** 2)
        elif kind == "Rim & Clap": y = noise * (np.exp(-t * 40) + 0.6 * np.exp(-np.abs(t - 0.012) * 300))
        else: y = 0.6 * noise * np.exp(-t * 18) + 0.4 * np.sin(2 * np.pi * (180 + 10 * k) * t) * np.exp(-t * 14)  # snare
    y = np.r_[np.zeros(pre), y][:n] * (0.5 + 0.1 * k)
    return np.stack([y, y]).astype(np.float32)
con = connect()
con.execute("INSERT INTO tracks (path, artist, album, title, genre, duration, status) VALUES (?,?,?,?,?,?,?)",
            ("synthetic/drums.wav", "Drum Machine", "Kits", "Beat", "Jazz", 30.0, "done"))  # not Electronic: hidden by default
tid = con.execute("SELECT id FROM tracks WHERE path='synthetic/drums.wav'").fetchone()[0]
cl = models.clap()
from scipy.signal import resample_poly
from digitalcrate.process import MOOD_PROMPTS
T = cl.embed_text(tuple(MOOD_PROMPTS.values()))  # mood scores as mining computes them: the sound against each mood
for kind in ["Kick", "Snare", "Hat Closed", "Rim & Clap", "Tom", "Shaker & Tamb"]:
    for k in range(3):
        y = hit(kind, k); sid = f"drm{kind[:2].lower()}{k}"
        rel = f"Percussion/{kind.replace(' & ', ' ')}/{kind.replace(' ', '')}_{sid}.wav"
        (C.LIB_ROOT / rel).parent.mkdir(parents=True, exist_ok=True); sf.write(C.LIB_ROOT / rel, y.T, SR)
        e = cl.embed_audio([resample_poly(y.mean(0), 48000, SR).astype(np.float32)])[0]
        moods = json.dumps(dict(zip(MOOD_PROMPTS, np.round((T @ e) / (np.linalg.norm(T, axis=1) * np.linalg.norm(e) + 1e-9), 4).tolist())))
        a = np.abs(y).max(0); env = [float(x.max()) for x in np.array_split(a, 64)]
        env = (np.array(env) / (max(env) + 1e-9) * 99).astype(int).tolist()
        con.execute("""INSERT INTO samples (id, track_id, source, rendered_from, category, subtype, kind, start, dur, bpm,
            key, scale, camelot, key_strength, key_from, chroma, centroid, flatness, pratio, quality, clap, type_probs,
            mood_sims, instrument, path, env) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (sid, tid, "drums", "mix", "Percussion", kind, "oneshot", 1.0 + k, 0.6, 0, "C", "major", "8B", 0, "none",
             json.dumps([0.0] * 12), 3000, 0.3, 0.8, 0.8, e.astype(np.float16).tobytes(), "{}", moods, "drums", rel,
             json.dumps(env)))
# a one-bar drum loop at 120 bpm: kick 0/8, snare 4/12, hats on the off-8ths (for slicing into pads)
st = int(SR * 60 / 120 / 4); loop = np.zeros((2, 16 * st), np.float32)
for s, kind in [(0, "Kick"), (4, "Snare"), (8, "Kick"), (12, "Snare"), (2, "Hat Closed"), (6, "Hat Closed"), (10, "Hat Closed"), (14, "Hat Closed")]:
    h = hit(kind, 0)[:, int(0.025 * SR):][:, :st * 2]; loop[:, s * st:s * st + h.shape[1]] += h[:, :16 * st - s * st]
rel = "Percussion/Full Kit/FullKit_drmloop.wav"; (C.LIB_ROOT / rel).parent.mkdir(parents=True, exist_ok=True); sf.write(C.LIB_ROOT / rel, loop.T, SR)
e = cl.embed_audio([resample_poly(loop.mean(0), 48000, SR).astype(np.float32)])[0]
moods = json.dumps(dict(zip(MOOD_PROMPTS, np.round((T @ e) / (np.linalg.norm(T, axis=1) * np.linalg.norm(e) + 1e-9), 4).tolist())))
con.execute("""INSERT INTO samples (id, track_id, source, rendered_from, category, subtype, kind, start, dur, bpm, bars,
    key, scale, camelot, key_strength, key_from, chroma, centroid, flatness, pratio, quality, clap, type_probs,
    mood_sims, instrument, path, env) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
    ("drmloop", tid, "drums", "mix", "Percussion", "Full Kit", "loop", 10.0, 2.0, 120, 1, "C", "major", "8B", 0, "none",
     json.dumps([0.0] * 12), 3000, 0.3, 0.8, 0.8, e.astype(np.float16).tobytes(), "{}", moods, "drums", rel, json.dumps([50] * 64)))
con.commit()
print("DRUMS OK")
'''


def _has_live():
    try:
        from digitalcrate.ableton import _template
        _template()
        return True
    except Exception:
        return False


# Drum Racks are built from an installed Live's own factory rack: without Live (as on CI) there's nothing to build from
needs_live = pytest.mark.skipif(not _has_live(), reason="needs Ableton Live installed (its Drum Rack is the template)")


def _song(chords, mel_hz, secs=5.0):
    pad = np.concatenate([tone(c, secs) for c in chords], axis=1)
    t = np.arange(pad.shape[1]) / SR
    f = mel_hz * 2 ** (np.round(4 * np.sin(2 * np.pi * t / 7)) / 12)
    mel = 0.15 * np.sin(2 * np.pi * np.cumsum(f) / SR) * (0.5 + 0.5 * np.sin(2 * np.pi * t / 2.5) ** 2)
    return (pad + mel[None]).astype(np.float32)


def _port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


@pytest.fixture(scope="module")
def site(tmp_path_factory):
    pytest.importorskip("playwright")
    root = tmp_path_factory.mktemp("uilib")
    music, lib = root / "music", root / "lib"
    for artist, title, chords, mel in (
            ("Test Artist", "Night", [(220, 261.6, 329.6), (174.6, 220, 261.6), (196, 246.9, 293.7), (164.8, 207.7, 246.9)] * 2, 440),
            ("Other Artist", "Morning", [(261.6, 329.6, 392), (220, 261.6, 329.6), (174.6, 220, 261.6), (196, 246.9, 293.7)] * 2, 523)):
        d = music / artist / "Album"
        d.mkdir(parents=True)
        sf.write(d / f"01 {title}.wav", _song(chords, mel).T, SR)
    env = dict(os.environ, DIGITALCRATE_MUSIC=str(music), DIGITALCRATE_LIBRARY=str(lib), DIGITALCRATE_NO_DIALOG="1",
               DIGITALCRATE_FOUND=str(root / "found"), DIGITALCRATE_ABLETON_SAMPLES=str(root / "ableton"),
               DIGITALCRATE_CONFIG=str(root / "cfg.toml"), DIGITALCRATE_NO_SCOUT="1",
               DIGITALCRATE_NO_SLOT="1")  # the test library has its own jobs: no waiting on the real ones
    (root / "cfg.toml").write_text(f'music = "{music}"\nlibrary = "{lib}"\n')
    def run(*a):
        r = subprocess.run([sys.executable, *a], env=env, capture_output=True, text=True)
        assert r.returncode == 0, f"{a}: {r.stderr[-3000:]}"
        return r.stdout
    run("-m", "digitalcrate", "scan")
    run("-m", "digitalcrate", "policy")
    run("-m", "digitalcrate", "process", "--all", "--separate", "never")
    assert "DRUMS OK" in run("-c", DRUMS)
    run("-m", "digitalcrate", "build")
    port = _port()
    srv = subprocess.Popen([sys.executable, "-m", "digitalcrate", "serve", "--port", str(port), "--no-browser"], env=env,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    base = f"http://127.0.0.1:{port}/"   # (not localhost: Chromium tries ::1 first, and on an ephemeral port that
    # connect can now and then join itself and read back its own request)
    for _ in range(90):
        try:
            urllib.request.urlopen(base + "api/ping", timeout=1)
            break
        except OSError:
            time.sleep(1)
    else:
        srv.terminate()
        pytest.fail("server did not start")
    yield dict(base=base, lib=lib, env=env, root=root)
    srv.terminate()


@pytest.fixture(scope="module")
def browser():
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        b = p.chromium.launch(args=["--autoplay-policy=no-user-gesture-required"])
        yield b
        b.close()


@pytest.fixture
def page(site, browser):
    ctx = browser.new_context(viewport={"width": 1440, "height": 1000})
    pg = ctx.new_page()
    errors = []
    pg.on("pageerror", lambda e: errors.append(str(e)))
    pg.goto(site["base"])
    pg.wait_for_function("typeof S!=='undefined'&&document.querySelectorAll('#list .row').length>=3", timeout=120000)
    pg.evaluate("localStorage.removeItem('atlasSketchDraft')")
    yield pg
    ctx.close()
    # These songs are specific to the Tops tests. The other mixer tests use 901–903.
    for path in site.pop("tops_cleanup", []):
        if path.is_dir():
            shutil.rmtree(path)
        else:
            path.unlink(missing_ok=True)
    assert not errors, errors  # every test also fails on a page error


def idx(pg, cond):
    return pg.evaluate(f"S.findIndex(s=>{cond})")


# ---------------------------------------------------------------------------------------------------- browsing

def test_library_loads_with_every_kind(page):
    cats = set(page.evaluate("S.map(s=>s[F.cat])"))
    assert "Percussion" in cats and len(cats) >= 2


def test_the_served_rankings_are_logged_once(page, site):
    """The "for you" and discover rankings the page was served: one impression each, not one per reload."""
    import sqlite3
    page.wait_for_function("TASTE.loaded", timeout=120000)
    db = sqlite3.connect(site["lib"] / "_data" / "samples.sqlite")
    q = "SELECT COUNT(*) FROM reco_impressions WHERE surface='samples.for_you'"
    for _ in range(40):
        try:
            if db.execute(q).fetchone()[0]:
                break
        except sqlite3.OperationalError:  # no table yet
            pass
        page.wait_for_timeout(500)
    n = db.execute(q).fetchone()[0]
    assert n >= 1
    page.evaluate("loadTaste()")                      # the same rankings again: nothing new
    page.wait_for_timeout(3000)
    assert db.execute(q).fetchone()[0] == n
    pol = json.loads(db.execute("SELECT policy FROM reco_impressions WHERE surface='samples.for_you' ORDER BY id DESC")
                     .fetchone()[0])
    assert pol["model"] in ("reco.taste", "taste", "taste (new model not fitted yet)")
    db.close()


def test_play_shows_and_stop_hides_the_now_playing_bar(page):
    page.locator("#list .row [data-play]").first.click()
    page.wait_for_timeout(300)
    assert page.is_visible("#np")
    page.click("#npstop")
    page.wait_for_timeout(200)
    assert not page.is_visible("#np")


def test_select_and_unselect(page):
    row = page.locator("#list .row .meta").first
    row.click()
    assert page.evaluate("st.sel") is not None
    row.click()
    assert page.evaluate("st.sel") is None
    row.click()
    page.keyboard.press("Escape")
    assert page.evaluate("st.sel") is None
    row.click()
    page.click("#dclose")
    assert page.evaluate("st.sel") is None


def test_favourite_appears_in_the_favorites_tab(page):
    b = page.locator("#list .row [data-fav]").first
    b.click()
    page.wait_for_timeout(300)
    page.click("#tabF")
    page.click("[data-favview='list']")
    assert page.locator("#list .row").count() >= 1
    page.locator("#list .row [data-fav]").first.click()  # unstar again


def test_delete_and_undo(page):
    n0 = page.evaluate("filtered().length")
    page.locator("#list .row .meta").first.click()
    page.click("#detail [data-del]")
    page.wait_for_timeout(500)
    assert page.evaluate("filtered().length") == n0 - 1
    page.click("#undel")
    page.wait_for_timeout(800)
    assert page.evaluate("filtered().length") == n0


def test_collections(page):
    page.locator("#list .row [data-col]").first.click()
    page.fill("#colnew", "UI test set")
    page.keyboard.press("Enter")
    page.wait_for_timeout(500)
    page.mouse.click(5, 5)
    page.click("#tabF")
    page.click("[data-favview='cols']")
    page.wait_for_selector("[data-colplay]")
    assert page.locator(".kit .row").count() == 1
    page.click("[data-coldel]")
    page.click("[data-coldel]")
    page.wait_for_timeout(500)
    assert page.locator("[data-colplay]").count() == 0


# ---------------------------------------------------------------------------------------------------- sketchpad

def _drums(page, kinds=("Kick", "Snare")):
    for k in kinds:
        i = idx(page, "s[F.cat]==='Percussion'&&s[F.sub]===" + json.dumps(k))
        page.evaluate(f"CRATE.drumAdd({i})")
    page.wait_for_function(f"SK.lanes[0]&&SK.lanes[0].state==='ok'&&SK.lanes[0].pads.length==={len(kinds)}", timeout=30000)


def test_drum_hits_go_to_the_drum_lane_with_a_starter_and_start_on_the_hit(page):
    _drums(page)
    lane = page.evaluate("SK.lanes.map(l=>l.type||'sample')")
    assert lane == ["drums"]
    assert page.evaluate("SK.lanes[0].pads.every(p=>p.steps.some(Boolean))")
    starts = page.evaluate("SK.lanes[0].pads.map(p=>p.start)")
    assert all(0.015 < s < 0.035 for s in starts), starts  # the synthetic hits have 25 ms before them


def test_step_edits_are_scheduled_at_once(page):
    _drums(page)
    page.evaluate("CRATE.PROJ.bpm=90;SK.lanes[0].pads[0].steps.fill(0);CRATE.drawSK()")
    page.evaluate("document.getElementById('skplay').click()")
    page.wait_for_timeout(1000)
    res = page.evaluate("""(async()=>{const l=SK.lanes[0],st=CRATE.barLen()/16,ac=l.g.context,j=(Math.floor((ac.currentTime-SK.start)/st)+4)%16;
        document.querySelector(`[data-dstep="0:0:${j}"]`).click();const t0=ac.currentTime;await new Promise(r=>setTimeout(r,(5*st)*1000));
        const q=l.live.get('0:'+j);return q?q.t-t0:null})()""")
    page.evaluate("document.getElementById('skplay').click()")
    assert res is not None and res < 1.0, res  # within the same pass, not after the bar


def test_pad_editor_and_volume(page):
    _drums(page)
    page.click("[data-dedit='0:0']")
    assert "▾" in page.inner_text("[data-dedit='0:0']") and page.locator(".dped").count() == 1
    page.fill("[data-dpv='0:0']", "-6")
    page.dispatch_event("[data-dpv='0:0']", "input")
    assert page.evaluate("SK.lanes[0].pads[0].db") == -6
    page.click("[data-dedit='0:0']")
    assert page.locator(".dped").count() == 0


def test_complete_the_kit(page):
    _drums(page, ("Kick",))
    page.click("[data-dfind='0']")
    page.wait_for_selector(".dfrow", timeout=120000)
    kinds = [x.split("\n")[0] for x in page.locator(".dfrow .dlab").all_inner_texts()]
    assert "Snare" in kinds and "Kick" not in kinds
    page.locator(".dfrow").first.locator("[data-dfadd]").first.click()
    page.wait_for_function("SK.lanes[0].pads.length===2", timeout=30000)


def test_unsaved_save_undo_and_the_kept_draft(page):
    _drums(page)
    page.wait_for_timeout(800)
    assert "dirty" in page.get_attribute("#sksave", "class")
    page.fill("#skname", "UI test beat")
    page.keyboard.press("Meta+s")
    page.wait_for_timeout(800)
    assert "dirty" not in (page.get_attribute("#sksave", "class") or "")
    s0 = page.evaluate("SK.lanes[0].pads[0].steps.join('')")
    page.click("[data-dstep='0:0:2']")
    page.wait_for_timeout(800)
    assert "dirty" in page.get_attribute("#sksave", "class")
    page.keyboard.press("Meta+z")
    page.wait_for_timeout(800)
    assert page.evaluate("SK.lanes[0].pads[0].steps.join('')") == s0
    page.click("#skclear")
    page.wait_for_timeout(800)
    page.click("#skundo")
    page.wait_for_function("SK.lanes.length===1", timeout=10000)
    page.wait_for_timeout(800)
    page.reload()
    page.wait_for_function("typeof S!=='undefined'&&SK.lanes.length===1", timeout=30000)


def test_hidden_sketch_shows_its_bar(page):
    _drums(page)
    page.evaluate("document.getElementById('skplay').click()")
    page.click("#skhide")
    assert page.is_visible(".skminibar")
    page.click(".skminibar #skplay")
    assert not page.evaluate("SK.playing")


# ---------------------------------------------------------------------------------------------------- editor, pages

def test_editor_reset(page):
    page.locator("#list .row .meta").first.click()
    page.click("#edopen")
    page.wait_for_selector("#edreset", timeout=30000)
    page.wait_for_function("ED&&ED.buf&&ED.sel", timeout=30000)  # the editor has loaded the audio
    page.fill("#edst", "2")
    page.dispatch_event("#edst", "input")
    page.click("#edreset")
    assert page.evaluate("edParams().stretch") == 1


def test_drum_editor_has_the_drum_panel(page):
    i = idx(page, "s[F.cat]==='Percussion'")
    page.evaluate(f"select({i},'list')")
    page.click("#edopen")
    page.wait_for_selector("#eddrum", timeout=30000)
    assert page.is_checked("#edtape")


def test_taste_and_activity_pages_render(site, browser):
    pg = browser.new_page()
    errors = []
    pg.on("pageerror", lambda e: errors.append(str(e)))
    for path in ("taste", "activity", "setup"):
        pg.goto(site["base"] + path)
        pg.wait_for_timeout(1500)
        if path == "activity":  # one import makes everything: nothing to tick, what it makes and costs behind a ?
            assert pg.locator("main input[type=checkbox]").count() == 0 and pg.is_hidden("#allhelp")
            pg.click("#allq")
            assert pg.is_visible("#allhelp") and "Vocal Chopper" in pg.inner_text("#allhelp") and "MB" in pg.inner_text("#allhelp")
            assert "GB of disk" in pg.evaluate("cost(200)")
            pg.wait_for_selector("#tasks [data-task=ready]", timeout=60000)
            assert pg.inner_text("#tasks").startswith("Bring the songs you imported before up to date")
        if path == "taste":  # every recommender's measurement, and the switch between models
            pg.wait_for_selector("text=How well each recommender predicts you", timeout=60000)
            assert pg.locator("[data-reco]").count() == 10   # (stemfit has three choices: new, chords, old)
            pg.click("[data-reco=mashup][data-val=w0]")
            pg.wait_for_selector("[data-reco=mashup][data-val=w0].on", timeout=60000)
            got = json.load(urllib.request.urlopen(site["base"] + "api/taste/explain", timeout=120))
            assert got["settings"]["current"] == dict(samples="new", mashup="w0", fit="new", stemfit="new")
            pg.click("[data-reco=mashup][data-val=new]")
            pg.wait_for_selector("[data-reco=mashup][data-val=new].on", timeout=60000)
    pg.close()
    assert not errors, errors


def test_taste_is_asked_once_and_again_only_for_new_samples_it_hasnt_scored(site, browser):
    pg = browser.new_page()
    asked = []
    pg.on("request", lambda r: asked.append(r.url) if "api/taste?" in r.url else None)
    pg.goto(site["base"])
    pg.wait_for_function("TASTE.loaded", timeout=120000)
    pg.wait_for_timeout(9000)                       # (the page's own look for new samples, 8 s in)
    assert sorted("recent" in u for u in asked) == [False, True], asked
    k, row, fid, fpath, born = [0], *pg.evaluate("[S[0],F.id,F.path,Math.floor(Date.now()/60000)+1]")

    def new_sample(route):                          # a sample mined since the page was built
        k[0] += 1
        row[fid], row[fpath] = f"uinew{k[0]}", f"Vocals/ui new {k[0]}.wav"
        route.fulfill(content_type="application/json", body=json.dumps(dict(samples=[row], partners=[[]], tracks={},
                                                                            born=[born])))
    pg.route("**/api/live/new*", new_sample)
    assert pg.evaluate("liveCheck(true)") == 1      # not scored, but the ranking was asked for just now
    pg.evaluate("TASTE_AT=0;TASTE.score['Vocals/ui new 2.wav']=0.5")   # the ranking has scored this one already
    assert pg.evaluate("liveCheck(true)") == 1
    pg.wait_for_timeout(1000)
    assert len(asked) == 2
    assert pg.evaluate("liveCheck(true)") == 1      # not scored: the ranking again, for it
    for _ in range(50):
        if len(asked) >= 4:
            break
        pg.wait_for_timeout(200)
    pg.wait_for_timeout(500)
    assert len(asked) == 4, asked
    pg.close()


def test_api_answers(site):
    get = lambda p: json.load(urllib.request.urlopen(site["base"] + p, timeout=120))
    assert "sets" in get("api/sets")
    assert isinstance(get("api/collections"), list)
    assert get("api/ping")["ok"]


def test_new_samples_appear_without_a_rebuild(site, page):
    """A sample mined after the page was built shows up in the open page (live.py), with its goes-with picks. A look
    asked for while the page's own one is out (its timer: 8 s in, then every minute) still answers what came in."""
    import shutil
    import sqlite3
    db = sqlite3.connect(site["lib"] / "_data" / "samples.sqlite")
    db.row_factory = sqlite3.Row
    r = dict(db.execute("SELECT * FROM samples WHERE category != 'Percussion' LIMIT 1").fetchone())
    new = r["path"].replace(".wav", "_live.wav")
    shutil.copy(site["lib"] / r["path"], site["lib"] / new)
    r.update(id="live01", path=new)
    r.pop("created_at", None)
    cols = ",".join(r)
    db.execute(f"INSERT INTO samples ({cols}) VALUES ({','.join('?' * len(r))})", list(r.values()))
    db.commit()
    try:
        n0 = page.evaluate("S.length")
        added = page.evaluate("(async()=>{const timer=liveCheck(),asked=await liveCheck(true);await timer;return asked})()")
        assert added == 1 and page.evaluate("S.length") == n0 + 1
        assert page.evaluate("BYID.has('live01')")
    finally:  # (left in, every later page gets it 8 s in, its notice over the message that test looks for)
        db.execute("DELETE FROM samples WHERE id='live01'")
        db.commit()
        db.close()
        (site["lib"] / new).unlink(missing_ok=True)


def test_the_new_samples_notice_waits_for_the_message_up(page):
    """The notice of new samples comes in the background: it waits while another message is up (what you just did),
    rather than replacing it."""
    row, fid, fpath, born = page.evaluate("[S[0],F.id,F.path,Math.floor(Date.now()/60000)+1]")
    row[fid], row[fpath] = "uiwait1", "Vocals/ui wait 1.wav"
    page.route("**/api/live/new*", lambda route: route.fulfill(content_type="application/json", body=json.dumps(
        dict(samples=[row], partners=[[]], tracks={}, born=[born]))))
    page.evaluate("toast('kept in snapshot B')")
    assert page.evaluate("liveCheck(true)") == 1 and page.evaluate("BYID.has('uiwait1')")
    page.wait_for_timeout(1000)
    assert page.inner_text("#toast") == "kept in snapshot B"
    page.wait_for_function("document.getElementById('toast').textContent.includes('1 new sample')", timeout=10000)


def test_rows_drag_out_as_files(page):
    """A row pulled without ⌥ is not the page's drag (that is the native grip's job: a hint says so); with ⌥ the
    page's drag stays: a file promise (Finder, the desktop) and the file's own path. Nothing asks the helper for a drag
    of its own any more. A file dropped on the page outside a place for it isn't opened by the browser."""
    page.wait_for_function("document.querySelector('#list .row[data-i][draggable]')", timeout=10000)
    asked = []
    page.route("**/api/dragpad", lambda route: (asked.append(json.loads(route.request.post_data)), route.fulfill(json={"alive": True})))
    got = page.evaluate("""(()=>{const row=document.querySelector('#list .row[data-i] .name')||document.querySelector('#list .row[data-i]'),r=row.getBoundingClientRect(),x=r.left+5,y=r.top+5,dt=new DataTransfer();
        row.dispatchEvent(new PointerEvent('pointerdown',{bubbles:true,button:0,buttons:1,clientX:x,clientY:y}));
        row.dispatchEvent(new PointerEvent('pointermove',{bubbles:true,buttons:1,clientX:x+8,clientY:y}));
        const ev=new DragEvent('dragstart',{bubbles:true,cancelable:true,dataTransfer:new DataTransfer()});row.dispatchEvent(ev);
        row.dispatchEvent(new PointerEvent('pointerup',{bubbles:true,button:0,buttons:0,clientX:x+8,clientY:y}));
        row.dispatchEvent(new DragEvent('dragstart',{bubbles:true,cancelable:true,altKey:true,dataTransfer:dt}));
        const f=new DataTransfer();f.items.add(new File(['x'],'a.wav',{type:'audio/wav'}));
        const over=new DragEvent('dragover',{bubbles:true,cancelable:true,dataTransfer:f}),drop=new DragEvent('drop',{bubbles:true,cancelable:true,dataTransfer:f});
        document.body.dispatchEvent(over);document.body.dispatchEvent(drop);
        return {off:ev.defaultPrevented,promise:dt.getData('DownloadURL'),uri:dt.getData('text/uri-list'),over:over.defaultPrevented,drop:drop.defaultPrevented}})()""")
    assert got["off"] is True
    assert got["promise"].startswith("audio/wav:") and "/" in got["promise"]
    assert got["uri"].startswith("file://") and got["uri"].endswith(".wav")
    assert got["over"] is True and got["drop"] is True                              # not opened in a tab
    page.wait_for_timeout(300)
    assert not [a for a in asked if a.get("drag")]


def _grip_page(page, events=()):
    """Answers the page's api/dragpad as the server does with the helper running; the first wait for news gets
    `events`, later ones end the wait (the page then stops asking)."""
    sent, news = [], [list(events)]

    def take(route):
        body = json.loads(route.request.post_data)
        if body.get("wait"):
            route.fulfill(json={"events": news.pop()} if news else {})
            return
        sent.append(body)
        route.fulfill(json={"alive": True, "acked": True, "ms": 1.0})
    page.route("**/api/dragpad", take)
    page.wait_for_function("document.querySelectorAll('#list .row[data-i] .grip').length>2", timeout=10000)
    # the list is sorted again once, when the taste ranking arrives (a slow runner sees it mid-test); after that its
    # order holds (favourites, takes and new samples redraw it in the same order)
    page.wait_for_function("TASTE.loaded", timeout=60000)
    # (and its rows settled: fonts in, the list drawn for the last time; a slow runner redrew it mid-test, sending a hide
    # or laying the grip on a row of another height)
    page.evaluate("document.fonts.ready")
    rect = "JSON.stringify([...document.querySelectorAll('#list .row[data-i]')].slice(0,3).map(r=>{const b=r.getBoundingClientRect();return [r.dataset.i,b.top,b.height]}))"
    last, still = None, 0
    for _ in range(40):
        now = page.evaluate(rect)
        still = still + 1 if now == last else 0
        if still >= 3:
            break
        last = now
        page.wait_for_timeout(150)
    sent.clear()
    return sent


def _wait(page, cond, n=30):
    for _ in range(n):
        if cond():
            return True
        page.wait_for_timeout(100)
    return False


def test_hovering_a_row_lays_the_native_grip_over_it(page):
    """Each sample row has a grip at its left edge. The pointer coming onto a row sends the helper that grip's place on
    the screen (the page's top left on the screen plus the grip's box, in CSS px, and the device pixel ratio) and the
    sample's path, once per row; scrolling the list, the tab going away, and the pointer leaving the rows take it
    away; it comes back on the next hover."""
    sent = _grip_page(page)
    rows = page.evaluate("""[...document.querySelectorAll('#list .row[data-i]')].slice(0,3).map(r=>{const b=r.getBoundingClientRect(),g=r.querySelector('.grip').getBoundingClientRect();
        return {i:+r.dataset.i,path:S[+r.dataset.i][F.path],x:b.left+b.width/2,y:b.top+b.height/2,g:[g.left,g.top,g.width,g.height],
                name:r.querySelector('.name').getBoundingClientRect().toJSON()}})""")
    off = page.evaluate("[window.screenX+(outerWidth-innerWidth),window.screenY+(outerHeight-innerHeight)]")
    page.mouse.move(rows[0]["x"], rows[0]["y"])
    page.mouse.move(rows[0]["x"] + 30, rows[0]["y"] + 2)                               # (the same row: nothing more)
    assert _wait(page, lambda: sent)
    page.wait_for_timeout(200)
    assert len(sent) == 1, sent
    s, g = sent[0], rows[0]["g"]
    assert s["path"] == rows[0]["path"] and s["i"] == rows[0]["i"] and s["dpr"] == page.evaluate("devicePixelRatio")
    assert 10 <= g[2] <= 20 and g[3] >= 30                                             # a strip the row's height
    # the grip from the pointer (where it was as the row was entered): the helper adds the pointer's real place on the
    # screen (a page's screenX/screenY can't be trusted: Brave scrambles them)
    assert s["rel"] == 1 and s["grip"] == [g[0] - rows[0]["x"], g[1] - rows[0]["y"], g[2], g[3]]
    assert page.evaluate("GRIP.ms.length") == 1 and page.evaluate("GRIP.ms[0]") >= 0   # (the round trip is measured)

    page.mouse.move(rows[1]["x"], rows[1]["y"])                                        # the next row
    assert _wait(page, lambda: len(sent) == 2)
    # the row under the pointer now (the list can re-sort after it loads, so the copy above may name another sample)
    under = page.evaluate(f"""(()=>{{const r=document.elementFromPoint({rows[1]['x']},{rows[1]['y']}).closest('.row[data-i]'),g=r.querySelector('.grip').getBoundingClientRect();
        return {{path:S[+r.dataset.i][F.path],gy:g.top}}}})()""")
    assert sent[1]["path"] == under["path"] and sent[1]["grip"][1] == under["gy"] - rows[1]["y"]

    page.evaluate("document.querySelector('main').scrollTop+=40;document.querySelector('main').dispatchEvent(new Event('scroll'))")
    assert _wait(page, lambda: len(sent) == 3) and sent[2] == {"hide": True}
    page.mouse.move(rows[2]["x"], rows[2]["y"] - 40)                                   # back on a row: laid again
    assert _wait(page, lambda: len(sent) == 4) and sent[3].get("grip")

    page.evaluate("Object.defineProperty(document,'hidden',{configurable:true,get:()=>true});document.dispatchEvent(new Event('visibilitychange'))")
    assert _wait(page, lambda: len(sent) == 5) and sent[4] == {"hide": True}
    page.evaluate("delete document.hidden")
    page.mouse.move(rows[1]["x"], rows[1]["y"] - 40)                                   # (the first row has scrolled off the list)
    assert _wait(page, lambda: len(sent) == 6) and sent[5].get("grip")
    page.mouse.move(130, 300)                                                          # the side panel: off the rows
    assert _wait(page, lambda: len(sent) == 7) and sent[6] == {"hide": True}
    page.mouse.move(130, 320)
    page.wait_for_timeout(200)
    assert len(sent) == 7                                                              # (nothing to take away)


def test_a_redrawn_list_takes_the_grip_away(page):
    """The list redrawn under the grip (a search, a sort) takes it away: it would hold a sample no longer there."""
    sent = _grip_page(page)
    x, y = page.evaluate("(()=>{const b=document.querySelector('#list .row[data-i]').getBoundingClientRect();return [b.left+b.width/2,b.top+b.height/2]})()")
    page.mouse.move(x, y)
    assert _wait(page, lambda: sent)
    page.evaluate("render()")
    assert _wait(page, lambda: len(sent) == 2) and sent[1] == {"hide": True}


def test_a_click_on_the_native_grip_selects_its_row(page):
    """The helper passes a click on its grip (no drag) back, and the page selects that row, as a click there would."""
    i = page.evaluate("+document.querySelectorAll('#list .row[data-i]')[1].dataset.i")
    sent = _grip_page(page, [{"ev": "click", "i": i}])
    x, y = page.evaluate("(()=>{const b=document.querySelectorAll('#list .row[data-i]')[1].getBoundingClientRect();return [b.left+b.width/2,b.top+b.height/2]})()")
    page.mouse.move(x, y)
    assert _wait(page, lambda: sent)
    page.wait_for_function(f"st.sel==={i}", timeout=5000)
    assert page.evaluate(f"document.querySelector('#list .row[data-i=\"{i}\"]').classList.contains('sel')")


def test_rows_still_select_and_play_on_click(page):
    """With grips on the rows, a click on a row selects it and its ▶ plays it (the player is stood in for: no
    sound)."""
    _grip_page(page)
    page.evaluate("window.__played=[];window.toggle=(i)=>{__played.push(i)}")
    i = page.evaluate("+document.querySelectorAll('#list .row[data-i]')[2].dataset.i")
    page.click(f"#list .row[data-i='{i}'] .name")
    page.wait_for_function(f"st.sel==={i}", timeout=5000)
    page.evaluate("__played=[]")
    page.click(f"#list .row[data-i='{i}'] [data-play]")
    assert page.evaluate("__played") == [i]
    page.click(f"#list .row[data-i='{i}'] .grip")                                     # the page's own grip: the row's edge
    page.wait_for_function("st.sel==null", timeout=5000)                               # (clicking the selected row unselects it)


def test_to_live_opens_the_drag_window_and_follows_the_selection(page):
    """⇱ to Live asks for the drag window with the selected sample, then sends each newly selected one."""
    sent = []

    def take(route):
        sent.append(json.loads(route.request.post_data))
        route.fulfill(json={"alive": True})
    page.route("**/api/dragpad", take)
    page.wait_for_function("document.querySelectorAll('#list .row[data-i]').length>1", timeout=10000)
    ids = page.evaluate("[...document.querySelectorAll('#list .row[data-i]')].slice(0,2).map(r=>+r.dataset.i)")
    page.evaluate(f"select({ids[0]},'list')")
    page.click("#dragpad")
    for _ in range(50):
        if sent:
            break
        page.wait_for_timeout(100)
    page.wait_for_timeout(300)   # (the page notes the window is open once the answer is back)
    page.evaluate(f"select({ids[1]},'list')")
    page.wait_for_timeout(400)
    assert len(sent) == 2 and sent[0]["open"] is True and not sent[1].get("open")
    assert sent[0]["path"].endswith(".wav") and sent[1]["path"] != sent[0]["path"]


def test_a_drum_hit_lasts_its_length_at_any_tune(page):
    """The sketchpad's drum pads (drumHit): start()'s duration is in the buffer's own seconds, so a pad tuned up or down
    plays its trimmed piece to its end, no shorter and no longer (an octave up: half as long; down: twice), as the
    rack's pads do; a decay cuts it at 1.5 x the decay in real time."""
    got = page.evaluate("""async()=>{const SR=44100,out={};
      for(const [name,tune,decay,end] of [['up',12,0,0.5],['down',-12,0,0.5],['level',0,0,0.5],['decay',12,0.05,0.5],['whole',12,0,null]]){
        const ctx=new OfflineAudioContext(1,SR*2,SR),B=ctx.createBuffer(1,SR,SR);B.getChannelData(0).fill(0.5);
        const calls=[],mk=ctx.createBufferSource.bind(ctx);
        ctx.createBufferSource=()=>{const s=mk(),sa=s.start.bind(s);s.start=(...a)=>{calls.push(a);return sa(...a)};return s};
        CRATE.drumHit(ctx,ctx.destination,{buf:B,start:0.1,end,tune,decay,db:0},0,1);
        const d=(await ctx.startRendering()).getChannelData(0);let last=0;for(let i=0;i<d.length;i++)if(Math.abs(d[i])>1e-4)last=i;
        out[name]={dur:calls[0][2],secs:last/SR}}
      return out}""")
    assert abs(got["level"]["dur"] - 0.4) < 1e-9 and abs(got["level"]["secs"] - 0.4) < 0.002
    assert abs(got["up"]["dur"] - 0.4) < 1e-9 and abs(got["up"]["secs"] - 0.2) < 0.002          # an octave up: half as long
    assert abs(got["down"]["dur"] - 0.4) < 1e-9 and abs(got["down"]["secs"] - 0.8) < 0.002      # down: twice
    assert abs(got["decay"]["dur"] - 0.15) < 1e-9 and abs(got["decay"]["secs"] - 0.075) < 0.002   # 1.5 x 50 ms of real time
    assert abs(got["whole"]["dur"] - 0.9) < 1e-9 and abs(got["whole"]["secs"] - 0.45) < 0.002


@needs_live
def test_drum_rack_export_starts_on_the_hit(site):
    """⇩ Ableton / Drum Rack: drum one-shots are written starting on the hit, edited pads as edited."""
    import sqlite3
    db = sqlite3.connect(site["lib"] / "_data" / "samples.sqlite")
    paths = [r[0] for r in db.execute("SELECT path FROM samples WHERE category='Percussion' LIMIT 3")]
    body = dict(scope="paths", paths=paths, name="UI rack", rack=True, reveal=False,
                pad_edits={paths[0]: dict(start=0.0, end=0.2, tune=-2, decay=0.1)})
    req = urllib.request.Request(site["base"] + "api/export", method="POST", data=json.dumps(body).encode())
    r = json.load(urllib.request.urlopen(req, timeout=120))
    dest = site["root"] / "ableton" / "UI rack"
    assert r["count"] == 3 and (dest / "UI rack.adg").exists()
    wavs = {p.name: sf.read(str(p), always_2d=True)[0] for p in dest.rglob("*.wav")}
    for name, y in wavs.items():
        m = np.abs(y).max(1)
        first = int(np.argmax(m >= 0.25 * m.max())) / SR
        if paths[0].endswith(name):  # the edited pad keeps its start at 0 (as the drum lane played it) and is short
            assert len(y) / SR < 0.25
        else:
            assert first < 0.005, (name, first)  # the 25 ms before the hit is gone


def test_recent_actions_undo(page):
    """★, ✕ and collection changes land in 🕘 recent actions; ⌘Z (sketchpad closed) and the list undo them."""
    path = page.evaluate("S[+document.querySelector('#list .row[data-i]').dataset.i][F.path]")
    page.locator("#list .row [data-fav]").first.click()
    page.wait_for_timeout(300)
    assert page.evaluate(f"FAV.has({json.dumps(path)})")
    page.keyboard.press("Meta+z")
    page.wait_for_timeout(500)
    assert not page.evaluate(f"FAV.has({json.dumps(path)})")
    page.locator("#list .row [data-nope]").first.click()
    assert page.evaluate(f"TASTE.disliked.has({json.dumps(path)})")
    page.click("#actbtn")
    page.locator("#actpop [data-actu]").first.click()
    page.wait_for_timeout(300)
    assert not page.evaluate(f"TASTE.disliked.has({json.dumps(path)})")


def test_recategorize_and_undo_moves_the_file_back(site, page):
    i = page.evaluate("+document.querySelector('#list .row[data-i]').dataset.i")
    cat0, path0 = page.evaluate(f"[S[{i}][F.cat],S[{i}][F.path]]")
    page.evaluate(f"select({i},'list')")
    target = "Textures & Field" if cat0 != "Textures & Field" else "Pads & Atmospheres"
    page.select_option("#rcat", target)
    page.dispatch_event("#rcat", "change")
    page.click("#rsave")
    page.wait_for_function(f"S[{i}][F.cat]==={json.dumps(target)}", timeout=20000)
    moved = page.evaluate(f"S[{i}][F.path]")
    assert moved != path0 and (site["lib"] / moved).exists() and not (site["lib"] / path0).exists()
    page.keyboard.press("Escape")
    page.keyboard.press("Meta+z")
    page.wait_for_function(f"S[{i}][F.cat]==={json.dumps(cat0)}", timeout=20000)
    back = page.evaluate(f"S[{i}][F.path]")
    assert (site["lib"] / back).exists() and not (site["lib"] / moved).exists()


def test_goes_with_picks_coming_late_leave_the_sample_panel_alone(page):
    """The goes-with picks load after the list is up (Browser-partners.js). When they come, only that list in the
    sample panel is filled in: a category chosen and not saved yet stays, and so does its save button."""
    page.add_init_script("""(()=>{const ap=Node.prototype.appendChild;Node.prototype.appendChild=function(n){
      if(n&&n.tagName==='SCRIPT'&&String(n.src).includes('Browser-partners')){window.__partners=()=>ap.call(this,n);return n}
      return ap.call(this,n)}})()""")
    page.reload()
    page.wait_for_function("typeof S!=='undefined'&&document.querySelectorAll('#list .row[data-i]').length>=3&&!!window.__partners", timeout=120000)
    i = page.evaluate("+document.querySelector('#list .row[data-i]').dataset.i")
    page.evaluate(f"select({i},'list')")
    assert page.locator("#goload").count() == 1
    target = "Textures & Field" if page.evaluate(f"S[{i}][F.cat]") != "Textures & Field" else "Pads & Atmospheres"
    page.select_option("#rcat", target)
    assert page.is_visible("#rsave")
    page.evaluate("__partners()")
    page.wait_for_function("P_READY&&!document.getElementById('goload')", timeout=30000)
    assert page.is_visible("#rsave") and page.input_value("#rcat") == target and page.locator("#gowith").count() == 1


def test_keyboard_browsing(page):
    page.mouse.click(700, 5)  # focus the page, not a field
    page.keyboard.press("ArrowDown")
    first = page.evaluate("st.sel")
    assert first is not None and page.evaluate(f"players.has({first})")  # moving previews
    page.keyboard.press("j")
    second = page.evaluate("st.sel")
    assert second != first
    page.keyboard.press("k")
    assert page.evaluate("st.sel") == first
    path = page.evaluate(f"S[{first}][F.path]")
    page.keyboard.press("f")
    page.wait_for_timeout(300)
    assert page.evaluate(f"FAV.has({json.dumps(path)})")
    page.keyboard.press("f")  # and off again
    page.keyboard.press("x")
    assert page.evaluate(f"TASTE.disliked.has({json.dumps(path)})")
    page.keyboard.press("x")
    page.keyboard.press("Shift+?")
    assert page.is_visible("#khelp")
    page.keyboard.press("Shift+?")
    page.keyboard.press("Enter")
    page.wait_for_selector("#edprev", timeout=20000)


def test_velocity_flam_and_choke(page):
    _drums(page, ("Tom", "Hat Closed"))
    page.evaluate("SK.lanes[0].pads.forEach(p=>p.steps.fill(0));SK.lanes[0].pads[0].steps[0]=1;CRATE.drawSK()")
    step = "[data-dstep='0:0:0']"
    page.dispatch_event(step, "wheel", {"deltaY": 120})
    assert abs(page.evaluate("SK.lanes[0].pads[0].steps[0]") - 0.9) < 1e-6  # scroll down: 10% softer
    page.click("[data-dstep='0:1:2']", modifiers=["Alt"])
    assert page.evaluate("SK.lanes[0].pads[1].flams[2]") == 1 and page.evaluate("SK.lanes[0].pads[1].steps[2]") > 0
    # choke: the tom rings from step 0; the hat on step 2 in the same group cuts it off
    level = """(async(choke)=>{const l=SK.lanes[0];l.pads.forEach(p=>{p.choke=choke;p.flams=[]});l.pads[1].steps.fill(0);l.pads[1].steps[2]=1;l._choke=null;
        const L=CRATE.barLen(),ctx=new OfflineAudioContext(1,Math.ceil(L*44100),44100);CRATE.skBar(ctx,ctx.destination,l,0,0,L,null);
        const d=(await ctx.startRendering()).getChannelData(0),a=Math.floor(L/16*4*44100),b=Math.floor(L/16*8*44100);let s=0;for(let k=a;k<b;k++)s+=d[k]*d[k];return s})"""
    ringing = page.evaluate(level + "(0)")
    choked = page.evaluate(level + "(1)")
    assert choked < 0.2 * ringing, (choked, ringing)


@needs_live
def test_drum_midi_and_rack_export(site):
    import gzip
    import sqlite3
    import pretty_midi
    db = sqlite3.connect(site["lib"] / "_data" / "samples.sqlite")
    paths = [r[0] for r in db.execute("SELECT path FROM samples WHERE category='Percussion' AND subtype IN ('Kick','Snare','Hat Closed') LIMIT 3")]
    steps = lambda *on: [1 if j in on else 0 for j in range(16)]
    pads = [dict(path=paths[0], steps=steps(0, 8), choke=0), dict(path=paths[1], steps=steps(4, 12), flams=steps(12)),
            dict(path=paths[2], steps=steps(*range(0, 16, 2)), choke=1)]
    body = dict(name="UI drums", bpm=100, bars=1, swing=0.2, pads=pads, reveal=False)
    req = urllib.request.Request(site["base"] + "api/drums/export", method="POST", data=json.dumps(body).encode())
    r = json.load(urllib.request.urlopen(req, timeout=120))
    dest = site["root"] / "ableton" / "UI drums"
    pm = pretty_midi.PrettyMIDI(str(dest / r["midi"]))
    notes = pm.instruments[0].notes
    assert len(notes) == 2 + 3 + 8  # kick 2, snare 2 + a flam, hats 8
    assert {n.pitch for n in notes} == {36, 37, 38}
    adg = gzip.open(dest / "UI drums.adg").read().decode()
    assert '<ChokeGroup Value="1"' in adg


def test_slice_a_drum_loop_into_pads(page):
    i = idx(page, "s[F.id]==='drmloop'")
    page.evaluate(f"select({i},'list')")
    page.click("#sliceit")
    page.wait_for_function("SK.lanes[0]&&SK.lanes[0].type==='drums'&&SK.lanes[0].pads.length>=6&&SK.lanes[0].pads.every(p=>p.buf)", timeout=30000)
    on = page.evaluate("SK.lanes[0].pads.map(p=>p.steps.findIndex(v=>v>0))")
    assert set(on) <= set(range(16)) and {0, 2, 4, 6, 8, 10, 12, 14} <= set(on), on  # each hit on its own step
    assert page.evaluate("SK.lanes[0].pads.every(p=>p.label&&p.end>p.start)")


def test_arrangement_sections(page):
    """AB × 1 bar: a lane ticked only for B is silent in bar 1 and plays in bar 2; the bounce offers the whole song."""
    _drums(page, ("Kick",))
    page.evaluate("SK.lanes[0].pads[0].steps.fill(0);SK.lanes[0].pads[0].steps[0]=1;CRATE.drawSK()")
    page.fill("#skarr", "ab")
    page.dispatch_event("#skarr", "change")
    page.select_option("#sksec", "1")
    assert page.evaluate("SK.arr") == "AB"
    page.click("[data-sksec='0:A']")  # untick A: the drums play in B only
    assert page.evaluate("SK.lanes[0].secs") == "B"
    assert page.input_value("#skbars") == "2"
    energy = """(async()=>{const l=SK.lanes[0],L=CRATE.barLen(),ctx=new OfflineAudioContext(1,Math.ceil(2*L*44100),44100);
        for(let b=0;b<2;b++)CRATE.skBar(ctx,ctx.destination,l,b,b*L,L,null);const d=(await ctx.startRendering()).getChannelData(0),h=Math.floor(L*44100);
        let a=0,b=0;for(let k=0;k<h;k++){a+=d[k]*d[k];b+=d[h+k]*d[h+k]}return [a,b]})()"""
    a, b = page.evaluate(energy)
    assert a < 1e-6 and b > 0.01, (a, b)
    snap = json.loads(page.evaluate("JSON.stringify(JSON.parse(CRATE.skSnap()))"))
    assert snap["arr"] == "AB" and snap["sec"] == 1 and snap["lanes"][0]["secs"] == "B"


def test_a_long_loop_plays_from_its_own_section(page):
    """AB x 1 bar, a 2-bar loop ticked only for B: it starts at B's first bar (not only on bars counted from 0) and
    stops where B ends, so A stays silent."""
    got = page.evaluate("""(async()=>{const L=CRATE.barLen(),SR=44100,buf=new AudioBuffer({length:Math.ceil(2*L*SR),sampleRate:SR});
        buf.getChannelData(0).fill(0.5);SK.arr='AB';SK.sec=1;const l={type:'loop',i:0,buf,every:0,secs:'B'};
        const ctx=new OfflineAudioContext(1,Math.ceil(4*L*SR),SR);for(let b=0;b<4;b++)CRATE.skBar(ctx,ctx.destination,l,b,b*L,L,null);
        const d=(await ctx.startRendering()).getChannelData(0),h=Math.floor(L*SR),e=[0,0,0,0];
        for(let k=0;k<4*h;k++)e[Math.floor(k/h)]+=d[k]*d[k];SK.arr=null;return e.map(x=>x/h)})()""")
    assert got[0] < 1e-6 and got[2] < 1e-6, got   # A: silent
    assert got[1] > 0.1 and got[3] > 0.1, got     # B: the loop plays each time B comes round

def test_fits_my_track(site, page, tmp_path):
    """🎚 fits my track: a bounce's key and tempo are detected, results carry their reasons, and the track's key and
    tempo can become the project's. The file is only analysed (nothing is added to the library)."""
    import sqlite3
    A, D, E, Fs, Cs = 220.0, 293.66, 329.63, 369.99, 277.18
    bounce = _song([[A, Cs, E], [D, Fs, A], [E, A * 2 ** (8 / 12), 493.88 / 2], [A, Cs, E]], 440.0)
    f = tmp_path / "my bounce.wav"
    sf.write(f, bounce.T, SR)
    n0 = sqlite3.connect(site["lib"] / "_data" / "samples.sqlite").execute("SELECT COUNT(*) FROM samples").fetchone()[0]
    page.click("#mybtn")
    page.fill("#myIn", str(f))
    page.click("#myGo")
    page.wait_for_selector("#sbanner #myproj", timeout=120000)
    label = page.inner_text("#sbanner")
    assert "fits my bounce.wav" in label and "bpm" in label
    assert page.locator("#list .row[data-i] .meta span").first.inner_text().count("sounds like") == 1
    page.click("#myproj")
    key = page.evaluate("CRATE.PROJ.key")
    assert key and key in label
    n1 = sqlite3.connect(site["lib"] / "_data" / "samples.sqlite").execute("SELECT COUNT(*) FROM samples").fetchone()[0]
    assert n1 == n0


def test_why_this(site, page):
    """💡 why this? explains a sample's rank: where it stands, and the liked samples it sounds closest to."""
    paths = page.evaluate("[...document.querySelectorAll('#list .row[data-i]')].slice(0,4).map(r=>S[+r.dataset.i][F.path])")
    for p in paths[:3]:
        req = urllib.request.Request(site["base"] + "api/fav", method="POST", data=json.dumps(dict(path=p, on=True)).encode())
        urllib.request.urlopen(req, timeout=30)
    page.reload()
    page.wait_for_function("TASTE.loaded", timeout=120000)
    i = page.evaluate(f"byPath.get({json.dumps(paths[3])})")
    page.evaluate(f"select({i},'list')")
    page.click("#whybtn")
    page.wait_for_function("document.querySelector('#whybox b')", timeout=120000)
    txt = page.inner_text("#whybox")
    assert "In your" in txt and "sounds closest to what you liked" in txt
    page.locator("#whybox [data-go2]").first.click()  # a liked sample opens; the explanation follows it
    page.wait_for_function(f"st.sel!=={i}")
    page.wait_for_function("document.querySelector('#whybox b')", timeout=120000)


def test_build_a_kit_around_a_hit(page):
    """🥁 build a kit around this: the hit goes into the drum lane and the finder offers the rest of a kit."""
    i = idx(page, "s[F.cat]==='Percussion'&&s[F.sub]==='Kick'")
    page.evaluate(f"select({i},'list')")
    page.click("#kitaround")
    page.wait_for_function("SK.lanes[0]&&SK.lanes[0].type==='drums'&&SK.lanes[0].pads.length===1", timeout=30000)
    page.wait_for_selector(".dfrow [data-dfadd]", timeout=120000)
    page.locator(".dfrow").filter(has_text="Snare").first.locator("[data-dfadd]").first.click()
    page.wait_for_function("SK.lanes[0].pads.length===2", timeout=30000)


def test_scout_groups_inbox_and_filters(site, page):
    """🔭 Scout: full width, finds grouped by search, the daily inbox on top, playlists filtered, ✕ remembered."""
    import sqlite3
    urllib.request.urlopen(site["base"] + "api/ytscout", timeout=60).read()  # creates the table
    db = sqlite3.connect(site["lib"] / "_data" / "samples.sqlite")
    e = lambda k: (np.eye(512)[k] + 0.1).astype(np.float16).tobytes()
    rows = [("v1", "acapella test", "Singer - Song (Acapella)", 1.5, 1, 0, e(1)),
            ("v2", "acapella test", "Another (A Cappella)", 1.2, 0, 1, e(2)),
            ("v3", "acapella test", "2000s hits [playlist]", 1.9, 0, 1, e(3)),
            ("v4", "acapella test", "Third (Acapella)", 1.0, 0, 1, e(4))]
    for vid, q, t, sc, auto, seen, emb in rows:
        db.execute("""INSERT OR REPLACE INTO yt_scout(id, query, queries, url, title, channel, duration, views, score,
                      vocal, neg, taste, best_at, snippet, status, mode, emb, moments, auto, seen)
                      VALUES (?,?,?,?,?,'ch',200,10,?,0.5,0.1,0.2,30,'x.wav','scored','voice',?,?,?,?)""",
                   (vid, q, q, f"https://www.youtube.com/watch?v={vid}", t, sc, emb,
                    json.dumps([[30, "x.wav"], [50, "y.wav"]]), auto, seen))
    db.commit()
    page.evaluate("CRATE.setTab('Y')")
    page.wait_for_selector(".ygrp .yghead", timeout=30000)
    assert not page.locator("aside").is_visible()
    assert page.locator(".ygrp.inbox .yt").count() == 1
    page.locator(".ygrp.inbox .ymoms .play").nth(1).click()  # listening doesn't move a find out of the inbox
    page.wait_for_timeout(600)
    page.evaluate("CRATE.setTab('Y')")
    page.wait_for_selector(".ygrp.inbox .yt", timeout=30000)
    assert page.locator(".ygrp.inbox .yt").count() == 1
    grp = page.locator(".ygrp:not(.inbox)").filter(has_text="acapella test")
    assert grp.locator(".yt").count() == 2  # the playlist is filtered out
    assert grp.locator(".yt").first.locator(".ymoms .play").count() == 2
    assert "dismissed or filtered" in page.inner_text("#ytcount")
    grp.locator(".yt").filter(has_text="Another").locator("[data-ytskip]").click()
    page.wait_for_function("document.querySelectorAll('.ygrp:not(.inbox) .yt').length===1")
    assert db.execute("SELECT status FROM yt_scout WHERE id='v2'").fetchone()[0] == "skipped"
    assert db.execute("SELECT status FROM yt_scout WHERE id='v3'").fetchone()[0] == "filtered"
    page.click("[data-ytseen]")
    page.wait_for_function("!document.querySelector('.ygrp.inbox')")
    page.evaluate("CRATE.setTab('S')")
    assert page.locator("aside").is_visible()


def test_hold_a_pad_on_its_sustain_loop(page):
    """∞ hold: a sustained sample with a seamless loop plays and holds until stopped; a sketchpad lane can hold too."""
    i = page.evaluate("+Object.keys(CRATE.LOOPS).find(k=>S[k]&&S[k][F.kind]!=='loop')")
    assert i == i, "the test library should have at least one loopable pad"  # not NaN
    page.evaluate(f"select({i},'list')")
    page.click("#holdit")
    page.wait_for_function("players.has('hold')")
    page.click("#holdit")
    page.wait_for_function("!players.has('hold')")
    page.evaluate(f"CRATE.skAdd({i})")
    page.wait_for_function("SK.lanes.length&&SK.lanes[SK.lanes.length-1].state==='ok'", timeout=120000)
    page.evaluate("(()=>{const l=SK.lanes[SK.lanes.length-1];l.more=true;CRATE.drawSK()})()")
    page.locator("[data-skhold]").last.click()
    assert page.evaluate("(()=>{const l=SK.lanes[SK.lanes.length-1];const h=CRATE.laneHold(l);return l.hold&&l.every>=2&&!!h&&h.b>h.a})()")


def test_drum_takes_alternate(site, page):
    """🔁 takes: other hits of the same drum from the same song; hits cycle main, take 2, take 3… deterministically."""
    found = None
    for i in page.evaluate("S.map((s,i)=>i).filter(i=>S[i][F.cat]==='Percussion'&&S[i][F.kind]==='oneshot')"):
        p = page.evaluate(f"S[{i}][F.path]")
        t = json.loads(urllib.request.urlopen(site["base"] + "api/drums/takes?path=" + urllib.parse.quote(p), timeout=30).read())
        if t["takes"]:
            found = i
            break
    assert found is not None, "the test library should have a drum hit with another take in its song"
    page.evaluate(f"CRATE.drumAdd({found},{{quiet:true}})")
    page.wait_for_function("SK.lanes.some(l=>l.type==='drums'&&l.state==='ok')", timeout=120000)
    page.locator("[data-dtakes]").first.click()
    page.wait_for_function("(()=>{const l=SK.lanes.find(l=>l.type==='drums');return l.pads[0].tk&&l.pads[0].tk.length>0})()", timeout=30000)
    seq = page.evaluate("""(()=>{const l=SK.lanes.find(l=>l.type==='drums'),p=l.pads[0];p.steps=new Array(32).fill(0);[0,4,8,12].forEach(k=>p.steps[k]=1);
      const out=[];for(let bar=0;bar<2;bar++)for(const k of [0,4,8,12]){const t=CRATE.drumTake(l,p,k,bar);out.push(t?t.path:'main')}return out})()""")
    n = page.evaluate("SK.lanes.find(l=>l.type==='drums').pads[0].tk.length") + 1
    assert seq[0] == "main" and len(set(seq)) == n and seq[n] == "main"  # cycles through every take, then repeats


def test_drum_takes_pin_shuffle_and_make_main(site, page):
    """Takes: ⇧-click pins a step to one take, "shuffled" is a seeded shuffle bag the export reproduces exactly, and ★
    makes a take the main hit."""
    from digitalcrate.drumexport import take_idx
    for n in (2, 3, 4):  # the page and the exporter pick the same take for every hit
        js = page.evaluate(f"[...Array(60).keys()].map(h=>CRATE.takeIdx({{order:'shuffle',seed:777}},h,0,{n}))")
        assert js == [take_idx(dict(order="shuffle", seed=777), h, 0, n) for h in range(60)]
        if n > 2:
            assert all(a != b for a, b in zip(js, js[1:])) and set(js) == set(range(n))
    found = None
    for i in page.evaluate("S.map((s,i)=>i).filter(i=>S[i][F.cat]==='Percussion'&&S[i][F.kind]==='oneshot')"):
        p = page.evaluate(f"S[{i}][F.path]")
        t = json.loads(urllib.request.urlopen(site["base"] + "api/drums/takes?path=" + urllib.parse.quote(p), timeout=30).read())
        if t["takes"]:
            found = i
            break
    assert found is not None
    page.evaluate(f"CRATE.drumAdd({found},{{quiet:true}})")
    page.wait_for_function("SK.lanes.some(l=>l.type==='drums'&&l.state==='ok')", timeout=120000)
    page.locator("[data-dtakes]").first.click()
    page.wait_for_function("(()=>{const l=SK.lanes.find(l=>l.type==='drums');return l.pads[0].tk&&l.pads[0].tk.length>0})()", timeout=30000)
    page.evaluate("(()=>{const p=SK.lanes.find(l=>l.type==='drums').pads[0];p.steps=new Array(32).fill(0);[0,4,8,12].forEach(k=>p.steps[k]=1);CRATE.drawSK()})()")
    st = page.locator('[data-dstep$=":0:4"]').first
    st.click(modifiers=["Shift"])
    st.click(modifiers=["Shift"])  # auto -> main -> take 2
    assert page.locator('[data-dstep$=":0:4"]').first.get_attribute("data-pin") == "2"
    seq = page.evaluate("""(()=>{const l=SK.lanes.find(l=>l.type==='drums'),p=l.pads[0];const out=[];for(let bar=0;bar<3;bar++){const t=CRATE.drumTake(l,p,4,bar);out.push(t?t.path:'main')}return out})()""")
    t2 = page.evaluate("SK.lanes.find(l=>l.type==='drums').pads[0].takes[0]")
    assert seq == [t2] * 3  # pinned: every pass
    # ★ make take 2 the main hit
    old = page.evaluate("SK.lanes.find(l=>l.type==='drums').pads[0].path")
    page.locator("[data-dtkmain]").first.click()  # the takes row shows under the pad once takes are on
    page.wait_for_function(f"(()=>{{const p=SK.lanes.find(l=>l.type==='drums').pads[0];return p.path==={json.dumps(t2)}&&p.buf}})()", timeout=30000)
    p = page.evaluate("(()=>{const p=SK.lanes.find(l=>l.type==='drums').pads[0];return {takes:p.takes,pin:p.pins[4]}})()")
    assert p["takes"][0] == old and p["pin"] == 1  # the pin follows its recording, now the main one
    # shuffled is in the saved state
    page.select_option("[data-dtkord]", "shuffle")
    assert page.evaluate("JSON.parse(CRATE.skSnap()).lanes.find(l=>l.type==='drums').pads[0].order") == "shuffle"
    # each pad row stays on one line (✕ doesn't wrap)
    tops = page.evaluate("[...document.querySelector('.drow').children].map(e=>Math.round(e.getBoundingClientRect().top+e.getBoundingClientRect().height/2))")
    assert max(tops) - min(tops) <= 4, tops


def test_pad_solo_hears_only_that_pad(page):
    """S on a drum pad: only that pad plays, and the other lanes go quiet too."""
    i = page.evaluate("S.findIndex(s=>s[F.cat]==='Percussion'&&s[F.kind]==='oneshot')")
    page.evaluate(f"CRATE.drumAdd({i},{{quiet:true}})")
    page.wait_for_function("SK.lanes.some(l=>l.type==='drums'&&l.state==='ok')", timeout=120000)
    page.locator("[data-dsolo]").first.click()
    assert page.evaluate("SK.lanes.find(l=>l.type==='drums').pads[0].solo") is True
    assert page.evaluate("CRATE.laneSolo(SK.lanes.find(l=>l.type==='drums'))") is True
    assert page.locator("[data-dsolo]").first.get_attribute("class").split().count("on") == 1
    page.locator("[data-dsolo]").first.click()
    assert page.evaluate("CRATE.laneSolo(SK.lanes.find(l=>l.type==='drums'))") is False


def test_playable_pad_for_live(site, page):
    """🎹 playable: a Simpler preset tuned to the sample's chord, its loop in the WAV, and its chords as MIDI."""
    import gzip, re
    i = page.evaluate("S.findIndex(s=>['Pads & Atmospheres','Strings & Orchestral','Chords & Keys'].includes(s[F.cat])&&s[F.kind]!=='oneshot')")
    assert i >= 0
    page.evaluate(f"select({i},'list')")
    page.wait_for_selector("#playit")
    page.evaluate("window._t=[];const o=toast;toast=(m,...a)=>{_t.push(String(m));return o(m,...a)}")
    page.route("**/api/pad/playable", lambda route: route.continue_(post_data=json.dumps({**json.loads(route.request.post_data), "reveal": False})))
    page.click("#playit")
    page.wait_for_function("_t.some(m=>m.includes('Playable pads')||m.includes('failed'))", timeout=120000)
    msg = page.evaluate("_t.find(m=>m.includes('Playable pads')||m.includes('failed'))")
    assert "Playable pads" in msg, msg
    d = site["root"] / "ableton" / "Playable pads"
    mids, advs = list(d.glob("*chords.mid")), list(d.glob("*.adv"))
    assert list(d.glob("*.wav"))
    try:
        import madmom  # noqa: F401  (the chords clip needs the chord recognizer; without it the instrument still works)
        assert mids
    except ImportError:
        pass
    if advs:  # Live installed: the preset's root key is the chord's root
        x = gzip.open(advs[0]).read().decode()
        assert re.search(r'<RootKey Value="(\d+)"', x)


def test_tab_survives_refresh(page):
    page.click("#tabC")
    page.reload()
    page.wait_for_function("typeof st!=='undefined'&&st.tab==='C'", timeout=30000)
    assert "on" in page.locator("#tabC").get_attribute("class").split()
    page.click("#tabS")  # leave it where the other tests expect it


def test_playback_progress_shows(page):
    """While a sample plays: a thin bar on the now-playing strip and a playhead on its waveform."""
    page.evaluate("CRATE.setTab('S')")
    page.locator(".row [data-play]").first.click()
    page.wait_for_function("document.querySelector('#npbar')&&parseFloat(document.querySelector('#npbar').style.width)>0", timeout=20000)
    page.wait_for_function("document.querySelector('.row svg.wave .phl')", timeout=10000)
    page.evaluate("stopAll()")
    page.wait_for_function("!document.querySelector('svg.wave .phl')", timeout=10000)


def test_search_from_crate_and_by_id(page):
    """Typing in search on another tab shows the samples; an id finds its sample even if filters would hide it."""
    sid, cat = page.evaluate("[S[3][F.id],S[3][F.cat]]")
    other = page.evaluate(f"CATS.find(c=>c!=={json.dumps(cat)})")
    page.click("#tabC")
    page.fill("#search", sid)
    page.wait_for_function("st.tab==='S'", timeout=5000)
    page.evaluate(f"st.cats=new Set([{json.dumps(other)}]);render()")  # a category filter that would hide it
    page.wait_for_function(f"document.querySelectorAll('#list .row').length===1&&document.querySelector('#list .row').dataset.i==='3'", timeout=5000)
    page.fill("#search", "")
    page.evaluate("st.cats=new Set();render()")


def test_now_playing_does_not_move_the_page(page):
    """Starting and stopping playback never shifts the list (the now-playing strip floats over it)."""
    page.evaluate("CRATE.setTab('S')")
    row = page.locator("#list .row").nth(1)
    # let the list settle first (takes tags and fresh scores arrive just after the page loads and redraw it)
    y0, same = row.bounding_box()["y"], 0
    for _ in range(40):
        page.wait_for_timeout(250)
        y = row.bounding_box()["y"]
        same = same + 1 if abs(y - y0) < 0.5 else 0
        y0 = y
        if same >= 6:
            break
    page.locator("#list .row [data-play]").first.click()
    page.wait_for_function("!document.querySelector('#np').hidden", timeout=10000)
    y1 = row.bounding_box()["y"]
    page.evaluate("stopAll()")
    page.wait_for_function("document.querySelector('#np').hidden", timeout=10000)
    y2 = row.bounding_box()["y"]
    assert abs(y1 - y0) < 1 and abs(y2 - y0) < 1, (y0, y1, y2)


def test_recommendations_updated_only_when_the_list_changes(page):
    """Fresh taste scores that don't change the top of the list don't show "recommendations updated"."""
    page.evaluate("CRATE.setTab('S')")
    page.wait_for_function("TASTE.loaded", timeout=30000)
    page.evaluate("$('refresh').hidden=true")
    page.evaluate("loadTaste()")
    page.wait_for_timeout(1500)
    assert page.evaluate("$('refresh').hidden") is True


def test_plays_record_where_they_came_from(site, page):
    """A play from the crate's wildcards is logged with that source (for "where your stars come from")."""
    import sqlite3
    page.click("#tabC")
    page.wait_for_selector("#list .kit")
    b = page.locator("#list .kit").nth(1).locator("[data-play]").first
    if not b.count():
        b = page.locator("#list .kit").first.locator("[data-play]").first
    want = "crate · wildcards" if page.locator("#list .kit").nth(1).locator("[data-play]").count() else "crate · for you"
    b.click()
    page.wait_for_timeout(600)
    page.evaluate("stopAll()")
    db = sqlite3.connect(site["lib"] / "_data" / "samples.sqlite")
    for _ in range(20):  # the event is sent in the background
        ctx = [r[0] for r in db.execute("SELECT context FROM events WHERE type='listen' AND context IS NOT NULL")]
        if any(json.loads(c).get("src") == want for c in ctx):
            break
        page.wait_for_timeout(250)
    page.click("#tabS")
    assert any(json.loads(c).get("src") == want for c in ctx), ctx


CONTRAST = """el=>{const rgb=c=>c.match(/[\\d.]+/g).map(Number),lum=c=>{const [r,g,b]=rgb(c).slice(0,3).map(v=>{v/=255;return v<=0.03928?v/12.92:((v+0.055)/1.055)**2.4});return 0.2126*r+0.7152*g+0.0722*b};
  let p=el,bg=null;while(p&&!bg){const b=getComputedStyle(p).backgroundColor,a=rgb(b);if(a.length<4||a[3]>0.99)bg=b;p=p.parentElement}
  const a=lum(getComputedStyle(el).color),b=lum(bg);return (Math.max(a,b)+0.05)/(Math.min(a,b)+0.05)}"""


def test_links_can_be_read(page):
    """Links with no color of their own take one from the page's palette, not the browser's blue on near-black, and
    show it when they are pointed at or focused. Links that set their own color keep it."""
    page.wait_for_function("P_READY")
    i = idx(page, "s[F.cat]==='Percussion'")
    page.evaluate(f"select({i},'list')")
    links = page.locator("#detail a")
    assert links.count() >= 1                                                       # this track (· this album · everything by)
    page.mouse.move(5, 5)
    for k in range(links.count()):
        assert links.nth(k).evaluate(CONTRAST) >= 4.5, links.nth(k).inner_text()
    assert page.locator("#setbtn").evaluate(CONTRAST) >= 4.5
    color = "el=>getComputedStyle(el).color"
    was = links.first.evaluate(color)
    links.first.hover()
    assert links.first.evaluate(color) != was and links.first.evaluate(CONTRAST) >= 4.5
    page.mouse.move(5, 5)
    page.locator("#rsub").focus()
    page.keyboard.press("Tab")                                                      # on to the first link, by keyboard
    assert page.evaluate("[document.activeElement.tagName,getComputedStyle(document.activeElement).outlineStyle]") == ["A", "solid"]
    page.click("#tabA")
    ink = page.evaluate("getComputedStyle(document.body).color")
    assert page.locator(".aname").first.evaluate(color) == ink


def test_takes_and_badges_sit_with_the_samples_own_facts(page):
    """What is added to the sample panel about the sample itself goes under its name and its facts, never into the
    first partner's row, whether or not the goes-with picks are there yet."""
    i = page.evaluate("S.findIndex((s,i)=>CRATE.takesOf(i).length>1)")
    assert i >= 0
    page.wait_for_function("P_READY")
    # the picks still on their way, then landed (goFill), then a panel drawn with them
    page.evaluate(f"D.sections={{...(D.sections||{{}}),{i}:'outro'}};D.chords={{...(D.chords||{{}}),{i}:['Am','F']}};CRATE.GRAINY.add({i});P_READY=false;select({i},'list')")
    where = """(()=>{const t=$('tkbox'),d=$('dmeta');return {n:document.querySelectorAll('#tkbox').length,under:t.previousElementSibling.className,
      top:t.parentElement.id,inRow:!!document.querySelector('#gowith #tkbox,.prow #tkbox,#gowith .secb,#gowith .grb,#vars .secb,#vars .grb'),
      badges:[...d.children].map(b=>b.className),after:d.previousElementSibling.className}})()"""
    want = dict(n=1, under="path", top="detail", inRow=False, badges=["badge grb", "badge chb", "badge secb"], after="big")
    assert page.evaluate(where) == want
    page.evaluate("P_READY=true;goFill()")
    assert page.evaluate(where) == want
    pairs, saves = page.evaluate("['[data-pair]','[data-savepair]'].map(s=>document.querySelectorAll('#gowith '+s).length)")
    assert pairs == saves > 0                                                       # each partner's ＋ and 💾, on late picks too
    page.evaluate(f"select({i},'list')")
    assert page.evaluate(where) == want


ROWS = """(()=>{const tops=[];['.tabs>button','.acts>button','.find>*','#cats>button','#projbar>*'].forEach(s=>document.querySelectorAll(s).forEach(e=>{const r=e.getBoundingClientRect();
    if(r.width&&r.height)tops.push(r.top+r.height/2)}));
  const rows=[];tops.sort((a,b)=>a-b).forEach(y=>{if(!rows.length||y-rows[rows.length-1]>12)rows.push(y)});
  const m=document.querySelector('main').getBoundingClientRect();
  return {rows:rows.length,listTop:m.top,wide:document.documentElement.scrollWidth-innerWidth,
    cut:[...document.querySelectorAll('.acts>button,.find>*,.tabs>button,#projbar>*')].filter(e=>e.getClientRects().length&&e.getBoundingClientRect().right>innerWidth).map(e=>e.id),
    list:[...document.querySelectorAll('#list .row')].filter(r=>{const b=r.getBoundingClientRect();return b.top>=m.top-1&&b.bottom<=innerHeight+1}).length}})()"""


def test_the_header_leaves_room_for_the_list(page):
    """Tabs, search and filters, categories, project: four rows, with every control in them, and the list below."""
    page.evaluate("document.getElementById('q').value=0;st.excl=new Set();st.shown=200;render()")
    page.evaluate("$('secsel').hidden=$('refresh').hidden=false")                   # (there with sections found; with new picks)
    assert page.evaluate("filtered().length") >= 12
    for w, h in ((1440, 810), (1280, 800), (1920, 1080)):
        page.set_viewport_size({"width": w, "height": h})
        got = page.evaluate(ROWS)
        assert got["rows"] <= 4 and got["listTop"] < 170 and got["wide"] <= 0 and not got["cut"], (w, got)
        if (w, h) == (1440, 810):                                                   # (rows take their height once they are drawn)
            page.wait_for_function(ROWS + ".list>=12", timeout=10000)
    for i in ("addsrc", "expbtn", "mcbtn", "midibtn", "search", "sndbtn", "refbtn", "mybtn", "sort", "since", "secsel", "wsel", "grp",
              "stop", "skbtn", "pjkey"):
        assert page.is_visible("#" + i), i
    page.click("#addsrc")
    assert page.is_visible("#srcIn")
    page.click("#modalBody [data-close]")
    for w in (1100, 900):                                                           # narrower: more rows, nothing out of reach
        page.set_viewport_size({"width": w, "height": 800})
        got = page.evaluate(ROWS)
        assert got["wide"] <= 0 and not got["cut"], (w, got)


def test_the_sketchpad_resizes_and_never_covers_the_list(page):
    """The sketchpad takes a share of the window, below the list. Its top edge drags (and moves with the arrow keys), the
    height is kept, a double-click resets it, and the list's last row can always be scrolled clear of it."""
    page.set_viewport_size({"width": 1440, "height": 810})
    page.evaluate("localStorage.removeItem('dcSketchH');document.getElementById('q').value=0;st.excl=new Set();render()")
    _drums(page, ("Kick", "Snare", "Tom"))
    for i in page.evaluate("S.map((s,i)=>i).filter(i=>S[i][F.cat]!=='Percussion').slice(0,3)"):
        page.evaluate(f"CRATE.skAdd({i})")
    page.wait_for_function("SK.lanes.length===4&&SK.lanes.every(l=>l.state==='ok')", timeout=60000)
    height = lambda: page.evaluate("$('sk').getBoundingClientRect().height")
    edge = lambda: page.evaluate("(r=>[r.left+r.width/2,r.top+r.height/2])($('sksize').getBoundingClientRect())")

    def clear():
        page.evaluate("(m=>m.scrollTop=m.scrollHeight)(document.querySelector('main'))")
        page.wait_for_function("(()=>{const r=[...document.querySelectorAll('#list .row')].pop().getBoundingClientRect();return r.top>=document.querySelector('main').getBoundingClientRect().top&&r.bottom<=$('sk').getBoundingClientRect().top})()",
                               timeout=5000)
        assert page.evaluate("(()=>{const r=[...document.querySelectorAll('#list .row')].pop(),b=r.getBoundingClientRect();return r.contains(document.elementFromPoint(b.left+b.width/2,b.bottom-3))})()")

    def drag(dy):
        x, y = edge()
        page.mouse.move(x, y); page.mouse.down(); page.mouse.move(x, y + dy / 2); page.mouse.move(x, y + dy); page.mouse.up()

    h0 = height()
    assert h0 <= 0.4 * 810 and page.evaluate("$('sk').scrollHeight>$('sk').clientHeight")
    clear()
    page.evaluate("$('sk').scrollTop=60")                                           # its lanes scroll, its header stays
    assert page.evaluate("Math.abs($('skplay').getBoundingClientRect().top-$('sk').getBoundingClientRect().top)<20")
    drag(-80)
    assert abs(height() - h0 - 80) <= 2
    clear()
    drag(-2000)                                                                     # as far as it goes: the list keeps some room
    assert page.evaluate("document.querySelector('main').getBoundingClientRect().height") >= 150
    clear()
    drag(200)
    h1 = height()
    sel = page.evaluate("st.sel")
    page.focus("#sksize")
    page.keyboard.press("ArrowUp")
    assert abs(height() - h1 - 20) <= 2 and page.evaluate("st.sel") == sel           # (not a move through the list)
    page.keyboard.press("ArrowDown")
    assert abs(height() - h1) <= 2
    page.fill("#skname", "kept")   # (a change to keep: on a warm page the lanes can be in before the sketch's first look, and count as none)
    page.wait_for_function("(d=>d.includes('drums')&&d.includes('kept'))(localStorage.getItem('atlasSketchDraft')||'')", timeout=10000)
    page.reload()
    page.wait_for_function("typeof S!=='undefined'&&window.SK&&SK.lanes.length===4", timeout=30000)
    if not page.evaluate("SK.open"):
        page.click("#skbtn")
    assert abs(height() - h1) <= 2
    page.mouse.dblclick(*edge())
    assert page.evaluate("localStorage.getItem('dcSketchH')") is None and height() <= 0.4 * 810
    page.click("#skhide")
    assert not page.is_visible("#sk") and not page.is_visible("#sksize")


def test_the_count_says_the_taste_model_is_loading(page):
    """Before the taste model's answer arrives, the count line says so, not "0 ratings"; if it never comes, that."""
    # (the page's own requests wait until the test lets them go)
    page.add_init_script("""(()=>{const f=window.fetch;window.LETGO=new Promise(r=>window.letgo=r);
        window.fetch=(u,...a)=>String(u).startsWith('api/taste?')?window.LETGO.then(()=>f(u,...a)):f(u,...a)})()""")
    page.reload()
    page.wait_for_function("typeof S!=='undefined'&&document.querySelectorAll('#list .row').length>=3", timeout=60000)
    assert "taste model: loading" in page.inner_text("#count")
    page.evaluate("letgo()")
    page.wait_for_function("TASTE.loaded&&/taste model: \\d+ ratings/.test($('count').textContent)", timeout=120000)
    page.route("**/api/taste?*", lambda r: r.abort())
    page.reload()
    page.wait_for_function("window.letgo&&typeof S!=='undefined'")
    page.evaluate("letgo()")
    page.wait_for_function("$('count')&&$('count').textContent.includes('taste model: not available')", timeout=60000)


def test_alternate_takes_play_through(page):
    """🔁 takes: a tag on the row, the list in the sample panel, play all, and T for the next take."""
    page.evaluate("CRATE.setTab('S')")
    i = page.evaluate("S.findIndex((s,i)=>CRATE.takesOf(i).length>1)")
    assert i >= 0, "the test library's drum hits (three of each kind in one song) should group as takes"
    g = page.evaluate(f"CRATE.takesOf({i})")
    page.fill("#search", page.evaluate(f"S[{i}][F.id]"))
    page.wait_for_selector(f'#list .row[data-i="{i}"] [data-takes]')
    page.click(f'#list .row[data-i="{i}"] [data-takes]')   # plays through the takes, the first one first
    page.wait_for_function(f"players.has({g[0]})", timeout=10000)
    page.wait_for_function(f"players.has({g[1]})", timeout=20000)   # ... then the next, on its own
    page.evaluate("stopAll()")
    page.evaluate(f"select({i},'list')")
    page.wait_for_selector("#tkbox")
    assert page.locator("#tkbox .prow").count() == len(g)
    page.keyboard.press("t")
    nxt = g[(g.index(i) + 1) % len(g)]
    page.wait_for_function(f"st.sel==={nxt}", timeout=5000)
    page.evaluate("stopAll()")
    page.fill("#search", "")


def test_editor_selection_sticks_to_bars_and_knobs_need_a_real_grab(page):
    """Dragging a selection in the editor: its length sticks at whole bars; a click near (not on) a fade knob selects."""
    page.evaluate("CRATE.setTab('S')")
    i = page.evaluate("S.findIndex(s=>s[F.kind]==='loop'&&s[F.bpm]>0&&s[F.dur]>240/s[F.bpm]*1.6)")
    if i < 0:  # no loop long enough: a free sample against the project tempo
        i = page.evaluate("S.findIndex(s=>s[F.dur]>5)")
        page.evaluate("PROJ.bpm=120")
    page.evaluate(f"select({i},'list')")
    page.evaluate(f"openEditor({i})")
    page.wait_for_function("ED&&ED.buf&&document.querySelector('#edc')", timeout=30000)
    box = page.locator("#edc").bounding_box()
    bar, dur = page.evaluate("edBar()"), page.evaluate("ED.buf.duration")
    assert bar > 0 and dur > bar * 1.5
    x = lambda t: box["x"] + t / dur * box["width"]
    fi0 = page.evaluate("+$('edfi').value")
    # near the left edge, below the knob: starts a selection, the fade stays as it was
    page.evaluate("$('edsnap').checked=false")
    t0 = 0.15 * dur   # well clear of the edges (within 7 px of one, a drag moves that edge instead)
    page.mouse.move(x(t0), box["y"] + 60)
    page.mouse.down()
    page.mouse.move(x(t0 + bar) + 5, box["y"] + 60, steps=8)   # 5 px past one bar: sticks to exactly one
    page.mouse.up()
    a, b = page.evaluate("ED.sel")
    assert abs((b - a) - bar) < 0.002, (a, b, bar)
    assert "1 bar" in page.inner_text("#edsel")
    assert page.evaluate("+$('edfi').value") == fi0
    # a click 20 px down, right by the fade-in knob, is not a knob grab
    page.mouse.move(x(a) + 6, box["y"] + 22)
    page.mouse.down()
    page.mouse.move(x(a) + 80, box["y"] + 22, steps=4)
    page.mouse.up()
    assert page.evaluate("+$('edfi').value") <= max(fi0, 10)
    page.keyboard.press("Escape")


def test_lane_trim_sticks_to_bars(page):
    """Dragging a part of a sketchpad lane: its length sticks at whole bars of the project."""
    i = page.evaluate("S.findIndex(s=>s[F.cat]!=='Percussion'&&s[F.dur]>6)")
    assert i >= 0
    n0 = page.evaluate("SK.lanes.length")
    page.evaluate(f"CRATE.skAdd({i})")
    page.wait_for_function(f"SK.lanes.length>{n0}&&SK.lanes[SK.lanes.length-1].state==='ok'", timeout=120000)
    k = page.evaluate("SK.lanes.length-1")
    c = page.locator(f'[data-skw="{k}"]')
    c.scroll_into_view_if_needed()
    box = c.bounding_box()
    dur, bar = page.evaluate(f"SK.lanes[{k}].buf.duration"), page.evaluate("CRATE.barLen()")
    assert dur > bar * 1.2
    x = lambda t: box["x"] + t / dur * box["width"]
    t0 = 0.15 * dur   # well clear of the edges
    page.mouse.move(x(t0), box["y"] + 15)
    page.mouse.down()
    page.mouse.move(x(t0 + bar) + 4, box["y"] + 15, steps=8)   # 4 px past one bar
    page.mouse.up()
    a, b = page.evaluate(f"SK.lanes[{k}].trim")
    assert abs((b - a) * dur - bar) < 0.003, ((b - a) * dur, bar)
    assert "1 bar" in page.locator(".lane .meta").last.inner_text()


STEM_SONGS = r'''
import json, numpy as np, soundfile as sf
from digitalcrate import stems, config as C
SR = C.SR
for tid, bpm, pc in ((901, 100, 0), (902, 110, 2), (903, 92, 7)):
    d = stems.DIR / f"t{tid}"; d.mkdir(parents=True, exist_ok=True)
    bar, nb = 240.0 / bpm, 16
    t = np.arange(int(nb * bar * SR)) / SR
    tone = lambda f: (0.25 * np.sin(2 * np.pi * f * t)).astype(np.float32)
    click = (0.5 * (np.modf(t / (bar / 4))[0] < 0.02) * np.sin(2 * np.pi * 90 * t)).astype(np.float32)
    root = 220 * 2 ** ((pc - 9) / 12)
    parts = dict(drums=click, bass=tone(root / 2), vocals=tone(root * 2), other=tone(root) + tone(root * 1.26) + tone(root * 1.5))
    for k, y in parts.items():
        sf.write(str(d / f"{k}.flac"), np.stack([y, y]).T, SR, format="FLAC", subtype="PCM_16")
    ch = np.zeros(12); ch[[pc, (pc + 4) % 12, (pc + 7) % 12]] = 1; ch /= np.linalg.norm(ch)
    e = np.zeros((4, 512), np.float16); e[:, tid % 512] = 1; np.save(d / "emb.npy", e)
    (d / "meta.json").write_text(json.dumps(dict(track=tid, artist=f"Stem Artist {tid}", title="Song", bpm=bpm, pc=pc,
        scale="major", camelot="8B", bars=[round(b * bar, 4) for b in range(nb + 1)], act={k: [1.0] * nb for k in stems.STEMS},
        chroma=[ch.round(3).tolist()] * nb, stems=list(stems.STEMS), separated=False)))
print("STEMS OK")
'''


def test_stem_mixer_deals_plays_and_learns(site, page):
    """🎛 Mashup: prepared songs, 🎲 all fills the slots with parts rendered to the tempo, they loop in sync, and a
    rating is logged."""
    # three prepared songs written straight into the test library (the beat tracker doesn't take the synthetic songs)
    r = subprocess.run([sys.executable, "-c", STEM_SONGS], env=site["env"], capture_output=True, text=True)
    assert "STEMS OK" in r.stdout, r.stderr[-2000:]
    n = json.load(urllib.request.urlopen(urllib.request.Request(site["base"] + "api/stems/library", data=b"{}", method="POST")))["n"]
    assert n == 3
    page.click("#tabM")
    page.wait_for_selector("#mxall")
    page.fill("#mxbpm", "100")
    page.dispatch_event("#mxbpm", "change")
    page.click("#mxall")
    page.wait_for_function("CRATE.MX.on&&Object.values(CRATE.MX.slots).some(p=>p&&p.buf)", timeout=90000)
    slots = page.evaluate("Object.fromEntries(Object.entries(CRATE.MX.slots).map(([k,p])=>[k,{n:p.n,dur:p.buf?p.buf.duration:0,track:p.track}]))")
    for k, p in slots.items():
        if p["dur"]:
            assert abs(p["dur"] - p["n"] * 2.4) < 0.01, (k, p)   # n bars at 100 bpm, whatever the song's tempo
    stem = next(k for k, p in slots.items() if p["dur"])
    page.evaluate(f"CRATE.TR.setLoop('{stem}',CRATE.MX.slots['{stem}'].bar0,2)")
    page.wait_for_function(f"CRATE.MX.slots['{stem}'].buf&&Math.abs(CRATE.MX.slots['{stem}'].buf.duration-4.8)<0.01", timeout=120000)
    page.click("#mxup")
    page.wait_for_function("CRATE.MX.rated>0", timeout=10000)
    # the waveform and its play line
    page.wait_for_function(f"(()=>{{const b=document.querySelector('[data-mxwave=\"{stem}\"]');return b&&b.querySelector('canvas').width>50&&getComputedStyle(b.querySelector('i')).display==='block'}})()", timeout=10000)
    # ↶ goes back to the part a slot held before a 🎲, ↷ forward again
    before = page.evaluate(f"[CRATE.MX.slots['{stem}'].track,CRATE.MX.slots['{stem}'].bar0]")
    page.click(f'[data-mxroll="{stem}"]')
    page.wait_for_function(f"(()=>{{const p=CRATE.MX.slots['{stem}'];return p&&p.buf&&!p._loading&&(p.track!=={before[0]}||p.bar0!=={before[1]})}})()", timeout=120000)
    after = page.evaluate(f"[CRATE.MX.slots['{stem}'].track,CRATE.MX.slots['{stem}'].bar0]")
    page.click(f'[data-mxhist="{stem}:-1"]')
    page.wait_for_function(f"(()=>{{const p=CRATE.MX.slots['{stem}'];return p.track==={before[0]}&&p.bar0==={before[1]}&&p.buf&&!p._loading}})()", timeout=120000)
    page.click(f'[data-mxhist="{stem}:1"]')
    page.wait_for_function(f"(()=>{{const p=CRATE.MX.slots['{stem}'];return p.track==={after[0]}&&p.bar0==={after[1]}&&p.buf&&!p._loading}})()", timeout=120000)
    # Use the C bass at its original pitch. A key-shifted deal can move a bass above the sub-bass cutoff.
    page.select_option("#mxkey", "C")
    _roll(page, "bass", 901)
    page.wait_for_function("CRATE.MX.slots.bass.sub>=0.85&&CRATE.MX.slots.bass.harm===1")
    assert "sub-bass" in page.locator('[data-mxrow="bass"] .mxsrc').inner_text()
    # the list of prepared songs, and a stem button that puts a song straight into a slot of that kind
    page.click("#mxsongs summary")
    page.wait_for_function("document.querySelectorAll('#mxsongs .mxsong').length===3", timeout=10000)
    page.evaluate("window._since=Object.fromEntries(Object.entries(CRATE.MX.slots).map(([id,p])=>[id,p&&p.since]))")
    page.click('[data-mxput="drums:903"]')
    # (the slot may already hold that song from the dice: wait for the part that was just put in, not just for the song)
    page.wait_for_function("Object.entries(CRATE.MX.slots).some(([id,p])=>CRATE.MX.roles[id]==='drums'&&p&&p.track===903&&p.buf&&!p._loading&&p.since!==window._since[id])", timeout=120000)
    page.wait_for_timeout(400)
    # ⇄ steps to another stretch of the same stem in the same song
    b0, tr = page.evaluate(f"[CRATE.MX.slots['{stem}'].bar0,CRATE.MX.slots['{stem}'].track]")
    _more(page, stem)
    page.click(f'[data-mxalt="{stem}"]')
    page.wait_for_function(f"CRATE.MX.slots['{stem}'].bar0!=={b0}&&CRATE.MX.slots['{stem}'].buf&&!CRATE.MX.slots['{stem}']._loading", timeout=120000)
    assert page.evaluate(f"CRATE.MX.slots['{stem}'].track") == tr and page.evaluate(f"CRATE.MX.slots['{stem}'].alt[1]") >= 2
    # ✕ takes a part out; 🔍 puts a chosen song in
    _more(page, stem)
    page.click(f'[data-mxdel="{stem}"]')
    page.wait_for_function(f"!CRATE.MX.slots['{stem}']", timeout=10000)
    _more(page, stem)
    page.click(f'[data-mxfind="{stem}"]')
    page.fill("#mxq", "Stem Artist 902")
    page.wait_for_selector(f'[data-mxsong="{stem}:902"]')
    page.keyboard.press("Enter")
    page.wait_for_function(f"CRATE.MX.slots['{stem}']&&CRATE.MX.slots['{stem}'].track===902&&CRATE.MX.slots['{stem}'].buf", timeout=120000)
    # save, clear all, open it again
    assert "dirty" in page.locator("#mxsave").get_attribute("class")      # unsaved changes: the button says so
    _name(page,"ui mix")
    _menu(page, "mxsave")
    page.wait_for_function("(CRATE.MX.saved||[]).length")
    page.wait_for_function("!document.querySelector('#mxsave').classList.contains('dirty')", timeout=10000)
    page.evaluate(f"(()=>{{const e=document.querySelector('[data-mxdb=\"{stem}\"]');e.value=-9;e.dispatchEvent(new Event('input',{{bubbles:true}}))}})()")
    assert "dirty" in page.locator("#mxsave").get_attribute("class")      # a volume change is a change
    _menu(page, "mxsave")
    page.wait_for_function("!document.querySelector('#mxsave').classList.contains('dirty')", timeout=10000)
    _menu(page, "mxclear")
    assert page.evaluate("Object.keys(CRATE.MX.slots).length") == 0
    # the menu has the names only; opening one asks for its state then
    assert page.evaluate("CRATE.MX.saved.some(m=>m.name==='ui mix')&&CRATE.MX.saved.every(m=>!('state' in m))")
    asked = []
    page.on("request", lambda r: asked.append(r.post_data) if r.url.endswith("api/stems/saved") else None)
    _open_saved(page, "ui mix")
    page.wait_for_function(f"CRATE.MX.slots['{stem}']&&CRATE.MX.slots['{stem}'].track===902&&CRATE.MX.slots['{stem}'].buf", timeout=120000)
    assert any(json.loads(d or "{}").get("name") == "ui mix" for d in asked)
    page.evaluate(f"CRATE.TR.setLoop('{stem}',CRATE.MX.slots['{stem}'].bar0,2)")
    page.wait_for_function(f"CRATE.MX.slots['{stem}'].buf&&Math.abs(CRATE.MX.slots['{stem}'].buf.duration-4.8)<0.01", timeout=120000)
    # ↺ revert: changes made to an open saved combination are dropped, and it's back as saved
    saved_track = page.evaluate(f"CRATE.MX.slots['{stem}'].track")
    _more(page, stem)
    page.click(f'[data-mxdel="{stem}"]')
    page.wait_for_function(f"!CRATE.MX.slots['{stem}']", timeout=10000)
    _menu(page, "mxrevert")
    page.wait_for_function(f"CRATE.MX.slots['{stem}']&&CRATE.MX.slots['{stem}'].track==={saved_track}&&CRATE.MX.slots['{stem}'].buf", timeout=120000)
    page.wait_for_function("!document.querySelector('#mxsave').classList.contains('dirty')", timeout=10000)
    page.evaluate(f"CRATE.TR.setLoop('{stem}',CRATE.MX.slots['{stem}'].bar0,2)")   # (the saved one had 4 bars: 2 again, for the reload check below)
    page.wait_for_function(f"CRATE.MX.slots['{stem}'].buf&&Math.abs(CRATE.MX.slots['{stem}'].buf.duration-4.8)<0.01", timeout=120000)
    # space starts and stops the mashup, also with a button focused (but not while typing a name)
    was = page.evaluate("CRATE.MX.on")
    page.locator("#mxfile").focus()
    page.keyboard.press("Space")
    page.wait_for_function(f"CRATE.MX.on==={'false' if was else 'true'}", timeout=10000)
    _menu(page, "mxrename")                                                # (renaming: the name field in the bar)
    page.locator("#mxname").focus()
    page.keyboard.press("Space")
    assert page.evaluate("CRATE.MX.on") == (not was)
    page.keyboard.press("Escape")                                          # (Esc leaves the name as it was)
    assert page.evaluate("CRATE.MX.name") == "ui mix" and page.locator("#mxname").count() == 0
    page.locator("#mxfile").focus()
    page.keyboard.press("Space")
    page.wait_for_function(f"CRATE.MX.on==={'true' if was else 'false'}", timeout=10000)
    # ⌘Z undoes the last change in the mashup and ⌘⇧Z brings it back; the part keeps playing
    v0 = page.evaluate(f"CRATE.MX.slots['{stem}'].db||0")
    page.wait_for_timeout(700)
    page.evaluate(f"(()=>{{const e=document.querySelector('[data-mxdb=\"{stem}\"]');e.value=-11;e.dispatchEvent(new Event('input',{{bubbles:true}}));e.dispatchEvent(new Event('change',{{bubbles:true}}))}})()")
    page.locator("#mxfile").focus()
    page.keyboard.press("Meta+z")
    page.wait_for_function(f"(CRATE.MX.slots['{stem}'].db||0)==={v0}&&!!CRATE.MX.slots['{stem}'].buf", timeout=20000)
    page.keyboard.press("Meta+Shift+z")
    page.wait_for_function(f"CRATE.MX.slots['{stem}'].db===-11", timeout=20000)
    page.keyboard.press("Meta+z")
    page.wait_for_function(f"(CRATE.MX.slots['{stem}'].db||0)==={v0}", timeout=20000)
    # ⌘S on this tab saves the mashup (it used to save the sketch)
    page.evaluate(f"(()=>{{const e=document.querySelector('[data-mxdb=\"{stem}\"]');e.value=-5;e.dispatchEvent(new Event('input',{{bubbles:true}}))}})()")
    assert "dirty" in page.locator("#mxsave").get_attribute("class")
    page.keyboard.press("Meta+s")
    page.wait_for_function("!document.querySelector('#mxsave').classList.contains('dirty')", timeout=10000)
    # ⇩ Ableton sends the mixer as one section (or its snapshots, in order), with every slot's part and level
    sent = []
    def _grab(route):
        sent.append(json.loads(route.request.post_data))
        route.fulfill(status=200, body=json.dumps(dict(als="x.als", tracks=4, clips=4, sections=1, bars=8,
                                                       effects=dict(mode="live", eq=1, delay=0, reverb=0, not_carried=2))))
    page.route("**/api/stems/export", _grab)
    _export(page)
    page.wait_for_function("document.querySelector('#toast').textContent.includes('Live set')", timeout=10000)
    page.unroute("**/api/stems/export")
    assert "2 snapshots' own effect settings not carried: Live devices are set from each track's first snapshot" in page.inner_text("#toast")
    ex = sent[0]
    assert ex["bpm"] == 100 and len(ex["sections"]) == 1 and ex["bars"] == 8
    assert ex["sections"][0]["slots"][stem]["track"] == saved_track and ex["sections"][0]["slots"][stem]["db"] == -5
    # another slot (a second "other"), then its role changed to vocals: a part of the new kind comes in
    add_track(page, "other")
    page.wait_for_function("CRATE.MX.order.length===6&&CRATE.MX.slots[CRATE.MX.order[5]]&&CRATE.MX.slots[CRATE.MX.order[5]].buf", timeout=120000)
    new = page.evaluate("CRATE.MX.order[5]")
    assert page.evaluate(f"CRATE.MX.slots['{new}'].stem") == "other"
    _more(page, new)
    page.select_option(f'[data-mxrole="{new}"]', "vocals")
    page.wait_for_function(f"CRATE.MX.roles['{new}']==='vocals'&&CRATE.MX.slots['{new}']&&CRATE.MX.slots['{new}'].stem==='vocals'&&CRATE.MX.slots['{new}'].buf", timeout=120000)
    page.click("#mxplay")
    assert page.evaluate("CRATE.MX.on") is False
    page.reload()                                   # the tab and the combination come back
    page.wait_for_function("typeof st!=='undefined'&&st.tab==='M'", timeout=30000)
    page.wait_for_function(f"CRATE.MX.slots['{stem}']&&CRATE.MX.slots['{stem}'].n===2", timeout=10000)
    assert page.evaluate("CRATE.MX.order.length") == 6 and page.evaluate(f"CRATE.MX.roles['{new}']") == "vocals"
    page.evaluate("localStorage.removeItem('dcStems')")   # the next tests start with the default four slots
    page.click("#tabS")


def test_sliders_look_off_at_their_minimum(page):
    """Every slider's fill starts at its minimum (or at zero for ranges that span it): nothing shows when it's off."""
    page.evaluate("""(()=>{const d=document.createElement('div');d.id='sltest';d.innerHTML='<input type="range" id="sl1" min="0" max="10" value="0"><input type="range" id="sl2" min="-12" max="12" value="0"><input type="range" id="sl3" min="0" max="10" value="5">';document.body.appendChild(d)})()""")
    page.wait_for_function("getComputedStyle(document.querySelector('#sl3')).getPropertyValue('--b').trim()!==''", timeout=5000)
    v = lambda i, k: float(page.evaluate(f"getComputedStyle(document.querySelector('#{i}')).getPropertyValue('--{k}')"))
    assert v("sl1", "a") == 0 and v("sl1", "b") == 0            # at the minimum: no fill
    assert v("sl2", "a") == 0.5 and v("sl2", "b") == 0.5        # at zero in a ± range: no fill
    assert v("sl3", "a") == 0 and v("sl3", "b") == 0.5
    page.evaluate("(()=>{const e=document.querySelector('#sl2');e.value=-6;e.dispatchEvent(new Event('input',{bubbles:true}))})()")
    assert v("sl2", "a") == 0.25 and v("sl2", "b") == 0.5       # below zero: the fill runs from the value up to zero
    page.evaluate("document.querySelector('#sltest').remove()")


# ---------------------------------------------------------------------------------------------------- stem blends
def _menu(page, item):
    """An item of the mix's name menu in the bar (mxsave, mxrename, mxload, mxnew, mxrevert, mxclear, mxdelsaved): opens
    the menu if it is shut, then clicks the item."""
    if not page.is_visible(f"#{item}"):
        page.click("#mxfile")
    page.click(f"#{item}")


def _name(page, name):
    """Names the mix as a hand does: the name menu's Rename…, the name typed, Enter."""
    _menu(page, "mxrename")
    page.fill("#mxname", name)
    page.press("#mxname", "Enter")


def _bus(page):
    """The Mix bus row's ▸ FX dock, open (Glue, Master, Reverb and Spatial FX)."""
    if not page.locator("#mxbusdock").count():
        page.click("#mxbusfx")
    page.wait_for_selector("#mxbusdock")


def _pressed(page, sel):
    """A Mix bus card's on / off switch (Glue, Master), as it shows: the dock opened first."""
    _bus(page)
    return page.get_attribute(sel, "aria-pressed") == "true"


def _press(page, sel, on):
    """A Mix bus card's switch to on or off (a click when it isn't already)."""
    if _pressed(page, sel) != on:
        page.click(sel)
    assert _pressed(page, sel) == on


def _exopen(page):
    """⇩ Ableton… in the bar: the export's options in the modal."""
    if not page.is_visible("#mxexgo"):
        page.click("#mxexport")
    page.wait_for_selector("#mxexgo")


def _export(page):
    """⇩ Ableton…, then the modal's ⇩ save the Live set…"""
    _exopen(page)
    page.click("#mxexgo")


def _mixer(site, page, bpm=100):
    """🎛 Mashup on the three prepared test songs, with a part dealt into each of the four slots and playing."""
    r = subprocess.run([sys.executable, "-c", STEM_SONGS], env=site["env"], capture_output=True, text=True)
    assert "STEMS OK" in r.stdout, r.stderr[-2000:]
    page.click("#tabM")
    page.wait_for_selector("#mxall")
    page.fill("#mxbpm", str(bpm))
    page.dispatch_event("#mxbpm", "change")
    page.click("#mxall")
    try:
        page.wait_for_function("CRATE.MX.on&&['drums','bass','vocals','other'].every(s=>CRATE.MX.slots[s]&&CRATE.MX.slots[s].buf)", timeout=90000)
    except Exception:  # (what each slot holds, to tell a deal that never came from a render that never landed)
        pytest.fail("the mixer never filled: " + json.dumps(page.evaluate(_MX_STATE)))


# the mixer's slots as a failure message shows them
_MX_STATE = """({on:CRATE.MX.on,toast:document.getElementById('toast').textContent,
  slots:Object.fromEntries(CRATE.MX.order.map(s=>{const p=CRATE.MX.slots[s];return [s,p&&{role:CRATE.MX.roles[s],track:p.track,sample:p.sample,
  bar0:p.bar0,n:p.n,buf:!!p.buf,loading:p._loading,key:p._key,req:p._request&&p._request.key,err:p.err}]}))})"""


def _set(page, sel, value, events=("input",)):
    """Set a slider or a number field the way a hand does: the value, then the events the app listens for."""
    page.evaluate("([sel,v,evs])=>{const e=document.querySelector(sel);e.value=v;evs.forEach(n=>e.dispatchEvent(new Event(n,{bubbles:true})))}",
                  [sel, str(value), list(events)])


BLEND_AUDIO = r"""async () => {
  const BL = window.BLEND, SR = 44100, N = 4 * SR, out = {};
  const db = x => 20 * Math.log10(Math.max(x, 1e-12));
  const rms = (d, a, b) => { let s = 0; for (let i = a; i < b; i++) s += d[i] * d[i]; return Math.sqrt(s / (b - a)); };
  const play = (ctx, buf) => { const s = ctx.createBufferSource(); s.buffer = buf; s.start(0); return s; };
  const noise = (ctx, secs, seed) => { const b = ctx.createBuffer(1, secs * SR, SR), d = b.getChannelData(0); let s = seed;
    for (let i = 0; i < d.length; i++) { s = (s * 16807) % 2147483647; d[i] = (s / 2147483647) * 2 - 1; } return b; };
  // the level of one band of a signal: three bandpasses in a row, rendered offline
  const band = async (data, f0, q) => { const c = new OfflineAudioContext(1, data.length, SR), b = c.createBuffer(1, data.length, SR);
    b.copyToChannel(data, 0); let n = play(c, b);
    for (let i = 0; i < 3; i++) { const f = c.createBiquadFilter(); f.type = 'bandpass'; f.frequency.value = f0; f.Q.value = q; n.connect(f); n = f; }
    n.connect(c.destination); return (await c.startRendering()).getChannelData(0); };

  // 1. a parked blend filter passes everything, to the sample
  { const c = new OfflineAudioContext(1, SR, SR), nb = noise(c, 1, 7), x = BL.mkXf(c); play(c, nb).connect(x.in); x.out.connect(c.destination);
    const y = (await c.startRendering()).getChannelData(0), d = nb.getChannelData(0); let mx = 0;
    for (let i = 0; i < d.length; i++) mx = Math.max(mx, Math.abs(y[i] - d[i])); out.parked_max_diff = mx; }

  // 2. halfway through a filter handoff (cutoff 632 Hz): what is left of each side two octaves the wrong way, in dB
  out.handoff = {};
  for (const side of ['a', 'b']) { const c = new OfflineAudioContext(1, 2 * SR, SR), nb = noise(c, 2, side === 'a' ? 11 : 13), x = BL.mkXf(c), o = BL.blendAt('filter', 0.5, SR / 2);
    BL.setXf(x, side === 'a' ? { gain: o.ga, hp: o.hp, lp: SR / 2 } : { gain: o.gb, hp: 0, lp: o.lp }, 0);
    play(c, nb).connect(x.in); x.out.connect(c.destination); const y = (await c.startRendering()).getChannelData(0), d = nb.getChannelData(0);
    for (const f of [158, 2528]) out.handoff[side + '_' + f] = db(rms(await band(y, f, 4), SR, 2 * SR)) - db(rms(await band(d, f, 4), SR, 2 * SR)); }

  // 3. the duck: a kick on every beat at 120 bpm, at the loudness the server gives every part (RMS 0.08), over a bass of 55 Hz + 440 Hz
  const kick = ctx => { const b = ctx.createBuffer(1, N, SR), d = b.getChannelData(0);
    for (let beat = 0; beat < 8; beat++) { let ph = 0; const i0 = Math.round(beat * 0.5 * SR);
      for (let i = 0; i < 0.4 * SR; i++) { const t = i / SR; ph += 2 * Math.PI * (50 + 100 * Math.exp(-t / 0.03)) / SR; d[i0 + i] += Math.sin(ph) * Math.exp(-t / 0.12); } }
    const g = Math.min(0.08 / rms(d, 0, N), 0.9 / d.reduce((m, v) => Math.max(m, Math.abs(v)), 0)); for (let i = 0; i < N; i++) d[i] *= g; return b; };
  const bass = ctx => { const b = ctx.createBuffer(1, N, SR), d = b.getChannelData(0);
    for (let i = 0; i < N; i++) d[i] = 0.2 * Math.sin(2 * Math.PI * 55 * i / SR) + 0.1 * Math.sin(2 * Math.PI * 440 * i / SR); return b; };
  const O = { fx: true, bar: 2, DT: { '1/8': 1 / 8 } };
  const run = async (duck, drumsOn) => { const c = new OfflineAudioContext(2, N, SR), merge = c.createChannelMerger(2); merge.connect(c.destination);
    const MX = {}; BL.out(MX, c); MX.master.disconnect();                       // the bus without the speakers: each chain to its own channel
    const outB = c.createGain(), outK = c.createGain(); outB.connect(merge, 0, 0); outK.connect(merge, 0, 1);
    const cb = BL.mkChain(c, outB, MX.bus), ck = BL.mkChain(c, outK, MX.bus);
    BL.applyChain(cb, BL.mixOf({ db: 0 }, 'bass', { ...O, on: true, duck }), 0);
    BL.applyChain(ck, BL.mixOf({ db: 0 }, 'drums', { ...O, on: drumsOn }), 0);
    play(c, bass(c)).connect(cb.in); play(c, kick(c)).connect(ck.in); return (await c.startRendering()).getChannelData(0); };
  const ref = await run({ on: false }, true), lo0 = await band(ref, 55, 3), hi0 = await band(ref, 440, 6);
  const dip = async (duck, drumsOn) => { const y = await run(duck, drumsOn), lo = await band(y, 55, 3), hi = await band(y, 440, 6), w = Math.round(0.02 * SR), dips = [];
    for (let k = 0; k < 25; k++) { const a = 2 * SR + k * w; dips.push(db(rms(lo, a, a + w)) - db(rms(lo0, a, a + w))); }   // one beat, in 20 ms steps
    return { deepest: Math.min(...dips), shallowest: Math.max(...dips), high: db(rms(hi, 2 * SR, 3 * SR)) - db(rms(hi0, 2 * SR, 3 * SR)) }; };
  out.duck3 = await dip(undefined, true);            // no setting yet: on, 3 dB
  out.duck12 = await dip({ on: true, db: 12 }, true);
  out.muted = await dip({ on: true, db: 12 }, false); // muted drums duck nothing
  out.off = await dip({ on: false, db: 12 }, true);
  return out;
}"""


def test_blend_audio_core(page):
    """The stem blends audio graph, measured offline: a parked blend filter changes nothing, a filter handoff splits the
    spectrum between the two parts, and the duck takes a few dB off the bass's low end only, only under the kick."""
    o = page.evaluate(BLEND_AUDIO)
    assert o["parked_max_diff"] < 1e-6
    h = o["handoff"]
    assert h["a_158"] < -40 and h["b_2528"] < -40            # the outgoing part has no lows left, the incoming one no highs yet
    assert abs(h["a_2528"]) < 0.5 and abs(h["b_158"]) < 0.5  # and each keeps its own side whole
    assert -3.5 < o["duck3"]["deepest"] < -2.0 and o["duck3"]["shallowest"] > -0.5   # down under the kick, back between kicks
    assert abs(o["duck3"]["high"]) < 0.2                     # 440 Hz is left alone
    assert -13.0 < o["duck12"]["deepest"] < -9.0
    assert o["muted"]["deepest"] > -0.1 and o["off"]["deepest"] > -0.1


def test_duck_is_on_for_bass_and_remembered(site, page):
    """Bass Duck starts on at 3 dB, and keeps its switch and amount across a reload."""
    _mixer(site, page)
    _device(page,'bass',None)
    assert page.locator('[data-mxduckon="bass"]').count() == 1
    assert page.locator('[data-mxduckon="drums"], [data-mxduckon="vocals"]').count() == 0
    assert page.evaluate("CRATE.MX.duck.bass?.db ?? BLEND.DUCK.db") == 3
    page.wait_for_function("CRATE.MX.slots.bass._c&&CRATE.MX.slots.bass._c.ducked===true&&CRATE.MX.slots.drums._c.ducked===false")
    page.evaluate("CRATE.TR.set('bass','duck',6)")
    assert page.evaluate("CRATE.MX.duck.bass.db") == 6
    _device(page,'bass',None)
    page.click('[data-mxduckon="bass"]')
    page.wait_for_function("CRATE.MX.slots.bass._c.ducked===false&&CRATE.MX.duck.bass.on===false")
    assert page.evaluate("JSON.parse(localStorage.getItem('dcStems')).duck.bass") == {"on": False, "db": 6}
    page.reload()
    page.wait_for_function("typeof st!=='undefined'&&st.tab==='M'&&CRATE.MX.duck.bass&&CRATE.MX.duck.bass.on===false", timeout=30000)


def test_state_saved_before_blends_still_opens(site, page):
    """A mixer saved before snapshots and the duck existed (no duck, snaps or trans keys) opens with their defaults."""
    r = subprocess.run([sys.executable, "-c", STEM_SONGS], env=site["env"], capture_output=True, text=True)
    assert "STEMS OK" in r.stdout, r.stderr[-2000:]
    page.evaluate("""localStorage.setItem('dcStems',JSON.stringify({bpm:100,key:'',name:'',fx:true,order:['drums','bass','vocals','other'],
      roles:{drums:'drums',bass:'bass',vocals:'vocals',other:'other'},slots:{bass:{stem:'bass',track:901,bar0:0,n:4,k:1,off:0,bars:16,
      artist:'Stem Artist 901',title:'Song',db:-2,mute:false,lock:false,eq:[0,0,0],dly:0,dt:'1/8',eqOn:true,dlyOn:true}}}));localStorage.setItem('dcTab','M')""")
    page.reload()
    page.wait_for_function("typeof st!=='undefined'&&st.tab==='M'&&CRATE.MX.slots.bass&&CRATE.MX.slots.bass.buf", timeout=120000)
    assert page.evaluate("[CRATE.MX.snaps.length,CRATE.MX.trans.length]") == [0, 0]
    assert page.evaluate("CRATE.MX.duck") == {}
    assert page.evaluate("CRATE.MX.duck.bass?.db ?? BLEND.DUCK.db") == 3


def _roll(page, slot, track):
    """Put this prepared song's best-fitting bars into a slot, and wait until they are loaded."""
    page.evaluate(f"CRATE.mxRoll('{slot}', true, {track})")
    page.wait_for_function(f"CRATE.MX.slots['{slot}']&&CRATE.MX.slots['{slot}'].track==={track}&&CRATE.MX.slots['{slot}'].buf&&!CRATE.MX.slots['{slot}']._loading", timeout=120000)


def _open_saved(page, name):
    """Open a saved mix from the opener: the name menu's Open…, the name typed into its search, then its row."""
    _menu(page, "mxload")
    page.fill("#mxoq", name)
    page.click(f'#mxopen [data-mxo="{name}"]')
    page.wait_for_selector("#mxopen", state="detached")


def _loaded(page):
    """Wait until every part in the mixer has its audio. A click while a render lands can be lost: the redraw swaps the
    button between mousedown and mouseup, so the click goes to the list instead."""
    page.wait_for_function("CRATE.MX.n!=null&&CRATE.MX.order.every(id=>{const p=CRATE.MX.slots[id];return !p||p.track==null&&!p.sample||p.buf&&!p._loading})", timeout=120000)


_reloads = itertools.count()


def _reload_with(page, saved):
    """Reload into this saved mixer. It is put in place in the new document: the old one can still save over an edit
    of localStorage before it goes (a sync that finishes writes the whole mixer)."""
    key, encoded = f"savedFixture{next(_reloads)}", json.dumps(json.dumps(saved))
    page.add_init_script(f"""if (!sessionStorage.getItem('{key}')) {{
        sessionStorage.setItem('{key}', '1');
        localStorage.setItem('dcStems', {encoded});
    }}""")
    page.reload()


def test_snapshots_capture_recall_replace_delete(site, page):
    """📸 keeps the mixer as it is; a snapshot comes back with a click, can be replaced and deleted, survives a reload,
    freezes an auto key, and teaches the recommendations."""
    _mixer(site, page)
    assert page.evaluate("CRATE.MX.snaps.length") == 0 and page.is_disabled("#snplay")
    _roll(page, "drums", 901)
    page.click("#sncap")
    page.wait_for_function("CRATE.MX.snaps.length===1&&CRATE.MX.snapSel===0")
    assert page.evaluate("CRATE.MX.key") != ""                                   # an auto key is frozen by the first snapshot
    page.wait_for_function("CRATE.MX.rated>=4", timeout=10000)                   # four slots, four weak yeses
    _roll(page, "drums", 902)
    page.click("#sncap")
    page.wait_for_function("CRATE.MX.snaps.length===2&&CRATE.MX.snapSel===1")
    label = page.inner_text('[data-sn="1"]')
    assert "B" in label and "drums" in label and "bass" not in label             # what changed since A
    assert "start" in page.inner_text('[data-sn="0"]')
    assert page.evaluate("CRATE.MX.trans.length") == 1 and page.is_enabled("#snplay")
    page.click('[data-sn="0"]')                                                  # A comes back
    page.wait_for_function("CRATE.MX.snapSel===0&&CRATE.MX.slots.drums.track===901&&CRATE.MX.slots.drums.buf", timeout=120000)
    bass = page.evaluate("CRATE.MX.slots.bass.track")
    _roll(page, "bass", 903 if bass != 903 else 901)
    page.click("#snrep")                                                         # ... and is replaced by what is playing now
    page.wait_for_function(f"CRATE.MX.snaps[0].slots.bass.track!=={bass}")
    assert page.evaluate("CRATE.MX.snaps.length") == 2
    page.reload()
    page.wait_for_function("typeof st!=='undefined'&&st.tab==='M'&&CRATE.MX.snaps.length===2", timeout=30000)
    assert page.evaluate("[CRATE.MX.snaps[0].slots.drums.track,CRATE.MX.snaps[1].slots.drums.track,CRATE.MX.trans.length]") == [901, 902, 1]
    page.click('[data-sn="1"]')
    page.wait_for_function("CRATE.MX.snapSel===1")
    page.click("#sndel")
    page.wait_for_function("CRATE.MX.snaps.length===1&&CRATE.MX.trans.length===0&&CRATE.MX.snapSel===null")
    assert page.is_disabled("#snplay")


def test_a_snapshot_comes_in_on_the_bar_line_while_playing(site, page):
    """Going to a snapshot while the mashup plays leaves no gap: playing never stops, the snapshot's chip shows it is
    coming, the loops that were playing carry on until a bar line (a whole number of bars from where the clock stood)
    and the snapshot's start there, from their top. A click while stopped switches at once, as before."""
    _mixer(site, page)
    _roll(page, "drums", 901)
    page.click("#sncap")
    page.wait_for_function("CRATE.MX.snaps.length===1&&CRATE.MX.snapSel===0")
    _roll(page, "drums", 902)
    page.click("#sncap")
    page.wait_for_function("CRATE.MX.snaps.length===2&&CRATE.MX.snapSel===1")
    page.evaluate("CRATE.mxPlay(true)")
    page.wait_for_function("CRATE.MX.on&&CRATE.MX.slots.drums._s")
    page.evaluate("""(()=>{const MX=CRATE.MX,src=MX.slots.drums._s.src,stop=src.stop.bind(src);window.__t0=MX.t0;window.__offs=[];window.__src=src;window.__log=[];
      const S=AudioBufferSourceNode.prototype,st0=S.stop,sa0=S.start;S.stop=function(t){window.__log.push(['stop',this===src,t]);if(this===src)window.__stopAt=t;return st0.call(this,t)};S.start=function(...a){window.__log.push(['start',a[0],a[1]]);return sa0.apply(this,a)};
      window.__watch=setInterval(()=>{if(!MX.on)window.__offs.push(1)},20)})()""")
    page.click('[data-sn="0"]')
    page.wait_for_selector('[data-sn="0"].next')                                  # it is coming
    page.wait_for_function("CRATE.MX.snapSel===0&&CRATE.MX.slots.drums.track===901&&CRATE.MX.slots.drums.buf&&CRATE.MX.slots.drums._s&&CRATE.MX.slots.drums._s.src!==window.__src&&CRATE.MX.snapNext==null", timeout=120000)
    got = page.evaluate("(()=>{clearInterval(window.__watch);const MX=CRATE.MX;return {t0:MX.t0,was:window.__t0,bar:240/MX.bpm,stop:window.__stopAt,offs:window.__offs.length,on:MX.on}})()")
    assert got["on"] and got["offs"] == 0                                         # playing never stopped
    bars = (got["t0"] - got["was"]) / got["bar"]
    assert bars >= 1 - 1e-6 and abs(bars - round(bars)) < 1e-6                    # the clock restarts on a bar line
    assert got["stop"] is not None and got["stop"] >= got["t0"] - 1e-6            # the old loop played up to it
    assert page.locator('[data-sn].next').count() == 0
    page.evaluate("CRATE.mxPlay(false)")
    page.click('[data-sn="1"]')                                                   # stopped: at once
    page.wait_for_function("CRATE.MX.snapSel===1&&CRATE.MX.slots.drums.track===902&&CRATE.MX.slots.drums.buf", timeout=120000)
    assert not page.evaluate("CRATE.MX.on")


def test_blend_model(page):
    """The pure half of the stem blends block: which layers differ between two snapshots, each transition's settings (kept from
    the transition before), where a layer is for a master position, and the mix of a layer that stays."""
    r = page.evaluate("""() => { const B = BLEND, P = (stem, track, o) => Object.assign({stem, track, bar0: 0, n: 4, k: 1, off: 0, db: 0, eq: [0, 0, 0], dly: 0, dt: '1/8'}, o);
      const A = {order: ['drums', 'bass', 'vocals', 'other'], roles: {drums: 'drums', bass: 'bass', vocals: 'vocals', other: 'other'}, duck: {},
                 slots: {drums: P('drums', 1), bass: P('bass', 2, {db: -2}), vocals: P('vocals', 3, {mute: true})}};
      const Z = {order: ['drums', 'bass', 'vocals', 'other', 's1'], roles: {drums: 'drums', bass: 'bass', vocals: 'vocals', other: 'vocals', s1: 'other'}, duck: {},
                 slots: {drums: P('drums', 1, {bar0: 4}), bass: P('bass', 2, {db: -4}), other: P('vocals', 5), s1: P('other', 6)}};
      const rows = B.diffSnaps(A, Z), MX = {snaps: [A, Z, A], trans: [{bars: 4, layers: {drums: {style: 'xfade', win: 'second'}}}, {bars: 16, layers: {}}]};
      const T = B.transFor(MX, 0);
      return {rows: rows.map(x => [x.id, x.stem, x.kind]), back: B.diffSnaps(Z, A).map(x => [x.id, x.kind]), t0: T, t1: B.transFor(MX, 1),
        pos: [B.rowPos(rows[0], 0.75, T, {}), B.rowPos(rows[1], 0.75, T, {}), B.rowPos(rows[0], 0.75, T, {drums: 0.1})],
        mix: B.lerpMix(P('bass', 2, {db: -2, eq: [2, 0, 0], dly: 0.4, dt: '1/4'}), P('bass', 2, {db: -4, eq: [6, 0, 0], eqOn: false, dly: 0, dt: '1/16'}), 0.25),
        lp: [B.layerPos(0.25, 'all'), B.layerPos(0.25, 'first'), B.layerPos(0.25, 'second'), B.layerPos(0.75, 'second'), B.layerPos(0.49, 'cut'), B.layerPos(0.5, 'cut')],
        b: [B.blendAt('filter', 0, 22050), B.blendAt('filter', 0.5, 22050), B.blendAt('xfade', 0.5, 22050), B.blendAt('filter', 1, 22050), B.blendAt('filter', 0.025, 22050)]}; }""")
    # a moved loop is a changed layer; a volume change alone is not; a muted part counts as absent; a slot's stem is the side that sounds
    assert r["rows"] == [["drums", "drums", "change"], ["bass", "bass", "same"], ["vocals", "vocals", "empty"], ["other", "vocals", "enter"], ["s1", "other", "enter"]]
    assert r["back"] == [["drums", "change"], ["bass", "same"], ["vocals", "empty"], ["other", "exit"], ["s1", "exit"]]
    new = {"style": "filter", "win": "all"}
    assert r["t0"] == {"bars": 4, "layers": {"drums": {"style": "xfade", "win": "second"}, "other": new, "s1": new}}
    assert r["t1"] == {"bars": 16, "layers": {"drums": {"style": "xfade", "win": "second"}, "other": new, "s1": new}}   # drums: from the transition before
    assert r["pos"] == [0.5, 0.75, 0.1]
    m = r["mix"]
    assert m["db"] == -2.5 and m["eq"] == [1.5, 0, 0] and abs(m["dly"] - 0.3) < 1e-9 and m["dt"] == "1/4" and m["eqOn"] is True and m["dlyOn"] is True
    assert r["lp"] == [0.25, 0.5, 0, 0.5, 0, 1]
    b = r["b"]
    assert b[0] == {"ga": 1, "gb": 0, "hp": 0, "lp": 22050} and b[3] == {"ga": 0, "gb": 1, "hp": 0, "lp": 22050}
    assert b[1]["ga"] == 1 and b[1]["gb"] == 1 and abs(b[1]["hp"] - 632.4555) < 0.001 and b[1]["lp"] == b[1]["hp"]
    assert abs(b[2]["ga"] - 0.70711) < 1e-4 and abs(b[2]["gb"] - 0.70711) < 1e-4 and b[2]["hp"] == 0 and b[2]["lp"] == 22050
    assert b[4]["ga"] == 1 and abs(b[4]["gb"] - 0.5) < 1e-9


def test_snapshot_chips_group_by_kind(page):
    """A snapshot's chip names each kind of track that changed since the one before once, in a fixed order with a count,
    and its tooltip says what came in, went out and changed."""
    r = page.evaluate("""() => { const B = BLEND, P = (stem, track) => ({stem, track, bar0: 0, n: 4, k: 1, off: 0});
      const mk = parts => ({order: Object.keys(parts), roles: Object.fromEntries(Object.entries(parts).map(([id, p]) => [id, p.stem])), duck: {}, slots: parts});
      const a = {pad1: P('pad', 1), v1: P('vox', 2), r: P('rack', 3)}, z = {pad1: P('pad', 9), r: P('rack', 3), o: P('other', 4)};
      for (let i = 0; i < 14; i++) { a['s' + i] = P('oneshot', 10 + i); z['s' + i] = P('oneshot', 50 + i); }
      z.v2 = P('vox', 5); z.v3 = P('vox', 6); z.pad2 = P('pad', 7);
      const A = mk(a), Z = mk(z), MX = B.H.MX, keep = [MX.snaps, MX.snapSel];
      MX.snaps = [A, Z, Z]; MX.snapSel = 1;
      const div = document.createElement('div'); div.innerHTML = B.stripHTML(); [MX.snaps, MX.snapSel] = keep;
      const chip = i => div.querySelector(`[data-sn="${i}"]`);
      return {sum: B.snapSummary(A, Z), text: [0, 1, 2].map(i => chip(i).textContent), title: chip(1).title, same: chip(2).title,
        on: chip(1).classList.contains('on'), dots: chip(1).querySelectorAll('.sndot').length}; }""")
    assert r["sum"]["kinds"] == [{"stem": "other", "n": 1}, {"stem": "vox", "n": 3}, {"stem": "oneshot", "n": 14}, {"stem": "pad", "n": 2}]
    assert r["text"] == ["Astart", "Bothervox3one-shot14pad2", "Csame"]          # the rack is the same: not named
    assert r["dots"] == 4 and r["on"] is True
    assert r["title"] == "bring snapshot B back into the mixer · double-click to rename it\nnew: other, vox 2, pad\ngone: vox\nchanged: one-shot 14, pad"
    assert r["same"] == "bring snapshot C back into the mixer · double-click to rename it\nthe same as B"


def _strip(site, page, bpm=100, three=False):
    """A strip on the test songs: A (drums from song 901), B (drums from 902, "other" taken out) and, with three=True,
    C (bass from another song)."""
    _mixer(site, page, bpm)
    _roll(page, "drums", 901)
    page.click("#sncap")
    page.wait_for_function("CRATE.MX.snaps.length===1")
    _roll(page, "drums", 902)
    _more(page, 'other')
    page.click('[data-mxdel="other"]')
    page.wait_for_function("!CRATE.MX.slots.other")
    page.click("#sncap")
    page.wait_for_function("CRATE.MX.snaps.length===2")
    if three:
        bass = page.evaluate("CRATE.MX.slots.bass.track")
        _roll(page, "bass", 903 if bass != 903 else 901)
        page.click("#sncap")
        page.wait_for_function("CRATE.MX.snaps.length===3")


def _voice(page, slot, side):
    """What a playback voice was last told: its gain, highpass and lowpass, and how long its loop is. None if there is none."""
    return page.evaluate(f"(()=>{{const v=CRATE.PB.voice('{slot}','{side}');return v?{{...v.set,dur:v.buf.duration}}:null}})()")


def test_playback_shows_both_sets_and_blends_by_hand(site, page):
    """▶ play strip: both snapshots' four slots side by side, the transition controls between them, and a master and a
    slider per layer that move the sound from the left snapshot to the right one."""
    _strip(site, page)
    page.click("#snplay")
    page.wait_for_function("CRATE.PB.on&&CRATE.PB.ready&&CRATE.PB.playing", timeout=90000)
    assert page.evaluate("CRATE.MX.on") is False and page.is_visible("#pb")
    assert page.locator('#pb [data-pbside="a"]').count() == 5 and page.locator('#pb [data-pbside="b"]').count() == 5
    assert page.evaluate("CRATE.PB.rows.map(r=>[r.id,r.kind])") == [["drums", "change"], ["tops", "empty"], ["bass", "same"], ["vocals", "same"], ["other", "exit"]]
    a, b = _voice(page, "drums", "a"), _voice(page, "drums", "b")
    assert a["gain"] == 1 and b["gain"] == 0 and abs(b["dur"] - 9.6) < 0.01                 # 4 bars at 100 bpm, loaded but silent
    assert page.evaluate("CRATE.PB.voice('bass','a')===CRATE.PB.voice('bass','b')")          # a layer that stays is one voice
    assert "same in both" in page.inner_text('[data-pbrow="bass"]')
    # every slot shows its waveform with a play line, as the mixer's rows do
    page.wait_for_function("(()=>{const b=document.querySelector('[data-pbwave=\"b:drums\"]');return b&&b.querySelector('canvas').width>50&&getComputedStyle(b.querySelector('i')).display==='block'})()", timeout=10000)
    _set(page, "#pbm", 50)                                                                   # the master, halfway
    assert page.evaluate("CRATE.PB.m") == 0.5 and page.input_value('[data-pbpos="drums"]') == "50"
    a, b = _voice(page, "drums", "a"), _voice(page, "drums", "b")
    assert a["gain"] == 1 and b["gain"] == 1 and abs(a["hp"] - 632.46) < 0.1 and abs(b["lp"] - 632.46) < 0.1 and b["hp"] == 0
    assert abs(_voice(page, "other", "a")["hp"] - 632.46) < 0.1 and _voice(page, "other", "b") is None   # leaves alone
    page.select_option('[data-pbstyle="drums"]', "xfade")
    a, b = _voice(page, "drums", "a"), _voice(page, "drums", "b")
    assert abs(a["gain"] - 0.7071) < 0.001 and abs(b["gain"] - 0.7071) < 0.001 and a["hp"] == 0
    page.select_option('[data-pbwin="drums"]', "second")                                     # changes over the second half only
    assert page.evaluate("CRATE.PB.pos('drums')") == 0 and _voice(page, "drums", "b")["gain"] == 0
    _set(page, "#pbm", 75)
    assert page.evaluate("CRATE.PB.pos('drums')") == 0.5
    _set(page, '[data-pbpos="other"]', 100, ("input", "change"))                            # one layer by hand
    assert page.evaluate("[CRATE.PB.pos('other'),CRATE.PB.m]") == [1, 0.75]
    assert page.locator('[data-pbrow="other"] .tag.hot').count() == 1 and page.locator('[data-pbwin="other"]').count() == 0
    _set(page, "#pbm", 100)
    assert page.evaluate("CRATE.PB.atEnd(1)") is True and page.is_disabled("#pbnext")        # B is the last snapshot
    assert page.evaluate("JSON.parse(localStorage.getItem('dcStems')).trans[0].layers.drums") == {"style": "xfade", "win": "second"}
    page.click("#pbback")
    page.wait_for_selector("#mxall")
    assert page.evaluate("CRATE.PB.on") is False
    _set(page, "#mxbpm", 120, ("change",))                                                   # the strip plays at the mixer's tempo
    page.click("#snplay")
    page.wait_for_function("CRATE.PB.on&&CRATE.PB.ready&&CRATE.PB.playing", timeout=90000)
    assert abs(_voice(page, "drums", "a")["dur"] - 8.0) < 0.01


def test_playback_arrows_walk_the_strip(site, page):
    """Fully on the right snapshot, ▶ moves the view on: B to the left without a gap in its sound, C on the right.
    ◀ goes back. A part whose song is no longer prepared shows as missing and the rest plays on."""
    _strip(site, page, three=True)
    page.evaluate("CRATE.MX.snapSel=null;CRATE.MX.snaps[2].slots.vocals.track=999999")   # (not on a snapshot: nothing of the mixer is written into one)
    page.click("#snplay")
    page.wait_for_function("CRATE.PB.on&&CRATE.PB.ready&&CRATE.PB.playing&&CRATE.PB.nextReady", timeout=90000)
    assert page.is_disabled("#pbnext") and page.is_disabled("#pbprev")
    _set(page, "#pbm", 100)
    page.wait_for_function("!document.querySelector('#pbnext').disabled")
    key, t = page.evaluate("[CRATE.PB.voice('drums','b').key,CRATE.PB.voice('drums','b').t]")
    page.click("#pbnext")
    page.wait_for_function("CRATE.PB.i===1&&CRATE.PB.ready", timeout=120000)
    assert page.evaluate("[CRATE.PB.m,[...document.querySelectorAll('#pb .pbletter')].map(e=>e.textContent)]") == [0, ["B", "C"]]
    assert page.evaluate("[CRATE.PB.voice('drums','a').key,CRATE.PB.voice('drums','a').t]") == [key, t]     # B's drums never stopped
    assert "missing" in page.inner_text('[data-pbrow="vocals"] [data-pbside="b"]')
    assert page.evaluate("CRATE.PB.rows.find(r=>r.id==='vocals').kind") == "exit"
    assert page.is_disabled("#pbnext")                                                                    # C is the last one
    page.click("#pbprev")
    page.wait_for_function("CRATE.PB.i===0&&CRATE.PB.ready", timeout=120000)
    assert page.evaluate("CRATE.PB.m") == 1


def test_plain_sliders_follow_a_sideways_drag(site, page):
    """The strip's sliders, from A to B, and every other plain one: sideways, the thumb under the pointer. Up and down is nothing."""
    _strip(site, page)
    page.click("#snplay")
    page.wait_for_function("CRATE.PB.on&&CRATE.PB.ready&&CRATE.PB.playing", timeout=90000)
    def drag(sel, *to, frm=0.0):
        page.locator(sel).scroll_into_view_if_needed()
        b = page.locator(sel).bounding_box(); w = b["width"] - 12; x, y = b["x"] + 6 + w * frm, b["y"] + b["height"] / 2
        page.mouse.move(x, y); page.mouse.down()
        for dx, dy in to: page.mouse.move(x + w * dx, y + dy, steps=12)
        page.mouse.up()
        return int(float(page.input_value(sel)))
    assert abs(drag("#pbm", (.5, 0)) - 50) <= 3
    assert abs(page.evaluate("CRATE.PB.m") - .5) <= .03
    assert drag("#pbm", (.7, 0), frm=.5) == 100                                                # past the end: all the way over, so the arrow can open
    assert page.evaluate("CRATE.PB.atEnd(1)") is True
    assert drag("#pbm", (-1.2, 0), frm=1.0) == 0
    assert drag("#pbm", (0, -100)) == 0                                                        # up is nothing
    assert abs(drag("#pbm", (0, 60), (.4, 60)) - 40) <= 3                                      # and does not get in the way
    assert abs(drag('[data-pbpos="drums"]', (.6, 0), frm=.2) - 80) <= 4                        # a layer's own slider
    page.click("#pbback")
    v = page.locator('[data-mxdb="drums"]').first
    v.scroll_into_view_if_needed(); b = v.bounding_box()
    page.mouse.move(b["x"] + b["width"] / 2, b["y"] + b["height"] / 2); page.mouse.down(); page.mouse.move(b["x"] + b["width"], b["y"] + b["height"] / 2, steps=10); page.mouse.up()
    assert float(v.input_value()) == 6


def test_long_messages_stay_longer(site, page):
    """A message stays as long as it takes to read, and never blocks what is under it."""
    page.goto(site["base"])
    page.wait_for_function("typeof toast==='function'")
    short, long_, huge = page.evaluate("[toastMs('added to the sketch'),toastMs('x'.repeat(170)),toastMs('x'.repeat(5000))]")
    assert short == 2200 and 7000 < long_ < 9000 and huge == 10000
    page.evaluate("toast('Live set saved. '.repeat(9))")
    page.wait_for_timeout(3000)
    assert page.is_visible("#toast")
    assert page.evaluate("getComputedStyle(document.getElementById('toast')).pointerEvents") == "none"
    page.evaluate("toast('done')")                                                             # a new one has its own time
    page.wait_for_function("document.getElementById('toast').hidden", timeout=4000)


def test_playback_waits_for_the_next_snapshot(site, page):
    """The arrow stays off until the next snapshot's parts are loaded, however long that takes."""
    _strip(site, page, three=True)
    page.evaluate("""(()=>{const api=CRATE.api,slow=CRATE.MX.snaps[2].slots.bass.track;
      CRATE.api=(p,b)=>p==='api/stems/render'&&b.stem==='bass'&&b.track===slow?new Promise(r=>setTimeout(r,4000)).then(()=>api(p,b)):api(p,b)})()""")
    page.click("#snplay")
    page.wait_for_function("CRATE.PB.on&&CRATE.PB.ready&&CRATE.PB.playing", timeout=90000)
    _set(page, "#pbm", 100)
    assert page.evaluate("CRATE.PB.nextReady") is False and page.is_disabled("#pbnext")
    page.wait_for_function("CRATE.PB.nextReady&&!document.querySelector('#pbnext').disabled", timeout=20000)


def test_auto_walks_the_strip_and_hands_back_control(site, page):
    """auto: hold a snapshot, move the master across over the transition's bars, move the view on, and stop on the last
    snapshot. A hand on a slider switches it off where it stands."""
    _strip(site, page, bpm=200, three=True)                  # 200 bpm: a bar lasts 1.2 s
    page.click("#snplay")
    page.wait_for_function("CRATE.PB.on&&CRATE.PB.ready&&CRATE.PB.playing&&CRATE.PB.nextReady", timeout=90000)
    page.select_option("#pbbars", "2")
    page.evaluate("CRATE.PB.setHold(1)")                     # the menu offers 4, 8 and 16 bars: one keeps the test short
    page.click("#pbauto")
    assert page.evaluate("CRATE.PB.auto") is True
    page.wait_for_function("CRATE.PB.i===0&&CRATE.PB.m>0.2&&CRATE.PB.m<1", timeout=15000)   # moving, after the hold
    assert "bar" in page.inner_text("#pbstat")
    page.wait_for_function("CRATE.PB.i===1", timeout=15000)                                # on B: the view moved on by itself
    _set(page, "#pbm", 30)                                                                  # a hand on the master
    assert page.evaluate("[CRATE.PB.auto,CRATE.PB.m]") == [False, 0.3]
    page.click("#pbauto")                                                                   # on again from where it stands
    page.wait_for_function("CRATE.PB.i===1&&CRATE.PB.m===1&&CRATE.PB.auto===false", timeout=30000)   # the last snapshot: it stays


def test_auto_holds_after_a_slow_next_snapshot(site, page):
    """auto waits on a snapshot that loads slowly, and once it is in, holds it before moving on: it never skips the
    hold or cuts through the transition because the wait was long."""
    _strip(site, page, bpm=200, three=True)                  # a bar lasts 1.2 s
    page.evaluate("""(()=>{const api=CRATE.api,slow=CRATE.MX.snaps[2].slots.bass.track;
      CRATE.api=(p,b)=>p==='api/stems/render'&&b.stem==='bass'&&b.track===slow?new Promise(r=>setTimeout(r,12000)).then(()=>api(p,b)):api(p,b)})()""")
    page.click("#snplay")
    page.wait_for_function("CRATE.PB.on&&CRATE.PB.ready&&CRATE.PB.playing", timeout=90000)
    page.select_option("#pbbars", "2")
    page.evaluate("CRATE.PB.setHold(1)")
    page.click("#pbauto")
    page.wait_for_function("CRATE.PB.i===1&&CRATE.PB.ready", timeout=40000)
    page.wait_for_timeout(300)
    assert page.evaluate("[CRATE.PB.auto,CRATE.PB.m,CRATE.PB.ph&&CRATE.PB.ph.kind]") == [True, 0, "hold"]


def test_blend_model_one_shot_tracks(page):
    """A one-shot, vocal one-shot or pad track is a layer of the strip: it sounds when it has steps, and two snapshots of
    it differ when anything it sets does (pitch areas, level, EQ, reverb, trim, steps...); identical ones are the same."""
    r = page.evaluate("""() => { const B = BLEND;
      const P = o => Object.assign({stem: 'oneshot', sample: 'x/hit.wav', n: 1, k: 1, off: 0, ct: 0, steps: [0, 8], every: 1, warp: 0, fin: 0, fout: 0,
        db: 0, mute: false, eq: [0, 0, 0], dly: 0, dt: '1/8', fb: 0.35, eqOn: true, dlyOn: true, rev: 0, revOn: true, harm: null}, o);
      const snap = slots => ({order: Object.keys(slots), roles: Object.fromEntries(Object.keys(slots).map(k => [k, slots[k].stem])), duck: {}, slots});
      const kind = (a, b) => B.diffSnaps(snap({s: a}), snap({s: b}))[0].kind;
      return {audible: [B.audible(P()), B.audible(P({steps: []})), B.audible(P({mute: true})), B.audible(P({stem: 'pad', hold: true, steps: [0]}))],
        same: kind(P(), P({fit: [0.5], imp: 3, lock: true})),
        changes: [kind(P(), P({pr: [[0, 8, 2]]})), kind(P(), P({db: -6})), kind(P(), P({eq: [0, -3, 0]})), kind(P(), P({rev: 0.4})),
          kind(P(), P({trim: [0.1, 0.9]})), kind(P(), P({steps: [0, 4]})), kind(P(), P({hold: true})), kind(P(), P({off: 2}))],
        enter: kind(P({steps: []}), P()), exit: kind(P(), P({mute: true})), role: kind(P(), P({stem: 'pad'}))}; }""")
    assert r["audible"] == [True, False, False, True]
    assert r["same"] == "same"
    assert r["changes"] == ["change"] * 8
    assert [r["enter"], r["exit"], r["role"]] == ["enter", "exit", "change"]


def _shot_strip(site, page, bpm=120, hold=None):
    """A strip of a one-shot track and a pad track only (no song parts), from a library one-shot: A, then B with the
    one-shot 6 dB down (the pad the same), then C with a pitch area on the pad (the one-shot as in B). A crossfade on the
    one-shot, the pad's handoff left as it comes (filter). -> the saved state"""
    r = subprocess.run([sys.executable, "-c", STEM_SONGS], env=site["env"], capture_output=True, text=True)
    assert "STEMS OK" in r.stdout, r.stderr[-2000:]
    page.evaluate("localStorage.removeItem('dcStems')")
    page.reload()
    page.wait_for_function("typeof st!=='undefined'&&!!(window.CRATE&&CRATE.MX&&CRATE.mxAddOneShot)", timeout=30000)
    sid = _one_shot(page)
    page.evaluate("CRATE.mxPlay(false)")
    base = page.evaluate(f"JSON.parse(localStorage.getItem('dcStems')).slots['{sid}']")
    base.update(steps=[0, 8], every=1, n=1, db=0, mute=False, hold=None, pr=None, trim=None, warp=0, back=None, gate=None)
    base = {k: v for k, v in base.items() if v is not None}
    pad = dict(base, stem="pad", steps=[0], hold=True, fin=200, fout=400, db=-3, rev=0.5)
    snap = lambda os_, pd: {"order": ["os", "pd"], "roles": {"os": "oneshot", "pd": "pad"}, "duck": {}, "slots": {"os": os_, "pd": pd}}
    A, B, C = snap(base, pad), snap(dict(base, db=-6), pad), snap(dict(base, db=-6), dict(pad, pr=[[0, 8, 2]]))
    saved = {"v": 5, "bpm": bpm, "key": "", "name": "", "fx": True, "reverb": {"type": "plate", "decay": 1.8}, "master": {"on": True},
             "glue": {"on": True}, "duck": {}, "snaps": [A, B, C], "order": A["order"], "roles": A["roles"], "slots": A["slots"],
             "trans": [{"bars": 2, "layers": {"os": {"style": "xfade", "win": "all"}}}, {"bars": 2, "layers": {}}]}
    if hold:
        saved["autoHold"] = hold
    _reload_with(page, saved)
    page.wait_for_function("typeof st!=='undefined'&&!!(window.CRATE&&CRATE.MX&&CRATE.MX.snaps&&CRATE.MX.snaps.length===3)", timeout=30000)
    page.click("#tabM")
    page.wait_for_selector("#snplay")
    page.evaluate("CRATE.mxPlay(false)")
    return saved


def test_strip_plays_one_shot_and_pad_tracks(site, page):
    """A mix of one-shot and pad tracks only plays in the strip: each track is a layer with its pattern rendered as a
    loop; a one-shot whose level changes crossfades as its style says (two voices of the same loop), a pad that stays is
    one voice, and moving the view on keeps both sounding without a restart. A pad with a new pitch area hands off."""
    _shot_strip(site, page)
    page.click("#snplay")
    page.wait_for_function("CRATE.PB.on&&CRATE.PB.ready&&CRATE.PB.playing&&CRATE.PB.nextReady", timeout=120000)
    assert page.evaluate("CRATE.PB.rows.map(r=>[r.id,r.stem,r.kind])") == [["os", "oneshot", "change"], ["pd", "pad", "same"]]
    assert page.evaluate("Object.keys(CRATE.PB.missing).length") == 0
    assert "2 hits" in page.inner_text('[data-pbrow="os"] [data-pbside="a"]') and "held" in page.inner_text('[data-pbrow="pd"] [data-pbside="b"]')
    a, b, p = _voice(page, "os", "a"), _voice(page, "os", "b"), _voice(page, "pd", "a")
    assert abs(a["dur"] - 2.0) < 0.01 and abs(p["dur"] - 2.0) < 0.01               # one bar at 120 bpm: the pattern once round
    assert a["gain"] == 1 and b["gain"] == 0
    assert page.evaluate("CRATE.PB.voice('os','a')!==CRATE.PB.voice('os','b')")      # the same loop at two levels: two voices
    assert page.evaluate("CRATE.PB.voice('pd','a')===CRATE.PB.voice('pd','b')")      # a layer that stays is one voice
    peak = page.evaluate("(()=>{const d=CRATE.PB.voice('os','a').buf.getChannelData(0);let m=0;for(const x of d)m=Math.max(m,Math.abs(x));return m})()")
    assert peak > 0.01                                                               # it has sound in it
    assert page.evaluate("[...document.querySelectorAll('[data-pbstyle=\"os\"]')].map(e=>e.value)") == ["xfade"]
    _set(page, "#pbm", 50)
    a, b = _voice(page, "os", "a"), _voice(page, "os", "b")
    assert abs(a["gain"] - 0.7071) < 0.001 and abs(b["gain"] - 0.7071) < 0.001 and a["hp"] == 0 and b["lp"] > 20000
    _set(page, "#pbm", 100)
    a, b = _voice(page, "os", "a"), _voice(page, "os", "b")
    assert a["gain"] == 0 and b["gain"] == 1
    page.evaluate("window.__os=CRATE.PB.voice('os','b');window.__osSrc=__os.src;window.__pd=CRATE.PB.voice('pd','a');window.__pdSrc=__pd.src")
    page.wait_for_function("!document.querySelector('#pbnext').disabled", timeout=60000)
    page.click("#pbnext")
    page.wait_for_function("CRATE.PB.i===1&&CRATE.PB.ready", timeout=120000)
    assert page.evaluate("CRATE.PB.rows.map(r=>[r.id,r.kind])") == [["os", "same"], ["pd", "change"]]
    # nothing restarted: B's one-shot (the one that was heard) and the pad play on as the same voices
    assert page.evaluate("CRATE.PB.voice('os','a')===__os&&__os.src===__osSrc&&CRATE.PB.voice('pd','a')===__pd&&__pd.src===__pdSrc")
    assert page.evaluate("CRATE.PB.voice('pd','b')!==__pd")
    _set(page, "#pbm", 50)
    a, b = _voice(page, "pd", "a"), _voice(page, "pd", "b")
    assert a["gain"] == 1 and b["gain"] == 1 and abs(a["hp"] - 632.46) < 0.1 and abs(b["lp"] - 632.46) < 0.1   # filter handoff
    page.click("#pbback")


def test_a_track_added_on_one_snapshot_copies_to_others(site, page):
    """A track added on one snapshot is in that one only. Its ⋯ menu's "Copy to snapshots…" writes it, as it plays now,
    into the snapshots picked (all, the ones after, or by chip), in its place in their order; snapshots that have it
    already are left alone unless overwrite is chosen. The snapshot you are on keeps its unsaved edits; each copy is a
    change to save and an undo step; the strip gives the track a transition where it comes in."""
    _shot_strip(site, page)
    page.click('[data-sn="2"]')
    page.wait_for_function("CRATE.MX.snapSel===2")
    page.click("#sncap")                                                         # D: the same as C
    page.wait_for_function("CRATE.MX.snaps.length===4&&CRATE.MX.snapSel===3")
    page.click('[data-sn="1"]')
    page.wait_for_function("CRATE.MX.snapSel===1&&CRATE.MX.slots.os&&CRATE.MX.slots.os.db===-6")
    _more(page, "os")
    page.click('[data-mxdup="os"]')                                              # a new track, on B only
    page.wait_for_function("CRATE.MX.order.length===3")
    nid = page.evaluate("CRATE.MX.order[1]")
    assert nid not in ("os", "pd")
    _set(page, f'[data-mxdb="{nid}"]', -9, ("input", "change"))
    _name(page,"copy to snapshots")
    _menu(page, "mxsave")                                                        # (a save keeps it in B)
    page.wait_for_function("!document.querySelector('#mxsave').classList.contains('dirty')", timeout=10000)
    has = lambda: page.evaluate(f"CRATE.MX.snaps.map(s=>s.slots['{nid}']?s.slots['{nid}'].db:null)")
    assert has() == [None, -9, None, None]

    # the picker: a chip per snapshot, B (the one you are on) not to be picked; "after B" picks C and D
    _more(page, nid)
    page.click(f'[data-mxcpsnap="{nid}"]')
    page.wait_for_selector(f'[data-sncpfor="{nid}"]')
    assert page.locator("[data-sncpi]").count() == 4 and page.is_disabled('[data-sncpi="1"]')
    assert page.is_disabled("[data-sncpgo]")
    page.click('[data-sncpq="after"]')
    assert page.evaluate("BLEND.cp.pick") == [2, 3]
    page.wait_for_timeout(700)                                                   # (an undo step per action)
    page.click("[data-sncpgo]")
    page.wait_for_selector("[data-sncpfor]", state="detached")
    assert has() == [None, -9, -9, -9]
    assert page.evaluate("CRATE.MX.snaps[2].order") == ["os", nid, "pd"]        # in its place: under the track it copies
    assert page.evaluate(f"[CRATE.MX.snaps[3].roles['{nid}'],CRATE.MX.snaps[3].slots['{nid}'].steps]") == ["oneshot", [0, 8]]
    assert "dirty" in page.locator("#mxsave").get_attribute("class")             # the mix shows as changed
    assert "copied to C, D" in page.inner_text("#toast")

    # an edit on B, then a copy to all: A gets it; C and D have it already and are left as they are; B is not written
    page.wait_for_timeout(700)
    _set(page, f'[data-mxdb="{nid}"]', -12, ("input", "change"))
    page.wait_for_timeout(700)
    _more(page, nid)
    page.click(f'[data-mxcpsnap="{nid}"]')
    page.click('[data-sncpq="all"]')
    assert page.evaluate("BLEND.cp.pick") == [0, 2, 3] and "has it" in page.inner_text('[data-sncpi="2"]')
    page.click("[data-sncpgo]")
    page.wait_for_selector("[data-sncpfor]", state="detached")
    assert has() == [-12, -9, -9, -9]
    assert page.evaluate(f"[BLEND.changed(),CRATE.MX.snapSel,CRATE.MX.slots['{nid}'].db]") == [True, 1, -12]
    assert "C, D had it already" in page.inner_text("#toast")
    # ... and with overwrite chosen, they take the track as it plays now
    page.wait_for_timeout(700)
    _more(page, nid)
    page.click(f'[data-mxcpsnap="{nid}"]')
    page.select_option("[data-sncpover]", "over")
    page.click('[data-sncpi="2"]')
    page.click('[data-sncpi="3"]')
    page.click("[data-sncpgo]")
    page.wait_for_selector("[data-sncpfor]", state="detached")
    assert has() == [-12, -9, -12, -12]
    assert "overwritten in C, D" in page.inner_text("#toast")
    # undo walks back one copy at a time (the edit on B stays in the mixer)
    page.evaluate("CRATE.mxUndo(-1)")
    assert has() == [-12, -9, -9, -9]
    page.evaluate("CRATE.mxUndo(-1)")
    assert has() == [None, -9, -9, -9]
    assert page.evaluate(f"[CRATE.MX.snapSel,CRATE.MX.slots['{nid}'].db]") == [1, -12]

    # the strip: B's edit is kept in B on the way in; the track comes in from A to B with a filter handoff
    page.click("#snplay")
    page.wait_for_function("CRATE.PB.on&&CRATE.PB.ready&&CRATE.PB.playing", timeout=120000)
    assert has() == [None, -12, -9, -9]
    assert [nid, "enter"] in page.evaluate("CRATE.PB.rows.map(r=>[r.id,r.kind])")
    assert page.evaluate(f"CRATE.PB.T.layers['{nid}']") == {"style": "filter", "win": "all"}
    assert _voice(page, nid, "a") is None and _voice(page, nid, "b")["gain"] == 0
    _set(page, "#pbm", 50)
    assert abs(_voice(page, nid, "b")["lp"] - 632.46) < 0.1
    page.click("#pbback")


def test_tracks_keep_their_numbers(site, page):
    """Each track has a number for the life of the mix, on its row, the copy picker and the play strip's cards. An older
    mix without numbers is numbered as it opens (in the mixer's order, then the snapshots') and isn't shown as changed;
    a duplicate takes the next number, a removed track leaves a gap, snapshots and a save keep them all."""
    _shot_strip(site, page)
    def badges():
        page.wait_for_function("[...document.querySelectorAll('[data-mxrow]')].filter(r=>r.querySelector('.trh>.tkno')).map(r=>r.dataset.mxrow).join()===CRATE.MX.order.join()")
        return page.evaluate("[...document.querySelectorAll('[data-mxrow] .trh>.tkno')].map(b=>+b.dataset.tkno)")
    assert page.evaluate("[CRATE.MX.num,CRATE.MX.numNext]") == [{"os": 1, "pd": 2}, 3] and badges() == [1, 2]
    _name(page,"numbered")
    _menu(page, "mxsave")
    page.wait_for_function("!CRATE.MX._saving&&CRATE.MX.savedSig&&CRATE.MX.savedSig===CRATE.mxSig()", timeout=20000)
    post = lambda path, body: json.load(urllib.request.urlopen(urllib.request.Request(site["base"] + path, data=json.dumps(body).encode(), method="POST")))
    state = {m["name"]: m["state"] for m in post("api/stems/saved", {"full": True})["mixes"]}["numbered"]
    assert state["num"] == {"os": 1, "pd": 2} and state["numNext"] == 3
    old = {k: v for k, v in state.items() if k not in ("num", "numNext", "sel")}               # the same mix saved before numbers,
    old["order"], old["snaps"][2]["order"] = ["pd"], ["pd", "os"]                          # os only in the snapshots
    old["slots"] = {"pd": old["slots"]["pd"]}
    post("api/stems/save", {"name": "unnumbered", "mix": old, "state": {"bpm": 120, "key": None, "slots": {}}})
    page.wait_for_timeout(300)
    _menu(page, "mxsave")                                                                  # (saved again: the menu then lists it)
    page.wait_for_function("!CRATE.MX._saving&&(CRATE.MX.saved||[]).some(m=>m.name==='unnumbered')", timeout=20000)
    _open_saved(page, "unnumbered")
    page.wait_for_function("CRATE.MX.name==='unnumbered'&&CRATE.MX.savedSig", timeout=20000)
    page.evaluate("CRATE.mxPlay(false)")
    assert page.evaluate("CRATE.MX.num") == {"pd": 1, "os": 2}
    assert "dirty" not in (page.locator("#mxsave").get_attribute("class") or "")                # (numbered: not a change)

    page.click('[data-sn="1"]')                                                            # B: os and pd
    page.wait_for_function("CRATE.MX.snapSel===1&&CRATE.MX.order.length===2")
    assert badges() == [2, 1]
    _more(page, "os")
    page.click('[data-mxdup="os"]')
    page.wait_for_function("CRATE.MX.order.length===3")
    nid = page.evaluate("CRATE.MX.order[1]")
    assert badges() == [2, 3, 1]
    page.wait_for_timeout(700)
    _more(page, nid)
    page.click(f'[data-mxcpsnap="{nid}"]')
    assert page.inner_text(f'[data-sncpfor="{nid}"] .tkno') == "3"
    page.click('[data-sncpq="all"]')
    page.click("[data-sncpgo]")
    page.wait_for_selector("[data-sncpfor]", state="detached")
    page.wait_for_timeout(700)
    page.click('[data-mxshut="os"]')                                                       # removed here (still in A and C)
    page.wait_for_function("CRATE.MX.order.length===2")
    assert badges() == [3, 1]
    page.click('[data-sn="0"]')
    page.wait_for_function("CRATE.MX.snapSel===0&&CRATE.MX.order.length===3")
    assert badges() == [2, 3, 1] and page.evaluate("CRATE.MX.order") == ["os", nid, "pd"]
    page.click('[data-sn="2"]')
    page.wait_for_function("CRATE.MX.snapSel===2&&CRATE.MX.order[0]==='pd'")
    assert badges() == [1, 2, 3] and page.evaluate("CRATE.MX.order") == ["pd", "os", nid]
    add_track(page)                                                                        # a new track: the next number
    page.wait_for_function("CRATE.MX.order.length===4")
    page.evaluate("CRATE.mxPlay(false)")
    assert badges() == [1, 2, 3, 4]
    _menu(page, "mxsave")
    page.wait_for_function("!CRATE.MX._saving&&CRATE.MX.savedSig&&CRATE.MX.savedSig===CRATE.mxSig()", timeout=20000)
    want = page.evaluate("CRATE.MX.num")
    assert want == {"pd": 1, "os": 2, nid: 3, page.evaluate("CRATE.MX.order[3]"): 4}
    page.evaluate("CRATE.MX.num={};CRATE.MX.numNext=1")
    _open_saved(page, "unnumbered")
    page.wait_for_function("CRATE.MX.name==='unnumbered'&&CRATE.MX.savedSig", timeout=20000)
    page.evaluate("CRATE.mxPlay(false)")
    assert page.evaluate("[CRATE.MX.num,CRATE.MX.numNext]") == [want, 5]
    assert "dirty" not in (page.locator("#mxsave").get_attribute("class") or "")
    page.click("#snplay")                                                                  # the play strip's cards
    page.wait_for_function("CRATE.PB.on&&CRATE.PB.ready", timeout=120000)
    assert page.inner_text(f'[data-pbrow="{nid}"] [data-pbside="a"] .tkno') == "3"
    page.click("#pbback")
    page.evaluate("CRATE.mxPlay(false);localStorage.removeItem('dcStems')")


def test_auto_hold_is_saved_with_the_mix(site, page):
    """auto's hold (4, 8 or 16 bars) is the mix's: it opens as saved (8 for a save from before it), auto holds that
    long, and a change is kept in the mixer's state and in a saved mix."""
    _shot_strip(site, page, bpm=240, hold=4)                  # 240 bpm: a bar lasts 1 s
    page.click("#snplay")
    page.wait_for_function("CRATE.PB.on&&CRATE.PB.ready&&CRATE.PB.playing&&CRATE.PB.nextReady", timeout=120000)
    assert page.input_value("#pbhold") == "4" and page.evaluate("CRATE.PB.hold") == 4
    page.click("#pbauto")
    page.wait_for_function("CRATE.PB.ph&&CRATE.PB.ph.kind==='hold'")
    assert "of 4" in page.inner_text("#pbstat")
    held = page.evaluate("CRATE.PB.ph.from")
    page.wait_for_function("CRATE.PB.ph&&CRATE.PB.ph.kind==='move'", timeout=15000)
    assert abs(page.evaluate("CRATE.PB.ph.from") - held - 4.0) < 1e-6           # held 4 bars, then the move
    page.wait_for_function("CRATE.PB.i===1", timeout=20000)                     # and on to B by itself
    page.click("#pbauto")
    page.select_option("#pbhold", "16")
    assert page.evaluate("[CRATE.MX.autoHold,JSON.parse(localStorage.getItem('dcStems')).autoHold]") == [16, 16]
    page.click("#pbback")
    page.wait_for_selector("#snplay")
    name = "held"                                                              # (short: a long name in the menu widens the mixer's head)
    _name(page,name); _menu(page, "mxsave")
    page.wait_for_function("!CRATE.MX._saving&&CRATE.MX.savedSig&&CRATE.MX.savedSig===CRATE.mxSig()", timeout=20000)
    saved = json.load(urllib.request.urlopen(urllib.request.Request(site["base"] + "api/stems/saved", data=b'{"full": true}', method="POST")))["mixes"]
    state = {m["name"]: m["state"] for m in saved}[name]
    assert state["autoHold"] == 16
    page.evaluate("CRATE.MX.autoHold=8")
    page.wait_for_function("(CRATE.MX.saved||[]).length")
    _open_saved(page, name)                                                    # open it again
    page.wait_for_function("n=>CRATE.MX.autoHold===16&&CRATE.MX.name===n", arg=name, timeout=20000)
    page.evaluate("CRATE.mxPlay(false)")
    page.click("#snplay")
    page.wait_for_function("CRATE.PB.on&&CRATE.PB.ready", timeout=120000)
    assert page.input_value("#pbhold") == "16"
    page.click("#pbback")
    old = dict(state); old.pop("autoHold"); old["name"] = ""
    _reload_with(page, old)                                                     # a save from before the hold: 8
    page.wait_for_function("typeof st!=='undefined'&&!!(window.CRATE&&CRATE.MX&&CRATE.MX.snaps&&CRATE.MX.snaps.length===3)", timeout=30000)
    assert page.evaluate("[CRATE.MX.autoHold,CRATE.PB.hold]") == [8, 8]
    page.evaluate("CRATE.mxPlay(false);localStorage.removeItem('dcStems')")


def test_export_as_the_strip_plays(site, page):
    """⇩ Ableton laid out "as the strip plays" (in the menu with two snapshots or more): the bars menu goes, the request
    carries the mix's hold and transitions, and the set that comes back is the strip's run."""
    from digitalcrate import als
    saved = _shot_strip(site, page, hold=16)
    _exopen(page)
    assert page.evaluate("[...document.querySelectorAll('#mxexlay option')].map(o=>o.value)") == ["session", "arrangement", "both", "strip"]
    page.select_option("#mxexlay", "strip")
    page.wait_for_function("document.querySelector('#mxexbars')&&document.querySelector('#mxexbars').hidden")
    sent = []
    def _go(route):
        body = json.loads(route.request.post_data)
        sent.append(body)
        route.continue_(post_data=json.dumps(dict(body, reveal=False)))   # (no Finder window)
    page.route("**/api/stems/export", _go)
    _export(page)
    page.wait_for_function("/Live set|export failed/.test(document.querySelector('#toast').textContent)", timeout=180000)
    page.unroute("**/api/stems/export")
    ex = sent[0]
    assert ex["layout"] == "strip" and ex["hold"] == 16 and ex["trans"] == saved["trans"] and len(ex["sections"]) == 3
    try:
        als.template()
    except FileNotFoundError:
        return                                                                  # (no Live here to build the set from)
    toast = page.inner_text("#toast")
    assert "the strip's run in the arrangement: 3 snapshots held 16 bars each, 2 transitions, 52 bars in all" in toast, toast
    assert "and 3 scenes in Session View" in toast, toast                      # (each snapshot a scene too)
    page.evaluate("CRATE.mxPlay(false);localStorage.removeItem('dcStems')")


def test_a_failed_info_call_keeps_the_pair_playing(site, page):
    """When the server cannot answer for the next pair, ▶ leaves the view where it is and the sound playing; nothing
    is marked missing."""
    _strip(site, page, three=True)
    page.click("#snplay")
    page.wait_for_function("CRATE.PB.on&&CRATE.PB.ready&&CRATE.PB.playing&&CRATE.PB.nextReady", timeout=90000)
    _set(page, "#pbm", 100)
    page.wait_for_function("!document.querySelector('#pbnext').disabled")
    page.evaluate("""(()=>{const api=CRATE.api;CRATE.api=(p,b)=>p==='api/stems/info'?Promise.reject(new Error('down')):api(p,b)})()""")
    page.click("#pbnext")
    page.wait_for_timeout(1500)
    assert page.evaluate("[CRATE.PB.i,CRATE.PB.ready,!!(CRATE.PB.voice('drums','b')&&CRATE.PB.voice('drums','b').src)]") == [0, True, True]
    assert "missing" not in page.inner_text("#pb")


def test_changing_the_length_during_auto_does_not_jump(site, page):
    """A new transition length while auto is moving changes its speed from where the master is, not its position."""
    _strip(site, page, bpm=200, three=True)
    page.click("#snplay")
    page.wait_for_function("CRATE.PB.on&&CRATE.PB.ready&&CRATE.PB.playing&&CRATE.PB.nextReady", timeout=90000)
    page.evaluate("CRATE.PB.setHold(1)")
    page.click("#pbauto")                                    # over 8 bars: 9.6 s
    page.wait_for_function("CRATE.PB.m>0.3", timeout=20000)
    page.select_option("#pbbars", "2")
    page.wait_for_timeout(150)
    assert page.evaluate("CRATE.PB.m") < 0.6 and page.evaluate("CRATE.PB.i") == 0


def test_snapshot_says_when_the_mixer_has_moved_on(site, page):
    """Edits change the mixer, not the snapshot it came from: the strip says so and points at ↻ replace."""
    r = subprocess.run([sys.executable, "-c", STEM_SONGS], env=site["env"], capture_output=True, text=True)
    assert "STEMS OK" in r.stdout, r.stderr[-2000:]
    page.evaluate("localStorage.removeItem('dcStems')")
    page.reload()
    page.wait_for_function("typeof st!=='undefined'&&window.CRATE&&CRATE.MX", timeout=30000)
    page.click("#tabM")
    page.wait_for_selector("#mxall")
    page.click("#mxall")
    # (the whole deal first: a snapshot taken mid-deal freezes the key, and a slow machine's later deals then find no part)
    page.wait_for_function("CRATE.MX.on&&['drums','bass','vocals','other'].every(s=>CRATE.MX.slots[s]&&CRATE.MX.slots[s].buf)", timeout=90000)
    page.click("#sncap")
    page.wait_for_selector("#snrep")
    assert "dirty" not in (page.locator("#snrep").get_attribute("class") or "")
    sid = page.evaluate("CRATE.MX.order.find(id=>CRATE.MX.slots[id]&&CRATE.MX.slots[id].buf)")
    page.click(f'[data-mxmute="{sid}"]')
    page.wait_for_function("document.querySelector('#snrep').classList.contains('dirty')", timeout=5000)
    assert "changed since A: kept in A when you move on" in page.inner_text("#snnote")
    assert page.evaluate(f"CRATE.MX.snaps[0].slots['{sid}'].mute") is False      # the snapshot itself is untouched
    page.click("#snrep")
    page.wait_for_function("!document.querySelector('#snrep').classList.contains('dirty')", timeout=5000)
    assert page.evaluate(f"CRATE.MX.snaps[0].slots['{sid}'].mute") is True       # ↻ wrote the change into it
    # a snapshot click replaces the mixer: when what was there isn't in any snapshot, it can be undone
    _more(page, sid)
    page.click(f'[data-mxdel="{sid}"]')
    page.wait_for_function(f"!CRATE.MX.slots['{sid}']", timeout=10000)
    page.click('[data-sn="0"]')
    page.wait_for_function(f"CRATE.MX.snapSel===0&&CRATE.MX.slots['{sid}']&&CRATE.MX.slots['{sid}'].buf", timeout=120000)
    page.wait_for_selector("#snundo")
    page.click("#snundo")
    page.wait_for_function(f"!CRATE.MX.slots['{sid}']&&CRATE.MX.snapSel===null", timeout=30000)
    # clear all is a clean slate: the strip goes too (asked once more first), so it can't tag along into the next one
    page.click("#mxfile")                                                          # (the name menu, open)
    place = page.evaluate("JSON.stringify([...document.querySelectorAll('#mxfile,#mxclear,#mxexport')].map(b=>{const r=b.getBoundingClientRect();return [Math.round(r.left),Math.round(r.top),Math.round(r.width)]}))")
    _menu(page, "mxclear")
    # asking first: the item says so in place, the menu stays open (nothing in the bar moves)
    assert page.evaluate("CRATE.MX.snaps.length") == 1 and page.inner_text("#mxclear") == "sure?" and page.is_visible("#mxclear")
    assert place == page.evaluate("JSON.stringify([...document.querySelectorAll('#mxfile,#mxclear,#mxexport')].map(b=>{const r=b.getBoundingClientRect();return [Math.round(r.left),Math.round(r.top),Math.round(r.width)]}))")
    _menu(page, "mxclear")
    assert page.evaluate("CRATE.MX.snaps.length") == 0 and page.evaluate("Object.keys(CRATE.MX.slots).length") == 0
    page.evaluate("CRATE.mxPlay(false)")
    page.evaluate("localStorage.removeItem('dcStems')")
    page.click("#tabS")


def test_reverb_has_a_tail_that_decays_and_is_stereo(page):
    """The mixer's reverb, measured offline: a short burst rings on, dies away at about the decay time, and left and
    right differ (it is wide). A longer decay rings longer."""
    r = page.evaluate("""async()=>{
      const run=async(type,decay)=>{const sr=44100,c=new OfflineAudioContext(2,sr*4,sr),out=c.createGain();out.connect(c.destination);
        const rv=BLEND.reverb(c,out,{type,decay}),b=c.createBuffer(1,Math.floor(0.03*sr),sr),d=b.getChannelData(0);
        for(let i=0;i<d.length;i++)d[i]=Math.sin(i*0.9)*Math.sin(i*0.31)*0.8;            // a 30 ms burst with highs and mids
        const s=c.createBufferSource();s.buffer=b;s.connect(rv.in);s.start(0);
        const o=await c.startRendering(),L=o.getChannelData(0),R=o.getChannelData(1);
        const rms=(x,a,z)=>{let e=0;const i0=Math.floor(a*sr),i1=Math.floor(z*sr);for(let i=i0;i<i1;i++)e+=x[i]*x[i];return Math.sqrt(e/(i1-i0))};
        let num=0,dl=0,dr=0;for(let i=Math.floor(0.1*sr);i<sr;i++){num+=L[i]*R[i];dl+=L[i]*L[i];dr+=R[i]*R[i]}
        return {early:rms(L,0.1,0.3),late:rms(L,decay-0.1,decay+0.1),end:rms(L,3.5,3.9),corr:num/Math.sqrt(dl*dr+1e-20)}};
      return {plate:await run('plate',1.5),hall:await run('hall',3.0)}}""")
    import math
    p, h = r["plate"], r["hall"]
    assert p["early"] > 1e-4                                            # it rings on after the 30 ms burst
    drop = 20 * math.log10(p["late"] / p["early"])                      # by the decay time it is far down
    assert -70 < drop < -30, drop
    assert abs(p["corr"]) < 0.4                                         # left and right are different: wide, not mono
    assert h["end"] > 5 * p["end"]                                      # the hall is still ringing when the plate is gone


def test_mashup_reverb_send_and_bar_axis(site, page):
    """A slot's REVERB send reaches the shared reverb; its type is set at the top; the waveform stays visible."""
    r = subprocess.run([sys.executable, "-c", STEM_SONGS], env=site["env"], capture_output=True, text=True)
    assert "STEMS OK" in r.stdout, r.stderr[-2000:]
    page.evaluate("localStorage.removeItem('dcStems')")
    page.reload()
    page.wait_for_function("typeof st!=='undefined'&&window.CRATE&&CRATE.MX", timeout=30000)
    page.click("#tabM")
    page.wait_for_selector("#mxall")
    page.click("#mxall")
    page.wait_for_function("Object.values(CRATE.MX.slots).some(p=>p&&p.buf)", timeout=90000)
    page.wait_for_function("CRATE.MX.on&&CRATE.MX.order.some(id=>CRATE.MX.slots[id]&&CRATE.MX.slots[id]._c)", timeout=90000)
    sid = page.evaluate("CRATE.MX.order.find(id=>CRATE.MX.slots[id]&&CRATE.MX.slots[id]._c)")   # (a slot's chain exists once it plays)
    page.evaluate("id=>CRATE.TR.set(id,'rev',50)", sid)
    page.wait_for_function(f"Math.abs(CRATE.MX.slots['{sid}']._c.rsend.gain.value-0.5)<0.02", timeout=5000)
    _device(page,sid,None)
    page.click(f'[data-mxrevon="{sid}"]')                                # off: nothing is sent, the setting is kept
    page.wait_for_function(f"CRATE.MX.slots['{sid}']._c.rsend.gain.value<0.02", timeout=5000)
    assert page.evaluate(f"CRATE.MX.slots['{sid}'].rev") == 0.5
    _bus(page)                                                           # (the reverb every send feeds: the Mix bus's Reverb card)
    page.select_option("#mxrvtype", "hall")
    page.wait_for_function("CRATE.MX.reverb.type==='hall'&&CRATE.MX.bus.rev.type==='hall'", timeout=5000)
    assert page.evaluate(f"document.querySelector('[data-mxwave=\"{sid}\"] canvas').height") > 40
    page.evaluate("CRATE.mxPlay(false)")
    page.evaluate("localStorage.removeItem('dcStems')")
    page.click("#tabS")


def test_mashup_one_shot_slot(site, page):
    """✦ one-shot: a library sample in a slot, placed on steps of a cycle of bars, played on the mixer's clock."""
    r = subprocess.run([sys.executable, "-c", STEM_SONGS], env=site["env"], capture_output=True, text=True)
    assert "STEMS OK" in r.stdout, r.stderr[-2000:]
    page.evaluate("localStorage.removeItem('dcStems')")
    page.reload()
    page.wait_for_function("typeof st!=='undefined'&&!!(window.CRATE&&CRATE.MX&&CRATE.mxAddOneShot)", timeout=30000)
    i = page.evaluate("S.findIndex(s=>s[F.kind]==='oneshot'&&s[F.dur]<2)")
    assert i >= 0
    page.evaluate(f"CRATE.mxAddOneShot({i})")                       # as ✦ Mashup in the sample panel does
    page.wait_for_function("CRATE.MX.order.some(id=>CRATE.MX.roles[id]==='oneshot'&&CRATE.MX.slots[id]&&CRATE.MX.slots[id].buf)", timeout=120000)
    sid = page.evaluate("CRATE.MX.order.find(id=>CRATE.MX.roles[id]==='oneshot')")
    page.click("#tabM")
    page.wait_for_selector(f'[data-mxstep="{sid}:0"]')
    assert page.locator(f'[data-mxrow="{sid}"] .mxst').count() == 16 and page.evaluate(f"CRATE.MX.slots['{sid}'].steps") == [0]
    page.evaluate("""id=>{
      const create = AC.createBufferSource.bind(AC);
      AC.createBufferSource = () => {
        const source = create(), start = source.start.bind(source);
        source.start = (...args) => { window.auditionRate = source.playbackRate.value; return start(...args); };
        return source;
      };
      CRATE.TR.set(id, 'st', 5);
      CRATE.TR.set(id, 'ct', 25);
    }""", sid)
    page.click(f'[data-mxaud="{sid}"]')
    assert page.evaluate("auditionRate") == pytest.approx(2 ** (5.25 / 12))
    page.click(f'[data-mxstep="{sid}:10"]')                          # a hit in the middle of the bar
    assert page.evaluate(f"CRATE.MX.slots['{sid}'].steps") == [0, 10]
    page.select_option(f'[data-mxlen="{sid}"]', "2")                 # a two-bar cycle: 32 steps, the hits stay
    assert page.locator(f'[data-mxrow="{sid}"] .mxst').count() == 32
    page.click(f'[data-mxstep="{sid}:30"]')                          # ... and one at the end of bar 2
    assert page.evaluate(f"CRATE.MX.slots['{sid}'].steps") == [0, 10, 30]
    # trim: drag across the small waveform to choose the piece that plays; double-click for the whole sample
    page.click(f'[data-tredit="{sid}:shape"]')
    tb = page.locator(f'canvas[data-mxtrim="{sid}"]').bounding_box()
    page.mouse.move(tb["x"] + tb["width"] * 0.25, tb["y"] + 10)
    page.mouse.down()
    page.mouse.move(tb["x"] + tb["width"] * 0.75, tb["y"] + 10, steps=5)
    page.mouse.up()
    tr = page.evaluate(f"CRATE.MX.slots['{sid}'].trim")
    assert abs(tr[0] - 0.25) < 0.03 and abs(tr[1] - 0.75) < 0.03
    page.dblclick(f'canvas[data-mxtrim="{sid}"]')
    assert page.evaluate(f"CRATE.MX.slots['{sid}'].trim") is None
    page.click(f'[data-tredit="{sid}:fx"]')
    _device(page,sid,None)
    page.click(f'[data-mxhk="{sid}"]')
    page.wait_for_function("id=>!CRATE.MX.slots[id].hk", arg=sid)
    _device(page,sid,None)
    harmonics = page.locator(f'[data-mxharm="{sid}"]')
    harmonics.click()
    assert harmonics.get_attribute("aria-pressed") == "true"
    # Audition after each change so the browser is pulling audio through the harmonics path.
    page.click(f'[data-mxaud="{sid}"]')
    page.wait_for_function("id=>Math.abs(CRATE.MX.slots[id]._c.hg.gain.value-0.35)<0.01", arg=sid)
    assert page.evaluate("id=>JSON.parse(localStorage.getItem('dcStems')).slots[id].harm", sid) == 1
    harmonics.click()
    assert harmonics.get_attribute("aria-pressed") == "false"
    page.click(f'[data-mxaud="{sid}"]')
    page.wait_for_function("id=>CRATE.MX.slots[id]._c.hg.gain.value<0.01", arg=sid)
    # ⤢ the large trim view: the same drag on a much wider waveform, shift for fine, nudges of 5 ms
    page.click(f'[data-tredit="{sid}:shape"]')
    big = page.locator(f'canvas.mxtrim.big[data-mxtrim="{sid}"]')
    bb = big.bounding_box()
    assert bb["width"] >= tb["width"] and bb["height"] == 84
    page.mouse.move(bb["x"] + bb["width"] * 0.2, bb["y"] + 40)
    page.mouse.down()
    page.mouse.move(bb["x"] + bb["width"] * 0.6, bb["y"] + 40, steps=5)
    page.mouse.up()
    tr = page.evaluate(f"CRATE.MX.slots['{sid}'].trim")
    assert abs(tr[0] - 0.2) < 0.01 and abs(tr[1] - 0.6) < 0.01
    # on an edge the pointer shows ↔ and a drag moves that edge only; elsewhere it is a cross (a drag draws a new piece)
    cur = lambda: page.locator(f'canvas.mxtrim.big[data-mxtrim="{sid}"]').evaluate("e=>getComputedStyle(e).cursor")
    page.mouse.move(bb["x"] + bb["width"] * 0.45, bb["y"] + 40)
    assert cur() == "crosshair"
    page.mouse.move(bb["x"] + bb["width"] * 0.2 + 5, bb["y"] + 40)
    assert cur() == "ew-resize"
    page.mouse.down()
    page.mouse.move(bb["x"] + bb["width"] * 0.3 + 5, bb["y"] + 40, steps=5)
    page.mouse.up()
    tr = page.evaluate(f"CRATE.MX.slots['{sid}'].trim")
    assert abs(tr[0] - 0.3) < 0.01 and abs(tr[1] - 0.6) < 0.01                       # the right edge stayed
    dur = page.evaluate(f"CRATE.MX.slots['{sid}'].buf.duration")
    page.click(f'[data-mxnudge="{sid}:0:1"]')                        # the start, 5 ms later
    assert abs(page.evaluate(f"CRATE.MX.slots['{sid}'].trim[0]") - (tr[0] + 0.005 / dur)) < 1e-6
    assert "start" in page.inner_text(f'[data-mxtrimtxt="{sid}"]')
    page.click(f'[data-mxtrimall="{sid}"]')
    assert page.evaluate(f"CRATE.MX.slots['{sid}'].trim") is None
    # fades, and warping the piece to an exact length at the tempo (its pitch kept)
    page.evaluate(f"(()=>{{const e=document.querySelector('[data-mxfade=\"{sid}:fout\"]');e.value=120;e.dispatchEvent(new Event('input',{{bubbles:true}}));e.dispatchEvent(new Event('change',{{bubbles:true}}))}})()")
    assert page.evaluate(f"CRATE.MX.slots['{sid}'].fout") == 120
    beat = 60 / page.evaluate("CRATE.MX.bpm")
    fit = next(b for b in (1, 2, 4, 8) if 0.45 < b * beat / dur < 2.4)
    _calls(page)
    page.select_option(f'[data-mxwarp="{sid}"]', str(fit))
    page.wait_for_function(f"(p=>p.warp==={fit}&&p.wbuf&&Math.abs(p.wbuf.duration-{fit * beat})<0.01)(CRATE.MX.slots['{sid}'])", timeout=120000)
    assert page.evaluate("__calls.filter(c=>c[0]==='api/stems/oswarp').at(-1)[1].semis") == 5.25
    page.evaluate("id=>CRATE.TR.set(id,'ct',-20)", sid)
    page.wait_for_function("id=>CRATE.MX.slots[id]._wkey?.endsWith('|4.8')", arg=sid)
    page.select_option(f'[data-mxwarp="{sid}"]', "0")
    page.wait_for_function(f"!CRATE.MX.slots['{sid}'].wbuf", timeout=20000)
    # ... or to any length in beats (a 16th is 0.25; anything finer can be typed)
    odd = round(fit * 1.1, 2)
    page.fill(f'[data-mxwarpn="{sid}"]', str(odd)); page.dispatch_event(f'[data-mxwarpn="{sid}"]', "change")
    page.wait_for_function(f"(p=>p.warp==={odd}&&p.wbuf&&Math.abs(p.wbuf.duration-{odd * beat})<0.01)(CRATE.MX.slots['{sid}'])", timeout=120000)
    assert f"fit {odd:g} beats" in page.inner_text(f'[data-mxwarp="{sid}"]')
    page.fill(f'[data-mxwarpn="{sid}"]', ""); page.dispatch_event(f'[data-mxwarpn="{sid}"]', "change")
    page.wait_for_function(f"!CRATE.MX.slots['{sid}'].wbuf", timeout=20000)
    page.click(f'[data-tredit="{sid}:shape"]')              # done
    assert page.locator(".mxtrimbox").count() == 0
    # ⧉ duplicate: the same sample, placement and settings in a new slot right below
    _more(page, sid)
    page.click(f'[data-mxdup="{sid}"]')
    dup = page.evaluate(f"CRATE.MX.order[CRATE.MX.order.indexOf('{sid}')+1]")
    assert page.evaluate(f"CRATE.MX.roles['{dup}']") == "oneshot" and page.evaluate(f"CRATE.MX.slots['{dup}'].steps") == [0, 10, 30]
    assert page.evaluate(f"CRATE.MX.slots['{dup}'].sample===CRATE.MX.slots['{sid}'].sample&&!!CRATE.MX.slots['{dup}'].buf")
    page.click(f'[data-mxstep="{dup}:4"]')                           # the copy is its own: changing it leaves the original
    assert page.evaluate(f"CRATE.MX.slots['{sid}'].steps") == [0, 10, 30]
    _more(page, dup)
    page.click(f'[data-mxdel="{dup}"]')
    _more(page, dup)
    page.click(f'[data-mxrm="{dup}"]')
    page.wait_for_function(f"!CRATE.MX.order.includes('{dup}')", timeout=10000)
    page.click("#mxplay")                                            # it plays on the bar clock, through its own chain
    page.wait_for_function(f"CRATE.MX.on&&CRATE.MX.slots['{sid}']._c&&CRATE.MX.slots['{sid}']._next>0", timeout=20000)
    page.click(f'[data-mxstep="{sid}:10"]')
    assert page.evaluate(f"CRATE.MX.slots['{sid}'].steps") == [0, 30]
    page.click("#mxplay")
    # 🎲 on a one-shot slot asks the server for one (no sample named): it answers, even when the library has none to offer
    r = json.load(urllib.request.urlopen(urllib.request.Request(site["base"] + "api/stems/oneshot", data=json.dumps(
        {"state": {"bpm": 100, "key": None, "slots": {}}, "n": 1, "path": None}).encode(), method="POST")))
    assert "part" in r and "error" not in r
    page.reload()                                                    # it comes back with its placement
    page.wait_for_function(f"window.CRATE&&CRATE.MX&&CRATE.MX.slots['{sid}']&&CRATE.MX.slots['{sid}'].n===2", timeout=30000)
    assert page.evaluate(f"CRATE.MX.slots['{sid}'].steps") == [0, 30]
    page.evaluate("localStorage.removeItem('dcStems')")
    page.click("#tabS")


def test_saving_under_a_new_name_asks_about_another_ones_snapshots(site, page):
    """A strip that came with one saved combination doesn't silently become part of another."""
    _mixer(site, page)
    page.click("#sncap")
    page.wait_for_selector("#snrep")
    _name(page,"first one")
    page.evaluate("""() => {
        const api = CRATE.api;
        CRATE.api = (path, body) => path === 'api/stems/save'
            ? new Promise(resolve => { window.releaseSave = () => { CRATE.api = api; resolve(api(path, body)); }; })
            : api(path, body);
    }""")
    _menu(page, "mxsave")
    assert page.locator("#mxsave").is_disabled() and "saving" in page.inner_text("#mxsave").lower()
    page.evaluate("CRATE.mxSync()")
    assert page.locator("#mxsave").is_disabled() and "saving" in page.inner_text("#mxsave").lower()
    page.evaluate("releaseSave()")
    page.wait_for_function("!document.querySelector('#mxsave').disabled && !document.querySelector('#mxsave').classList.contains('dirty')", timeout=10000)
    _name(page,"second one")
    _menu(page, "mxsave")
    page.wait_for_selector(".mxask")                                 # asked, not saved yet
    page.click("#mxdropsn")
    page.wait_for_function("CRATE.MX.name==='second one'&&CRATE.MX.snaps.length===0", timeout=10000)
    page.wait_for_function("!document.querySelector('#mxsave').classList.contains('dirty')", timeout=10000)   # saved
    saved = json.load(urllib.request.urlopen(urllib.request.Request(site["base"] + "api/stems/saved", data=b'{"full": true}',
                                                                   method="POST")))["mixes"]
    by = {m["name"]: m["state"] for m in saved}
    assert len(by["first one"]["snaps"]) == 1 and len(by["second one"].get("snaps") or []) == 0
    page.evaluate("CRATE.mxPlay(false)")
    page.evaluate("localStorage.removeItem('dcStems')")
    page.click("#tabS")


TRACKS_MATHS = [
    ("TR.resizeEnd({bar0:104,n:8,k:1},114,177)", {"bar0": 104, "n": 10}),
    ("TR.resizeEnd({bar0:104,n:8,k:1},100,177)", {"bar0": 104, "n": 1}),
    ("TR.resizeEnd({bar0:104,n:8,k:1},130,177)", {"bar0": 104, "n": 16}),
    ("TR.resizeEnd({bar0:170,n:4,k:1},190,177)", {"bar0": 170, "n": 7}),      # stops at the song's last bar line
    ("TR.resizeEnd({bar0:10,n:4,k:2},21,100)", {"bar0": 10, "n": 6}),         # half-time: every second line
    ("TR.resizeEnd({bar0:10,n:4,k:0.5},13,100)", {"bar0": 10, "n": 6}),       # double-time: two mixer bars a line
    ("TR.resizeEnd({bar0:10,n:4,k:0.5},30,100)", {"bar0": 10, "n": 16}),
    ("TR.resizeStart({bar0:104,n:8,k:1},108,177)", {"bar0": 108, "n": 4}),
    ("TR.resizeStart({bar0:104,n:8,k:1},120,177)", {"bar0": 111, "n": 1}),
    ("TR.resizeStart({bar0:4,n:8,k:1},-3,177)", {"bar0": 0, "n": 12}),
    ("TR.moveTo({bar0:104,n:8,k:1},175,177)", {"bar0": 169, "n": 8}),
    ("TR.moveTo({bar0:104,n:8,k:1},-5,177)", {"bar0": 0, "n": 8}),
    ("TR.nudge({bar0:104,n:8,k:1},1,177)", {"bar0": 105, "n": 8}),
    ("TR.grow({bar0:104,n:8,k:1},-1,177)", {"bar0": 104, "n": 7}),
    ("TR.grow({bar0:104,n:1,k:1},-1,177)", {"bar0": 104, "n": 1}),
    ("[3.9,-1,99].map(t=>TR.floorBar([0,2,4,6,8],t))", [1, 0, 3]),
    ("[2.9,3.1,99,-1].map(t=>TR.nearLine([0,2,4,6,8],t))", [1, 2, 4, 0]),
    ("[[100,160,158],[100,160,104],[100,160,130],[100,160,50],[100,106,104],[100,106,101]].map(a=>TR.hit(...a))",
     ["end", "start", "move", "out", "end", "start"]),
    ("TR.zoom(0,300,0.5,0.5,300,4)", [75, 225]), ("TR.zoom(0,300,0.5,4,300,4)", [0, 300]), ("TR.zoom(100,104,0,0.1,300,4)", [100, 104]),
    ("TR.pan(100,200,150,300)", [200, 300]), ("TR.pan(100,200,-500,300)", [0, 100]),
    ("TR.loopView(100,116,2,300)", [84, 132]), ("TR.loopView(2,6,2,300)", [0, 10]),
    ("[{bar0:104,n:8,k:1},{bar0:43,n:1,k:1},{bar0:10,n:4,k:2}].map(TR.barsText)",
     ["bars 105–112 · 8 bars", "bar 44 · 1 bar", "bars 11–18 · 4 bars"]),
    ("[TR.semis(4,{ct:25}),TR.semis(0,{}),TR.srcBars(4,2),TR.srcBars(1,0.5),TR.MAXN]", [4.25, 0, 8, 1, 16]),
    # pitch areas: a new one splits what it overlaps; 0 clears; equal neighbours merge; kept inside the loop
    ("TR.prSet([[0,16,3]],8,24,-2,32)", [[0, 8, 3], [8, 24, -2]]),
    ("TR.prSet([[0,16,3]],4,8,0,32)", [[0, 4, 3], [8, 16, 3]]),
    ("TR.prSet([[0,8,2]],8,16,2,16)", [[0, 16, 2]]),
    ("TR.prSet(undefined,12,40,5,32)", [[12, 32, 5]]),
    ("TR.prSet([[0,4,1]],0,4,30,16)", [[0, 4, 12]]),
    ("[0,7,8,15,16].map(s=>TR.prAt([[8,16,3]],s))", [0, 0, 3, 3, 0]),
    ("[TR.prKey([[0,16,3],[32,48,-2]]),TR.prAt(undefined,3)]", ["0-16+3,32-48-2", 0]),
]

def test_tracks_maths(page):
    for js, want in TRACKS_MATHS:
        assert page.evaluate(f"(()=>{{const TR=CRATE.TR;return {js}}})()") == want, js


def _calls(page, *, block_prefetch=False):
    """Record every api call the page makes from now on, as [path, body]."""
    page.evaluate("""blockPrefetch => {
        if (window.__calls) return;
        window.__calls = [];
        // An in-flight recommendation must not add a background render to a drag test.
        if (blockPrefetch) CRATE.MX.pre = {};
        const api = CRATE.api;
        CRATE.api = (path, body) => {
            if (blockPrefetch && path === 'api/stems/pick' && !Object.hasOwn(body, 'track')) {
                return Promise.resolve({part: null});
            }
            __calls.push([path, body]);
            return api(path, body);
        };
    }""", block_prefetch)

def test_pitch_is_two_numbers_you_drag(site, page):
    _mixer(site, page)
    for slot in ("drums", "bass", "vocals", "other"):
        assert page.locator(f'[data-v="{slot}:st"]').count() == 1 and page.locator(f'[data-v="{slot}:ct"]').count() == 1
    _calls(page, block_prefetch=True)
    box = page.locator('[data-v="bass:ct"]').bounding_box()
    x, y = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2
    page.mouse.move(x, y); page.mouse.down(); page.mouse.move(x + 10, y); page.mouse.move(x + 40, y)   # 320 px for 200 cents
    assert page.evaluate("__calls.filter(c=>c[0]==='api/stems/render').length") == 0 or page.evaluate('CRATE.MX.on')     # (asked for as it moves, while it plays)
    assert not page.evaluate("JSON.parse(localStorage.getItem('dcStems')).slots.bass.ct")     # and nothing is kept
    page.mouse.up()
    page.wait_for_function("""() => {
        const p = CRATE.MX.slots.bass, key = CRATE.MX.info?.slots.bass?.semis;
        const bassRender = __calls.filter(([path, body]) => path === 'api/stems/render' && body.stem === 'bass').at(-1);
        return p.ct === 25 && p.buf && !p._loading && bassRender?.[1].semis === key + 0.25;
    }""")
    page.evaluate("CRATE.TR.set('drums','st',2)")
    page.wait_for_function("__calls.some(c=>c[0]==='api/stems/render'&&c[1].stem==='drums'&&c[1].semis===2)")
    page.focus('[data-v="bass:st"]'); page.keyboard.press("ArrowUp")
    page.wait_for_function("CRATE.MX.slots.bass.off===1")
    page.dblclick('[data-v="bass:ct"]')
    page.wait_for_function("(CRATE.MX.slots.bass.ct||0)===0")
    assert "+1 st" in page.inner_text('[data-v="bass:st"]')
    page.evaluate("CRATE.TR.set('vocals','ct',-30)")
    assert page.evaluate("JSON.parse(localStorage.getItem('dcStems')).slots.vocals.ct") == -30
    # the strip: the same part at other cents is a change, not the same audio
    assert page.evaluate("(()=>{const a=CRATE.MX.slots.vocals;return BLEND.sameAudio(a,{...a,ct:0})})()") is False


def _box(page, sel):
    return page.evaluate("s=>{const r=document.querySelector(s).getBoundingClientRect();return {l:r.left,t:r.top,r:r.right,b:r.bottom}}", sel)

def _one_shot(page):
    """Put a short library one-shot in a new slot, as ✦ Mashup in the sample panel does. -> its slot id"""
    i = page.evaluate("S.findIndex(s=>s[F.kind]==='oneshot'&&s[F.dur]<2)")
    assert i >= 0
    page.evaluate(f"CRATE.mxAddOneShot({i})")
    try:
        page.wait_for_function("CRATE.MX.order.some(id=>CRATE.MX.roles[id]==='oneshot'&&CRATE.MX.slots[id]&&CRATE.MX.slots[id].buf)", timeout=120000)
    except Exception:
        pytest.fail("the one-shot never loaded: " + json.dumps(page.evaluate(_MX_STATE)))
    page.click("#tabM")
    return page.evaluate("CRATE.MX.order.find(id=>CRATE.MX.roles[id]==='oneshot')")

def test_eq_high_knob_low_pass_and_harmonics_through_the_eq(site, page):
    """The hi knob past -6 dB also rolls the top off: the chain's low-pass pair follows it (parked at Nyquist down to
    -6, 1.2 kHz at -12), and its tooltip says so. The harmonics go through the EQ with the part: a driven tone's
    overtones above 2 kHz lose at least 15 dB at hi -12 (they used to skip the EQ)."""
    _mixer(site, page)
    nyq = page.evaluate("CRATE.MX.slots.vocals._c.hlp.context.sampleRate/2")
    lp = "[CRATE.MX.slots.vocals._c.hlp.frequency.value,CRATE.MX.slots.vocals._c.hlp2.frequency.value]"
    page.evaluate("CRATE.TR.set('vocals','g2',-12)")
    page.wait_for_function(f"{lp}.every(f=>Math.abs(f-1200)<1)")
    assert page.evaluate("CRATE.MX.slots.vocals._c.hi.gain.value") == pytest.approx(-12, abs=0.1)
    page.evaluate("CRATE.TR.set('vocals','g2',-9)")
    page.wait_for_function(f"{lp}.every(f=>Math.abs(f-BLEND.eqLowpassHz(-9,1e9))<1)")
    assert page.evaluate("BLEND.eqLowpassHz(-9,1e9)") == pytest.approx(20000 * (1200 / 20000) ** 0.5, rel=1e-6)
    page.evaluate("CRATE.TR.set('vocals','g2',-6)")
    page.wait_for_function(f"{lp}.every(f=>Math.abs(f-{nyq})<1)")
    assert page.evaluate("[BLEND.eqLowpassHz(0,22050),BLEND.eqLowpassHz(6,22050),BLEND.eqLowpassHz(-6,22050)]") == [22050] * 3
    _device(page,'vocals',None)
    assert page.locator('[data-eqpoint]').count()==8
    assert page.evaluate('BLEND.eq8(CRATE.MX.slots.vocals)[3].on') is False
    page.evaluate("CRATE.TR.set('vocals','g2',0)")
    top = page.evaluate("""async()=>{
      const sr=44100,n=sr,out={};
      for(const hi of [0,-12]){
        const ctx=new OfflineAudioContext(1,n,sr),bus={in:ctx.createGain(),env:ctx.createGain()},c=BLEND.mkChain(ctx,ctx.destination,bus);
        BLEND.applyChain(c,{gain:1,eq:[0,0,hi],send:0,delay:0.1,harm:1,hk:'drive',rev:0,key:false,duck:0},0);
        const o=ctx.createOscillator(),g=ctx.createGain();o.frequency.value=440;g.gain.value=0.3;o.connect(g);g.connect(c.in);o.start();
        const y=(await ctx.startRendering()).getChannelData(0).slice(n/2),m=y.length;
        let e=0;for(let k=Math.ceil(2000*m/sr);k<m/2;k+=7){let re=0,im=0;for(let i=0;i<m;i+=1){const a=2*Math.PI*k*i/m;re+=y[i]*Math.cos(a);im-=y[i]*Math.sin(a)}e+=re*re+im*im}
        out[hi]=10*Math.log10(e);
      }
      return out}""")
    assert top["0"] - top["-12"] >= 15


def _chain_in_view(page):
    assert page.locator('.trfxrail').count()==1
    assert page.evaluate("document.documentElement.scrollWidth<=innerWidth")
    assert page.locator('.trfxrail').evaluate("""e=>{
        const r=e.getBoundingClientRect(),old=e.scrollLeft;
        e.scrollLeft=e.scrollWidth;
        const last=e.querySelector('.trfxgroup:last-child').getBoundingClientRect();
        const ok=r.left>=0&&r.right<=innerWidth+1&&last.right<=r.right+1;
        e.scrollLeft=old;return ok;
    }""")


def _open_pending_pitch(page):
    slot=page.evaluate('CRATE.TR.selected')
    button=page.locator(f'[data-tredit="{slot}:pitch"]')
    if button.get_attribute('aria-expanded')!='true':button.click()


def _device(page, slot, device):
    page.click(f'[data-mxrow="{slot}"] .trname')
    button=page.locator(f'[data-tredit="{slot}:fx"]')
    if button.get_attribute('aria-expanded')!='true':button.click()
    if device:page.locator(f'[data-mxrow="{slot}"] [data-dev="{device}"]').scroll_into_view_if_needed()


def test_effects_are_numbers_in_selected_track_chain(site, page):
    _mixer(site, page)
    def devs(s):
        _device(page,s,None)
        return  page.evaluate(f"[...document.querySelectorAll('[data-mxrow=\"{s}\"] .trdock .trcards>.trdev')].map(d=>d.dataset.dev).sort()")
    assert devs("drums") == sorted(["eq", "dly", "rev", "breath", "harm"])                        # (Transients: a drum loop's in its header)
    assert devs("vocals") == sorted(["eq", "dly", "rev", "breath", "harm", "clean", "tune", "tenv"])   # (Clean: on vocals and other; Tune: vocals)
    assert devs("bass") == sorted(["eq", "dly", "rev", "breath", "harm", "even", "duck", "tenv"])
    assert sorted(devs("other")) == sorted(["eq", "dly", "rev", "harm", "clean", "duck", "breath", "tenv", "wob"])   # (Warble: other)
    page.evaluate("CRATE.TR.set('bass','fb',60)")
    assert page.evaluate("JSON.parse(localStorage.getItem('dcStems')).slots.bass.fb") == 0.6
    page.evaluate("CRATE.TR.set('bass','dly',50)")
    page.wait_for_function("Math.abs(CRATE.MX.slots.bass._c.fb.gain.value-0.6)<0.02")
    assert page.evaluate("CRATE.MX.slots.drums._c.fb.gain.value") == pytest.approx(0.35, abs=0.01)   # untouched: as it was fixed
    _device(page,'vocals','eq')
    page.click('[data-eqband="vocals:1"]')   # (flat by default: band 1 is a low cut; band 2 is the first bell, which has the Gain)
    box = page.locator('[data-v="vocals:eq8Gain"]').bounding_box()
    x, y = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2
    page.mouse.move(x, y); page.mouse.down(); page.mouse.move(x + 9, y - 30); page.mouse.move(box["x"] + box["width"] * .75, y - 30)   # the fill is under the pointer; up and down is nothing
    page.wait_for_function("CRATE.MX.slots.vocals._c.eq8[1].gain.value>2")                 # heard while dragging
    page.mouse.up()
    assert page.evaluate("CRATE.MX.slots.vocals.eq8[1].gain") == 7.5                            # three quarters of the way from -15 to 15
    # the fill shows where it sits (from the middle for a ± value)
    assert page.evaluate("(()=>{const e=document.querySelector('[data-v=\"vocals:eq8Gain\"]');return [e.style.getPropertyValue('--a'),e.style.getPropertyValue('--w')]})()") == ["50.0%", "25.0%"]
    # ⇧ makes a drag five times finer
    _device(page,'other','rev')
    box = page.locator('[data-v="other:rev"]').bounding_box()
    x, y = box["x"], box["y"] + box["height"] / 2
    page.keyboard.down("Shift"); page.mouse.move(x, y); page.mouse.down(); page.mouse.move(x + 20, y); page.mouse.move(x + 60, y); page.mouse.up(); page.keyboard.up("Shift")
    assert page.evaluate("CRATE.MX.slots.other.rev*100") == pytest.approx(12 / box["width"] * 100, abs=.6)
    # a click lets you type the value; Enter sets it (inside its range), Esc leaves it
    page.click('[data-v="other:rev"] output')
    page.wait_for_selector('[data-v="other:rev"] input.trtype')
    page.keyboard.type("37"); page.keyboard.press("Enter")
    page.wait_for_function("Math.round(CRATE.MX.slots.other.rev*100)===37")
    page.click('[data-v="other:rev"] output')
    page.wait_for_selector('[data-v="other:rev"] input.trtype')
    page.keyboard.type("90"); page.keyboard.press("Escape")
    assert page.evaluate("Math.round(CRATE.MX.slots.other.rev*100)") == 37 and page.locator("input.trtype").count() == 0
    page.dblclick('[data-v="other:rev"]')                                              # a double-click still resets
    page.wait_for_function("(CRATE.MX.slots.other.rev||0)===0")
    page.wait_for_timeout(400)
    assert page.locator("input.trtype").count() == 0
    _device(page,'vocals','eq')
    page.click('[data-mxrow="vocals"] [data-mxeqon]')
    page.wait_for_function("Math.abs(CRATE.MX.slots.vocals._c.eq8[1].gain.value)<0.1")
    assert page.evaluate("CRATE.MX.slots.vocals.eq8[1].gain") == 7.5 and page.locator('[data-mxrow="vocals"] .trdev[data-dev="eq"].mxoff').count() == 1
    assert page.evaluate("CRATE.MX.slots.bass.dly") == pytest.approx(0.4)
    assert page.locator('[data-mxrow] input[data-mxeq], [data-mxrow] input[data-mxdly], [data-mxrow] select[data-mxdt], [data-mxrow] input[data-mxrev], [data-mxrow] input[data-mxduck]').count() == 0
    page.set_viewport_size({"width": 1280, "height": 800})
    _chain_in_view(page)
    os = _one_shot(page)
    assert devs(os) == sorted(["eq", "dly", "rev", "breath", "harm"])


EMOJI = "[\\u{1F300}-\\u{1FAFF}\\u{2600}-\\u{27BF}]"

def _more(page, slot):
    """Open a track's ⋯ menu (the moved controls are in it)."""
    if not page.locator(f'[data-mxrow="{slot}"].open').count():
        page.click(f'[data-trmore="{slot}"]')

def test_track_header_holds_every_control(site, page):
    _mixer(site, page)
    page.set_viewport_size({"width": 1280, "height": 800})
    for slot, word in (("drums", "Drums"), ("bass", "Bass"), ("vocals", "Vocals"), ("other", "Other")):
        row = f'[data-mxrow="{slot}"]'
        assert page.inner_text(f"{row} .trname").strip() == word
        h = _box(page, f"{row} .trh")
        for sel in (".trname", ".mxsrc", ".trbars", f'[data-v="{slot}:st"]', f'[data-v="{slot}:ct"]', "[data-mxroll]", f'[data-mxhist="{slot}:-1"]', f'[data-mxhist="{slot}:1"]', "[data-mxsolo]",
                    "[data-mxmute]", "input[data-mxdb]", "[data-trmore]", "[data-mxshut]"):
            b = _box(page, f"{row} .trh {sel}")
            assert b["l"] >= h["l"] - 1 and b["r"] <= h["r"] + 1 and b["r"] <= 1280 and b["r"] > b["l"], (slot, sel, b)
        # solo and mute come straight after the track's name, before the die; the close button is last and larger
        name, solo, mute, die = (_box(page, f"{row} .trh {q}") for q in (".trname", "[data-mxsolo]", "[data-mxmute]", "[data-mxroll]"))
        assert name["r"] <= solo["l"] < mute["l"] and mute["r"] <= die["l"], (slot, name, solo, mute, die)
        shut, more = _box(page, f"{row} .trh [data-mxshut]"), _box(page, f"{row} .trh [data-trmore]")
        assert shut["l"] >= more["r"] and shut["r"] - shut["l"] >= 24, (slot, shut, more)
    assert page.evaluate("document.documentElement.scrollWidth<=innerWidth")
    assert page.evaluate(f"[...document.querySelectorAll('.trh,.trwave,.tractions')].every(e=>!/{EMOJI}/u.test(e.textContent))")
    assert page.locator('[data-mxrow="bass"] .trmenu').is_hidden()
    _more(page, "bass")
    menu = page.locator('[data-mxrow="bass"] .trmenu')
    assert menu.locator('[data-mxfind], [data-mxalt], [data-mxlock], [data-mxdup], '
                        '[data-mxdel], [data-mxrole], [data-mxrm]').count() == 7
    page.keyboard.press("Escape")
    assert page.locator('[data-mxrow="bass"].open').count() == 0
    _more(page, "bass"); page.click('[data-mxrow="bass"] [data-mxdup]')
    page.wait_for_function("CRATE.MX.order.length===6")
    # a one-shot: the same header, its own part under it
    os = _one_shot(page)
    assert page.inner_text(f'[data-mxrow="{os}"] .trname').strip() == "One-shot"
    assert page.locator(f'[data-mxrow="{os}"] [data-mxstep]').count() == 16 and page.locator(f'[data-mxrow="{os}"] [data-mxaud]').count() == 1
    n = page.evaluate("CRATE.MX.order.length")                       # the close button removes its track, in one click
    page.click('[data-mxshut="other"]')
    page.wait_for_function("!CRATE.MX.order.includes('other')&&!document.querySelector('[data-mxrow=other]')", timeout=10000)
    assert page.evaluate("CRATE.MX.order.length") == n - 1



PIXEL = """([slot,x,y])=>{const c=document.querySelector(`[data-mxwave="${slot}"] canvas`),k=c.width/c.clientWidth,
  d=c.getContext('2d').getImageData(Math.round(x*k),Math.round(y*k),1,1).data;return [d[0],d[1],d[2]]}"""

def test_track_shows_the_whole_song(site, page):
    _mixer(site, page)
    page.click('#trview [data-trview="song"]')
    page.wait_for_function("['drums','bass','vocals','other'].every(s=>CRATE.TR.has(s))", timeout=20000)
    g = page.evaluate("""(()=>{const p=CRATE.MX.slots.other,s=CRATE.TR.song(p.track,'other'),c=document.querySelector('[data-mxwave="other"] canvas');
      return {w:c.clientWidth,h:c.clientHeight,dur:s.dur,a:s.bars[p.bar0],b:s.bars[p.bar0+CRATE.TR.srcBars(p.n,p.k||1)],n:s.pk.length,rate:s.rate}})()""")
    assert g["rate"] == 400 and abs(g["n"] - g["dur"] * 400) <= 1 and g["b"] > g["a"]
    xa, xb = g["a"] / g["dur"] * g["w"], g["b"] / g["dur"] * g["w"]
    col = page.evaluate("getComputedStyle(document.documentElement).getPropertyValue('--KEYS').trim()")
    rgb = [int(col[i:i + 2], 16) for i in (1, 3, 5)]                                    # ("other" sounds all the way through the test song)
    assert page.evaluate(PIXEL, ["other", (xa + xb) / 2, 1]) == rgb                     # the bar joining the loop's edges
    outside = xb + 20 if xb + 20 < g["w"] else xa - 20
    assert page.evaluate(PIXEL, ["other", outside, 1]) != rgb
    assert page.evaluate(PIXEL, ["other", (xa + xb) / 2, g["h"] / 2]) == rgb            # lit inside the loop
    assert page.evaluate(PIXEL, ["other", outside, g["h"] / 2]) == [0x39, 0x40, 0x4b]   # gray outside it
    page.wait_for_function("([lo,hi])=>{const l=parseFloat(document.querySelector('[data-mxwave=\"other\"] i').style.left)/100;return l>=lo&&l<=hi}",
                           arg=[xa / g["w"] - 0.01, xb / g["w"] + 0.01], timeout=10000)   # the play line is inside the loop (a frame after the view changed)
    assert page.inner_text('[data-mxrow="other"] .trbars') == page.evaluate("CRATE.TR.barsText(CRATE.MX.slots.other)")

def test_track_plays_without_its_picture(site, page):
    """The picture can't be had: the track still shows its loop and plays."""
    r = subprocess.run([sys.executable, "-c", STEM_SONGS], env=site["env"], capture_output=True, text=True)
    assert "STEMS OK" in r.stdout
    page.evaluate("""() => {
        const api = CRATE.api;
        window.pictureUnavailable = true;
        CRATE.api = (path, body) => path === 'api/stems/peaks' && pictureUnavailable
            ? Promise.reject(new Error('no picture')) : api(path, body);
    }""")
    page.click("#tabM"); page.wait_for_selector("#mxall"); page.click("#mxall")
    page.wait_for_function("CRATE.MX.on&&['drums','bass','vocals','other'].every(s=>CRATE.MX.slots[s]&&CRATE.MX.slots[s].buf)", timeout=90000)
    assert page.evaluate("CRATE.TR.has('drums')") is False
    page.wait_for_function("(()=>{const b=document.querySelector('[data-mxwave=\"drums\"]');return b.querySelector('canvas').width>50&&getComputedStyle(b.querySelector('i')).display==='block'})()")
    wave = page.locator('[data-mxwave="drums"]')
    wave.hover()
    assert wave.locator(".trzoom").is_hidden()
    page.evaluate("() => { window.pictureUnavailable = false; return CRATE.mxSync(); }")
    page.wait_for_function("CRATE.TR.has('drums')", timeout=5000)
    wave.hover()
    assert wave.locator(".trzoom").is_visible()


def _edge(page, slot):
    """Where a stem track's loop is on the page: its two edges and the row's middle height, and px per bar."""
    return page.evaluate("""slot=>{const p=CRATE.MX.slots[slot],s=CRATE.TR.song(p.track,CRATE.MX.roles[slot]),r=document.querySelector(`[data-mxwave="${slot}"]`).getBoundingClientRect(),
      [v0,v1]=p._v,X=t=>r.left+(t-v0)/(v1-v0)*r.width,e=p.bar0+CRATE.TR.srcBars(p.n,p.k||1);
      return {xa:X(s.bars[p.bar0]),xb:X(s.bars[e]),y:r.top+r.height/2,bar:X(s.bars[1])-X(s.bars[0]),left:r.left,bar0:p.bar0,n:p.n,nb:s.bars.length-1}}""", slot)

def _drag(page, x0, x1, y):
    page.mouse.move(x0, y); page.mouse.down()
    for k in range(1, 6):
        page.mouse.move(x0 + (x1 - x0) * k / 5, y)
    page.mouse.up()

def test_loop_drags_and_snaps(site, page):
    _mixer(site, page)
    page.click('#trview [data-trview="song"]')
    page.wait_for_function("['drums','bass','vocals','other'].every(s=>CRATE.TR.has(s))", timeout=20000)
    page.evaluate("CRATE.TR.setLoop('drums',4,4)")
    page.wait_for_function("CRATE.MX.slots.drums.bar0===4&&CRATE.MX.slots.drums.n===4&&CRATE.MX.slots.drums.buf&&!CRATE.MX.slots.drums._loading")
    _calls(page, block_prefetch=True)
    e = _edge(page, "drums")
    page.mouse.move(e["xb"], e["y"]); page.mouse.down(); page.mouse.move(e["xb"] + e["bar"], e["y"]); page.mouse.move(e["xb"] + 2.2 * e["bar"], e["y"])
    assert page.evaluate("__calls.filter(c=>c[0]==='api/stems/render').length") == 0 and "6 bars" in page.inner_text('[data-mxwave="drums"] .trtip')
    page.mouse.up()
    page.wait_for_function("CRATE.MX.slots.drums.n===6&&CRATE.MX.slots.drums.bar0===4&&!CRATE.MX.slots.drums._loading")
    assert abs(page.evaluate("CRATE.MX.slots.drums.buf.duration") - 6 * 2.4) < 0.01          # six bars at 100 bpm
    e = _edge(page, "drums"); _drag(page, e["xa"], e["xa"] + 2 * e["bar"], e["y"])              # the start: the end stays
    page.wait_for_function("CRATE.MX.slots.drums.bar0===6&&CRATE.MX.slots.drums.n===4")
    e = _edge(page, "drums"); _drag(page, e["xa"] + 1.5 * e["bar"], e["xa"] - 1.5 * e["bar"], e["y"])   # the whole loop, three bars back
    page.wait_for_function("CRATE.MX.slots.drums.bar0===3&&CRATE.MX.slots.drums.n===4")
    e = _edge(page, "drums"); _drag(page, e["xb"], e["xb"] + 40 * e["bar"], e["y"])             # past the song's end: it stops there
    page.wait_for_function("CRATE.MX.slots.drums.bar0===3&&CRATE.MX.slots.drums.n===13")
    assert page.evaluate("__calls.filter(c=>c[0]==='api/stems/render').every(c=>c[1].bar0+c[1].n<=16)")
    e = _edge(page, "drums"); page.mouse.click(e["left"] + 0.4 * e["bar"], e["y"])              # the gray: the loop goes there
    page.wait_for_function("CRATE.MX.slots.drums.bar0===0&&CRATE.MX.slots.drums.n===13")
    page.evaluate("CRATE.TR.setLoop('bass',2,2)"); page.wait_for_function("CRATE.MX.slots.bass.bar0===2&&!CRATE.MX.slots.bass._loading")
    page.focus('[data-mxwave="bass"]'); page.keyboard.press("ArrowRight"); page.keyboard.press("Shift+ArrowRight")
    page.wait_for_function("CRATE.MX.slots.bass.bar0===3&&CRATE.MX.slots.bass.n===3")
    assert page.locator("[data-mxpos]").count() == 0 and page.locator('select[data-mxlen="drums"]').count() == 0
    # Keep the first render's reply until the next edit is already playing.
    page.evaluate("""() => {
      const api = CRATE.api;
      CRATE.api = (path, b) => {
        const reply = api(path, b);
        if (path === 'api/stems/render' && b.stem === 'other' && b.bar0 === 1 && b.n === 2) {
          return reply.then(r => new Promise(resolve => { window.releaseOldLoop = () => resolve(r); }));
        }
        return reply;
      };
      window.oldLoop = CRATE.TR.setLoop('other', 1, 2);
    }""")
    page.wait_for_function("typeof releaseOldLoop==='function'")
    page.wait_for_selector('[data-mxwave="other"].busy')
    page.evaluate("CRATE.TR.setLoop('other',5,4)")
    page.wait_for_function("CRATE.MX.slots.other.bar0===5&&CRATE.MX.slots.other.n===4&&!CRATE.MX.slots.other._loading")
    page.evaluate("() => { releaseOldLoop(); return oldLoop; }")
    assert page.locator('[data-mxwave="other"].busy').count() == 0
    assert abs(page.evaluate("CRATE.MX.slots.other.buf.duration") - 4 * 2.4) < 0.01


# where a line of a stem track's song is on the page (12.5: halfway into bar 12), the waveform's top and middle height
SLIDE = """([sel,v])=>{const e=document.querySelector(sel);e.value=v;e.dispatchEvent(new Event('input',{bubbles:true}));e.dispatchEvent(new Event('change',{bubbles:true}))}"""
LINE_X = """([slot,x])=>{const p=CRATE.MX.slots[slot],s=CRATE.TR.song(p.track,CRATE.MX.roles[slot]||slot),r=document.querySelector(`[data-mxwave="${slot}"]`).getBoundingClientRect(),
  [v0,v1]=p._v,i=Math.min(Math.floor(x),s.bars.length-2),t=s.bars[i]+(x-i)*(s.bars[i+1]-s.bars[i]);return {x:r.left+(t-v0)/(v1-v0)*r.width,top:r.top,y:r.top+r.height/2}}"""


def test_a_loop_moves_in_half_bars_with_the_snap_at_half(site, page):
    """The snap in a stem track's menu: at ½ bar, ← → move the loop half a bar, a drag moves it in half bars, a click on
    the gray puts it on the half bar there; the render starts there; whole bars again keep a half bar's phase. A
    Shift-drag across two beats chooses a half bar's pitch area. The snap is kept with the mix."""
    _mixer(site, page)
    page.click('#trview [data-trview="song"]')
    page.wait_for_function("CRATE.TR.has('bass')", timeout=20000)
    page.evaluate("CRATE.TR.setLoop('bass',4,2)")
    page.wait_for_function("CRATE.MX.slots.bass.bar0===4&&CRATE.MX.slots.bass.n===2&&CRATE.MX.slots.bass.buf&&!CRATE.MX.slots.bass._loading", timeout=60000)
    _calls(page, block_prefetch=True)
    _more(page, "bass")
    assert page.locator('[data-mxrow="bass"] .trmenu [data-trsnap]').input_value() == "1"
    page.select_option('[data-trsnap="bass"]', "0.5")
    assert page.evaluate("CRATE.MX.slots.bass.half") is True
    page.keyboard.press("Escape")
    k = page.evaluate("CRATE.MX.slots.bass.k||1")
    page.focus('[data-mxwave="bass"]'); page.keyboard.press("ArrowRight")
    page.wait_for_function(f"CRATE.MX.slots.bass.bar0==={4 + 0.5 * (2 if k == 2 else 1)}&&CRATE.MX.slots.bass.n===2&&!CRATE.MX.slots.bass._loading", timeout=60000)
    page.evaluate("CRATE.TR.setLoop('bass',4.5,2)")
    page.wait_for_function("CRATE.MX.slots.bass.bar0===4.5&&!CRATE.MX.slots.bass._loading&&CRATE.MX.slots.bass.buf", timeout=60000)
    assert page.evaluate("__calls.some(c=>c[0]==='api/stems/render'&&c[1].stem==='bass'&&c[1].bar0===4.5)")
    assert "bars 5.5" in page.inner_text('[data-mxrow="bass"] .trbars')
    assert abs(page.evaluate("CRATE.MX.slots.bass.buf.duration") - 2 * 240 / page.evaluate("CRATE.MX.bpm")) < 0.01   # still two whole bars long
    a, b = page.evaluate(LINE_X, ["bass", 5.25]), page.evaluate(LINE_X, ["bass", 6.75])   # a drag, a bar and a half on
    _drag(page, a["x"], b["x"], a["y"])
    page.wait_for_function("CRATE.MX.slots.bass.bar0===6&&!CRATE.MX.slots.bass._loading", timeout=60000)
    c = page.evaluate(LINE_X, ["bass", 1.7]); page.mouse.click(c["x"], c["y"])            # the gray: the half bar there
    page.wait_for_function("CRATE.MX.slots.bass.bar0===1.5&&!CRATE.MX.slots.bass._loading", timeout=60000)
    # a pitch area of half a bar: Shift-drag across two beats of the loop
    a, b = page.evaluate(LINE_X, ["bass", 1.6]), page.evaluate(LINE_X, ["bass", 1.9])
    page.keyboard.down("Shift"); _drag(page, a["x"], b["x"], a["y"]); page.keyboard.up("Shift")
    _open_pending_pitch(page)
    page.wait_for_function("CRATE.MX.pr&&CRATE.MX.pr.id==='bass'", timeout=10000)
    assert page.evaluate("[CRATE.MX.pr.a,CRATE.MX.pr.b]") == [0, 8]
    page.keyboard.press("Escape")
    # whole bars again: a move keeps the half bar's phase
    _more(page, "bass"); page.select_option('[data-trsnap="bass"]', "1"); page.keyboard.press("Escape")
    assert not page.evaluate("CRATE.MX.slots.bass.half")
    page.focus('[data-mxwave="bass"]'); page.keyboard.press("ArrowRight")
    page.wait_for_function(f"CRATE.MX.slots.bass.bar0==={1.5 + (2 if k == 2 else 1)}&&!CRATE.MX.slots.bass._loading", timeout=60000)
    _more(page, "bass"); page.select_option('[data-trsnap="bass"]', "0.5"); page.keyboard.press("Escape")
    assert page.evaluate("JSON.parse(localStorage.getItem('dcStems')).slots.bass.half") is True
    page.click("#sncap"); page.wait_for_function("CRATE.MX.snaps.length===1")                   # a snapshot keeps the half bar
    assert page.evaluate("[CRATE.MX.snaps[0].slots.bass.bar0,CRATE.MX.snaps[0].slots.bass.half]") == [1.5 + (2 if k == 2 else 1), True]
    page.evaluate("CRATE.TR.setLoop('bass',3,2)"); page.wait_for_function("CRATE.MX.slots.bass.bar0===3&&!CRATE.MX.slots.bass._loading", timeout=60000)
    page.click('[data-sn="0"]')
    page.wait_for_function(f"CRATE.MX.slots.bass.bar0==={1.5 + (2 if k == 2 else 1)}&&CRATE.MX.slots.bass.buf&&!CRATE.MX.slots.bass._loading", timeout=60000)
    assert page.evaluate(f"__calls.filter(c=>c[0]==='api/stems/render'&&c[1].stem==='bass').pop()[1].bar0") == 1.5 + (2 if k == 2 else 1)
    # a quarter bar: ← → move the loop a quarter bar, and the render starts there
    _more(page, "bass"); page.select_option('[data-trsnap="bass"]', "0.25"); page.keyboard.press("Escape")
    assert page.evaluate("CRATE.MX.slots.bass.half") == 0.25
    b0 = page.evaluate("CRATE.MX.slots.bass.bar0")
    page.focus('[data-mxwave="bass"]'); page.keyboard.press("ArrowRight")
    want = b0 + 0.25 * (2 if k == 2 else 1)
    page.wait_for_function(f"CRATE.MX.slots.bass.bar0==={want}&&CRATE.MX.slots.bass.buf&&!CRATE.MX.slots.bass._loading", timeout=60000)
    assert page.evaluate(f"__calls.filter(c=>c[0]==='api/stems/render'&&c[1].stem==='bass').pop()[1].bar0") == want
    _more(page, "bass")
    assert page.locator('[data-mxrow="bass"] .trmenu [data-trsnap]').input_value() == "0.25"
    page.keyboard.press("Escape")


def test_a_stem_track_fades_in_and_out(site, page):
    """Fades on a stem track: drag the handle at the loop's top-left corner in for a fade in (quarter beats), set a
    fade out with the slider in Shape (the same fields: each follows the other). The loop plays faded (from silence at its start, to it at its end), the waveform
    shows the line; the fades are an undo step, kept in a snapshot, in a saved mix, and in what the export sends."""
    import json
    _mixer(site, page)
    page.wait_for_function("CRATE.TR.has('vocals')", timeout=20000)
    page.evaluate("CRATE.TR.setLoop('vocals',4,2)")
    page.wait_for_function("CRATE.MX.slots.vocals.bar0===4&&CRATE.MX.slots.vocals.buf&&!CRATE.MX.slots.vocals._loading", timeout=60000)
    page.click('#trview [data-trview="loop"]'); page.wait_for_timeout(200)                  # (the view on the loop as it is now)
    assert page.evaluate("CRATE.MX.slots.vocals._s.src.buffer===CRATE.MX.slots.vocals.buf")   # no fades: the part as it is
    a = page.evaluate(LINE_X, ["vocals", 4]); half = page.evaluate(LINE_X, ["vocals", 4.5])["x"] - a["x"]
    page.mouse.move(a["x"] + 30, a["y"])
    assert page.evaluate("document.querySelector('[data-mxwave=\"vocals\"]').style.cursor") == "grab"
    page.mouse.move(a["x"] + 4, a["top"] + 3)                                                  # the fade-in handle
    assert page.evaluate("document.querySelector('[data-mxwave=\"vocals\"]').style.cursor") == "col-resize"
    page.mouse.down()
    for j in range(1, 6):
        page.mouse.move(a["x"] + 4 + (half - 4) * j / 5, a["top"] + 3)
    assert "fade in 2 beats" in page.inner_text('[data-mxwave="vocals"] .trtip')
    page.mouse.up()
    page.wait_for_function("CRATE.MX.slots.vocals.fadein===2&&CRATE.MX.slots.vocals.bar0===4&&CRATE.MX.slots.vocals.n===2")
    assert page.evaluate("CRATE.MX.slots.vocals._s.src.buffer!==CRATE.MX.slots.vocals.buf")
    lv = """()=>{const p=CRATE.MX.slots.vocals,f=p._s.src.buffer.getChannelData(0),d=p.buf.getChannelData(0),n=d.length,beat=n/8,
      r=(x,a,b)=>{let s=0;for(let i=a;i<b;i++)s+=x[i]*x[i];return Math.sqrt(s/(b-a))+1e-9};
      return [0.25,1,1.75,4,7.8].map(q=>{const a=Math.floor(q*beat)-200,b=a+400;return r(f,a,b)/r(d,a,b)})}"""
    g = page.evaluate(lv)
    assert abs(g[0] - 0.125) < 0.03 and abs(g[1] - 0.5) < 0.03 and abs(g[2] - 0.875) < 0.03 and abs(g[3] - 1) < 1e-3 and abs(g[4] - 1) < 1e-3
    page.wait_for_timeout(700)                                                               # (its own undo step)
    page.click('[data-tredit="vocals:shape"]')
    assert page.locator('[data-trfade="vocals:in"]').input_value() == "2" and page.inner_text('[data-trfadeo="vocals:in"]') == "2 beats"
    page.evaluate(SLIDE, ['[data-trfade="vocals:out"]', 1])
    page.wait_for_function("CRATE.MX.slots.vocals.fadeout===1")
    g = page.evaluate(lv)
    assert abs(g[4] - 0.2) < 0.03 and abs(g[3] - 1) < 1e-3                                    # down over the last beat
    # an undo step
    page.wait_for_timeout(700)
    page.locator("#mxfile").focus()
    page.keyboard.press("Meta+z")
    page.wait_for_function("CRATE.MX.slots.vocals&&!CRATE.MX.slots.vocals.fadeout&&CRATE.MX.slots.vocals.fadein===2", timeout=20000)
    page.keyboard.press("Meta+Shift+z")
    page.wait_for_function("CRATE.MX.slots.vocals&&CRATE.MX.slots.vocals.fadeout===1", timeout=20000)
    # a snapshot keeps them
    page.click("#sncap"); page.wait_for_function("CRATE.MX.snaps.length===1")
    assert page.evaluate("[CRATE.MX.snaps[0].slots.vocals.fadein,CRATE.MX.snaps[0].slots.vocals.fadeout]") == [2, 1]
    # a saved mix keeps them: saved, cleared, opened again
    _name(page,"fade mix")
    _menu(page, "mxsave")
    page.wait_for_function("!document.querySelector('#mxsave').classList.contains('dirty')", timeout=10000)
    _menu(page, "mxclear"); _menu(page, "mxclear")                   # (there's a snapshot: clear asks “sure?” first)
    page.wait_for_function("!CRATE.MX.slots.vocals")
    _open_saved(page, "fade mix")
    page.wait_for_function("CRATE.MX.slots.vocals&&CRATE.MX.slots.vocals.buf&&CRATE.MX.slots.vocals._s", timeout=120000)
    assert page.evaluate("[CRATE.MX.slots.vocals.fadein,CRATE.MX.slots.vocals.fadeout,CRATE.MX.snaps[0].slots.vocals.fadein]") == [2, 1, 2]
    assert page.evaluate("CRATE.MX.slots.vocals._s.src.buffer!==CRATE.MX.slots.vocals.buf")
    # what the export sends
    sent = []
    def _grab(route):
        sent.append(json.loads(route.request.post_data))
        route.fulfill(status=200, body=json.dumps(dict(als="x.als", tracks=4, clips=4, sections=1, bars=8)))
    page.route("**/api/stems/export", _grab)
    page.route("**/api/stems/exportas", lambda route: route.fulfill(status=200, body=json.dumps(dict(to="/tmp/x.als"))))
    _export(page)
    page.wait_for_function("document.getElementById('modal').hidden", timeout=10000)   # (exported: the modal shuts)
    assert sent and sent[0]["sections"][0]["slots"]["vocals"]["fadein"] == 2 and sent[0]["sections"][0]["slots"]["vocals"]["fadeout"] == 1


def test_a_stem_track_shape_reverses_the_loop_and_fades_it(site, page):
    """Shape on a stem track: fade sliders in beats (the same fields as the handles at the loop's corners, each
    following the other) and ◀ reverse, the whole loop backwards and then faded. Reversed, the fade in is the handle at
    the loop's right end. A splice reverses as a whole and can still be edited; the reverse is an undo step, kept in a
    snapshot, a saved mix, Layers and what the export sends."""
    import json
    _mixer(site, page)
    page.wait_for_function("CRATE.TR.has('vocals')", timeout=20000)
    page.evaluate("CRATE.TR.setLoop('vocals',4,2)")
    page.wait_for_function("CRATE.MX.slots.vocals.bar0===4&&CRATE.MX.slots.vocals.buf&&!CRATE.MX.slots.vocals._loading", timeout=60000)
    page.click('#trview [data-trview="loop"]'); page.wait_for_timeout(200)
    assert page.locator('[data-mxrow="vocals"] .tractions [data-tredit="vocals:shape"]').count() == 1    # Shape, after the effects
    assert page.evaluate(f"[...document.querySelectorAll('.trh,.trwave,.tractions')].every(e=>!/{EMOJI}/u.test(e.textContent))")
    page.click('[data-tredit="vocals:shape"]')
    page.wait_for_selector('canvas[data-mxshape="vocals"]')
    assert page.get_attribute('[data-tredit="vocals:shape"][aria-expanded]', "aria-expanded") == "true"
    assert page.get_attribute('[data-trfade="vocals:in"]', "max") == "8" and page.get_attribute('[data-trfade="vocals:in"]', "step") == "0.25"
    mirrored = """()=>{const p=CRATE.MX.slots.vocals,a=p.buf.getChannelData(0),b=p._s.src.buffer.getChannelData(0),n=a.length;
      return b.length===n&&[0.3,0.45,0.5,0.62].every(f=>{const i=Math.floor(f*n);return Math.abs(b[i]-a[n-1-i])<1e-6})}"""
    page.wait_for_timeout(700)
    page.click('[data-mxback="vocals"]')
    page.wait_for_function("CRATE.MX.slots.vocals.back===true&&CRATE.MX.slots.vocals._s.src.buffer!==CRATE.MX.slots.vocals.buf")
    assert page.evaluate(mirrored)
    assert page.locator('[data-mxback="vocals"].on').count() == 1
    page.wait_for_timeout(700)                                                      # (each its own undo step)
    # a fade in from the slider: over the start of what you hear (the mirrored loop's first beat)
    page.evaluate(SLIDE, ['[data-trfade="vocals:in"]', 1])
    page.wait_for_function("CRATE.MX.slots.vocals.fadein===1&&CRATE.MX.slots.vocals._s.src.buffer!==CRATE.MX.slots.vocals.buf")
    assert page.inner_text('[data-trfadeo="vocals:in"]') == "1 beat"
    g = page.evaluate("""()=>{const p=CRATE.MX.slots.vocals,a=p.buf.getChannelData(0),b=p._s.src.buffer.getChannelData(0),n=a.length,beat=n/8;
      return [0.5,4].map(q=>{const i=Math.floor(q*beat);let s=0,t=0;for(let k=i-200;k<i+200;k++){s+=b[k]*b[k];t+=a[n-1-k]*a[n-1-k]}return Math.sqrt(s/(t+1e-12))})}""")
    assert abs(g[0] - 0.5) < 0.03 and abs(g[1] - 1) < 1e-3
    page.wait_for_timeout(700)
    # reversed, the fade in is the handle at the loop's right end: dragging it moves the slider with it, live
    e = page.evaluate(LINE_X, ["vocals", 6]); half = e["x"] - page.evaluate(LINE_X, ["vocals", 5.5])["x"]
    x0 = e["x"] - half / 2                                                          # (where the 1-beat fade's handle is)
    page.mouse.move(x0, e["top"] + 3)
    assert page.evaluate("document.querySelector('[data-mxwave=\"vocals\"]').style.cursor") == "col-resize"
    page.mouse.down()
    for j in range(1, 6):
        page.mouse.move(x0 - half / 2 * j / 5, e["top"] + 3)
    assert "fade in 2 beats" in page.inner_text('[data-mxwave="vocals"] .trtip')
    assert page.locator('[data-trfade="vocals:in"]').input_value() == "2" and page.inner_text('[data-trfadeo="vocals:in"]') == "2 beats"
    page.mouse.up()
    page.wait_for_function("CRATE.MX.slots.vocals.fadein===2&&!CRATE.MX.slots.vocals.fadeout")
    # an undo step
    page.wait_for_timeout(700)
    page.locator("#mxfile").focus()
    for want in ("p.fadein===1&&p.back", "!p.fadein&&p.back", "!p.fadein&&!p.back"):
        page.keyboard.press("Meta+z"); page.wait_for_function(f"(p=>p&&{want})(CRATE.MX.slots.vocals)", timeout=20000)
    page.wait_for_function("CRATE.MX.slots.vocals._s&&CRATE.MX.slots.vocals._s.src.buffer===CRATE.MX.slots.vocals.buf")
    for want in ("!p.fadein&&p.back", "p.fadein===1&&p.back", "p.fadein===2&&p.back"):
        page.keyboard.press("Meta+Shift+z"); page.wait_for_function(f"(p=>p&&{want})(CRATE.MX.slots.vocals)", timeout=20000)
    page.evaluate(SLIDE, ['[data-trfade="vocals:in"]', 0])
    page.wait_for_function("!CRATE.MX.slots.vocals.fadein")
    page.wait_for_function(mirrored)
    # a splice reversed as a whole: the last piece first, each mirrored; its panel says so and still works
    _calls(page)
    page.evaluate("(()=>{const p=CRATE.MX.slots.vocals;p.cut=[[4,1],[10,1,1]];CRATE.mxSave();CRATE.mxSync()})()")
    page.wait_for_function("(p=>p.buf&&!p._loading&&p._key.includes('4+1,10+1r'))(CRATE.MX.slots.vocals)", timeout=120000)
    assert "back" not in page.evaluate("__calls.filter(c=>c[0]==='api/stems/render'&&c[1].stem==='vocals').pop()[1]")   # (reversed here, as the fades)
    page.wait_for_function(mirrored)
    page.click('[data-mxrow="vocals"] [data-trmore]'); page.click('[data-mxrow="vocals"] .trmenu [data-mxsplice]')
    page.wait_for_selector('[data-mxsplicebox="vocals"]')
    assert "reversed in Shape" in page.inner_text('[data-mxsplicebox="vocals"]')
    page.select_option('[data-mxpcl="vocals:0"]', "2")
    page.wait_for_function("(p=>p.cut[0][1]===2&&p.buf&&!p._loading&&p._key.includes('4+2,10+1r'))(CRATE.MX.slots.vocals)", timeout=120000)
    page.wait_for_function(mirrored)
    assert page.evaluate("CRATE.MX.slots.vocals.back") is True
    # a snapshot keeps it
    page.click("#sncap"); page.wait_for_function("CRATE.MX.snaps.length===1")
    assert page.evaluate("CRATE.MX.snaps[0].slots.vocals.back") is True
    # a saved mix keeps it: saved, cleared, opened again, playing backwards
    _name(page,"back mix")
    _menu(page, "mxsave")
    page.wait_for_function("!document.querySelector('#mxsave').classList.contains('dirty')", timeout=10000)
    _menu(page, "mxclear"); _menu(page, "mxclear")                   # (there's a snapshot: clear asks “sure?” first)
    page.wait_for_function("!CRATE.MX.slots.vocals")
    _open_saved(page, "back mix")
    page.wait_for_function("CRATE.MX.slots.vocals&&CRATE.MX.slots.vocals.buf&&CRATE.MX.slots.vocals._s&&CRATE.MX.slots.vocals.back===true", timeout=120000)
    page.wait_for_function(mirrored)
    # Layers: a part played backwards is its own layer, and comes back backwards
    page.click('[data-mxfav="vocals"]')
    page.wait_for_function("CRATE.MX.ly.list&&CRATE.MX.ly.list.some(x=>x.role==='vocals'&&x.part.back===true)")
    assert page.evaluate("CRATE.MX.ly.list.find(x=>x.role==='vocals').key").endswith(',"back"]')
    assert page.evaluate("CRATE.lyKey('vocals',CRATE.MX.slots.vocals)") == page.evaluate("CRATE.MX.ly.list.find(x=>x.role==='vocals').key")
    lid = page.evaluate("CRATE.MX.ly.list.find(x=>x.role==='vocals').id")
    page.click("#mxlayersbtn"); page.wait_for_selector("#mxlayers:not([hidden])")
    page.click(f'[data-lynew="{lid}"]')
    page.wait_for_function("(id=>{const p=CRATE.MX.slots[id];return CRATE.MX.roles[id]==='vocals'&&p&&p.back===true&&p.buf&&p._s&&p._s.src.buffer!==p.buf})(CRATE.MX.order.at(-1))", timeout=120000)
    page.click("[data-lyx]")
    # what the export sends
    sent = []
    def _grab(route):
        sent.append(json.loads(route.request.post_data))
        route.fulfill(status=200, body=json.dumps(dict(als="x.als", tracks=4, clips=4, sections=1, bars=8)))
    page.route("**/api/stems/export", _grab)
    page.route("**/api/stems/exportas", lambda route: route.fulfill(status=200, body=json.dumps(dict(to="/tmp/x.als"))))
    _export(page)
    page.wait_for_function("document.getElementById('modal').hidden", timeout=10000)   # (exported: the modal shuts)
    assert sent and sent[0]["sections"][0]["slots"]["vocals"]["back"] is True


def test_reverse_and_fades_are_steps_of_a_parts_history_and_carry_on(site, page):
    """↶ ↷ on a stem track walk its Shape edits too: ◀ reverse is a step (↶ forwards again, ↷ reversed), as is a fade
    (one step on release). The die deals a part fitted as it will sound, backwards, and it plays backwards; Play it as
    a one-shot carries the reverse into the one-shot's own."""
    _mixer(site, page)
    page.wait_for_function("CRATE.TR.has('vocals')&&CRATE.MX.slots.vocals.buf&&!CRATE.MX.slots.vocals._loading", timeout=60000)
    _calls(page, block_prefetch=True)
    back = "(p=>p.buf&&!p._loading&&p._s&&{})(CRATE.MX.slots.vocals)"
    page.click('[data-tredit="vocals:shape"]')
    page.click('[data-mxback="vocals"]')
    page.wait_for_function(back.format("p.back===true&&p._s.src.buffer!==p.buf"), timeout=60000)
    page.click('[data-mxhist="vocals:-1"]')
    page.wait_for_function(back.format("!p.back&&p._s.src.buffer===p.buf"), timeout=60000)
    page.click('[data-mxhist="vocals:1"]')
    page.wait_for_function(back.format("p.back===true&&p._s.src.buffer!==p.buf"), timeout=60000)
    page.evaluate(SLIDE, ['[data-trfade="vocals:out"]', 1])                        # a fade: a step of its own
    page.wait_for_function(back.format("p.fadeout===1"))
    page.click('[data-mxhist="vocals:-1"]')
    page.wait_for_function(back.format("!p.fadeout&&p.back===true"), timeout=60000)
    assert page.locator('[data-trfade="vocals:out"]').input_value() == "0"
    page.click('[data-mxhist="vocals:1"]')
    page.wait_for_function(back.format("p.fadeout===1&&p.back===true"), timeout=60000)
    # a new part (dealt as the die deals, from another song: with three test songs the die alone can find none left):
    # asked to fit a reversed slot, and it plays backwards, with the track's fades
    t0, tr = page.evaluate("[CRATE.MX.slots.vocals.since,CRATE.MX.slots.vocals.track]")
    other = page.evaluate(f"CRATE.MX.songs.filter(x=>x.track!=={tr}&&(x.stems||['vocals']).includes('vocals'))[0].track")
    page.evaluate(f"CRATE.mxRoll('vocals',true,{other})")
    page.wait_for_function(back.format(f"p.since!=={t0}&&p.track==={other}&&p.back===true&&p.fadeout===1&&p._s.src.buffer!==p.buf"), timeout=120000)
    asked = page.evaluate("__calls.filter(c=>c[0]==='api/stems/pick'&&c[1].slot==='vocals').pop()[1]")
    assert asked["state"]["slots"]["vocals"]["back"] is True
    # as a one-shot: its own reverse
    page.click('[data-mxrow="vocals"] [data-trmore]'); page.click('[data-mxrow="vocals"] .trmenu [data-mxshot]')
    page.wait_for_function("CRATE.MX.roles.vocals==='oneshot'&&CRATE.MX.slots.vocals.back===true&&CRATE.MX.slots.vocals.buf", timeout=120000)
    assert page.evaluate("(p=>{const q=CRATE.osPlay(p);return q.buf!==p.buf})(CRATE.MX.slots.vocals)")


def test_a_half_time_loop_snaps_to_every_second_bar(site, page):
    _mixer(site, page, bpm=50)                                    # the songs are at 92 to 110: two of their bars to one
    page.wait_for_function("CRATE.TR.has('drums')&&CRATE.MX.slots.drums.k===2", timeout=60000)
    page.evaluate("CRATE.TR.setLoop('drums',2,2)"); page.wait_for_function("CRATE.MX.slots.drums.bar0===2&&!CRATE.MX.slots.drums._loading")
    e = _edge(page, "drums"); _drag(page, e["xb"], e["xb"] + 0.8 * e["bar"], e["y"])
    page.wait_for_timeout(300); assert page.evaluate("CRATE.MX.slots.drums.n") == 2          # one of the song's bars: not a step
    e = _edge(page, "drums"); _drag(page, e["xb"], e["xb"] + 2 * e["bar"], e["y"])
    page.wait_for_function("CRATE.MX.slots.drums.n===3")


def test_tracks_fit_the_window(site, page):
    _kits(site);_mixer(site,page)
    page.wait_for_function("CRATE.MX.order.length===5&&CRATE.MX.order.every(id=>CRATE.MX.slots[id]&&CRATE.MX.slots[id].buf)",timeout=60000)
    page.click('#sncap');page.wait_for_function('CRATE.MX.snaps.length===1')
    _device(page,'drums',None)
    for w,h in ((1512,857),(1280,800),(900,650)):
        page.set_viewport_size({'width':w,'height':h})
        assert page.evaluate("[...document.querySelectorAll('.trwave')].map(e=>Math.round(e.getBoundingClientRect().height))")==[56,56,56,56,56]
        assert page.locator('.trdock').count()==1
        _chain_in_view(page)
    page.locator('.trk[data-mxrow]').last.locator('.tractions').scroll_into_view_if_needed()   # (the last track: the Mix bus row comes after it)
    page.locator('.trk.mxbus').scroll_into_view_if_needed()
    assert page.evaluate('document.documentElement.scrollWidth<=innerWidth')


def test_zoom_and_the_view_switch(site, page):
    _mixer(site, page)
    page.wait_for_function("['drums','bass','vocals','other'].every(s=>CRATE.TR.has(s))", timeout=20000)
    bar = page.evaluate("(()=>{const p=CRATE.MX.slots.drums,g=CRATE.TR.song(p.track,'drums');return g.bars[1]-g.bars[0]})()")
    r = page.evaluate("(()=>{const b=document.querySelector('[data-mxwave=\"drums\"]').getBoundingClientRect();return [b.left,b.top,b.width,b.height]})()")
    x, y = r[0] + r[2] * 0.25, r[1] + r[3] / 2
    t0 = page.evaluate("(()=>{const v=CRATE.MX.slots.drums._v;return v[0]+0.25*(v[1]-v[0])})()")
    page.evaluate("([x,y])=>document.querySelector('[data-mxwave=\"drums\"] canvas').dispatchEvent(new WheelEvent('wheel',{bubbles:true,cancelable:true,ctrlKey:true,deltaY:-120,clientX:x,clientY:y}))", [x, y])
    v = page.evaluate("CRATE.MX.slots.drums._v")
    assert v[1] - v[0] < 16 * bar * 0.5 and abs(v[0] + 0.25 * (v[1] - v[0]) - t0) < 0.2          # tighter, and the same moment under the pointer
    for _ in range(20):
        page.evaluate("([x,y])=>document.querySelector('[data-mxwave=\"drums\"] canvas').dispatchEvent(new WheelEvent('wheel',{bubbles:true,cancelable:true,ctrlKey:true,deltaY:-300,clientX:x,clientY:y}))", [x, y])
    v = page.evaluate("CRATE.MX.slots.drums._v"); assert abs((v[1] - v[0]) - 2 * bar) < 0.01    # never tighter than two bars
    page.click('[data-trview="loop"]'); page.wait_for_timeout(400)
    assert page.evaluate("""['drums','bass','vocals','other'].every(s=>{const p=CRATE.MX.slots[s],g=CRATE.TR.song(p.track,s),e=p.bar0+CRATE.TR.srcBars(p.n,p.k||1),
      w=CRATE.TR.loopView(g.bars[p.bar0],g.bars[e],g.bars[1]-g.bars[0],g.dur);return Math.abs(p._v[0]-w[0])<0.01&&Math.abs(p._v[1]-w[1])<0.01})""")
    page.click('[data-trview="song"]'); page.wait_for_timeout(400)
    assert page.evaluate("CRATE.MX.slots.bass._v[0]===0&&Math.abs(CRATE.MX.slots.bass._v[1]-CRATE.TR.song(CRATE.MX.slots.bass.track,'bass').dur)<0.01")
    wave = page.locator('[data-mxwave="drums"]')
    wave.hover()
    assert wave.locator(".trzoom").is_visible()
    wave.locator('[data-trz="loop"]').click()
    assert page.evaluate("CRATE.MX.slots.drums._viewMode") == "loop"
    wave.locator('[data-trz="song"]').click()
    assert page.evaluate("CRATE.MX.slots.drums._viewMode") == "song"
    _device(page,'drums',None)
    page.click("#tabS"); page.click("#tabM"); page.wait_for_selector(".trdock")                 # away and back: still there, nothing stuck
    assert page.locator(".trdock").count() == 1   # the four tracks with parts


HARM = r"""async () => {
  const BL = window.BLEND, SR = 44100, N = 2 * SR, out = {};
  const sub = c => { const b = c.createBuffer(1, N, SR), d = b.getChannelData(0); for (let i = 0; i < N; i++) d[i] = 0.3 * Math.sin(2 * Math.PI * 55 * i / SR); return b; };
  const rms = d => { let s = 0; for (let i = SR / 2; i < N; i++) s += d[i] * d[i]; return Math.sqrt(s / (N - SR / 2)); };
  const probe = new OfflineAudioContext(1, N, SR), hc = await BL.harmMeasure(sub(probe));
  const run = async (p, withComp) => { const c = new OfflineAudioContext(1, N, SR), ch = BL.mkChain(c, c.destination, BL.duckBus(c)), s = c.createBufferSource();
    const m = BL.mixOf(p, 'bass', { on: true, fx: true, bar: 2.4, DT: { '1/8': 1 / 8 }, hc: withComp ? hc : null, duck: { on: false } });
    BL.applyChain(ch, m, 0); s.buffer = sub(c); s.connect(ch.in); s.start(0); return rms((await c.startRendering()).getChannelData(0)); };
  const base = await run({ db: 0, harm: 0 }, true);
  out.level = [];
  for (const a of [0.25, 0.5, 1]) out.level.push(20 * Math.log10((await run({ db: 0, harm: a }, true)) / base));
  out.raw = 20 * Math.log10((await run({ db: 0, harm: 1 }, false)) / base);        // the switch as it was: louder
  out.old = 20 * Math.log10((await run({ db: 0, harm: true, hup: true }, true)) / (await run({ db: 0, harm: 1 }, false)));
  out.amt = [BL.harmAmt({ harm: true }), BL.harmAmt({ harm: false }), BL.harmAmt({ harm: null }), BL.harmAmt({ harm: 0.4 })];
  return out; }"""

def test_harmonics_amount_keeps_the_level(page):
    r = page.evaluate(HARM)
    assert all(abs(x) < 0.3 for x in r["level"]), r          # the level stays where it was at 0 (the spec allows a decibel)
    assert r["raw"] > 0.8 and abs(r["old"]) < 0.05, r        # the old switch was louder; a part from before plays as it did
    assert r["amt"] == [1, 0, 0, 0.4]


OCTAVE_AUDIO = """async () => {
  const BL = BLEND, SR = 44100, N = 4 * SR, out = {};
  const tone = (ctx, f, amp) => { const b = ctx.createBuffer(1, N, SR), d = b.getChannelData(0);
    for (let i = 0; i < N; i++) d[i] = amp * Math.sin(2 * Math.PI * f * i / SR); return b; };
  // Measure the level of one frequency over the last two seconds.
  const at = (d, f) => { let re = 0, im = 0; for (let i = 2 * SR; i < N; i++) { const w = 2 * Math.PI * f * i / SR; re += d[i] * Math.cos(w); im += d[i] * Math.sin(w); }
    return 20 * Math.log10(2 * Math.hypot(re, im) / (2 * SR) + 1e-12); };
  const rms = d => { let s = 0; for (let i = 2 * SR; i < N; i++) s += d[i] * d[i]; return 10 * Math.log10(s / (2 * SR) + 1e-24); };
  const O = { on: true, fx: true, bar: 2, DT: { '1/8': 1 / 8 } };
  const run = async (f, amp, part, fx = true) => {
    const c = new OfflineAudioContext(1, N, SR), ch = BL.mkChain(c, c.destination, BL.duckBus(c)), s = c.createBufferSource();
    s.buffer = tone(c, f, amp);
    const hc = fx ? await BL.harmMeasure(s.buffer, part.hk === 'oct' ? 'oct' : 'drive') : null;
    s.connect(ch.in); s.start(0);
    BL.applyChain(ch, BL.mixOf({ db: 0, ...part }, 'bass', { ...O, fx, hc }), 0); return (await c.startRendering()).getChannelData(0); };
  const A = 0.113; // Rendered parts have RMS 0.08.
  const dry = await run(50, A, { harm: 0 }), oct = await run(50, A, { harm: 1, hk: 'oct' }), drv = await run(50, A, { harm: 1 });
  const rel = (y, f) => at(y, f) - at(y, 50);
  out.oct = { h2: rel(oct, 100), h3: rel(oct, 150), h4: rel(oct, 200), level: rms(oct) - rms(dry) };
  out.drive = { h2: rel(drv, 100), h3: rel(drv, 150), level: rms(drv) - rms(dry) };
  const quiet = await run(50, A / 2, { harm: 1, hk: 'oct' });
  out.tracks = rel(quiet, 100) - out.oct.h2;
  const half = await run(50, A, { harm: 0.5, hk: 'oct' }); out.half = rel(half, 100) - out.oct.h2;
  const mid = await run(220, A, { harm: 1, hk: 'oct' }), mid0 = await run(220, A, { harm: 0 });
  out.notSub = { added: at(mid, 440) - at(mid, 220), level: rms(mid) - rms(mid0) };
  out.fxOff = rel(await run(50, A, { harm: 1, hk: 'oct' }, false), 100);
  return out;
}"""


def test_octave_harmonics_audio(page):
    """The octave follows the bass level, and both generators keep the track's loudness."""
    o = page.evaluate(OCTAVE_AUDIO)
    assert -8 < o["oct"]["h2"] < -4, o
    assert o["oct"]["h3"] < o["oct"]["h2"] - 30 and o["oct"]["h4"] < o["oct"]["h2"] - 12, o
    assert abs(o["oct"]["level"]) < 1.0 and abs(o["drive"]["level"]) < 1.0, o
    assert abs(o["tracks"]) < 0.5, o
    assert -7.0 < o["half"] < -5.0, o
    assert o["drive"]["h3"] > -12 and o["drive"]["h2"] < -40, o
    assert o["notSub"]["added"] < -30 and abs(o["notSub"]["level"]) < 0.3, o
    assert o["fxOff"] < -50, o


@pytest.mark.parametrize("bass_harm", [True, None])
def test_state_saved_before_tracks_still_opens(site, page, bass_harm):
    _mixer(site, page)
    page.select_option("#mxkey", "C")
    _roll(page, "bass", 901)
    assert page.evaluate("CRATE.MX.slots.bass.sub") >= 0.85
    saved = page.evaluate("""bassHarm=>{CRATE.mxPlay(false);const s=JSON.parse(localStorage.getItem('dcStems'));delete s.v;
      for(const id of Object.keys(s.slots)){const p=s.slots[id];delete p.ct;delete p.fb;delete p.hk;p.harm=id==='bass'?bassHarm:id==='drums'?false:null;p.db=-2}
      s.snaps=[{order:s.order,roles:s.roles,slots:JSON.parse(JSON.stringify(s.slots)),duck:{}}];return s}""", bass_harm)
    _reload_with(page, saved)
    page.wait_for_function("typeof st!=='undefined'&&st.tab==='M'&&CRATE.MX&&CRATE.MX.slots.bass", timeout=30000)
    if bass_harm:
        assert page.evaluate("CRATE.MX.snaps[0].slots.bass.hup===true&&!CRATE.MX.slots.drums.hup")
    else:
        assert page.evaluate("CRATE.MX.snaps[0].slots.bass.harm") is None
    page.click("#mxplay")
    page.wait_for_function("CRATE.MX.slots.bass._hc&&!CRATE.MX.slots.bass.hup", timeout=60000)
    want = page.evaluate("-2-20*Math.log10(BLEND.harmComp({harm:1},CRATE.MX.slots.bass._hc))")
    assert page.evaluate("CRATE.MX.slots.bass.db") == pytest.approx(min(6, want), abs=0.0001)
    assert page.evaluate("CRATE.MX.slots.bass.harm") == 1 and page.evaluate("CRATE.MX.slots.drums.db") == -2
    page.wait_for_function("CRATE.MX.slots.vocals._c", timeout=60000)                # (built once its audio is in)
    c = page.evaluate("(()=>{const c=CRATE.MX.slots.vocals._c;return [c.lo.frequency.value,c.mid.frequency.value,c.hi.frequency.value,+c.fb.gain.value.toFixed(2)]})()")
    assert c == [200, 1000, 5000, 0.35] and page.evaluate("(CRATE.MX.slots.vocals.ct||0)") == 0
    assert page.evaluate("JSON.parse(localStorage.getItem('dcStems')).v") == 5
    page.evaluate("CRATE.TR.set('bass','harm',50)")
    page.wait_for_function("Math.abs(CRATE.MX.slots.bass._c.hg.gain.value-0.175)<0.01")
    _device(page,'bass',None)
    assert page.locator("[data-mxharm]").count() == 0 and page.locator('[data-mxrow="bass"] .trdock [data-v="bass:harm"]').count() == 1


def test_duplicating_a_track_while_its_loop_renders(site, page):
    _mixer(site, page)
    page.wait_for_function("CRATE.TR.has('other')")
    page.evaluate("""() => {
      const api = CRATE.api;
      let release;
      const held = new Promise(resolve => { release = resolve; });
      window.releaseDuplicateRender = release;
      CRATE.api = (path, part) => {
        const reply = api(path, part);
        return path === 'api/stems/render' && part.stem === 'other' && part.bar0 === 1 && part.n === 2
          ? reply.then(async r => { await held; return r; })
          : reply;
      };
      window.pendingDuplicateRender = CRATE.TR.setLoop('other', 1, 2);
    }""")
    page.wait_for_selector('[data-mxwave="other"].busy')
    _more(page, "other")
    page.click('[data-mxdup="other"]')
    copy = page.evaluate("""() => {
      const order = CRATE.MX.order;
      return order[order.indexOf('other') + 1];
    }""")
    assert page.evaluate("id=>CRATE.MX.slots[id].n", copy) == 2
    page.evaluate("() => { releaseDuplicateRender(); return pendingDuplicateRender; }")
    assert page.evaluate("id=>CRATE.MX.slots[id].buf.duration", copy) == pytest.approx(4.8, abs=0.01)


def test_pitch_after_snapshot_recall_keeps_the_other_parts_pitch(site, page):
    _mixer(site, page)
    page.click("#sncap")
    page.wait_for_function("CRATE.MX.snaps.length===1")
    original = page.evaluate("CRATE.MX.slots.drums.bar0")
    alternate = (original + 1) % 12
    page.evaluate("bar=>CRATE.TR.setLoop('drums',bar,4)", alternate)
    page.evaluate("CRATE.TR.set('drums','ct',7)")
    page.click('[data-sn="0"]')
    page.wait_for_function("bar=>CRATE.MX.slots.drums.bar0===bar&&!CRATE.MX.slots.drums._loading", arg=original)
    page.evaluate("CRATE.TR.set('drums','ct',-20)")
    assert page.evaluate("bar=>CRATE.MX.hist.drums.find(p=>p.bar0===bar).ct", alternate) == 7


TOPS_SONGS = r'''
import json, numpy as np, soundfile as sf
from digitalcrate import stems, config as C
SR = C.SR
for tid, bpm in ((904, 100), (905, 104)):
    d = stems.DIR / f"t{tid}"; d.mkdir(parents=True, exist_ok=True)
    bar, nb = 240.0 / bpm, 16
    t = np.arange(int(nb * bar * SR)) / SR
    kick = (0.5 * (np.modf(t / (bar / 4))[0] < 0.25) * np.sin(2 * np.pi * 60 * t)).astype(np.float32)
    hat = (0.2 * (np.modf(t / (bar / 4) + 0.5)[0] < 0.1) * np.sin(2 * np.pi * 8000 * t)).astype(np.float32)
    tone = lambda f: (0.25 * np.sin(2 * np.pi * f * t)).astype(np.float32)
    parts = dict(drums=kick + hat, tops=hat, bass=tone(110), vocals=tone(440), other=tone(220) + tone(277) + tone(330))
    for k, y in parts.items():
        sf.write(str(d / f"{k}.flac"), np.stack([y, y]).T, SR, format="FLAC", subtype="PCM_16")
    ch = np.zeros(12); ch[[9, 1, 4]] = 1; ch /= np.linalg.norm(ch)
    e = np.zeros((5, 512), np.float16); e[:, tid % 512] = 1; np.save(d / "emb.npy", e)
    (d / "meta.json").write_text(json.dumps(dict(track=tid, artist=f"Kit Artist {tid}", title="Song", bpm=bpm, pc=9,
        scale="major", camelot="11B", bars=[round(b * bar, 4) for b in range(nb + 1)], act={k: [1.0] * nb for k in stems.ROLES},
        chroma=[ch.round(3).tolist()] * nb, stems=list(stems.ROLES), separated=False)))
print("TOPS OK", stems.DIR)
'''


def _kits(site):
    r = subprocess.run([sys.executable, "-c", TOPS_SONGS], env=site["env"], capture_output=True, text=True)
    assert "TOPS OK" in r.stdout, r.stderr[-2000:]
    directory = site["tops_dir"] = Path(r.stdout.split("TOPS OK ", 1)[1].strip())
    site["tops_cleanup"] = [directory / f"t{tid}" for tid in (904, 905)]


def test_tops_is_a_track(site, page):
    _kits(site)
    _mixer(site, page)
    assert page.evaluate("CRATE.MX.order") == ["drums", "tops", "bass", "vocals", "other"]
    _calls(page)
    _roll(page, "drums", 904); _roll(page, "tops", 905)
    assert page.inner_text('[data-mxrow="tops"] .trname') == "Tops" and "🥢" not in page.inner_text('[data-mxrow="tops"]')
    assert page.evaluate("document.querySelector('[data-mxrow=\"tops\"]').style.getPropertyValue('--trcol').trim()") == "var(--MEL)"
    stems_asked = page.evaluate("__calls.filter(c=>c[0]==='api/stems/render').map(c=>c[1].stem)")
    assert "tops" in stems_asked and "drums" in stems_asked
    _device(page,'tops',None)
    assert page.evaluate("CRATE.MX.slots.tops.db") == -2 and page.locator('[data-mxduckon="tops"]').count() == 1
    page.select_option("#mxkey", "E")
    page.wait_for_function("!CRATE.MX.slots.tops._loading&&CRATE.MX.info&&CRATE.MX.info.slots.tops")
    assert page.evaluate("CRATE.MX.info.slots.tops.semis") == 0                       # never shifted to the key
    page.evaluate("CRATE.TR.set('tops','st',2)")
    page.wait_for_function("__calls.some(c=>c[0]==='api/stems/render'&&c[1].stem==='tops'&&c[1].semis===2)")
    page.evaluate("document.getElementById('mxsongs').open=true")
    page.wait_for_selector('[data-mxput="tops:904"]')
    assert page.is_disabled('.mxsong:has-text("Stem Artist 901") button >> nth=1')    # that song has no tops
    # the deal: Tops straight after Drums (the parts fetched ahead are dropped first, so both are asked for)
    order = page.evaluate("(async()=>{CRATE.MX.pre={};const seen=[],a=CRATE.api;CRATE.api=(p,b)=>{if(p==='api/stems/pick'){if(!Object.hasOwn(b,'track'))return Promise.resolve({part:null});seen.push(b.stem)}return a(p,b)};await CRATE.mxRollAll();return seen})()")
    assert order[:2] == ["drums", "tops"]


GIVE_TOPS = r"""
import json, soundfile as sf
from digitalcrate import stems
p = stems.DIR / "tTID" / "meta.json"
drums, sr = sf.read(str(p.with_name("drums.flac")), always_2d=True)
tops = stems._rough_tops(drums.T)["hh"].T
sf.write(str(p.with_name("tops.flac")), tops, sr, subtype="PCM_16")
m = json.loads(p.read_text())
m["act"]["tops"] = m["act"]["drums"]
m["stems"].append("tops")
m.pop("level", None)
p.write_text(json.dumps(m))
print("GIVEN")
"""


def _give_tops(site, track):
    site["tops_cleanup"].append(site["tops_dir"] / f"t{track}" / "tops.flac")
    r = subprocess.run([sys.executable, "-c", GIVE_TOPS.replace("TID", str(track))], env=site["env"],
                       capture_output=True, text=True)
    assert "GIVEN" in r.stdout, r.stderr[-2000:]


_old_saves = itertools.count()


def _old_state(site, page, track, snap_only=False):
    """A mixer as it was saved before Tops: four tracks, a Drums part with settings of its own, one snapshot, v 2, clean."""
    _kits(site); _mixer(site, page); _roll(page, "drums", track)
    page.evaluate("""(async()=>{const M=CRATE.MX;M.order=M.order.filter(id=>id!=='tops');delete M.roles.tops;delete M.slots.tops;
      Object.assign(M.slots.drums,{db:-5,lock:true,eq:[1,0,2],dly:0.2,rev:0.3});await CRATE.mxSync()})()""")
    page.click("#sncap"); page.wait_for_function("CRATE.MX.snaps.length===1")
    # (a name of its own each time: saving over another saved mix of the same name asks first, with a confirm)
    _name(page,f"before tops {next(_old_saves)}"); _menu(page, "mxsave")
    page.wait_for_function("!CRATE.MX._saving&&CRATE.MX.savedSig&&CRATE.MX.savedSig===CRATE.mxSig()")
    saved = page.evaluate("""snapOnly=>{CRATE.mxPlay(false);const s=JSON.parse(localStorage.getItem('dcStems'));s.v=2;
      [s,...s.snaps].forEach(x=>Object.values(x.slots).forEach(p=>{delete p.kit}));
      const mark=JSON.parse(CRATE.mxSig(2));mark.snaps=s.snaps;s.savedSig=JSON.stringify(mark);
      if(snapOnly)delete s.slots.drums;
      return s}""", snap_only)
    _reload_with(page, saved)
    page.wait_for_function("typeof st!=='undefined'&&st.tab==='M'&&CRATE.MX&&CRATE.MX.songs", timeout=30000)


def test_drums_saved_before_tops_keep_them_on_their_own_track(site, page):
    _old_state(site, page, 904)
    page.wait_for_function("CRATE.MX.slots['drums~tops']&&CRATE.MX.slots['drums~tops'].buf&&CRATE.MX.slots.drums.buf", timeout=60000)
    assert page.evaluate("CRATE.MX.order.slice(0,2)") == ["drums", "drums~tops"] and page.evaluate("CRATE.MX.roles['drums~tops']") == "tops"
    same = "['track','bar0','n','k','off','db','mute','lock','dly','rev'].every(f=>(d[f]||0)===(t[f]||0))&&''+d.eq===''+t.eq"
    assert page.evaluate(f"(()=>{{const d=CRATE.MX.slots.drums,t=CRATE.MX.slots['drums~tops'];return {same}&&!d.kit}})()")
    assert page.evaluate(f"(()=>{{const s=CRATE.MX.snaps[0],d=s.slots.drums,t=s.slots['drums~tops'];return s.order[1]==='drums~tops'&&{same}}})()")
    assert "dirty" not in (page.get_attribute("#mxsave", "class") or "")                 # opening and splitting is not a change
    assert page.evaluate("JSON.parse(localStorage.getItem('dcStems')).v") == 5
    page.evaluate("CRATE.MX.snapSel=0"); assert page.evaluate("BLEND.changed()") is False
    page.click("#sncap"); page.wait_for_function("CRATE.MX.snaps.length===2")            # the play-strip view: the rows line up
    page.click("#snplay"); page.wait_for_function("CRATE.PB.on&&CRATE.PB.ready", timeout=90000)
    assert page.evaluate("CRATE.PB.rows.slice(0,2).map(r=>[r.id,r.stem,r.kind])") == [["drums", "drums", "same"], ["drums~tops", "tops", "same"]]
    assert page.evaluate("!!CRATE.PB.voice('drums~tops','a')")
    page.reload()                                                                        # and it is split once, not again
    page.wait_for_function("typeof st!=='undefined'&&st.tab==='M'&&CRATE.MX.slots['drums~tops']", timeout=30000)
    assert page.evaluate("CRATE.MX.order.filter(id=>CRATE.MX.roles[id]==='tops').length") == 1


def test_an_old_drums_part_only_in_a_snapshot(site, page):                              # Review Focus 4
    _old_state(site, page, 904, snap_only=True)
    page.wait_for_function("CRATE.MX.order.includes('drums~tops')", timeout=30000)
    assert page.evaluate("!CRATE.MX.slots['drums~tops']&&!!CRATE.MX.snaps[0].slots['drums~tops']")
    assert page.evaluate("''+CRATE.MX.order===''+CRATE.MX.snaps[0].order")


def test_a_part_split_once_its_song_has_tops(site, page):                               # Review Focus 1 and 5
    _old_state(site, page, 901)                                                          # 901 has no tops yet
    page.wait_for_function("CRATE.MX.slots.drums.buf&&!CRATE.MX.slots.drums._loading", timeout=60000)
    assert page.evaluate("CRATE.MX.slots.drums.kit===true&&!CRATE.MX.order.includes('drums~tops')")
    _roll(page, "drums", 902)                                                            # a new part of a song without tops
    assert page.evaluate("CRATE.MX.slots.drums.kit") is True
    assert page.evaluate("JSON.parse(localStorage.getItem('dcStems')).slots.drums.kit") is True
    assert page.evaluate("CRATE.MX.hist.drums[CRATE.MX.hpos.drums].kit") is True
    _give_tops(site, 902)
    page.evaluate("CRATE.TR.set('drums','st',1)")                                        # any new render: the list of songs is still stale
    page.wait_for_function("CRATE.MX.slots['drums~tops']&&CRATE.MX.slots['drums~tops'].track===902&&CRATE.MX.slots['drums~tops'].buf&&!CRATE.MX.slots.drums.kit", timeout=60000)
    assert page.evaluate("CRATE.MX.slots['drums~tops'].off") == 1
    _roll(page, "drums", 904)
    assert page.evaluate("!CRATE.MX.slots.drums.kit")                                    # a song with tops: nothing to keep


def test_old_drums_parts_in_a_full_mixer(site, page):
    _old_state(site, page, 904)
    page.wait_for_function("JSON.parse(localStorage.getItem('dcStems')).slots['drums~tops']", timeout=60000)
    page.evaluate("""(()=>{const s=JSON.parse(localStorage.getItem('dcStems'));s.v=2;s.order=s.order.filter(id=>id!=='drums~tops');delete s.slots['drums~tops'];
      for(let k=0;k<4;k++){const id='x'+k;s.order.push(id);s.roles[id]='drums';s.slots[id]={...s.slots.drums,stem:'drums'}}
      s.snaps=[];delete s.sel;localStorage.setItem('dcStems',JSON.stringify(s));
      Storage.prototype.setItem=()=>{}})()""")   # (the page being left mustn't autosave over it: a render may still be finishing)
    page.reload()
    page.wait_for_function("typeof st!=='undefined'&&st.tab==='M'&&CRATE.MX.order.length===13", timeout=60000)   # 8 tracks, 5 of them old Drums
    assert page.locator("#mxadd").count() == 1                                       # (48 tracks at most now: room for more)


VDUCK_AUDIO = """async () => {
  const BL = BLEND, SR = 44100, N = 4 * SR, out = {};
  const rms = (d, a, b) => { let s = 0; for (let i = Math.round(a); i < Math.round(b); i++) s += d[i] * d[i]; return Math.sqrt(s / (b - a)); };
  const db = x => 20 * Math.log10(x + 1e-12);
  // a "vocal": 220 Hz and two overtones, sung for a second, silent for a second, at the loudness the server gives every part
  const vocal = ctx => { const b = ctx.createBuffer(1, N, SR), d = b.getChannelData(0);
    for (let i = 0; i < N; i++) { const t = i / SR;
      d[i] = Math.floor(t) % 2 ? 0 : Math.sin(2 * Math.PI * 220 * t) + 0.5 * Math.sin(2 * Math.PI * 440 * t) + 0.25 * Math.sin(2 * Math.PI * 660 * t); }
    const g = 0.08 / rms(d, 0, SR); for (let i = 0; i < N; i++) d[i] *= g; return b; };
  // what is ducked: steady noise, so its level is easy to read
  const hiss = ctx => { const b = ctx.createBuffer(1, N, SR), d = b.getChannelData(0); let a = 12345;
    for (let i = 0; i < N; i++) { a = (a * 1664525 + 1013904223) >>> 0; d[i] = a / 2147483648 - 1; }
    const g = 0.08 / rms(d, 0, N); for (let i = 0; i < N; i++) d[i] *= g; return b; };
  const play = (ctx, buf) => { const s = ctx.createBufferSource(); s.buffer = buf; s.start(0); return s; };
  const O = { fx: true, bar: 2, DT: { '1/8': 1 / 8 } };
  // one track of this role under the vocals; -> that track alone
  const run = async (role, duck, voices = [{ db: 0, on: true }]) => {
    const c = new OfflineAudioContext(2, N, SR), merge = c.createChannelMerger(2); merge.connect(c.destination);
    const MX = {}; BL.out(MX, c); MX.master.disconnect();
    const outT = c.createGain(), outV = c.createGain(); outT.connect(merge, 0, 0); outV.connect(merge, 0, 1);
    const ct = BL.mkChain(c, outT, MX.bus);
    BL.applyChain(ct, BL.mixOf({ db: 0 }, role, { ...O, on: true, duck }), 0); play(c, hiss(c)).connect(ct.in);
    for (const v of voices) { const cv = BL.mkChain(c, outV, MX.bus);
      BL.applyChain(cv, BL.mixOf({ db: v.db }, 'vocals', { ...O, on: v.on }), 0); play(c, vocal(c)).connect(cv.in); }
    return (await c.startRendering()).getChannelData(0); };
  const ref = await run('tops', { on: false });
  const against = (y, a, b) => db(rms(y, a * SR, b * SR)) - db(rms(ref, a * SR, b * SR));
  const drop = async (...a) => { const y = await run(...a); return { sung: against(y, 2.4, 2.9), rest: against(y, 1.4, 1.9) }; };
  out.tops3 = await drop('tops', undefined);                       // no setting yet: on, 3 dB
  out.tops12 = await drop('tops', { on: true, db: 12 });
  out.off = await drop('tops', { on: false, db: 12 });
  out.muted = await drop('tops', { on: true, db: 12 }, [{ db: 0, on: false }]);
  out.quiet = await drop('tops', { on: true, db: 12 }, [{ db: -12, on: true }]);
  out.two = await drop('tops', { on: true, db: 12 }, [{ db: 0, on: true }, { db: 0, on: true }]);
  for (const r of ['drums', 'bass', 'vocals', 'oneshot']) out[r] = await drop(r, { on: true, db: 12 });
  // the whole range: as much off at 100 Hz as at 8 kHz
  const band = async (data, f0) => { const c = new OfflineAudioContext(1, data.length, SR), b = c.createBuffer(1, data.length, SR); b.getChannelData(0).set(data);
    const f = c.createBiquadFilter(); f.type = 'bandpass'; f.frequency.value = f0; f.Q.value = 2; play(c, b).connect(f); f.connect(c.destination);
    return (await c.startRendering()).getChannelData(0); };
  const y12 = await run('tops', { on: true, db: 12 });
  const at = async f => db(rms(await band(y12, f), 2.4 * SR, 2.9 * SR)) - db(rms(await band(ref, f), 2.4 * SR, 2.9 * SR));
  out.low = await at(100); out.high = await at(8000);
  // Other: by frequency. The vocal is at 220, 440 and 660 Hz: Other gives way there, and keeps its lows and its top
  const o12 = await run('other', { on: true, db: 12 }), o3 = await run('other', undefined), oOff = await run('other', { on: false, db: 12 });
  const o2 = await run('other', { on: true, db: 12 }, [{ db: 0, on: true }, { db: 0, on: true }]);
  const dip = async (y, f, a = 2.4, b = 2.9) => db(rms(await band(y, f), a * SR, b * SR)) - db(rms(await band(ref, f), a * SR, b * SR));
  out.other = { at250: await dip(o12, 250), at500: await dip(o12, 500), at4k: await dip(o12, 4000), at8k: await dip(o12, 8000), at60: await dip(o12, 60),
    d250: await dip(o3, 250), d4k: await dip(o3, 4000), rest250: await dip(o12, 250, 1.4, 1.9), off250: await dip(oOff, 250), two250: await dip(o2, 250) };
  // one chain, its track's role changed from Bass to Other to Tops
  { const c = new OfflineAudioContext(1, SR, SR), MX = {}; BL.out(MX, c); const ch = BL.mkChain(c, c.destination, MX.bus), seen = [];
    for (const role of ['bass', 'other', 'tops']) { BL.applyChain(ch, BL.mixOf({ db: 0 }, role, { ...O, on: true }), 0); seen.push([ch.ducked, ch.vducked, ch.vbanded]); }
    out.switched = seen; }
  // a chain on a bus that has no vocal bus
  { const c = new OfflineAudioContext(1, SR, SR), ch = BL.mkChain(c, c.destination, BL.duckBus(c));
    for (const role of ['other', 'tops']) BL.applyChain(ch, BL.mixOf({ db: 0 }, role, { ...O, on: true }), 0);
    ch.drop(); out.bare = [ch.vducked, ch.vbanded]; }
  return out;
}"""


def test_vocal_duck_audio(page):
    """The vocal duck, measured offline. Tops drop by close to the amount while the vocal sings, across the whole range,
    and are back between phrases. Other gives way where the voice is and keeps its lows and its top. Nothing else is touched."""
    o = page.evaluate(VDUCK_AUDIO)
    assert -3.6 < o["tops3"]["sung"] < -2.2 and o["tops3"]["rest"] > -0.5
    assert -13.0 < o["tops12"]["sung"] < -9.5 and o["tops12"]["rest"] > -1.0
    assert o["off"]["sung"] > -0.1 and o["muted"]["sung"] > -0.1
    assert o["quiet"]["sung"] > o["tops12"]["sung"] + 3            # a quieter vocal ducks less
    assert o["two"]["sung"] > -13.0                                # two vocals: no deeper than the amount
    assert all(o[r]["sung"] > -0.1 for r in ("drums", "bass", "vocals", "oneshot"))
    assert abs(o["low"] - o["high"]) < 0.5                         # Tops: the whole range, not a shelf
    b = o["other"]
    assert -13.5 < b["at250"] < -8 and b["at500"] < -4             # Other at 12 dB: down where the voice is
    assert b["at4k"] > -1.5 and b["at8k"] > -1.0 and b["at60"] > -1.0   # and its top and its lows left alone
    assert -4.2 < b["d250"] < -2.0 and b["d4k"] > -0.6             # at 3 dB, the amount it starts with
    assert b["rest250"] > -1.0 and b["off250"] > -0.1 and b["two250"] > -14.0   # back between phrases; off is off; two vocals go no deeper
    assert o["switched"] == [[True, False, False], [False, False, True], [False, True, False]] and o["bare"] == [False, False]


def test_vocals_duck_tops_and_other(site, page):
    _kits(site); _mixer(site, page); _roll(page, "drums", 904); _roll(page, "tops", 905)
    for stem in ('bass','tops','other'):
        _device(page,stem,None)
        assert page.locator(f'[data-mxduckon="{stem}"]').count()==1
    _device(page,'other',None)
    assert 'vocals' in page.inner_text('[data-dev="duck"]')
    _device(page,'bass',None)
    assert 'lows' in page.inner_text('[data-dev="duck"]')
    page.wait_for_function("(()=>{const c=id=>CRATE.MX.slots[id]._c;return c('other').vbanded&&!c('other').vducked&&c('tops').vducked&&!c('tops').vbanded&&!c('bass').vducked&&c('bass').ducked&&!c('vocals').vducked})()")
    assert page.evaluate("BLEND.duckDb(CRATE.MX.duck.other)") == 3
    page.click("#mxfx")                                                              # the ducks are not effects
    page.wait_for_function("CRATE.MX.fx===false&&CRATE.MX.slots.other._c.vbanded===true")
    page.click("#mxfx")
    page.click('[data-mxsolo="drums"]')                                              # a vocal that is soloed out ducks nothing
    page.wait_for_function("CRATE.MX.slots.vocals._c.vol.gain.value<0.001")
    page.click('[data-mxsolo="drums"]')
    _name(page,"ducked"); _menu(page, "mxsave")
    page.wait_for_function("CRATE.MX.savedSig===CRATE.mxSig()")
    page.click("#sncap"); page.wait_for_function("CRATE.MX.snaps.length===1")
    _menu(page, "mxsave"); page.wait_for_function("CRATE.MX.savedSig===CRATE.mxSig()")
    page.evaluate("CRATE.TR.set('other','duck',6)")
    assert "dirty" in page.get_attribute("#mxsave", "class") and page.evaluate("BLEND.changed()") is True
    _device(page,'tops',None)
    page.click('[data-mxduckon="tops"]')
    page.wait_for_function("CRATE.MX.slots.tops._c.vducked===false&&CRATE.MX.duck.tops.on===false")
    page.reload()
    page.wait_for_function("typeof st!=='undefined'&&st.tab==='M'&&CRATE.MX.duck.other", timeout=30000)
    assert page.evaluate("[CRATE.MX.duck.other,CRATE.MX.duck.tops]") == [{"on": True, "db": 6}, {"on": False, "db": 3}]
    _device(page,'other',None)                                                       # (a reload opens no editor)
    for w in (1512, 1280):                                                           # the longer rows still fit
        page.set_viewport_size({"width": w, "height": 800}); page.wait_for_timeout(200)
        _chain_in_view(page)


def test_state_saved_before_the_vocal_duck_uses_its_default(site, page):
    _old_state(site, page, 904)                                                      # v 2, clean, one snapshot, old Drums
    page.wait_for_function("CRATE.MX.slots['drums~tops']&&CRATE.MX.slots['drums~tops'].buf&&CRATE.MX.slots.other.buf", timeout=60000)
    enabled = "(d=>['other','drums~tops','bass'].every(id=>d[id]?.on!==false))"
    assert page.evaluate(f"{enabled}(CRATE.MX.duck)") and page.evaluate(f"{enabled}(CRATE.MX.snaps[0].duck)")
    page.click("#mxplay")
    page.wait_for_function("['other','drums~tops','bass'].every(id=>CRATE.MX.slots[id]._c)")
    assert page.evaluate("CRATE.MX.slots.other._c.vbanded&&CRATE.MX.slots['drums~tops']._c.vducked&&CRATE.MX.slots.bass._c.ducked")
    assert "dirty" not in (page.get_attribute("#mxsave", "class") or "")
    page.evaluate("CRATE.MX.snapSel=0"); assert page.evaluate("BLEND.changed()") is False
    assert page.evaluate("JSON.parse(localStorage.getItem('dcStems')).v") == 5
    _menu(page, "mxclear"); _menu(page, "mxclear")                                   # a clean slate ducks as a new mixer does
    _roll(page, "other", 902); _roll(page, "vocals", 901)
    page.wait_for_function("CRATE.MX.slots.other._c&&CRATE.MX.slots.other._c.vbanded===true")


def test_playback_ducks_under_the_vocals(site, page):
    _strip(site, page)
    page.click("#snplay")
    page.wait_for_function("CRATE.PB.on&&CRATE.PB.ready&&CRATE.PB.playing", timeout=90000)
    assert page.evaluate("CRATE.PB.voice('other','a').chain.vbanded") is True        # A's Other, under the vocal
    assert page.evaluate("(()=>{const c=CRATE.PB.voice('vocals','a').chain;return c.vducked||c.vbanded})()") is False
    assert page.evaluate("CRATE.PB.voice('bass','a').chain.ducked") is True          # and the bass's own duck is as it was


def test_playback_ducks_each_side_by_its_own_role(site, page):
    _kits(site)
    _mixer(site, page)
    page.click("#sncap")
    page.wait_for_function("CRATE.MX.snaps.length===1")
    _more(page, "other")
    page.select_option('[data-mxrole="other"]', "tops")
    page.wait_for_function("CRATE.MX.slots.other?.stem==='tops'&&CRATE.MX.slots.other.buf&&!CRATE.MX.slots.other._loading")
    page.click("#sncap")
    page.wait_for_function("CRATE.MX.snaps.length===2")
    page.click("#snplay")
    page.wait_for_function("CRATE.PB.ready&&CRATE.PB.playing", timeout=90000)
    assert page.evaluate("""() => ['a','b'].map(side => {
        const {vbanded, vducked} = CRATE.PB.voice('other', side).chain;
        return [vbanded, vducked];
    })""") == [[True, False], [False, True]]


def test_vocal_duck_migration_ignores_a_previous_bass_setting(site, page):
    _mixer(site, page)
    page.click("#sncap")
    page.wait_for_function("CRATE.MX.snaps.length===1")
    # Earlier builds kept a slot's Bass setting when Plays changed its role to Other.
    page.evaluate("""() => {
        const s = JSON.parse(localStorage.getItem('dcStems'));
        s.v = 3;
        for (const mix of [s, ...s.snaps]) mix.duck.other = {on: true, db: 12};
        const mark = JSON.parse(CRATE.mxSig(3));
        mark.snaps = s.snaps;
        s.savedSig = JSON.stringify(mark);
        localStorage.setItem('dcStems', JSON.stringify(s));
    }""")
    page.reload()
    page.wait_for_function("CRATE.MX?.slots.other?.buf", timeout=60000)
    assert page.evaluate("""[CRATE.MX, CRATE.MX.snaps[0]].map(mix => {
        const duck = mix.duck?.other;
        return [duck?.on !== false, BLEND.duckDb(duck), BLEND.gduckDb(duck)];
    })""") == [[True, 3, 2]] * 2
    assert "dirty" not in (page.get_attribute("#mxsave", "class") or "")


def test_tops_split_keeps_an_edited_companion_track(site, page):
    _old_state(site, page, 904)
    page.wait_for_function("CRATE.MX.slots['drums~tops']?.buf", timeout=60000)
    _roll(page, "drums~tops", 905)
    _roll(page, "drums", 902)
    _give_tops(site, 902)
    page.evaluate("async () => { await CRATE.mxRefreshSongs(); await CRATE.mxSync(); }")
    assert page.evaluate("CRATE.MX.slots['drums~tops'].track") == 905
    assert page.evaluate("""() => {
        const m = CRATE.MX;
        const id = m.order.find(id => m.roles[id] === 'tops' && m.slots[id]?.track === 902);
        return !!id && m.snaps[0].order.includes(id) && m.snaps[0].slots['drums~tops'].track === 904;
    }""")


def test_playback_reloads_drums_after_a_kit_split(site, page):
    _old_state(site, page, 901)
    page.wait_for_function("CRATE.MX.slots.drums?.buf", timeout=60000)
    for count in (2, 3):
        page.click("#sncap")
        page.wait_for_function("n => CRATE.MX.snaps.length === n", arg=count)
    page.click("#snplay")
    page.wait_for_function("CRATE.PB.ready&&CRATE.PB.playing&&CRATE.PB.nextReady", timeout=60000)
    page.evaluate("window.wholeDrums = CRATE.PB.voice('drums','a').buf")
    _give_tops(site, 901)
    _set(page, "#pbm", 100)
    page.click("#pbnext")
    page.wait_for_function("CRATE.PB.i===1&&CRATE.PB.ready", timeout=60000)
    assert page.evaluate("CRATE.PB.voice('drums','a').buf !== wholeDrums && !!CRATE.PB.voice('drums~tops','a')")
    page.click("#pbback")
    assert page.evaluate("!!CRATE.MX.slots['drums~tops'].buf")


def test_vocal_duck_releases_a_discarded_mixer_chain(site, page):
    _mixer(site, page)
    page.click("#sncap")
    page.wait_for_function("CRATE.MX.snaps.length===1")
    page.evaluate("window.previousOther = CRATE.MX.slots.other._c")
    assert page.evaluate("previousOther.vbanded")
    page.evaluate("CRATE.mxPlay(false)")       # (stopped: the mixer is rebuilt; while playing its chains carry on to the bar line)
    page.evaluate("CRATE.MX.slots.other.db=-9")   # (changed since: the snapshot you are on comes back only then)
    page.click('[data-sn="0"]')
    page.wait_for_function("!previousOther.vbanded", timeout=1500)
    page.wait_for_function("CRATE.MX.slots.other.buf&&!CRATE.MX.slots.other._loading", timeout=60000)
    page.evaluate("CRATE.mxPlay(true)")
    page.wait_for_function("CRATE.MX.slots.other._c?.vbanded && CRATE.MX.slots.other._c !== previousOther")


def test_clean_on_other_and_vocals_tracks(site, page):
    """Other and Vocals tracks have a Clean switch (drums, bass and one-shots don't): off, Clean, Clean+ and off again,
    each a new render the server is asked for by its strength. It is the track's own setting: a snapshot, a new part
    from the die and a reload keep it."""
    _mixer(site, page)
    page.wait_for_function("['drums','bass','vocals','other'].every(s=>CRATE.TR.has(s)&&CRATE.MX.slots[s].buf)", timeout=60000)
    _calls(page, block_prefetch=True)
    cleans = []
    for stem in ('drums', 'bass', 'vocals', 'other'):                                # (each track's own FX editor)
        _device(page, stem, None)
        cleans += page.evaluate("[...document.querySelectorAll('[data-mxclean]')].map(b=>b.dataset.mxclean)")
    assert sorted(cleans) == ["other", "vocals"]
    asked = lambda: page.evaluate("""() => {
        const p = CRATE.MX.slots.other;
        return __calls.filter(([path, args]) => path === 'api/stems/render' &&
            args.stem === 'other' && args.track === p.track && args.bar0 === p.bar0).pop()[1].cond || 0;
    }""")
    btn = '[data-mxclean="other"]'
    assert page.text_content(btn) == "Clean" and page.get_attribute(btn, "aria-pressed") == "false"
    assert page.evaluate(f"!/{EMOJI}/u.test(document.querySelector('[data-mxrow=\"other\"]').textContent)")
    for want, label in ((1, "Clean"), (2, "Clean+")):
        page.evaluate("window.before = CRATE.MX.slots.other.buf")
        page.evaluate("(()=>{const api=CRATE.api;CRATE.api=(p,b)=>p==='api/stems/render'&&b.stem==='other'?new Promise(r=>setTimeout(r,700)).then(()=>api(p,b)):api(p,b);window.__unslow=()=>{CRATE.api=api}})()")
        page.click(btn)
        page.wait_for_function(f"document.querySelector('{btn}').textContent==='Cleaning…'", timeout=5000)   # it says so while it renders
        page.click(btn)                                                          # a click meanwhile does nothing
        page.evaluate("__unslow()")
        page.wait_for_function(f"(p=>p.cond==={want}&&p.buf&&p.buf!==before&&!p._loading&&!p._cleaning)(CRATE.MX.slots.other)", timeout=60000)
        assert asked() == want and page.text_content(btn) == label and page.get_attribute(btn, "aria-pressed") == "true"
        assert page.evaluate("JSON.parse(localStorage.getItem('dcStems')).slots.other.cond") == want
    assert page.evaluate("CRATE.MX.slots.vocals.cond ?? 0") == 0                       # the other track's own
    page.click("#sncap")                                                              # a snapshot keeps it
    page.wait_for_function("CRATE.MX.snaps.length===1&&CRATE.MX.snaps[0].slots.other.cond===2")
    page.evaluate("window.before = CRATE.MX.slots.other.buf")
    page.click(btn)                                                                   # once more: off
    page.wait_for_function("(p=>!p.cond&&p.buf&&p.buf!==before&&!p._loading&&!p._cleaning)(CRATE.MX.slots.other)", timeout=60000)
    assert asked() == 0 and page.get_attribute(btn, "aria-pressed") == "false"
    assert "cond" not in page.evaluate("JSON.parse(localStorage.getItem('dcStems')).slots.other")
    page.click(btn)
    page.wait_for_function("(p=>p.cond===1&&p.buf&&!p._loading&&!p._cleaning)(CRATE.MX.slots.other)", timeout=60000)
    track = page.evaluate("CRATE.MX.slots.other.track")                                # a new part is cleaned too
    _roll(page, "other", 902 if track != 902 else 903)
    assert page.evaluate("CRATE.MX.slots.other.cond") == 1 and asked() == 1
    page.evaluate("CRATE.mxPlay(false)")
    page.click('[data-sn="0"]')                                                       # the snapshot comes back as it was
    page.wait_for_function("CRATE.MX.snapSel===0&&CRATE.MX.slots.other.cond===2&&CRATE.MX.slots.other.buf&&!CRATE.MX.slots.other._loading", timeout=120000)
    page.reload()
    page.wait_for_function("typeof st!=='undefined'&&st.tab==='M'&&CRATE.MX.slots.other&&CRATE.MX.slots.other.buf", timeout=60000)
    _device(page, 'other', None)                                                     # (a reload opens no editor)
    assert page.evaluate("CRATE.MX.slots.other.cond") == 2 and page.text_content(btn) == "Clean+"


def test_bass_is_even_by_default_and_parts_from_before_are_not(site, page):
    _mixer(site, page)
    _calls(page)
    bass = page.evaluate("CRATE.MX.slots.bass.track")
    _roll(page, "bass", 902 if bass != 902 else 903)
    asked = lambda: page.evaluate("""() => {
        const p = CRATE.MX.slots.bass;
        return __calls.filter(([path, args]) => path === 'api/stems/render' &&
            args.stem === 'bass' && args.track === p.track && args.bar0 === p.bar0).pop()[1].cond || 0;
    }""")
    assert page.evaluate("CRATE.MX.slots.bass.cond") == 1 and asked() == 1
    _device(page,'bass',None)
    assert page.locator("[data-mxeven]").count() == 1 and page.get_attribute('[data-mxeven="bass"]', "aria-pressed") == "true"
    assert page.evaluate("JSON.parse(localStorage.getItem('dcStems')).slots.bass.cond") == 1
    page.click("#mxfx")
    assert page.evaluate("CRATE.MX.fx===false&&CRATE.MX.slots.bass.cond===1")
    _device(page,'bass',None)
    assert page.get_attribute('[data-mxeven="bass"]', "aria-pressed") == "true"
    page.click("#mxfx")
    assert page.evaluate("(()=>{const a=CRATE.MX.slots.bass;return BLEND.sameAudio({...a,stem:'bass'},{...a,stem:'bass',cond:undefined})})()") is False
    for w in (1512, 1280):                                                           # the bass row still fits
        page.set_viewport_size({"width": w, "height": 800}); page.wait_for_timeout(200)
        _chain_in_view(page)
    # what counts as a change: a part with Even has one thing more in its signature; a part without has none (4)
    longer = "(()=>{const s=JSON.parse(CRATE.mxSig()).slots,len=r=>s.find(x=>x[0]===r)[1].length;return len('bass')-len('drums')})()"
    assert page.evaluate(longer) == 1
    _name(page,"even"); _menu(page, "mxsave"); page.wait_for_function("CRATE.MX.savedSig===CRATE.mxSig()")
    page.evaluate("window.evenBuffer = CRATE.MX.slots.bass.buf")
    _device(page,'bass',None)
    page.click('[data-mxeven="bass"]')                                               # off: a new render, and a change
    page.wait_for_function("""() => {
        const p = CRATE.MX.slots.bass;
        return !p.cond && p.buf && p.buf !== evenBuffer && !p._loading;
    }""")
    assert asked() == 0 and "dirty" in page.get_attribute("#mxsave", "class") and page.evaluate(longer) == 0
    assert "cond" not in page.evaluate("JSON.parse(localStorage.getItem('dcStems')).slots.bass")
    assert page.evaluate("CRATE.MX.hist.bass[CRATE.MX.hpos.bass].cond ?? null") is None
    _menu(page, "mxsave")
    page.wait_for_function("CRATE.MX.savedSig===CRATE.mxSig()")
    page.reload()                                                                    # a part without it stays without it
    page.wait_for_function("typeof st!=='undefined'&&st.tab==='M'&&CRATE.MX.slots.bass&&CRATE.MX.slots.bass.buf", timeout=60000)
    _device(page,'bass',None)
    assert page.get_attribute('[data-mxeven="bass"]', "aria-pressed") == "false"
    assert "dirty" not in (page.get_attribute("#mxsave", "class") or "")
    # 5. the play-strip view asks for the same render as the mixer
    page.evaluate("window.plainBuffer = CRATE.MX.slots.bass.buf")
    _device(page,'bass',None)
    page.click('[data-mxeven="bass"]')
    page.wait_for_function("""() => {
        const p = CRATE.MX.slots.bass;
        return p.cond === 1 && p.buf && p.buf !== plainBuffer && !p._loading;
    }""")
    page.click("#sncap"); page.wait_for_function("CRATE.MX.snaps.length===1")
    _roll(page, "drums", 902 if page.evaluate("CRATE.MX.slots.drums.track") != 902 else 903)
    page.click("#sncap"); page.wait_for_function("CRATE.MX.snaps.length===2")
    _calls(page); page.evaluate("__calls.length=0"); page.click("#snplay")
    page.wait_for_function("CRATE.PB.on&&CRATE.PB.ready", timeout=90000)
    strip = page.evaluate("__calls.filter(c=>c[0]==='api/stems/render'&&c[1].stem==='bass').map(c=>c[1].cond||0)")
    assert strip and all(c == 1 for c in strip)


def test_even_bass_prefetch_follows_the_new_role(site, page):
    _mixer(site, page)
    page.wait_for_function("CRATE.MX.pre.bass?.ready")
    assert page.evaluate("CRATE.MX.pre.bass.part.cond") == 1
    _more(page, "bass")
    page.select_option('[data-mxrole="bass"]', "other")
    page.wait_for_function("CRATE.MX.roles.bass === 'other' && !!CRATE.MX.slots.bass?.buf && !CRATE.MX.slots.bass._loading")
    assert page.evaluate("CRATE.MX.slots.bass.stem") == "other"
    assert page.evaluate("CRATE.MX.slots.bass.cond ?? null") is None


def test_even_bass_history_keeps_both_renders_of_one_part(site, page):
    _mixer(site, page)
    _roll(page, "bass", 901)
    _device(page,'bass',None)
    page.click('[data-mxeven="bass"]')
    page.wait_for_function("document.querySelector('[data-mxeven=bass]')?.getAttribute('aria-pressed') === 'false'")
    before = page.evaluate("""() => {
        const {track, bar0, n, k} = CRATE.MX.slots.bass;
        return [track, bar0, n, k];
    }""")
    # This checks history for the same part; source picking can choose different bars of a song.
    part=page.evaluate("""() => {const p=CRATE.MX.slots.bass;return {track:p.track,bar0:p.bar0,n:p.n,k:p.k,bars:p.bars,artist:p.artist,title:p.title,cond:1}}""")
    page.route('**/api/stems/pick',lambda route:route.fulfill(json={'part':part}))
    _roll(page, "bass", 901)
    page.unroute('**/api/stems/pick')
    assert page.evaluate("""() => {
        const {track, bar0, n, k} = CRATE.MX.slots.bass;
        return [track, bar0, n, k];
    }""") == before
    assert page.evaluate("""() => {
        const {hist, hpos} = CRATE.MX;
        return hist.bass.slice(hpos.bass - 1, hpos.bass + 1).map(p => p.cond || 0);
    }""") == [0, 1]
    page.click('[data-mxhist="bass:-1"]')
    page.wait_for_function("document.querySelector('[data-mxeven=bass]')?.getAttribute('aria-pressed') === 'false'")


def test_new_parts_use_the_octave_and_parts_from_before_the_clipper(site, page):
    _mixer(site, page)
    bass = page.evaluate("CRATE.MX.slots.bass.track")
    _roll(page, "bass", 902 if bass != 902 else 903)
    _device(page,'bass',None)
    switch = page.locator('[data-mxhk="bass"]')
    assert page.evaluate("CRATE.MX.slots.bass.hk") == "oct"
    assert switch.get_attribute("aria-pressed") == "true"
    page.evaluate("CRATE.TR.set('bass','harm',100)")
    live = "CRATE.MX.slots.bass._c"
    def gains(chain, kind):
        wet = {"drive": ("0.35", "0"), "oct": ("0", "BLEND.HARM.oct.gain"), "off": ("0", "0")}[kind]
        page.wait_for_function(f"Math.abs({chain}.hg.gain.value-{wet[0]})<0.001&&Math.abs({chain}.hgo.gain.value-{wet[1]})<0.001")
    gains(live, "oct")
    page.click("#mxfx")
    gains(live, "off")
    page.click("#mxfx")
    gains(live, "oct")
    _name(page,"octave")
    _menu(page, "mxsave")
    page.wait_for_function("CRATE.MX.savedSig===CRATE.mxSig()")
    vol = live + ".vol.gain.value"
    page.wait_for_timeout(200)
    v_oct = page.evaluate(vol)
    page.evaluate(f"window.__vols=[];window.__w=setInterval(()=>__vols.push({vol}),5)")
    switch.click()
    gains(live, "drive")
    page.wait_for_timeout(200)
    page.evaluate("clearInterval(__w)")
    lo, hi = sorted((v_oct, page.evaluate(vol)))
    assert page.evaluate("Math.min(...__vols)") > lo * 0.97
    assert page.evaluate("Math.max(...__vols)") < hi * 1.03
    assert "dirty" in page.get_attribute("#mxsave", "class")
    assert "hk" not in page.evaluate("JSON.parse(localStorage.getItem('dcStems')).slots.bass")
    _menu(page, "mxsave")
    page.wait_for_function("CRATE.MX.savedSig===CRATE.mxSig()")
    page.reload()
    page.wait_for_selector("#mxplay")
    page.click("#mxplay")
    page.wait_for_function(f"!!{live}", timeout=60000)
    gains(live, "drive")
    _device(page,'bass',None)
    assert switch.get_attribute("aria-pressed") == "false"
    assert "dirty" not in (page.get_attribute("#mxsave", "class") or "")
    for w in (1512, 1280):
        page.set_viewport_size({"width": w, "height": 800})
        _chain_in_view(page)
    page.click("#sncap")
    page.evaluate("CRATE.TR.set('other','harm',50)")
    page.click("#sncap")
    switch.click()
    gains(live, "oct")
    page.click("#sncap")
    page.click("#snplay")
    page.wait_for_function("CRATE.PB.ready&&CRATE.PB.playing&&CRATE.PB.nextReady")
    voice = "CRATE.PB.voice('bass','a')"
    page.evaluate(f"window.__bassVoice={voice}")
    gains(voice + ".chain", "drive")
    page.evaluate("CRATE.PB.setMaster(1)")
    page.click("#pbnext")
    page.wait_for_function("CRATE.PB.i===1&&CRATE.PB.ready")
    assert page.evaluate(f"{voice}===__bassVoice&&{voice}===CRATE.PB.voice('bass','b')")
    for m, kind in ((0.2, "drive"), (0.5, "oct"), (0.8, "oct")):
        page.evaluate(f"CRATE.PB.setMaster({m})")
        gains(voice + ".chain", kind)
        want = page.evaluate(f"""async()=>{{const v={voice},hc=await BLEND.harmMeasure(v.buf,'{kind}'),
          p=CRATE.MX.snaps[1].slots.bass;return 10**(p.db/20)*BLEND.harmComp(p,hc)}}""")
        page.wait_for_function(f"Math.abs({voice}.chain.vol.gain.value-{want})<0.001")


def test_one_shot_uses_octave_harmonics(site, page):
    _mixer(site, page)
    slot = _one_shot(page)
    p = f"CRATE.MX.slots['{slot}']"
    assert page.evaluate(p + ".hk") == "oct"
    _device(page,slot,None)
    assert page.get_attribute(f'[data-mxhk="{slot}"]', "aria-pressed") == "true"
    page.evaluate(f"CRATE.TR.set('{slot}','harm',100)")
    page.wait_for_function(f"{p}._hc&&{p}._c.hg.gain.value<0.001&&Math.abs({p}._c.hgo.gain.value-BLEND.HARM.oct.gain)<0.001")
    page.click(f'[data-tredit="{slot}:shape"]')
    beat = 60 / page.evaluate("CRATE.MX.bpm")
    dur = page.evaluate(p + ".buf.duration")
    fit = next(b for b in (1, 2, 4, 8) if 0.45 < b * beat / dur < 2.4)
    page.select_option(f'[data-mxwarp="{slot}"]', str(fit))
    page.wait_for_function(f"{p}.wbuf&&!{p}._loading", timeout=60000)
    assert page.evaluate(f"async()=>{p}._hc===await BLEND.harmMeasure({p}.wbuf,'oct')")
    _device(page,slot,None)
    page.click(f'[data-mxhk="{slot}"]')
    page.wait_for_function(f"!{p}.hk&&{p}._hc===null&&Math.abs({p}._c.hg.gain.value-0.35)<0.001")
    # The scheduler must see a freshly dealt one-shot and its compensation together.
    page.evaluate("""id=>{
      const original=BLEND.harmMeasure, sample=CRATE.MX.slots[id].sample;
      BLEND.harmMeasure=async(buf,kind)=>{
        if(kind==='oct' && buf.duration<2){
          BLEND.harmMeasure=original;
          await new Promise(resolve=>window.releaseShot=resolve);
        }
        return original(buf,kind);
      };
      void CRATE.mxRoll(id,true,sample);
    }""", slot)
    page.wait_for_function("!!window.releaseShot")
    assert page.evaluate(p + ".buf") is None
    page.evaluate("releaseShot()")
    page.wait_for_function(f"{p}.buf&&{p}._hc&&!{p}._loading")



def test_octave_measurement_follows_the_current_part(site, page):
    _mixer(site, page)
    slot = "CRATE.MX.slots.bass"
    _device(page,'bass',None)
    switch = page.locator('[data-mxhk="bass"]')
    # Hold the first measurement on the old buffer while the mixer handles other input.
    def hold_drive():
        page.evaluate("""() => {
          const original=BLEND.harmMeasure, old=CRATE.MX.slots.bass.buf;
          window.releaseDrive=null;
          BLEND.harmMeasure=async(buf,kind)=>{
            if(buf===old&&kind==='drive'){
              BLEND.harmMeasure=original;
              await new Promise(resolve=>window.releaseDrive=resolve);
            }
            return original(buf,kind);
          };
        }""")
        switch.click()
        page.wait_for_function("!!window.releaseDrive")
    hold_drive()
    switch.click()
    page.evaluate("releaseDrive()")
    page.wait_for_function(f"!{slot}._hkRequest&&{slot}.hk==='oct'")

    hold_drive()
    page.evaluate(f"window.__oldBuf={slot}.buf")
    _device(page,'bass',None)
    page.click('[data-mxeven="bass"]')
    page.wait_for_function(f"{slot}.buf!==__oldBuf&&!{slot}._loading")
    page.evaluate("releaseDrive()")
    page.wait_for_function(f"!{slot}.hk")
    assert page.evaluate(f"async()=>{slot}._hc===await BLEND.harmMeasure({slot}.buf,'drive')")

    switch.click()
    page.wait_for_function(f"{slot}.hk==='oct'")
    hold_drive()
    track = page.evaluate(slot + ".track")
    _roll(page, "bass", 902 if track != 902 else 903)
    page.evaluate("releaseDrive()")
    assert page.evaluate(slot + ".hk") == "oct"
    switch.click()
    page.wait_for_function(f"!{slot}.hk")
    page.click('[data-mxhist="bass:-1"]')
    page.wait_for_function(f"{slot}.track==={track}&&{slot}.buf")
    assert page.evaluate(slot + ".hk") == "oct"
    page.click('[data-mxhist="bass:1"]')
    page.wait_for_function(f"{slot}.track!=={track}&&{slot}.buf")
    assert page.evaluate(slot + ".hk") is None


def test_octave_toggle_after_snapshot_recall_keeps_other_bars_history(site, page):
    _mixer(site, page)
    p = "CRATE.MX.slots.bass"
    a = page.evaluate(p + ".bar0")
    b = 0 if a != 0 else 4
    page.click("#sncap")
    page.evaluate(f"CRATE.TR.setLoop('bass',{b},2)")
    page.click('[data-sn="0"]')
    page.wait_for_function(f"{p}.bar0==={a}&&{p}.buf")
    _device(page,'bass',None)
    page.click('[data-mxhk="bass"]')
    page.wait_for_function(f"!{p}.hk")
    page.click('[data-mxhist="bass:-1"]')
    page.wait_for_function(f"{p}.bar0==={a}&&{p}.buf")
    page.click('[data-mxhist="bass:1"]')
    page.wait_for_function(f"{p}.bar0==={b}&&{p}.buf")
    assert page.evaluate(p + ".hk") == "oct"


def test_a_trim_drag_goes_on_through_a_redraw(site, page):
    """A redraw in the middle of a trim drag (a render landing replaces the canvas) doesn't end it or throw the piece
    to the sample's end: the drag carries on over the new canvas."""
    _mixer(site, page)
    slot = _one_shot(page)
    _loaded(page)
    page.click(f'[data-tredit="{slot}:shape"]')                                       # (the trim is in the Shape editor)
    box = page.locator(f'canvas[data-mxtrim="{slot}"]').first.bounding_box()
    y = box["y"] + box["height"] / 2
    page.mouse.move(box["x"] + 0.3 * box["width"], y); page.mouse.down()
    page.mouse.move(box["x"] + 0.4 * box["width"], y, steps=2)
    page.evaluate("render()")                                                        # (the mixer drawn again)
    page.mouse.move(box["x"] + 0.7 * box["width"], y, steps=4); page.mouse.up()
    page.wait_for_function("id=>!!CRATE.MX.slots[id].trim", arg=slot, timeout=10000)
    a, b = page.evaluate("id=>CRATE.MX.slots[id].trim", slot)
    assert abs(a - 0.3) < 0.02 and abs(b - 0.7) < 0.02


def test_trimmed_octave_one_shot_keeps_level_at_playback_pitch(site, page):
    _mixer(site, page)
    slot = _one_shot(page)
    page.evaluate("""async id=>{
      const p=CRATE.MX.slots[id], sr=44100;
      const buf=new AudioBuffer({numberOfChannels:1,length:sr,sampleRate:sr}), data=buf.getChannelData(0);
      for(let i=0;i<sr;i++){
        const t=i/sr*2*Math.PI;
        data[i]=i<sr/5 ? 0.2*Math.sin(55*t)+0.1*Math.sin(110*t+3*Math.PI/4) : 0.2*Math.sin(440*t);
      }
      p.buf=buf;p.trim=null;p.off=p.ct=0;p._hc=await BLEND.harmMeasure(buf,'oct');
      CRATE.TR.set(id,'harm',100);
    }""", slot)
    _loaded(page)
    page.click(f'[data-tredit="{slot}:shape"]')                                       # (the trim is in the Shape editor)
    canvas = page.locator(f'canvas[data-mxtrim="{slot}"]').first
    canvas.wait_for(state="visible")
    box = canvas.bounding_box()
    y = box["y"] + box["height"] / 2
    page.mouse.move(box["x"] + 1, y)
    page.mouse.down()
    page.mouse.move(box["x"] + 0.2 * box["width"], y, steps=6)
    page.mouse.up()
    page.wait_for_function("id=>!!CRATE.MX.slots[id].trim", arg=slot, timeout=10000)
    for pitch in (0, 12):
        page.evaluate("([id,pitch])=>CRATE.TR.set(id,'st',pitch)", [slot, pitch])
        target = page.evaluate("""async id=>{
          const p=CRATE.MX.slots[id], [a,b]=p.trim, rate=2**(p.off/12);
          const ctx=new OfflineAudioContext(1,Math.ceil((b-a)*p.buf.length/rate),p.buf.sampleRate);
          const source=ctx.createBufferSource();source.buffer=p.buf;source.playbackRate.value=rate;
          source.connect(ctx.destination);source.start(0,a*p.buf.duration,(b-a)*p.buf.duration);
          const played=await ctx.startRendering(), hc=await BLEND.harmMeasure(played,'oct');
          return 10**(p.db/20)*BLEND.harmComp(p,hc);
        }""", slot)
        page.wait_for_function(f"Math.abs(20*Math.log10(CRATE.MX.slots['{slot}']._c.vol.gain.value/{target}))<0.05", timeout=3000)


NOTES_PASS = "from digitalcrate import notes; notes.run(quiet=True); print('NOTES OK')"


def _notes_measured(site):
    """Measure the test library's samples and songs now (notes.py): a fit must not change under a test when the
    server's own background pass lands."""
    r = subprocess.run([sys.executable, "-c", NOTES_PASS], env=site["env"], capture_output=True, text=True)
    assert "NOTES OK" in r.stdout, r.stderr[-2000:]


def _sent(page, path):
    """The state the page last sent with this api call."""
    return f"((__calls.filter(c=>c[0]==='{path}').pop()||[])[1]||{{}}).state"


def test_the_server_is_told_what_you_hear(site, page):
    """The state sent with a fit says how each track plays (a one-shot's `every`, mute, solo, a splice's pieces), and a
    muted track is no harmony for another track's deal, whatever it plays."""
    _mixer(site, page)
    _notes_measured(site)
    sid = _one_shot(page)
    _loaded(page)
    _calls(page)
    fits = _sent(page, "api/stems/fits")
    page.select_option(f'[data-mxevery="{sid}"]', "2")
    page.wait_for_function(f"{fits}?.slots['{sid}'].every===2")
    page.click('[data-mxmute="bass"]')
    page.wait_for_function(f"{fits}?.slots.bass.mute===true")
    page.click('[data-mxsolo="other"]')
    page.wait_for_function(f"{fits}?.slots.other.solo===true&&!{fits}.slots.vocals.solo")
    page.click('[data-mxsolo="other"]')
    page.click('[data-mxmute="bass"]')
    page.wait_for_function(f"!{fits}.slots.other.solo&&!{fits}.slots.bass.mute")
    page.select_option(f'[data-mxevery="{sid}"]', "1")
    page.evaluate("(p=>{p.cut=[[p.bar0,1],[p.bar0+2,1]];CRATE.mxSync()})(CRATE.MX.slots.vocals)")
    page.wait_for_function(f"(c=>c&&c.length===2&&c[1][0]===CRATE.MX.slots.vocals.bar0+2)({_sent(page, 'api/stems/info')}?.slots.vocals.cut)")
    _loaded(page)
    # Other a tritone from the rest: its chords count for the one-shot until it is muted, and then not at all
    path = json.dumps(page.evaluate(f"CRATE.MX.slots['{sid}'].sample"))

    def dealt():
        page.evaluate(f"CRATE.mxRoll('{sid}', true, {path})")
        _loaded(page)
        return page.evaluate(f"CRATE.MX.slots['{sid}'].fit")
    page.evaluate("CRATE.TR.set('other','st',6)")
    _loaded(page)
    apart = dealt()
    page.evaluate("CRATE.TR.set('other','st',0)")
    _loaded(page)
    along = dealt()
    page.click('[data-mxmute="other"]')
    muted = dealt()
    page.evaluate("CRATE.TR.set('other','st',6)")
    _loaded(page)
    assert apart != along                                   # heard, where Other sits changes the fit
    assert dealt() == muted                                 # muted, it doesn't
    assert page.evaluate(f"{_sent(page, 'api/stems/oneshot')}.slots.other.mute") is True


def test_a_one_shot_shows_the_shift_it_plays_at(site, page):
    """After a key change a one-shot's label says the shift it now plays at (its sample's key to the mixer's, as
    conform plays it, plus your semitones), and its per-bar fit follows, without dealing it again."""
    import sqlite3
    _mixer(site, page)
    # the test library's one-shots are drum hits: a short tone filed in D, for this test only
    path = "Vocals/Keyed/keyed_shot_d.wav"
    f = site["lib"] / path
    f.parent.mkdir(parents=True, exist_ok=True)
    site.setdefault("tops_cleanup", []).append(f.parent)
    t = np.arange(SR) / SR
    y = (0.3 * np.sin(2 * np.pi * 293.66 * t) * np.minimum(1, (1 - t) / 0.1)).astype(np.float32)
    sf.write(f, np.stack([y, y]).T, SR)
    db = sqlite3.connect(site["lib"] / "_data" / "samples.sqlite")
    ch = [0.0] * 12
    ch[2] = 1.0
    db.execute("INSERT INTO samples (id, track_id, category, subtype, kind, dur, key, scale, key_from, chroma, path) "
               "SELECT 'keyedshotd', track_id, 'Vocals', 'Vocal Chop', 'oneshot', 1.0, 'D', 'major', 'file', ?, ? FROM samples LIMIT 1",
               (json.dumps(ch), path))
    db.commit()
    try:
        page.evaluate(f"(()=>{{CRATE.MX.order.push('kshot');CRATE.MX.roles.kshot='oneshot';return CRATE.mxRoll('kshot',true,{json.dumps(path)})}})()")
        page.wait_for_function("CRATE.MX.slots.kshot&&CRATE.MX.slots.kshot.key==='D'&&CRATE.MX.slots.kshot.buf", timeout=120000)
        page.evaluate("CRATE.TR.set('kshot','st',1)")
        _loaded(page)
        _calls(page)
        for key in ("C", "E"):
            page.select_option("#mxkey", key)
            _loaded(page)
            semis = page.evaluate(f"fetch('api/conform/info?path={path}&key={key}').then(r=>r.json()).then(j=>j.semis)")
            want = semis + 1
            text = "D" + (f" {'+' if want > 0 else ''}{want} st" if want else "") + " ·"
            page.wait_for_function("t=>{const p=CRATE.MX.slots.kshot;return p._live&&p._live.fit.length===(p.n||1)&&document.querySelector('[data-mxrow=\"kshot\"] .mxsrc .sub').textContent.includes(t)}",
                                   arg=text, timeout=30000)
        assert page.evaluate("__calls.filter(c=>c[0]==='api/stems/oneshot').length") == 0      # nothing dealt again
    finally:
        db.execute("DELETE FROM samples WHERE id='keyedshotd'")
        db.commit()
        db.close()


def test_another_take_of_a_spliced_part_plays_and_keeps_its_cents(site, page):
    """⋯ → Other takes on a spliced part: the next take plays as a loop (the splice goes, as when you move the loop), and
    keeps the part's cents (the same song, the same tuning)."""
    _mixer(site, page)
    page.evaluate("CRATE.TR.set('other','ct',30)")
    _loaded(page)
    page.evaluate("(p=>{p.cut=[[p.bar0,1],[p.bar0+2,1]];CRATE.mxSync()})(CRATE.MX.slots.other)")
    page.wait_for_function("(p=>p.buf&&!p._loading&&p._playingLoop&&p._playingLoop.cut)(CRATE.MX.slots.other)", timeout=120000)
    b0 = page.evaluate("CRATE.MX.slots.other.bar0")
    _calls(page)
    _more(page, "other")
    page.click('[data-mxalt="other"]')
    page.wait_for_function(f"(p=>p.bar0!=={b0}&&p.buf&&!p._loading&&p._playingLoop&&!p._playingLoop.cut)(CRATE.MX.slots.other)", timeout=120000)
    assert page.evaluate("[CRATE.MX.slots.other.cut,CRATE.MX.slots.other.ct]") == [None, 30]
    r = page.evaluate("__calls.filter(c=>c[0]==='api/stems/render'&&c[1].stem==='other').pop()[1]")
    assert r.get("cut") is None and r["bar0"] == page.evaluate("CRATE.MX.slots.other.bar0")
    assert r["semis"] == pytest.approx(page.evaluate("CRATE.MX.info.slots.other.semis") + 0.3)


def test_other_take_keeps_driven_harmonics_if_render_fails(site, page):
    _mixer(site, page)
    p = "CRATE.MX.slots.other"
    _device(page,'other',None)
    page.click('[data-mxhk="other"]')
    page.wait_for_function(f"!{p}.hk")
    page.evaluate("""()=>{
      const p=CRATE.MX.slots.other;
      window.oldOther={buf:p.buf,hc:p._hc};
      const api=CRATE.api;
      CRATE.api=(path,body)=>{
        if(path==='api/stems/alts')return Promise.resolve({alts:[{bar0:p.bar0},{bar0:(p.bar0+1)%12}]});
        if(path==='api/stems/render'&&body.stem==='other')return Promise.reject(Error('take unavailable'));
        return api(path,body);
      };
    }""")
    _more(page, "other")
    page.click('[data-mxalt="other"]')
    page.wait_for_function(f"{p}.err==='take unavailable'")
    page.evaluate("CRATE.TR.set('other','harm',100)")
    assert page.evaluate(f"!{p}.hk&&{p}.buf===oldOther.buf&&{p}._hc===oldOther.hc")
    page.wait_for_function(f"Math.abs({p}._c.hg.gain.value-0.35)<0.001&&{p}._c.hgo.gain.value<0.001")


def test_octave_duplicate_gets_the_pending_one_shot_measurement(site, page):
    _mixer(site, page)
    slot = _one_shot(page)
    page.evaluate("""id => {
        const part = CRATE.MX.slots[id], original = BLEND.harmMeasure;
        const target = part.buf.duration / 2;
        BLEND.harmMeasure = async (buf, kind) => {
            if (kind === 'oct' && Math.abs(buf.duration - target) < 0.001) {
                BLEND.harmMeasure = original;
                await new Promise(resolve => { window.releaseDuplicateMeasure = resolve; });
            }
            return original(buf, kind);
        };
        window.beforeDuplicateMeasure = part._hc;
        void CRATE.TR.set(id, 'st', 12);
    }""", slot)
    page.wait_for_function("typeof window.releaseDuplicateMeasure === 'function'")
    _more(page, slot)
    page.click(f'[data-mxdup="{slot}"]')
    copy = page.evaluate("id => CRATE.MX.order[CRATE.MX.order.indexOf(id) + 1]", slot)
    page.evaluate("releaseDuplicateMeasure()")
    page.wait_for_function("""([id, copy]) => {
        const original = CRATE.MX.slots[id], duplicate = CRATE.MX.slots[copy];
        return original._hc !== beforeDuplicateMeasure && duplicate._hc === original._hc;
    }""", arg=[slot, copy], timeout=2000)


def test_master_chain_is_unity_when_quiet_trims_the_ends_and_holds_loud_peaks(page):
    r = page.evaluate("""(async()=>{const SR=48000;
      const run=async(make)=>{const ctx=new OfflineAudioContext(2,SR*2,SR),c=await CRATE.masterChain(ctx);make(ctx).connect(c.in);c.out.connect(ctx.destination);
        const d=(await ctx.startRendering()).getChannelData(0);let s=0,pk=0;for(let k=0;k<d.length;k++){pk=Math.max(pk,Math.abs(d[k]));if(k>=SR)s+=d[k]*d[k]}return {rms:Math.sqrt(s/SR),pk}};
      const tone=(f,a)=>ctx=>{const o=ctx.createOscillator(),g=ctx.createGain();o.frequency.value=f;g.gain.value=a;o.connect(g);o.start();return g};
      const noise=ctx=>{const b=ctx.createBuffer(2,SR*2,SR);for(let c=0;c<2;c++){const d=b.getChannelData(c);let x=7+c;for(let k=0;k<d.length;k++){x=(x*1664525+1013904223)>>>0;d[k]=(x/4294967296*2-1)*1.4}}
        const s=ctx.createBufferSource();s.buffer=b;s.start();return s};
      const A=0.03,ref=A/Math.SQRT2,db=x=>20*Math.log10(x/ref);
      return {mid:db((await run(tone(1000,A))).rms),low:db((await run(tone(20,A))).rms),high:db((await run(tone(15000,A))).rms),peak:(await run(noise)).pk,
              makeup:await CRATE.masterProbe({threshold:-18,knee:12,ratio:2,attack:0.03,release:0.25})}})()""")
    assert r["makeup"] > 1.2, r        # the browser's compressor adds make-up gain by itself
    assert abs(r["mid"]) < 0.5, r      # below the threshold: out at the level it went in
    assert -10 < r["low"] < -6, r      # 20 Hz, under the 30 Hz highpass
    assert -1.6 < r["high"] < -0.6, r  # 15 kHz, on the -1.5 dB shelf
    assert r["peak"] < 0.9, r          # noise peaking at 1.4 going in


def test_master_switch_is_on_by_default_bypasses_and_is_kept(site, page):
    page.evaluate("localStorage.setItem('dcStems', JSON.stringify({bpm:100,key:'',slots:{}}))")
    page.reload()
    page.evaluate("""() => {
        const start = OfflineAudioContext.prototype.startRendering;
        const gate = new Promise(resolve => { window.releaseMasterProbe = resolve; });
        // Hold back the master chain's calibration only (one second of mono at 48 kHz). Loading a part renders
        // offline too, to measure its harmonics, and must go through.
        OfflineAudioContext.prototype.startRendering = function () {
            const probe = this.length === 48000 && this.sampleRate === 48000 && this.destination.channelCount === 1;
            return probe ? gate.then(() => start.call(this)) : start.call(this);
        };
        const targets = new Set();
        const connect = AudioNode.prototype.connect, disconnect = AudioNode.prototype.disconnect;
        AudioNode.prototype.connect = function (target) {
            const output = connect.apply(this, arguments);
            if (this === CRATE.MX.master) targets.add(target);
            return output;
        };
        AudioNode.prototype.disconnect = function (target) {
            disconnect.apply(this, arguments);
            if (this === CRATE.MX.master) {
                if (arguments.length) targets.delete(target);
                else targets.clear();
            }
        };
        window.masterRoutedTo = target => {
            const {master, mast} = CRATE.MX;
            const node = target === 'direct' ? master.context.destination : mast.chain?.in;
            return targets.size === 1 && targets.has(node);
        };
    }""")
    _mixer(site, page)
    assert page.evaluate("CRATE.MX.mast.on") is True and _pressed(page, "#mxmaster")   # no saved 'master' key: on
    page.evaluate("for(let k=0;k<6;k++)document.getElementById('mxmaster').click()")
    assert page.evaluate("CRATE.MX.mast.built===0 && masterRoutedTo('direct')")
    page.evaluate("releaseMasterProbe()")
    page.wait_for_function("CRATE.MX.mast.chain", timeout=10000)
    page.wait_for_function("masterRoutedTo('chain')")
    page.wait_for_function("/^-?\\d+\\.\\d dB$/.test(document.getElementById('mxgr').textContent)", timeout=5000)
    page.evaluate("for(let k=0;k<6;k++)document.getElementById('mxmaster').click()")          # six quick flips: back on
    assert page.evaluate("CRATE.MX.mast.on") is True and page.evaluate("CRATE.MX.mast.built") == 1  # built once
    page.click("#mxmaster")
    assert page.evaluate("CRATE.MX.mast.on") is False
    assert page.evaluate("JSON.parse(localStorage.getItem('dcStems')).master.on") is False
    page.wait_for_function("document.getElementById('mxgr').textContent===''", timeout=2000)   # off: no readout
    page.wait_for_function("masterRoutedTo('direct')")
    page.reload()
    page.wait_for_function("typeof CRATE!=='undefined'&&CRATE.MX&&document.getElementById('mxbusfx')", timeout=60000)
    assert not _pressed(page, "#mxmaster")                                                    # kept across a refresh


def test_mixer_undo_preserves_new_mix_settings_and_playback(site, page):
    _mixer(site, page)
    page.evaluate("CRATE.mxSync()")
    state = """() => {
        const {v, master, glue, slots} = JSON.parse(localStorage.getItem('dcStems'));
        return [v, master.on, glue.on, slots.bass.cond, slots.bass.hk];
    }"""
    initial = page.evaluate(state)
    assert initial[:3] == [5, True, True] and initial[3] and initial[4] == "oct"
    page.evaluate("window.sourceBeforeUndo = CRATE.MX.slots.bass._s")
    _bus(page)
    for control, index in (("#mxmaster", 1), ("#mxglue", 2)):
        before = page.evaluate(state)
        after = before.copy()
        after[index] = False
        page.wait_for_timeout(700)
        page.click(control)
        assert page.evaluate(state) == after
        page.evaluate("CRATE.mxUndo(-1)")
        assert page.evaluate(state) == before
        page.evaluate("CRATE.mxUndo(1)")
        assert page.evaluate(state) == after
    assert page.evaluate("CRATE.MX.on && CRATE.MX.slots.bass._s === sourceBeforeUndo")


def test_delay_loops_are_connected_only_while_in_use(site, page):
    _mixer(site, page)
    setd = "(v)=>CRATE.TR.set('drums','dly',v/0.008)"
    on = "CRATE.MX.slots.drums._c.dlyOn"
    assert page.evaluate(on) is False                 # delay at zero: the loop is not in the graph
    page.evaluate(f"({setd})(0.3)"); assert page.evaluate(on) is True
    page.evaluate(f"({setd})(0)");   assert page.evaluate(on) is True    # echoes die away first
    page.wait_for_timeout(2000); page.evaluate(f"({setd})(0.2)")          # raised again inside the 4 s
    page.wait_for_timeout(3000); assert page.evaluate(on) is True
    page.evaluate(f"({setd})(0)"); page.wait_for_timeout(4400)
    assert page.evaluate(on) is False


def test_a_busy_page_does_not_make_drums_late(page):
    _drums(page, ("Kick",))
    page.evaluate("CRATE.PROJ.bpm=220;SK.lanes[0].pads[0].steps.fill(1);CRATE.drawSK()")
    page.evaluate("document.getElementById('skplay').click()")
    page.wait_for_timeout(700)
    page.evaluate("(()=>{const e=performance.now()+190;while(performance.now()<e);})()")  # the page blocks for 190 ms
    page.wait_for_timeout(500)
    late = page.evaluate("Math.max(...[...SK.lanes[0].live.values()].map(q=>q.src._t-q.t))")
    page.evaluate("document.getElementById('skplay').click()")
    assert late < 0.002, late  # every hit was scheduled before its time


def test_a_step_switched_on_just_ahead_still_sounds_this_pass(page):
    _drums(page, ("Kick",))
    page.evaluate("CRATE.PROJ.bpm=200;SK.lanes[0].pads[0].steps.fill(0);CRATE.drawSK()")
    page.evaluate("document.getElementById('skplay').click()")
    page.wait_for_timeout(1000)
    res = page.evaluate("""(async()=>{const l=SK.lanes[0],st=CRATE.barLen()/16,ac=l.g.context,j=Math.ceil((ac.currentTime+0.05-SK.start)/st)%16;
        document.querySelector(`[data-dstep="0:0:${j}"]`).click();const t0=ac.currentTime;await new Promise(r=>setTimeout(r,400));
        const q=l.live.get('0:'+j);return q?q.t-t0:null})()""")
    page.evaluate("document.getElementById('skplay').click()")
    assert res is not None and 0.03 < res < 0.25, res  # 50 to 125 ms ahead when clicked: inside the scheduled window


def test_restarting_playback_keeps_one_animation_loop(page):
    _drums(page, ("Kick",))
    page.evaluate("document.getElementById('skplay').click()")
    page.wait_for_timeout(300)
    page.evaluate("for(let k=0;k<3;k++){CRATE.skStop();CRATE.skPlay()}")  # stop and play inside one frame, three times
    n = page.evaluate("""(async()=>{const a=CRATE.perf.anim;for(let k=0;k<30;k++)await new Promise(r=>requestAnimationFrame(r));return CRATE.perf.anim-a})()""")
    page.evaluate("CRATE.skStop()")
    assert 28 <= n <= 33, n  # one loop: one call a frame


def test_waveforms_are_computed_once_and_drags_draw_once_a_frame(page):
    i = idx(page, "s[F.cat]!=='Percussion'")
    page.evaluate(f"CRATE.skAdd({i})")
    page.wait_for_function("SK.lanes[0]&&SK.lanes[0].state==='ok'&&document.querySelector('[data-skw=\"0\"]')", timeout=60000)
    a = page.evaluate("CRATE.perf.peaks")
    assert a >= 1
    page.evaluate("""() => {
        window.waveCanvas = document.querySelector('[data-skw="0"]');
        window.waveBase = waveCanvas._base;
        window.waveWidth = waveCanvas.width;
    }""")
    page.evaluate("for(let k=0;k<5;k++)CRATE.drawSK()")
    assert page.evaluate("CRATE.perf.peaks") == a  # redrawing reuses the peaks
    n = page.evaluate("""(async()=>{const c=document.querySelector('[data-skw="0"]'),r=c.getBoundingClientRect(),y=r.top+r.height/2,
        ev=(t,x)=>new MouseEvent(t,{bubbles:true,clientX:r.left+x,clientY:y,buttons:1});
        c.dispatchEvent(ev('mousedown',40));const a=CRATE.perf.skWave;for(let k=0;k<20;k++)window.dispatchEvent(ev('mousemove',60+k*4));
        for(let k=0;k<2;k++)await new Promise(r=>requestAnimationFrame(r));const n=CRATE.perf.skWave-a;window.dispatchEvent(ev('mouseup',140));return n})()""")
    assert 1 <= n <= 2, n  # twenty mouse moves, one repaint
    page.set_viewport_size({"width": 1100, "height": 1000})
    page.wait_for_function("""() => {
        const c = document.querySelector('[data-skw="0"]');
        return c.width !== waveWidth && c.width === Math.floor(c.clientWidth * devicePixelRatio);
    }""", timeout=3000)
    b = page.evaluate("CRATE.perf.peaks")
    page.evaluate("CRATE.drawSK()")
    assert page.evaluate("CRATE.perf.peaks") == b and b - a == 1  # a new width is computed once
    assert page.evaluate("document.querySelector('[data-skw=\"0\"]')===waveCanvas&&waveCanvas._base===waveBase")


def test_wav_export_bytes(page):
    r = page.evaluate("""(async()=>{const b=new AudioBuffer({numberOfChannels:1,length:5,sampleRate:44100});b.getChannelData(0).set([0,1,-1,0.5,2]);
        const u=CRATE.wavBytes(b),v=new DataView(u.buffer,u.byteOffset),s=[];for(let k=0;k<5;k++)s.push(v.getInt16(44+k*4,true),v.getInt16(46+k*4,true));
        let bin='';u.forEach(x=>bin+=String.fromCharCode(x));
        return {len:u.length,riff:String.fromCharCode(...u.subarray(0,4)),ch:v.getUint16(22,true),sr:v.getUint32(24,true),bits:v.getUint16(34,true),
                data:v.getUint32(40,true),s,same:(await CRATE.wavB64(b))===btoa(bin)}})()""")
    assert r == {"len": 64, "riff": "RIFF", "ch": 2, "sr": 44100, "bits": 16, "data": 20,
                 "s": [0, 0, 32767, 32767, -32767, -32767, 16383, 16383, 32767, 32767], "same": True}


def _lane(page):
    i = idx(page, "s[F.cat]!=='Percussion'")
    page.evaluate(f"CRATE.skAdd({i})")
    page.wait_for_function("SK.lanes[0]&&SK.lanes[0].state==='ok'", timeout=60000)


def test_quick_tempo_changes_reload_each_lane_once(page):
    _lane(page)
    page.evaluate("document.getElementById('skplay').click()")
    page.wait_for_timeout(300)
    urls = []
    page.on("request", lambda r: urls.append(r.url) if "api/conform?" in r.url else None)
    page.evaluate("(()=>{const b=CRATE.PROJ.bpm;CRATE.setProj({bpm:b+1});CRATE.setProj({bpm:b+2});CRATE.setProj({bpm:b+3})})()")
    assert page.evaluate("SK.lanes[0].state") == "loading" and not page.evaluate("SK.playing")
    page.wait_for_function("SK.lanes[0].state==='ok'&&SK.playing", timeout=60000)
    page.wait_for_timeout(500)
    bpm = page.evaluate("String(CRATE.PROJ.bpm)")
    page.evaluate("CRATE.skStop()")
    assert len(urls) == 1 and urls[0].endswith("bpm=" + bpm), urls  # one render, at the last tempo; playing again


def test_a_superseded_load_does_not_fail_the_lane(page):
    _lane(page)
    state = page.evaluate("(async()=>{const l=SK.lanes[0];await Promise.all([CRATE.skLoad(l),CRATE.skLoad(l)]);return l.state})()")
    assert state == "ok"


def test_galaxy_repaints_once_a_frame(page):
    page.evaluate("document.getElementById('tabG').click()")
    page.wait_for_function("document.getElementById('gll')&&!/loading/.test(document.getElementById('gll').textContent)", timeout=60000)
    if "unavailable" in page.evaluate("document.getElementById('gll').textContent"):
        pytest.skip("no galaxy map in this library")
    n = page.evaluate("""(async()=>{const c=document.getElementById('galc'),r=c.getBoundingClientRect();
        await new Promise(q=>requestAnimationFrame(q));const a=CRATE.perf.gal;
        for(let k=0;k<30;k++)c.dispatchEvent(new MouseEvent('mousemove',{bubbles:true,clientX:r.left+50+k*5,clientY:r.top+80}));
        for(let k=0;k<2;k++)await new Promise(q=>requestAnimationFrame(q));return CRATE.perf.gal-a})()""")
    assert 1 <= n <= 2, n


def test_reverb_impulse_is_built_once_and_caches_are_bounded(page):
    r = page.evaluate("""(()=>{const ac=new AudioContext(),a=CRATE.perf.ir,n=[1,2,3].map(()=>CRATE.padReverb(ac));
        const m=CRATE.lruMap(2);m.set('a',1);m.set('b',2);m.get('a');m.set('c',3);
        return {built:CRATE.perf.ir-a,nodes:n.every(x=>x instanceof ConvolverNode&&Math.abs(x.buffer.duration-3)<0.01),shared:n[0].buffer===n[1].buffer,
                keys:['a','b','c'].map(k=>m.has(k)),size:m.size}})()""")
    assert r == {"built": 1, "nodes": True, "shared": True, "keys": [True, False, True], "size": 2}


def test_a_swung_step_enabled_by_wheel_sounds_once_before_the_next_pass(page):
    _drums(page, ("Kick",))
    page.evaluate("CRATE.PROJ.bpm=120;SK.lanes[0].swing=0.6;SK.lanes[0].pads[0].steps.fill(0);CRATE.drawSK();CRATE.skPlay()")
    result = page.evaluate("""(async()=>{
        const l=SK.lanes[0],ac=l.g.context,st=CRATE.barLen()/16;
        const abs=Math.ceil((ac.currentTime+0.18-SK.start)/st)|1,j=abs%16,grid=SK.start+abs*st;
        while(ac.currentTime<grid+0.015)await new Promise(r=>setTimeout(r,4));
        const step=document.querySelector(`[data-dstep="0:0:${j}"]`);
        const wheel=dy=>step.dispatchEvent(new WheelEvent('wheel',{deltaY:dy,bubbles:true,cancelable:true}));
        wheel(-1);
        const hit=l.live.get('0:'+j);
        if(!hit)return null;
        const lead=hit.t-ac.currentTime,stop=hit.src.stop.bind(hit.src);
        let cancelled=false;
        hit.src.stop=()=>{cancelled=true;stop()};
        wheel(1);wheel(-1);
        return {lead,cancelled,replaced:l.live.get('0:'+j).src!==hit.src}
    })()""")
    page.evaluate("CRATE.skStop()")
    assert result is not None and 0.01 < result["lead"] < 0.075, result
    assert result["cancelled"] and result["replaced"], result


def test_a_tempo_reload_waits_for_a_lanes_replacement_request(page):
    _lane(page)
    page.evaluate("CRATE.skPlay()")
    pattern = "**/api/conform?*"
    pending = []
    page.route(pattern, lambda route: pending.append(route))
    with page.expect_request(pattern):
        page.evaluate("CRATE.setProj({bpm:CRATE.PROJ.bpm+1})")
    with page.expect_request(pattern):
        page.evaluate("void CRATE.skLoad(SK.lanes[0])")
    page.wait_for_timeout(100)
    resumed_early = page.evaluate("SK.playing")
    pending[0].abort()
    pending[1].continue_()
    page.wait_for_function("SK.lanes[0].state==='ok'&&SK.playing", timeout=60000)
    page.evaluate("CRATE.skStop()")
    assert not resumed_early


def test_space_starts_and_stops_the_mashup(site, page):
    """Space is play / stop on the Mashup tab, whatever control was used last. In a text box it types a space."""
    _mixer(site, page)
    on = "CRATE.MX.on"
    assert page.evaluate(on) is True
    page.keyboard.press("Space"); assert page.evaluate(on) is False
    assert page.inner_text("#mxplay") == "▶ play"
    page.keyboard.press("Space"); assert page.evaluate(on) is True
    page.focus("#mxplay"); page.keyboard.press("Space")                  # on the button itself: once, not twice
    assert page.evaluate(on) is False
    part = "[CRATE.MX.slots.drums.track,CRATE.MX.slots.drums.bar0]"
    before = page.evaluate(part)
    page.focus('[data-mxroll="drums"]'); page.keyboard.press("Space")    # on a die: plays, deals nothing
    page.wait_for_timeout(300)
    assert page.evaluate(on) is True and page.evaluate(part) == before
    _bus(page)
    page.focus("#mxmaster"); page.keyboard.press("Space")                # on a switch: the switch stays as it was
    assert page.evaluate(on) is False and _pressed(page, "#mxmaster")
    page.focus("#mxkey"); page.keyboard.press("Space")
    assert page.evaluate(on) is True
    page.focus("#mxbpm"); page.keyboard.press("Space")                   # typing: not a transport key
    assert page.evaluate(on) is True
    page.click("#tabS"); page.keyboard.press("Space")                    # another tab: the mashup is left alone
    assert page.evaluate(on) is True


def test_space_starts_and_stops_the_strip(site, page):
    _strip(site, page)
    page.click("#snplay")
    page.wait_for_function("CRATE.PB.on&&CRATE.PB.ready&&CRATE.PB.playing", timeout=90000)
    page.keyboard.press("Space"); assert page.evaluate("CRATE.PB.playing") is False
    page.keyboard.press("Space"); assert page.evaluate("CRATE.PB.playing") is True


def test_the_die_sits_before_the_song_and_stands_out(site, page):
    _mixer(site, page)
    page.set_viewport_size({"width": 1440, "height": 900})
    for slot in ("drums", "bass", "vocals", "other"):
        row = f'[data-mxrow="{slot}"] .trh'
        src, die, back = _box(page, f"{row} .mxsrc"), _box(page, f"{row} [data-mxroll]"), _box(page, f'{row} [data-mxhist="{slot}:-1"]')
        bars = _box(page, f"{row} .trbars")
        fwd = _box(page, f'{row} [data-mxhist="{slot}:1"]')
        assert 0 <= src["l"] - fwd["r"] <= 14, (slot, src, fwd)             # straight before the song's text (a name can't move it)
        assert die["r"] <= back["l"] and src["r"] <= bars["l"], (slot, die, back, bars)
        assert die["r"] - die["l"] > back["r"] - back["l"] and die["b"] - die["t"] <= 24, (slot, die, back)   # a little larger, not tall
        icon = _box(page, f"{row} [data-mxroll] svg")
        assert abs(icon["r"] - icon["l"] - 16) < 0.5 and abs(icon["b"] - icon["t"] - 16) < 0.5, (slot, icon)       # and upright
    assert page.evaluate("getComputedStyle(document.querySelector('[data-mxroll=\"drums\"]')).color"
                         "===getComputedStyle(document.querySelector('#mxplay.on')).backgroundColor")   # in the accent colour


GLUE_AUDIO = """async () => {
  const BL = BLEND, out = {}, db = x => 20 * Math.log10(x + 1e-12);
  const rms = (d, a, b) => { let s = 0; for (let i = Math.round(a); i < Math.round(b); i++) s += d[i] * d[i]; return Math.sqrt(s / (b - a)); };
  const O = { fx: false, on: true, bar: 2, DT: { '1/8': 1 / 8 }, duck: { on: false, ddb: 0 } };   // no effects, no ducks: the group alone
  const buffer = (c, fill) => { const b = c.createBuffer(1, c.length, c.sampleRate); fill(b.getChannelData(0), c.sampleRate); return b; };
  const click = at => (d, sr) => { d[Math.round(at * sr)] = 0.05; };
  const tone = (f, a) => (d, sr) => { for (let i = 0; i < d.length; i++) d[i] = a * Math.sin(2 * Math.PI * f * i / sr); };
  // a kit as the server gives it: a decaying 100 Hz hit every half second, at 0.08 RMS, its peaks held at -8 dBFS
  const kit = (d, sr) => { for (let i = 0; i < d.length; i++) { const t = (i / sr) % 0.5; d[i] = Math.sin(2 * Math.PI * 100 * t) * Math.exp(-t / 0.05); }
    const g = 0.08 / rms(d, 0, d.length); for (let i = 0; i < d.length; i++) d[i] = Math.max(-0.398, Math.min(0.398, d[i] * g)); };
  // the mixer's own output on an offline context. parts: [role, fill]; -> the mix
  const mix = async (parts, glue, SR = 44100, secs = 4) => {
    const c = new OfflineAudioContext(1, secs * SR, SR), MX = { glue: { on: glue } }; BL.out(MX, c);
    await MX.bus.g.ready;
    for (const [role, fill] of parts) { const ch = BL.mkChain(c, MX.master, MX.bus);
      BL.applyChain(ch, BL.mixOf({ db: 0 }, role, O), 0);
      const s = c.createBufferSource(); s.buffer = buffer(c, fill); s.connect(ch.in); s.start(0); }
    return (await c.startRendering()).getChannelData(0); };
  // 1. timing: a drum click and a bass click a tenth of a second apart stay a tenth of a second apart
  const peakAt = (y, a, b) => { let k = Math.round(a); for (let i = k; i < Math.round(b); i++) if (Math.abs(y[i]) > Math.abs(y[k])) k = i; return k; };
  for (const SR of [44100, 48000]) for (const glue of [true, false]) {
    const y = await mix([['drums', click(0.1)], ['bass', click(0.2)]], glue, SR, 1);
    const d = peakAt(y, 0, 0.15 * SR), b = peakAt(y, 0.15 * SR, SR), k = SR + (glue ? 'on' : 'off');
    out['gap' + k] = (b - d) - 0.1 * SR; out['late' + k] = d - 0.1 * SR; }
  // 2. how much it takes off, in 10 ms steps over the last two seconds
  const taken = async parts => { const on = await mix(parts, true), off = await mix(parts, false), w = 441; let most = -99, least = 99;
    for (let i = 2 * 44100; i + w < on.length; i += w) { const a = rms(off, i, i + w); if (db(a) < -40) continue;
      const r = db(a) - db(rms(on, i, i + w)); most = Math.max(most, r); least = Math.min(least, r); }
    return { most, least }; };
  out.kit = await taken([['drums', kit]]);
  out.pair = await taken([['drums', kit], ['tops', kit]]);              // Tops go through the same compressor
  // 3. levels: a quiet drum is not raised, a loud one is held, nothing else is touched
  const lv = async (role, fill, glue) => db(rms(await mix([[role, fill]], glue), 2 * 44100, 4 * 44100));
  const change = async (role, fill) => await lv(role, fill, true) - await lv(role, fill, false);
  out.quiet = await change('drums', tone(1000, 0.01)); out.loud = await change('drums', tone(200, 0.5));
  for (const r of ['bass', 'vocals', 'other', 'oneshot']) out[r] = await change(r, tone(200, 0.5));
  // 4. before the make-up is measured, a failed measurement, a role that changes, and chains that are not on the group
  { const c = new OfflineAudioContext(1, 44100, 44100), MX = {}; BL.out(MX, c); const g = MX.bus.g;
    out.early = [g.wet.gain.value, g.dry.gain.value];
    const ch = BL.mkChain(c, MX.master, MX.bus), seen = [];
    for (const role of ['drums', 'other', 'tops', 'bass']) { BL.applyChain(ch, BL.mixOf({ db: 0, dly: 0.3 }, role, { ...O, fx: true }), 0); seen.push(ch.grouped); }
    out.moved = seen; ch.drop();
    const own = BL.mkChain(c, c.createGain(), MX.bus); BL.applyChain(own, BL.mixOf({ db: 0 }, 'drums', O), 0); out.own = own.grouped;
    const bare = BL.mkChain(c, c.destination, BL.duckBus(c)); BL.applyChain(bare, BL.mixOf({ db: 0 }, 'drums', O), 0); bare.drop(); out.bare = bare.grouped;
    const failed = BL.drumGroup(c, c.destination, () => Promise.reject(new Error('no probe')));
    await failed.ready; out.failed = [failed.wet.gain.value, failed.dry.gain.value]; }
  // 5. A switch during a fade carries on from that fade's current gain.
  { const sr = 48000, c = new OfflineAudioContext(1, sr, sr);
    const g = BL.drumGroup(c, c.destination); g.set(false); await g.ready;
    const signal = new ConstantSourceNode(c); signal.connect(g.dry); signal.start();
    g.set(true, 0.020); g.set(false, 0.025);
    const dry = (await c.startRendering()).getChannelData(0);
    out.interrupted = [0.022, 0.024, 0.025, 0.027].map(t => dry[Math.round(t * sr)]); }
  return out;
}"""


def test_glue_audio(page):
    """The drum group, measured offline. Drums and Tops are held a little and never raised; nothing else is touched;
    nothing moves in time, with the glue on or off; and the drums play before the make-up gain is known."""
    o = page.evaluate(GLUE_AUDIO)
    for sr, late in ((44100, 264), (48000, 288)):
        for sw in ("on", "off"):
            assert abs(o[f"gap{sr}{sw}"]) <= 1 and abs(o[f"late{sr}{sw}"] - late) <= 1, (sr, sw, o)
    assert 0.3 < o["kit"]["most"] < 2.5 and o["kit"]["least"] > -0.2, o["kit"]   # light, and never louder
    assert o["pair"]["most"] > o["kit"]["most"] + 0.5
    assert abs(o["quiet"]) < 0.3 and o["loud"] < -1.5                             # no make-up gain; a loud tone is held
    assert all(abs(o[r]) < 0.05 for r in ("bass", "vocals", "other", "oneshot"))
    assert o["early"] == [0, 1] and o["failed"] == [0, 1]
    assert o["moved"] == [True, False, True, False] and o["own"] is False and o["bare"] is False
    assert o["interrupted"] == pytest.approx([0.8, 0.6, 0.5, 0.6], abs=0.002)


def test_glue_is_on_by_default_switches_off_and_is_kept(site, page):
    page.evaluate("""() => {
        const render = OfflineAudioContext.prototype.startRendering;
        const probe = new Promise(resolve => { window.releaseGlueProbe = resolve; });
        OfflineAudioContext.prototype.startRendering = function () {
            if (this.length === 48000 && this.sampleRate === 48000) return probe.then(() => render.call(this));
            return render.call(this);
        };
    }""")
    _kits(site); _mixer(site, page); _roll(page, "drums", 904); _roll(page, "tops", 905)
    assert _pressed(page, "#mxglue")                                                 # (the Mix bus's dock: Glue's card, then Master's)
    assert page.locator('#mxbusdock .trdev[data-dev="glue"] + .trdev[data-dev="master"] #mxmaster').count() == 1
    page.wait_for_function("(()=>{const g=CRATE.MX.bus&&CRATE.MX.bus.g,c=id=>CRATE.MX.slots[id]._c;return g&&g.on&&['drums','tops'].every(id=>c(id)&&c(id).grouped)&&['bass','vocals','other'].every(id=>c(id)&&!c(id).grouped)})()")
    assert page.inner_text("#mxglgr") == ""
    page.evaluate("releaseGlueProbe()")
    page.wait_for_function("CRATE.MX.bus.g.wet.gain.value>0.5&&CRATE.MX.bus.g.dry.gain.value<0.01")   # the make-up is measured and taken out (about 0.67)
    page.wait_for_function(r"/^-?\d+\.\d dB$/.test(document.getElementById('mxglgr').textContent)")
    with_glue = page.evaluate("CRATE.mxSig()")
    assert '"glue"' not in with_glue                                                 # on is not a change: older saves still match
    page.click("#mxfx")                                                              # the glue is not an effect
    page.wait_for_function("CRATE.MX.fx===false&&CRATE.MX.bus.g.on===true&&CRATE.MX.bus.g.wet.gain.value>0.5")
    page.click("#mxfx")
    _press(page, "#mxglue", False)
    page.wait_for_function("CRATE.MX.glue.on===false&&CRATE.MX.bus.g.wet.gain.value<0.01&&CRATE.MX.bus.g.dry.gain.value>0.99")
    assert page.inner_text("#mxglgr") == "" and page.evaluate("CRATE.mxSig()") != with_glue
    _press(page, "#mxglue", True)
    for s in ("drums", "tops"):                                                      # no drums: nothing to read
        _more(page, s); page.click(f'[data-mxdel="{s}"]'); page.wait_for_function(f"!CRATE.MX.slots['{s}']")
        if s == "drums":
            assert page.inner_text("#mxglgr").endswith(" dB")                        # Tops alone still use the group
    page.wait_for_function("document.getElementById('mxglgr').textContent===''")
    _press(page, "#mxglue", False)
    page.reload()
    page.wait_for_function("typeof st!=='undefined'&&st.tab==='M'&&document.getElementById('mxbusfx')", timeout=30000)
    assert not _pressed(page, "#mxglue") and page.evaluate("JSON.parse(localStorage.getItem('dcStems')).glue.on") is False
    for w in (1512, 1280):                                                           # the bar and the Mix bus's cards still fit
        page.set_viewport_size({"width": w, "height": 800}); page.wait_for_timeout(200)
        assert page.evaluate("[...document.querySelectorAll('.mxtop>*,#mxbusdock [data-dev=glue],#mxbusdock [data-dev=master]')].every(e=>e.getBoundingClientRect().right<=innerWidth+1)"), w


GDUCK_AUDIO = """async () => {
  const BL = BLEND, SR = 44100, N = 4 * SR, out = {}, db = x => 20 * Math.log10(x + 1e-12);
  const rms = (d, a, b) => { let s = 0; for (let i = Math.round(a); i < Math.round(b); i++) s += d[i] * d[i]; return Math.sqrt(s / (b - a)); };
  const buffer = (c, fill) => { const b = c.createBuffer(1, N, SR); fill(b.getChannelData(0)); return b; };
  // a "drum": a burst of one frequency, len seconds long, every `every` seconds, at the loudness the server gives every part
  const hit = (f, len, every) => d => { for (let i = 0; i < N; i++) { const t = i / SR; d[i] = (t % every) < len ? Math.sin(2 * Math.PI * f * t) : 0; }
    const g = 0.08 / rms(d, 0, N); for (let i = 0; i < N; i++) d[i] *= g; };
  const kick = hit(125, 0.1, 0.5), snare = hit(500, 0.1, 0.5), hat = hit(8000, 0.05, 0.25);
  const sung = d => { for (let i = 0; i < N; i++) d[i] = 0.113 * Math.sin(2 * Math.PI * 500 * i / SR); };   // a held 500 Hz note at 0.08 RMS
  // what is ducked: four steady tones, so each band's level is easy to read
  const TONES = [125, 500, 4000, 8000];
  const bed = d => { for (let i = 0; i < N; i++) { let v = 0; for (const f of TONES) v += 0.03 * Math.sin(2 * Math.PI * f * i / SR); d[i] = v; } };
  const O = { fx: true, bar: 2, DT: { '1/8': 1 / 8 } };
  // one track of this role under these keys ([role, fill, dB, on]); -> that track alone
  const run = async (role, duck, keys) => {
    const c = new OfflineAudioContext(2, N, SR), merge = c.createChannelMerger(2); merge.connect(c.destination);
    const MX = {}; BL.out(MX, c); MX.master.disconnect();
    const outT = c.createGain(), outK = c.createGain(); outT.connect(merge, 0, 0); outK.connect(merge, 0, 1);
    const play = (fill, ch) => { const s = c.createBufferSource(); s.buffer = buffer(c, fill); s.connect(ch.in); s.start(0); };
    const ct = BL.mkChain(c, outT, MX.bus);
    BL.applyChain(ct, BL.mixOf({ db: 0 }, role, { ...O, on: true, duck }), 0); play(bed, ct);
    for (const [r, fill, level = 0, on = true] of keys) { const ck = BL.mkChain(c, outK, MX.bus);
      BL.applyChain(ck, BL.mixOf({ db: level }, r, { ...O, on }), 0); play(fill, ck); }
    return (await c.startRendering()).getChannelData(0); };
  const band = async (data, f0) => { const c = new OfflineAudioContext(1, data.length, SR), b = c.createBuffer(1, data.length, SR); b.getChannelData(0).set(data);
    const f = c.createBiquadFilter(); f.type = 'bandpass'; f.frequency.value = f0; f.Q.value = 4;
    const s = c.createBufferSource(); s.buffer = b; s.connect(f); f.connect(c.destination); s.start(0);
    return (await c.startRendering()).getChannelData(0); };
  const ref = {}, flat = await run('other', { on: false }, []);
  for (const f of TONES) ref[f] = await band(flat, f);
  // the dip at f over a window counted from the hit that starts at 2 s (every window is whole cycles of 125 Hz)
  const dip = async (y, f, a, b) => db(rms(await band(y, f), (2 + a) * SR, (2 + b) * SR)) - db(rms(ref[f], (2 + a) * SR, (2 + b) * SR));
  const EARLY = [0.016, 0.04], HELD = [0.052, 0.1], SOON = [0.16, 0.2], REST = [0.3, 0.46], HAT = [0.02, 0.048];
  const D12 = { on: true, db: 0, ddb: 12 }, K = [['drums', kick]];
  const held = async (role, duck, keys, f = 125) => dip(await run(role, duck, keys), f, ...HELD);
  { const y = await run('other', D12, K);
    out.kick = { early: await dip(y, 125, ...EARLY), held: await dip(y, 125, ...HELD), soon: await dip(y, 125, ...SOON), rest: await dip(y, 125, ...REST),
      top: await dip(y, 4000, ...HELD) }; }
  out.first = await held('other', undefined, K);                        // no setting yet: on, 2 dB
  out.off = await held('other', { on: false, db: 0, ddb: 12 }, K);
  out.zero = await held('other', { on: true, db: 0, ddb: 0 }, K);
  out.muted = await held('other', D12, [['drums', kick, 0, false]]);
  out.quiet = await held('other', D12, [['drums', kick, -18]]);
  out.two = await held('other', D12, [['drums', kick], ['drums', kick]]);
  { const y = await run('other', D12, [['tops', hat]]);                // hats on a Tops track: Other's top gives way, its lows do not
    out.hat = { top: await dip(y, 8000, ...HAT), low: await dip(y, 125, ...HAT) }; }
  { const y = await run('other', { on: true, db: 6, ddb: 6 }, [['vocals', sung], ['drums', snare]]);   // a snare on a sung note: the dips add
    out.both = { hit: await dip(y, 500, ...HELD), between: await dip(y, 500, ...REST) }; }
  for (const r of ['drums', 'tops', 'bass', 'vocals', 'oneshot']) out[r] = await held(r, D12, K);
  // one chain, its track's role and its Duck changed
  { const c = new OfflineAudioContext(1, SR, SR), MX = {}; BL.out(MX, c); const ch = BL.mkChain(c, c.destination, MX.bus), seen = [];
    const set = (role, duck) => { BL.applyChain(ch, BL.mixOf({ db: 0 }, role, { ...O, on: true, duck }), 0); seen.push([ch.ducked, ch.vducked, ch.vbanded, ch.gbanded]); };
    set('bass'); set('other'); set('tops'); set('other', { on: true, db: 0, ddb: 2 }); set('other', { on: true, db: 3, ddb: 0 }); set('other', { on: false, db: 3, ddb: 2 });
    out.switched = seen; ch.drop(); }
  // a chain on a bus that has no drum bus
  { const c = new OfflineAudioContext(1, SR, SR), ch = BL.mkChain(c, c.destination, BL.duckBus(c));
    BL.applyChain(ch, BL.mixOf({ db: 0 }, 'other', { ...O, on: true }), 0); ch.drop(); out.bare = ch.gbanded; }
  return out;
}"""


def test_drum_duck_audio(page):
    """Other under the drums, measured offline. It gives way where the drums are, by close to its amount, quickly,
    and is back quickly; the dips add to the vocals'; nothing else is ducked by the drums."""
    o = page.evaluate(GDUCK_AUDIO)
    k = o["kick"]
    assert -15.0 < k["held"] < -8.0 and k["top"] > -1.0                # at 12 dB: down at 125 Hz, 4 kHz left alone
    assert k["early"] < -4.0                                           # quick attack: well on its way within 40 ms
    assert k["soon"] > -1.5 and k["rest"] > -0.5                       # quick release: back within 100 ms of the hit's end
    assert -3.0 < o["first"] < -1.2                                    # at 2 dB, the amount it starts with
    assert o["off"] > -0.1 and o["zero"] > -0.1 and o["muted"] > -0.1
    assert o["quiet"] > k["held"] + 3                                  # a quieter kit ducks less
    assert o["two"] > k["held"] - 2.0                                  # two kits: hardly deeper than one
    assert o["hat"]["top"] < -6.0 and o["hat"]["low"] > -1.0           # Tops feed it too, and it is by frequency
    b = o["both"]                                                      # 6 dB each: the vocal alone between hits, both on a hit
    assert -9.0 < b["between"] < -3.0 and -19.0 < b["hit"] < b["between"] - 3.0
    assert all(o[r] > -0.1 for r in ("drums", "tops", "bass", "vocals", "oneshot"))
    F, T = False, True
    assert o["switched"] == [[T, F, F, F], [F, F, T, T], [F, T, F, F], [F, F, F, T], [F, F, T, F], [F, F, F, F]] and o["bare"] is False


def test_drums_duck_other(site, page):
    _kits(site); _mixer(site, page); _roll(page, "drums", 904); _roll(page, "tops", 905)
    _device(page,'other',None)
    assert page.locator('[data-mxduckon="other"]').count() == 1                      # still one switch
    text = page.inner_text('[data-mxrow="other"] [data-dev="duck"]')
    assert "vocals" in text and "drums" in text
    for stem in ('tops','bass'):
        _device(page,stem,None)
        assert 'drums' not in page.inner_text('[data-dev="duck"]')
    page.wait_for_function("(()=>{const c=id=>CRATE.MX.slots[id]._c;return c('other').gbanded&&c('other').vbanded&&!c('tops').gbanded&&!c('bass').gbanded})()")
    assert page.evaluate("BLEND.gduckDb(CRATE.MX.duck.other)") == 2
    page.click("#mxfx")                                                              # the ducks are not effects
    page.wait_for_function("CRATE.MX.fx===false&&CRATE.MX.slots.other._c.gbanded===true")
    page.click("#mxfx")
    _name(page,"room"); _menu(page, "mxsave")
    page.wait_for_function("CRATE.MX.savedSig===CRATE.mxSig()")
    page.click("#sncap"); page.wait_for_function("CRATE.MX.snaps.length===1")
    _menu(page, "mxsave"); page.wait_for_function("CRATE.MX.savedSig===CRATE.mxSig()")
    page.evaluate("CRATE.TR.set('other','gduck',5)")
    assert "dirty" in page.get_attribute("#mxsave", "class") and page.evaluate("BLEND.changed()") is True
    assert page.evaluate("BLEND.gduckDb(CRATE.MX.snaps[0].duck.other)") == 2         # the snapshot keeps its own amount
    page.evaluate("CRATE.TR.set('other','gduck',0)")                                 # 0 is off, for the drums alone
    page.wait_for_function("(c=>!c.gbanded&&c.vbanded)(CRATE.MX.slots.other._c)")
    page.evaluate("CRATE.TR.set('other','gduck',5)")
    _device(page,'other',None)
    page.click('[data-mxduckon="other"]')                                            # the one switch turns both off
    page.wait_for_function("(c=>!c.gbanded&&!c.vbanded)(CRATE.MX.slots.other._c)")
    _device(page,'other',None)
    page.click('[data-mxduckon="other"]')
    page.wait_for_function("(c=>c.gbanded&&c.vbanded)(CRATE.MX.slots.other._c)")
    page.reload()
    page.wait_for_function("typeof st!=='undefined'&&st.tab==='M'&&CRATE.MX.duck.other", timeout=30000)
    assert page.evaluate("CRATE.MX.duck.other") == {"on": True, "db": 3, "ddb": 5}
    _device(page,'other',None)                                                       # (a reload opens no editor)
    for w in (1512, 1280):                                                           # the longer row still fits
        page.set_viewport_size({"width": w, "height": 800}); page.wait_for_timeout(200)
        _chain_in_view(page)


def test_old_mixes_default_to_drum_duck_and_keep_explicit_settings(site, page):
    _old_state(site, page, 904)                                                      # v 2, clean, one snapshot
    page.wait_for_function("CRATE.MX.slots.other&&CRATE.MX.slots.other.buf", timeout=60000)
    drum_amount = "(m=>BLEND.gduckDb(m.duck?.other))"
    assert page.evaluate(f"{drum_amount}(CRATE.MX)") == page.evaluate(f"{drum_amount}(CRATE.MX.snaps[0])") == 2
    page.click("#mxplay")
    page.wait_for_function("CRATE.MX.slots.other._c")
    assert page.evaluate("CRATE.MX.slots.other._c.gbanded") is True
    assert "dirty" not in (page.get_attribute("#mxsave", "class") or "")
    assert page.evaluate("JSON.parse(localStorage.getItem('dcStems')).v") == 5
    # An earlier vocal duck keeps its amount. A snapshot with the Duck switch off stays off.
    _menu(page, "mxclear"); _menu(page, "mxclear")
    _roll(page, "other", 902); _roll(page, "vocals", 901); _roll(page, "drums", 904)
    page.click("#sncap"); page.wait_for_function("CRATE.MX.snaps.length===1")
    _name(page,"four"); _menu(page, "mxsave")
    page.wait_for_function("CRATE.MX.savedSig===CRATE.mxSig()")
    saved = page.evaluate("""() => { const s = JSON.parse(localStorage.getItem('dcStems')); s.v = 4;
      for (const mix of [s, ...s.snaps]) for (const d of Object.values(mix.duck || {})) delete d.ddb;
      s.snaps[0].duck.other = {on:false, db:6};
      const signature = JSON.parse(CRATE.mxSig(4)); signature.snaps = s.snaps;
      s.savedSig = JSON.stringify(signature); return s; }""")
    _reload_with(page, saved)
    page.wait_for_function("typeof st!=='undefined'&&st.tab==='M'&&CRATE.MX.slots.other&&CRATE.MX.slots.other.buf", timeout=60000)
    mix = page.evaluate("(m=>[m.vband,m.gband])(BLEND.mixOf(CRATE.MX.slots.other,'other',{on:true,fx:true,bar:2,DT:{},duck:CRATE.MX.duck.other}))")
    assert mix == [3, 2]
    assert page.evaluate("CRATE.MX.snaps[0].duck.other") == {"on": False, "db": 6}
    assert "dirty" not in (page.get_attribute("#mxsave", "class") or "")
    page.click("#mxplay")
    page.wait_for_function("CRATE.MX.slots.other._c?.gbanded")
    page.click('[data-sn="0"]')
    page.wait_for_function("""() => {
        const chain = CRATE.MX.slots.other._c;
        return CRATE.MX.duck.other?.on === false && chain && !chain.vbanded && !chain.gbanded;
    }""")


def test_playback_groups_the_drums_and_ducks_other_under_them(site, page):
    _strip(site, page)
    page.click("#snplay")
    page.wait_for_function("CRATE.PB.on&&CRATE.PB.ready&&CRATE.PB.playing", timeout=90000)
    assert page.evaluate("CRATE.PB.voice('drums','a').chain.grouped") is True        # A's drums, in the group
    assert page.evaluate("CRATE.PB.voice('bass','a').chain.grouped") is False
    assert page.evaluate("CRATE.PB.voice('other','a').chain.gbanded") is True        # A's Other, under the drums
    assert page.evaluate("CRATE.PB.voice('bass','a').chain.ducked") is True          # and the bass's own duck is as it was


def test_the_die_stays_put_when_the_part_changes(site, page):
    """The die comes before the song's name, at the same place on every track, so a new part's longer or shorter
    name can't move it (you can click it again and again without looking)."""
    _mixer(site, page)
    at = lambda: page.evaluate("JSON.stringify(Object.fromEntries([...document.querySelectorAll('[data-mxrow]')].map(r=>[r.dataset.mxrow,Math.round(r.querySelector('[data-mxroll]').getBoundingClientRect().left)])))")
    before = json.loads(at())
    assert len(set(before.values())) == 1, before                # one column of dice down the mixer
    page.evaluate("(()=>{const p=CRATE.MX.slots.vocals;p.artist='An artist with a very long name indeed';p.title='and a title that goes on and on and on';CRATE.MX.slots.bass.artist='X';CRATE.MX.slots.bass.title='Y'})()")
    cur = page.evaluate("CRATE.MX.slots.other.track")
    _roll(page, "other", next(t for t in (901, 902, 903) if t != cur))
    assert json.loads(at()) == before
    assert page.evaluate("document.querySelector('[data-mxrow=\"vocals\"] .trsrc').getBoundingClientRect().left > document.querySelector('[data-mxrow=\"vocals\"] [data-mxroll]').getBoundingClientRect().right")


def test_the_song_search_closes(site, page):
    """Choose the song (under ⋯) opens a search; ✕, Esc from anywhere, or a click elsewhere puts it away again."""
    _mixer(site, page)
    def open_():
        page.click('[data-mxrow="bass"] [data-trmore]'); page.click('[data-mxrow="bass"] .trmenu [data-mxfind]')
        page.wait_for_selector(".mxfind #mxq")
    open_(); page.click(".mxfind [data-mxfindx]")
    assert page.locator(".mxfind").count() == 0
    open_(); page.locator("#mxfile").focus(); page.keyboard.press("Escape")
    assert page.locator(".mxfind").count() == 0
    open_(); page.click('[data-mxrow="drums"] .trname')
    page.wait_for_function("!document.querySelector('.mxfind')")
    open_()                                                          # mixing leaves it open: this track's or another's
    for sel in ('[data-mxrow="bass"] [data-mxsolo]', '[data-mxrow="bass"] [data-mxsolo]', '[data-mxrow="drums"] [data-mxmute]', '[data-mxrow="drums"] [data-mxmute]'):
        page.click(sel); page.wait_for_timeout(150)
        assert page.locator(".mxfind #mxq").count() == 1
    page.keyboard.press("Escape")
    open_(); page.fill("#mxq", "a")                                 # typing in it and clicking a result still work
    assert page.locator(".mxfind").count() == 1
    track = page.evaluate("+document.querySelector('.mxfind [data-mxsong]').dataset.mxsong.split(':')[1]")
    page.click(".mxfind [data-mxsong]")
    page.wait_for_function(f"CRATE.MX.slots.bass.track==={track}&&!document.querySelector('.mxfind')", timeout=120000)


def test_tracks_open_on_their_loops_and_remember_the_view(site, page):
    """Loops is the view tracks open in; Whole song, once chosen, is kept: to the play strip and back, and after a
    reload."""
    _mixer(site, page)
    page.wait_for_function("['drums','bass','vocals','other'].every(s=>CRATE.TR.has(s)&&CRATE.MX.slots[s]._viewMode)", timeout=20000)
    modes = lambda: page.evaluate("['drums','bass','vocals','other'].map(s=>CRATE.MX.slots[s]._viewMode)")
    pressed = lambda: page.evaluate("[...document.querySelectorAll('#trview button')].filter(b=>b.getAttribute('aria-pressed')==='true').map(b=>b.dataset.trview)")
    assert modes() == ["loop"] * 4 and pressed() == ["loop"]
    page.click('#trview [data-trview="song"]')
    page.wait_for_function("CRATE.MX.slots.drums._viewMode==='song'")
    assert page.evaluate("localStorage.getItem('dcStemsView')") == "song"
    page.reload(); page.click("#tabM"); page.wait_for_selector("#trview")
    page.wait_for_function("['drums','bass','vocals','other'].every(s=>CRATE.TR.has(s)&&CRATE.MX.slots[s]._viewMode==='song')", timeout=120000)
    assert pressed() == ["song"]


def test_new_starts_a_fresh_mashup(site, page):
    """New (the name menu): an empty slate, nothing dealt; it asks first when there is unsaved work, in place, the menu
    staying open."""
    _mixer(site, page)
    _name(page,"keeper")
    _menu(page, "mxnew")
    assert page.inner_text("#mxnew") == "sure?" and page.evaluate("CRATE.MX.name") == "keeper" and page.is_visible("#mxnew")
    _menu(page, "mxnew")
    page.wait_for_function("CRATE.MX.name===''")
    page.wait_for_timeout(1500)
    assert page.evaluate("Object.keys(CRATE.MX.slots).length") == 0                 # nothing is dealt
    assert page.evaluate("CRATE.MX.snaps.length") == 0 and page.inner_text("#mxnew").strip() == "New" and not page.is_visible("#mxnew")


def test_the_mashup_bar_is_one_row_and_the_mix_bus_closes_the_tracks(site, page):
    """The bar, one row: Layers · ▶ play, tempo, key, groove and its "shots + chops" box · 🎲 all, ♥ favorites, 👍, 👎, the
    harmony fit · ↶ ↷ and the mix's name menu · ⇩ Ableton…, and nothing else. Whole song / Loops sit on the line above the first track, and the Mix bus
    row (FX on / off where a track has S and M, a line saying how it is set) is the last row, before the ＋."""
    _mixer(site, page)
    shown = page.evaluate("""[...document.querySelectorAll('.mxtop button,.mxtop input,.mxtop select')]
        .filter(e=>e.getClientRects().length).map(e=>e.id)""")
    assert shown == ["mxlayersbtn", "mxplay", "mxbpm", "mxkey", "mxgroove", "mxgroovehits", "mxall", "mxfavonly", "mxup", "mxdown", "mxundo", "mxredo", "mxfile", "mxexport"]
    rows = page.evaluate("""(()=>{const t=document.querySelector('.mxtop').getBoundingClientRect().top;
        return [...document.querySelectorAll('.mxtop>*')].filter(e=>e.getClientRects().length).map(e=>Math.round(e.getBoundingClientRect().top-t))})()""")
    assert max(rows) - min(rows) <= 8, rows                                          # one row at 1440 px
    assert page.inner_text("#mxexport").strip() == "⇩ Ableton…"
    if page.evaluate("CRATE.MX.info&&CRATE.MX.info.fit!=null"):
        assert page.inner_text(".mxtop .mxfit").startswith("fits ") and page.inner_text(".mxtop .mxfit").endswith("%")
    for gone in ("mxmaster", "mxglue", "mxrvtype", "mxrvdecay", "mxfx", "mxbuf", "bron", "mxexlay", "mxexfx", "trview"):
        assert page.locator(f".mxtop #{gone}").count() == 0, gone
    assert page.locator(".mxgl").count() == 0                                        # (the groove's own line is gone)
    # Whole song / Loops: the line above the first track, and it still switches
    assert page.evaluate("(()=>{const v=document.querySelector('.mxlisthead #trview'),r=document.querySelector('[data-mxrow]');return !!(v&&r&&(v.compareDocumentPosition(r)&Node.DOCUMENT_POSITION_FOLLOWING))})()")
    page.click('.mxlisthead [data-trview="song"]')
    assert page.get_attribute('.mxlisthead [data-trview="song"]', "aria-pressed") == "true"
    page.click('.mxlisthead [data-trview="loop"]')
    assert page.get_attribute('.mxlisthead [data-trview="loop"]', "aria-pressed") == "true"
    # the Mix bus: the last row, before the ＋; FX on / off in its header, its settings in a line
    assert page.evaluate("(()=>{const R=[...document.querySelectorAll('#list .trk')];return R[R.length-1].classList.contains('mxbus')&&!R[R.length-1].dataset.mxrow})()")
    assert page.evaluate("!!(document.querySelector('.mxbus').compareDocumentPosition(document.querySelector('.mxadd'))&Node.DOCUMENT_POSITION_FOLLOWING)")
    assert page.locator(".mxbus .trh #mxfx").count() == 1 and page.inner_text(".mxbus #mxfx") == "FX on"
    line = page.inner_text(".mxbus .mxbussum")
    assert all(w in line for w in ("Glue", "Master", "Reverb", "Modulate off")), line
    page.click(".mxbus #mxfx")
    page.wait_for_function("CRATE.MX.fx===false")
    assert page.inner_text(".mxbus #mxfx") == "FX off"
    page.click(".mxbus #mxfx")
    page.wait_for_function("CRATE.MX.fx!==false")


def test_the_mix_bus_dock_sets_glue_master_reverb_and_modulate(site, page):
    """▸ FX on the Mix bus opens a dock of a track's kind of cards: Glue and Master (on / off, their reduction), the Reverb
    every track's send feeds (type and decay) and Spatial FX (Modulate and its controls). Each still takes effect."""
    _mixer(site, page)
    assert page.locator("#mxbusdock").count() == 0                                   # shut at first
    _bus(page)
    assert page.eval_on_selector_all("#mxbusdock .trcards>.trdev", "D=>D.map(d=>d.dataset.dev)") == ["glue", "master", "reverb", "modulate"]
    assert page.get_attribute("#mxbusfx", "aria-expanded") == "true"
    page.click("#mxglue")
    page.wait_for_function("CRATE.MX.glue.on===false&&CRATE.MX.bus.g.on===false")
    assert page.get_attribute("#mxglue", "aria-pressed") == "false"
    page.click("#mxglue")
    page.wait_for_function("CRATE.MX.glue.on===true&&CRATE.MX.bus.g.on===true")
    page.click("#mxmaster")
    page.wait_for_function("CRATE.MX.mast.on===false")
    assert page.evaluate("JSON.parse(localStorage.getItem('dcStems')).master.on") is False
    page.click("#mxmaster")
    page.wait_for_function("CRATE.MX.mast.on===true")
    page.select_option("#mxrvtype", "hall")
    page.wait_for_function("CRATE.MX.reverb.type==='hall'&&CRATE.MX.bus.rev.type==='hall'", timeout=5000)
    _set(page, "#mxrvdecay", 3, ("input", "change"))
    page.wait_for_function("Math.abs(CRATE.MX.reverb.decay-3)<1e-9", timeout=5000)
    assert page.inner_text("#mxbusdock [data-dev=reverb] output") == "3.0 s"
    page.click("#bron")
    page.wait_for_function("CRATE.MX.breath.on===true")
    assert page.locator("#mxbusdock #brdepth").count() == 1 and page.locator("#mxbusdock #brpace").count() == 1
    # shut, its line says how it is set
    page.click("#mxbusfx")
    assert page.locator("#mxbusdock").count() == 0
    line = page.inner_text(".mxbus .mxbussum")
    assert "Reverb hall 3.0 s" in line and "Modulate on" in line, line
    page.evaluate("CRATE.mxPlay(false)")


def test_the_mix_name_menu_saves_renames_opens_and_deletes(site, page):
    """The mix's name in the bar is a menu: Save ⌘S, Rename…, Open… ⌘O, New, Revert to saved, Clear all slots, Delete. A dot
    on the name while there are unsaved changes."""
    _mixer(site, page)
    assert not page.is_visible(".mxfilemenu")
    page.click("#mxfile")
    assert page.eval_on_selector_all(".mxfilemenu button", "B=>B.map(b=>b.id)") == ["mxsave", "mxrename", "mxload", "mxnew", "mxrevert", "mxclear", "mxdelsaved"]
    assert page.is_disabled("#mxrevert") and page.is_disabled("#mxdelsaved")         # nothing saved is open
    page.keyboard.press("Escape")
    assert not page.is_visible(".mxfilemenu")
    # Rename…: in place; Esc leaves it, Enter keeps it
    _menu(page, "mxrename")
    page.fill("#mxname", "not this"); page.press("#mxname", "Escape")
    assert page.evaluate("CRATE.MX.name") == "" and page.locator("#mxname").count() == 0
    _name(page, "menu mix")
    assert page.evaluate("CRATE.MX.name") == "menu mix" and "menu mix" in page.inner_text("#mxfile")
    assert page.is_visible(".mxfiledot")                                             # unsaved
    _menu(page, "mxsave")
    page.wait_for_function("CRATE.MX.savedSig===CRATE.mxSig()&&(CRATE.MX.saved||[]).some(m=>m.name==='menu mix')", timeout=20000)
    assert not page.is_visible(".mxfiledot") and not page.is_visible(".mxfilemenu")
    # ⌘S saves; Revert to saved drops a change
    db = page.evaluate("CRATE.MX.slots.bass.db||0")
    _set(page, '[data-mxdb="bass"]', -13)
    page.wait_for_function("document.querySelector('.mxfiledot')&&!document.querySelector('.mxfiledot').hidden")
    _menu(page, "mxrevert")
    page.wait_for_function(f"(CRATE.MX.slots.bass.db||0)==={db}&&CRATE.MX.slots.bass.buf", timeout=120000)
    _set(page, '[data-mxdb="bass"]', -12)
    page.locator("#mxfile").focus(); page.keyboard.press("Meta+s")
    page.wait_for_function("CRATE.MX.savedSig===CRATE.mxSig()", timeout=20000)
    # ⌘O and Open…: the opener under the name
    page.keyboard.press("Meta+o")
    page.wait_for_selector("#mxoq:focus")
    page.keyboard.press("Escape"); page.keyboard.press("Escape")
    page.wait_for_selector("#mxopen", state="detached")
    # Delete asks “sure?” in place, the menu staying open
    _menu(page, "mxdelsaved")
    assert page.inner_text("#mxdelsaved") == "sure?" and page.is_visible("#mxdelsaved")
    _menu(page, "mxdelsaved")
    page.wait_for_function("!(CRATE.MX.saved||[]).some(m=>m.name==='menu mix')", timeout=20000)
    assert not page.is_visible(".mxfilemenu")
    # Clear all slots (no snapshots: at once)
    _menu(page, "mxclear")
    page.wait_for_function("Object.keys(CRATE.MX.slots).length===0")
    page.evaluate("CRATE.mxPlay(false)")


def test_ableton_export_opens_a_modal_with_its_options(site, page):
    """⇩ Ableton… opens the export's options in a modal, each with its ?; rows that don't apply are hidden; the choices are
    remembered on the mix and sent with the save."""
    _mixer(site, page)
    sent = []
    page.route("**/api/stems/exportas", lambda route: route.fulfill(status=200, body=json.dumps(dict(to="/tmp/x.als"))))
    def _grab(route):
        sent.append(json.loads(route.request.post_data))
        route.fulfill(status=200, body=json.dumps(dict(als="x.als", tracks=4, clips=4, sections=1, bars=16, layout="arrangement")))
    page.route("**/api/stems/export", _grab)
    _exopen(page)
    assert page.locator('#mxexmodal [data-help="layout"]').count() == 1 and page.locator('#mxexmodal [data-help="fx"]').count() == 1
    assert not page.is_visible("#mxexpr") and page.locator("#mxexrk").count() == 0   # no pitch areas, no racks
    assert page.input_value("#mxexlay") == "session" and not page.is_visible("#mxexbars")
    page.select_option("#mxexlay", "arrangement")
    page.wait_for_selector("#mxexbars", state="visible")
    page.select_option("#mxexbars", "16")
    page.select_option("#mxexfx", "dry")
    page.click("#mxexgo")
    page.wait_for_function("document.getElementById('modal').hidden&&document.getElementById('toast').textContent.includes('Live set')", timeout=10000)
    assert sent and sent[0]["layout"] == "arrangement" and sent[0]["bars"] == 16 and sent[0]["effects"] == "dry"
    _exopen(page)                                                                   # remembered
    assert page.input_value("#mxexlay") == "arrangement" and page.input_value("#mxexbars") == "16" and page.input_value("#mxexfx") == "dry"
    page.click("#mxexmodal [data-close]")
    page.evaluate("CRATE.mxPlay(false)")


def test_a_stem_part_becomes_a_one_shot(site, page):
    """⋯ → Play it as a one-shot: the same audio, now placed on steps of a cycle (once, then a rest), with the track's
    mix settings; ↶ brings the loop back."""
    _mixer(site, page)
    was = page.evaluate("(p=>({track:p.track,bar0:p.bar0,n:p.n,dur:p.buf.duration,db:p.db,artist:p.artist}))(CRATE.MX.slots.vocals)")
    page.click('[data-mxrow="vocals"] [data-trmore]'); page.click('[data-mxrow="vocals"] .trmenu [data-mxshot]')
    page.wait_for_function("CRATE.MX.roles.vocals==='oneshot'&&CRATE.MX.slots.vocals.buf&&!CRATE.MX.slots.vocals._loading", timeout=120000)
    p = page.evaluate("(p=>({sample:p.sample,n:p.n,steps:p.steps,dur:p.buf.duration,db:p.db,artist:p.artist}))(CRATE.MX.slots.vocals)")
    assert p["sample"].startswith(f"stem:{was['track']}:vocals:{was['bar0']}:{was['n']}:")
    assert abs(p["dur"] - was["dur"]) < 0.01 and p["steps"] == [0] and p["n"] == min(8, 2 * was["n"])
    assert p["db"] == was["db"] and p["artist"] == was["artist"]
    assert page.locator('[data-mxrow="vocals"] .mxsteps .mxst.on').count() == 1          # its step grid, one hit
    assert page.evaluate("JSON.parse(localStorage.getItem('dcStems')).slots.vocals.sample") == p["sample"]
    # the tempo changes: it is rendered again at the new tempo (it is a part, not a fixed sample)
    page.fill("#mxbpm", "110"); page.dispatch_event("#mxbpm", "change")
    page.wait_for_function(f"Math.abs(CRATE.MX.slots.vocals.buf.duration-{was['dur'] * 100 / 110})<0.02", timeout=120000)
    page.click('[data-mxhist="vocals:-1"]')
    page.wait_for_function(f"CRATE.MX.roles.vocals==='vocals'&&CRATE.MX.slots.vocals.track==={was['track']}&&CRATE.MX.slots.vocals.buf", timeout=120000)


def test_one_shot_plays_backwards_and_in_part(site, page):
    """◀ reverse plays the piece backwards; ⇧-click on a hit makes it play the first half, a quarter, then all again."""
    _mixer(site, page)
    sid = _one_shot(page)
    page.wait_for_function(f"!!CRATE.MX.slots['{sid}'].buf")
    step = page.evaluate(f"CRATE.MX.slots['{sid}'].steps[0]")
    sel = f'[data-mxstep="{sid}:{step}"]'
    page.click(sel, modifiers=["Shift"])
    assert page.evaluate(f"CRATE.MX.slots['{sid}'].gate[{step}]") == 0.5 and "g2" in page.get_attribute(sel, "class")
    page.click(sel, modifiers=["Shift"])
    assert page.evaluate(f"CRATE.MX.slots['{sid}'].gate[{step}]") == 0.25 and "g4" in page.get_attribute(sel, "class")
    assert page.evaluate("JSON.parse(localStorage.getItem('dcStems')).slots['%s'].gate['%s']" % (sid, step)) == 0.25
    page.click(sel, modifiers=["Shift"])
    assert page.evaluate(f"Object.keys(CRATE.MX.slots['{sid}'].gate).length") == 0 and page.evaluate(f"CRATE.MX.slots['{sid}'].steps.length") >= 1
    page.click(f'[data-tredit="{sid}:shape"]')
    page.click(f'[data-mxback="{sid}"]')
    assert page.evaluate(f"CRATE.MX.slots['{sid}'].back") is True and "dirty" in page.get_attribute("#mxsave", "class")
    assert page.evaluate("JSON.parse(localStorage.getItem('dcStems')).slots['%s'].back" % sid) is True
    # what a reversed hit plays is the very piece the forward hit plays, sample for sample, backwards (trimmed too)
    worst = page.evaluate("""id => { const p = CRATE.MX.slots[id], out = [];
      for (const trim of [null, [0.2, 0.6]]) { p.trim = trim; const seg = back => { p.back = back; const q = CRATE.osPlay(p), sr = q.buf.sampleRate;
          return q.buf.getChannelData(0).slice(Math.round(q.from * sr), Math.round((q.from + q.len) * sr)); };
        const f = seg(false), r = seg(true); let d = Math.abs(f.length - r.length) > 1 ? 9 : 0;
        for (let i = 0; i < Math.min(f.length, r.length) - 2; i++) d = Math.max(d, Math.abs(f[i] - r[r.length - 1 - i]));
        out.push(d, f.length > 1000 ? 0 : 9); }
      p.trim = null; return Math.max(...out); }""", sid)
    assert worst < 0.02
    # a piece that ends at the sample's end: its reversed start is never a hair below 0 (rounding; starting there throws,
    # which silenced every one-shot track)
    low = page.evaluate("""id => { const p = CRATE.MX.slots[id]; p.back = true; let m = 0;
      for (let i = 1; i < 400; i++) { p.trim = [i / 401, 1]; m = Math.min(m, CRATE.osPlay(p).from); }
      p.trim = null; return m; }""", sid)
    assert low == 0


def test_a_part_is_spliced_from_pieces(site, page):
    """⋯ → Splice pieces…: the part as pieces of its song, one after the other. Pieces are whole bars unless you ask
    for halves; ⌥-click on the waveform adds the bar under the pointer; moving the loop makes it one stretch again."""
    _mixer(site, page)
    page.click('#trview [data-trview="song"]')
    _calls(page)
    bar = 240 / 100
    page.click('[data-mxrow="vocals"] [data-trmore]'); page.click('[data-mxrow="vocals"] .trmenu [data-mxsplice]')
    page.wait_for_selector('[data-mxsplicebox="vocals"]')
    p0 = page.evaluate("(p=>({bar0:p.bar0,n:p.n}))(CRATE.MX.slots.vocals)")
    assert page.locator('[data-mxsplicebox="vocals"] .mxpc').count() == 1          # it starts as the stretch it was
    page.select_option('[data-mxpcl="vocals:0"]', "1")
    page.wait_for_function(f"(p=>p.cut&&p.cut.length===1&&p.buf&&!p._loading&&Math.abs(p.buf.duration-{bar})<0.02)(CRATE.MX.slots.vocals)", timeout=120000)
    page.click('[data-mxpcadd="vocals"]')
    page.wait_for_function("CRATE.MX.slots.vocals.cut.length===2")
    page.fill('[data-mxpcb="vocals:1"]', "12.5"); page.dispatch_event('[data-mxpcb="vocals:1"]', "change")   # the middle of bar 12
    page.select_option('[data-mxpcl="vocals:1"]', "0.5")
    page.wait_for_function(f"(p=>p.cut.length===2&&p.cut[1][0]===11.5&&p.cut[1][1]===0.5&&p.buf&&!p._loading&&Math.abs(p.buf.duration-{1.5 * bar})<0.02)(CRATE.MX.slots.vocals)", timeout=120000)
    sent = page.evaluate("__calls.filter(c=>c[0]==='api/stems/render'&&c[1].stem==='vocals'&&c[1].cut).pop()[1].cut")
    assert sent == [[p0["bar0"], 1], [11.5, 0.5]]
    assert "2 pieces" in page.inner_text('[data-mxrow="vocals"] .trbars') and "drift" in page.inner_text('[data-mxsplicebox="vocals"]')
    assert page.evaluate("JSON.parse(localStorage.getItem('dcStems')).slots.vocals.cut") == sent
    # what plays, left to right: a block per piece, as wide as its share, named by its bar; the play line runs along it
    blocks = page.evaluate("[...document.querySelectorAll('.mxpcstrip>span')].map(e=>[e.innerText.trim(),Math.round(parseFloat(e.style.width))])")
    assert blocks == [[f"1 bar {p0['bar0'] + 1}", 67], ["2 bar 12.5 · ½ bar", 33]]
    assert page.evaluate("(()=>{const c=document.querySelector('.mxpcstrip canvas');return c.width>100&&c.getContext('2d').getImageData(0,0,c.width,c.height).data.some((v,i)=>i%4===0&&v>150)})()")
    # in the song above, the play line goes through the pieces in turn: it is inside one of them, never between
    inside = page.evaluate("""()=>{const p=CRATE.MX.slots.vocals,s=CRATE.TR.song(p.track,'vocals'),l=parseFloat(document.querySelector('[data-mxwave="vocals"] i').style.left)/100,
      t=p._v[0]+l*(p._v[1]-p._v[0]),bt=x=>{const i=Math.floor(x);return s.bars[i]+(x-i)*(s.bars[i+1]-s.bars[i])};
      return p.cut.some(c=>t>=bt(c[0])-0.05&&t<=bt(c[0]+c[1])+0.05)}""")
    assert inside
    # a crossfade at the joins: asked of the server, kept with the part; the length stays
    page.evaluate("(()=>{const e=document.querySelector('[data-mxpcxf=\"vocals\"]');e.value=60;e.dispatchEvent(new Event('input',{bubbles:true}));e.dispatchEvent(new Event('change',{bubbles:true}))})()")
    page.wait_for_function(f"(p=>p.xf===60&&p.buf&&!p._loading&&p._key.endsWith('~60')&&Math.abs(p.buf.duration-{1.5 * bar})<0.02)(CRATE.MX.slots.vocals)", timeout=120000)
    assert page.evaluate("__calls.filter(c=>c[0]==='api/stems/render'&&c[1].stem==='vocals'&&c[1].cut).pop()[1].xf") == 60
    # drawn on the strip as Live draws one: right after each join, the shared span with the two levels' curves
    white = """(()=>{const c=document.querySelector('.mxpcstrip canvas'),W=c.width,H=c.height,d=c.getContext('2d').getImageData(0,0,W,H).data,
      x0=Math.round(W*2/3)+2,x1=x0+Math.max(3,Math.round(W*0.02));let n=0;for(let x=x0;x<x1;x++)for(let y=18;y<H;y++){const i=(y*W+x)*4;if(d[i]>235&&d[i+1]>235&&d[i+2]>235)n++}return n})()"""
    lit = page.evaluate(white)
    page.evaluate("(()=>{const e=document.querySelector('[data-mxpcxf=\"vocals\"]');e.value=0;e.dispatchEvent(new Event('input',{bubbles:true}))})()")
    assert page.evaluate(white) + 5 < lit                                            # (dragging the slider redraws it at once)
    page.evaluate("(()=>{const e=document.querySelector('[data-mxpcxf=\"vocals\"]');e.value=60;e.dispatchEvent(new Event('input',{bubbles:true}))})()")
    assert page.get_attribute('[data-mxpcb="vocals:0"]', "step") == "0.5"          # the arrows step by half a bar
    # ⌥-click on the waveform: the bar under the pointer becomes the next piece
    box = page.locator('[data-mxwave="vocals"]').bounding_box()
    page.mouse.move(box["x"] + box["width"] * 0.5, box["y"] + box["height"] / 2)
    page.keyboard.down("Alt"); page.mouse.down(); page.mouse.up(); page.keyboard.up("Alt")
    page.wait_for_function(f"(p=>p.cut.length===3&&p.cut[2][1]===1&&Number.isInteger(p.cut[2][0])&&p.buf&&!p._loading&&Math.abs(p.buf.duration-{2.5 * bar})<0.02)(CRATE.MX.slots.vocals)", timeout=120000)
    # a piece played backwards
    page.click('[data-mxpcrev="vocals:2"]')
    page.wait_for_function("(p=>p.cut[2][2]===1&&p.buf&&!p._loading&&p._key.includes('r~60'))(CRATE.MX.slots.vocals)", timeout=120000)
    assert page.evaluate("__calls.filter(c=>c[0]==='api/stems/render'&&c[1].stem==='vocals'&&c[1].cut).pop()[1].cut[2][2]") == 1
    assert "backwards" in page.inner_text(".mxpcstrip")
    # a piece earlier, a piece out
    third = page.evaluate("CRATE.MX.slots.vocals.cut[2][0]")
    page.click('[data-mxpcup="vocals:2"]')
    page.wait_for_function(f"CRATE.MX.slots.vocals.cut[1][0]==={third}")
    page.click('[data-mxpcx="vocals:2"]')
    page.wait_for_function(f"(p=>p.cut.length===2&&p.buf&&!p._loading&&Math.abs(p.buf.duration-{2 * bar})<0.02)(CRATE.MX.slots.vocals)", timeout=120000)
    # ↶ steps back through it; "one stretch again" drops the splice
    page.click('[data-mxpcoff="vocals"]')
    page.wait_for_function(f"(p=>!p.cut&&p.buf&&!p._loading&&Math.abs(p.buf.duration-{2 * bar})<0.02)(CRATE.MX.slots.vocals)", timeout=120000)
    assert "piece" not in page.inner_text('[data-mxrow="vocals"] .trbars')


def test_pieces_stretch_repeat_rest_and_are_dragged(site, page):
    """A piece can take twice (or half) as long, play several times over, or be a rest; pieces are dragged into another
    order, and so are the tracks."""
    _mixer(site, page)
    _calls(page)
    bar = 240 / 100
    ready = lambda cond: page.wait_for_function(f"(p=>{cond}&&p.buf&&!p._loading)(CRATE.MX.slots.vocals)", timeout=120000)
    page.click('[data-mxrow="vocals"] [data-trmore]'); page.click('[data-mxrow="vocals"] .trmenu [data-mxsplice]')
    b0 = page.evaluate("CRATE.MX.slots.vocals.bar0")
    page.select_option('[data-mxpcl="vocals:0"]', "1"); ready("p.cut&&p.cut.length===1")
    page.select_option('[data-mxpcs="vocals:0"]', "2")                                   # twice as long
    ready(f"p.cut[0][3]===2&&Math.abs(p.buf.duration-{2 * bar})<0.03")
    page.select_option('[data-mxpcn="vocals:0"]', "3")                                   # three times over
    ready(f"p.cut[0][4]===3&&Math.abs(p.buf.duration-{6 * bar})<0.05")
    page.click('[data-mxpcrest="vocals"]')                                               # then a bar of nothing
    ready(f"p.cut.length===2&&p.cut[1][0]===null&&Math.abs(p.buf.duration-{7 * bar})<0.05")
    assert page.evaluate("__calls.filter(c=>c[0]==='api/stems/render'&&c[1].stem==='vocals'&&c[1].cut).pop()[1].cut") == [[b0, 1, 0, 2, 3], [None, 1]]
    labels = page.evaluate("[...document.querySelectorAll('.mxpcstrip>span')].map(e=>e.innerText.trim())")
    assert labels == [f"1 bar {b0 + 1} · 2× long ×3", "2 rest · 1 bar"]
    # how long it is in all, said against the other tracks (4-bar loops here: 7 bars doesn't line up), with a bar ruler
    said = page.inner_text('[data-mxpclen="vocals"]')
    assert said.startswith("7 bars") and "does not line up" in said and "(4 bars)" in said
    assert page.locator(".mxpcruler>span").count() == 7
    assert "7 bars" in page.inner_text('[data-mxrow="vocals"] .trbars')
    assert page.evaluate("CRATE.MX.slots.vocals.buf.getChannelData(0).slice(-20000,-2000).every(v=>Math.abs(v)<1e-4)")   # the rest is silent
    # drag the rest in front of the piece
    page.drag_and_drop('.mxpcstrip>span:nth-of-type(2)', '.mxpcstrip>span:nth-of-type(1)')
    ready("p.cut[0][0]===null&&p.cut.length===2")
    assert page.evaluate("JSON.parse(localStorage.getItem('dcStems')).slots.vocals.cut") == [[None, 1], [b0, 1, 0, 2, 3]]
    # tracks: drag one by its name onto another, and it takes that place
    order = page.evaluate("CRATE.MX.order")
    page.drag_and_drop('[data-mxrow="bass"] .trname', '[data-mxrow="drums"]', target_position={"x": 300, "y": 4})
    new = page.evaluate("CRATE.MX.order")
    assert new.index("bass") < new.index("drums") and sorted(new) == sorted(order)
    assert page.evaluate("[...document.querySelectorAll('[data-mxrow]')].map(r=>r.dataset.mxrow)")[:len(new)] == new
    assert page.evaluate("JSON.parse(localStorage.getItem('dcStems')).order") == new


def test_a_snapshot_keeps_the_work_done_on_it(site, page):
    """Work on B, go to A, come back: B has what you did (it used to be dropped unless ↻ was clicked first). Clicking
    the snapshot you are on drops the changes instead; a save keeps them too; and the place survives a reload."""
    _strip(site, page)
    assert page.evaluate("CRATE.MX.snapSel") == 1                                    # on B
    setdb = lambda v: page.evaluate(f"(()=>{{const e=document.querySelector('[data-mxdb=\"bass\"]');e.value={v};e.dispatchEvent(new Event('input',{{bubbles:true}}));e.dispatchEvent(new Event('change',{{bubbles:true}}))}})()")
    setdb(-9)
    _roll(page, "vocals", 903)
    assert page.evaluate("CRATE.MX.snaps[1].slots.bass.db") != -9                    # not yet: only when you move on
    page.click('[data-sn="0"]')
    page.wait_for_function("CRATE.MX.snapSel===0&&CRATE.MX.slots.drums.track===901&&CRATE.MX.slots.drums.buf", timeout=120000)
    assert page.evaluate("[CRATE.MX.snaps[1].slots.bass.db,CRATE.MX.snaps[1].slots.vocals.track]") == [-9, 903]
    assert "kept in snapshot B" in page.inner_text("#toast") and page.locator("#snundo").count() == 0
    page.click('[data-sn="1"]')
    page.wait_for_function("CRATE.MX.snapSel===1&&CRATE.MX.slots.vocals.track===903&&CRATE.MX.slots.vocals.buf&&CRATE.MX.slots.bass.db===-9", timeout=120000)
    # a save keeps the work in the snapshot you are on as well
    setdb(-4)
    _name(page,"kept"); _menu(page, "mxsave")
    page.wait_for_function("!CRATE.MX._saving&&CRATE.MX.savedSig===CRATE.mxSig()", timeout=20000)
    assert page.evaluate("CRATE.MX.snaps[1].slots.bass.db") == -4
    # after a reload you are still on B, so what you do next is kept in it too
    setdb(-6)
    page.reload(); page.click("#tabM"); page.wait_for_selector("#snbar"); _loaded(page)
    assert page.evaluate("[CRATE.MX.snapSel,CRATE.MX.slots.bass.db,CRATE.MX.snaps[1].slots.bass.db]") == [1, -6, -4]
    # clicking the snapshot you are on drops the changes
    page.click('[data-sn="1"]')
    page.wait_for_function("CRATE.MX.slots.bass.db===-4&&CRATE.MX.slots.bass.buf", timeout=120000)
    assert page.evaluate("CRATE.MX.snaps[1].slots.bass.db") == -4
    # ⌘Z keeps you on the snapshot (it used to leave you on none, so later work was kept nowhere)
    setdb(-7); page.wait_for_timeout(700); setdb(-8)
    page.locator("#mxfile").focus(); page.keyboard.press("Meta+z")
    page.wait_for_function("CRATE.MX.slots.bass.db===-7&&CRATE.MX.snapSel===1", timeout=30000)
    # work that is on no snapshot isn't lost by going to one: it waits under "not in a snapshot"
    page.evaluate("CRATE.MX.snapSel=null")
    setdb(-11)
    page.click('[data-sn="0"]')
    page.wait_for_function("CRATE.MX.snapSel===0&&CRATE.MX.slots.drums.track===901&&CRATE.MX.slots.drums.buf", timeout=120000)
    page.wait_for_selector("#snloose")
    page.reload(); page.click("#tabM"); page.wait_for_selector("#snloose"); _loaded(page)   # it survives a reload
    page.click("#snloose")
    page.wait_for_function("CRATE.MX.snapSel===null&&CRATE.MX.slots.bass.db===-11&&CRATE.MX.slots.bass.buf&&!document.querySelector('#snloose')", timeout=120000)
    # a saved mashup opens on the snapshot its mixer is: work done next is kept there
    page.click('[data-sn="1"]')
    page.wait_for_function("CRATE.MX.snapSel===1&&CRATE.MX.slots.bass.buf&&!CRATE.MX.slots.bass._loading", timeout=120000)
    _name(page,"kept"); _menu(page, "mxsave")
    page.wait_for_function("!CRATE.MX._saving&&CRATE.MX.savedSig===CRATE.mxSig()", timeout=20000)
    page.evaluate("CRATE.MX.snapSel=null")
    _open_saved(page, "kept")
    page.wait_for_function("CRATE.MX.snapSel===1&&CRATE.MX.slots.bass.buf", timeout=120000)
    page.evaluate("CRATE.mxPlay(false);localStorage.removeItem('dcStems')")


def test_saved_mix_opener_groups_versions_and_searches(site, page):
    """Saved mixes open from a panel under the mix's name (its menu's Open…). Versions of a mix ("name (dub)", "name 2") make one row that
    opens to them, saves without a name one dimmed row, newest edit first, each with its tracks and when it was
    saved. Typing searches across them; the arrows and Enter open one; Esc closes."""
    r = subprocess.run([sys.executable, "-c", STEM_SONGS], env=site["env"], capture_output=True, text=True)
    assert "STEMS OK" in r.stdout, r.stderr[-2000:]
    def put(name, slots=None, snaps=None):
        mix = dict(v=5, bpm=100, key="", order=list(slots or {}), roles={}, slots=slots or {}, snaps=snaps or [])
        body = json.dumps(dict(name=name, mix=mix, expected="", state={})).encode()
        urllib.request.urlopen(urllib.request.Request(site["base"] + "api/stems/save", data=body, method="POST"))
    for name in ["opener alpha", "opener alpha (dub)", "opener beta 2", "Mix 1/2/2026, 3:04:05 PM", "opener beta 3",
                 "opener alpha (long)"]:
        put(name)
    put("opener gamma", slots={"a": {"stem": "bass"}, "b": {"stem": "drums"}}, snaps=[{}])   # (listed, not opened)
    page.click("#tabM")
    page.wait_for_function("(CRATE.MX.saved||[]).length")
    _loaded(page)
    _menu(page, "mxload")
    page.wait_for_selector("#mxoq:focus")
    page.wait_for_function("document.querySelectorAll('#mxopen .mxorow').length>=4")
    keys = lambda: page.eval_on_selector_all("#mxopen .mxorow", "R=>R.map(r=>r.dataset.mxofam?'+'+r.dataset.mxofam:r.dataset.mxo)")
    assert keys()[:4] == ["opener gamma", "+opener alpha", "+opener beta", "+ unnamed"]   # newest edit first
    assert "dim" in page.get_attribute('#mxopen .mxorow.fam:nth-child(4)', "class")
    gamma = page.inner_text('#mxopen [data-mxo="opener gamma"]')
    assert "2 tracks · 1 snapshot" in gamma and ("just now" in gamma or "min ago" in gamma)
    assert "3" in page.inner_text('#mxopen [data-mxofam="opener alpha"] .mxocount')
    # a family opens to its versions, newest first
    page.click('#mxopen [data-mxofam="opener alpha"]')
    assert keys()[1:5] == ["+opener alpha", "opener alpha (long)", "opener alpha (dub)", "opener alpha"]
    page.click('#mxopen [data-mxofam="opener alpha"]')
    assert "opener alpha (dub)" not in keys()
    # a search lists every match, flat
    page.fill("#mxoq", "dub")
    assert keys() == ["opener alpha (dub)"]
    page.fill("#mxoq", "opener")
    assert len(keys()) == 6 and not any(k.startswith("+") for k in keys())
    # the keys: ↓ and Enter open one; it's then the button's name and marked in the panel
    page.fill("#mxoq", "opener beta")
    assert keys() == ["opener beta 3", "opener beta 2"]
    page.keyboard.press("ArrowDown")
    assert "act" in page.get_attribute('#mxopen [data-mxo="opener beta 2"]', "class")
    page.keyboard.press("Enter")
    page.wait_for_function("CRATE.MX.name==='opener beta 2'&&CRATE.MX.opened==='opener beta 2'&&!document.querySelector('#mxopen')", timeout=20000)
    assert "opener beta 2" in page.inner_text("#mxfile")
    _menu(page, "mxload")
    page.wait_for_selector("#mxoq:focus")
    assert "cur" in page.get_attribute('#mxopen [data-mxo="opener beta 2"]', "class")   # (its family starts open)
    assert "cur" in page.get_attribute('#mxopen [data-mxofam="opener beta"]', "class")
    # → and ← open and close a family; Esc clears the search, then closes
    page.keyboard.press("ArrowDown")
    page.keyboard.press("ArrowRight")
    assert "opener alpha (dub)" in keys()
    page.keyboard.press("ArrowLeft")
    assert "opener alpha (dub)" not in keys()
    page.fill("#mxoq", "zzz")
    assert page.inner_text("#mxopen .mxoempty") == "No saved mix matches."
    page.keyboard.press("Escape")
    assert page.input_value("#mxoq") == "" and len(keys()) >= 4
    page.keyboard.press("Escape")
    page.wait_for_selector("#mxopen", state="detached")
    assert page.evaluate("document.activeElement.id") == "mxfile"
    # a click elsewhere closes it; the mouse opens a version
    _menu(page, "mxload")
    page.wait_for_selector("#mxopen")
    page.click("#mxbpm")
    page.wait_for_selector("#mxopen", state="detached")
    _menu(page, "mxload")
    page.click('#mxopen [data-mxofam="opener alpha"]')
    page.click('#mxopen [data-mxo="opener alpha (dub)"]')
    page.wait_for_function("CRATE.MX.name==='opener alpha (dub)'&&!document.querySelector('#mxopen')", timeout=20000)
    page.evaluate("CRATE.mxPlay(false)")


def test_tracks_are_rated_where_they_play(site, page):
    """Every track has a heart (a favorite: kept in Layers and liked) and a thumb (a dislike). On a stem track they teach
    Mashup's recommendations for that part; on a one-shot they are the library's favorite and not-for-me."""
    _mixer(site, page)
    sent = []
    # (watched, not intercepted: the page reloads your ratings from the server now and then, and must find them there)
    page.on("request", lambda r: sent.append(json.loads(r.post_data)) if r.url.endswith("/api/stems/event") else None)
    if page.evaluate("CRATE.MX.slots.bass.rated===1||document.querySelector('[data-mxfav=\"bass\"]').classList.contains('on')"):
        page.click('[data-mxfav="bass"]')                                      # (another test may have kept it already)
        page.wait_for_function("!document.querySelector('[data-mxfav=\"bass\"]').classList.contains('on')")
    page.click('[data-mxfav="bass"]')
    page.wait_for_function("CRATE.MX.slots.bass.rated===1&&document.querySelector('[data-mxfav=\"bass\"]').classList.contains('on')")
    assert any(e.get("kind") == "like" and e.get("stem") == "bass" for e in sent)
    page.click('[data-mxnope="bass"]')                                         # a dislike takes the favorite back
    page.wait_for_function("CRATE.MX.slots.bass.rated===-1&&!document.querySelector('[data-mxfav=\"bass\"]').classList.contains('on')")
    assert any(e.get("kind") == "dislike" and e.get("stem") == "bass" for e in sent)
    page.click('[data-mxnope="bass"]')
    page.wait_for_function("CRATE.MX.slots.bass.rated===0&&!document.querySelector('[data-mxnope=\"bass\"]').classList.contains('on')")
    sid = _one_shot(page)
    path = page.evaluate(f"CRATE.MX.slots['{sid}'].sample")
    pj = json.dumps(path)
    page.click(f'[data-mxfav="{sid}"]')
    page.wait_for_function(f"FAV.has({pj})&&document.querySelector('[data-mxfav=\"{sid}\"]').classList.contains('on')", timeout=10000)
    page.click(f'[data-mxfav="{sid}"]')
    page.wait_for_function(f"!FAV.has({pj})&&!document.querySelector('[data-mxfav=\"{sid}\"]').classList.contains('on')", timeout=10000)
    was = page.evaluate(f"TASTE.disliked.has({pj})")
    page.click(f'[data-mxnope="{sid}"]')
    page.wait_for_function(f"TASTE.disliked.has({pj})==={'false' if was else 'true'}", timeout=10000)
    page.click(f'[data-mxnope="{sid}"]')
    page.wait_for_function(f"TASTE.disliked.has({pj})==={'true' if was else 'false'}", timeout=10000)
    assert page.evaluate("document.documentElement.scrollWidth<=document.documentElement.clientWidth")   # nothing pushed off the side


def test_favorites_only_dice(site, page):
    """♥ next to 🎲 all: every die deals from your favorites alone (their songs, for a stem track), remembered in this
    browser; when no favorite fits, a toast says so and the track keeps its part."""
    _mixer(site, page)
    sent = []
    page.on("request", lambda r: sent.append(json.loads(r.post_data)) if r.url.endswith("/api/stems/pick") else None)
    assert not page.evaluate("document.getElementById('mxfavonly').classList.contains('on')")
    # a song other than the Other track's kept in Layers: a favorite song for sure (another test may have kept others)
    sid = page.evaluate("['bass','vocals','drums'].find(s=>CRATE.MX.slots[s].track!==CRATE.MX.slots.other.track)")
    kept = page.evaluate(f"document.querySelector('[data-mxfav=\"{sid}\"]').classList.contains('on')")
    if not kept:
        page.click(f'[data-mxfav="{sid}"]')
        page.wait_for_function(f"document.querySelector('[data-mxfav=\"{sid}\"]').classList.contains('on')")
    r = subprocess.run([sys.executable, "-c", "from digitalcrate import stems; print(sorted(stems.fav_songs()))"],
                       env=site["env"], capture_output=True, text=True)
    favs = set(json.loads(r.stdout.strip().splitlines()[-1])) & {901, 902, 903}
    assert page.evaluate(f"CRATE.MX.slots['{sid}'].track") in favs
    page.click("#mxfavonly")
    page.wait_for_function("document.getElementById('mxfavonly').classList.contains('on')&&localStorage.getItem('dcMxFavOnly')==='1'")
    assert page.get_attribute("#mxfavonly", "aria-pressed") == "true"
    since = page.evaluate("CRATE.MX.slots.other.since")
    page.click('[data-mxroll="other"]')                                        # the deal: a favorite song's part
    page.wait_for_function("s=>{const p=CRATE.MX.slots.other;return p&&p.since!==s&&p.buf&&!p._loading}", arg=since, timeout=60000)
    assert page.evaluate("CRATE.MX.slots.other.track") in favs
    assert sent and all(b.get("fav") is True for b in sent if b.get("slot") == "other")
    # nothing among the favorites fits: said so, and the track keeps what it had (never the rest of the library)
    page.route("**/api/stems/pick", lambda route: route.fulfill(status=200, content_type="application/json",
                                                                body=json.dumps(dict(part=None, info=None, favs=2))))
    before = page.evaluate("CRATE.MX.slots.vocals.track")
    page.click('[data-mxroll="vocals"]')
    page.wait_for_function("document.getElementById('toast').textContent.includes('favorites only: nothing from your favorite songs fits')", timeout=10000)
    assert page.evaluate("CRATE.MX.slots.vocals.track") == before
    page.click("#mxall")
    page.wait_for_function("document.getElementById('toast').textContent.includes('no favorite fits')", timeout=30000)
    page.unroute("**/api/stems/pick")
    if not kept:                                                               # (the next tests' Layers as they were)
        _loaded(page)
        page.click(f'[data-mxfav="{sid}"]')
        page.wait_for_function(f"!document.querySelector('[data-mxfav=\"{sid}\"]').classList.contains('on')")
    # remembered on a reload; off again: the dice asks for the whole library
    page.reload()                                                              # (the Mashup tab comes back by itself)
    page.wait_for_selector("#mxfavonly.on", timeout=120000)
    page.click("#mxfavonly")
    page.wait_for_function("!document.getElementById('mxfavonly').classList.contains('on')&&localStorage.getItem('dcMxFavOnly')==='0'")
    assert page.evaluate("CRATE.MX.favOnly") is False


def _layer_rows(page, role=None):
    return page.evaluate("r=>[...document.querySelectorAll('#mxlayers '+(r?`[data-lygrp=\"${r}\"] `:'')+'.lyrow')].map(e=>e.innerText)", role)


def test_favorite_layers_tags_and_put_back(site, page):
    """The heart keeps a track's part in Layers, under its role; it can be tagged there or right away, found by a tag or
    by text, renamed, put back into a mashup (at the mixer's tempo) and unfavorited. Track rows draw their icons."""
    _mixer(site, page)
    page.evaluate("CRATE.api('api/stems/layers',{}).then(r=>Promise.all(r.layers.map(x=>CRATE.api('api/stems/layer_remove',{id:x.id}))))")
    page.reload(); page.click("#tabM"); _loaded(page)
    assert page.evaluate(f"[...document.querySelectorAll('.trh,.trwave,.tractions')].every(e=>!/{EMOJI}/u.test(e.textContent))")
    assert page.locator('[data-mxfav="bass"] svg').count() == 1 and page.locator('[data-mxnope="bass"] svg').count() == 1
    assert page.get_attribute('[data-mxfav="bass"]', "aria-label") == "Favorite" and "dislike" in page.get_attribute('[data-mxnope="bass"]', "title")
    part = page.evaluate("(({track,bar0,n})=>({track,bar0,n}))(CRATE.MX.slots.bass)")
    page.click('[data-mxfav="bass"]')
    page.wait_for_selector("#lypop [data-lypopin]")                             # tag it right away (optional)
    page.fill("#lypop [data-lypopin]", "Warm ")
    page.press("#lypop [data-lypopin]", "Enter")
    page.wait_for_function("CRATE.MX.ly.list&&CRATE.MX.ly.list.some(x=>x.role==='bass'&&x.tags.includes('warm'))")
    page.press("#lypop [data-lypopin]", "Escape")
    assert page.locator("#lypop").count() == 0
    page.click('[data-mxfav="drums"]')
    page.wait_for_function("CRATE.MX.ly.list.length===2")
    page.click("#mxlayersbtn")
    page.wait_for_selector("#mxlayers:not([hidden])")
    assert page.evaluate("[...document.querySelectorAll('#mxlayers h4')].map(e=>e.firstChild.textContent.trim())") == ["Drums", "Bass"]
    assert len(_layer_rows(page, "bass")) == 1 and len(_layer_rows(page, "drums")) == 1
    page.click('#lytagbar [data-lysel="warm"]')                                 # the tag filter
    assert len(_layer_rows(page)) == 1 and len(_layer_rows(page, "bass")) == 1
    page.click('#lytagbar [data-lysel="warm"]')
    assert len(_layer_rows(page)) == 2
    drums_id = page.evaluate("CRATE.MX.ly.list.find(x=>x.role==='drums').id")
    page.click(f'[data-lytags="{drums_id}"]')                                   # tags from the panel, with the ones you have offered
    assert page.evaluate("[...document.querySelectorAll('#lytaglist option')].map(o=>o.value)") == ["warm"]
    page.fill(f'[data-lytagin="{drums_id}"]', "Night Drive, warm")
    page.press(f'[data-lytagin="{drums_id}"]', "Enter")
    page.wait_for_function(f"CRATE.MX.ly.list.find(x=>x.id==={drums_id}).tags.join('|')==='night drive|warm'")
    page.click("[data-lydone]")
    page.click(f'[data-lyren="{drums_id}"]')
    page.fill(f'[data-lyname="{drums_id}"]', "Dusty break")
    page.press(f'[data-lyname="{drums_id}"]', "Enter")
    page.wait_for_function(f"CRATE.MX.ly.list.find(x=>x.id==={drums_id}).name==='Dusty break'")
    page.fill("#lyq", "dusty")
    assert len(_layer_rows(page)) == 1 and "Dusty break" in _layer_rows(page)[0]
    page.fill("#lyq", "")
    # back into the mashup, at another tempo: the bass track has something else by then
    page.fill("#mxbpm", "110"); page.dispatch_event("#mxbpm", "change")
    _roll(page, "bass", 903 if part["track"] != 903 else 902)
    bass_id = page.evaluate("CRATE.MX.ly.list.find(x=>x.role==='bass').id")
    page.click(f'[data-lyput="{bass_id}"]')
    page.wait_for_function(f"(p=>p.track==={part['track']}&&p.bar0==={part['bar0']}&&p.n==={part['n']}&&p.buf&&!p._loading)(CRATE.MX.slots.bass)", timeout=120000)
    assert abs(page.evaluate("CRATE.MX.slots.bass.buf.duration") - part["n"] * 240 / 110) < 0.02
    assert page.locator('[data-mxfav="bass"].on').count() == 1
    n = page.evaluate("CRATE.MX.order.length")
    page.click(f'[data-lynew="{bass_id}"]')                                     # or a new track of its role
    page.wait_for_function(f"CRATE.MX.order.length==={n + 1}&&CRATE.MX.roles[CRATE.MX.order.at(-1)]==='bass'&&CRATE.MX.slots[CRATE.MX.order.at(-1)].track==={part['track']}")
    page.click(f'[data-lyunfav="{bass_id}"]')                                   # unfavorite: out of the panel, the heart off
    page.wait_for_function("!CRATE.MX.ly.list.some(x=>x.role==='bass')&&!document.querySelector('[data-mxfav=\"bass\"]').classList.contains('on')")
    assert len(_layer_rows(page, "bass")) == 0
    # a one-shot and a drum rack go under their own headings
    sid = _one_shot(page)
    page.click(f'[data-mxfav="{sid}"]')
    page.wait_for_function("CRATE.MX.ly.list.some(x=>x.role==='oneshot')")
    rid, row, _ = _rack(page)
    page.click(f'[data-mxfav="{rid}"]')
    page.wait_for_function("CRATE.MX.ly.list.some(x=>x.role==='rack')")
    page.wait_for_selector('#mxlayers [data-lygrp="rack"] .lyrow')
    assert len(_layer_rows(page, "oneshot")) == 1
    page.click("[data-lyx]")                                                    # closed, the rows still fit at 1280
    page.set_viewport_size({"width": 1280, "height": 800})
    assert page.evaluate("document.documentElement.scrollWidth<=innerWidth")
    h = _box(page, f"{row} .trh")
    assert page.evaluate(f"[...document.querySelectorAll('{row} .trh *')].every(e=>e.getBoundingClientRect().right<={h['r']}+1)")
    page.click("#mxlayersbtn")
    assert page.evaluate(f"[...document.querySelectorAll('.trh,.trwave,.tractions')].every(e=>!/{EMOJI}/u.test(e.textContent))")
    page.click(f'[data-mxfav="{sid}"]')                                         # (the sample's star goes with it)
    page.wait_for_function("!CRATE.MX.ly.list.some(x=>x.role==='oneshot')")
    page.evaluate("CRATE.mxPlay(false)")
    page.click("#tabS")                                                         # the drawer is Mashup's
    page.wait_for_selector("#mxlayers", state="hidden")


def _reco_db(site):
    import sqlite3
    con = sqlite3.connect(site["lib"] / "_data" / "samples.sqlite")
    con.row_factory = sqlite3.Row
    return con


def test_a_deal_is_recorded_and_so_is_what_became_of_it(site, page):
    """Every part dealt has its impression (what else was on offer, each one's chance, the context), and the browser
    reports what became of it with the seconds it was heard: here a re-roll, after a few seconds of listening; a muted
    track hears nothing."""
    from digitalcrate.reco import log as L
    _mixer(site, page)
    outs = []
    page.on("request", lambda r: outs.extend(json.loads(r.post_data)["out"]) if r.url.endswith("/api/stems/outcome") else None)
    page.wait_for_function("['drums','bass','vocals','other'].every(s=>CRATE.MX.slots[s].imp)", timeout=20000)
    page.click('[data-mxmute="vocals"]')
    old = page.evaluate("({imp:CRATE.MX.slots.bass.imp,track:CRATE.MX.slots.bass.track,bar0:CRATE.MX.slots.bass.bar0,n:CRATE.MX.slots.bass.n})")
    con = _reco_db(site)
    imp = next(i for i in L.impressions(con) if i["id"] == old["imp"])
    con.close()
    assert imp["surface"] == "mashup.dice" and imp["context"]["via"] == "all" and imp["context"]["slot"] == "bass"
    assert imp["chosen"] == ("part", old["track"], "bass", old["bar0"], old["n"])
    assert imp["context"]["bpm"] == 100 and imp["shown"] and imp["policy"]["model"] == "stems.pick"
    assert sum(s["p"] for s in imp["shown"]) + imp["context"]["rest"]["p"] == pytest.approx(1.0)
    t0 = time.time()
    page.wait_for_timeout(3000)
    page.click('[data-mxroll="bass"]')
    page.wait_for_function(f"CRATE.MX.slots.bass.imp&&CRATE.MX.slots.bass.imp!=={old['imp']}", timeout=60000)
    wall = time.time() - t0
    page.wait_for_function("!CRATE.MX.slots.bass._loading", timeout=60000)
    page.wait_for_timeout(700)                                       # (outcomes go out in batches)
    rep = [o for o in outs if o["action"] == "replaced" and o["slot"] == "bass"]
    assert len(rep) == 1 and rep[0]["imp"] == old["imp"] and rep[0]["by"] == "dice"
    assert 2.0 <= rep[0]["secs"] <= wall + 0.5                       # heard, on the audio clock
    assert page.evaluate("Object.entries(CRATE.MX.dw).filter(([k])=>k.startsWith('vocals|')).every(([k,d])=>d.s<0.5)")
    con = _reco_db(site)
    got = L.outcomes(con, imp=old["imp"])
    new = next(i for i in L.impressions(con) if i["id"] == page.evaluate("CRATE.MX.slots.bass.imp"))
    con.close()
    assert [o["action"] for o in got] == ["replaced"] and got[0]["context"]["secs"] == rep[0]["secs"]
    assert new["surface"] == "mashup.dice" and new["context"]["via"] == "dice"
    # an undo brings the part back: neither part is judged (undone / restored, not replaced)
    outs.clear()
    page.evaluate("CRATE.mxUndo(-1)")
    page.wait_for_function(f"CRATE.MX.slots.bass.imp==={old['imp']}", timeout=60000)
    page.wait_for_timeout(700)
    acts = {(o["action"], o["imp"]) for o in outs if o["slot"] == "bass"}
    assert ("undone", new["id"]) in acts and ("restored", old["imp"]) in acts and not any(a == "replaced" for a, _ in acts)
    page.evaluate("CRATE.mxPlay(false);localStorage.removeItem('dcStems')")


def test_saving_twice_records_one_save_per_part(site, page):
    """A re-save of the same combination is no new yes: one save per part per mix, in the old log and the new."""
    _mixer(site, page)
    page.wait_for_function("['drums','bass','vocals','other'].every(s=>CRATE.MX.slots[s].imp)", timeout=20000)
    con = _reco_db(site)
    count = lambda: con.execute("SELECT COUNT(*) FROM stem_events WHERE kind='save'").fetchone()[0]
    n0 = count()
    name = f"twice {time.time():.0f}"
    _name(page,name)
    for _ in range(2):
        page.evaluate("CRATE.MX.savedSig=null")
        _menu(page, "mxsave")
        page.wait_for_function("!CRATE.MX._saving&&CRATE.MX.savedSig===CRATE.mxSig()", timeout=20000)
        assert count() - n0 == 4
    from digitalcrate.stems import _mix_tag
    rows = con.execute("SELECT imp, item FROM reco_outcomes WHERE action='saved' AND json_extract(context,'$.mix')=?",
                       (_mix_tag(name),)).fetchall()
    con.close()
    imps = page.evaluate("['drums','bass','vocals','other'].map(s=>CRATE.MX.slots[s].imp)")
    assert len(rows) == 4 and sorted(r["imp"] for r in rows) == sorted(imps)
    page.evaluate("CRATE.mxPlay(false);localStorage.removeItem('dcStems')")


def test_a_pad_track_holds_a_library_pad(site, page):
    """A Pad track: the dice deals a library pad that fits, held under the whole cycle (one hit, hold on, long fades);
    its search looks through pads; hold can be switched per track."""
    _mixer(site, page)
    n_pads = page.evaluate("S.filter(s=>['Pads & Atmospheres','Strings & Orchestral','Vocal Atmospheres'].includes(s[F.cat])&&s[F.dur]>=1.5&&!s[F.parent]).length")
    if not n_pads:
        pytest.skip("the test library has no pads")
    _calls(page)
    add_track(page, "pad")
    page.wait_for_function("CRATE.MX.order.some(id=>CRATE.MX.roles[id]==='pad'&&CRATE.MX.slots[id]&&CRATE.MX.slots[id].buf)", timeout=120000)
    sid = page.evaluate("CRATE.MX.order.find(id=>CRATE.MX.roles[id]==='pad')")
    p = page.evaluate(f"(p=>({{hold:p.hold,steps:p.steps,n:p.n,cat:p.cat,fout:p.fout}}))(CRATE.MX.slots['{sid}'])")
    assert p["hold"] is True and p["steps"] == [0] and p["n"] == 4 and p["fout"] >= 100
    assert p["cat"] in ("Pads & Atmospheres", "Strings & Orchestral", "Vocal Atmospheres")
    assert page.evaluate("__calls.filter(c=>c[0]==='api/stems/oneshot').pop()[1].kind") == "pad"
    assert "Pad" in page.inner_text(f'[data-mxrow="{sid}"] .trname')
    assert page.evaluate("JSON.parse(localStorage.getItem('dcStems')).slots['%s'].hold" % sid) is True
    # held: a hit is asked to last the whole cycle (4 bars at 100 bpm), not just the sample's length
    got = page.evaluate(f"""(()=>{{const p=CRATE.MX.slots['{sid}'];let stopAt=null;const mk=AC.createBufferSource.bind(AC);
      AC.createBufferSource=()=>{{const s=mk(),st=s.stop.bind(s),sa=s.start.bind(s);let t0=0;s.start=(w,...a)=>{{t0=w;return sa(w,...a)}};s.stop=w=>{{if(w!=null)stopAt=w-t0;return st(w)}};return s}};
      CRATE.mxPlay(false);CRATE.mxPlay(true);return new Promise(r=>setTimeout(()=>{{AC.createBufferSource=mk;r(stopAt)}},600))}})()""")
    assert got is not None and abs(got - 4 * 2.4) < 0.1
    page.click(f'[data-tredit="{sid}:shape"]')
    page.click(f'[data-mxhold="{sid}"]')
    assert page.evaluate(f"CRATE.MX.slots['{sid}'].hold") is False


def test_best_fits_lists_what_fits_in_order(site, page):
    """⋯ → Best fits…: the parts that fit the harmony best, in order (the dice draws; this lists). A click puts one in,
    and the list stays open to try the next."""
    _mixer(site, page)
    page.click('[data-mxrow="bass"] [data-trmore]'); page.click('[data-mxrow="bass"] .trmenu [data-mxbest]')
    page.wait_for_function("CRATE.MX.best&&!CRATE.MX.best.loading&&CRATE.MX.best.parts.length>0", timeout=60000)
    parts = page.evaluate("CRATE.MX.best.parts.map(p=>[p.track,p.fitp])")
    fits = [f for _, f in parts]
    assert all(f is not None for f in fits) and fits == sorted(fits, reverse=True)      # most harmonious first
    assert len({t for t, _ in parts}) == len(parts)                                      # one entry a song
    playing = page.evaluate("['vocals','other'].map(s=>CRATE.MX.slots[s].track)")
    assert not set(playing) & {t for t, _ in parts}                                      # not a song already in another track
    assert "%" in page.inner_text(".mxbest")
    page.click('[data-mxbestpick="bass:0"]')
    page.wait_for_function(f"CRATE.MX.slots.bass.track==={parts[0][0]}&&CRATE.MX.slots.bass.buf&&!CRATE.MX.slots.bass._loading", timeout=120000)
    assert page.locator(".mxbest").count() == 1
    page.click(".mxbest [data-mxbestx]")
    assert page.locator(".mxbest").count() == 0
    # drums have no harmony: the list says so and is still in order of the overall score
    # (it leaves out songs in other tracks: with three test songs the deal can use them all, so one track goes)
    _more(page, 'other'); page.click('[data-mxdel="other"]'); page.wait_for_function("!CRATE.MX.slots.other"); _loaded(page)
    page.click('[data-mxrow="drums"] [data-trmore]'); page.click('[data-mxrow="drums"] .trmenu [data-mxbest]')
    page.wait_for_function("CRATE.MX.best&&CRATE.MX.best.id==='drums'&&!CRATE.MX.best.loading", timeout=60000)
    assert "no harmony" in page.inner_text(".mxbest")


def test_the_piece_list_keeps_its_place_when_a_piece_changes(site, page):
    """With more pieces than fit, changing the last one doesn't jump the list back to the top."""
    _mixer(site, page)
    page.click('[data-mxrow="vocals"] [data-trmore]'); page.click('[data-mxrow="vocals"] .trmenu [data-mxsplice]')
    page.wait_for_selector('[data-mxsplicebox="vocals"]')
    page.select_option('[data-mxpcl="vocals:0"]', "1")
    for i in range(1, 12):
        page.click('[data-mxpcadd="vocals"]')
        page.wait_for_function(f"CRATE.MX.slots.vocals.cut&&CRATE.MX.slots.vocals.cut.length==={i + 1}")
    box = '[data-mxsplicebox="vocals"] .mxpcs'
    assert page.evaluate(f"(e=>e.scrollHeight>e.clientHeight+40)(document.querySelector('{box}'))")
    page.evaluate(f"(e=>e.scrollTop=e.scrollHeight)(document.querySelector('{box}'))")
    top = page.evaluate(f"document.querySelector('{box}').scrollTop")
    page.select_option('[data-mxpcs="vocals:11"]', "2")
    page.wait_for_function("(CRATE.MX.slots.vocals.cut[11]||[])[3]===2")
    page.wait_for_timeout(300)
    assert abs(page.evaluate(f"document.querySelector('{box}').scrollTop") - top) < 4


def test_a_mashup_left_playing_can_be_stopped_from_another_tab(site, page):
    """Leaving the Mashup tab while it plays shows a stop button beside the tab; it stops the mashup and goes away."""
    _mixer(site, page)
    assert page.is_hidden("#mxstopg")
    if not page.evaluate("CRATE.MX.on"):
        page.click("#mxplay")
    page.wait_for_function("CRATE.MX.on")
    assert page.is_hidden("#mxstopg")                    # on the Mashup tab its own stop is right there
    page.click("#tabS")
    page.wait_for_selector("#mxstopg:not([hidden])")
    assert page.evaluate("CRATE.MX.on")                  # still playing
    page.click("#mxstopg")
    page.wait_for_function("!CRATE.MX.on")
    assert page.is_hidden("#mxstopg")
    # the button can be reached on every tab (the tab row once ran off the list column and hid it), and ■ stop all stops it too
    page.set_viewport_size({"width": 1400, "height": 850})
    for tab in ("tabC", "tabS", "tabK"):
        page.click("#tabM")
        page.click("#mxplay")
        page.wait_for_function("CRATE.MX.on")
        page.click("#" + tab)
        page.wait_for_selector("#mxstopg:not([hidden])")
        assert page.evaluate("""(()=>{const r=document.getElementById('mxstopg').getBoundingClientRect();
            return document.elementFromPoint(r.x+r.width/2,r.y+r.height/2).id})()""") == "mxstopg", tab
        if tab == "tabS":
            page.click("#stop")
        else:
            page.click("#mxstopg")
        page.wait_for_function("!CRATE.MX.on")


def test_a_vocal_one_shot_track_is_dealt_voices_only(site, page):
    """＋ → Vocal one-shot: a one-shot track whose dice and best fits are asked for voices only."""
    _mixer(site, page)
    asked = []
    page.route("**/api/stems/oneshot", lambda route: (asked.append(json.loads(route.request.post_data)), route.continue_()))
    add_track(page, "vox")
    for _ in range(300):
        if asked:
            break
        page.wait_for_timeout(100)
    page.wait_for_timeout(1500)
    got = page.evaluate("(()=>{const id=CRATE.MX.order.find(id=>CRATE.MX.roles[id]==='vox'),p=CRATE.MX.slots[id];return {name:document.querySelector(`[data-mxrow=\"${id}\"] .trname`).textContent,cat:p&&p.cat}})()")
    assert asked and asked[-1]["kind"] == "vox" and got["name"] == "Vocal one-shot"
    assert got["cat"] in (None, "Vocals", "Vocal Atmospheres")   # (the test library may hold no voice to deal)


def test_a_one_shot_cycle_can_be_sixteen_bars(site, page):
    _mixer(site, page)
    page.set_viewport_size({"width": 1280, "height": 800})
    os = _one_shot(page)
    page.select_option(f'[data-mxlen="{os}"]', "16")
    page.wait_for_function(f"CRATE.MX.slots['{os}'].n===16&&document.querySelectorAll('[data-mxrow=\"{os}\"] [data-mxstep]').length===256")
    page.click(f'[data-mxstep="{os}:250"]')                          # a hit in the last bar, where the 8-bar grid ended at 127
    assert 250 in page.evaluate(f"CRATE.MX.slots['{os}'].steps")
    first, last = _box(page, f'[data-mxstep="{os}:0"]'), _box(page, f'[data-mxstep="{os}:255"]')
    assert last["r"] <= 1280 and last["r"] > last["l"] and first["r"] > first["l"]          # every step still has a width, inside the page
    assert page.evaluate("document.documentElement.scrollWidth<=innerWidth")
    page.select_option(f'[data-mxlen="{os}"]', "8")                  # shorter again: the hit past the end goes
    page.wait_for_function(f"CRATE.MX.slots['{os}'].n===8")
    assert 250 not in page.evaluate(f"CRATE.MX.slots['{os}'].steps")


def test_every_second_pass_keeps_the_playhead_on_the_grid(site, page):
    """"every 2nd" plays the cycle on alternate passes: the playhead still crosses the grid once a pass (it used to take
    two passes to cross, so it sat nowhere near the hits), faint on the pass that is sat out."""
    _mixer(site, page)
    os = _one_shot(page)
    page.select_option(f'[data-mxlen="{os}"]', "1")
    page.select_option(f'[data-mxevery="{os}"]', "2")
    page.wait_for_function(f"CRATE.MX.slots['{os}'].every===2&&CRATE.MX.slots['{os}'].n===1")
    page.evaluate(f"""()=>{{window.__ph={{full:0,faint:0}};setInterval(()=>{{const e=document.querySelector('[data-mxwave="{os}"] i');
        if(!e||!CRATE.MX.on)return;const x=parseFloat(e.style.left)||0,k=e.style.opacity?'faint':'full';__ph[k]=Math.max(__ph[k],x)}},20)}}""")
    _loaded(page)
    if not page.evaluate("CRATE.MX.on"):                             # (adding a one-shot may have started it already)
        page.click("#mxplay")
    page.wait_for_function("CRATE.MX.on&&__ph.full>85&&__ph.faint>85", timeout=40000)   # both kinds of pass reach the right edge
    page.click("#mxplay")                                            # stop
    page.wait_for_function("!CRATE.MX.on")


def _rates(page):
    """Record every buffer source the page starts from now on, as {when, rate, from} (window.__src)."""
    page.evaluate("""()=>{window.__src=[];const mk=AC.createBufferSource.bind(AC);AC.createBufferSource=()=>{const s=mk(),sa=s.start.bind(s);
      s.start=(w,...a)=>{__src.push({when:w,rate:s.playbackRate.value,from:a[0]||0,buf:s.buffer});return sa(w,...a)};return s}}""")


def _keys_shot(page):
    """A one-shot track holding a sample that plays notes (the test library's one-shots are all drums: one of its
    chord samples, chosen by hand as a search does). -> its slot id"""
    i = page.evaluate("S.findIndex(s=>s[F.cat]==='Chords & Keys')")
    assert i >= 0
    sid = page.evaluate("""async i=>{const MX=CRATE.MX,id='spr'+Date.now().toString(36);MX.order.push(id);MX.roles[id]='oneshot';
      await CRATE.mxRoll(id,true,S[i][F.path]);return id}""", i)
    page.wait_for_function("id=>CRATE.MX.slots[id]&&CRATE.MX.slots[id].buf&&!CRATE.MX.slots[id]._loading", arg=sid, timeout=120000)
    page.click("#tabM")
    page.wait_for_selector(f'[data-mxstep="{sid}:0"]')
    return sid


def test_a_pitch_area_on_a_stem_track(site, page):
    """A bass, vocals or other track: Pitch (in its effects row) opens the choices for the whole loop; Shift-drag along
    the waveform inside the loop chooses part of it, snapped to beats; a choice renders the part again with the area,
    as long as before, and a band shows it. ⌘Z takes it off and ⌘⇧Z puts it back; a click on the band opens it again.
    A plain drag still moves the loop (the area stays on its steps), Shift+arrow still grows it, ⌥-click with Splice
    open adds a piece."""
    _mixer(site, page)
    page.wait_for_function("CRATE.TR.has('other')", timeout=20000)
    page.evaluate("CRATE.TR.setLoop('other',2,2)")
    page.wait_for_function("(p=>p.bar0===2&&p.n===2&&p.buf&&!p._loading)(CRATE.MX.slots.other)", timeout=60000)
    page.click('#trview [data-trview="song"]'); page.wait_for_timeout(300)
    _calls(page, block_prefetch=True)
    assert page.locator('[data-tredit="drums:pitch"]').is_enabled() and page.locator('[data-tredit="other:pitch"]').count() == 1
    page.click('[data-tredit="other:pitch"]')                                           # the whole loop
    _open_pending_pitch(page)
    page.wait_for_function("CRATE.MX.pr&&CRATE.MX.pr.data&&!CRATE.MX.pr.loading", timeout=30000)
    assert page.evaluate("[CRATE.MX.pr.a,CRATE.MX.pr.b]") == [0, 32] and "Shift-drag along the waveform" in page.text_content(".mxprm")
    page.click('[data-tredit="other:pitch"]')
    page.wait_for_function("!CRATE.MX.pr")
    e = _edge(page, "other")
    beat = (e["xb"] - e["xa"]) / 8
    page.keyboard.down("Shift")
    page.mouse.move(e["xa"] + 4.5 * beat, e["y"]); page.mouse.down()
    page.mouse.move(e["xa"] + 7.5 * beat, e["y"], steps=6)
    assert "bar 2.1 to 2.4" in page.inner_text('[data-mxwave="other"] .trtip')
    page.mouse.up(); page.keyboard.up("Shift")
    _open_pending_pitch(page)
    page.wait_for_function("CRATE.MX.pr&&CRATE.MX.pr.data&&!CRATE.MX.pr.loading", timeout=30000)
    assert page.evaluate("[CRATE.MX.pr.a,CRATE.MX.pr.b,CRATE.MX.slots.other.bar0,CRATE.MX.slots.other.n]") == [16, 32, 2, 2]
    opts = page.evaluate("CRATE.MX.pr.data.options")
    assert any(o["semis"] == 0 for o in opts) and len(opts) >= 2
    s = next(o["semis"] for o in opts if o["semis"])
    page.click('[data-mxprsuggest]')
    fit = {o["semis"]: o["fit"] for o in opts if o.get("fit") is not None}                  # each choice shows its fit
    shown = page.eval_on_selector_all(".mxprm [data-mxprpick]", "bs=>bs.map(b=>[+b.dataset.mxprpick,b.innerText])")
    assert shown and fit
    for k, txt in shown:
        if k in fit:
            assert f"{round(fit[k] * 100)}%" in txt, (k, txt)
    page.click(f'.mxprm [data-mxprpick="{s}"]')
    page.wait_for_function(f"JSON.stringify(CRATE.MX.slots.other.pr)==='[[16,32,{s}]]'")
    page.wait_for_function(f"(p=>p.buf&&!p._loading&&p._key.endsWith('|p16-32{s:+d}'))(CRATE.MX.slots.other)", timeout=60000)
    sent = page.evaluate("__calls.filter(c=>c[0]==='api/stems/render'&&c[1].stem==='other').pop()[1]")
    assert sent["pr"] == [[16, 32, s]] and sent["bar0"] == 2 and sent["n"] == 2
    assert abs(page.evaluate("CRATE.MX.slots.other.buf.duration") - 2 * 2.4) < 0.01       # as long as without it
    assert page.evaluate("CRATE.MX.slots.other._prx.length") == 1
    page.wait_for_function(f"CRATE.MX.info.slots.other.pr&&CRATE.MX.info.slots.other.pr[0].semis==={s}")
    assert page.evaluate(f"[...document.querySelectorAll('.trh,.trwave,.tractions')].every(e=>!/{EMOJI}/u.test(e.textContent))")
    page.keyboard.press("Escape"); page.wait_for_timeout(700)
    page.keyboard.press("Meta+z")                                                   # ⌘Z takes the area off, ⌘⇧Z puts it back
    page.wait_for_function("(p=>!p.pr&&p.buf&&!p._loading&&!p._key.includes('|p'))(CRATE.MX.slots.other)", timeout=60000)
    page.wait_for_timeout(700)
    page.keyboard.press("Meta+Shift+z")
    page.wait_for_function(f"(p=>JSON.stringify(p.pr)==='[[16,32,{s}]]'&&p.buf&&!p._loading&&p._key.includes('|p'))(CRATE.MX.slots.other)", timeout=60000)
    page.keyboard.press("Escape")
    page.wait_for_function("!CRATE.MX.pr")
    r = page.locator('[data-mxwave="other"]').bounding_box()
    page.mouse.click(e["xa"] + 6 * beat, r["y"] + r["height"] - 4)                  # the band: its menu again
    _open_pending_pitch(page)
    page.wait_for_function("CRATE.MX.pr&&CRATE.MX.pr.a===16&&CRATE.MX.pr.b===32", timeout=30000)
    assert page.evaluate("[CRATE.MX.slots.other.bar0,CRATE.MX.slots.other.n]") == [2, 2]
    page.keyboard.press("Escape")
    # a plain drag moves the loop a bar on; the area keeps its steps
    e = _edge(page, "other")                                                        # (the row may have moved: a ↶ in its head can wrap it)
    _drag(page, e["xa"] + 0.5 * e["bar"], e["xa"] + 1.5 * e["bar"], e["y"])
    page.wait_for_function(f"(p=>p.bar0===3&&p.n===2&&JSON.stringify(p.pr)==='[[16,32,{s}]]')(CRATE.MX.slots.other)", timeout=30000)
    page.focus('[data-mxwave="other"]'); page.keyboard.press("Shift+ArrowRight")
    page.wait_for_function(f"(p=>p.bar0===3&&p.n===3&&JSON.stringify(p.pr)==='[[16,32,{s}]]'&&p.buf&&!p._loading)(CRATE.MX.slots.other)", timeout=60000)
    page.wait_for_timeout(700)
    page.keyboard.press("Meta+z")                                                   # ⌘Z: two bars again, the area kept
    page.wait_for_function(f"(p=>p.n===2&&JSON.stringify(p.pr)==='[[16,32,{s}]]')(CRATE.MX.slots.other)", timeout=30000)
    page.wait_for_function("(p=>p.buf&&!p._loading)(CRATE.MX.slots.other)", timeout=60000)
    # ⌥-click with Splice open still adds a piece
    page.click('[data-mxrow="other"] [data-trmore]'); page.click('[data-mxrow="other"] .trmenu [data-mxsplice]')
    page.wait_for_selector('[data-mxsplicebox="other"]')
    box = page.locator('[data-mxwave="other"]').bounding_box()
    page.mouse.move(box["x"] + box["width"] * 0.5, box["y"] + box["height"] / 2)
    page.keyboard.down("Alt"); page.mouse.down(); page.mouse.up(); page.keyboard.up("Alt")
    page.wait_for_function("(p=>p.cut&&p.cut.length===2)(CRATE.MX.slots.other)", timeout=30000)


def test_requests_that_get_no_answer_are_tried_again(site, page):
    """A request that gets no answer (the connection dropped: "Failed to fetch", as on a slow CI runner) is sent again,
    and a sync that still fails is tried again a little later: the part dealt meanwhile still gets its audio, rather
    than staying undealt or silent until the next edit."""
    _mixer(site, page)
    dropped = {"pick": 1, "info": 3}                   # (info: once more than the request's own tries, so the sync's)

    def drop(route):
        k = route.request.url.split("?")[0].rsplit("/", 1)[1]
        if dropped.get(k):
            dropped[k] -= 1
            return route.abort()
        route.continue_()
    page.route("**/api/stems/pick", drop)
    page.route("**/api/stems/info", drop)
    page.evaluate("CRATE.MX._syncTry=3")                 # (retries spent by earlier syncs: a new one gets its own)
    # (a named song, not the dice: in this small library the dice can find no other vocal that fits, and deal nothing)
    page.evaluate("window._was=CRATE.MX.slots.vocals;CRATE.mxRoll('vocals',true,[901,902,903].find(t=>t!==_was.track))")
    page.wait_for_function("(p=>p!==_was&&p.buf&&!p._loading)(CRATE.MX.slots.vocals)", timeout=90000)
    assert dropped == {"pick": 0, "info": 0}

def test_undo_and_redo_pressed_together_take_turns(site, page):
    """⌘Z then ⌘⇧Z at once, while the undo still renders: the redo waits for it, so the area ends up back, rendered,
    and the last note says redone."""
    _mixer(site, page)
    page.wait_for_function("CRATE.TR.has('other')", timeout=20000)
    _calls(page, block_prefetch=True)
    page.evaluate("(()=>{const p=CRATE.MX.slots.other;p.pr=[[0,8,3]];CRATE.mxSave();CRATE.mxSync()})()")
    page.wait_for_function("(p=>p.buf&&!p._loading&&p._key.endsWith('|p0-8+3'))(CRATE.MX.slots.other)", timeout=60000)
    page.wait_for_timeout(700)                                                       # (its own undo step)
    page.evaluate("window.__notes=[];new MutationObserver(()=>__notes.push(document.getElementById('toast').textContent)).observe(document.getElementById('toast'),{childList:true,characterData:true,subtree:true})")
    page.keyboard.press("Meta+z"); page.keyboard.press("Meta+Shift+z")
    page.wait_for_function("__notes.includes('redone')", timeout=60000)
    page.wait_for_function("(p=>JSON.stringify(p.pr)==='[[0,8,3]]'&&p.buf&&!p._loading&&p._key.endsWith('|p0-8+3'))(CRATE.MX.slots.other)", timeout=60000)
    notes = page.evaluate("__notes")
    assert notes.index("redone") > notes.index("undone · ⌘⇧Z to redo") and notes[-1] == "redone"


def test_the_top_bars_undo_and_redo_are_the_mixers(site, page):
    """↶ and ↷ in the top bar, by the mix's name menu, take the same steps as ⌘Z and ⌘⇧Z (not a track's own ↶ ↷, which
    walk its dealt parts); each is off while there is nothing to take, and its tooltip gives the shortcut."""
    _mixer(site, page)
    page.reload()
    page.click("#tabM")
    page.wait_for_selector("#mxundo")
    page.wait_for_function("CRATE.TR.has('other')", timeout=20000)
    off = lambda b: page.evaluate(f"document.getElementById('{b}').disabled")
    assert off("mxundo") and off("mxredo")                                         # (a fresh page: no steps yet)
    assert "⌘Z" in page.get_attribute("#mxundo", "title") and "⌘⇧Z" in page.get_attribute("#mxredo", "title")
    assert page.evaluate("!!document.querySelector('.mxur+.mxfile')")               # (by the name menu)
    db0 = page.evaluate("CRATE.MX.slots.other.db||0")
    page.evaluate("(()=>{CRATE.MX.slots.other.db=-7;CRATE.mxSave()})()")
    page.wait_for_function("!document.getElementById('mxundo').disabled")           # (on as the step is kept, no redraw needed)
    assert off("mxredo")
    page.wait_for_timeout(700)
    page.click("#mxundo")
    page.wait_for_function(f"(CRATE.MX.slots.other.db||0)==={db0}&&!document.getElementById('mxredo').disabled", timeout=30000)
    assert off("mxundo")
    page.click("#mxredo")
    page.wait_for_function("CRATE.MX.slots.other.db===-7&&document.getElementById('mxredo').disabled", timeout=30000)
    assert not off("mxundo")
    page.keyboard.press("Meta+z")                                                    # (⌘Z: the same history)
    page.wait_for_function(f"(CRATE.MX.slots.other.db||0)==={db0}&&!document.getElementById('mxredo').disabled", timeout=30000)
    for b in ("mxundo", "mxredo", "mxfile"):                                         # (the bar stays one row)
        assert abs(page.locator(f"#{b}").bounding_box()["y"] - page.locator("#mxplay").bounding_box()["y"]) < 8, b


def test_a_pitch_area_on_a_quarter_step(site, page):
    """On a one-shot track, a drag with Option held chooses an area to a quarter of a step: it is named by the points it
    begins and ends at, drawn there, and its ends can be moved a quarter step at a time in its menu (the area going
    with them). A hit ringing through it changes to the area's render at those very times. Undo, redo and a reload
    keep it; a whole-step area stays whole numbers."""
    _mixer(site, page)
    page.set_viewport_size({"width": 1280, "height": 800})
    os = _keys_shot(page)
    page.evaluate(f"(async()=>{{CRATE.mxPlay(false);const p=CRATE.MX.slots['{os}'];p.steps=[0];p.trim=null;p.hold=false;delete p.pr;p._next=null;await CRATE.mxSync()}})()")
    page.wait_for_function(f"(id=>{{const p=CRATE.MX.slots[id];return p&&p.buf&&!p._loading&&document.querySelector(`[data-mxwave=\"${{id}}\"] canvas.mxosw`)?.clientWidth>0}})('{os}')", timeout=30000)
    page.wait_for_timeout(600)                                                    # (nothing redraws the row under the drag on a slow machine)
    page.locator(f'[data-mxwave="{os}"]').scroll_into_view_if_needed()          # (the head can wrap to another line: the row stays in view)
    L = page.evaluate(f"16*CRATE.MX.slots['{os}'].n")
    grid = page.locator(f'[data-mxwave="{os}"] .mxsg').bounding_box()
    wave = page.locator(f'[data-mxwave="{os}"] canvas.mxosw').bounding_box()
    x = lambda step: grid["x"] + grid["width"] * step / L
    y = wave["y"] + wave["height"] / 2
    page.keyboard.down("Alt")
    page.mouse.move(x(8.6), y); page.mouse.down(); page.wait_for_timeout(80)
    page.mouse.move(x(9.1), y, steps=10)
    page.wait_for_function(f"(document.querySelector('[data-mxwave=\"{os}\"] .trtip')?.textContent||'').includes('bar 1.3.1½ to 1.3.2¼')", timeout=5000)
    page.mouse.up(); page.keyboard.up("Alt")
    _open_pending_pitch(page)
    page.wait_for_function("CRATE.MX.pr&&CRATE.MX.pr.data&&!CRATE.MX.pr.loading", timeout=30000)
    assert page.evaluate("[CRATE.MX.pr.a,CRATE.MX.pr.b]") == [8.5, 9.25]
    assert "1.3.1½" in page.inner_text(".mxprm .mxprfine") and "⌥" in page.text_content(".mxprm .mxprhint")
    page.fill("[data-mxprn]", "12"); page.press("[data-mxprn]", "Enter")
    page.wait_for_function(f"JSON.stringify(CRATE.MX.slots['{os}'].pr)==='[[8.5,9.25,12]]'")
    band = page.locator(f'[data-mxrow="{os}"] .mxprb')
    assert band.count() == 1 and abs(float(page.evaluate(f"parseFloat(document.querySelector('[data-mxrow=\"{os}\"] .mxprb').style.left)")) - 8.5 / L * 100) < 0.01
    assert page.evaluate(f"JSON.parse(localStorage.getItem('dcStems')).slots['{os}'].pr") == [[8.5, 9.25, 12]]
    # its ends move by a quarter of a step, the area with them
    page.click('[data-mxprnudge="b:1"]')
    page.wait_for_function(f"JSON.stringify(CRATE.MX.slots['{os}'].pr)==='[[8.5,9.5,12]]'&&CRATE.MX.pr.b===9.5")
    page.click('[data-mxprnudge="a:-1"]'); page.click('[data-mxprnudge="a:-1"]')
    page.wait_for_function(f"JSON.stringify(CRATE.MX.slots['{os}'].pr)==='[[8,9.5,12]]'")
    page.click('[data-mxprnudge="a:1"]'); page.click('[data-mxprnudge="a:1"]'); page.click('[data-mxprnudge="b:-1"]')
    page.wait_for_function(f"JSON.stringify(CRATE.MX.slots['{os}'].pr)==='[[8.5,9.25,12]]'&&CRATE.MX.pr.a===8.5")
    assert page.locator(".mxprm").count() == 1                                       # the menu stays open through it
    # a hit ringing through it: the area's render from step 8.5 to 9.25 exactly, from where the sample had got to
    got = page.evaluate(f"""(async()=>{{const MX=CRATE.MX,p=MX.slots['{os}'];
      for(let k=0;k<150&&!(p.abufs&&p.abufs[12]&&p.abufs[12].buf);k++)await new Promise(r=>setTimeout(r,100));
      const ar=p.abufs&&p.abufs[12]&&p.abufs[12].buf,S=AudioBufferSourceNode.prototype,start=S.start,seen=[];p._next=null;
      S.start=function(...a){{if(this.buffer===p.buf||this.buffer===ar)seen.push([+a[0].toFixed(4),+this.playbackRate.value.toFixed(4),+(a[1]||0).toFixed(4),this.buffer===ar]);return start.apply(this,a)}};
      CRATE.mxPlay(true);await new Promise(r=>setTimeout(r,700));CRATE.mxPlay(false);S.start=start;
      return {{seen:seen.slice(0,3),st:240/MX.bpm/16,ar:!!ar}}}})()""")
    assert got["ar"]
    (t1, r1, f1, a1), (t2, r2, f2, a2), (t3, r3, f3, a3) = got["seen"]
    st_ = got["st"]
    assert [a1, a2, a3] == [False, True, False] and r1 == r2 == r3
    assert abs((t2 - t1) - 8.5 * st_) < 0.002 and abs((t3 - t1) - 9.25 * st_) < 0.002
    assert abs((f2 - f1) - 8.5 * st_ * r1) < 0.005 and abs((f3 - f1) - 9.25 * st_ * r1) < 0.005
    # undo, redo, a reload
    page.locator("#mxfile").focus()
    page.keyboard.press("Meta+z")
    page.wait_for_function(f"JSON.stringify((CRATE.MX.slots['{os}']||{{}}).pr||null)!=='[[8.5,9.25,12]]'", timeout=30000)
    page.keyboard.press("Meta+Shift+z")
    page.wait_for_function(f"JSON.stringify((CRATE.MX.slots['{os}']||{{}}).pr||null)==='[[8.5,9.25,12]]'", timeout=30000)
    page.reload()
    page.wait_for_function(f"typeof st!=='undefined'&&st.tab==='M'&&!!CRATE.MX.slots['{os}']", timeout=30000)
    assert page.evaluate(f"CRATE.MX.slots['{os}'].pr") == [[8.5, 9.25, 12]]
    assert page.evaluate("JSON.stringify(CRATE.TR.prSet([[8.5,9.25,12]],0,16,3,16))") == "[[0,16,3]]"   # whole again: whole numbers
    assert page.evaluate("[CRATE.TR.prKey([[8.5,9.25,12]]),CRATE.TR.prAt([[8.5,9.25,12]],9),CRATE.TR.prAt([[8.5,9.25,12]],9.25)]") == ["8.5-9.25+12", 12, 0]


def test_a_pitch_area_on_a_one_shot(site, page):
    """Shift-drag across a one-shot's steps picks an area; its menu offers chords of the key (best fit first), a free
    number of semitones and clear. The area plays at its shift, shows as a band, and is kept by undo, snapshots and a
    reload. A Shift-click on one step still sets how much of the piece it plays."""
    _mixer(site, page)
    page.set_viewport_size({"width": 1280, "height": 800})
    os = _keys_shot(page)
    page.evaluate(f"(()=>{{const p=CRATE.MX.slots['{os}'];p.steps=[0];p.trim=[0,0.1]}})()")   # (one hit, a short piece)
    _loaded(page)
    page.locator(f'[data-mxwave="{os}"]').scroll_into_view_if_needed()          # (the head can wrap to another line: the row stays in view)
    step = lambda k: page.locator(f'[data-mxstep="{os}:{k}"]').bounding_box()
    a, b = step(8), step(15)
    page.keyboard.down("Shift")
    page.mouse.move(a["x"] + a["width"] / 2, a["y"] + a["height"] / 2); page.mouse.down()
    page.mouse.move(b["x"] + b["width"] / 2, b["y"] + b["height"] / 2, steps=6)
    assert "bar 1.3 to 1.4" in page.inner_text(f'[data-mxwave="{os}"] .trtip')   # where the area runs, while dragging
    page.click(f'[data-tredit="{os}:pitch"]')                                          # the Pitch button: the whole cycle
    _open_pending_pitch(page)
    page.wait_for_function("CRATE.MX.pr&&CRATE.MX.pr.data&&!CRATE.MX.pr.loading", timeout=30000)
    assert page.evaluate(f"[CRATE.MX.pr.a,CRATE.MX.pr.b,16*CRATE.MX.slots['{os}'].n]")[1] == page.evaluate(f"16*CRATE.MX.slots['{os}'].n")
    assert "Shift-drag" in page.text_content(".mxprm")
    page.click(f'[data-tredit="{os}:pitch"]')                                          # again: closes
    page.wait_for_function("!CRATE.MX.pr")
    # a hit that rings into an area (not held): the part of the sound under the area plays the area's render, from
    # where the sample had got to, at the same speed; then the sample goes on
    got = page.evaluate(f"""(async()=>{{const MX=CRATE.MX,p=MX.slots['{os}'],keep=[p.steps,p.trim,p.pr,p.hold],was=MX.on;
      CRATE.mxPlay(false);p.steps=[0];p.trim=null;p.hold=false;p.pr=[[1,2,12]];p._next=null;await CRATE.mxSync();
      for(let k=0;k<150&&!(p.abufs&&p.abufs[12]&&p.abufs[12].buf);k++)await new Promise(r=>setTimeout(r,100));
      const ar=p.abufs&&p.abufs[12]&&p.abufs[12].buf,S=AudioBufferSourceNode.prototype,start=S.start,seen=[];
      S.start=function(...a){{if(this.buffer===p.buf||this.buffer===ar)seen.push([+a[0].toFixed(3),+this.playbackRate.value.toFixed(3),+(a[1]||0).toFixed(3),this.buffer===ar]);return start.apply(this,a)}};
      CRATE.mxPlay(true);await new Promise(r=>setTimeout(r,700));CRATE.mxPlay(false);S.start=start;
      const out={{seen:seen.slice(0,3),st:240/MX.bpm/16,dur:p.buf.duration,ar:ar?ar.duration:null}};
      [p.steps,p.trim,p.pr,p.hold]=keep;if(!keep[2])delete p.pr;p._next=null;await CRATE.mxSync();if(was)CRATE.mxPlay(true);return out}})()""")
    assert got["ar"] is not None and abs(got["ar"] - got["dur"]) < 0.02               # as long as the sample
    (t1, r1, f1, a1), (t2, r2, f2, a2), (t3, r3, f3, a3) = got["seen"]
    assert [a1, a2, a3] == [False, True, False] and r1 == r2 == r3                  # the render inside the area only, same speed
    assert abs((t2 - t1) - got["st"]) < 0.01 and abs((t3 - t2) - got["st"]) < 0.01   # on the steps
    assert abs((f2 - f1) - got["st"] * r1) < 0.01 and abs((f3 - f2) - got["st"] * r1) < 0.01   # from where it had got to
    page.click(f'[data-tredit="{os}:pitch"]')                                          # a free shift: typed, kept through a redraw, Enter sets it
    _open_pending_pitch(page)
    page.wait_for_function("CRATE.MX.pr&&CRATE.MX.pr.data&&!CRATE.MX.pr.loading", timeout=30000)
    before = page.evaluate(f"JSON.stringify(CRATE.MX.slots['{os}'].pr||null)")
    page.fill("[data-mxprn]", "-7")
    page.evaluate("CRATE.mxSync()"); page.wait_for_timeout(600)                    # (the menu is drawn again)
    assert page.input_value("[data-mxprn]") == "-7"
    page.press("[data-mxprn]", "Enter")
    page.wait_for_function(f"(CRATE.MX.slots['{os}'].pr||[]).length===1&&CRATE.MX.slots['{os}'].pr[0][2]===-7")
    assert "-7 st" in page.inner_text("#toast")
    # (a redraw landing as the cents field takes focus, before the text goes in, as the -7 render coming back can)
    page.evaluate("(()=>{const f=e=>{if(!e.target.matches('[data-mxprc]'))return;document.removeEventListener('focusin',f);setTimeout(()=>render(),0)};document.addEventListener('focusin',f)})()")
    page.fill("[data-mxprn]", "2"); page.fill("[data-mxprc]", "25")                # cents on top: stored to a cent, shown so
    assert page.evaluate("document.activeElement.matches('[data-mxprc]')")          # (still typing there)
    page.evaluate("CRATE.mxSync()"); page.wait_for_timeout(600)
    assert page.input_value("[data-mxprc]") == "25"                                   # (kept through a redraw too)
    page.press("[data-mxprc]", "Enter")
    page.wait_for_function(f"(CRATE.MX.slots['{os}'].pr||[]).length===1&&CRATE.MX.slots['{os}'].pr[0][2]===2.25")
    assert "+2 st +25 ct" in page.inner_text("#toast")
    assert page.evaluate(f"JSON.parse(localStorage.getItem('dcStems')).slots['{os}'].pr[0][2]") == 2.25
    assert "+2 st +25 ct" in page.get_attribute(f'[data-mxrow="{os}"] .mxprb', "title")
    assert page.input_value("[data-mxprn]") == "2" and page.input_value("[data-mxprc]") == "25"
    page.fill("[data-mxprn]", "0"); page.fill("[data-mxprc]", "-40"); page.click("[data-mxprfree]")
    page.wait_for_function(f"CRATE.MX.slots['{os}'].pr[0][2]===-0.4")
    assert "0 st −40 ct" in page.inner_text("#toast")
    page.evaluate(f"(b=>{{const p=CRATE.MX.slots['{os}'];if(b)p.pr=b;else delete p.pr;CRATE.MX.pr=null;CRATE.mxSync()}})({{before}})".replace("{before}", before))
    page.wait_for_function("!CRATE.MX.pr")
    page.wait_for_function(f"(id=>{{const p=CRATE.MX.slots[id];return p&&p.buf&&!p._loading&&document.querySelector(`[data-mxwave=\"${{id}}\"] canvas.mxosw`)?.clientWidth>0}})('{os}')", timeout=30000)
    page.evaluate("(async()=>{await CRATE.mxSync()})()"); page.wait_for_timeout(500)   # (nothing redraws the row under the drag: a slow machine was still settling)
    wave = page.locator(f'[data-mxwave="{os}"] canvas.mxosw').bounding_box()        # a plain drag over the waveform selects too
    y = wave["y"] + wave["height"] / 2
    page.mouse.move(wave["x"] + wave["width"] * 0.52, y); page.mouse.down(); page.wait_for_timeout(80)
    page.mouse.move(wave["x"] + wave["width"] * 0.98, y, steps=12); page.wait_for_timeout(80); page.mouse.up()
    _open_pending_pitch(page)
    page.wait_for_function("CRATE.MX.pr&&CRATE.MX.pr.data&&!CRATE.MX.pr.loading", timeout=30000)
    assert page.evaluate("[CRATE.MX.pr.a,CRATE.MX.pr.b]") == [8, 16]
    page.keyboard.press("Escape"); page.wait_for_function("!CRATE.MX.pr")
    page.click(f'[data-tredit="{os}:shape"]')                                        # with Shape open, Pitch takes its place
    page.wait_for_selector(".mxtrimbox")
    page.click(f'[data-tredit="{os}:pitch"]')
    _open_pending_pitch(page)
    page.wait_for_function("CRATE.MX.pr&&CRATE.MX.pr.data&&!CRATE.MX.pr.loading", timeout=30000)
    assert page.locator(".mxtrimbox").count() == 0 and page.locator(".mxprm").is_visible()
    page.click(f'[data-mxrow="{os}"] [data-mxsolo]'); page.click(f'[data-mxrow="{os}"] [data-mxsolo]')   # the track's own controls leave it open
    assert page.locator(".mxprm").is_visible()
    page.click('[data-mxrow="drums"] [data-mxmute]'); page.click('[data-mxrow="drums"] [data-mxmute]')   # and so does mixing another track
    assert page.locator(".mxprm").is_visible()
    page.click(f'[data-tredit="{os}:shape"]')                                        # and Shape takes Pitch's
    page.wait_for_selector(".mxtrimbox")
    assert page.locator(".mxprm").count() == 0
    page.click(f'[data-tredit="{os}:shape"]')
    a, b = step(8), step(15)
    page.keyboard.down("Shift")
    page.mouse.move(a["x"] + a["width"] / 2, a["y"] + a["height"] / 2); page.mouse.down()
    page.mouse.move(b["x"] + b["width"] / 2, b["y"] + b["height"] / 2, steps=6)
    page.mouse.up(); page.keyboard.up("Shift")
    _open_pending_pitch(page)
    page.wait_for_function("CRATE.MX.pr&&CRATE.MX.pr.data&&!CRATE.MX.pr.loading", timeout=30000)
    assert page.evaluate("[CRATE.MX.pr.a,CRATE.MX.pr.b]") == [8, 16] and page.locator(".mxprm").count() == 1
    assert page.evaluate(f"[CRATE.MX.slots['{os}'].steps,CRATE.MX.slots['{os}'].gate||{{}}]") == [[0], {}]   # the drag set no step
    opts = page.evaluate("CRATE.MX.pr.data.options")
    assert len(opts) >= 2 and any(o["semis"] == 0 for o in opts)
    fits = [o["fit"] for o in opts if o["fit"] is not None]
    assert all(0 <= f <= 1 for f in fits)                                           # the fit itself, ranked server-side
    s = next(o["semis"] for o in opts if o["semis"])
    page.click('[data-mxprsuggest]')
    page.click(f'.mxprm [data-mxprpick="{s}"]')
    page.wait_for_function(f"JSON.stringify(CRATE.MX.slots['{os}'].pr)==='[[8,16,{s}]]'")
    band = page.locator(f'[data-mxrow="{os}"] .mxprb')
    assert band.count() == 1 and band.inner_text().isascii()
    assert page.evaluate(f"[...document.querySelectorAll('.trh,.trwave,.tractions')].every(e=>!/{EMOJI}/u.test(e.textContent))")
    assert page.evaluate(f"JSON.parse(localStorage.getItem('dcStems')).slots['{os}'].pr") == [[8, 16, s]]
    # a hit in the area plays at its shift, on top of the track's own semitones and cents
    page.keyboard.press("Escape")
    assert page.locator(".mxprm").count() == 0
    page.click(f'[data-mxstep="{os}:8"]')
    assert page.evaluate(f"CRATE.MX.slots['{os}'].steps") == [0, 8]
    off, ct = page.evaluate(f"[CRATE.MX.slots['{os}'].off||0,CRATE.MX.slots['{os}'].ct||0]")
    _rates(page)
    # (the area's own render of the piece, as long as the piece: the pitch changes, the timing doesn't)
    page.wait_for_function(f"(()=>{{const p=CRATE.MX.slots['{os}'],ar=p.abufs&&p.abufs[{s}]&&p.abufs[{s}].buf,q=2**(({off}+{ct}/100)/12);"
                           f"return ar&&Math.abs(ar.duration-(p.trim[1]-p.trim[0])*p.buf.duration)<0.02"
                           f"&&__src.some(x=>x.buf===ar&&Math.abs(x.rate-q)<1e-4)&&__src.some(x=>x.buf===p.buf&&Math.abs(x.rate-q)<1e-4)}})()", timeout=30000)
    page.keyboard.down("Shift"); page.click(f'[data-mxstep="{os}:8"]'); page.keyboard.up("Shift")   # Shift-click: half of it
    assert page.evaluate(f"CRATE.MX.slots['{os}'].gate") == {"8": 0.5}
    # a click on the band opens its menu again: a free number, then clear; ⌘Z brings it back
    page.wait_for_timeout(700)
    page.click(f'[data-mxrow="{os}"] .mxprb')
    _open_pending_pitch(page)
    page.wait_for_function("CRATE.MX.pr&&CRATE.MX.pr.data&&CRATE.MX.pr.a===8&&CRATE.MX.pr.b===16", timeout=30000)
    page.fill("[data-mxprn]", "3"); page.click("[data-mxprfree]")
    page.wait_for_function(f"JSON.stringify(CRATE.MX.slots['{os}'].pr)==='[[8,16,3]]'")
    assert "+3" in page.inner_text(f'[data-mxrow="{os}"] .mxprb')
    page.wait_for_timeout(700)
    page.click("[data-mxprclr]")
    page.wait_for_function(f"!CRATE.MX.slots['{os}'].pr&&!CRATE.MX.pr")
    assert page.locator(f'[data-mxrow="{os}"] .mxprb').count() == 0
    page.wait_for_timeout(700)
    page.keyboard.press("Meta+z")
    page.wait_for_function(f"JSON.stringify(CRATE.MX.slots['{os}'].pr)==='[[8,16,3]]'", timeout=30000)
    # a snapshot keeps it; a change, then the snapshot again, brings it back; a reload keeps it
    page.evaluate("BLEND.capture()")
    page.wait_for_function("CRATE.MX.snaps.length===1")
    assert page.evaluate(f"CRATE.MX.snaps[0].slots['{os}'].pr") == [[8, 16, 3]]
    page.evaluate(f"(()=>{{const p=CRATE.MX.slots['{os}'];p.pr=CRATE.TR.prSet(p.pr,0,16,-2,16);CRATE.mxSync()}})()")
    page.wait_for_function("BLEND.changed()")
    page.evaluate("BLEND.recall(0)")
    page.wait_for_function(f"JSON.stringify(CRATE.MX.slots['{os}'].pr)==='[[8,16,3]]'", timeout=30000)
    page.reload()
    page.wait_for_function(f"typeof st!=='undefined'&&st.tab==='M'&&!!CRATE.MX.slots['{os}']", timeout=30000)
    assert page.evaluate(f"CRATE.MX.slots['{os}'].pr") == [[8, 16, 3]]


def test_a_snapshot_taken_while_an_undo_still_renders_stays_the_one_you_are_on(site, page):
    """An undo is on the page at once and its renders come after. A snapshot taken in between stays selected when they
    land, so what is changed next counts as a change of it (it was deselected, and picking it then could do nothing)."""
    _mixer(site, page)
    _loaded(page)
    page.wait_for_timeout(700)
    page.evaluate("(()=>{CRATE.MX.slots.vocals.off=2;CRATE.mxSave();return CRATE.mxSync()})()")
    _loaded(page)
    page.wait_for_timeout(700)
    page.evaluate("""()=>{const f=window.fetch,held=new Promise(go=>window.LAND=go);window.fetch=(...a)=>held.then(()=>f(...a));
        window.UNDONE=false;CRATE.mxUndo(-1).then(()=>UNDONE=true)}""")
    page.wait_for_function("!CRATE.MX.slots.vocals.off")
    page.evaluate("()=>{BLEND.capture()}")
    page.evaluate("()=>{CRATE.MX.slots.vocals.db=-3;CRATE.mxSave()}")
    assert page.evaluate("[UNDONE,CRATE.MX.snaps.length,CRATE.MX.snapSel,BLEND.changed()]") == [False, 1, 0, True]
    page.evaluate("LAND()")
    page.wait_for_function("UNDONE", timeout=60000)
    assert page.evaluate("[CRATE.MX.snaps.length,CRATE.MX.snapSel,BLEND.changed()]") == [1, 0, True]
    page.evaluate("BLEND.recall(0)")
    page.wait_for_function("!CRATE.MX.slots.vocals.db", timeout=30000)


def test_an_area_render_asked_for_before_a_newer_sync_still_lands(site, page):
    """A one-shot area's render that comes back after another sync began (any edit starts one) is kept: it is the
    render the area wants, so the area plays it rather than tape-style for good."""
    _mixer(site, page)
    os = _keys_shot(page)
    _loaded(page)
    got = page.evaluate(f"""(async()=>{{const p=CRATE.MX.slots['{os}'];p.pr=[[0,8,5]];p.abufs=null;
      const a=CRATE.mxSync();await new Promise(r=>setTimeout(r,30));const b=CRATE.mxSync();await a;await b;
      for(let k=0;k<150&&!(p.abufs&&p.abufs[5]&&p.abufs[5].buf);k++)await new Promise(r=>setTimeout(r,100));
      return !!(p.abufs&&p.abufs[5]&&p.abufs[5].buf)}})()""")
    assert got


def test_a_held_hit_changes_pitch_where_an_area_begins(site, page):
    """A held hit crossing into a pitch area goes on from where it had got to, at the area's pitch, from the step the
    area begins on (crossfaded); and back again where the area ends."""
    r = subprocess.run([sys.executable, "-c", STEM_SONGS], env=site["env"], capture_output=True, text=True)
    assert "STEMS OK" in r.stdout, r.stderr[-2000:]
    page.evaluate("localStorage.removeItem('dcStems')")
    page.reload()
    page.wait_for_function("typeof st!=='undefined'&&!!(window.CRATE&&CRATE.MX&&CRATE.mxRoll)", timeout=30000)
    page.click("#tabM")
    page.wait_for_selector("#mxall")
    sid = _keys_shot(page)
    page.evaluate(f"""(()=>{{const p=CRATE.MX.slots['{sid}'];p.n=1;p.steps=[0];p.hold=true;p.every=1;p.trim=null;p.pr=[[2,4,2]];p.back=false;}})()""")
    _rates(page)
    page.evaluate("CRATE.mxPlay(false);CRATE.mxPlay(true)")
    page.wait_for_timeout(500)
    got = page.evaluate(f"""(()=>{{const t0=CRATE.MX.t0,p=CRATE.MX.slots['{sid}'],st=240/CRATE.MX.bpm/16,q=2**(((p.off||0)+(p.ct||0)/100)/12);
      return {{st,q,src:__src.map(x=>({{at:(x.when-t0)/st,rate:x.rate,from:x.from}}))}}}})()""")
    st, q, src = got["st"], got["q"], sorted(got["src"], key=lambda x: x["at"])[:3]
    assert len(src) == 3, got
    assert [round(x["at"], 3) for x in src] == [0, 2, 4]                            # the area's first step, and its end
    assert [x["rate"] for x in src] == pytest.approx([q, q * 2 ** (2 / 12), q], rel=1e-4)
    assert src[1]["from"] == pytest.approx(src[0]["from"] + 2 * st * q, abs=2e-3)    # going on from where it had got to
    assert src[2]["from"] == pytest.approx(src[1]["from"] + 2 * st * q * 2 ** (2 / 12), abs=2e-3)
    page.evaluate("CRATE.mxPlay(false)")


def test_hold_sustains_without_a_library_loop(site, page):
    """∞ hold on a sample the library found no seamless loop for: a held hit still lasts until the next one (here the
    whole 4-bar cycle), going round a crossfaded loop of the piece it plays (inside your trim, after its attack), and
    it still sounds near the end of the hold; reversed too. A sketchpad lane offers hold for such a sample as well."""
    r = subprocess.run([sys.executable, "-c", STEM_SONGS], env=site["env"], capture_output=True, text=True)
    assert "STEMS OK" in r.stdout, r.stderr[-2000:]
    page.evaluate("localStorage.removeItem('dcStems')")
    page.reload()
    page.wait_for_function("typeof st!=='undefined'&&!!(window.CRATE&&CRATE.MX&&CRATE.mxRoll)", timeout=30000)
    page.click("#tabM")
    page.wait_for_selector("#mxall")
    sid = _keys_shot(page)
    i = page.evaluate(f"byPath.get(CRATE.MX.slots['{sid}'].sample)")
    page.evaluate(f"delete CRATE.LOOPS[{i}]")                                # (no seamless loop in the library)
    page.evaluate(f"""(()=>{{const p=CRATE.MX.slots['{sid}'];p.n=4;p.steps=[0];p.hold=true;p.every=1;p.trim=[0.1,0.25];p.pr=[];p.back=false;}})()""")
    js = f"""async back=>{{const p=CRATE.MX.slots['{sid}'];p.back=back;p._next=null;const got=[],mk=AC.createBufferSource.bind(AC);
      AC.createBufferSource=()=>{{const s=mk(),sa=s.start.bind(s),so=s.stop.bind(s),x={{}};got.push(x);
        s.start=(w,...a)=>{{Object.assign(x,{{when:w,from:a[0]||0,buf:s.buffer,rate:s.playbackRate.value,loop:s.loop,ls:s.loopStart,le:s.loopEnd}});return sa(w,...a)}};
        s.stop=w=>{{if(x.stop==null)x.stop=w;return so(w)}};return s}};
      CRATE.mxPlay(false);CRATE.mxPlay(true);await new Promise(r=>setTimeout(r,500));AC.createBufferSource=mk;CRATE.mxPlay(false);
      const h=got.find(x=>x.buf&&x.stop!=null&&x.when!=null);if(!h)return null;
      const d=p.buf.duration,[a,b]=p.trim,hold=x=>x.stop-x.when;
      // the hit as it was scheduled, rendered offline: its level over the last half second before the fade
      const sr=h.buf.sampleRate,T=hold(h),ctx=new OfflineAudioContext(1,Math.ceil(T*sr),sr),s=ctx.createBufferSource();
      s.buffer=h.buf;s.playbackRate.value=h.rate;s.loop=h.loop;s.loopStart=h.ls;s.loopEnd=h.le;s.connect(ctx.destination);s.start(0,h.from);
      const y=(await ctx.startRendering()).getChannelData(0),rms=(t0,t1)=>{{let q=0,n=0;for(let k=Math.floor(t0*sr);k<Math.floor(t1*sr);k++){{q+=y[k]*y[k];n++}}return Math.sqrt(q/n)}};
      return {{hold:T,loop:h.loop,ls:h.ls,le:h.le,from:h.from,piece:[back?(1-b)*d:a*d,back?(1-a)*d:b*d],dur:(b-a)*d/h.rate,
        start:rms(0.02,0.3),end:rms(T-0.8,T-0.3)}}}}"""
    for back in (False, True):
        got = page.evaluate(js, back)
        assert got, back
        assert abs(got["hold"] - 4 * 2.4) < 0.1 and got["dur"] < 4 * 2.4 / 2, got       # held far past the piece's own end
        lo, hi = got["piece"]
        assert got["loop"] and lo + 0.02 < got["ls"] < got["le"] <= hi + 1e-3, got     # round a loop inside the piece, after its attack
        assert got["end"] > 0.1 * got["start"] and got["end"] > 1e-3, got             # still sounding near the end
    page.evaluate(f"CRATE.skAdd({i})")                                          # the sketchpad: hold offered, and it loops
    page.wait_for_function("SK.lanes.length&&SK.lanes[SK.lanes.length-1].state==='ok'", timeout=120000)
    page.evaluate("(()=>{const l=SK.lanes[SK.lanes.length-1];l.more=true;CRATE.drawSK()})()")
    page.locator("[data-skhold]").last.click()
    assert page.evaluate("(()=>{const l=SK.lanes[SK.lanes.length-1];const h=CRATE.laneHold(l);return l.hold&&!!h&&h.b>h.a&&!h.lib})()")
    # the page chooses the seam as a render does (loopfind.seam_loop): the same loop on the same piece
    from digitalcrate.loopfind import seam_loop
    t = np.arange(int(1.7 * SR)) / SR
    y = ((np.sin(2 * np.pi * 196 * t) * np.exp(-0.8 * t) + 0.05 * np.random.default_rng(3).standard_normal(len(t)))
         * np.minimum(1, t / 0.02)).astype(np.float32)
    got = page.evaluate("""y=>{const b=new AudioBuffer({length:y.length,sampleRate:%d,numberOfChannels:1});b.copyToChannel(Float32Array.from(y),0);
      return [CRATE.seamLoop(b,0,b.duration),CRATE.seamLoop(b,0.1,1.1)]}""" % SR, y.tolist())
    for g, (lo, hi) in zip(got, ((0, None), (int(0.1 * SR), int(1.2 * SR)))):
        w = seam_loop(y, SR, lo, hi)
        assert g["a"] == pytest.approx(w["start"], abs=1e-6) and g["b"] == pytest.approx(w["end"], abs=1e-6) and g["xf"] == pytest.approx(w["xf"], abs=1e-6)


def test_the_mixer_port_matches_the_page(page):
    """digitalcrate.mixfx against the page's own audio graph, rendered offline in the browser: a channel made by
    BLEND.mkChain with harmonics (driven, then the octave), a bass ducked by a drums channel, and the master chain.
    The same test signals are made on both sides."""
    from digitalcrate import mixfx
    js = """async ({kind}) => {
      const sr = 44100, n = sr * 2, ctx = new OfflineAudioContext(1, n, sr);
      const tone = (f, a, from, to) => { const b = new Float32Array(n); for (let i = Math.floor(from * sr); i < Math.floor(to * sr); i++) b[i] = a * Math.sin(2 * Math.PI * f * i / sr); return b; };
      const add = (...xs) => { const o = new Float32Array(n); xs.forEach(x => { for (let i = 0; i < n; i++) o[i] += x[i]; }); return o; };
      const src = d => { const b = ctx.createBuffer(1, n, sr); b.copyToChannel(d, 0); const s = ctx.createBufferSource(); s.buffer = b; s.start(); return s; };
      const BL = window.BLEND, base = { gain: 1, eq: [0, 0, 0], send: 0, fb: 0.35, harm: 0, hk: 'drive', rev: 0, delay: 0.1, key: false, duck: 0 };
      if (kind === 'drive' || kind === 'oct') {
        const x = add(tone(70, 0.2, 0, 1), tone(180, 0.1, 0.5, 2), tone(90, 0.02, 1, 2));
        const c = BL.mkChain(ctx, ctx.destination, BL.duckBus(ctx));
        src(x).connect(c.in);
        BL.applyChain(c, { ...base, harm: 0.6, hk: kind }, 0);
        return Array.from((await ctx.startRendering()).getChannelData(0));
      }
      if (kind === 'duck') {
        const bus = BL.duckBus(ctx), sink = ctx.createGain(); sink.gain.value = 0; sink.connect(ctx.destination);
        const drums = BL.mkChain(ctx, sink, bus), bass = BL.mkChain(ctx, ctx.destination, bus);
        src(add(tone(55, 0.5, 0.3, 0.5), tone(55, 0.5, 0.9, 1.1), tone(55, 0.03, 1.5, 1.7))).connect(drums.in);
        src(add(tone(70, 0.25, 0, 2), tone(700, 0.1, 0, 2))).connect(bass.in);
        BL.applyChain(drums, { ...base, key: true }, 0);
        BL.applyChain(bass, { ...base, duck: 9 }, 0);
        return Array.from((await ctx.startRendering()).getChannelData(0));
      }
      const chain = await window.CRATE.masterChain(ctx);
      src(add(tone(200, 0.6, 0.2, 0.8), tone(200, 0.05, 0.8, 1.4), tone(3000, 0.9, 1.4, 1.7))).connect(chain.in);
      chain.out.connect(ctx.destination);
      return Array.from((await ctx.startRendering()).getChannelData(0));
    }"""
    sr = 44100
    n = sr * 2
    i = np.arange(n)
    def tone(f, a, lo, hi):
        b = np.zeros(n); s = slice(int(lo * sr), int(hi * sr)); b[s] = a * np.sin(2 * np.pi * f * i[s] / sr)
        return b
    near = lambda got, want, frm, tol: float(np.abs(np.asarray(got)[frm:] - want[frm:]).max()) < tol * float(np.abs(want[frm:]).max())
    settle = int(0.3 * sr)                                                  # (the page eases its settings in over the first moments)
    x = tone(70, 0.2, 0, 1) + tone(180, 0.1, 0.5, 2) + tone(90, 0.02, 1, 2)
    for kind in ("drive", "oct"):
        got = page.evaluate(js, {"kind": kind})
        want = x + 0.6 * mixfx.harm_path(x, sr, kind)
        assert near(got, want, settle, 0.02), kind
    got = page.evaluate(js, {"kind": "duck"})
    key = tone(55, 0.5, 0.3, 0.5) + tone(55, 0.5, 0.9, 1.1) + tone(55, 0.03, 1.5, 1.7)
    bass = tone(70, 0.25, 0, 2) + tone(700, 0.1, 0, 2)
    want = mixfx.duck(bass, key, sr, 9)
    assert near(got, want, settle, 0.02) and float(np.abs(want - bass)[settle:].max()) > 0.05   # (and it did duck)
    got = np.asarray(page.evaluate(js, {"kind": "master"}))
    m = tone(200, 0.6, 0.2, 0.8) + tone(200, 0.05, 0.8, 1.4) + tone(3000, 0.9, 1.4, 1.7)
    want = mixfx.master(m / mixfx.MASTER_LEVEL, sr)                         # (masterChain is the chain without the mixer's own level)
    env = lambda v: np.sqrt(np.convolve(np.asarray(v) ** 2, np.ones(441) / 441, "same"))
    a, b = env(got), env(want)
    loud = b > 0.01
    assert float(np.abs(20 * np.log10(a[loud] / b[loud])).max()) < 0.5       # the same level all the way through
    assert near(got, want, 0, 0.06)


def test_a_drum_rack_track(site, page):
    """A drum rack track: added from the add-slot select, it is dealt a kit from one song's drum hits with no steps
    (you place them) and plays its pads on the mixer's clock. Edit opens the pads' grid below the row (it stays open while the
    track's own controls are used): steps, softer hits, a pad's mute, level and die, adding and removing pads. The
    cycle can be 1, 2 or 4 bars. Snapshots, undo, duplicate, the track's die (your pattern stays) and a reload keep it;
    the row is no taller than any other track."""
    _mixer(site, page)
    page.set_viewport_size({"width": 1280, "height": 800})
    n0 = page.evaluate("CRATE.MX.order.length")
    add_track(page, "rack")
    ready = "(p=>p&&p.pads&&p.pads.length&&p._ready&&!p._loading&&p.pads.every(x=>x._buf))"
    page.wait_for_function(f"CRATE.MX.order.length==={n0 + 1}&&{ready}(CRATE.MX.slots[CRATE.MX.order.at(-1)])", timeout=60000)
    rid = page.evaluate("CRATE.MX.order.at(-1)")
    row, slot = f'[data-mxrow="{rid}"]', f"CRATE.MX.slots['{rid}']"
    assert page.evaluate(f"CRATE.MX.roles['{rid}']") == "rack" and page.inner_text(f"{row} .trname").strip() == "Drum rack"
    assert page.evaluate(f"!/{EMOJI}/u.test(document.querySelector('{row}').textContent)")
    assert _box(page, row)["b"] - _box(page, row)["t"] <= 122 and round(_box(page, f"{row} .mxrklane")["b"] - _box(page, f"{row} .mxrklane")["t"]) == 58
    assert page.evaluate("document.documentElement.scrollWidth<=innerWidth")
    pads = page.evaluate(f"{slot}.pads.map(x=>[x.kind,x.steps.length,x.sample])")
    assert 1 <= len(pads) <= 6 and not any(n for _, n, _ in pads) and len({s for _, _, s in pads}) == len(pads)
    page.evaluate(f"{slot}.pads.forEach((x,j)=>x.steps=[2*j,8+j])")                 # (beats placed)
    assert page.evaluate("Object.keys(CRATE.mxState().slots)").count(rid) == 0         # the server's fitting never sees it
    # it plays: each pad's hits start on its steps of the mixer's clock
    page.wait_for_function("CRATE.MX.on")
    _rates(page)
    page.wait_for_function(f"__src.filter(x=>{slot}.pads.some(q=>q._buf===x.buf)).length>=3", timeout=20000)
    off = page.evaluate(f"""(()=>{{const MX=CRATE.MX,p=MX.slots['{rid}'],st=240/MX.bpm/16;
      return __src.filter(x=>p.pads.some(q=>q._buf===x.buf)).map(x=>{{const q=p.pads.find(q=>q._buf===x.buf),k=(x.when-MX.t0)/st;
        return [Math.abs(k-Math.round(k))<0.02, q.steps.includes(((Math.round(k)%(16*p.n))+16*p.n)%(16*p.n))]}})}})()""")
    assert off and all(a and b for a, b in off)
    # the pads' grid
    page.click(f"{row} button[data-rkedit]")
    page.wait_for_selector(".mxrkbox")
    free = page.evaluate(f"[...Array(16).keys()].find(k=>!{slot}.pads[0].steps.includes(k))")
    step = f'[data-rkstep="{rid}:0:{free}"]'
    page.click(step)
    assert page.evaluate(f"{slot}.pads[0].steps.includes({free})") and "on" in page.get_attribute(step, "class")
    page.keyboard.down("Shift"); page.click(step); page.keyboard.up("Shift")
    assert page.evaluate(f"{slot}.pads[0].vel[{free}]") == 0.6 and "v2" in page.get_attribute(step, "class")
    page.click(step)
    assert not page.evaluate(f"{slot}.pads[0].steps.includes({free})||{free} in ({slot}.pads[0].vel||{{}})")
    page.click(f"{row} [data-mxsolo]"); page.click(f"{row} [data-mxsolo]")              # the track's own controls leave the grid open
    assert page.locator(".mxrkbox").count() == 1
    page.click(f'[data-rkmute="{rid}:0"]')
    assert page.evaluate(f"{slot}.pads[0].mute") is True and page.locator(f"{row} .mxrkr.muted").count() == 1
    page.click(f'[data-rkmute="{rid}:0"]')
    n = len(pads)
    page.fill("#rkq", pads[0][0])                                                     # + pad: search by the kind of drum
    page.wait_for_selector("[data-rkadd]")
    assert page.evaluate("document.activeElement&&document.activeElement.id") == "rkq"   # typing keeps its place
    page.click("[data-rkadd]")
    page.wait_for_function(f"{slot}.pads.length==={n + 1}&&{slot}.pads.every(x=>x._buf)", timeout=30000)
    assert page.evaluate(f"{slot}.pads[{n}].steps.length") == 0                      # a second pad of a kind comes without a pattern
    pre = page.evaluate(f"{slot}.pads[{n}].sample")
    page.click(f'[data-rkswap="{rid}:{n}"]')                                          # a pad's own die: another hit of its kind
    assert page.locator(f'[data-rkswap="{rid}:0"].trdie, [data-rkout="{rid}:0"].trdie').count() == 2   # the dice look and tilt like every other die
    page.wait_for_function(f"{slot}.pads.every(x=>x._buf)", timeout=30000)
    assert len(set(page.evaluate(f"{slot}.pads.map(x=>x.sample)"))) == n + 1
    page.click(f'[data-mxhist="{rid}:-1"]')                                          # ↶ undoes the roll, as for any die
    page.wait_for_function(f"{slot}.pads[{n}].sample==={pre!r}&&{slot}.pads.every(x=>x._buf)", timeout=30000)
    page.click(f'[data-rkrm="{rid}:{n}"]')
    assert page.evaluate(f"{slot}.pads.length") == n
    before = page.evaluate(f"{slot}.pads[0].sample")
    page.click(f'[data-rkout="{rid}:0"]')                                             # the other die: a hit from another song
    page.wait_for_function(f"{slot}.pads[0].sample!=={before!r}||/in other songs/.test(document.getElementById('toast').textContent)", timeout=10000)
    assert not page.evaluate("document.getElementById('toast').hidden")               # either way it says what happened
    page.wait_for_function(f"{slot}.pads.every(x=>x._buf)", timeout=30000)
    assert "other song" in page.get_attribute(f'[data-rkout="{rid}:0"]', "title")
    page.click(f'[data-rkpe="{rid}:0"]')                                              # tune: semitones and the cents between
    for sel, v in ((f'[data-rktune="{rid}:0"]:not([data-fine])', "2"), (f'[data-rktune="{rid}:0"][data-fine]', "-25")):
        page.fill(sel, v); page.dispatch_event(sel, "input"); page.dispatch_event(sel, "change")
    assert page.evaluate(f"{slot}.pads[0].tune") == 1.75 and "+2 st −25 ct" in page.inner_text(".mxrkpe")
    page.fill(f'[data-rktune="{rid}:0"]:not([data-fine])', "0"); page.dispatch_event(f'[data-rktune="{rid}:0"]:not([data-fine])', "input")
    assert page.evaluate(f"{slot}.pads[0].tune") == -0.25
    page.evaluate(f"delete {slot}.pads[0].tune"); page.click(f'[data-rkpe="{rid}:0"]')
    before = page.evaluate(f"{slot}.pads[0].steps")
    set_sknum(page, "rklen", rid, 2)                                  # twice as long: the pattern comes round again
    assert page.evaluate(f"{slot}.pads[0].steps") == before + [s + 16 for s in before] and page.evaluate(f"{slot}.n") == 2
    set_sknum(page, "rklen", rid, 1)
    assert page.evaluate(f"{slot}.pads[0].steps") == before
    # snapshots, undo
    page.click("#sncap"); page.wait_for_function("CRATE.MX.snaps.length===1&&CRATE.MX.snapSel===0")
    page.click(step)
    page.click("#sncap"); page.wait_for_function("CRATE.MX.snaps.length===2&&CRATE.MX.snapSel===1")
    assert page.evaluate(f"[CRATE.MX.snaps[0].slots['{rid}'].pads[0].steps.includes({free}),CRATE.MX.snaps[1].slots['{rid}'].pads[0].steps.includes({free})]") == [False, True]
    page.evaluate("CRATE.mxPlay(false)")
    page.click('[data-sn="0"]')
    page.wait_for_function(f"CRATE.MX.snapSel===0&&{ready}({slot})&&!{slot}.pads[0].steps.includes({free})", timeout=60000)
    page.wait_for_timeout(800)                                                        # (changes within a moment of each other are one undo step)
    page.click(step)
    assert page.evaluate(f"{slot}.pads[0].steps.includes({free})")
    page.wait_for_timeout(800)
    page.keyboard.press("Meta+z")
    page.wait_for_function(f"{slot}&&{slot}.pads&&!{slot}.pads[0].steps.includes({free})", timeout=30000)
    # the track's die: other sounds, every beat you placed stays where it is on a pad of its kind; the rest come empty
    page.wait_for_function(f"{ready}({slot})", timeout=30000)
    page.evaluate(f"{slot}.pads.forEach((x,j)=>{{x.steps=j?[]:[1,7];x.vel=j?{{}}:{{7:0.5}}}})")
    kind0 = page.evaluate(f"{slot}.pads[0].kind")
    page.evaluate(f"window._rsince={slot}.since")
    page.click(f"{row} [data-mxroll]")
    page.wait_for_function(f"{ready}({slot})&&{slot}.since!==window._rsince", timeout=60000)
    placed = page.evaluate(f"{slot}.pads.filter(x=>x.steps.length).map(x=>[x.kind,x.steps,x.vel])")
    assert placed == [[kind0, [1, 7], {"7": 0.5}]]
    # duplicate: a rack of its own
    _more(page, rid); page.click(f"{row} .trmenu [data-mxdup]")
    page.wait_for_function(f"CRATE.MX.order.length==={n0 + 2}")
    did = page.evaluate(f"CRATE.MX.order[CRATE.MX.order.indexOf('{rid}')+1]")
    page.evaluate(f"CRATE.MX.slots['{did}'].pads[0].steps=[2]")
    assert page.evaluate(f"{slot}.pads.find(x=>x.kind==='{kind0}').steps.join()") == "1,7"
    page.click(f'[data-mxrow="{did}"] [data-mxshut]')
    page.wait_for_function(f"CRATE.MX.order.length==={n0 + 1}")
    # a reload brings it back
    keep = page.evaluate(f"JSON.stringify({slot}.pads.map(x=>[x.sample,x.steps,x.kind]))")
    page.evaluate("CRATE.mxSave&&CRATE.mxSave()")
    page.reload()
    page.wait_for_function(f"typeof st!=='undefined'&&st.tab==='M'&&CRATE.MX.slots['{rid}']&&{ready}({slot})", timeout=60000)
    assert page.evaluate(f"JSON.stringify({slot}.pads.map(x=>[x.sample,x.steps,x.kind]))") == keep
    assert page.inner_text(f"{row} .trname").strip() == "Drum rack"


def test_a_drum_rack_takes_a_sketchs_drum_lane(site, page):
    """Edit's "from a sketch" lists the saved sketches that have a drum lane and copies one in: its pads, their steps
    (softer hits kept), levels and mutes, and its length; its swing and humanize, and each pad's name, flams, trim,
    tune, decay, choke group and takes (their order, seed and pins)."""
    _mixer(site, page)
    paths = page.evaluate("S.filter(s=>s[F.cat]==='Percussion'&&s[F.kind]==='oneshot').slice(0,3).map(s=>s[F.path])")
    assert len(paths) == 3
    steps = lambda on: [(0.5 if k == 2 else 1) if k in on else 0 for k in range(32)]
    lane = dict(type="drums", bars=2, swing=0.25, human=0.5,
                pads=[dict(path=paths[0], steps=steps({0, 2, 16}), db=-3, mute=False, label="Boom", flams=[1 if k == 16 else 0 for k in range(32)],
                           start=0.01, end=0.3, tune=-2, decay=0.4, choke=1),
                      dict(path=paths[1], steps=steps({4}), db=0, mute=True, takes=[paths[2]], order="shuffle", seed=5,
                           pins=[2 if k == 4 else 0 for k in range(32)])])
    page.evaluate("l=>CRATE.api('api/sketch/save',{name:'Unit beat',state:{key:null,bpm:100,lanes:[l,{path:'x.wav'}]}})", lane)
    page.evaluate("l=>CRATE.api('api/sketch/save',{name:'Unit no drums',state:{key:null,bpm:100,lanes:[{path:'x.wav'}]}})", lane)
    n0 = page.evaluate("CRATE.MX.order.length")
    add_track(page, "rack")
    page.wait_for_function(f"CRATE.MX.order.length==={n0 + 1}&&(p=>p&&p.pads&&p._ready)(CRATE.MX.slots[CRATE.MX.order.at(-1)])", timeout=60000)
    rid = page.evaluate("CRATE.MX.order.at(-1)")
    slot = f"CRATE.MX.slots['{rid}']"
    page.click(f'[data-mxrow="{rid}"] button[data-rkedit]')
    page.wait_for_selector(f'[data-rksk="{rid}"]', timeout=20000)
    names = page.evaluate(f"[...document.querySelector('[data-rksk=\"{rid}\"]').options].map(o=>o.textContent)")
    assert names[0] == "from a sketch…" and "Unit beat" in names and "Unit no drums" not in names   # (other tests' sketches may be listed too)
    page.select_option(f'[data-rksk="{rid}"]', label="Unit beat")
    page.wait_for_function(f"{slot}.pads.length===2&&{slot}.pads.every(x=>x._buf)", timeout=30000)
    got = page.evaluate(f"[{slot}.n,{slot}.title,{slot}.pads.map(x=>[x.sample,x.steps,x.vel,x.db,x.mute])]")
    assert got == [2, "Unit beat", [[paths[0], [0, 2, 16], {"2": 0.5}, -3, False], [paths[1], [4], {}, 0, True]]]
    more = page.evaluate(f"[{slot}.swing,{slot}.human,!!{slot}.seed,CRATE.rackPads({slot})]")
    assert more[:3] == [0.25, 0.5, True]
    a, b = more[3]
    assert [a["label"], a["flam"], a["start"], a["end"], a["tune"], a["decay"], a["choke"]] == ["Boom", [16], 0.01, 0.3, -2, 0.4, 1]
    assert [b["takes"], b["order"], b["seed"], b["pins"]] == [[paths[2]], "shuffle", 5, {"4": 2}] and "label" not in b
    assert page.inner_text(f'[data-mxrow="{rid}"] .mxrkl') == "Boom"
    assert page.locator(f'[data-mxrow="{rid}"] .mxrkr').count() == 2
    page.evaluate("Promise.all(['Unit beat','Unit no drums'].map(n=>CRATE.api('api/sketch/delete',{name:n})))")


def _rack(page, beats=True):
    """A drum rack track added to the mixer, dealt and loaded; beats: with the starter pattern (as ✨ starter writes
    it), since a dealt rack comes without steps. -> (its slot id, row selector, slot expression)"""
    n0 = page.evaluate("CRATE.MX.order.length")
    add_track(page, "rack")
    page.wait_for_function(f"CRATE.MX.order.length==={n0 + 1}&&{RACK_READY}(CRATE.MX.slots[CRATE.MX.order.at(-1)])", timeout=60000)
    rid = page.evaluate("CRATE.MX.order.at(-1)")
    if beats:
        page.evaluate("""rid=>{const p=CRATE.MX.slots[rid],seen=new Set();p.pads.forEach(x=>{Object.assign(x,seen.has(x.kind)?{steps:[],vel:{}}:CRATE.rkStarter(x.kind,p.n||1));seen.add(x.kind)});
          CRATE.mxSave();return CRATE.mxSync()}""", rid)
        page.wait_for_function(f"{RACK_READY}(CRATE.MX.slots['{rid}'])", timeout=30000)
    return rid, f'[data-mxrow="{rid}"]', f"CRATE.MX.slots['{rid}']"


RACK_READY = "(p=>p&&p.pads&&p.pads.length&&p._ready&&!p._loading&&p.pads.every(x=>x._buf&&(x._tkk||'')===(x.takes||[]).join('|')))"


def test_a_drum_rack_shows_where_it_is_playing(site, page):
    """While the mashup plays, a white line crosses a rack's lane over its steps (not its pad names) once a pass of its
    cycle, and the same line runs through each pad's row of the Edit grid; stopped, it is gone."""
    _mixer(site, page)
    page.set_viewport_size({"width": 1280, "height": 800})
    rid, row, slot = _rack(page)
    page.click(f"{row} button[data-rkedit]")
    line = f"{row} .mxrklane .mxrkph"
    page.evaluate("CRATE.mxPlay(false)")                                       # (a new rack starts the mashup playing)
    assert page.locator(line).count() == 1 and not page.locator(line).is_visible()
    page.evaluate("CRATE.mxPlay(true)")
    page.wait_for_function(f"getComputedStyle(document.querySelector('{line}')).display==='block'", timeout=10000)
    where = lambda: page.evaluate(f"""(()=>{{const l=document.querySelector('{row} .mxrklane').getBoundingClientRect(),
        i=document.querySelector('{line}').getBoundingClientRect(),c=document.querySelector('{row} .mxrkr i').getBoundingClientRect();
        return [i.left+1,c.left,l.right,+getComputedStyle(document.querySelector('{line}')).getPropertyValue('--x')]}})()""")
    x0, first, right, f0 = where()
    assert first - 2 <= x0 <= right + 1                                       # over the steps, never the names
    page.wait_for_timeout(400)
    x1, _, _, f1 = where()
    assert f1 != f0                                                           # it moves
    t = page.evaluate(f"(()=>{{const MX=CRATE.MX,d=(MX.slots['{rid}'].n||1)*240/MX.bpm,e=AC.currentTime-MX.t0;return ((e%d)+d)%d/d}})()")
    assert abs(t - page.evaluate(f"+getComputedStyle(document.querySelector('{line}')).getPropertyValue('--x')")) < 0.08   # where the clock is
    grid = page.locator(f'[data-rkbox="{rid}"] .mxrksteps .mxrkph')
    assert grid.count() == page.evaluate(f"{slot}.pads.length") and grid.first.is_visible()   # in the Edit grid too
    page.evaluate("CRATE.mxPlay(false)")
    page.wait_for_function(f"!document.querySelector('{line}')||getComputedStyle(document.querySelector('{line}')).display==='none'")


def test_a_drum_rack_names_its_pads_and_grows_taller(site, page):
    """Each pad's row in the lane is named at its left (its kind, or the name you give it in Edit) in its kind's color,
    the same in the Edit grid. ↕ makes the lane taller: a row a pad big enough to click its steps there (and a name to
    hear it); the default stays within the track height. Names and the taller lane are saved."""
    _mixer(site, page)
    page.set_viewport_size({"width": 1280, "height": 800})
    rid, row, slot = _rack(page)
    kinds = page.evaluate(f"{slot}.pads.map(x=>x.kind)")
    assert page.evaluate(f"[...document.querySelectorAll('{row} .mxrkl')].map(e=>e.textContent)") == kinds
    assert page.evaluate(f"!/{EMOJI}/u.test(document.querySelector('{row}').textContent)")
    lane = f"{row} .mxrklane"
    assert _box(page, row)["b"] - _box(page, row)["t"] <= 122 and round(_box(page, lane)["b"] - _box(page, lane)["t"]) == 58
    assert page.evaluate(f"parseFloat(getComputedStyle(document.querySelector('{row} .mxrkl')).fontSize)") >= (8 if len(kinds) <= 6 else 4)
    col = page.evaluate(f"[...document.querySelectorAll('{row} .mxrkl')].map(e=>getComputedStyle(e).color)")
    assert len(set(col)) == len(set(kinds))                                   # a color a kind
    on = page.evaluate(f"(()=>{{const i=document.querySelector('{row} .mxrkr i.on');return getComputedStyle(i).backgroundColor}})()")
    assert on == col[0]                                                       # its hits in its color too
    # a name of your own, from the Edit grid
    page.click(f"{row} button[data-rkedit]")
    page.fill(f'[data-rklabel="{rid}:0"]', "Boom")
    page.dispatch_event(f'[data-rklabel="{rid}:0"]', "change")
    assert page.evaluate(f"{slot}.pads[0].label") == "Boom" and page.inner_text(f"{row} .mxrkl") == "Boom"
    assert page.evaluate(f"CRATE.rackPads({slot})[0].label") == "Boom" and page.evaluate(f"CRATE.rackPads({slot})[1].label") is None
    page.fill(f'[data-rklabel="{rid}:0"]', "")                                # empty: its kind again
    page.dispatch_event(f'[data-rklabel="{rid}:0"]', "change")
    assert page.evaluate(f"{slot}.pads[0].label") is None and page.inner_text(f"{row} .mxrkl") == kinds[0]
    page.fill(f'[data-rklabel="{rid}:1"]', "Crack")
    page.dispatch_event(f'[data-rklabel="{rid}:1"]', "change")
    page.click(f"{row} button[data-rkedit]")                                  # (Edit closed)
    # taller: a row a pad, its steps clicked in the lane
    page.click(f'{row} [data-rktall="{rid}"]')
    assert page.evaluate(f"{slot}.tall") is True and page.get_attribute(f'{row} [data-rktall="{rid}"]', "aria-pressed") == "true"
    rows = page.evaluate(f"[...document.querySelectorAll('{row} .mxrkr')].map(e=>e.getBoundingClientRect().height)")
    assert len(rows) == len(kinds) and all(16 <= h <= 20 for h in rows), rows
    free = page.evaluate(f"[...Array(16).keys()].find(k=>!{slot}.pads[0].steps.includes(k))")
    cell = f'{row} .mxrklane [data-rkstep="{rid}:0:{free}"]'
    page.click(cell)
    assert page.evaluate(f"{slot}.pads[0].steps.includes({free})") and page.locator(".mxrkbox").count() == 0   # (Edit stays shut)
    page.click(cell, modifiers=["Shift"])
    assert page.evaluate(f"{slot}.pads[0].vel[{free}]") == 0.6
    page.click(cell, modifiers=["Alt"])
    assert page.evaluate(f"{slot}.pads[0].flam") == [free] and "flam" in page.get_attribute(cell, "class")
    page.hover(cell); page.mouse.wheel(0, 100)                                 # scroll: a tenth softer
    page.wait_for_function(f"{slot}.pads[0].vel[{free}]===0.5")
    _rates(page)
    page.click(f'{row} .mxrklane [data-rkplay="{rid}:1"]')                    # its name: hear it
    page.wait_for_function(f"__src.some(x=>x.buf==={slot}.pads[1]._buf)")
    page.click(cell)
    assert not page.evaluate(f"{slot}.pads[0].steps.includes({free})||({slot}.pads[0].flam||[]).includes({free})")
    assert page.evaluate("document.documentElement.scrollWidth<=innerWidth")
    # saved, and back after a reload
    page.evaluate("CRATE.mxSave()")
    page.reload()
    page.wait_for_function(f"typeof st!=='undefined'&&st.tab==='M'&&{RACK_READY}({slot})", timeout=60000)
    assert page.evaluate(f"[{slot}.tall,{slot}.pads[1].label]") == [True, "Crack"]
    assert page.evaluate(f"[...document.querySelectorAll('{row} .mxrkl')].map(e=>e.textContent)")[1] == "Crack"
    assert _box(page, lane)["b"] - _box(page, lane)["t"] > 58
    page.click(f'{row} [data-rktall="{rid}"]')                                # shorter again: the usual height
    assert round(_box(page, lane)["b"] - _box(page, lane)["t"]) == 58 and page.evaluate(f"{slot}.tall") is None


def test_a_drum_rack_plays_swing_flams_and_takes(site, page):
    """The rack plays as the drum lane does: swing moves every other 16th late, a flam is a second, softer source 20 ms
    before the hit, a pad's takes go round hit by hit; the page's schedule is the server's (stems.rack_hits), humanize
    included; a rack goes through Glue with the drums."""
    from digitalcrate import stems
    _mixer(site, page)
    rid, row, slot = _rack(page)
    found = None
    for p in page.evaluate("S.filter(s=>s[F.cat]==='Percussion'&&s[F.kind]==='oneshot').map(s=>s[F.path])"):
        t = json.loads(urllib.request.urlopen(site["base"] + "api/drums/takes?path=" + urllib.parse.quote(p), timeout=30).read())
        if t["takes"]:
            found = p
            break
    assert found
    page.evaluate(f"""(()=>{{const p={slot};p.pads.forEach((x,j)=>{{x.mute=j>0}});Object.assign(p.pads[0],{{sample:{json.dumps(found)},steps:[0,3,4,8,12],vel:{{}},_buf:null}});
      ['takes','flam','pins'].forEach(k=>delete p.pads[0][k]);p.n=1;p.every=1;CRATE.mxSync()}})()""")
    page.wait_for_function(f"{RACK_READY}({slot})", timeout=30000)
    # swing, its number in Edit (a drag number, as the other tracks' are: typed here)
    page.click(f"{row} button[data-rkedit]")
    swing = f'.mxrkbox [data-v="{rid}:rkswing"]'
    page.click(swing)
    page.fill(f"{swing} input", "50")
    page.press(f"{swing} input", "Enter")
    assert page.evaluate(f"{slot}.swing") == 0.5
    # a flam on step 4 (Alt-click in the grid)
    page.click(f'[data-rkstep="{rid}:0:4"]', modifiers=["Alt"])
    assert page.evaluate(f"{slot}.pads[0].flam") == [4]
    # takes: the pad's settings, then "takes"
    page.click(f'[data-rkpe="{rid}:0"]')
    page.click(f'[data-rktakes="{rid}:0"]')
    page.wait_for_function(f"{slot}.pads[0].takes&&{slot}.pads[0].takes.length&&{RACK_READY}({slot})", timeout=30000)
    nt = page.evaluate(f"{slot}.pads[0].takes.length") + 1
    assert page.locator(f'[data-rktkplay^="{rid}:0:"]').count() == nt
    _rates(page)
    t_from = page.evaluate("AC.currentTime+0.35")                               # (what was scheduled before the changes is past)
    page.wait_for_function(f"__src.filter(x=>x.when>{t_from}&&[{slot}.pads[0]._buf,...{slot}.pads[0]._tk.map(t=>t.buf)].includes(x.buf)).length>=12", timeout=30000)
    got = page.evaluate(f"""(()=>{{const MX=CRATE.MX,p={slot},x=p.pads[0],st=240/MX.bpm/16,bufs=[x._buf,...x._tk.map(t=>t.buf)];
      return __src.filter(s=>s.when>{t_from}&&bufs.includes(s.buf)).map(s=>[(s.when-MX.t0)/st,bufs.indexOf(s.buf)])}})()""")
    frac = lambda k: k - int(k + 1e-6)
    steps = {}
    for k, w in got:
        if abs(frac(k)) < 0.01 or abs(frac(k) - 1) < 0.01:
            s = round(k) % 16
            assert s in (0, 4, 8, 12), got                                   # the even 16ths on the grid
            steps.setdefault(s, []).append((round(k), w))
        elif abs(frac(k) - 0.5) < 0.01:
            assert round(k - 0.5) % 16 == 3, got                             # the odd one half a step late
        else:
            st_ = 240 / page.evaluate("CRATE.MX.bpm") / 16
            assert abs((k - round(k)) * st_ + 0.02) < 0.002 and round(k) % 16 == 4, got   # the flam's grace hit
    assert any(round(k) % 16 == 4 and abs((k - round(k)) * 240 / page.evaluate("CRATE.MX.bpm") / 16 + 0.02) < 0.002 for k, _ in got)
    hits = sorted(x for v in steps.values() for x in v)
    assert len({w for _, w in hits}) == nt                                    # every take is heard
    plan = page.evaluate(f"[...Array(32).keys()].map(k=>CRATE.rkPlan({slot},k,0.15).filter(h=>!h.grace&&h.j===0).map(h=>h.w))")
    seq = [w for ws in plan for w in ws]
    assert seq[:nt] == list(range(nt)) and all(a != b for a, b in zip(seq, seq[1:]))   # in turn: main, take 2…
    # the page's schedule is the server's, humanize, pins and a shuffle included
    page.evaluate(f"(()=>{{const p={slot};p.human=0.7;p.seed=4242;p.pads[0].pins={{8:2}};p.pads[1].mute=false;p.pads[1].takes=[{json.dumps(found)}];p.pads[1].order='shuffle';p.pads[1].seed=9}})()")
    rack = page.evaluate(f"CRATE.rackPads({slot})")
    p = page.evaluate(f"(()=>{{const p={slot};return {{n:p.n,every:p.every,swing:p.swing,human:p.human,seed:p.seed}}}})()")
    p["pads"] = rack
    P = page.evaluate(f"CRATE.rkPasses({slot})")
    assert P == stems.rack_passes(p) and P > 1
    js = page.evaluate(f"[...Array({16 * P}).keys()].map(k=>CRATE.rkPlan({slot},k,0.15).map(h=>[h.j,h.dt,h.v,h.w,h.grace]))")
    py = [[list(h) for h in stems.rack_hits(p, k, 0.15)] for k in range(16 * P)]
    assert len(js) == len(py) and all(len(a) == len(b) and all(x[0] == y[0] and x[3] == y[3] and x[4] == y[4] and abs(x[1] - y[1]) < 1e-9 and abs(x[2] - y[2]) < 1e-9
                                                                for x, y in zip(a, b)) for a, b in zip(js, py))
    # glue: the rack goes through the drum group
    _press(page, "#mxglue", True) if not _pressed(page, "#mxglue") else None
    assert page.evaluate(f"{slot}._c.grouped") is True


def test_a_drum_rack_in_the_play_strip(site, page):
    """▶ play strip: a drum rack layer takes part as a stem layer does: it comes in, changes and goes out between
    snapshots with its layer's transition (filter handoff or crossfade), playing its pattern as one loop the server
    renders (stems.rack_loop, as the Live set's audio form) on the strip's clock; a rack the same in two snapshots is
    one voice. The export's racks select shows only with a rack, and is sent."""
    _mixer(site, page)
    _exopen(page)
    assert page.locator("#mxexrk").count() == 0                                  # no rack: no racks select
    page.click("#mxexmodal [data-close]")
    page.click("#sncap"); page.wait_for_function("CRATE.MX.snaps.length===1")
    rid, row, slot = _rack(page)
    page.click("#sncap"); page.wait_for_function("CRATE.MX.snaps.length===2")    # B: the rack comes in
    page.evaluate(f"(()=>{{const p={slot};p.pads[0].steps=[0,5,9,13];p.pads[0].vel={{}}}})()")
    page.click("#sncap"); page.wait_for_function("CRATE.MX.snaps.length===3")    # C: its pattern changes
    # the export: the racks select (three forms, each explained by its ?), and what it sends
    _exopen(page)
    assert page.is_visible("#mxexrk") and page.input_value("#mxexrk") == "midi"
    assert page.eval_on_selector_all("#mxexrk option", "os=>os.map(o=>[o.value,o.textContent])") == [
        ["midi", "racks as Drum Racks"], ["groove", "racks as Drum Racks, groove editable"], ["audio", "racks as audio"]]
    page.click('#mxexrk + [data-help="racks"]')
    page.wait_for_selector("#helppop:not([hidden])")
    said = page.inner_text("#helppop")
    assert all(x in said for x in ("racks as Drum Racks", "groove editable", "Timing", "Random", "racks as audio"))
    page.keyboard.press("Escape")
    for form, toast in (("groove", "drum rack as Drum Racks with MIDI and 1 groove"), ("audio", "drum rack as audio")):
        _exopen(page)
        page.select_option("#mxexrk", form)
        sent = []
        def _grab(route):
            sent.append(json.loads(route.request.post_data))
            route.fulfill(status=200, body=json.dumps(dict(als="x.als", tracks=5, clips=9, sections=3, bars=8, layout="session", scenes=3,
                                                           racks=dict(form=form, tracks=1, **({"grooves": 1} if form == "groove" else {})))))
        page.route("**/api/stems/export", _grab)
        page.evaluate("document.querySelector('#toast').textContent=''")
        _export(page)
        page.wait_for_function("document.querySelector('#toast').textContent.includes('Live set')", timeout=10000)
        page.unroute("**/api/stems/export")
        assert sent[0]["racks"] == form and toast in page.inner_text("#toast")
    assert any(sec["slots"].get(rid, {}).get("pads") for sec in sent[0]["sections"])
    # the strip
    page.click("#snplay")
    page.wait_for_function("CRATE.PB.on&&CRATE.PB.ready&&CRATE.PB.playing", timeout=90000)
    assert page.evaluate(f"CRATE.PB.rows.find(r=>r.id==='{rid}').kind") == "enter"
    bar = 240 / 100
    P = page.evaluate(f"CRATE.rkPasses(CRATE.MX.snaps[1].slots['{rid}'])")
    n = page.evaluate(f"(CRATE.MX.snaps[1].slots['{rid}'].n||1)*(CRATE.MX.snaps[1].slots['{rid}'].every||1)")
    b = _voice(page, rid, "b")
    assert _voice(page, rid, "a") is None and b["gain"] == 0 and abs(b["dur"] - bar * n * P) < 0.01   # its loop, silent yet
    assert "pads" in page.inner_text(f'[data-pbrow="{rid}"] [data-pbside="b"]')
    _set(page, "#pbm", 50)                                                       # the filter handoff, halfway
    b = _voice(page, rid, "b")
    assert b["gain"] == 1 and abs(b["lp"] - 632.46) < 0.1
    page.select_option(f'[data-pbstyle="{rid}"]', "xfade")
    assert abs(_voice(page, rid, "b")["gain"] - 0.7071) < 0.001
    assert page.evaluate(f"!!CRATE.PB.voice('{rid}','b').src")                   # it plays
    _set(page, "#pbm", 100)
    page.wait_for_function("CRATE.PB.nextReady&&!document.querySelector('#pbnext').disabled", timeout=60000)
    key = page.evaluate(f"CRATE.PB.voice('{rid}','b').key")
    page.click("#pbnext")
    page.wait_for_function("CRATE.PB.i===1&&CRATE.PB.ready", timeout=60000)
    assert page.evaluate(f"CRATE.PB.rows.find(r=>r.id==='{rid}').kind") == "change"
    assert page.evaluate(f"CRATE.PB.voice('{rid}','a').key") == key                # B's rack kept playing
    assert page.evaluate(f"CRATE.PB.voice('{rid}','a')!==CRATE.PB.voice('{rid}','b')")
    a, b = _voice(page, rid, "a"), _voice(page, rid, "b")
    assert a["gain"] == 1 and b["gain"] == 0
    _set(page, f'[data-pbpos="{rid}"]', 50, ("input", "change"))                 # by hand, halfway: the rack's own style
    a, b = _voice(page, rid, "a"), _voice(page, rid, "b")
    style = page.evaluate(f"CRATE.PB.T.layers['{rid}'].style")
    assert (abs(a["gain"] - 0.7071) < 0.001 and abs(b["gain"] - 0.7071) < 0.001) if style == "xfade" else (abs(a["hp"] - 632.46) < 0.1 and abs(b["lp"] - 632.46) < 0.1)
    # the same rack in both snapshots: one voice
    page.click("#pbback"); page.wait_for_selector("#mxall")
    page.evaluate("CRATE.MX.snaps.push(JSON.parse(JSON.stringify(CRATE.MX.snaps[2])));CRATE.MX.trans.push({bars:8,layers:{}})")
    page.evaluate("CRATE.PB.open(2)")
    page.wait_for_function("CRATE.PB.on&&CRATE.PB.ready&&CRATE.PB.i===2", timeout=60000)
    assert page.evaluate(f"[CRATE.PB.rows.find(r=>r.id==='{rid}').kind,CRATE.PB.voice('{rid}','a')===CRATE.PB.voice('{rid}','b')]") == ["same", True]
    page.click("#pbback")


def test_a_drum_rack_kit_finder_slices_and_copies(site, page):
    """The kit recommender in a rack: "build a kit around this" from a pad, steering, the next one, adding, "take the
    first of each" and "complete the kit"; the die fills the core kinds a song lacks from it. "Slice into pads" cuts a
    drum loop at its hits onto pads, each on its step. A pad's steps copy and paste; ×2 doubles the cycle. "all" deals
    the rack new sounds (not when kept). Snapshots, undo and a reload keep every new setting."""
    _mixer(site, page)
    rid, row, slot = _rack(page)
    page.evaluate("(()=>{window.__api=[];const a=CRATE.api;CRATE.api=(u,b)=>{__api.push([u,b]);return a(u,b)}})()")
    page.evaluate(f"(p=>{{p.pads=p.pads.filter(x=>x.kind==='kick').slice(0,1)}})({slot})")   # a kick alone, to build around
    assert page.evaluate(f"{slot}.pads.length") == 1
    page.click(f"{row} button[data-rkedit]")
    page.click(f'[data-rkpe="{rid}:0"]')
    page.wait_for_selector(f'canvas[data-rkpc="{rid}:0"]')
    anchor = page.evaluate(f"{slot}.pads[0].sample")
    page.click(f'[data-rkkit="{rid}:0"]')
    page.wait_for_selector(".mxrkfind .dfrow", timeout=60000)
    calls = page.evaluate("__api.filter(c=>c[0]==='api/drumkit').map(c=>c[1])")
    assert calls[-1]["paths"] == [anchor] and calls[-1]["everything"] is True
    assert "A kit around" in page.inner_text(".mxrkfind")
    kind = page.get_attribute(".mxrkfind [data-rkfsteer]", "data-rkfsteer").split("|")[1]
    page.click(".mxrkfind [data-rkfsteer]")                                   # ≈ more like this: asked again, steered
    page.wait_for_function("__api.filter(c=>c[0]==='api/drumkit').length>=2&&!CRATE.MX.rkFind.loading", timeout=60000)
    assert kind in page.evaluate("__api.filter(c=>c[0]==='api/drumkit').at(-1)[1].steer")
    n = page.evaluate(f"{slot}.pads.length")
    page.click(".mxrkfind [data-rkfadd]")                                     # ＋
    page.wait_for_function(f"{slot}.pads.length==={n + 1}")
    page.wait_for_selector(".mxrkfind [data-rkfno]", timeout=60000)
    hidden = page.get_attribute(".mxrkfind [data-rkfno]", "data-rkfno").split("|")[2]
    page.click(".mxrkfind [data-rkfno]")                                      # ✕ the next one
    assert page.evaluate("[...CRATE.MX.rkFind.hidden]") == [hidden]
    page.click(f'[data-rkfind="{rid}"]')                                      # complete the kit: the whole kit
    page.wait_for_function(f"(c=>c&&c[1].paths.length==={slot}.pads.length)(__api.filter(c=>c[0]==='api/drumkit').at(-1))&&CRATE.MX.rkFind&&!CRATE.MX.rkFind.loading", timeout=60000)
    page.check(".mxrkfind [data-rkfall]")                                     # (kinds it has too)
    page.wait_for_selector(".mxrkfind [data-rkfuse]")
    page.click(".mxrkfind [data-rkfuse]")
    page.wait_for_function(f"{RACK_READY}({slot})", timeout=30000)
    # the die's recommender: a kick alone is given a snare and a hat that sound like it
    kick = page.evaluate("S.find(s=>s[F.cat]==='Percussion'&&s[F.kind]==='oneshot'&&/^Kick/.test(s[F.sub]))[F.path]")
    more = page.evaluate("p=>CRATE.rkComplete([{sample:p,kind:'kick',steps:[0]}],1).then(r=>r.map(x=>[x.kind,x.steps.length>0]))", kick)
    assert more == [["snare", False], ["hat", False]]                       # (new pads come without steps)
    assert page.evaluate("__api.filter(c=>c[0]==='api/drumkit').at(-1)[1].kinds") == ["snare", "hat"]
    # copy a pad's steps onto another; ×2
    page.evaluate(f"{slot}.pads[0].steps=[0,6];{slot}.pads[0].vel={{6:0.5}};{slot}.pads[0].flam=[6];CRATE.mxSave()")
    page.click(f'[data-rkpe="{rid}:0"]') if not page.locator(f'[data-rkcopy="{rid}:0"]').count() else None
    page.click(f'[data-rkcopy="{rid}:0"]')
    page.click(f'[data-rkpe="{rid}:1"]')
    page.click(f'[data-rkpaste="{rid}:1"]')
    assert page.evaluate(f"[{slot}.pads[1].steps,{slot}.pads[1].vel,{slot}.pads[1].flam]") == [[0, 6], {"6": 0.5}, [6]]
    page.click(f'[data-rkdouble="{rid}"]')
    assert page.evaluate(f"[{slot}.n,{slot}.pads[1].steps,{slot}.pads[1].flam]") == [2, [0, 6, 16, 22], [6, 22]]
    # every new setting: kept by a snapshot, by undo and by a reload
    page.evaluate(f"""(()=>{{const p={slot};Object.assign(p,{{swing:0.3,human:0.4,seed:77,tall:true}});Object.assign(p.pads[0],{{label:'Low',tune:-3,decay:0.3,start:0.01,end:0.2,choke:2,takes:[p.pads[1].sample],order:'shuffle',seed:3,pins:{{6:2}}}});CRATE.mxSave();CRATE.mxSync()}})()""")
    keep = page.evaluate(f"JSON.stringify([CRATE.rackPads({slot}),{slot}.n,{slot}.swing,{slot}.human,{slot}.seed,{slot}.tall])")
    page.click("#sncap"); page.wait_for_function("CRATE.MX.snaps.length===1&&CRATE.MX.snapSel===0")
    assert page.evaluate(f"(s=>[s.swing,s.human,s.seed,s.tall,s.pads[0].label,s.pads[0].takes.length])(CRATE.MX.snaps[0].slots['{rid}'])") == [0.3, 0.4, 77, True, "Low", 1]
    page.evaluate(f"(()=>{{const p={slot};p.swing=0;p.pads[0].label='Other';p.pads[0].tune=0;CRATE.mxSave()}})()")
    page.click("#sncap"); page.wait_for_function("CRATE.MX.snaps.length===2&&CRATE.MX.snapSel===1")
    page.evaluate("CRATE.mxPlay(false)")
    page.click('[data-sn="0"]')
    page.wait_for_function(f"{RACK_READY}({slot})&&{slot}.swing===0.3&&{slot}.pads[0].label==='Low'", timeout=60000)
    assert page.evaluate(f"JSON.stringify([CRATE.rackPads({slot}),{slot}.n,{slot}.swing,{slot}.human,{slot}.seed,{slot}.tall])") == keep
    page.evaluate("CRATE.mxSave()")
    page.reload()
    page.wait_for_function(f"typeof st!=='undefined'&&st.tab==='M'&&{RACK_READY}({slot})", timeout=60000)
    assert page.evaluate(f"JSON.stringify([CRATE.rackPads({slot}),{slot}.n,{slot}.swing,{slot}.human,{slot}.seed,{slot}.tall])") == keep
    # slice a drum loop into pads (the + pad search finds loops too)
    page.click(f"{row} button[data-rkedit]")
    page.fill("#rkq", "loop")
    page.wait_for_selector("[data-rkslice]")
    page.click("[data-rkslice]")
    page.wait_for_function(f"{slot}.pads.length>=6&&{slot}.pads.every(x=>/^slice /.test(x.label))&&{RACK_READY}({slot})", timeout=30000)
    sl = page.evaluate(f"{slot}.pads.map(x=>[x.steps,x.start||0,x.end,x.sample])")
    on = [st[0] for st, *_ in sl]
    assert all(len(st) == 1 for st, *_ in sl) and {0, 2, 4, 6, 8, 10, 12, 14} <= set(on), on   # each hit on its own step
    assert all(e > s for _, s, e, _ in sl) and len({x[3] for x in sl}) == 1
    assert page.evaluate(f"{slot}.n") == 1
    page.wait_for_timeout(800)
    page.keyboard.press("Meta+z")                                             # undo: the kit before the slicing
    page.wait_for_function(f"{slot}&&{slot}.pads&&{slot}.pads[0].label==='Low'", timeout=30000)
    # "all": a new kit for the rack (your pattern and names stay with their kind); kept, it stays
    page.wait_for_function(f"{RACK_READY}({slot})", timeout=30000)
    page.evaluate(f"{slot}.since=1;{slot}.lock=true")
    page.click("#mxall")
    page.wait_for_timeout(1500)
    assert page.evaluate(f"{slot}.since") == 1
    page.evaluate(f"{slot}.lock=false")
    page.click("#mxall")
    page.wait_for_function(f"{slot}.since!==1&&{RACK_READY}({slot})", timeout=90000)
    assert page.evaluate(f"{slot}.pads.some(x=>x.label==='Low')")


def _set_pads(page, rid, pads, n=1):
    """A rack's pads set by hand (sample, kind, steps), loaded. -> nothing"""
    page.evaluate("""([rid,pads,n])=>{const p=CRATE.MX.slots[rid];p.pads=pads.map(([sample,kind,steps])=>({sample,name:sample.split('/').pop(),kind,steps,vel:{},db:0,mute:false}));
      p.n=n;p._next=null;CRATE.mxSave();return CRATE.mxSync()}""", [rid, pads, n])
    page.wait_for_function(f"{RACK_READY}(CRATE.MX.slots['{rid}'])", timeout=30000)


def test_a_drum_rack_saves_beats_and_plays_them_again(site, page):
    """Edit's Beats: save the rack's kit and pattern under a name (the same name again asks first), listed under its
    kit, marked as this rack's kit whatever the pads' order. Another rack uses a beat's pattern on its own pads (by
    sample, else by kind, saying what did not map) or the whole beat; ▶ tries one (back to your rack after);
    ↶ undoes; the saved-beat select beside ＋ starts a rack; rename and delete ask."""
    _mixer(site, page)
    page.evaluate("CRATE.mxPlay(false)")
    P = page.evaluate("S.filter(s=>s[F.cat]==='Percussion'&&s[F.kind]==='oneshot').slice(0,5).map(s=>s[F.path])")
    assert len(P) >= 4
    rid, row, slot = _rack(page)
    page.evaluate("CRATE.mxPlay(false)")
    _set_pads(page, rid, [[P[0], "kick", [0, 8]], [P[1], "snare", [4, 12]], [P[2], "hat", [2, 6, 10, 14]]])
    page.evaluate(f"{slot}.swing=0.2")
    page.click(f"{row} button[data-rkedit]")
    page.click(f'details[data-rkbeats="{rid}"] > summary')
    box = f'[data-rkbname="{rid}"]'
    page.wait_for_selector(box)
    assert page.input_value(box)                                                   # a name to start from
    page.fill(box, "Unit beat A")
    page.click(f'[data-rkbsave="{rid}"]')
    mine = f'[data-rkbeats="{rid}"] .mxrkbk.mine [data-rkbrow="Unit beat A"]'
    page.wait_for_selector(mine, timeout=10000)
    assert "3 pads · 8 hits · 1 bar · swing 20%" in page.inner_text(mine)
    # the same name again: replaced only after a yes
    page.evaluate(f"{slot}.pads[0].steps=[0,8,10]")
    page.fill(box, "Unit beat A")
    page.once("dialog", lambda d: d.dismiss())
    page.click(f'[data-rkbsave="{rid}"]'); page.wait_for_timeout(500)
    assert page.evaluate("CRATE.api('api/beats/get',{name:'Unit beat A'}).then(b=>b.hits)") == 8
    page.fill(box, "Unit beat A")
    page.once("dialog", lambda d: d.accept())
    page.click(f'[data-rkbsave="{rid}"]')
    page.wait_for_function("CRATE.api('api/beats/get',{name:'Unit beat A'}).then(b=>b.hits===9)", timeout=10000)
    page.once("dialog", lambda d: d.accept("Unit kit"))                            # a kit's own name: the next beat's name starts from it
    page.click(f'[data-rkbeats="{rid}"] .mxrkbk.mine [data-rkbkit]')
    page.wait_for_function(f"document.querySelector('{box}').value==='Unit kit 1'", timeout=10000)
    assert page.inner_text(f'[data-rkbeats="{rid}"] .mxrkbk.mine .mxrkbkh b') == "Unit kit"
    page.click(f"{row} button[data-rkedit]")                                       # (done)
    # another rack, the same kit in another order, no steps: use pattern puts each pad's steps back by its sample
    rid2, row2, slot2 = _rack(page)
    page.evaluate("CRATE.mxPlay(false)")
    _set_pads(page, rid2, [[P[2], "hat", []], [P[0], "kick", []], [P[1], "snare", []]], n=2)
    page.click(f"{row2} button[data-rkedit]")
    page.wait_for_selector(f'[data-rkbeats="{rid2}"] .mxrkbk.mine [data-rkbrow="Unit beat A"]', timeout=10000)
    page.click(f'[data-rkbpat="{rid2}"][data-beat="Unit beat A"]')
    page.wait_for_function(f"{slot2}.pads[1].steps.length===3")
    assert page.evaluate(f"{slot2}.pads.map(x=>[x.sample,x.steps])") == [[P[2], [2, 6, 10, 14]], [P[0], [0, 8, 10]], [P[1], [4, 12]]]
    assert page.evaluate(f"[{slot2}.n,{slot2}.swing,CRATE.MX.rkMapped]") == [1, 0.2, dict(sample=3, kind=0, lost=[], silent=[])]
    page.click(f'{row2} [data-mxhist="{rid2}:-1"]')                                 # ↶: the rack as it was
    page.wait_for_function(f"{slot2}.pads.every(x=>!x.steps.length)&&{slot2}.n===2", timeout=10000)
    # a kit that differs: the kick by its sample, a snare by its kind; the hat has no pad here, the tom loses its steps
    _set_pads(page, rid2, [[P[0], "kick", []], [P[3], "snare", []], [P[4] if len(P) > 4 else P[3], "tom", [3]]])
    page.click(f"{row2} button[data-rkedit]"); page.click(f"{row2} button[data-rkedit]")
    page.wait_for_selector(f'[data-rkbeats="{rid2}"] [data-rkbrow="Unit beat A"]')
    assert page.locator(f'[data-rkbeats="{rid2}"] .mxrkbk.mine').count() == 0
    assert "uses 1 of these pads" in page.inner_text(f'[data-rkbeats="{rid2}"] .mxrkbk:has([data-rkbrow="Unit beat A"])')
    page.click(f'[data-rkbpat="{rid2}"][data-beat="Unit beat A"]')
    page.wait_for_function(f"{slot2}.pads[1].steps.length===2")
    assert page.evaluate(f"{slot2}.pads.map(x=>x.steps)") == [[0, 8, 10], [4, 12], []]
    assert page.evaluate("CRATE.MX.rkMapped") == dict(sample=1, kind=1, lost=["hat"], silent=["tom"])
    # use beat: its pads and pattern in place of these
    page.click(f'[data-rkbuse="{rid2}"][data-beat="Unit beat A"]')
    page.wait_for_function(f"{slot2}.pads.map(x=>x.sample).join()==={P[:3]!r}.join()", timeout=10000)
    assert page.evaluate(f"{slot2}.pads.map(x=>[x.kind,x.steps])") == [["kick", [0, 8, 10]], ["snare", [4, 12]], ["hat", [2, 6, 10, 14]]]
    page.wait_for_function(f"{RACK_READY}({slot2})", timeout=30000)
    # ▶ tries a beat, back to my rack undoes it
    _set_pads(page, rid2, [[P[3], "perc", [1]]])
    page.click(f"{row2} button[data-rkedit]"); page.click(f"{row2} button[data-rkedit]")
    page.click(f'[data-rkbtry="{rid2}"][data-beat="Unit beat A"]')
    page.wait_for_function(f"{slot2}.pads.length===3", timeout=10000)
    page.evaluate("CRATE.mxPlay(false)")
    page.click(f'[data-rkbback="{rid2}"]')
    page.wait_for_function(f"{slot2}.pads.length===1&&{slot2}.pads[0].sample==={P[3]!r}", timeout=10000)
    # a new rack from a saved beat
    n0 = page.evaluate("CRATE.MX.order.length")
    page.select_option("#mxaddbeat", "Unit beat A")
    page.wait_for_function(f"CRATE.MX.order.length==={n0 + 1}&&{RACK_READY}(CRATE.MX.slots[CRATE.MX.order.at(-1)])", timeout=30000)
    rid3 = page.evaluate("CRATE.MX.order.at(-1)")
    assert page.evaluate(f"CRATE.MX.roles['{rid3}']") == "rack"
    assert page.evaluate(f"[CRATE.MX.slots['{rid3}'].swing,CRATE.MX.slots['{rid3}'].pads.map(x=>[x.sample,x.steps])]") == \
        [0.2, [[P[0], [0, 8, 10]], [P[1], [4, 12]], [P[2], [2, 6, 10, 14]]]]
    page.evaluate("CRATE.mxPlay(false)")
    # rename, then delete (each asks)
    page.once("dialog", lambda d: d.accept("Unit beat B"))
    page.click(f'[data-rkbren="{rid2}"][data-beat="Unit beat A"]')
    page.wait_for_selector(f'[data-rkbeats="{rid2}"] [data-rkbrow="Unit beat B"]', timeout=10000)
    page.once("dialog", lambda d: d.dismiss())
    page.click(f'[data-rkbdel="{rid2}"][data-beat="Unit beat B"]'); page.wait_for_timeout(300)
    assert page.locator(f'[data-rkbeats="{rid2}"] [data-rkbrow="Unit beat B"]').count() == 1
    page.once("dialog", lambda d: d.accept())
    page.click(f'[data-rkbdel="{rid2}"][data-beat="Unit beat B"]')
    page.wait_for_function(f"!document.querySelector('[data-rkbeats=\"{rid2}\"] [data-rkbrow=\"Unit beat B\"]')", timeout=10000)
    assert page.evaluate("CRATE.api('api/beats/list',{}).then(r=>r.kits.flatMap(g=>g.beats.map(b=>b.name)))").count("Unit beat B") == 0


def test_a_pitch_area_on_one_of_two_pieces_of_the_same_bars(site, page):
    """A splice that plays the same bars twice: Shift-drag on the top waveform there says to use the strip (it can't tell
    the pieces apart); Shift-drag across the second piece on the strip of what plays puts the area on that piece only,
    a band on the strip shows it and opens its menu, and the strip keeps its waveform once the part has areas."""
    _mixer(site, page)
    page.set_viewport_size({"width": 1400, "height": 900})
    if page.evaluate("CRATE.MX.slots.vocals.track") != 903:
        _roll(page, "vocals", 903)                                                # (a song with a vocals stem of its own)
    page.click('#trview [data-trview="song"]')
    page.click('[data-mxrow="vocals"] [data-trmore]'); page.click('[data-mxrow="vocals"] .trmenu [data-mxsplice]')
    page.wait_for_selector('[data-mxsplicebox="vocals"]')
    page.select_option('[data-mxpcl="vocals:0"]', "1")
    page.wait_for_function("(p=>p.cut&&p.cut.length===1&&p.buf&&!p._loading)(CRATE.MX.slots.vocals)", timeout=120000)
    page.click('[data-mxpcadd="vocals"]')
    page.wait_for_function("CRATE.MX.slots.vocals.cut.length===2")
    b0 = page.evaluate("CRATE.MX.slots.vocals.cut[0][0]")
    page.fill('[data-mxpcb="vocals:1"]', str(b0 + 1)); page.dispatch_event('[data-mxpcb="vocals:1"]', "change")
    page.select_option('[data-mxpcl="vocals:1"]', "1")
    page.wait_for_function(f"(p=>p.cut.length===2&&p.cut[1][0]==={b0}&&p.cut[1][1]===1&&p.buf&&!p._loading)(CRATE.MX.slots.vocals)", timeout=120000)
    page.wait_for_timeout(800)                                                    # (settled: nothing redraws under the click)
    page.wait_for_function("(p=>{const s=CRATE.TR.song(p.track,'vocals');return s&&s.dur&&Math.abs(p._v[1]-s.dur)<0.01})(CRATE.MX.slots.vocals)", timeout=30000)   # (the song's own picture and bars, not the stand-in)
    # the top waveform: these bars play twice
    w = page.locator('[data-mxwave="vocals"]').bounding_box()
    spans = page.evaluate("(()=>{const p=CRATE.MX.slots.vocals,s=CRATE.TR.song(p.track,'vocals'),bt=x=>{const i=Math.floor(x);return s.bars[i]+(x-i)*(s.bars[i+1]-s.bars[i])};"
                          "return [(bt(p.cut[0][0]+0.5)-p._v[0])/(p._v[1]-p._v[0])]})()")
    page.evaluate("(()=>{window.__toasts=[];const t=window.toast;window.toast=m=>{__toasts.push(String(m));return t(m)}})()")
    page.keyboard.down("Shift"); page.mouse.click(w["x"] + w["width"] * spans[0], w["y"] + w["height"] / 2); page.keyboard.up("Shift")
    page.wait_for_function("__toasts.some(m=>m.includes('Splice panel'))", timeout=5000)
    assert not page.evaluate("CRATE.MX.pr")
    # the strip: the second piece (beats 4 to 8 of the 8 that play)
    s = page.locator('[data-mxpcstrip="vocals"]').bounding_box()
    y = s["y"] + s["height"] * 0.6
    page.keyboard.down("Shift")
    page.mouse.move(s["x"] + s["width"] * 0.53, y); page.mouse.down()
    page.mouse.move(s["x"] + s["width"] * 0.97, y, steps=8); page.mouse.up()
    page.keyboard.up("Shift")
    _open_pending_pitch(page)
    page.wait_for_function("CRATE.MX.pr&&CRATE.MX.pr.data&&!CRATE.MX.pr.loading", timeout=30000)
    assert page.evaluate("[CRATE.MX.pr.a,CRATE.MX.pr.b]") == [16, 32]
    assert page.evaluate("CRATE.MX.slots.vocals.cut.length") == 2                       # no piece was dragged
    page.fill("[data-mxprn]", "3"); page.press("[data-mxprn]", "Enter")
    page.wait_for_function("JSON.stringify(CRATE.MX.slots.vocals.pr)==='[[16,32,3]]'")
    page.wait_for_function("(p=>p.buf&&!p._loading)(CRATE.MX.slots.vocals)", timeout=120000)
    page.keyboard.press("Escape")
    band = page.locator('[data-mxpcstrip="vocals"] [data-mxpcband]')
    assert band.count() == 1 and band.inner_text().strip() == "+3"
    bb, sb = band.bounding_box(), page.locator('[data-mxpcstrip="vocals"]').bounding_box()
    assert abs((bb["x"] - sb["x"]) / sb["width"] - 0.5) < 0.02                         # over the second piece
    page.wait_for_function("(()=>{const c=document.querySelector('.mxpcstrip canvas');return c.width>100&&c.getContext('2d').getImageData(0,0,c.width,c.height).data.some((v,i)=>i%4===2&&v>150)})()", timeout=10000)
    band.click()
    _open_pending_pitch(page)
    page.wait_for_function("CRATE.MX.pr&&CRATE.MX.pr.a===16&&CRATE.MX.pr.b===32")


def test_snapshots_can_be_duplicated_and_reordered(site, page):
    """⧉ duplicate puts a copy of the selected snapshot right after it and makes it the one in the mixer; ◂ ▸ and
    dragging a snapshot change the order, the selected one staying selected; transitions stay with pairs that are
    still neighbors. The order is saved."""
    _mixer(site, page)
    _roll(page, "drums", 901); page.click("#sncap"); page.wait_for_function("CRATE.MX.snaps.length===1")
    _roll(page, "drums", 902); page.click("#sncap"); page.wait_for_function("CRATE.MX.snaps.length===2&&CRATE.MX.snapSel===1")
    page.evaluate("CRATE.MX.trans[0].bars=4")
    drums = lambda: page.evaluate("CRATE.MX.snaps.map(s=>s.slots.drums.track)")
    page.click('[data-sn="0"]'); page.wait_for_function("CRATE.MX.snapSel===0&&CRATE.MX.slots.drums.track===901", timeout=120000)
    page.click("#sndup")
    page.wait_for_function("CRATE.MX.snaps.length===3&&CRATE.MX.snapSel===1")
    assert drums() == [901, 901, 902] and page.evaluate("CRATE.MX.slots.drums.track") == 901
    assert page.evaluate("CRATE.MX.snaps[0]!==CRATE.MX.snaps[1]")                     # a copy, not the same object
    assert page.evaluate("CRATE.MX.trans.map(t=>t.bars)") == [8, 4]                   # A-copy new; copy-B took A-B's
    _roll(page, "drums", 903); page.click('[data-sn="2"]')                             # building on the copy: kept in it
    page.wait_for_function("CRATE.MX.snapSel===2", timeout=120000)
    assert drums() == [901, 903, 902]
    page.click("#snleft"); page.wait_for_function("CRATE.MX.snapSel===1")
    assert drums() == [901, 902, 903]
    # drag the last onto the left half of the first: it goes first
    page.drag_and_drop('[data-sn="2"]', '[data-sn="0"]', target_position={"x": 3, "y": 8})
    page.wait_for_function("CRATE.MX.snaps[0].slots.drums.track===903")
    assert drums() == [903, 901, 902] and page.evaluate("CRATE.MX.snapSel") == 2
    assert len(page.evaluate("CRATE.MX.trans")) == 2
    page.reload()
    page.wait_for_function("typeof st!=='undefined'&&st.tab==='M'&&CRATE.MX.snaps.length===3", timeout=30000)
    assert drums() == [903, 901, 902]


def test_spatial_fx_clear_points_follow_their_snapshots(site, page):
    """The Spatial FX clear points name snapshots by letter: moving, duplicating or deleting a snapshot carries them to
    its new letter (a deleted one's go). Deleting a middle snapshot keeps the blend out of the one before it as the
    blend between its new neighbors (its layers of tracks in neither dropped)."""
    _mixer(site, page)
    _roll(page, "drums", 901); page.click("#sncap"); page.wait_for_function("CRATE.MX.snaps.length===1&&CRATE.MX.snapSel===0")
    for k in range(3):   # (the copy is selected each time: no recall)
        page.evaluate(f"BLEND.duplicate({k})"); page.wait_for_function(f"CRATE.MX.snaps.length==={k + 2}")
    page.evaluate("CRATE.MX.snaps.forEach((s,k)=>s.tag='ABCD'[k]);"
                  "CRATE.MX.breath=Object.assign({v:2},CRATE.MX.breath&&CRATE.MX.breath.v===2?CRATE.MX.breath:{},{clear:['B','D']})")
    tags = lambda: "".join(page.evaluate("CRATE.MX.snaps.map(s=>s.tag||'+')"))
    clear = lambda: page.evaluate("CRATE.MX.breath.clear")
    page.evaluate("BLEND.move(3, 0)")
    assert tags() == "DABC" and clear() == ["A", "C"]                         # D is now A, B is now C
    page.evaluate("CRATE.MX.snapSel=0"); page.evaluate("BLEND.duplicate(0)")
    page.wait_for_function("CRATE.MX.snaps.length===5")
    assert tags() == "DDABC" and clear() == ["A", "D"]                       # (the copy takes the tag too: JSON copy)
    page.evaluate("CRATE.MX.trans[2]={bars:4,layers:{drums:{style:'xfade',win:'cut'},gone:{style:'xfade',win:'all'}}};"
                  "CRATE.MX.trans[3]={bars:16,layers:{}}")
    page.evaluate("BLEND.remove(3)")
    assert tags() == "DDAC" and clear() == ["A"]                              # B deleted: its clear point goes
    assert page.evaluate("CRATE.MX.trans.map(t=>t.bars)") == [8, 8, 4]         # A to C: the blend that led out of A
    assert page.evaluate("CRATE.MX.trans[2].layers") == {"drums": {"style": "xfade", "win": "cut"}}
    page.evaluate("BLEND.remove(3)")                                          # the last: its one transition goes
    assert page.evaluate("CRATE.MX.trans.map(t=>t.bars)") == [8, 8]


def test_sixteen_snapshots_and_their_names(site, page, tmp_path):
    """Up to 16 snapshots, lettered A to P. A snapshot can be named (double-click its chip, or ✎ rename): the name is on
    its chip beside its letter and in the play strip, it stays with the snapshot when the mixer's changes are kept in
    it, it is saved with the mix and marks the mix changed; emptied, the letter alone again. Sixteen fit a
    laptop-width window."""
    _mixer(site, page)
    page.set_viewport_size({"width": 1280, "height": 800})
    _roll(page, "drums", 901); page.click("#sncap"); page.wait_for_function("CRATE.MX.snaps.length===1")
    _name(page,"named snapshots"); _menu(page, "mxsave")
    page.wait_for_function("!CRATE.MX._saving&&CRATE.MX.savedSig&&CRATE.MX.savedSig===CRATE.mxSig()", timeout=20000)
    page.dblclick('[data-sn="0"]')                                                   # a double-click: rename
    page.wait_for_selector("#snname")
    page.fill("#snname", "Intro"); page.press("#snname", "Enter")
    page.wait_for_function("CRATE.MX.snaps[0].name==='Intro'&&!document.getElementById('snname')")
    chip = page.inner_text('[data-sn="0"]')
    assert "A" in chip and "Intro" in chip and "start" not in chip
    assert page.evaluate("CRATE.MX.savedSig!==CRATE.mxSig()") and "dirty" in page.get_attribute("#mxsave", "class")
    page.click("#snren"); page.fill("#snname", "zzz"); page.press("#snname", "Escape")   # Esc: as it was
    page.wait_for_function("!document.getElementById('snname')")
    assert page.evaluate("CRATE.MX.snaps[0].name") == "Intro"
    page.click("#snren"); page.fill("#snname", "  "); page.press("#snname", "Enter")      # empty: the letter alone
    page.wait_for_function("!('name' in CRATE.MX.snaps[0])")
    assert page.evaluate("CRATE.MX.savedSig===CRATE.mxSig()")                          # (as saved again)
    page.click("#snren"); page.fill("#snname", "Intro"); page.press("#snname", "Enter")
    page.wait_for_function("CRATE.MX.snaps[0].name==='Intro'")
    # the mixer's changes kept in a named snapshot keep its name
    _roll(page, "drums", 902); page.click("#sncap"); page.wait_for_function("CRATE.MX.snaps.length===2&&CRATE.MX.snapSel===1")
    page.click("#snren"); page.fill("#snname", "Drop"); page.click("#mxbpm")          # clicking away keeps it
    page.wait_for_function("CRATE.MX.snaps[1].name==='Drop'")
    _roll(page, "drums", 903)
    page.wait_for_function("CRATE.MX.snapSel===1&&BLEND.changed()&&!document.getElementById('snname')", timeout=20000)
    # (a rare CI failure left B as it was: a log of what wrote the snapshots, for the message)
    page.evaluate("""()=>{const B=BLEND,w=B.writeSnap,r=B.recall,t=()=>(CRATE.MX.snaps||[]).map(s=>s&&s.slots&&s.slots.drums&&s.slots.drums.track);window.__snlog=[];
      B.writeSnap=i=>{w(i);__snlog.push(['write',i,t(),(new Error).stack.split('\\n').slice(2,4).join(' | ')])};
      B.recall=async i=>{__snlog.push(['recall',i,CRATE.MX.snapSel,B.changed(),t()]);const v=await r(i);__snlog.push(['recalled',i,t()]);return v}}""")
    page.click('[data-sn="0"]')
    page.wait_for_function("CRATE.MX.snapSel===0", timeout=120000)
    got = page.evaluate("[CRATE.MX.snaps[1].slots.drums.track,CRATE.MX.snaps[1].name,CRATE.MX.snaps[0].name]")
    assert got == [903, "Drop", "Intro"], page.evaluate("JSON.stringify({sel:CRATE.MX.snapSel,on:CRATE.MX.on,drums:CRATE.MX.slots.drums&&CRATE.MX.slots.drums.track,snaps:CRATE.MX.snaps.map(s=>s.slots.drums&&s.slots.drums.track),log:__snlog})")
    # double-clicking the snapshot you are on renames it, and does not drop what you changed (a single click would)
    _roll(page, "drums", 902)
    page.dblclick('[data-sn="0"]'); page.wait_for_selector("#snname"); page.press("#snname", "Escape")
    page.wait_for_timeout(600)
    assert page.evaluate("[CRATE.MX.slots.drums.track,BLEND.changed(),CRATE.MX.snapSel]") == [902, True, 0]
    # sixteen: A to P, no more
    page.evaluate("""()=>{const MX=CRATE.MX;while(MX.snaps.length<16){const s=JSON.parse(JSON.stringify(MX.snaps[MX.snaps.length%2]));
        if(MX.snaps.length%3)s.name='Verse '+MX.snaps.length;else delete s.name;MX.snaps.push(s)}
        MX.snaps[15].name='A much longer name than fits';BLEND.fixTrans(MX);BLEND.H.save();BLEND.H.draw()}""")
    assert page.evaluate("BLEND.LETTERS") == "ABCDEFGHIJKLMNOP" and page.evaluate("BLEND.MAX_SNAPS") == 16
    assert page.locator(".snchip[data-sn]").count() == 16 and page.inner_text('[data-sn="15"]').startswith("P")
    assert page.is_disabled("#sndup")
    page.click("#sncap")
    page.wait_for_function("document.getElementById('toast').innerText.includes('16 snapshots at most')")
    bar = page.locator("#snbar")
    bar.screenshot(path=str(tmp_path / "sixteen-snapshots.png"))
    box, w = bar.bounding_box(), page.evaluate("document.documentElement.clientWidth")
    assert box["x"] + box["width"] <= w and box["height"] < 220                          # on the page, a few rows at most
    assert page.evaluate("[...document.querySelectorAll('.snchip[data-sn]')].every(c=>c.scrollWidth<=c.clientWidth+1&&c.getBoundingClientRect().right<=document.documentElement.clientWidth)")
    page.reload()
    page.wait_for_function("typeof st!=='undefined'&&st.tab==='M'&&CRATE.MX.snaps.length===16", timeout=30000)
    assert page.evaluate("[CRATE.MX.snaps[0].name,CRATE.MX.snaps[1].name,CRATE.MX.snaps[3].name]") == ["Intro", "Drop", None]
    # the play strip calls them by name
    page.click("#snplay")
    page.wait_for_selector("#pb")
    page.wait_for_function("document.querySelector('#pb .pbhead').innerText.includes('Intro')")
    assert "Drop" in page.inner_text("#pb .pbgrid")
    page.wait_for_function("CRATE.PB.ready", timeout=120000); page.wait_for_timeout(300)
    page.screenshot(path=str(tmp_path / "sixteen-in-the-strip.png"), clip=page.locator("#pb .pbhead").bounding_box())
    assert page.evaluate("document.querySelector('#pb .pbhead').getBoundingClientRect().right<=document.documentElement.clientWidth")


def test_a_splice_piece_is_dragged_by_its_waveform_too(site, page):
    """In the strip of what plays, a piece's whole column (its waveform as well as its name) can be pulled to another
    place, with the mouse as a person does it."""
    _mixer(site, page)
    page.set_viewport_size({"width": 1400, "height": 900})
    page.click('[data-mxrow="vocals"] [data-trmore]'); page.click('[data-mxrow="vocals"] .trmenu [data-mxsplice]')
    page.wait_for_selector('[data-mxsplicebox="vocals"]')
    page.select_option('[data-mxpcl="vocals:0"]', "1")
    page.wait_for_function("(p=>p.cut&&p.cut.length===1&&p.buf&&!p._loading)(CRATE.MX.slots.vocals)", timeout=120000)
    page.click('[data-mxpcadd="vocals"]'); page.wait_for_function("CRATE.MX.slots.vocals.cut.length===2")
    page.fill('[data-mxpcb="vocals:1"]', "3"); page.dispatch_event('[data-mxpcb="vocals:1"]', "change")
    page.wait_for_function("(p=>p.cut[1][0]===2&&p.buf&&!p._loading)(CRATE.MX.slots.vocals)", timeout=120000)
    page.wait_for_timeout(800)
    s = page.locator('[data-mxpcstrip="vocals"]').bounding_box()
    before = page.evaluate("JSON.stringify(CRATE.MX.slots.vocals.cut)")
    y = s["y"] + s["height"] * 0.7                                  # the waveform part, below the names
    page.mouse.move(s["x"] + s["width"] * 0.75, y); page.mouse.down()
    page.mouse.move(s["x"] + s["width"] * 0.7, y, steps=5)
    page.mouse.move(s["x"] + s["width"] * 0.2, y, steps=12); page.wait_for_timeout(200); page.mouse.up()
    page.wait_for_timeout(800)
    assert page.evaluate("JSON.stringify(CRATE.MX.slots.vocals.cut)") == "[[2,1],[12,1]]" != before


def test_a_repeated_section_crossfades_into_its_own_start(site, page):
    """With a crossfade, a section played on its own (its number clicked) is rendered on its own, its end fading into
    its own start as the whole splice's last piece does, not a hard-looped slice of the whole; Follow order goes back."""
    _mixer(site, page)
    page.set_viewport_size({"width": 1400, "height": 900})
    page.click('[data-mxrow="vocals"] [data-trmore]'); page.click('[data-mxrow="vocals"] .trmenu [data-mxsplice]')
    page.wait_for_selector('[data-mxsplicebox="vocals"]')
    page.select_option('[data-mxpcl="vocals:0"]', "1")
    page.wait_for_function("(p=>p.cut&&p.cut.length===1&&p.buf&&!p._loading)(CRATE.MX.slots.vocals)", timeout=120000)
    page.click('[data-mxpcadd="vocals"]'); page.wait_for_function("CRATE.MX.slots.vocals.cut.length===2")
    page.evaluate("""()=>{const t=document.querySelector('[data-mxpcxf="vocals"]');t.value='60';t.dispatchEvent(new Event('change',{bubbles:true}))}""")
    page.wait_for_function("(p=>p.xf===60&&p.buf&&!p._loading&&p._key.includes('~60'))(CRATE.MX.slots.vocals)", timeout=120000)
    if not page.evaluate("CRATE.MX.on"): page.click("#mxplay")
    page.wait_for_function("!!CRATE.MX.slots.vocals._s", timeout=20000)
    page.click('[data-mxsection="vocals:1"]')
    page.wait_for_function("(p=>p._s&&p._s.map&&p._solo)(CRATE.MX.slots.vocals)", timeout=120000)
    got = page.evaluate("""()=>{const p=CRATE.MX.slots.vocals,v=p._s,whole=p.buf.duration;
      return {solo:v.src.buffer.duration,span:v.map[1]-v.map[0],whole,loop:v.loop,isWhole:v.src.buffer===p.buf}}""")
    assert not got["isWhole"] and got["loop"][0] == 0
    assert abs(got["solo"] - got["span"]) < 0.02 and abs(got["span"] - got["whole"] / 2) < 0.02   # (two pieces of a bar)
    page.click('[data-mxfollow="vocals"]')
    page.wait_for_function("(p=>p._s&&!p._s.map&&p._s.loop[1]>p.buf.duration-0.01)(CRATE.MX.slots.vocals)", timeout=20000)
    if page.evaluate("CRATE.MX.on"): page.click("#mxplay")


def test_a_splice_section_is_moved_by_its_handle(site, page):
    """On the song's waveform each piece of a splice has a grip tab (its number): dragging it moves the piece to another
    place in the song, live, by whole bars, kept as one undo step; Esc puts it back; a click on it picks that piece."""
    _mixer(site, page)
    page.set_viewport_size({"width": 1400, "height": 900})
    page.click('#trview [data-trview="song"]')
    page.click('[data-mxrow="vocals"] [data-trmore]'); page.click('[data-mxrow="vocals"] .trmenu [data-mxsplice]')
    page.wait_for_selector('[data-mxsplicebox="vocals"]')
    page.select_option('[data-mxpcl="vocals:0"]', "1")
    page.wait_for_function("(p=>p.cut&&p.cut.length===1&&p.buf&&!p._loading)(CRATE.MX.slots.vocals)", timeout=120000)
    page.click('[data-mxpcadd="vocals"]'); page.wait_for_function("CRATE.MX.slots.vocals.cut.length===2")
    far = page.evaluate("CRATE.MX.slots.vocals.cut[0][0]<8?10:2")                     # (away from the first piece; the songs are 16 bars)
    page.fill('[data-mxpcb="vocals:1"]', str(far + 1)); page.dispatch_event('[data-mxpcb="vocals:1"]', "change")
    page.wait_for_function(f"(p=>p.cut[1][0]==={far}&&p.buf&&!p._loading)(CRATE.MX.slots.vocals)", timeout=120000)
    page.wait_for_timeout(500)
    first = page.evaluate("CRATE.MX.slots.vocals.cut[0]")
    # the tab of piece 2 and a bar's width, where the page draws them
    tab = page.evaluate("""()=>{const p=CRATE.MX.slots.vocals,s=CRATE.TR.song(p.track,'vocals'),r=document.querySelector('[data-mxwave="vocals"]').getBoundingClientRect(),
      [v0,v1]=p._v,x=t=>(t-v0)/(v1-v0)*r.width,ps=p.cut.map(c=>[x(s.bars[c[0]]),x(s.bars[c[0]+c[1]])]),t=CRATE.TR.pieceTabs(ps,r.width)[1];
      return {x:r.left+t.x+t.w/2,y:r.top+t.y+t.h/2,bar:x(s.bars[p.cut[1][0]+1])-x(s.bars[p.cut[1][0]])}}""")
    x, y, bar = tab["x"], tab["y"], tab["bar"]
    page.mouse.move(x, y)
    assert page.eval_on_selector('[data-mxwave="vocals"]', "e=>e.style.cursor") == "grab"
    page.mouse.down(); page.mouse.move(x + bar * 3.1, y, steps=10)
    assert page.evaluate("CRATE.MX.slots.vocals._cutDrag.cut[1][0]") == far + 3        # it follows the pointer, by whole bars
    assert page.evaluate("JSON.stringify(CRATE.MX.slots.vocals.cut[1])") == f"[{far},1]"  # (nothing stored yet)
    assert f"bar {far + 4}" in page.inner_text('[data-mxwave="vocals"] .trtip')
    assert page.evaluate("document.documentElement.classList.contains('trgrabbing')")
    page.mouse.up()
    page.wait_for_function(f"(p=>p.cut[1][0]==={far + 3}&&p.buf&&!p._loading)(CRATE.MX.slots.vocals)", timeout=120000)
    assert page.evaluate("CRATE.MX.slots.vocals.cut") == [first, [far + 3, 1]]
    assert page.evaluate("JSON.parse(localStorage.getItem('dcStems')).slots.vocals.cut") == [first, [far + 3, 1]]
    assert not page.evaluate("document.documentElement.classList.contains('trgrabbing')||!!CRATE.MX.slots.vocals._cutDrag")
    # clamped to the song: far to the left it stops at bar 1; Esc puts it back
    x += bar * 3
    page.mouse.move(x, y); page.mouse.down(); page.mouse.move(x - bar * 200, y, steps=8)
    assert page.evaluate("CRATE.MX.slots.vocals._cutDrag.cut[1][0]") == 0
    page.keyboard.press("Escape"); page.mouse.up()
    assert page.evaluate("CRATE.MX.slots.vocals.cut[1][0]") == far + 3 and not page.evaluate("!!CRATE.MX.slots.vocals._cutDrag")
    # a click on the tab (or the body) still picks the section
    page.mouse.click(x, y)
    assert page.evaluate("[CRATE.MX.slots.vocals._sectionPick,CRATE.MX.slots.vocals._repeatPiece]") == [1, 1]
    assert page.evaluate("CRATE.MX.slots.vocals.cut[1][0]") == far + 3
    # ⌥→ nudges the picked section a bar
    page.locator('[data-mxwave="vocals"]').focus(); page.keyboard.press("Alt+ArrowRight")
    page.wait_for_function(f"(p=>p.cut[1][0]==={far + 4}&&p.buf&&!p._loading)(CRATE.MX.slots.vocals)", timeout=120000)
    # one undo step each
    page.keyboard.press("Meta+z")
    page.wait_for_function(f"(p=>p.cut[1][0]==={far + 3}&&p.buf&&!p._loading)(CRATE.MX.slots.vocals)", timeout=120000)
    page.keyboard.press("Meta+z")
    page.wait_for_function(f"(p=>p.cut[1][0]==={far}&&p.buf&&!p._loading)(CRATE.MX.slots.vocals)", timeout=120000)


# ---------------------------------------------------------------------------------------------------- breath

def test_breath_page_and_server_agree(page):
    """The page's knobs, conductor, settings and dark hall (BREATH) are the server's (mix/breath.py), number for number:
    so the mixer, the strip and the Live set breathe alike. An older mix's breath maps to the same knobs on both."""
    from digitalcrate.mix import breath as B
    tracks = [["vocals", "vocals"], ["other", "other"], ["bass", "bass"], ["p", "pad"]]
    clears = [[200.0, 30.0]]
    knobs = dict(v=2, on=True, seed=7, depth=0.7, tracks=dict(vocals=dict(hall=0.5, dist=0.8, wall=0.6, width=0.6, shadow=0.4),
                 other=dict(hall=0.3, vowel=0.7, breathe=True), bass=dict(hall=0.2), p=dict(width=0.5, breathe=False)))
    older = dict(on=True, seed=7, depth=0.9, tracks=dict(other=dict(fx=["sub", "vowel"], depth=0.7)))
    # a big mix: 32 breathing tracks, where the budget grows past its fixed share (mix/breath.budget)
    many = [[f"t{i}", ("vocals", "other", "pad", "tops")[i % 4]] for i in range(32)] + [["bass", "bass"]]
    big = dict(v=2, on=True, seed=5, tracks={s: dict(hall=0.4, wall=0.5) for s, _ in many})
    # every modulation control away from its default: the rate, density, each track's amount, speed, priority and
    # held knobs; then the same synced to bars (16-bar cycles at 120 and at 97 bpm)
    mods = dict(v=2, on=True, seed=9, depth=0.8, rate=0.05, density=0.6, tracks=dict(
        vocals=dict(hall=0.5, dist=0.8, wall=0.6, width=0.6, vowel=0.5, amount=0.5, speed=2, prio=1.5, hold=["dist", "vowel"]),
        other=dict(hall=0.3, width=0.4, vowel=0.6, speed=0.5, prio=3), bass=dict(hall=0.2, amount=0.4, speed=3), p=dict(width=0.5, hold=["width"])))
    synced = dict(mods, sync=16, density=2.5, tracks=dict(mods["tracks"], other=dict(mods["tracks"]["other"], speed=3, hold=["width"])))
    assert np.allclose(page.evaluate("[3,16,32,64].map(n=>BREATH.budget(n))"), [B.budget(n) for n in (3, 16, 32, 64)], rtol=1e-12, atol=0)
    assert np.allclose(page.evaluate("[3,16].map(n=>BREATH.budget(n,0.6))"), [B.budget(n, 0.6) for n in (3, 16)], rtol=1e-12, atol=0)
    for cfg, tracks, bpm in ((knobs, tracks, None), (older, tracks, None), (big, many, None), (mods, tracks, 120), (synced, tracks, 120),
                             (synced, tracks, 97)):
        got = page.evaluate("""([cfg,tracks,clears,bpm])=>{const r=BREATH.conduct(cfg,tracks,400,clears,bpm),o={},k={},P={};
            for(const [id,c] of Object.entries(r.cur)){o[id]={};for(const [n,v] of Object.entries(c))o[id][n]=Array.from(v)}
            for(const [id,role] of tracks){k[id]=BREATH.track(cfg,id,role);const p=BREATH.paramsAt(k[id],r.cur[id]||null,123.4,BREATH.swing(cfg));
              P[id]={lp:p.lp_hz,wet:p.sub_wet,w:p.width,sh:p.shelf_db,g:p.g,f:p.f,bal:p.balance,shadow:p.shadow,pace:BREATH.pace(cfg,k[id],bpm)}}
            return {cur:o,k,P,rng:[BREATH.rng(1,'vocals','desire')()]}}""", [cfg, tracks, clears, bpm])
        t, cur = B.conduct(cfg, [tuple(x) for x in tracks], 400, [tuple(c) for c in clears], bpm)
        assert set(got["cur"]) == set(cur)
        for sid, c in cur.items():
            assert set(got["cur"][sid]) == set(c)
            for k, v in c.items():
                assert np.abs(np.array(got["cur"][sid][k]) - v).max() < 1e-9, (sid, k)
        for sid, role in tracks:
            k = B.track(cfg, sid, role)
            same = lambda d: {n: v if isinstance(v, list) else round(v, 12) for n, v in d.items() if n != "fx"}
            assert same(got["k"][sid]) == same(k)
            P = B.params(k, cur.get(sid), B.swing(cfg))
            at = (lambda a: float(np.interp(123.4, t, np.broadcast_to(a, t.shape)))) if sid in cur else float
            p = got["P"][sid]
            nan = lambda xs: [np.nan if x is None else x for x in xs]
            assert np.allclose(nan(p["pace"]), nan(B.pace(cfg, k, bpm)), rtol=1e-12, equal_nan=True)
            assert abs(p["wet"] - at(P["sub_wet"])) < 1e-9 and abs(p["sh"] - at(P["shelf_db"])) < 1e-9 and abs(p["shadow"] - at(P["shadow"])) < 1e-9
            # (the balance is a product of two curves: the page reads each between grid points, so to 1e-4)
            assert abs(p["bal"] - at(P["balance"])) < 1e-4 and all(abs(p["g"][j] - at(P["g"][..., j])) < 1e-9 for j in range(3))
            assert all(abs(p["f"][j] - at(P["f"][..., j])) / p["f"][j] < 0.02 for j in range(3))
            lp = float(np.exp(np.interp(123.4, t, np.log(P["lp_hz"])))) if sid in cur and np.ndim(P["lp_hz"]) else float(P["lp_hz"])
            assert abs(p["lp"] - lp) / p["lp"] < 0.02
            assert abs(p["w"] - at(P["width"])) < 0.01
    assert got["rng"][0] == B._rng(1, "vocals", "desire")()
    assert page.evaluate("JSON.stringify(BREATH.config(null))") == '{"v":2,"on":false,"depth":1,"seed":1,"clear":null,"tracks":{},"rate":0.02,"sync":null,"density":1}'
    ir = [np.array(x) for x in page.evaluate("(()=>{const d=BREATH.hallData(8000);return [Array.from(d[0].slice(0,4000)),Array.from(d[1].slice(-2000))]})()")]
    py = B.hall_ir(8000)
    assert np.abs(ir[0] - py[0, :4000]).max() < 1e-9 and np.abs(ir[1] - py[1, -2000:]).max() < 1e-9


BREATH_AUDIO = r"""async () => {
  const SR = 44100, N = 6 * SR, out = {};
  const sine = ctx => { const b = ctx.createBuffer(2, N, SR); for (let c = 0; c < 2; c++) { const d = b.getChannelData(c);
    for (let i = 0; i < N; i++) d[i] = 0.3 * Math.sin(2 * Math.PI * (c ? 330 : 220) * i / SR); } return b; };
  const render = async plan => {
    const ctx = new OfflineAudioContext(2, N, SR), s = ctx.createBufferSource(); s.buffer = sine(ctx);
    const st = BREATH.stage(ctx); s.connect(st.in); st.out.connect(ctx.destination);
    BREATH.setStage(st, null, 0, 0.001);
    plan(st);
    s.start(0); const r = await ctx.startRendering(); out.hall = out.hall || !!st.cv; return [r.getChannelData(0), r.getChannelData(1), s.buffer.getChannelData(0)];
  };
  const rms = (d, a, b) => { let s = 0; for (let i = a; i < b; i++) s += d[i] * d[i]; return Math.sqrt(s / (b - a)); };
  // neutral: the sound as it is, and no hall
  let [l, r, x] = await render(() => {});
  let m = 0; for (let i = 0; i < N; i++) m = Math.max(m, Math.abs(l[i] - x[i])); out.neutral = m; out.neutralHall = out.hall; out.hall = false;
  // every knob at its deepest and breathing from dry to it over 4 s, as the tick sets it (every 200 ms, gliding)
  const k = { hall: 1, dist: 1, wall: 1, width: 0.5, vowel: 1, shadow: 0, breathe: true };
  [l, r, x] = await render(st => { for (let j = 0; j <= 30; j++) { const t = j * 0.2, v = Math.min(1, t / 4) * 0.6;
      const o = { sub: new Float64Array([v, v]), wall: new Float64Array([v, v]), vowel: new Float64Array([v, v]), space: new Float64Array([v, v]),
        vowel_pos: new Float64Array([1 + v, 1 + v]), y1: new Float64Array([1, 1]), y2: new Float64Array([0.8, 0.8]) };
      BREATH.setStage(st, BREATH.paramsAt(k, o, 0, 1), t, 0.25); } });
  // a click or zipper shows as a jump in the second difference; a 220 Hz sine has at most (2 pi 220 / SR)^2 x 0.3
  let worst = 0; for (let i = 2; i < N; i++) worst = Math.max(worst, Math.abs(l[i] - 2 * l[i - 1] + l[i - 2]));
  out.d2 = worst; out.d2ref = 0.3 * Math.pow(2 * Math.PI * 330 / SR, 2);
  out.start = rms(l, SR * 0.1, SR * 0.6); out.end = rms(l, SR * 5, SR * 6); out.endR = rms(r, SR * 5, SR * 6);
  // settings that are not numbers, or out of every range, never reach a filter or a gain: the sound stays finite
  [l, r, x] = await render(st => BREATH.setStage(st, { sub_wet: NaN, shelf_db: Infinity, level_db: -Infinity, lp_hz: -5, body_db: NaN,
    f: [NaN, 1e9, -1], g: [Infinity, NaN, 1e6], width: NaN, balance: 7 }, 0, 0.01));
  let bad = 0; for (let i = 0; i < N; i++) if (!Number.isFinite(l[i]) || !Number.isFinite(r[i])) bad++;
  out.bad = bad; out.peak = Math.max(...[l, r].map(d => d.reduce((a, v) => Math.max(a, Math.abs(v)), 0)));
  return out;
}"""


def test_breath_stage_is_transparent_at_rest_and_glides(page):
    """The breath stage, rendered offline: neutral it passes the sound untouched (and has no hall); moving every knob
    from dry to deep over 4 s it never clicks or steps (no jump in the waveform's curvature beyond what the tones and
    the hall make), and deep it is quieter (no make-up) and off-center (the balance). Settings that are NaN, infinite
    or out of range are clamped: nothing non-finite reaches the mix."""
    o = page.evaluate(BREATH_AUDIO)
    assert o["neutral"] < 1e-4 and o["neutralHall"] is False and o["hall"] is True
    assert o["d2"] < 6 * o["d2ref"], o
    assert o["end"] < o["start"] and o["endR"] != o["end"]
    assert o["bad"] == 0 and o["peak"] < 0.3 * 10 ** (48 / 20), o                   # (finite, and no more than the clamps allow)


HARM_WIRING = r"""async () => {
  const BL = BLEND, SR = 44100, N = 2 * SR, out = { cases: [] };
  const run = async (part, old, breath) => {
    const ctx = new OfflineAudioContext(2, N, SR), c = BL.mkChain(ctx, ctx.destination, BL.duckBus(ctx)), s = ctx.createBufferSource();
    const b = ctx.createBuffer(2, N, SR);
    for (let ch = 0; ch < 2; ch++) { const d = b.getChannelData(ch); let r = 12345 + ch;
      for (let i = 0; i < N; i++) { r = (Math.imul(r, 1664525) + 1013904223) >>> 0; d[i] = 0.2 * Math.sin(2 * Math.PI * (55 + 30 * ch) * i / SR) + 0.1 * Math.sin(2 * Math.PI * 660 * i / SR) + 0.05 * (r / 4294967296 - 0.5); } }
    s.buffer = b; s.connect(c.in);
    if (breath) BREATH.setStage(BREATH.attach(c), { ...BREATH.NEUTRAL_P, sub_wet: 0.5, shelf_db: -6, level_db: -3, lp_hz: 3000, body_db: 2, g: [3, -2, 1], width: 0.6, balance: 0.2 }, 0, 0.005);
    BL.applyChain(c, { gain: 1, eq: [2, -1, -3], send: 0, delay: 0.1, harm: part.harm, hk: part.hk, rev: 0, key: false, duck: 0 }, 0);
    const wired = { ...c.hon };
    if (old) for (const k of ['drive', 'oct']) if (!c.hon[k]) { c.core.connect(c.hin[k]); c.hout[k].connect(c.lo); }   // as it was: both paths always in
    s.start(0);
    const r = await ctx.startRendering();
    return { y: [r.getChannelData(0), r.getChannelData(1)], wired, hall: !!(c._br && c._br.cv) };
  };
  for (const [part, breath] of [[{ harm: 0 }, false], [{ harm: 0 }, true], [{ harm: 0.7 }, true], [{ harm: 0.7, hk: 'oct' }, false]]) {
    const a = await run(part, false, breath), b = await run(part, true, breath);
    let d = 0, pk = 0;
    for (let ch = 0; ch < 2; ch++) for (let i = 0; i < N; i++) { d = Math.max(d, Math.abs(a.y[ch][i] - b.y[ch][i])); pk = Math.max(pk, Math.abs(b.y[ch][i])); }
    out.cases.push({ part, breath, diff: d, peak: pk, wired: a.wired, hall: a.hall });
  }
  // a live chain: fed while its harmonics are up, cut off once they have glided to nothing
  const c = BL.mkChain(AC, AC.destination, BL.duckBus(AC)), mix = harm => ({ gain: 0, eq: [0, 0, 0], send: 0, delay: 0.1, harm, rev: 0, key: false, duck: 0 });
  out.live = [{ ...c.hon }];
  BL.applyChain(c, mix(0.5), AC.currentTime); out.live.push({ ...c.hon });
  BL.applyChain(c, mix(0), AC.currentTime); out.live.push({ ...c.hon });
  await new Promise(r => setTimeout(r, 300)); BL.applyChain(c, mix(0), AC.currentTime);   // (applied again: the cut-off is not put off)
  await new Promise(r => setTimeout(r, 400)); out.live.push({ ...c.hon });
  c.drop();
  return out;
}"""


def test_harmonics_are_fed_only_while_up_and_sound_the_same(page):
    """A harmonics path (a 4x oversampled shaper and seven filters) cost as much as the rest of a chain, fed on every
    track whether its harmonics were up or not: a mix with many tracks (Spatial FX on 18 of them) ran out of time to
    render and went silent. Now core feeds a path only while it is up. Rendered offline against the old wiring (both
    paths always fed), with and without a breath stage with Hall: the same samples. A live chain is cut off from a
    path half a second after its harmonics go to 0 (applied again meanwhile, not later)."""
    o = page.evaluate(HARM_WIRING)
    for c in o["cases"]:
        assert c["peak"] > 0.05 and c["diff"] <= 1e-6 * c["peak"], c
        assert c["wired"] == {"drive": c["part"]["harm"] > 0 and c["part"].get("hk") != "oct", "oct": c["part"].get("hk") == "oct"}, c
    assert [c["hall"] for c in o["cases"]] == [False, True, True, False]
    assert o["live"] == [{"drive": False, "oct": False}, {"drive": True, "oct": False}, {"drive": True, "oct": False}, {"drive": False, "oct": False}]


def test_audio_falling_behind_says_so(site, page):
    """Rendering too slow for real time (the audio clock running behind the wall clock): the browser plays gaps or
    silence while the page plays on, so a toast says the mix is too heavy, once for the mix."""
    page.evaluate("""() => { AC.resume(); const t0 = performance.now(), c0 = AC.currentTime;
      Object.defineProperty(AC, 'currentTime', { configurable: true, get: () => c0 + (performance.now() - t0) / 1000 * 0.7 });
      CRATE.MX.on = true; CRATE.MX.opened = 'heavy'; }""")
    page.wait_for_function("AC.state==='running'")
    page.wait_for_function("!document.getElementById('toast').hidden&&document.getElementById('toast').textContent.includes('too heavy')", timeout=15000)
    assert "30% slow" in page.text_content("#toast")
    page.evaluate("delete AC.currentTime; CRATE.MX.on = false")


# the mix's output: [time, rms] a block (a ScriptProcessor: it runs on the page's thread, so a busy page gets its blocks
# late, bunched, stamped with one playbackTime, or overwritten; fine for a level, not for a jump between two samples).
# __jump(on): the biggest jump from one sample to the next in the last ~0.7 s (on: only in the 50 ms from where silence
# ends; null if it doesn't), read from an analyser: the audio thread fills it, the samples as rendered, however busy the page.
IDLE_TAP = r"""() => { const MX = CRATE.MX, ctx = MX.master.context, src = MX.master;
  const sp = ctx.createScriptProcessor(1024, 2, 2), sink = ctx.createGain(); sink.gain.value = 0; window.__lv = [];
  sp.onaudioprocess = e => { const a = e.inputBuffer.getChannelData(0); let s = 0;
    for (let i = 0; i < a.length; i++) s += a[i] * a[i];
    __lv.push([ctx.currentTime, Math.sqrt(s / a.length)]); };
  src.connect(sp); sp.connect(sink); sink.connect(ctx.destination);
  const split = ctx.createChannelSplitter(2), an = ctx.createAnalyser(); an.fftSize = 32768;
  src.connect(split); split.connect(an, 0); an.connect(sink);
  window.__jump = on => { const a = new Float32Array(an.fftSize); an.getFloatTimeDomainData(a); let i0 = 1, i1 = a.length, d = 0;
    if (on) { i0 = a.findIndex(x => Math.abs(x) > 1e-4); if (i0 < 1) return null; i1 = Math.min(a.length, i0 + Math.round(0.05 * ctx.sampleRate)); }
    for (let i = i0; i < i1; i++) d = Math.max(d, Math.abs(a[i] - a[i - 1]));
    return d; }; }"""


def test_muted_tracks_idle_and_come_back(site, page):
    """A muted track costs nothing: once its volume has glided to 0 its chain idles (its input on a silent sink, its
    volume feeding nothing, its breath stage and hall with it) while its source plays on in time. Soloing idles the
    rest the same way. Unmuted, it is wired back at once and glides in without a click (no jump in the waveform
    bigger than the music's own), and a snapshot that has it playing brings it back too."""
    _mixer(site, page)
    page.wait_for_function("CRATE.MX.on&&CRATE.MX.mast&&CRATE.MX.mast.chain", timeout=10000)
    page.evaluate("BREATH.put('vocals','hall',0.6)")
    page.wait_for_function("(c=>c&&c._br&&c._br.cv)(CRATE.MX.slots.vocals._c)", timeout=10000)
    idle = "CRATE.MX.order.filter(id=>CRATE.MX.slots[id]&&CRATE.MX.slots[id]._c&&CRATE.MX.slots[id]._c.idle).sort()"
    assert page.evaluate(idle) == []
    page.click("#sncap")                                                          # A: everything playing
    page.wait_for_function("CRATE.MX.snaps.length===1")
    page.evaluate(IDLE_TAP)
    page.click('[data-mxsolo="vocals"]')
    others = sorted(page.evaluate("CRATE.MX.order.filter(id=>id!=='vocals'&&CRATE.MX.slots[id]&&CRATE.MX.slots[id]._c)"))
    page.wait_for_function(f"JSON.stringify({idle})==={json.dumps(json.dumps(others, separators=(',', ':')))}", timeout=3000)
    page.wait_for_timeout(1500)
    t0 = page.evaluate("AC.currentTime")
    lv = lambda a, b: [x for x in page.evaluate("__lv") if a <= x[0] < b]
    solo = lv(t0 - 1, t0)
    assert np.median([x[1] for x in solo]) > 0.005
    steady0 = page.evaluate("__jump(false)")                                      # (the solo's own biggest jump)
    page.click('[data-mxmute="vocals"]')                                          # all muted: silence, all idle
    page.wait_for_function(f"{idle}.includes('vocals')", timeout=3000)
    assert page.evaluate("CRATE.MX.slots.vocals._c._br.cv!=null")                 # (the stage stays, idle with it)
    page.wait_for_timeout(500)
    t1 = page.evaluate("AC.currentTime")
    assert max(x[1] for x in lv(t1 - 0.4, t1)) < 1e-4
    page.click("#sncap")                                                          # B: vocals muted
    page.wait_for_function("CRATE.MX.snaps.length===2")
    # unmuted: back at once, no click: where the silence ends (read on the audio thread a quarter second after the unmute),
    # no jump between two samples bigger than 1.5 times the music's own (the solo's, and the track's once back). A missing
    # glide clicks every time; a read too late to hold the unmute (a very busy machine) doesn't count, and it is tried again.
    tries = []
    for k in range(3):
        if k:
            page.click('[data-mxmute="vocals"]')
            page.wait_for_function(f"{idle}.includes('vocals')", timeout=3000)
            page.wait_for_timeout(700)
        page.click('[data-mxmute="vocals"]')
        assert "vocals" not in page.evaluate(idle)
        t2 = page.evaluate("AC.currentTime")
        page.wait_for_timeout(250)
        jump = page.evaluate("__jump(true)")
        page.wait_for_timeout(1250)
        back = lv(t2 + 0.3, t2 + 1.3)
        assert np.median([x[1] for x in back]) > 0.5 * np.median([x[1] for x in solo])
        steady = max(steady0, page.evaluate("__jump(false)"))
        tries.append((jump, steady))
        if jump is not None and jump <= 1.5 * steady + 1e-3:
            break
    else:
        raise AssertionError(("a jump at every unmute", tries))
    # snapshots: B (vocals muted; a snapshot keeps no solo) idles it, A (all playing) brings every track back
    page.click('[data-sn="1"]')
    page.wait_for_function(f"CRATE.MX.snapSel===1&&JSON.stringify({idle})==='[\"vocals\"]'", timeout=5000)
    page.click('[data-sn="0"]')
    page.wait_for_function(f"CRATE.MX.snapSel===0&&{idle}.length===0", timeout=5000)
    page.wait_for_timeout(1000)
    t3 = page.evaluate("AC.currentTime")
    assert np.median([x[1] for x in lv(t3 - 0.8, t3)]) > 0.5 * np.median([x[1] for x in solo])   # (back from idle: not silence; the full mix needn't measure louder than the solo)


def test_a_chain_idles_after_its_scheduled_mute_and_wakes_at_once(page):
    """Scheduled ahead (the strip applies a blend's settings at a time to come): a chain whose volume goes to 0 at t
    idles only half a second after t; one whose volume goes up later is live at once, before its fade starts. Offline
    nothing idles (no timers run alongside a render)."""
    o = page.evaluate("""async () => {
      const BL = BLEND, c = BL.mkChain(AC, AC.destination, BL.duckBus(AC)), out = [];
      const mix = gain => ({ gain, eq: [0, 0, 0], send: 0, delay: 0.1, harm: 0, rev: 0, key: false, duck: 0 });
      const wait = ms => new Promise(r => setTimeout(r, ms));
      BL.applyChain(c, mix(0), AC.currentTime + 1); await wait(800); out.push(c.idle);
      await wait(1000); out.push(c.idle);
      BL.applyChain(c, mix(1), AC.currentTime + 2); out.push(c.idle);
      c.drop();
      const off = new OfflineAudioContext(1, 128, 44100), d = BL.mkChain(off, off.destination, BL.duckBus(off));
      BL.applyChain(d, mix(0), 0); await wait(700); out.push(d.idle);
      return out; }""")
    assert o == [False, True, False, False]


def test_an_fx_order_chain_plays_as_before_and_idles(page):
    """A track with an FX order and the 8-band EQ: its harmonics and delay are wired in and out where the order puts
    them (a flat EQ and the first order play exactly as the chain without one), and muted it idles and wakes as any
    chain does, through a new order while idle and back to no order."""
    o = page.evaluate("""async () => {
      const BL = BLEND, sr = 44100, n = sr;
      const mix = (gain, extra) => ({ gain, eq: [0, 0, 0], send: 0.4, delay: 0.1, fb: 0.4, harm: 1, hk: 'drive', rev: 0, key: false, duck: 0, ...extra });
      // (flat: six bells at 0 dB, the low and high cuts off; a fresh track's default keeps its cuts on at 20 Hz and 20 kHz,
      //  a phase shift no ear hears but a sample-by-sample comparison would)
      const flat = BL.eq8({ eq: [0, 0, 0] }).map(b => ({ ...b, on: b.type === 'peaking' })), out = {};
      for (const [name, extra] of [['plain', {}], ['ordered', { fxOrder: BL.FX_ORDER, eq8: flat }]]) {
        const ctx = new OfflineAudioContext(1, n, sr), c = BL.mkChain(ctx, ctx.destination, BL.duckBus(ctx));
        BL.applyChain(c, mix(1, extra), 0);
        const o = ctx.createOscillator(), g = ctx.createGain(); o.frequency.value = 110; g.gain.value = 0.3;
        g.gain.setValueAtTime(0, 0.25); o.connect(g); g.connect(c.in); o.start();
        out[name] = { y: (await ctx.startRendering()).getChannelData(0), hon: c.hon.drive, loop: !!c.loop };
      }
      let d = 0, e = 0, tail = 0;
      for (let i = 0; i < n; i++) { d = Math.max(d, Math.abs(out.plain.y[i] - out.ordered.y[i])); e = Math.max(e, Math.abs(out.plain.y[i])); }
      for (let i = Math.round(0.3 * sr); i < Math.round(0.5 * sr); i++) tail = Math.max(tail, Math.abs(out.ordered.y[i]));   // (the echoes)
      // live: muted, it idles; a new order while idle, then woken; then muted, back to no order, woken
      await AC.resume();
      const bus = BL.duckBus(AC), tap = AC.createGain(), c = BL.mkChain(AC, tap, bus);
      const sp = AC.createScriptProcessor(1024, 1, 1), sink = AC.createGain(); sink.gain.value = 0; let lv = 0;
      sp.onaudioprocess = ev => { const a = ev.inputBuffer.getChannelData(0); let s = 0; for (const x of a) s += x * x; lv = Math.sqrt(s / a.length); };
      tap.connect(sp); sp.connect(sink); sink.connect(AC.destination);
      const osc = AC.createOscillator(); osc.frequency.value = 220; osc.connect(c.in); osc.start();
      const wait = ms => new Promise(r => setTimeout(r, ms)), now = () => AC.currentTime, steps = [];
      const ord = { fxOrder: BL.FX_ORDER, eq8: flat };
      BL.applyChain(c, mix(1, ord), now()); await wait(500); steps.push([c.idle, lv]);
      BL.applyChain(c, mix(0, ord), now()); await wait(1200); steps.push([c.idle, lv]);
      BL.applyChain(c, mix(0, { fxOrder: ['rev', 'dly', 'eq', 'harm', 'spatial', 'duck'], eq8: flat }), now()); await wait(200); steps.push([c.idle, lv]);
      BL.applyChain(c, mix(1, { fxOrder: ['rev', 'dly', 'eq', 'harm', 'spatial', 'duck'], eq8: flat }), now()); steps.push([c.idle, 0]); await wait(600); steps.push([c.idle, lv]);
      BL.applyChain(c, mix(0, {}), now()); await wait(1200); steps.push([c.idle, lv]);
      BL.applyChain(c, mix(1, {}), now()); await wait(600); steps.push([c.idle, lv, !!c.ordered]);
      osc.stop(); c.drop(); sp.disconnect();
      return { d, e, tail, hon: [out.plain.hon, out.ordered.hon], loop: [out.plain.loop, out.ordered.loop], steps }; }""")
    assert o["hon"] == [True, True] and o["loop"] == [True, True]
    assert o["d"] < 1e-3 * o["e"] and o["tail"] > 0.01, o                         # the same sound: harmonics, echoes and all
    st = o["steps"]
    assert [x[0] for x in st] == [False, True, True, False, False, True, False], st
    loud = st[0][1]
    assert loud > 0.01 and st[1][1] < 1e-4 and st[2][1] < 1e-4 and st[5][1] < 1e-4, st
    assert st[4][1] > 0.5 * loud and st[6][1] > 0.5 * loud and st[6][2] is False, st


def test_audio_buffer_setting(site, page):
    """The audio buffer is a line in 🎹 MIDI controller and audio (not in the mixer's bar): stable (the default, a
    bigger buffer, so a heavy mix has time to render) or low latency. A click switches it for the next reload and says
    so; the line keeps it, and the page's context then has it."""
    _mixer(site, page)
    assert page.locator(".mxtop [data-audiobuf],#mxbuf").count() == 0              # out of the bar
    assert page.evaluate("AC.baseLatency") > 0.015                                # stable: the bigger buffer
    page.evaluate("midiPanel()")
    assert page.get_attribute('#midipanel [data-audiobuf="stable"]', "aria-pressed") == "true"
    page.click('#midipanel [data-audiobuf="low"]')
    assert page.evaluate("localStorage.getItem('dcAudioBuf')") == "low"
    page.wait_for_function("document.getElementById('toast').textContent.includes('once you reload')")
    assert page.get_attribute('#midipanel [data-audiobuf="low"]', "aria-pressed") == "true" and "↻" in page.inner_text("#midipanel .midibuf")
    page.reload()
    page.wait_for_function("typeof S!=='undefined'&&typeof AC!=='undefined'")
    assert page.evaluate("AC.baseLatency") < 0.012
    page.evaluate("midiPanel()")                                                  # kept: low latency, playing now
    assert page.get_attribute('#midipanel [data-audiobuf="low"]', "aria-pressed") == "true" and "↻" not in page.inner_text("#midipanel .midibuf")
    page.evaluate("localStorage.removeItem('dcAudioBuf')")


def _visited(browser, page, ms=2000):
    """How many audio nodes the render visits each block (a trace of the page's audio thread): a node merely silent
    still costs its visit, so this is what a mix costs over time."""
    browser.start_tracing(page=page, categories=["webaudio", "disabled-by-default-webaudio.audionode"])
    page.wait_for_timeout(ms)
    ev = json.loads(browser.stop_tracing())
    ev = ev["traceEvents"] if isinstance(ev, dict) else ev
    q = sum(1 for e in ev if e.get("name") == "RealtimeAudioDestinationHandler::Render" and e.get("ph") == "X")
    n = sum(1 for e in ev if e.get("name") == "AudioHandler::ProcessIfNecessary" and e.get("ph") == "X")
    assert q > 50
    return n / q


def test_a_playing_mix_costs_the_same_over_time(site, page, browser):
    """The bug: a big mix played fine for minutes, then went silent. A mix with Spatial FX (Hall) breathing, a
    one-shot hitting and a delay on: what the render visits each block stays the same as it plays on (several minutes
    of breathing skipped through), so nothing piles up. A harmonics path at 0 and a delay that is off are not in the
    graph at all (left in, fed silence, they were still visited every block), and a delay switched on again starts
    from an empty line."""
    _mixer(site, page)
    sid = _one_shot(page)
    page.evaluate(f"CRATE.MX.slots['{sid}'].steps=[0,4,8,12]")
    page.wait_for_function("CRATE.MX.on&&CRATE.MX.mast&&CRATE.MX.mast.chain", timeout=10000)
    ids = page.evaluate("CRATE.MX.order.filter(id=>CRATE.MX.slots[id]&&CRATE.MX.slots[id]._c)")
    page.evaluate("ids=>ids.forEach(id=>{BREATH.put(id,'hall',0.6);BREATH.put(id,'dist',0.5)})", ids)
    _bus(page); page.click("#bron")
    page.evaluate("CRATE.TR.set('vocals','dly',50)")
    page.wait_for_function("CRATE.MX.slots.vocals._c.loop===true")
    page.wait_for_timeout(3000)
    first = _visited(browser, page)
    for k in range(1, 7):                                                         # six minutes on
        page.evaluate(f"BREATH.skip={60 * k}")
        page.wait_for_timeout(1500)
    last = _visited(browser, page)
    assert last <= 1.1 * first, (first, last)
    hon = page.evaluate("CRATE.MX.order.filter(id=>CRATE.MX.slots[id]&&CRATE.MX.slots[id]._c).map(id=>[CRATE.MX.slots[id].harm||0,CRATE.MX.slots[id]._c.hon])")
    assert all(not h["drive"] and not h["oct"] for a, h in hon if not a), hon
    assert page.evaluate("CRATE.MX.order.filter(id=>id!=='vocals'&&CRATE.MX.slots[id]&&CRATE.MX.slots[id]._c&&CRATE.MX.slots[id]._c.loop).length") == 0
    # the delay off: its loop out once it has rung out; on again, a new (empty) line
    page.evaluate("CRATE.TR.set('vocals','dly',0)")
    page.wait_for_function("CRATE.MX.slots.vocals._c.loop===false", timeout=6000)
    page.evaluate("window.__dl=CRATE.MX.slots.vocals._c.dl;CRATE.TR.set('vocals','dly',50)")
    assert page.evaluate("CRATE.MX.slots.vocals._c.loop===true&&CRATE.MX.slots.vocals._c.dl!==__dl")
    page.evaluate("BREATH.skip=0")


def test_a_cleared_mix_lets_go_of_its_breath(site, page):
    """Nothing of a mix with Spatial FX keeps rendering once it is cleared (or another is opened, which retires every
    slot the same way): each old chain's breath stage, its hall's convolver with it, is taken out."""
    _mixer(site, page)
    page.wait_for_function("CRATE.MX.on", timeout=10000)
    page.evaluate("['vocals','other'].forEach(id=>BREATH.put(id,'hall',0.6))")
    page.wait_for_function("['vocals','other'].every(id=>(c=>c&&c._br&&c._br.cv)(CRATE.MX.slots[id]._c))", timeout=10000)
    page.evaluate("window.__old=CRATE.MX.order.map(id=>CRATE.MX.slots[id]&&CRATE.MX.slots[id]._c).filter(Boolean)")
    _menu(page, "mxclear")
    if page.evaluate("Object.keys(CRATE.MX.slots).length"): _menu(page, "mxclear")   # (sure?)
    assert page.evaluate("Object.keys(CRATE.MX.slots).length") == 0
    page.wait_for_function("__old.every(c=>!c._br)", timeout=8000)
    assert page.evaluate("__old.every(c=>!c.hon.drive&&!c.hon.oct)")


# the mixer's output after its master chain (what you hear), as the master check records it: [time, rms, non-finite]
BREATH_TAP = r"""() => { const MX = CRATE.MX, ctx = MX.master.context, src = MX.mast && MX.mast.on && MX.mast.chain ? MX.mast.chain.out : MX.master;
  const sp = ctx.createScriptProcessor(2048, 2, 2), sink = ctx.createGain(); sink.gain.value = 0; window.__lv = [];
  sp.onaudioprocess = e => { const a = e.inputBuffer.getChannelData(0), b = e.inputBuffer.getChannelData(1); let s = 0, bad = 0;
    for (let i = 0; i < a.length; i++) { if (!Number.isFinite(a[i]) || !Number.isFinite(b[i])) bad++; else s += a[i] * a[i] + b[i] * b[i]; }
    __lv.push([ctx.currentTime, Math.sqrt(s / (2 * a.length)), bad]); };
  src.connect(sp); sp.connect(sink); sink.connect(ctx.destination); window.__tap = () => { try { src.disconnect(sp); } catch (e) { } sp.disconnect(); sink.disconnect(); }; }"""


def _levels(page, a, b):
    """The tapped output between AC times a and b: (median of 46 ms blocks' rms, quietest 0.5 s rms, non-finite)."""
    lv = [x for x in page.evaluate("__lv") if a <= x[0] < b]
    assert len(lv) > 5, (a, b, len(lv))
    r = np.array([x[1] for x in lv])
    w = max(1, int(0.5 / 0.046))
    quiet = min(np.sqrt((r[i:i + w] ** 2).mean()) for i in range(0, max(1, len(r) - w + 1)))
    return float(np.median(r)), float(quiet), sum(x[2] for x in lv)


def test_breath_never_mutes_the_mix(site, page):
    """The bug: Breath on muted the whole mix, and it stayed muted a while after Breath off. A mashup of song stems, a
    one-shot and a drum rack with every breath knob set on every track: breathing on (deep, five minutes in) the
    output after the master chain stays loud and finite; breathing off and the knobs reset, every stage is out within
    two seconds and the level is back. Only a track with Hall up has a hall; a track with nothing set has no stage."""
    _mixer(site, page)
    _one_shot(page)
    n0 = page.evaluate("CRATE.MX.order.length")
    add_track(page, "rack")
    page.wait_for_function(f"CRATE.MX.order.length==={n0 + 1}&&(p=>p&&p.pads&&p.pads.length&&p._ready&&p.pads.every(x=>x._buf))(CRATE.MX.slots[CRATE.MX.order.at(-1)])", timeout=60000)
    rid = page.evaluate("CRATE.MX.order.at(-1)")
    page.evaluate(f"CRATE.MX.slots['{rid}'].pads.forEach((x,j)=>x.steps=[2*j,8+j])")
    page.wait_for_function("CRATE.MX.on&&CRATE.MX.mast&&CRATE.MX.mast.chain", timeout=10000)
    ids = page.evaluate("CRATE.MX.order.filter(id=>CRATE.MX.slots[id])")
    page.evaluate(BREATH_TAP)
    page.wait_for_timeout(2500)
    t0 = page.evaluate("AC.currentTime")
    base, _, bad = _levels(page, t0 - 2, t0)
    assert base > 0.01 and bad == 0
    assert page.evaluate("CRATE.MX.order.some(id=>CRATE.MX.slots[id]&&CRATE.MX.slots[id]._c&&CRATE.MX.slots[id]._c._br)") is False
    # every knob set on every track but "other" (nothing set there), then the mix breathing, five minutes in
    page.evaluate("""ids=>{ids.filter(id=>id!=='other').forEach(id=>{for(const [n,v] of Object.entries({hall:0.6,dist:0.8,wall:0.7,width:0.5,vowel:0.6,shadow:0.5}))BREATH.put(id,n,v)})}""", ids)
    page.evaluate("BREATH.skip=300")
    _bus(page); page.click("#bron")
    assert page.evaluate("CRATE.MX.breath.on") is True
    page.wait_for_function("(ids=>ids.filter(id=>id!=='other').every(id=>(c=>c&&c._br&&c._br.cv)(CRATE.MX.slots[id]._c)))(%s)" % json.dumps(ids), timeout=10000)
    assert page.evaluate("!CRATE.MX.slots.other._c._br")
    page.wait_for_timeout(3000)
    t1 = page.evaluate("AC.currentTime")
    on, quiet, bad = _levels(page, t1 - 3, t1)
    assert bad == 0 and quiet > 0.15 * base and on > 0.3 * base, (base, on, quiet)
    assert any(max(P["q"].values() or [0]) > 0.05 for P in page.evaluate("BREATH.now.tracks").values())   # (it breathes)
    # off, and the knobs back to neutral: out at once, the level back
    _bus(page); page.click("#bron")
    for id_ in ids:
        page.evaluate("id=>{const b=CRATE.MX.breath;if(b.tracks)delete b.tracks[id];BREATH.kick()}", id_)
    t2 = page.evaluate("AC.currentTime")
    page.wait_for_function("CRATE.MX.order.every(id=>!(CRATE.MX.slots[id]&&CRATE.MX.slots[id]._c&&CRATE.MX.slots[id]._c._br))", timeout=4000)
    assert page.evaluate("AC.currentTime") - t2 < 2.5
    page.wait_for_timeout(1500)
    t3 = page.evaluate("AC.currentTime")
    after, quiet, bad = _levels(page, t3 - 1.2, t3)
    assert bad == 0 and after > 0.5 * base and quiet > 0.2 * base, (base, after, quiet)
    page.evaluate("__tap();CRATE.mxPlay(false)")


def test_breath_knobs_on_a_track(site, page):
    """Breath on a track: a device on every row (nothing set: dark, no stage), its menu has the knobs as numbers like
    reverb's (Hall, Distance, Wall with its cutoff, Width, Vowel, Shadow on a stem track), whether the track breathes
    with the mix, and reset. A knob is heard held where it is set without the mix breathing, and saved; breathing on
    the mix moves it below that; the mix's own breath is not saved until something of it is set."""
    _mixer(site, page)
    assert page.evaluate("JSON.parse(localStorage.getItem('dcStems')).breath") is None
    _device(page,'vocals',None)
    assert page.locator('[data-dev="breath"]').count()==1
    assert page.locator("#brdepth").count() == 0
    _device(page,'vocals',None)

    # the open menu is on top of the rows below it (the element at its middle is the menu) and shown unfaded
    assert page.evaluate("""(()=>{const m=document.querySelector('.brcontrols'),r=m.getBoundingClientRect(),
      e=document.elementFromPoint(r.left+r.width/2,r.top+r.height/2);return !!e&&m.contains(e)})()""")
    assert page.evaluate("getComputedStyle(document.querySelector('.brdev')).opacity") == "1"
    keys = page.evaluate("[...document.querySelectorAll('.brcontrols [data-v]')].map(e=>e.dataset.v.split(':')[1])")
    assert keys == ["brhall", "brdist", "brwall", "brwidth", "brvowel", "brshadow"]
    assert page.inner_text('[data-v="vocals:brwall"] output') == "off" and page.inner_text('[data-v="vocals:brwidth"] output') == "100 %"
    page.evaluate("CRATE.TR.set('vocals','brhall',40)")
    page.evaluate("CRATE.TR.set('vocals','brwall',60)")
    assert page.inner_text('[data-v="vocals:brwall"] output') == "1.5 kHz" and page.inner_text('[data-v="vocals:brhall"] output') == "40 %"
    saved = page.evaluate("JSON.parse(localStorage.getItem('dcStems')).breath")
    assert saved == {"v": 2, "on": False, "tracks": {"vocals": {"hall": 0.4, "wall": 0.6}}}
    assert page.locator('[data-v="vocals:brhall"]').count()==1
    # held: the stage at the knobs, its hall in, without the mix breathing
    page.wait_for_function("(s=>s&&s.cv)(CRATE.MX.slots.vocals._c._br)")
    P = page.evaluate("BREATH.now.tracks.vocals")
    assert abs(P["sub_wet"] - 0.4) < 1e-9 and abs(P["lp_hz"] - 1500) < 1 and P["q"] == {}
    assert page.evaluate("!CRATE.MX.slots.bass._c._br")                                # (nothing set on bass)
    # a one-shot or a rack has no shadow (only stem parts have one)
    sid = _one_shot(page)
    _device(page,sid,None)

    assert page.locator(f'.brcontrols [data-v="{sid}:brshadow"]').count() == 0 and page.locator(f'.brcontrols [data-v="{sid}:brhall"]').count() == 1
    # breathing: the mix's controls, then the knob moves below where it is set, from dry
    _bus(page); page.click("#bron")
    assert page.locator("#brdepth").count() == 1 and page.evaluate("CRATE.MX.breath.on") is True
    for _ in range(4):
        page.click("#brskip")
    page.wait_for_function("BREATH.now&&BREATH.now.t>240&&BREATH.now.tracks.vocals&&'sub' in BREATH.now.tracks.vocals.q")
    P = page.evaluate("BREATH.now.tracks.vocals")
    assert 0 <= P["sub_wet"] <= 0.4 + 1e-9 and P["lp_hz"] >= 1500 - 1
    # the track's breathe off: held at its knobs again
    _device(page,'vocals',None)

    page.click('[data-brbreathe="vocals"]')
    assert page.evaluate("CRATE.MX.breath.tracks.vocals.breathe") is False
    page.wait_for_function("BREATH.now.tracks.vocals&&Math.abs(BREATH.now.tracks.vocals.sub_wet-0.4)<1e-9")
    # reset: nothing set, the stage out
    page.click('[data-brdef="vocals"]')
    assert page.evaluate("(CRATE.MX.breath.tracks||{}).vocals") is None
    page.wait_for_function("!CRATE.MX.slots.vocals._c._br", timeout=5000)
    # the shadow: the vocals part stretched into a wash 8 to 50 times its length, from the server's cache
    d = page.evaluate("""(async()=>{const p=CRATE.MX.slots.vocals,b=await BREATH.shadowBuf({track:p.track,stem:'vocals',bar0:p.bar0,n:p.n,k:p.k||1,
        bpm:CRATE.MX.bpm,semis:CRATE.TR.semis(p.semis||0,p),legacy:!!p.legacyLoop});return [b.duration,p.buf.duration]})()""")
    assert 7.9 * d[1] < d[0] < 50.1 * d[1]
    _bus(page); page.click("#bron")
    assert page.evaluate("JSON.parse(localStorage.getItem('dcStems')).breath.on") is False


def test_a_duplicated_track_keeps_its_spatial_fx(site, page):
    """Duplicate copies a track's Spatial FX knobs (kept for the whole mix by track id) to the copy, which is then its
    own: changing the copy's knobs leaves the original's as they were."""
    _mixer(site, page)
    page.evaluate("CRATE.TR.set('vocals','brhall',40)")
    page.evaluate("CRATE.TR.set('vocals','brwall',60)")
    n = page.evaluate("CRATE.MX.order.length")
    _more(page, "vocals"); page.click('[data-mxrow="vocals"] [data-mxdup]')
    page.wait_for_function(f"CRATE.MX.order.length==={n + 1}")
    nid = page.evaluate("CRATE.MX.order[CRATE.MX.order.indexOf('vocals')+1]")
    saved = page.evaluate("JSON.parse(localStorage.getItem('dcStems')).breath.tracks")
    assert saved[nid] == saved["vocals"] == {"hall": 0.4, "wall": 0.6}
    _device(page,nid,None)
    assert page.inner_text(f'[data-v="{nid}:brhall"] output')=='40 %'
    page.evaluate(f"CRATE.TR.set('{nid}','brhall',10)")
    saved = page.evaluate("JSON.parse(localStorage.getItem('dcStems')).breath.tracks")
    assert saved[nid]["hall"] == 0.1 and saved["vocals"]["hall"] == 0.4


def test_spatial_modulation_controls(site, page):
    """The modulation's own controls: in the top bar (while it modulates) its speed, free or with the bars, and its
    density; in a track's Spatial FX menu (only while the mix modulates or once set) its amount, speed and priority
    as numbers and which knobs move. Each is saved only away from its default; a held knob stays where it is set while
    the mix modulates; with no swing the meter shows the track at its knobs; a duplicate keeps them all."""
    _mixer(site, page)
    page.evaluate("CRATE.TR.set('vocals','brhall',40)")
    _device(page,'vocals',None)

    assert page.locator(".brcontrols .brmod").count() == 0 and page.locator("#brpace").count() == 0
    _bus(page); page.click("#bron")
    assert page.locator(".brcontrols .brmod").count() == 1
    page.locator('.bradvanced summary').click()
    keys = page.evaluate("[...document.querySelectorAll('.brmod [data-v]')].map(e=>e.dataset.v.split(':')[1])")
    assert keys == ["bramt", "brspd", "brprio"]
    assert [page.inner_text(f'[data-v="vocals:{k}"] output') for k in keys] == ["100 %", "1×", "1×"]
    assert page.locator('.brmod [data-brhold="vocals"]').count() == 6                   # (a stem track: Shadow too)
    page.evaluate("CRATE.TR.set('vocals','bramt',50)")
    page.evaluate("CRATE.TR.set('vocals','brspd',BREATH.TIMES.indexOf(2))")
    page.evaluate("CRATE.TR.set('vocals','brprio',BREATH.TIMES.indexOf(0.5))")
    assert page.inner_text('[data-v="vocals:brspd"] output') == "2×" and page.inner_text('[data-v="vocals:brprio"] output') == "0.5×"
    page.click('[data-brhold="vocals"][data-brknob="hall"]')
    assert page.get_attribute('[data-brhold="vocals"][data-brknob="hall"]', "aria-pressed") == "false"
    page.select_option("#brpace", "s:32")
    _set(page, "#brdens", 150, ("input", "change"))
    saved = page.evaluate("JSON.parse(localStorage.getItem('dcStems')).breath")
    assert saved == {"v": 2, "on": True, "seed": 1, "sync": 32, "density": 1.5,
                     "tracks": {"vocals": {"hall": 0.4, "amount": 0.5, "speed": 2, "prio": 0.5, "hold": ["hall"]}}}
    # Hall held, the only knob set: the track sits at it while the mix modulates
    page.evaluate("BREATH.skip=300;BREATH.kick()")
    page.wait_for_function("BREATH.now&&BREATH.now.tracks.vocals&&Math.abs(BREATH.now.tracks.vocals.sub_wet-0.4)<1e-9")
    assert page.evaluate("Object.keys(BREATH.now.tracks.vocals.q).length") == 0
    # free again: a rate; back at the defaults, nothing of them saved
    page.select_option("#brpace", "r:0.04")
    b = page.evaluate("JSON.parse(localStorage.getItem('dcStems')).breath")
    assert b["rate"] == 0.04 and "sync" not in b
    page.select_option("#brpace", "r:0.02")
    _set(page, "#brdens", 100, ("input", "change"))
    b = page.evaluate("JSON.parse(localStorage.getItem('dcStems')).breath")
    assert "rate" not in b and "density" not in b
    # no swing (amount 0, nothing held): modulating, the meter shows the track at its knobs
    page.click('[data-brhold="vocals"][data-brknob="hall"]')
    page.evaluate("CRATE.TR.set('vocals','bramt',0)")
    page.wait_for_function("(e=>e&&e.style.getPropertyValue('--v')==='1.000')(document.querySelector('[data-brm=\"vocals\"]'))")
    # a duplicate keeps them
    n = page.evaluate("CRATE.MX.order.length")
    _more(page, "vocals"); page.click('[data-mxrow="vocals"] [data-mxdup]')
    page.wait_for_function(f"CRATE.MX.order.length==={n + 1}")
    nid = page.evaluate("CRATE.MX.order[CRATE.MX.order.indexOf('vocals')+1]")
    tr = page.evaluate("JSON.parse(localStorage.getItem('dcStems')).breath.tracks")
    assert tr[nid] == tr["vocals"] == {"hall": 0.4, "amount": 0, "speed": 2, "prio": 0.5}


def test_an_older_mix_with_breath_loads_as_it_sounded(site, page):
    """A mix saved before the knobs (breath: {on, seed, depth, tracks: {fx, depth}}) loads as it was saved and breathes
    as it did (the same settings as the server's mapping, which matches the older conductor); its knobs show the depth
    its effects reached, and the first change turns it into knobs without changing how it sounds."""
    from digitalcrate.mix import breath as B
    _mixer(site, page)
    old = dict(on=True, seed=3, depth=0.8, tracks=dict(other=dict(fx=["sub", "vowel"], depth=0.7)))
    page.evaluate("b=>{CRATE.MX.breath=b;CRATE.mxSave()}", old)
    page.reload()
    page.wait_for_function("typeof st!=='undefined'&&st.tab==='M'&&CRATE.MX.breath", timeout=30000)
    assert page.evaluate("CRATE.MX.breath") == old
    assert page.evaluate("BREATH.get('vocals','hall')") == B.track(old, "vocals", "vocals")["hall"]
    assert page.evaluate("BREATH.get('other','vowel')") == B.track(old, "other", "other")["vowel"]
    tracks = page.evaluate("CRATE.MX.order.filter(id=>CRATE.MX.slots[id]).map(id=>[id,CRATE.MX.roles[id]||id])")
    before = page.evaluate("([ids])=>{const c=CRATE.MX.breath,r=BREATH.conduct(c,ids,400,[]);return Object.fromEntries(ids.map(([id,role])=>[id,BREATH.paramsAt(BREATH.track(c,id,role),r.cur[id]||null,250,BREATH.swing(c))]))}", [tracks])
    page.evaluate("BREATH.put('drums','hall',BREATH.get('drums','hall'))")   # (a change, to the same: the knobs now)
    b = page.evaluate("CRATE.MX.breath")
    assert b["v"] == 2 and b["on"] is True and "depth" not in b and abs(b["tracks"]["vocals"]["hall"] - 0.48) < 1e-12
    after = page.evaluate("([ids])=>{const c=CRATE.MX.breath,r=BREATH.conduct(c,ids,400,[]);return Object.fromEntries(ids.map(([id,role])=>[id,BREATH.paramsAt(BREATH.track(c,id,role),r.cur[id]||null,250,BREATH.swing(c))]))}", [tracks])
    for id_, P in before.items():
        for k in ("sub_wet", "shelf_db", "level_db", "lp_hz", "width", "balance", "shadow"):
            assert abs(P[k] - after[id_][k]) < 1e-9 * max(1, abs(P[k])), (id_, k)


def test_breath_follows_the_strip_run(site, page):
    """In the play strip the breath clock is the run's own time: at the start of A it is 0; with the master halfway
    through A › B it is A's hold plus half the transition."""
    _strip(site, page)
    page.evaluate("CRATE.MX.breath={on:true,seed:3};CRATE.mxSave()")
    page.click("#snplay")
    page.wait_for_function("CRATE.PB.on&&CRATE.PB.ready&&CRATE.PB.playing", timeout=90000)
    page.wait_for_function("BREATH.now&&BREATH.now.t!=null")
    assert page.evaluate("BREATH.now.t") < 3
    _set(page, "#pbm", 50)
    page.wait_for_timeout(400)
    hold, bars = page.evaluate("[CRATE.MX.autoHold||8,CRATE.MX.trans[0].bars]")
    assert abs(page.evaluate("BREATH.now.t") - (hold * 4 + bars * 2) * 60 / 100) < 0.01
    assert page.evaluate("Object.keys(BREATH.now.tracks).length") >= 1


# ---------------------------------------------------------------------------------------------------- master check

def test_master_check_a_bounce_and_a_reference(page, tmp_path):
    """Master check: a bounce on disk is measured and explained (summary first, a card per topic with its verdict,
    the loudness and balance charts, the Live steps); a reference adds a side-by-side table. Nothing is kept."""
    t = np.arange(int(12 * SR)) / SR
    y = 0.08 * np.sin(2 * np.pi * 220 * t) * (1 + 0.3 * np.sin(2 * np.pi * 0.25 * t))
    y[-int(3 * SR):] *= np.linspace(1, 0, int(3 * SR))
    mix = np.stack([y, y]).astype(np.float32)
    mix = np.concatenate([mix, np.zeros((2, 2 * SR), np.float32)], axis=1)
    f, ref = tmp_path / "my mix.wav", tmp_path / "a reference.wav"
    sf.write(f, mix.T, SR, subtype="PCM_24")
    rng = np.random.default_rng(1).standard_normal(int(10 * SR)).astype(np.float32) * 0.1
    sf.write(ref, np.stack([rng, rng]).T, SR)
    page.click("#mcbtn")
    assert page.is_visible("#mcwrap")
    page.fill("#mcpath", str(f))
    page.click("#mcgo")
    page.wait_for_selector("#mcout .mcsum", timeout=60000)
    assert "Ready to release" in page.inner_text("#mcout .mcsum")
    keys = page.evaluate("[...document.querySelectorAll('#mcout .mccard')].map(c=>c.dataset.mckey)")
    for k in ("loudness", "peak", "dyn", "low", "dc", "end", "delivery"):
        assert k in keys
    loud = page.locator('#mcout [data-mckey="loudness"]')
    assert "LUFS" in loud.locator(".mcval").inner_text() and loud.locator(".mcv").inner_text() in ("Fine", "Worth a look", "Fix")
    assert page.locator("#mcloud svg path").count() == 1 and page.locator("#mcbal svg circle").count() == 10
    assert page.locator("#mcout .mcchain li").last.inner_text().startswith("Limiter")
    live = loud.locator("details.mclive")
    if live.count():
        live.locator("summary").click()
        assert "Utility" in live.locator("ol").inner_text()
    # hover the loudness chart: a crosshair and a tooltip
    page.locator("#mcloud svg").hover()
    assert page.is_visible("#mctip") and "LUFS" in page.inner_text("#mctip")
    # a reference: measured beside it
    page.fill("#mcrefpath", str(ref))
    page.click("#mcrefadd")
    page.wait_for_selector("#mcout .mctab", timeout=60000)
    assert page.locator("#mcout .mctab thead th").count() == 3
    assert "a reference.wav" in page.inner_text("#mcout .mctab")
    assert page.locator("#mcbal svg circle").count() == 20
    assert page.locator('#mcout [data-mckey="ref_tone"]').count() == 1
    page.click('[data-mcrefx="0"]')
    page.wait_for_function("!document.querySelector('#mcout .mctab')", timeout=60000)
    page.keyboard.press("Escape")
    assert not page.is_visible("#mcwrap")
    assert sorted(p.name for p in tmp_path.iterdir()) == ["a reference.wav", "my mix.wav"]


def test_master_check_records_the_mashup(site, page):
    """The Mashup as it plays: a few seconds of the mixer's output are recorded and checked (no ending or start
    cards: a recording has no edges)."""
    _mixer(site, page)
    page.click("#mcbtn")
    assert page.is_visible("#mcmixrow")
    page.evaluate("CRATE.master.record(4)")
    page.wait_for_selector("#mcout .mcsum", timeout=60000)
    keys = page.evaluate("[...document.querySelectorAll('#mcout .mccard')].map(c=>c.dataset.mckey)")
    assert "loudness" in keys and "end" not in keys and "start" not in keys
    assert "recorded" in page.inner_text('#mcout [data-mckey="delivery"]')
    page.evaluate("CRATE.mxPlay(false)")


def test_drum_review_files_a_hit_where_your_label_says(site, browser):
    """The drum check's review queue (/drumlabel?queue=review): a flagged hit plays with why it was flagged; your
    label files it under the subtype it names and takes it out of the queue; the Processing page links the queue."""
    import shutil
    import sqlite3
    db = sqlite3.connect(site["lib"] / "_data" / "samples.sqlite")
    db.row_factory = sqlite3.Row
    r = dict(db.execute("SELECT * FROM samples WHERE category='Percussion' AND subtype='Kick' AND kind='oneshot'")
             .fetchone())
    new = r["path"].replace(".wav", "_rv.wav").replace(r["id"], "rev001")
    shutil.copy(site["lib"] / r["path"], site["lib"] / new)
    r.update(id="rev001", path=new)
    r.pop("created_at", None)
    db.execute(f"INSERT INTO samples ({','.join(r)}) VALUES ({','.join('?' * len(r))})", list(r.values()))
    db.execute("INSERT INTO drum_review VALUES ('rev001', 'review', 'Kick', NULL, 'weak low end', 0, NULL, NULL)")
    db.commit()
    ctx = browser.new_context()
    pg = ctx.new_page()
    errors = []
    pg.on("pageerror", lambda e: errors.append(str(e)))
    moved = None
    try:
        pg.goto(site["base"] + "activity")
        pg.wait_for_selector("#dc a", timeout=30000)
        assert "1 to review" in pg.inner_text("#dc")
        pg.goto(site["base"] + "drumlabel?queue=review")
        pg.wait_for_selector("#grid button", timeout=30000)
        assert pg.inner_text("h1") == "Drum review"
        assert "filed as Kick · weak low end" in pg.inner_text("#info")
        for key in ("k", "x", "Enter"):
            pg.keyboard.press(key)
        pg.wait_for_selector("text=Nothing left to review", timeout=30000)
        got = db.execute("SELECT subtype, path FROM samples WHERE id='rev001'").fetchone()
        moved = got["path"]
        assert got["subtype"] == "Kick + Cymbal" and (site["lib"] / moved).exists()
        assert db.execute("SELECT done FROM drum_review WHERE sample_id='rev001'").fetchone()[0]
        assert json.loads(db.execute("SELECT pieces FROM drum_labels WHERE sample_id='rev001'").fetchone()[0]) == \
            ["kick", "crash"]
        assert not errors, errors
    finally:
        for t, col in (("samples", "id"), ("drum_review", "sample_id"), ("drum_labels", "sample_id"),
                       ("overrides", "sample_id")):
            db.execute(f"DELETE FROM {t} WHERE {col}='rev001'")
        db.commit()
        db.close()
        for p in (new, moved):
            if p:
                (site["lib"] / p).unlink(missing_ok=True)
        ctx.close()


def test_solo_is_exclusive_unless_cmd_is_held(site, page):
    """Soloing another track unsolos the soloed one; ⌘-click adds to the solos; clicking the one soloed track unsolos it."""
    _mixer(site, page)
    soloed = lambda: page.evaluate("CRATE.MX.order.filter(s=>CRATE.MX.slots[s]&&CRATE.MX.slots[s].solo)")
    a, b, c = page.evaluate("[...document.querySelectorAll('[data-mxsolo]')].map(e=>e.dataset.mxsolo).slice(0,3)")
    page.click(f'[data-mxsolo="{a}"]')
    assert soloed() == [a]
    page.click(f'[data-mxsolo="{b}"]')
    assert soloed() == [b]
    page.click(f'[data-mxsolo="{c}"]', modifiers=["Meta"])
    assert sorted(soloed()) == sorted([b, c])
    page.click(f'[data-mxsolo="{b}"]')
    assert soloed() == [c]


def test_a_tracks_own_reverb_is_a_shared_room_and_the_default_is_as_before(page):
    """A track's own reverb on its chain, offline and live. The impulse response with a pre-delay is the same response
    later (silence first); a high cut darkens what the track sends. Tracks with the same room, decay and pre-delay
    share one reverb beside the mixer's; settings that make the mixer's response (a high cut alone) send to the
    mixer's own; a track that sends nothing holds none; the last to let go of a shared one frees it."""
    o = page.evaluate("""async () => {
      const BL = BLEND, sr = 44100, out = {};
      const ctx0 = new OfflineAudioContext(2, 8, sr), a = BL.buildIR(ctx0, 'plate', 1.8), b = BL.buildIR(ctx0, 'plate', 1.8, 50), off = Math.floor(50 * sr / 1000);
      let same = b.length === a.length + off, silent = true;
      for (let ch = 0; ch < 2; ch++) { const x = a.getChannelData(ch), y = b.getChannelData(ch);
        for (let i = 0; i < off; i++) if (y[i]) silent = false;
        for (let i = 0; i < x.length; i++) if (x[i] !== y[i + off]) { same = false; break; } }
      out.ir = [same, silent, BL.makeIR(ctx0, 'hall', 2, 30) === BL.makeIR(ctx0, 'hall', 2, 30)];
      // offline: a click through a chain sending to the mixer's reverb, with and without a pre-delay and a high cut
      const run = async rvb => {
        const ctx = new OfflineAudioContext(2, sr, sr), bus = BL.duckBus(ctx); bus.rev = BL.reverb(ctx, ctx.destination, { type: 'plate', decay: 1.8 });
        const c = BL.mkChain(ctx, ctx.createGain(), bus);   // (its dry sound goes nowhere: the reverb alone is heard)
        BL.applyChain(c, { gain: 1, eq: [0, 0, 0], send: 0, delay: 0.1, fb: 0.35, harm: 0, hk: 'drive', rev: 0.5, key: false, duck: 0, ...(rvb ? { rvb } : {}) }, 0);
        const buf = ctx.createBuffer(1, 64, sr); buf.getChannelData(0)[0] = 1;
        const s = ctx.createBufferSource(); s.buffer = buf; s.connect(c.in); s.start(0.01);
        const y = (await ctx.startRendering()).getChannelData(0); let first = -1, e = 0, hi = 0;
        for (let i = 0; i < y.length; i++) { if (first < 0 && Math.abs(y[i]) > 1e-4) first = i; e += y[i] * y[i]; }
        for (let i = 1; i < y.length; i++) hi += (y[i] - y[i - 1]) ** 2;   // (a difference: the highs)
        return { first: first / sr, bright: hi / e, pool: bus.revs ? bus.revs.size : 0 };
      };
      out.plain = await run(null); out.pre = await run({ pre: 100 }); out.dark = await run({ hc: 2000 });
      // live: who sends where
      const bus = BL.duckBus(AC); bus.rev = BL.reverb(AC, AC.createGain(), { type: 'plate', decay: 1.8 });
      const mix = (rev, rvb) => ({ gain: 1, eq: [0, 0, 0], send: 0, delay: 0.1, fb: 0.35, harm: 0, hk: 'drive', rev, key: false, duck: 0, ...(rvb ? { rvb } : {}) });
      const cs = [0, 1, 2, 3].map(() => BL.mkChain(AC, AC.createGain(), bus)), t = AC.currentTime;
      BL.applyChain(cs[0], mix(0.3, { type: 'hall', pre: 20 }), t); BL.applyChain(cs[1], mix(0.3, { type: 'hall', pre: 20, hc: 3000 }), t);
      BL.applyChain(cs[2], mix(0.3, { hc: 3000, type: 'plate' }), t); BL.applyChain(cs[3], mix(0, { type: 'room' }), t);
      out.live = { shared: cs[0].revTo === cs[1].revTo && cs[0].revTo !== bus.rev, room: [cs[0].revTo.type, cs[0].revTo.decay, cs[0].revTo.pre],
        mixers: cs[2].revTo === bus.rev && cs[2].hcOn && !cs[0].hcOn, idle: cs[3].revTo === bus.rev, pool: bus.revs.size, users: cs[0].revTo.users };
      const r = cs[0].revTo; cs[0].drop(); out.live.after1 = [r.users, bus.revs.size];
      BL.applyChain(cs[1], mix(0.3, null), t); out.live.after2 = [r.users, !!r.dropT, cs[1].revTo === bus.rev, cs[1].hcOn];
      cs.slice(1).forEach(c => c.drop());
      return out; }""")
    assert o["ir"] == [True, True, True], o
    p, pre, dark = o["plain"], o["pre"], o["dark"]
    assert pre["first"] - p["first"] == pytest.approx(0.1, abs=0.002), o          # 100 ms later
    assert dark["bright"] < 0.5 * p["bright"], o                                   # darker
    assert p["pool"] == 0 and pre["pool"] == 1 and dark["pool"] == 0, o           # (a high cut alone: the mixer's reverb)
    lv = o["live"]
    assert lv["shared"] and lv["room"] == ["hall", 3.2, 20] and lv["mixers"] and lv["idle"] and lv["pool"] == 1 and lv["users"] == 2, lv
    assert lv["after1"] == [1, 1] and lv["after2"] == [0, True, True, False], lv  # let go: freed once its tail has rung out


def test_the_reverb_card_sets_a_tracks_own_reverb(site, page):
    """The Reverb card has the track's room (the mixer's, or its own), decay, pre-delay and high cut. Unset, the part
    and the mix sign as before. Set, the track sends to its own setting, the mix and the snapshot show as changed, and
    it is kept: saved, after a reload, by snapshots (recalled with them) and by undo."""
    _mixer(site, page)
    page.evaluate("CRATE.TR.set('other','rev',40);CRATE.TR.set('drums','rev',30)")
    sig = page.evaluate("[BLEND.partSig(CRATE.MX.slots.other),CRATE.mxSig()]")
    page.evaluate("CRATE.MX.slots.other.rvb={pre:0,hc:9000};CRATE.MX.slots.drums.rvb={}")   # (the defaults: no setting)
    assert page.evaluate("[BLEND.partSig(CRATE.MX.slots.other),CRATE.mxSig()]") == sig
    page.evaluate("delete CRATE.MX.slots.other.rvb;delete CRATE.MX.slots.drums.rvb")
    page.click("#sncap")                                                         # A: the mixer's reverb
    page.wait_for_function("CRATE.MX.snaps.length===1&&CRATE.MX.snapSel===0")
    _name(page, "own reverb")
    _menu(page, "mxsave")
    page.wait_for_function("!document.querySelector('#mxsave').classList.contains('dirty')", timeout=10000)
    _device(page, "other", "rev")
    card = '[data-mxrow="other"] [data-dev="rev"]'
    assert page.evaluate(f"document.querySelector('{card} [data-rvtype]').value") == ""
    assert "mixer's" in page.inner_text(f"{card} [data-rvtype]")
    mx = page.evaluate("CRATE.MX.reverb")
    assert page.inner_text('[data-v="other:rvdecay"] output') == f"{float(mx['decay']):.1f} s"
    assert page.inner_text('[data-v="other:rvpre"] output') == "0 ms" and page.inner_text('[data-v="other:rvhc"] output') == "off"
    assert page.evaluate("CRATE.MX.slots.other._c.revTo===CRATE.MX.bus.rev")
    page.wait_for_timeout(700)                                                   # (an undo step of its own)
    page.select_option(f"{card} [data-rvtype]", "hall")
    page.wait_for_function("CRATE.MX.slots.other.rvb&&CRATE.MX.slots.other.rvb.type==='hall'")
    assert page.evaluate("(()=>{const c=CRATE.MX.slots.other._c;return [c.revTo!==CRATE.MX.bus.rev,c.revTo.type,c.revTo.decay,CRATE.MX.bus.revs.size]})()") == [True, "hall", 3.2, 1]
    assert page.inner_text('[data-v="other:rvdecay"] output') == "3.2 s"           # the room's own decay
    assert "dirty" in page.locator("#mxsave").get_attribute("class") and page.evaluate("BLEND.changed()")
    assert page.evaluate("BLEND.partSig(CRATE.MX.slots.other)") != sig[0]
    page.wait_for_timeout(700)
    page.evaluate("CRATE.TR.set('other','rvpre',40);CRATE.TR.set('other','rvhc',3000);CRATE.TR.set('other','rvdecay',2.5)")
    assert page.evaluate("CRATE.MX.slots.other.rvb") == {"type": "hall", "decay": 2.5, "pre": 40, "hc": 3000}
    page.wait_for_function("(()=>{const c=CRATE.MX.slots.other._c;return c.hcOn&&Math.abs(c.hcf.frequency.value-3000)<50&&c.revTo.pre===40&&c.revTo.decay===2.5})()")
    assert page.inner_text('[data-v="other:rvhc"] output') == "3.0 kHz"
    page.dblclick('[data-v="other:rvdecay"]')                                    # a double-click: the room's own decay again
    page.wait_for_function("CRATE.MX.slots.other.rvb.decay===undefined&&CRATE.MX.slots.other._c.revTo.decay===3.2")
    # B keeps it; A has the mixer's: recalling them switches the track's reverb
    page.click("#sncap")
    page.wait_for_function("CRATE.MX.snaps.length===2&&CRATE.MX.snapSel===1")
    assert page.evaluate("[CRATE.MX.snaps[0].slots.other.rvb,CRATE.MX.snaps[1].slots.other.rvb]") == [None, {"type": "hall", "pre": 40, "hc": 3000}]
    page.click('[data-sn="0"]')
    page.wait_for_function("CRATE.MX.snapSel===0&&CRATE.MX.slots.other.buf&&!CRATE.MX.slots.other.rvb", timeout=60000)
    page.wait_for_function("CRATE.MX.slots.other._c&&CRATE.MX.slots.other._c.revTo===CRATE.MX.bus.rev", timeout=30000)
    page.click('[data-sn="1"]')
    page.wait_for_function("CRATE.MX.snapSel===1&&CRATE.MX.slots.other.buf&&CRATE.MX.slots.other.rvb", timeout=60000)
    page.wait_for_function("CRATE.MX.slots.other._c&&CRATE.MX.slots.other._c.revTo.type==='hall'", timeout=30000)
    # saved, and kept by a reload
    _menu(page, "mxsave")
    page.wait_for_function("!document.querySelector('#mxsave').classList.contains('dirty')", timeout=10000)
    page.reload()
    page.wait_for_function("typeof st!=='undefined'&&st.tab==='M'&&CRATE.MX.snaps.length===2", timeout=30000)
    assert page.evaluate("[CRATE.MX.slots.other.rvb,CRATE.MX.snaps[1].slots.other.rvb]") == [{"type": "hall", "pre": 40, "hc": 3000}] * 2
    page.wait_for_function("!document.querySelector('#mxsave').classList.contains('dirty')", timeout=10000)
    # undo: the room picked goes back to the mixer's, redo brings it back
    _device(page, "other", "rev")
    page.wait_for_timeout(700)
    page.select_option(f"{card} [data-rvtype]", "")
    page.wait_for_function("!CRATE.MX.slots.other.rvb.type")
    page.evaluate("document.activeElement&&document.activeElement.blur()")
    page.wait_for_timeout(700)
    page.keyboard.press("Meta+z")
    page.wait_for_function("CRATE.MX.slots.other.rvb&&CRATE.MX.slots.other.rvb.type==='hall'", timeout=20000)
    page.keyboard.press("Meta+Shift+z")
    page.wait_for_function("CRATE.MX.slots.other.rvb&&!CRATE.MX.slots.other.rvb.type&&CRATE.MX.slots.other.rvb.pre===40", timeout=20000)
    page.evaluate("CRATE.mxPlay(false)")


def test_the_modulation_readout_does_not_reflow_the_top_bar(site, page):
    """Spatial FX's modulation readout (on the Mix bus card) changes its text as tracks move: it keeps one width, so the
    Modulate button and the rest of the card stay where they are (a track's Modulates toggle used to send the button to
    the next row)."""
    _mixer(site, page)
    page.set_viewport_size({"width": 1280, "height": 800})
    page.evaluate("CRATE.TR.set('vocals','brhall',40)")
    _device(page, 'vocals', None)
    _bus(page); page.click("#bron")
    page.wait_for_selector("#brnow")
    box = lambda: page.evaluate("((r,b)=>[Math.round(r.x-b.x),Math.round(r.y-b.y)])(document.getElementById('bron').getBoundingClientRect(),document.getElementById('mxbusdock').getBoundingClientRect())")   # (against the dock it is in: the page may scroll)
    width = lambda: page.evaluate("document.getElementById('brnow').getBoundingClientRect().width")
    at, w = box(), width()
    for text in ["", "dry", "12 Shadow · Other 100% · 3 a long track name here 87%"]:
        page.evaluate(f"document.getElementById('brnow').textContent={json.dumps(text)}")
        assert box() == at and abs(width() - w) < 0.5, text
    for _ in range(2):
        page.click('[data-brbreathe="vocals"]')
        page.wait_for_timeout(200)
        assert box() == at


def test_a_queued_snapshot_switch_does_not_undo_a_new_snapshot(site, page):
    """While playing, a snapshot clicked comes in on the next bar line. Moving on before then (a new snapshot made) drops
    that switch: it used to land late and put the old snapshot back over the new one. Clicking the snapshot you are on,
    unchanged, queues nothing."""
    _mixer(site, page)
    _roll(page, "drums", 901); page.click("#sncap"); page.wait_for_function("CRATE.MX.snaps.length===1")
    _roll(page, "drums", 902); page.click("#sncap"); page.wait_for_function("CRATE.MX.snaps.length===2&&CRATE.MX.snapSel===1")
    if not page.evaluate("CRATE.MX.on"):
        page.click("#mxplay")
    page.wait_for_function("CRATE.MX.on")
    page.click('[data-sn="1"]')                                                     # the one you are on: nothing queued
    page.wait_for_timeout(100)
    assert page.evaluate("CRATE.MX.snapNext") is None
    page.click('[data-sn="0"]')                                                     # A, queued for the bar line
    page.wait_for_function("CRATE.MX.snapNext===0", timeout=5000)
    page.click("#sncap")                                                            # C, made before it lands
    page.wait_for_function("CRATE.MX.snaps.length===3&&CRATE.MX.snapSel===2")
    page.wait_for_timeout(int(page.evaluate("4*4*60/CRATE.MX.bpm") * 1000) + 500)   # past the bar line
    assert page.evaluate("[CRATE.MX.snapSel,CRATE.MX.snapNext,CRATE.MX.slots.drums.track]") == [2, None, 902]
