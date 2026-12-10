"""The Step Slicer track (the role id stays skip) in a real browser, against a real server and two synthetic drums stems; no mining or models."""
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


@pytest.fixture(scope="module")
def skipper_site(tmp_path_factory):
    root = tmp_path_factory.mktemp("skipper")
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
def page(skipper_site):
    from playwright.sync_api import sync_playwright
    with sync_playwright() as pw:
        browser = pw.chromium.launch(args=["--autoplay-policy=no-user-gesture-required"])
        page = browser.new_page(viewport={"width": 1440, "height": 1000})
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto(skipper_site)
        page.click("#tabM")
        page.wait_for_selector("#mxadd")
        yield page
        browser.close()
        assert not errors, errors


SKIP_ID = "Object.keys(CRATE.MX.slots).find(k=>CRATE.MX.roles[k]==='skip')"


def add_skipper(page):
    add_track(page, "skip")
    page.wait_for_function(f"(()=>{{const id={SKIP_ID};const p=id&&CRATE.MX.slots[id];"
                           "return p&&p.loops&&p.loops.length===4&&p.loops.every(l=>l._buf)&&!p._loading})()", timeout=60000)
    sid = page.evaluate(SKIP_ID)
    if page.evaluate("CRATE.MX.on"):
        page.click("#mxplay")   # (adding a slot starts the mashup; the step tests want it quiet)
    page.wait_for_function("!CRATE.MX.on")
    time.sleep(0.7)   # (saves within 600 ms of each other are one undo step: the deal's save is left behind)
    return sid


def seq(page, sid):
    return page.evaluate(f"CRATE.MX.slots['{sid}'].seq")


def cell(page, sid, j, k):
    return page.locator(f'[data-skcell="{sid}:{j}:{k}"]')


def runs2(s):
    out, start = [], 0
    for i, v in enumerate(s):
        if i == len(s) - 1 or s[i + 1] != v:
            out.append((start, i - start + 1, v))
            start = i + 1
    return out


def runs(s):
    out, n = [], 0
    for i, v in enumerate(s):
        n += 1
        if i == len(s) - 1 or s[i + 1] != v:
            out.append(n)
            n = 0
    return out


def test_a_skipper_is_dealt_with_defaults_and_its_lane_shows_one_loop_a_step(page, tmp_path):
    sid = add_skipper(page)
    p = page.evaluate(f"(()=>{{const p=CRATE.MX.slots['{sid}'];return {{res:p.res,n:p.n,run:p.run,seq:p.seq,loops:p.loops.map(l=>[l.track,l.bar0,l.n,l.k])}}}})()")
    assert p["res"] == 16 and p["n"] == 1 and p["run"] == [1, 3] and len(p["seq"]) == 16 and len(p["loops"]) == 4
    assert all(-1 <= j < 4 for j in p["seq"]) and any(j >= 0 for j in p["seq"])
    assert all(l[2] == 1 for l in p["loops"])                                   # (one bar each, the cycle)
    assert page.locator(f'[data-sklane="{sid}"] .mxskr').count() == 4
    assert page.locator(f'[data-sklane="{sid}"] .mxskc').count() == 64
    for k in range(16):
        on = [j for j in range(4) if "on" in cell(page, sid, j, k).get_attribute("class").split()]
        assert on == ([p["seq"][k]] if p["seq"][k] >= 0 else [])
    # the header: the loop count, the step size, the run range and randomize; no cycle, no dialog
    assert sknum_val(page, "skcount", sid) == "4"
    assert sknum_val(page, "skres", sid) == "16"
    assert run_val(page, sid, 0) == 1
    assert run_val(page, sid, 1) == 3
    assert page.locator(f'[data-skfrom="{sid}"]').input_value() == "drums"
    assert abs(dens_val(page, sid) - 0.875) < 1e-6   # (a new slicer: 14 of 16 steps)
    assert page.locator(f'[data-sklane="{sid}"] [data-skdie]').count() == 4                # a die a row
    page.click(f'[data-tredit="{sid}:fx"]')                                                   # the track's effects editor, as on every track
    assert page.locator(f'[data-mxrow="{sid}"] #treditor .trfxrail').count() == 1
    assert sknum_val(page, "sklen", sid) == "1" and page.locator('dialog').count() == 0   # (its length, as a stem track's)
    assert "Step Slicer" in page.locator(f'[data-mxrow="{sid}"] .trname').inner_text()
    assert "4 layers" in page.locator(f'[data-skcount="{sid}"] output').inner_text() and "layer" in page.locator(f'[data-skdie="{sid}:0"]').get_attribute("title")
    assert "drum skipper" not in page.locator(f'[data-mxrow="{sid}"]').inner_html().lower()
    page.locator(f'[data-mxrow="{sid}"]').screenshot(path=str(tmp_path / "drum-skipper-row.png"))   # (a look, for whoever runs it)


