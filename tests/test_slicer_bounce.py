"""Step Slicer: Bounce to a layer (serve.bounce_skip, mix/loops.bounce_render, and the page's ⋯ item, Layers, Use a bounce…,
Flatten). A server on a throwaway library of two synthetic songs (drums, bass and a sung vocal)."""
import json
import sqlite3
import subprocess

import numpy as np
import pytest

from conftest import add_track

SID = "Object.keys(CRATE.MX.slots).find(k=>CRATE.MX.roles[k]==='skip')"


@pytest.fixture(scope="module")
def bsite(tmp_path_factory):
    """A server on a throwaway library: two songs in C at 120 bpm with drums, bass and a vocal (an A, a note a beat)."""
    import os
    import socket
    import sys
    import time
    import urllib.request
    root = tmp_path_factory.mktemp("slicerbounce")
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
sr = 44100
for tid, hz in ((1, 220), (2, 247)):
    con.execute("INSERT INTO tracks(id,path,artist,title,duration,status) VALUES(?,?,?,?,48,'done')",
                (tid, f'synthetic{tid}.wav', f'Singer {tid}', f'Song {tid}'))
    d = C.DATA_DIR / f'stems/t{tid}'
    d.mkdir(parents=True)
    t = np.arange(48 * sr) / sr
    y = (0.1 * np.sin(2 * np.pi * 110 * t) * (np.sin(2 * np.pi * 2 * t) > 0)).astype(np.float32)
    v = (0.2 * np.sin(2 * np.pi * hz * t) * np.clip(np.minimum(t % 0.5 - 0.03, 0.45 - t % 0.5) / 0.005, 0, 1)).astype(np.float32)
    sf.write(d / 'drums.flac', np.stack([y, y], axis=1), sr)
    sf.write(d / 'bass.flac', np.stack([y * 0.5, y * 0.5], axis=1), sr)
    sf.write(d / 'vocals.flac', np.stack([v, v], axis=1), sr)
    meta = dict(track=tid, artist=f'Singer {tid}', title=f'Song {tid}', bpm=120, pc=0, scale='major', camelot='8B',
                bars=list(range(0, 49, 2)), act={'drums': [1] * 24, 'bass': [1] * 24, 'vocals': [1] * 24},
                chroma=[[1] + [0] * 11] * 24, stems=['drums', 'bass', 'vocals'],
                level={'drums': -12, 'bass': -12, 'vocals': -12}, separated=False)
    (d / 'meta.json').write_text(json.dumps(meta))
    np.save(d / 'emb.npy', np.zeros((4, 512), np.float16))
