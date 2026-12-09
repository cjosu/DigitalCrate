"""Groove sync on the Mashup page, in a real browser against a real server and two synthetic drums stems.
`api/stems/info` is answered by the real server and then given a `groove` and per-slot `swing` here (a stub), so these
pass whether or not the server's groove half is in: what is tested is what the page does with them."""
import json
import os
import socket
import subprocess
import sys
import time
import urllib.request
import pytest

pytestmark = pytest.mark.ui

SWUNG = [0, .1, 0, .1, 0, .1, 0, .1, 0, .1, 0, .1, 0, .1, 0, .1]


@pytest.fixture(scope="module")
def groove_site(tmp_path_factory):
    root = tmp_path_factory.mktemp("groove")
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
for tid, hz in ((1, 220), (2, 330)):
    con.execute("INSERT INTO tracks(id,path,artist,title,duration,status) VALUES(?,?,?,?,48,'done')",
                (tid, f'synthetic{tid}.wav', f'Artist {tid}', f'Song {tid}'))
    d = C.DATA_DIR / f'stems/t{tid}'
    d.mkdir(parents=True)
    t = np.arange(48 * sr) / sr
    y = (0.1 * np.sin(2 * np.pi * hz * t) * (1 + np.floor(t / 2) / 24)).astype(np.float32)
    sf.write(d / 'drums.flac', np.stack([y, y], axis=1), sr)
    sf.write(d / 'bass.flac', np.stack([y * 0.5, y * 0.5], axis=1), sr)
    meta = dict(track=tid, artist=f'Artist {tid}', title=f'Song {tid}', bpm=120, pc=0, scale='major', camelot='8B',
                bars=list(range(0, 49, 2)), act={'drums': [1] * 24, 'bass': [1] * 24}, chroma=[[1] + [0] * 11] * 24,
                stems=['drums', 'bass'], level={'drums': -12, 'bass': -12}, separated=False)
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
        yield base
    finally:
        server.terminate()
        server.wait(timeout=10)
        log.close()


@pytest.fixture
def ctx(groove_site):
    """A browser context whose info answers carry a groove (straight when the state asks for it) and a swing per slot."""
    from playwright.sync_api import sync_playwright
    with sync_playwright() as pw:
        browser = pw.chromium.launch(args=["--autoplay-policy=no-user-gesture-required"])
        context = browser.new_context(viewport={"width": 1440, "height": 1000})
        page = context.new_page()
        errors, renders, swing = [], [], {"v": 0.18}
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.on("request", lambda r: renders.append(json.loads(r.post_data or "{}")) if r.url.endswith("api/stems/render") else None)

        def info(route):
            resp = route.fetch()
            body = resp.json()
            want = json.loads(route.request.post_data or "{}").get("state", {}).get("groove") or ""
            if want == "straight":
                body["groove"] = {"prof": [0.0] * 16, "swing": 0.0, "label": "straight", "from": None}
            elif want == "none":
                body["groove"] = {"prof": None, "swing": 0.0, "label": "none", "from": None}
            else:
                body["groove"] = {"prof": SWUNG, "swing": .1, "label": "drums · 18%", "from": "drums"}
            for s in (body.get("slots") or {}).values():
                s["swing"] = swing["v"]
            route.fulfill(response=resp, json=body)
        page.route("**/api/stems/info", info)
        page.goto(groove_site)
        page.click("#tabM")
        page.wait_for_selector("#mxaddrole")
        yield page, renders, swing
        browser.close()
        assert not errors, errors


def fill(page):
    """Deal a part into every slot and wait until each has its audio."""
    page.click("#mxall")
    page.wait_for_function("(()=>{const M=CRATE.MX;const ids=M.order.filter(i=>M.slots[i]&&M.slots[i].track!=null);"
                           "return ids.length&&ids.every(i=>M.slots[i].buf)&&!ids.some(i=>M.slots[i]._loading)&&M.info&&M.info.groove})()", timeout=90000)
    if page.evaluate("CRATE.MX.on"):
        page.click("#mxplay")
    page.wait_for_function("!CRATE.MX.on")


def test_master_groove_sits_in_the_bar_beside_tempo_and_key_with_the_top_track_selected_then_none_and_straight(ctx):
    page, _, _ = ctx
    fill(page)
    # the bar: tempo, key, then the groove, what the parts are fitted to (its own line above the rows is gone)
    assert page.evaluate("(()=>{const s=document.querySelector('.mxtop #mxgroove'),k=document.querySelector('.mxtop #mxkey');return !!(s&&k&&(k.compareDocumentPosition(s)&Node.DOCUMENT_POSITION_FOLLOWING))&&s.closest('label').textContent.trim().startsWith('groove')&&s.getAttribute('aria-label')==='Master Groove'})()")
    assert page.locator(".mxgl").count() == 0
    page.wait_for_function("document.querySelectorAll('#mxgroove option').length>=4")   # (the redraw after the last part)
    opts = page.evaluate("[...document.querySelectorAll('#mxgroove option')].map(o=>[o.value,o.textContent])")
    assert [o[0] for o in opts[-2:]] == ["none", "straight"] and not any(o[0] == "" for o in opts)
    ids = page.evaluate("CRATE.MX.order.filter(i=>CRATE.MX.slots[i]&&CRATE.MX.slots[i].track!=null)")
    assert ids and all(any(o[0] == i for o in opts) for i in ids), (ids, opts)
    assert page.evaluate("CRATE.MX.groove") == "" and page.evaluate("document.querySelector('#mxgroove').value") == "drums"   # (the default: the track the server follows)