def test_steps_add_select_remove_and_move_like_a_step_sequencer(page):
    sid = add_skipper(page)
    s0 = seq(page, sid)
    k = 5
    j = (s0[k] + 1) % 4 if s0[k] >= 0 else 0
    cell(page, sid, j, k).click()                                               # a click on an empty step: that loop plays there
    assert seq(page, sid)[k] == j and "on" in cell(page, sid, j, k).get_attribute("class").split()
    cell(page, sid, j, k).click()                                               # a click on the step: selected
    assert "sel" in cell(page, sid, j, k).get_attribute("class").split()
    page.keyboard.press("Backspace")                                            # Backspace: out
    assert seq(page, sid)[k] == -1
    cell(page, sid, j, k).dblclick()                                            # a double-click on an empty step adds it (and stays)
    assert seq(page, sid)[k] == j
    cell(page, sid, j, k).dblclick()                                            # a double-click on the step takes it out
    assert seq(page, sid)[k] == -1
    # drag a step to another loop: the column keeps the step, the row changes
    k2 = 9
    cell(page, sid, 1, k2).click()
    assert seq(page, sid)[k2] == 1
    a = cell(page, sid, 1, k2).bounding_box()
    b = cell(page, sid, 3, k2).bounding_box()
    page.mouse.move(a["x"] + a["width"] / 2, a["y"] + a["height"] / 2)
    page.mouse.down()
    page.mouse.move(b["x"] + b["width"] / 2, b["y"] + b["height"] / 2, steps=6)
    page.mouse.up()
    assert seq(page, sid)[k2] == 3
    # and along the bar: ⇧-click a second step, drag both one step right
    cell(page, sid, 2, 10).click()
    cell(page, sid, 3, k2).click()
    cell(page, sid, 2, 10).click(modifiers=["Shift"])
    assert page.locator(f'[data-sklane="{sid}"] .mxskc.sel').count() == 2
    time.sleep(0.7)   # (the drag below is its own undo step)
    a = cell(page, sid, 3, k2).bounding_box()
    b = cell(page, sid, 3, k2 + 1).bounding_box()
    page.mouse.move(a["x"] + a["width"] / 2, a["y"] + a["height"] / 2)
    page.mouse.down()
    page.mouse.move(b["x"] + b["width"] / 2, b["y"] + b["height"] / 2, steps=6)
    page.mouse.up()
    s = seq(page, sid)
    assert s[k2 + 1] == 3 and s[11] == 2 and s[k2] == -1                     # (both moved a step right; where they were is empty)
    page.keyboard.press("Escape")
    assert page.locator(f'[data-sklane="{sid}"] .mxskc.sel').count() == 0
    # ⌘Z: the drag undone (the loops stay, the steps go back)
    page.keyboard.press("Meta+z")
    page.wait_for_function(f"(()=>{{const p=CRATE.MX.slots['{sid}'];return p&&p.seq[{k2}]===3&&p.seq[10]===2&&p.loops.length===4}})()")