con.commit()
write_browser({'rows': []}, [], [], [])
'''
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
        yield base, root / "lib", root
    finally:
        server.terminate()
        server.wait(timeout=10)
        log.close()


@pytest.fixture
def bpage(bsite):
    from playwright.sync_api import sync_playwright
    with sync_playwright() as pw:
        browser = pw.chromium.launch(args=["--autoplay-policy=no-user-gesture-required"])
        page = browser.new_page(viewport={"width": 1440, "height": 1000})
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto(bsite[0])
        page.click("#tabM")
        page.wait_for_selector("#mxadd")
        yield page
        browser.close()
        assert not errors, errors


def slicer(page, frm="drums"):
    """A Step Slicer of that stem, its layers rendered, the mixer quiet. -> its id"""
    add_track(page, "skip")
    page.wait_for_function(f"(()=>{{const id={SID};const p=id&&CRATE.MX.slots[id];return p&&p.loops&&p.loops.length&&p.loops.every(l=>l._buf)&&!p._loading}})()", timeout=60000)
    sid = page.evaluate(SID)
    if page.evaluate("CRATE.MX.on"):
        page.click("#mxplay")
    if frm != "drums":
        page.select_option(f'[data-skfrom="{sid}"]', frm)
        page.wait_for_function(f"(()=>{{const p=CRATE.MX.slots['{sid}'];return p&&p.from==='{frm}'&&p.loops.length&&p.loops.every(l=>l._buf&&String(l._bk).startsWith('{frm}|'))&&!p._loading}})()", timeout=60000)
        if page.evaluate("CRATE.MX.on"):
            page.click("#mxplay")
    return sid


def bounce(page, sid):
    """⋯ → Bounce to a layer, as a hand does it; waits for the note. -> the layer the server made"""
    page.click(f'[data-trmore="{sid}"]')
    page.click(f'[data-mxslbounce="{sid}"]')
    page.wait_for_function("document.querySelector('#slbntoast')||/bounce failed/.test(document.querySelector('#toast')?.textContent||'')", timeout=120000)
    assert page.query_selector("#slbntoast"), page.evaluate("document.querySelector('#toast').textContent")
    layers = page.evaluate("CRATE.api('api/stems/layers',{}).then(r=>r.layers)")
    return max((x for x in layers if x["part"].get("bounce")), key=lambda x: x["id"])


def wav(root, rel):
    import soundfile as sf
    y, sr = sf.read(str(root / rel), dtype="float64", always_2d=True)
    return y.T, sr


def db(root):
    f = next(root.rglob("*.db"), None) or next(root.rglob("*.sqlite"))
    con = sqlite3.connect(str(f))
    con.row_factory = sqlite3.Row
    return con


@pytest.mark.ui
@pytest.mark.parametrize("frm,role", [("drums", "drums")])   # (vocals: the Vocal Chopper's bounce, tests/test_vocal_chopper.py)
def test_a_bounce_is_a_library_loop_with_provenance_and_a_layer_under_its_stem(bpage, bsite, frm, role):
    page = bpage
    sid = slicer(page, frm)
    bpm = page.evaluate("CRATE.MX.bpm")
    n = page.evaluate(f"CRATE.MX.slots['{sid}'].n||1")
    layer = bounce(page, sid)
    assert layer["role"] == role and layer["kind"] == "stem"      # (Vocals for a vocal slicer)
    assert "bounce" in layer["tags"]
    part = layer["part"]
    con = db(bsite[2])
    row = con.execute("SELECT * FROM samples WHERE path=?", (part["bounce"],)).fetchone()
    assert row is not None and row["kind"] == "loop" and row["bars"] == n and abs(row["bpm"] - bpm) < 0.01
    assert row["category"] == {"drums": "Percussion", "vocals": "Vocals"}[frm]
    ops = json.loads(row["ops"])
    assert ops["bounce"]["source"] == "step slicer" and ops["bounce"]["from"] == frm
    assert {s["track"] for s in ops["bounce"]["songs"]} <= {1, 2} and ops["bounce"]["songs"]
    assert ops["tag"] == "bounce"
    assert con.execute("SELECT 1 FROM favorites WHERE path=?", (part["bounce"],)).fetchone()
    assert (bsite[1] / part["bounce"]).is_file()
    y, sr = wav(bsite[1], part["bounce"])
    assert abs(y.shape[1] / sr - n * 4 * 60 / bpm) < 0.01          # (n bars at the mixer's tempo)
    assert page.evaluate("document.querySelector('#slbntoast')?.textContent").startswith("Bounced")


@pytest.mark.ui
def test_the_bounce_is_the_servers_skip_render_of_the_same_part(bpage, bsite):
    page = bpage
    sid = slicer(page, "drums")
    sent = []
    page.on("request", lambda r: sent.append(r.post_data) if r.url.endswith("api/stems/skipbounce") else None)
    layer = bounce(page, sid)
    req = json.loads(sent[0])
    r = page.evaluate("(q)=>CRATE.api('api/stems/skiploop',{bpm:q.bpm,skip:q.skip})", req)
    want, sr = wav(bsite[1], r["url"])
    got, sr2 = wav(bsite[1], layer["part"]["bounce"])
    assert sr == sr2 and want.shape == got.shape
    peak = np.abs(want).max()
    assert peak > 0.01
    k = min(1.0, 0.891 / peak)                                      # (a loud render is brought to the library's level, no more)
    assert np.abs(got - want * k).max() < 1e-4


@pytest.mark.ui
def test_a_bounced_layer_can_be_put_in_a_stem_track_and_follows_the_tempo(bpage, bsite):
    page = bpage
    sid = slicer(page, "drums")
    layer = bounce(page, sid)
    page.evaluate("document.querySelector('#slbntoast')?.remove()")
    page.click("#mxlayersbtn")
    page.wait_for_selector(f'[data-lynew="{layer["id"]}"]')
    page.click(f'[data-lynew="{layer["id"]}"]')
    page.wait_for_function("(()=>{const m=CRATE.MX;return m.order.some(k=>m.roles[k]==='drums'&&m.slots[k]&&m.slots[k].bounce&&m.slots[k].buf&&!m.slots[k]._loading)})()", timeout=60000)
    bpm = page.evaluate("CRATE.MX.bpm")
    n = layer["part"]["n"]
    dur = page.evaluate("(()=>{const m=CRATE.MX,k=m.order.find(k=>m.slots[k]&&m.slots[k].bounce);return m.slots[k].buf.duration})()")
    assert abs(dur - n * 4 * 60 / bpm) < 0.02
    # the render endpoint conforms it to any tempo, as a stem loop
    r = page.evaluate("(b)=>CRATE.api('api/stems/render',{track:1,stem:'drums',bar0:0,n:1,bpm:90,bounce:b,key:'C'})", layer["part"]["bounce"])
    y, sr = wav(bsite[1], r["url"])
    assert abs(y.shape[1] / sr - n * 4 * 60 / 90) < 0.01
    assert np.abs(y).max() > 0.01


@pytest.mark.ui
def test_use_a_bounce_plays_a_bounced_layer_in_a_slicer_row(bpage, bsite):
    page = bpage
    sid = slicer(page, "drums")
    layer = bounce(page, sid)
    page.evaluate("document.querySelector('#slbntoast')?.remove()")
    page.click(f'[data-skmenu="{sid}:0"]')
    page.click(f'[data-skuse="{sid}:0"]')
    page.click(f'[data-skpick="{sid}:0:{layer["id"]}"]')
    page.wait_for_function(f"(()=>{{const l=CRATE.MX.slots['{sid}'].loops[0];return l.bounce&&l._buf&&String(l._bk).includes('|b')&&!CRATE.MX.slots['{sid}']._loading}})()", timeout=60000)
    got = page.evaluate(f"(()=>{{const p=CRATE.MX.slots['{sid}'],l=p.loops[0];return {{b:l.bounce,dur:l._buf.duration,bpm:CRATE.MX.bpm,n:p.n||1,other:p.loops[1]&&!p.loops[1].bounce}}}})()")
    assert got["b"] == layer["part"]["bounce"] and got["other"]
    assert abs(got["dur"] - got["n"] * 4 * 60 / got["bpm"]) < 0.02
    # (the strip's render of the slicer takes the file in too: the server reads the loop's bounce)
    req = page.evaluate(f"CRATE.skipReq?CRATE.skipReq(CRATE.MX.slots['{sid}']):null")
    if req:
        assert req["loops"][0]["bounce"] == layer["part"]["bounce"]


@pytest.mark.ui
def test_flatten_makes_the_one_bounced_layer_and_undoes(bpage, bsite):
    page = bpage
    sid = slicer(page, "drums")
    before = page.evaluate(f"(()=>{{const p=CRATE.MX.slots['{sid}'];return {{n:p.loops.length,seq:p.seq.slice(),tracks:p.loops.map(l=>[l.track,l.bar0])}}}})()")
    assert before["n"] > 1
    bounce(page, sid)
    page.click("#slbntoast [data-slflat]")
    page.wait_for_function(f"(()=>{{const p=CRATE.MX.slots['{sid}'];return p.loops.length===1&&p.loops[0].bounce&&p.loops[0]._buf&&!p._loading}})()", timeout=60000)
    after = page.evaluate(f"(()=>{{const p=CRATE.MX.slots['{sid}'];return {{seq:p.seq.slice(),dur:p.loops[0]._buf.duration,bpm:CRATE.MX.bpm,n:p.n||1}}}})()")
    assert set(after["seq"]) == {0} and len(after["seq"]) == len(before["seq"])
    assert abs(after["dur"] - after["n"] * 4 * 60 / after["bpm"]) < 0.02
    page.click(f'[data-mxhist="{sid}:-1"]')
    page.wait_for_function(f"(()=>{{const p=CRATE.MX.slots['{sid}'];return p.loops.length>1&&!p.loops.some(l=>l.bounce)}})()", timeout=60000)
    back = page.evaluate(f"(()=>{{const p=CRATE.MX.slots['{sid}'];return {{n:p.loops.length,seq:p.seq.slice(),tracks:p.loops.map(l=>[l.track,l.bar0])}}}})()")
    assert back == before