def test_choosing_straight_renders_again_with_the_straight_profile(ctx):
    page, renders, _ = ctx
    fill(page)
    assert renders and all(r.get("groove") == SWUNG for r in renders if r.get("stem") in ("drums", "bass"))   # (default: the target's profile)
    renders.clear()
    page.select_option("#mxgroove", "straight")
    page.wait_for_function("CRATE.MX.groove==='straight'&&CRATE.MX.info&&CRATE.MX.info.groove.label==='straight'")
    page.wait_for_function("(()=>{const M=CRATE.MX;return M.order.filter(i=>M.slots[i]&&M.slots[i].track!=null).every(i=>M.slots[i].buf&&!M.slots[i]._loading)})()", timeout=60000)
    assert renders and all(r["groove"] == [0.0] * 16 for r in renders)
    assert page.evaluate("document.querySelector('#mxgroove').value") == "straight"


def test_choosing_none_renders_again_with_no_groove_in_the_request(ctx):
    page, renders, _ = ctx
    fill(page)
    renders.clear()
    page.select_option("#mxgroove", "none")
    page.wait_for_function("CRATE.MX.groove==='none'&&CRATE.MX.info&&CRATE.MX.info.groove.prof===null")
    page.wait_for_function("(()=>{const M=CRATE.MX;return M.order.filter(i=>M.slots[i]&&M.slots[i].track!=null).every(i=>M.slots[i].buf&&!M.slots[i]._loading)})()", timeout=60000)
    assert renders and all("groove" not in r for r in renders)
    assert page.evaluate("document.querySelector('#mxgroove').value") == "none"


def test_the_groove_is_saved_and_restored_with_the_mix(ctx):
    page, _, _ = ctx
    fill(page)
    page.select_option("#mxgroove", "straight")
    page.wait_for_function("CRATE.MX.groove==='straight'")
    page.wait_for_function("JSON.parse(localStorage.getItem('dcStems')||'{}').groove==='straight'", timeout=10000)
    page.reload()
    page.click("#tabM")
    page.wait_for_selector("#mxgroove")
    assert page.evaluate("CRATE.MX.groove") == "straight"
    assert page.evaluate("document.querySelector('#mxgroove').value") == "straight"


def test_the_facts_line_shows_the_songs_own_swing(ctx):
    page, _, swing = ctx
    fill(page)
    line = "[...document.querySelectorAll('.trsrc .sub')].map(e=>e.textContent).join('\\n')"
    assert "· swing 18%" in page.evaluate(line)
    swing["v"] = 0
    page.select_option("#mxgroove", "straight")
    page.wait_for_function("CRATE.MX.groove==='straight'")
    page.wait_for_function(f"({line}).includes('· straight')", timeout=30000)
    swing["v"] = None
    page.select_option("#mxgroove", "drums")
    page.wait_for_function(f"!({line}).includes('swing')&&!({line}).includes('· straight')", timeout=30000)


def test_the_bass_line_shows_its_alignment_and_the_menu_item_turns_it_off(ctx):
    page, _, _ = ctx
    asked = []

    def align(route):
        asked.append(json.loads(route.request.post_data or "{}"))
        route.fulfill(json={"ms": 2.1, "pol": -1, "corr": 0.6})
    page.route("**/api/stems/align", align)
    fill(page)
    line = ("(()=>{const M=CRATE.MX,id=M.order.find(i=>M.roles[i]==='bass');"
            "return (document.querySelector(`[data-mxrow=\"${id}\"] .trsrc .sub`)||{}).textContent||''})()")
    page.wait_for_function(f"({line}).includes('· aligned +2.1 ms, inverted')", timeout=30000)
    req = asked[-1]
    assert req["kick"]["stem"] == "drums" and req["bass"]["stem"] == "bass" and req["bpm"] == req["kick"]["bpm"]
    assert page.evaluate("(()=>{const M=CRATE.MX,id=M.order.find(i=>M.roles[i]==='bass');return JSON.stringify(JSON.parse(localStorage.dcStems).slots[id].align)})()") == '{"ms":2.1,"pol":-1}'
    row = "document.querySelector(`[data-mxrow=\"${CRATE.MX.order.find(i=>CRATE.MX.roles[i]==='bass')}\"]`)"
    page.evaluate(f"{row}.querySelector('[data-trmore]').click()")
    assert page.evaluate(f"{row}.querySelector('[data-mxalign]').getAttribute('aria-pressed')") == "true"
    page.evaluate(f"{row}.querySelector('[data-mxalign]').click()")
    page.wait_for_function(f"!({line}).includes('aligned')", timeout=30000)
    assert page.evaluate("(()=>{const M=CRATE.MX,id=M.order.find(i=>M.roles[i]==='bass');return [M.slots[id].alignOff,M.slots[id].align]})()") == [True, None]
    page.evaluate(f"{row}.querySelector('[data-trmore]').click()")
    assert page.evaluate(f"{row}.querySelector('[data-mxalign]').getAttribute('aria-pressed')") == "false"