def test_randomize_follows_the_run_range_and_the_settings_reshape_the_sequence(page):
    sid = add_skipper(page)
    set_dens(page, sid, "1")                                              # (every step plays: the runs show whole)
    page.wait_for_function(f"CRATE.MX.slots['{sid}'].density===1")
    set_run(page, sid, 0, 4)
    page.wait_for_function(f"CRATE.MX.slots['{sid}'].run[0]===4 && CRATE.MX.slots['{sid}'].run[1]===4")   # (the longest run rises with the shortest)
    page.click(f'[data-skrand="{sid}"]')
    s = seq(page, sid)
    assert len(s) == 16 and all(r % 4 == 0 for r in runs(s)), s                  # (runs of 4; two of one layer may touch)
    set_run(page, sid, 1, 2)
    page.wait_for_function(f"CRATE.MX.slots['{sid}'].run[0]===2 && CRATE.MX.slots['{sid}'].run[1]===2")   # (the shortest falls with the longest)
    page.click(f'[data-skrand="{sid}"]')
    assert all(r % 2 == 0 for r in runs(seq(page, sid)))
    set_sknum(page, "skres", sid, 8)                            # coarser: the first of each pair
    s8 = seq(page, sid)
    assert len(s8) == 8 and s8 == [seq_ for seq_ in seq(page, sid)]
    set_sknum(page, "skres", sid, 32)                           # finer: each step repeated
    s32 = seq(page, sid)
    assert len(s32) == 32 and all(s32[2 * i] == s32[2 * i + 1] == s8[i // 2] for i in range(0, 8, 2))
    set_dens(page, sid, "0.75")
    page.wait_for_function(f"CRATE.MX.slots['{sid}'].density===0.75")
    set_sknum(page, "skcount", sid, 2)                          # fewer loops: the last go, their steps to the rest, the density held
    page.wait_for_function(f"CRATE.MX.slots['{sid}'].loops.length===2")
    s2 = seq(page, sid)
    assert all(j < 2 for j in s2) and sum(1 for j in s2 if j >= 0) == round(0.75 * len(s2))
    set_sknum(page, "skcount", sid, 3)                          # more: dealt now
    page.wait_for_function(f"(()=>{{const p=CRATE.MX.slots['{sid}'];return p.loops.length===3&&p.loops.every(l=>l._buf)&&!p._loading}})()", timeout=60000)
    assert page.locator(f'[data-sklane="{sid}"] .mxskr').count() == 3


def test_it_plays_by_gating_one_voice_a_loop_and_is_saved_and_restored(page):
    sid = add_skipper(page)
    page.evaluate(f"(()=>{{const p=CRATE.MX.slots['{sid}'];p.seq=[0,0,1,1,2,2,3,3,-1,-1,0,1,2,3,0,1];CRATE.mxSave()}})()")
    page.click("#mxplay")
    page.wait_for_function(f"(()=>{{const p=CRATE.MX.slots['{sid}'];return p._sk&&p._sk.length===4}})()")
    time.sleep(0.6)
    v = page.evaluate(f"CRATE.MX.slots['{sid}']._sk.map(e=>[e.v,e.k])")
    assert sum(x[0] for x in v) <= 1 and all(x[1] >= 0 for x in v)            # at most one loop open at a time; the clock has moved
    gains = page.evaluate(f"CRATE.MX.slots['{sid}'].loops.map(l=>l._gain)")
    assert len(gains) == 4 and all(isinstance(g, (int, float)) and 0 < g <= 6 for g in gains)   # each loop level-matched
    page.click("#mxplay")
    page.wait_for_function(f"!CRATE.MX.on && !CRATE.MX.slots['{sid}']._sk")
    saved = json.loads(page.evaluate("localStorage.getItem('dcStems')"))
    q = saved["slots"][sid]
    assert q["stem"] == "skip" and q["seq"] == [0, 0, 1, 1, 2, 2, 3, 3, -1, -1, 0, 1, 2, 3, 0, 1] and q["res"] == 16 and len(q["loops"]) == 4
    assert all(set(l) == {"track", "bar0", "n", "k", "semis", "artist", "title"} for l in q["loops"]) and "_sk" not in q and "_buf" not in json.dumps(q)
    assert q["from"] == "drums" and q["density"] == 0.875 and q["run"] == [1, 3]
    page.reload()
    page.click("#tabM")
    page.wait_for_function(f"(()=>{{const p=CRATE.MX.slots['{sid}'];return p&&p.loops&&p.loops.length===4&&p.loops.every(l=>l._buf)}})()", timeout=60000)
    assert seq(page, sid) == [0, 0, 1, 1, 2, 2, 3, 3, -1, -1, 0, 1, 2, 3, 0, 1]
    assert page.locator(f'[data-sklane="{sid}"] .mxskc.on').count() == 14


def test_density_thins_and_fills_in_whole_runs_and_randomize_keeps_it(page):
    sid = add_skipper(page)
    page.evaluate(f"(()=>{{const p=CRATE.MX.slots['{sid}'];p.seq=[0,0,1,1,2,2,3,3,0,0,1,1,2,2,3,3];CRATE.mxSave()}})()")
    set_dens(page, sid, "0.5")                                            # (a range input: value set, input and change fired)
    page.wait_for_function(f"CRATE.MX.slots['{sid}'].density===0.5")
    s = seq(page, sid)
    assert s.count(-1) == 8 and all(len_ == 2 for _, len_, loop in runs2(s) if loop >= 0)                 # whole runs went, the rest stayed whole
    set_dens(page, sid, "1")
    page.wait_for_function(f"CRATE.MX.slots['{sid}'].density===1")
    s = seq(page, sid)
    assert s.count(-1) == 0 and all(j >= 0 for j in s)
    set_dens(page, sid, "0.25")
    page.wait_for_function(f"CRATE.MX.slots['{sid}'].density===0.25")
    assert sum(1 for j in seq(page, sid) if j >= 0) == 4
    page.click(f'[data-skrand="{sid}"]')
    s = seq(page, sid)
    assert sum(1 for j in s if j >= 0) == 4 and set(s) <= {-1, 0, 1, 2, 3}                          # (the density held; runs of one layer may touch, so a run seen can be longer than the range)
    assert page.locator(f'[data-sklane="{sid}"] .mxskc.on').count() == 4


def test_a_row_die_deals_that_loop_alone_and_the_stem_select_deals_them_all(page):
    sid = add_skipper(page)
    before = page.evaluate(f"CRATE.MX.slots['{sid}'].loops.map(l=>[l.track,l.bar0])")
    s0 = seq(page, sid)
    page.click(f'[data-skdie="{sid}:2"]')
    page.wait_for_function(f"(()=>{{const p=CRATE.MX.slots['{sid}'];return p.loops.length===4&&p.loops.every(l=>l._buf)&&!p._loading&&JSON.stringify([p.loops[2].track,p.loops[2].bar0])!=={json.dumps(json.dumps(before[2]))}}})()", timeout=60000)
    after = page.evaluate(f"CRATE.MX.slots['{sid}'].loops.map(l=>[l.track,l.bar0])")
    assert after[0] == before[0] and after[1] == before[1] and after[3] == before[3] and seq(page, sid) == s0
    page.select_option(f'[data-skfrom="{sid}"]', "bass")
    page.wait_for_function(f"(()=>{{const p=CRATE.MX.slots['{sid}'];return p&&p.from==='bass'&&p.loops.length===4&&p.loops.every(l=>l._buf&&typeof l.semis==='number')&&!p._loading}})()", timeout=90000)
    assert seq(page, sid) == s0                                                                    # the sequence stays
    assert page.locator(f'[data-mxrow="{sid}"]').get_attribute("style").endswith("--BASS)")        # the row in the stem's colour
    saved = json.loads(page.evaluate("localStorage.getItem('dcStems')"))["slots"][sid]
    assert saved["from"] == "bass" and saved["density"] == 0.875 and all("semis" in l for l in saved["loops"])


def test_the_die_while_playing_leaves_no_voice_behind_at_stop(page):
    sid = add_skipper(page)
    page.evaluate("""(()=>{window.__srcs=[];const o=AC.createBufferSource.bind(AC);AC.createBufferSource=()=>{const s=o();window.__srcs.push(s);s.addEventListener('ended',()=>{s.__ended=true});return s}})()""")
    page.click("#mxplay")
    page.wait_for_function(f"CRATE.MX.on && CRATE.MX.slots['{sid}']._sk && CRATE.MX.slots['{sid}']._sk.length===4")
    page.click(f'[data-mxroll="{sid}"]')
    page.wait_for_function(f"(()=>{{const p=CRATE.MX.slots['{sid}'];return p&&p.loops.every(l=>l._buf)&&!p._loading&&p._sk&&p._sk.length===4}})()", timeout=60000)
    time.sleep(0.5)
    page.click("#mxplay")
    page.wait_for_function("!CRATE.MX.on")
    time.sleep(0.8)
    assert page.evaluate("__srcs.filter(s=>!s.__ended).length") == 0


def test_a_row_can_be_taken_out_and_the_density_holds(page):
    sid = add_skipper(page)
    page.evaluate(f"(()=>{{const p=CRATE.MX.slots['{sid}'];p.density=0.75;p.seq=[0,0,1,1,2,2,3,3,0,0,1,1,-1,-1,-1,-1];CRATE.mxSave()}})()")
    before = page.evaluate(f"CRATE.MX.slots['{sid}'].loops.map(l=>[l.track,l.bar0])")
    page.click(f'[data-skx="{sid}:1"]')
    page.wait_for_function(f"CRATE.MX.slots['{sid}'].loops.length===3")
    after = page.evaluate(f"CRATE.MX.slots['{sid}'].loops.map(l=>[l.track,l.bar0])")
    assert after == [before[0], before[2], before[3]]
    s = seq(page, sid)
    assert s[0:2] == [0, 0] and s[4:6] == [1, 1] and s[6:8] == [2, 2] and s[8:10] == [0, 0]   # the loops after it moved up
    assert sum(1 for j in s if j >= 0) == 12 and all(j < 3 for j in s)                       # its steps went to the others
    assert page.locator(f'[data-sklane="{sid}"] .mxskr').count() == 3
    assert sknum_val(page, "skcount", sid) == "3"
    for _ in range(2):
        page.click(f'[data-skx="{sid}:0"]')
        page.wait_for_function(f"CRATE.MX.slots['{sid}'].loops.length<4")
    assert page.evaluate(f"CRATE.MX.slots['{sid}'].loops.length") == 1
    assert page.locator(f'[data-skx="{sid}:0"]').is_disabled()                                  # the last loop stays


def settled(page, sid, n, count=4):
    page.wait_for_function(f"(()=>{{const p=CRATE.MX.slots['{sid}'];return p&&p.n==={n}&&p.loops.length==={count}&&p.loops.every(l=>l._buf&&Math.abs(l._buf.duration-{n}*4*60/CRATE.MX.bpm)<0.2)&&!p._loading}})()", timeout=60000)


def test_the_length_cuts_every_layer_and_repeats_or_cuts_the_sequence(page):
    sid = add_skipper(page)
    s0 = seq(page, sid)
    set_sknum(page, "sklen", sid, 2)
    settled(page, sid, 2)
    assert seq(page, sid) == s0 + s0                                                            # repeated to 2 × 16 steps
    assert page.locator(f'[data-sklane="{sid}"] .mxskc').count() == 4 * 32
    assert page.evaluate(f"CRATE.MX.slots['{sid}'].loops.every(l=>l.n===2)") and page.evaluate(f"CRATE.MX.slots['{sid}'].density") == 0.875
    assert json.loads(page.evaluate("localStorage.getItem('dcStems')"))["slots"][sid]["n"] == 2   # saved
    time.sleep(0.7)
    page.click(f'[data-mxroll="{sid}"]')                                                        # the die keeps the length
    page.wait_for_function(f"(()=>{{const p=CRATE.MX.slots['{sid}'];return p&&p.n===2&&p.loops.length===4&&p.loops.every(l=>l._buf)&&!p._loading&&p.seq.length===32}})()", timeout=60000)
    time.sleep(0.7)
    set_sknum(page, "sklen", sid, 1)                                            # shorter: the first bar stays
    settled(page, sid, 1)
    assert len(seq(page, sid)) == 16
    page.keyboard.press("Meta+z")                                                               # ⌘Z: the length back
    page.wait_for_function(f"CRATE.MX.slots['{sid}'].n===2 && CRATE.MX.slots['{sid}'].seq.length===32")
    page.wait_for_function(f"document.querySelector('[data-sklen=\"{sid}\"]')?.dataset.skix==='1'")


def test_speed_doubles_or_halves_every_layer_and_the_die_keeps_it(page):
    sid = add_skipper(page)
    k0 = page.evaluate(f"CRATE.MX.slots['{sid}'].loops.map(l=>l.k)")
    page.click(f'[data-mxrow="{sid}"] [data-trmore]')
    page.select_option(f'[data-mxspeed="{sid}"]', "2")
    page.wait_for_function(f"(()=>{{const p=CRATE.MX.slots['{sid}'];return p.speed===2&&p.loops.every(l=>l._buf)&&!p._loading}})()", timeout=60000)
    assert page.evaluate(f"CRATE.MX.slots['{sid}'].loops.map(l=>l.k)") == [k * 2 for k in k0]
    assert "×2" in page.locator(f'[data-mxrow="{sid}"] .trsrc .sub').inner_text()
    page.locator(f'[data-sklane="{sid}"]').focus()
    page.keyboard.press("*")                                                                    # no further than ×2
    time.sleep(0.3)
    assert page.evaluate(f"CRATE.MX.slots['{sid}'].speed") == 2
    page.keyboard.press(":")                                                                    # back to ×1
    page.wait_for_function(f"(()=>{{const p=CRATE.MX.slots['{sid}'];return !p.speed&&p.loops.every(l=>l._buf)&&!p._loading}})()", timeout=60000)
    assert page.evaluate(f"CRATE.MX.slots['{sid}'].loops.map(l=>l.k)") == k0
    page.keyboard.press(":")
    page.wait_for_function(f"(()=>{{const p=CRATE.MX.slots['{sid}'];return p.speed===0.5&&p.loops.every(l=>l._buf)&&!p._loading}})()", timeout=60000)
    page.click(f'[data-mxroll="{sid}"]')                                                         # a deal keeps the speed: its layers' k are dealt × :2
    page.wait_for_function(f"(()=>{{const p=CRATE.MX.slots['{sid}'];return p.speed===0.5&&p.loops.length===4&&p.loops.every(l=>l._buf&&[0.25,0.5,1].includes(l.k))&&!p._loading}})()", timeout=60000)
    assert json.loads(page.evaluate("localStorage.getItem('dcStems')"))["slots"][sid]["speed"] == 0.5


def test_a_lit_step_is_a_piece_of_its_layers_audio_moved_copied_duplicated_and_shuffled_in_place(page):
    sid = add_skipper(page)
    page.evaluate(f"(()=>{{const p=CRATE.MX.slots['{sid}'];p.seq=[0,0,0,0,1,1,1,1,2,2,2,2,3,3,3,3];CRATE.mxSave()}})()")   # (layer 0 on steps 1-4)
    P = f"CRATE.MX.slots['{sid}']"
    order = lambda j=0: page.evaluate(f"{P}.loops[{j}].order||null")
    seq = lambda: page.evaluate(f"{P}.seq")
    lane = page.locator(f'[data-sklane="{sid}"]')
    def drag(j0, k0, j1, k1, alt=False):
        src = cell(page, sid, j0, k0).bounding_box(); dst = cell(page, sid, j1, k1).bounding_box()
        if alt: page.keyboard.down("Alt")
        page.mouse.move(src["x"] + src["width"] / 2, src["y"] + src["height"] / 2); page.mouse.down()
        for f in (0.2, 0.5, 0.8, 1.0):
            page.mouse.move(src["x"] + (dst["x"] - src["x"]) * f + src["width"] / 2, src["y"] + (dst["y"] - src["y"]) * f + src["height"] / 2)
        page.mouse.up()
        if alt: page.keyboard.up("Alt")
    assert lane.locator(".mxskr").count() == 4 and lane.locator("[data-skcell]").count() == 64          # one view: a row a layer, no chop rows
    cell(page, sid, 0, 1).click()                                                                     # his ask: the second chop duplicated...
    page.keyboard.press("Meta+d")
    page.wait_for_function(f"({P}.loops[0].order||[])[2]===1")
    assert seq()[2] == 0 and order()[1] == 1 and "sel" in cell(page, sid, 0, 2).get_attribute("class")
    cell(page, sid, 0, 3).click()                                                                     # ...and the fourth taken out
    page.keyboard.press("Backspace")
    page.wait_for_function(f"{P}.seq[3]===-1")
    assert [c for s, c in enumerate(order()) if c != s] == [1]                                        # only step 3 plays another chop; the empty place holds its own
    assert lane.locator(".mxskc.on.mv").count() == 1 and "mv" in cell(page, sid, 0, 2).get_attribute("class")
    drag(0, 2, 0, 5)                                                                                  # a drag takes the sound along
    page.wait_for_function(f"{P}.seq[5]===0 && {P}.seq[2]===-1")
    assert order()[5] == 1 and order()[2] == 2
    drag(0, 0, 0, 6, alt=True)                                                                        # ⌥-drag: a copy, with its sound
    page.wait_for_function(f"{P}.seq[6]===0 && ({P}.loops[0].order||[])[6]===0")
    assert seq()[0] == 0 and order()[0] == 0
    drag(0, 6, 1, 6)                                                                                  # to another layer: that layer's own sound there
    page.wait_for_function(f"{P}.seq[6]===1")
    assert order()[6] == 6 and order(1) is None
    page.click(f'[data-skmenu="{sid}:0"]')                                                            # the name's menu
    menu = lane.locator(".skmenu")
    assert menu.count() == 1 and not page.locator(f'[data-skorder="{sid}:0"]').is_disabled()
    page.keyboard.press("Escape")
    page.wait_for_function("!CRATE.MX.skMenu && !document.querySelector('.skmenu')")
    page.click(f'[data-skmenu="{sid}:0"]')
    page.click(f'[data-skshuf="{sid}:0"]')                                                            # shuffle: a chop a step, none twice
    page.wait_for_function(f"(()=>{{const p={P},o=p.loops[0].order;return o&&o.some((c,s)=>p.seq[s]===0&&c!==s)}})()")
    o, s_ = order(), seq()
    lit = [o[s] for s in range(16) if s_[s] == 0]
    assert len(set(lit)) == len(lit) and all(o[s] == s for s in range(16) if s_[s] != 0) and menu.count() == 0
    saved = json.loads(page.evaluate("localStorage.getItem('dcStems')"))["slots"][sid]
    assert saved["loops"][0]["order"] == o and "order" not in saved["loops"][1]
    assert "1 layer re-cut" in page.locator(f'[data-mxrow="{sid}"] .trsrc .sub').inner_text()
    page.reload()
    page.click("#tabM")
    page.wait_for_function(f"(()=>{{const p=CRATE.MX.slots['{sid}'];return p&&p.loops&&p.loops.every(l=>l._buf)}})()", timeout=60000)
    assert order() == o                                                                               # restored
    page.click(f'[data-skmenu="{sid}:0"]')
    page.click(f'[data-skorder="{sid}:0"]')                                                           # the song's order
    page.wait_for_function(f"!{P}.loops[0].order")
    assert lane.locator(".mxskc.on.mv").count() == 0
    page.click(f'[data-skmenu="{sid}:0"]')
    assert page.locator(f'[data-skorder="{sid}:0"]').is_disabled()
    page.mouse.click(5, 5)                                                                            # a click elsewhere shuts it
    page.wait_for_function("!CRATE.MX.skMenu")


def test_an_empty_slicer_deals_four_loops_again(page):
    """A slicer left with no loops (a deal that found nothing) deals the default four on its die, not none."""
    sid = add_skipper(page)
    page.evaluate(f"(()=>{{const p=CRATE.MX.slots['{sid}'];p.loops=[];p.seq=p.seq.map(()=>-1);CRATE.mxSave()}})()")
    page.evaluate(f"CRATE.mxRoll('{sid}',false)")
    settled(page, sid, 1)
    assert any(j >= 0 for j in seq(page, sid))                                     # an empty sequence gets a new one
    assert page.evaluate("document.getElementById('toast').hidden||!/fits this tempo/.test(document.getElementById('toast').innerText)")


def _centre(page, sel):
    b = page.locator(sel).bounding_box()
    return b["x"] + b["width"] / 2, b["y"] + b["height"] / 2


def test_the_header_layers_length_and_step_are_drag_numbers_not_selects(page):
    sid = add_skipper(page)
    for kind in ("sklen", "skcount", "skres"):
        el = page.locator(f'[data-{kind}="{sid}"]')
        assert el.evaluate("e=>e.tagName") == "SPAN" and "trnum" in el.get_attribute("class") and el.get_attribute("aria-label") and el.get_attribute("title")
    assert page.locator(f'[data-skfrom="{sid}"]').evaluate("e=>e.tagName") == "SELECT"          # (the stem stays a menu)
    if os.environ.get("SHOT_DIR"):
        page.locator(f'[data-mxrow="{sid}"]').screenshot(path=os.environ["SHOT_DIR"] + "/slicer-header.png")
    # keyboard: ↓ one layer fewer, as the select did
    page.locator(f'[data-skcount="{sid}"]').focus()
    page.keyboard.press("ArrowDown")
    page.wait_for_function(f"CRATE.MX.slots['{sid}'].loops.length===3")
    assert sknum_val(page, "skcount", sid) == "3"
    # a drag up on the step: 1/16 to 1/32 (24 px a step)
    x, y = _centre(page, f'[data-skres="{sid}"]')
    page.mouse.move(x, y); page.mouse.down(); page.mouse.move(x, y - 30, steps=6); page.mouse.up()
    page.wait_for_function(f"CRATE.MX.slots['{sid}'].res===32")
    assert len(seq(page, sid)) == 32
    # a double-click resets it
    page.dblclick(f'[data-skres="{sid}"]')
    page.wait_for_function(f"CRATE.MX.slots['{sid}'].res===16")
    # typed: length 2 bars
    set_sknum(page, "sklen", sid, 2)
    settled(page, sid, 2, 3)
    assert sknum_val(page, "sklen", sid) == "2"


def test_range_sliders_follow_vertical_drag_and_the_keys_still_work(page):
    sid = add_skipper(page)
    sel = f'[data-mxdb="{sid}"]'
    v0 = float(page.locator(sel).input_value())
    x, y = _centre(page, sel)
    page.mouse.move(x, y); page.mouse.down(); page.mouse.move(x, y - 20, steps=8); page.mouse.up()
    up = float(page.locator(sel).input_value())
    assert up > v0                                                                                # up: more (200 px is the whole 30 dB range)
    assert abs((up - v0) - 20 / 200 * 30) < 1.0
    x, y = _centre(page, sel)
    page.mouse.move(x, y); page.mouse.down(); page.mouse.move(x, y + 100, steps=8); page.mouse.up()
    assert float(page.locator(sel).input_value()) < up                                            # down: less
    dens = f'[data-v="{sid}:skdens"]'                                                               # (density: the header's drag number, down for less)
    d0 = dens_val(page, sid)
    x, y = _centre(page, dens)
    page.mouse.move(x, y); page.mouse.down(); page.mouse.move(x, y + 40, steps=5); page.mouse.up()
    assert dens_val(page, sid) < d0
    page.locator(sel).focus()
    before = float(page.locator(sel).input_value())
    page.keyboard.press("ArrowRight")
    assert float(page.locator(sel).input_value()) > before
