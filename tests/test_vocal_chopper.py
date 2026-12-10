"""The Vocal Chopper in the app (Playwright, on a throwaway library of three synthetic songs whose vocals sing a note a
beat with a gap between): its own kind of track, dealt with no click into one waveform of its loops' sounding parts,
cut into chops at its syllables, a piano roll a row a chop, Generate (static/stepgen.js), the Variations
(SLICETUNE.chopPass), the Pitch tab, its keys, MIDI and wheel, Tune, Use… and the rack without vocals.

    pytest --ui tests/test_vocal_chopper.py
"""
import json
import os
import re
import subprocess
import sys
import time
import urllib.request

import numpy as np
import pytest
import soundfile as sf

from conftest import add_track

pytestmark = pytest.mark.ui
SHOTS = os.environ.get("DC_VCHOP_SHOTS")   # a folder: the screenshots for the report
SETUP = r'''
import json, numpy as np, soundfile as sf
from digitalcrate import config as C
from digitalcrate.db import connect
from digitalcrate.browser import write_browser
con = connect()
sr = 44100
for tid, hz in ((1, 220), (2, 247), (3, 262), (4, 196)):
    con.execute("INSERT INTO tracks(id,path,artist,title,duration,status) VALUES(?,?,?,?,48,'done')",
                (tid, f'synthetic{tid}.wav', f'Singer {tid}', f'Song {tid}'))
    d = C.DATA_DIR / f'stems/t{tid}'
    d.mkdir(parents=True)
    t = np.arange(48 * sr) / sr
    y = (0.1 * np.sin(2 * np.pi * 110 * t)).astype(np.float32)
    inst = hz * 2 ** ((0.4 * np.sin(2 * np.pi * 5.5 * t) + 2 * (np.floor(t / 0.5) % 3)) / 12)
    ph = 2 * np.pi * np.cumsum(inst) / sr
    pos = t % 0.5
    v = (sum(np.sin(h * ph) / h for h in range(1, 7)) * 0.2 * np.clip(np.minimum(pos - 0.03, 0.33 - pos) / 0.005, 0, 1)).astype(np.float32)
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


@pytest.fixture(scope="module")
def vc_site(tmp_path_factory):
    """A server on a throwaway library of four synthetic songs in C at 120 bpm: drums, bass and a vocal singing a
    note a beat (0.3 s of it, then a gap), stepping up and down a whole tone."""
    import socket
    root = tmp_path_factory.mktemp("vchop")
    (root / "music").mkdir()
    (root / "config.toml").write_text(f'music = "{root / "music"}"\nlibrary = "{root / "lib"}"\n')
    env = dict(os.environ, DIGITALCRATE_CONFIG=str(root / "config.toml"), DIGITALCRATE_LIBRARY=str(root / "lib"),
               DIGITALCRATE_MUSIC=str(root / "music"), DIGITALCRATE_NO_SCOUT="1", DIGITALCRATE_NO_DIALOG="1",
               DIGITALCRATE_NO_SLOT="1")
    subprocess.run([sys.executable, "-c", SETUP], env=env, check=True, capture_output=True, text=True)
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
        yield dict(base=base, lib=root / "lib", log=root / "server.log")
    finally:
        server.terminate()
        server.wait(timeout=10)
        log.close()


@pytest.fixture
def vpage(vc_site):
    from playwright.sync_api import sync_playwright
    with sync_playwright() as pw:
        browser = pw.chromium.launch(args=["--autoplay-policy=no-user-gesture-required"])
        page = browser.new_page(viewport={"width": 1440, "height": 1100})
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto(vc_site["base"])
        page.click("#tabM")
        page.wait_for_selector("#mxadd")
        page.evaluate("CRATE.MX.key='C';CRATE.MX.bpm=120")
        builtin = page.evaluate("CRATE.vcStart()")
        page.evaluate("CRATE.vcStart({vbars:999})")   # (these tests start a chopper plain: its built-in start has its own test)
        page.builtin = builtin
        yield page
        browser.close()
        assert not errors, errors


SID = "Object.keys(CRATE.MX.slots).find(k=>CRATE.skIsVC(CRATE.MX.slots[k]))"
P = f"CRATE.MX.slots[{SID}]"
READY = f"(()=>{{const p={P};return !!p&&!!p._vm&&(p.chops||[]).length>=4&&(p.seq||[]).some(j=>j>=0)&&!p._vload}})()"


def _chopper(page, loops=None, bars=None):
    """A Vocal Chopper added as a hand does (＋, a double-click on its kind), ready: dealt, joined, chopped, generated.
    loops: that many loops (the Loops number), ready again; bars: its Bars (whole songs to start). -> its id"""
    add_track(page, "vchop")
    page.wait_for_function(READY, timeout=90000)
    sid = page.evaluate(SID)
    page.wait_for_function(f"CRATE.MX.on&&document.querySelectorAll('[data-vcwave=\"{sid}\"] [data-vcsec]').length==={P}.chops.length", timeout=20000)   # (added: it plays)
    page.wait_for_timeout(200)
    if loops:
        from conftest import set_sknum
        set_sknum(page, "skcount", sid, loops)
        page.wait_for_function(f"{P}.loops.length==={loops}&&!!{P}._vm&&JSON.parse({P}._vm.key).loops.length==={loops}&&{READY}", timeout=90000)
    if bars:
        from conftest import set_sknum
        set_sknum(page, "vcbars", sid, bars)
        page.wait_for_function(f"{P}.loops.every(l=>l.n==={bars})&&!!{P}._vm&&JSON.parse({P}._vm.key).loops.every(l=>l.n==={bars})&&{READY}", timeout=90000)
        page.wait_for_function(f"document.querySelectorAll('[data-vcwave=\"{sid}\"] [data-vcsec]').length==={P}.chops.length", timeout=20000)
        page.wait_for_timeout(300)
    return sid


def _many(page, sid, n):
    """n chops by hand, one at each sung onset (0.25 s each), and a roll Generated for them (a chopper proposes five)."""
    page.evaluate(f"""(()=>{{const p={P},m=p._vm,o=[];for(const t of m.onsets||[])if(!o.length||t-o[o.length-1]>0.3)o.push(t);
      const L=o.slice(0,{n}).map(t=>({{c:[t/m.dur,Math.min(1,(t+0.25)/m.dur)],from:-1}}));CRATE.vcCommit({SID},L,null);p.seq=CRATE.vcGen(p,7);CRATE.mxSave()}})()""")
    page.evaluate("CRATE.mxSync()")
    page.wait_for_function(f"{P}.chops.length==={n}&&document.querySelectorAll('[data-vcwave=\"{sid}\"] [data-vcsec]').length==={n}", timeout=20000)
    page.wait_for_timeout(500)


def _shot(page, sel, name):
    if SHOTS:
        os.makedirs(SHOTS, exist_ok=True)
        page.locator(sel).screenshot(path=os.path.join(SHOTS, name))


def test_the_kind_is_its_own_and_with_no_click_it_is_dealt_chopped_and_generated(vpage, vc_site):
    """＋ Add a track lists Vocal Chopper (after the drum rack); a click adds it and, with nothing else done,
    it deals two vocal loops, joins their sounding parts into one waveform (no long silence inside it), proposes chops
    at the syllables (at least four, drawn on the waveform at their spans) and generates a first line in the roll.
    Its row has no stem select and says nothing of racks or pads."""
    page = vpage
    page.click("#mxadd")
    picks = page.evaluate("[...document.querySelectorAll('#mxaddmodal [data-mxaddpick]')].map(b=>[b.dataset.mxaddpick,b.querySelector('b').textContent,b.title])")
    names = {r: (nm, what) for r, nm, what in picks}
    assert [r for r, _, _ in picks].index("vchop") == [r for r, _, _ in picks].index("rack") + 1
    assert names["vchop"][0] == "Vocal Chopper" and not re.search(r"\b(rack|pads?)\b", names["vchop"][1], re.I)
    page.keyboard.press("Escape")
    t0 = time.time()
    add_track(page, "vchop")
    page.wait_for_function(READY, timeout=90000)
    took = time.time() - t0
    sid = page.evaluate(SID)
    p = page.evaluate(f"(()=>{{const p={P};return {{role:CRATE.MX.roles[{SID}],from:p.from,loops:p.loops.length,chops:p.chops,seq:p.seq,dur:p._vm.dur,bits:p._vm.bits,url:JSON.parse(p._vm.key)}}}})()")
    assert p["role"] == "skip" and p["from"] == "vocals" and p["loops"] == 2 and took < 90
    row = page.locator(f'[data-mxrow="{sid}"]')
    assert row.locator("select[data-skfrom]").count() == 0 and "Vocal Chopper" in row.locator(".trname").inner_text()
    # (its ⋯ menu's Plays list names every kind a track can be: those are other tracks' names, not the chopper's)
    html = row.evaluate("e=>{const c=e.cloneNode(true);c.querySelectorAll('select[data-mxrole]').forEach(x=>x.remove());return c.outerHTML}")
    text = row.evaluate("e=>{const c=e.cloneNode(true);c.querySelectorAll('select[data-mxrole]').forEach(x=>x.remove());return c.textContent}")
    assert row.locator("select[data-mxrole]").input_value() == "vchop"
    assert not re.search(r"\b(drum rack|rack|pads?)\b", text, re.I), text
    assert not re.search(r"(drum rack|\brack\b|\bpads?\b)", re.sub(r'data-[a-z]+="[^"]*"|class="[^"]*"', "", html), re.I)
    # the sections: at their spans on the waveform, in order, inside it
    C = p["chops"]
    assert len(C) >= 4 and all(0 <= a < b <= 1 for a, b in C) and C == sorted(C)
    boxes = page.evaluate(f"""[...document.querySelectorAll('[data-vcwave="{sid}"] [data-vcsec]')].map(e=>{{const r=e.getBoundingClientRect(),w=e.parentElement.getBoundingClientRect();return [(r.left-w.left)/w.width,(r.right-w.left)/w.width]}})""")
    assert len(boxes) == len(C) and all(abs(x[0] - c[0]) < 0.01 and abs(x[1] - c[1]) < 0.01 for x, c in zip(boxes, C))
    # the joined waveform: the loops' sounding bits end to end, each bit from its loop, no long silence inside
    assert {b[0] for b in p["bits"]} == {0, 1} and abs(p["bits"][-1][6] - p["dur"]) < 0.02
    lib = vc_site["lib"]
    r = json.loads(urllib.request.urlopen(urllib.request.Request(vc_site["base"] + "api/stems/vchop", data=json.dumps(p["url"]).encode(), headers={"Content-Type": "application/json"})).read())
    y = sf.read(str(lib / r["url"]), dtype="float32", always_2d=True)[0][:, 0]
    fr = int(0.005 * 44100)
    lvl = np.array([np.abs(y[i:i + fr]).max() for i in range(0, len(y) - fr, fr)])
    quiet = lvl < 10 ** (-50 / 20)
    run, longest = 0, 0
    for q in quiet[4:-4]:
        run = run + 1 if q else 0
        longest = max(longest, run)
    assert longest * 0.005 <= 0.21, longest * 0.005                                    # (only silences over 0.2 s are cut)
    # the roll: a row a chop, its hits the line
    rows = page.locator(f'[data-sklane="{sid}"] [data-vcrow]')
    assert rows.count() == len(C)
    lit = page.evaluate(f"[...document.querySelectorAll('[data-sklane=\"{sid}\"] .mxskc.on')].map(e=>e.dataset.skcell.split(':').slice(1).map(Number))")
    assert sorted((k, j) for j, k in lit) == sorted((k, j) for k, j in enumerate(p["seq"]) if j >= 0)


def test_a_sections_edge_drag_changes_its_span_and_a_double_click_adds_one_backspace_takes_it_out(vpage):
    """A section's right edge dragged in: that chop is shorter, the others stay, its hits stay its own. A double-click on
    the waveform where no section is (the room it left) adds one there; Backspace takes the selected one out and its
    hits rest."""
    page = vpage
    sid = _chopper(page, bars=4)
    C0 = page.evaluate(f"{P}.chops")
    seq0 = page.evaluate(f"{P}.seq")
    sec = page.locator(f'[data-vcsec="{sid}:1"] .vced.r')
    box = sec.bounding_box()
    page.mouse.move(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
    page.mouse.down()
    page.mouse.move(box["x"] - 40, box["y"] + box["height"] / 2, steps=5)
    page.mouse.up()
    page.wait_for_function(f"{P}.chops[1][1]<{C0[1][1]}-0.01")
    C1 = page.evaluate(f"{P}.chops")
    assert C1[1][0] == C0[1][0] and C1[0] == C0[0] and C1[2:] == C0[2:] and page.evaluate(f"{P}.seq") == seq0
    w = page.locator(f'[data-vcwave="{sid}"]').bounding_box()
    r = page.evaluate(f"""(()=>{{const r=document.querySelector('[data-vcsec="{sid}:1"]').getBoundingClientRect(),w=document.querySelector('[data-vcwave="{sid}"]').getBoundingClientRect();return [(r.left-w.left)/w.width,(r.right-w.left)/w.width]}})()""")
    assert abs(r[1] - C1[1][1]) < 0.01
    # a double-click where there is none: a new chop there, in order; Backspace takes it out again
    gap = (C1[1][1] + C1[2][0]) / 2
    n = len(C1)
    page.mouse.dblclick(w["x"] + w["width"] * gap, w["y"] + 4)
    page.wait_for_function(f"{P}.chops.length==={n + 1}")
    page.locator(f'[data-vcwave="{sid}"]').focus()
    j = page.evaluate("CRATE.MX.vcSel.j")
    page.keyboard.press("Backspace")
    page.wait_for_function(f"{P}.chops.length==={n}")
    # a chop with hits taken out: its hits rest, the later chops' hits follow their chops
    seq = page.evaluate(f"{P}.seq")
    k = next(j for j in range(n) if j in seq and j < n - 1)
    page.click(f'[data-vcsec="{sid}:{k}"]')
    page.locator(f'[data-vcwave="{sid}"]').focus()
    page.keyboard.press("Backspace")
    page.wait_for_function(f"{P}.chops.length==={n - 1}")
    assert page.evaluate(f"{P}.seq") == [-1 if x == k else x - 1 if x > k else x for x in seq]


def test_a_click_on_a_section_plays_it_and_lights_it_and_a_hit_plays_its_section(vpage):
    """A click on a section (or its row's note) plays that chop at once and lights the section and its row; while the
    mixer plays, each hit of the roll is a voice of its own chop, and the sounding one lights with its section."""
    page = vpage
    sid = _chopper(page)
    page.evaluate("CRATE.mxPlay&&CRATE.MX.on&&CRATE.mxPlay(false)")
    page.wait_for_function("!CRATE.MX.on")
    page.click(f'[data-vcsec="{sid}:2"]')
    page.wait_for_function(f"({P}._sk||[]).some(e=>e.j===2)")
    page.wait_for_function(f"document.querySelector('[data-vcsec=\"{sid}:2\"]').classList.contains('now')&&document.querySelector('[data-vcrow=\"{sid}:2\"]').classList.contains('now')", timeout=3000)
    page.click(f'[data-vcplay="{sid}:3"]')
    page.wait_for_function(f"({P}._sk||[]).some(e=>e.j===3)")
    # playing: the voices scheduled are the line's hits, each its own chop
    page.evaluate(f"{P}._vlog=[]")
    page.evaluate("CRATE.mxPlay(true)")
    page.wait_for_function(f"({P}._vlog||[]).length>=6", timeout=20000)
    got = page.evaluate(f"(()=>{{const p={P},cyc=(p.n||1)*(p.res||16);return p._vlog.filter(e=>e.step<cyc).map(e=>[e.step%cyc,e.j])}})()")
    seq = page.evaluate(f"{P}.seq")
    runs = page.evaluate(f"CRATE.vcPassOf({P},0).runs")
    starts = {r[0]: r[2] for r in runs}
    assert all(starts.get(s) == j for s, j in got), (got, runs)
    page.wait_for_function(f"document.querySelector('[data-vcbox=\"{sid}\"] .vcsec.now')&&document.querySelector('[data-sklane=\"{sid}\"] .mxskc.now')", timeout=10000)
    lit = page.evaluate(f"[...document.querySelectorAll('[data-vcbox=\"{sid}\"] .vcsec.now')].map(e=>+e.dataset.vcsec.split(':')[1])")
    assert lit and all(j in seq or j in (2, 3) for j in lit)                             # (the line's, or the two heard by a click, ringing on)


def test_generate_is_stepgen_with_the_chops_as_voices_its_density_nests_and_its_feel(vpage):
    """Generate: STEPGEN's pattern with the chops as voices, each starting where it was sung (its onset), nested
    density (down then up gives the same line back), and the feel: at the defaults (14 of 16 steps), at least two
    gate lengths and three to seven accents."""
    page = vpage
    sid = _chopper(page)
    page.click(f'[data-skrand="{sid}"]')
    page.wait_for_function(f"{P}.rseed")
    seed, seq, acc = page.evaluate(f"[{P}.rseed,{P}.seq,{P}.acc]")
    want = page.evaluate(f"""(()=>{{const p={P},C=p.chops,cyc=(p.n||1)*(p.res||16),G=STEPGEN;
      const pat=G.pattern({{voices:C.length,steps:cyc,res:p.res||16,run:p.run,seed:p.rseed,ok:()=>true,onsets:C.map((c,j)=>{{const o=new Array(cyc).fill(false),s=CRATE.vcOwnStep(p,j);if(s!=null)o[s]=true;return o}})}});
      return G.nest(new Array(cyc).fill(-1),pat,p.density,()=>true,C.length)}})()""")
    assert seq == want
    hits = [s for s, j in enumerate(seq) if j >= 0]
    assert page.evaluate(f"{P}.density") == 0.875 and len(hits) >= 12
    runs = page.evaluate(f"SLICETUNE.chopRuns({P}.seq,null).map(r=>r[1])")
    assert len(set(runs)) >= 2 and 3 <= sum(acc[s] for s in hits) <= 7                 # (notes of more than one length; accents)
    feel = page.evaluate(f"STEPGEN.feel({{steps:16,seed:{seed}}})")
    assert feel == {"acc": acc} and page.evaluate(f"[{P}.glen,{P}.oct]") == [None, None]   # (no gates, no octave jumps)
    # a home chop: one chop holds more of the line than any other
    from collections import Counter
    cnt = Counter(j for j in seq if j >= 0).most_common()
    assert len(cnt) >= 2 and cnt[0][1] >= 2
    # density down then up: the same line back
    from conftest import set_dens
    set_dens(page, sid, 0.375)
    page.wait_for_function(f"{P}.density===0.375")
    thin = page.evaluate(f"{P}.seq")
    assert sum(1 for j in thin if j >= 0) == 6 and all(j < 0 or j == seq[s] for s, j in enumerate(thin))
    set_dens(page, sid, 0.875)
    page.wait_for_function(f"{P}.density===0.875")
    assert page.evaluate(f"{P}.seq") == seq


def test_a_missed_chance_plays_another_chop_and_vary_and_drift_are_the_slicers_own(vpage):
    """The Variations dock as the slicer has it, its words plain. A step's chance saved before at 0 % (Swap chop 100 %): every pass it plays
    another chop, never a rest. Change chops (Vary) and Density drift run through SLICETUNE.vary, the frozen function: chopPass
    is vary with the chops as layers, then vary on the line seen as one layer."""
    page = vpage
    sid = _chopper(page)
    if page.locator(".skvrail").count() == 0:   # (a chopper opens on its Variations)
        page.click(f'[data-mxrow="{sid}"] .tractions button:has-text("Variations")')
    page.wait_for_selector(".skvrail")
    dock = page.inner_text(".skvrail")
    assert "Repeat" in dock and "Own sound" not in dock and "Change chops" in dock and "Density drift" in dock and "steps" in dock.lower()
    seq = page.evaluate(f"{P}.seq")
    lit = [s for s, j in enumerate(seq) if j >= 0]
    page.evaluate(f"CRATE.skSetCond({SID},{json.dumps(lit)},{{w:0}})")
    for k in range(6):
        r = page.evaluate(f"CRATE.vcPassOf({P},{k})")
        assert [s for s, j in enumerate(r["seq"]) if j >= 0] == lit
        assert all(r["seq"][s] != seq[s] for s in lit), (k, r["seq"], seq)
    page.evaluate(f"CRATE.skSetCond({SID},{json.dumps(lit)},null)")
    # Vary and Drift: the pass is what the frozen vary gives, composed as chopPass says
    page.evaluate(f"CRATE.skSetTrackVar({SID},'vary',100);CRATE.skSetTrackVar({SID},'drift',30)")
    for k in range(4):
        got, want = page.evaluate(f"""(()=>{{const p={P},T=SLICETUNE,n=p.chops.length,t=T.trackOf(p),cyc=p.seq.length;
          const r=T.vary({{seq:p.seq,cond:null,layers:Array.from({{length:n}},()=>({{order:null,em:null}})),fill:t.fill,vary:0,drift:t.drift,seed:t.seed}},{k});
          const lead=r.seq.slice(),f=lead.findIndex(j=>j>=0),W=Math.max(cyc,n),pad=a=>a.concat(new Array(W-cyc).fill(-1));for(let i=1;i<=cyc;i++){{const s=(f+i)%cyc;if(lead[s]<0)lead[s]=lead[(s-1+cyc)%cyc]}}
          const v=T.vary({{seq:pad(r.seq.map(j=>j>=0?0:-1)),cond:null,layers:[{{order:pad(lead.map(j=>j<0?0:j)).map(j=>j<0?0:j),em:Array.from({{length:W}},(_,c)=>c>=n)}}],fill:0,vary:t.vary,drift:0,seed:t.seed}},{k});
          return [CRATE.vcPassOf(p,{k}).seq,r.seq.map((j,s)=>j>=0?(v.orders[0]||lead)[s]:-1)]}})()""")
        assert got == want
    passes = [page.evaluate(f"CRATE.vcPassOf({P},{k}).seq") for k in range(4)]
    assert len({json.dumps(x) for x in passes}) > 1   # (every loop another line)
    if SHOTS:
        page.locator(f'[data-mxrow="{sid}"]').screenshot(path=os.path.join(SHOTS, "variations-tab.png"))


def test_the_pitch_tab_is_the_choppers_with_in_key_and_auto(vpage):
    """The Pitch tab admits the chopper: Record and the melody's Length, Note (its first choice "in key" while Tune
    is on), Auto (Range, Notes, Chance) and the formants; Auto writes in-key notes on the lit steps."""
    page = vpage
    sid = _chopper(page)
    page.click(f'[data-mxrow="{sid}"] .tractions button:has-text("Pitch")')
    page.wait_for_selector(".mdock")
    txt = page.inner_text(".mdock")
    assert page.locator(f'.mdock select[data-mdvoice="{sid}"]').input_value() == "move"   # (Voice: shifts with pitch, to start)
    for w in (("Record",) if page.evaluate("CRATE.VC_RECORD()") else ()) + ("Length", "Auto", "Range", "Notes", "Chance", "Voice"):
        assert w.lower() in txt.lower(), (w, txt)
    assert page.locator('.mdock [data-v$=":mdpitch"]').count() == 0   # (the wheel is the chopper's own, on the track)
    page.click(f'[data-sklane="{sid}"] .mxskc.on')
    page.wait_for_selector('.mdock select[data-mdalt="0"]')
    assert page.locator('.mdock select[data-mdalt="0"] option').first.inner_text() == "in key"
    page.click('[data-mdauto]')
    page.wait_for_function(f"({P}.pitch||[]).some(Boolean)")
    P_ = page.evaluate(f"{P}.pitch")
    lit = [s for s, j in enumerate(page.evaluate(f"{P}.seq")) if j >= 0]
    assert all(P_[s] and P_[s]["n"] % 12 in (0, 2, 4, 5, 7, 9, 11) for s in lit if P_[s])
    if SHOTS:
        page.locator(f'[data-mxrow="{sid}"]').screenshot(path=os.path.join(SHOTS, "pitch-tab.png"))


def test_use_lists_song_and_bars_never_files_and_takes_a_vocal_in_a_loops_place(vpage):
    """A loop's name opens Use…: the mix's Vocals tracks by song and bars (never a file's name); one picked takes that
    loop's place, the waveform is made again and its chops found again."""
    page = vpage
    add_track(page, "vocals")
    page.wait_for_function("CRATE.MX.order.some(s=>CRATE.MX.roles[s]==='vocals'&&CRATE.MX.slots[s]&&CRATE.MX.slots[s].track!=null)", timeout=60000)
    sid = _chopper(page)
    page.click(f'[data-skmenu="{sid}:0"]')
    page.click(f'[data-skuse="{sid}:0"]')
    items = page.locator(f'[data-vcuse^="{sid}:0:"]')
    assert items.count() >= 1
    texts = items.all_inner_texts()
    assert all(re.search(r"— .+ · bars? \d+(–\d+)?", t) for t in texts) and not any(re.search(r"\.(wav|flac|aif)", t, re.I) for t in texts), texts
    v = page.evaluate("(()=>{const s=CRATE.MX.order.find(s=>CRATE.MX.roles[s]==='vocals'&&CRATE.MX.slots[s]&&CRATE.MX.slots[s].track!=null);const v=CRATE.MX.slots[s];return [v.track,v.bar0]})()")
    key0 = page.evaluate(f"{P}._vm.key")
    items.first.click()
    page.wait_for_function(f"{P}.loops[0].track==={v[0]}&&{P}.loops[0].bar0==={v[1]}&&{P}._vm&&{P}._vm.key!=={json.dumps(key0)}&&!{P}._vload", timeout=60000)
    page.wait_for_function(READY, timeout=60000)


def test_a_saved_vocals_slicer_opens_as_a_chopper(vpage):
    """A mix saved with a Step Slicer of vocals (before the chopper: no chops) opens as a Vocal Chopper: its loops
    joined, chops found, a line generated."""
    page = vpage
    page.evaluate("""(()=>{const sv={v:5,bpm:120,key:'C',order:['sv1'],roles:{sv1:'skip'},slots:{sv1:{stem:'skip',from:'vocals',
      loops:[{track:1,bar0:0,n:1,k:1,semis:0,artist:'Singer 1',title:'Song 1'},{track:2,bar0:2,n:1,k:1,semis:0,artist:'Singer 2',title:'Song 2'}],
      seq:[0,0,1,1,0,0,1,1,0,0,1,1,0,0,1,1],res:16,n:1,run:[1,3],density:0.85,db:0}}};
      localStorage.setItem('dcStems',JSON.stringify(sv))})()""")
    page.reload()
    page.click("#tabM")
    page.wait_for_function("CRATE.MX.slots.sv1", timeout=30000)
    page.wait_for_function("(()=>{const p=CRATE.MX.slots.sv1;return CRATE.skIsVC(p)&&p._vm&&(p.chops||[]).length>=4&&p.vsig})()", timeout=60000)
    assert page.locator('[data-mxrow="sv1"] [data-vcwave]').count() == 1 and page.locator('[data-mxrow="sv1"] select[data-skfrom]').count() == 0
    assert "Vocal Chopper" in page.inner_text('[data-mxrow="sv1"] .trname')


def test_the_rack_no_longer_lists_vocals(vpage):
    """The drum rack's + pad search lists drum hits and drum loops only: no vocals, no bounces of them, no Vocals track."""
    page = vpage
    add_track(page, "vocals")
    page.wait_for_function("CRATE.MX.order.some(s=>CRATE.MX.roles[s]==='vocals'&&CRATE.MX.slots[s]&&CRATE.MX.slots[s].track!=null)", timeout=60000)
    add_track(page, "rack")
    rid = page.evaluate("CRATE.MX.order.find(s=>CRATE.MX.roles[s]==='rack')")
    page.wait_for_timeout(1500)   # (this library has no drum hits: the rack stays empty, its Edit opened by hand)
    page.evaluate(f"""(()=>{{const M=CRATE.MX;if(!(M.slots['{rid}']&&M.slots['{rid}'].pads))M.slots['{rid}']={{db:-2,stem:'rack',pads:[],n:1,every:1,artist:'',title:''}};M.rkOpen='{rid}';return CRATE.mxSync()}})()""")
    page.wait_for_selector("#rkq")
    for q in ("vocal", "singer", "song"):
        page.fill("#rkq", q)
        page.wait_for_timeout(200)
        assert page.locator("[data-rkchop]").count() == 0
        assert not re.search(r"\b(vocals?|bounce)\b", page.inner_text(".mxrkadd"), re.I) or page.locator(".mxrkadd button").count() == 0
    assert "vocal" not in page.get_attribute("#rkq", "placeholder").lower()
    assert page.evaluate("typeof CRATE.rkSlice==='function'&&CRATE.rkSlice.length===2")   # (drum loops still slice)


def test_its_keys_and_midi_notes_play_chops_and_the_latency_is_measured(vpage):
    """With the chopper selected, 1 2 3 4 Q W E R … play chops 1, 2, 3 …: the chop sounds at once (the time from the
    key to its sound being started, measured, well under 30 ms past the audio buffer) and lights; a MIDI note from chop
    pad 1's note up plays that chop. Record on while it plays: a key goes on the nearest step, one undo step."""
    page = vpage
    sid = _chopper(page)
    page.evaluate("CRATE.MX.on&&CRATE.mxPlay(false)")
    page.locator(f'[data-mxrow="{sid}"] .trname').click()
    page.evaluate(f"{P}._sk=[];CRATE.MX.vcLat=[]")
    for k, key in enumerate("awse"):   # (Live's computer keyboard: A is C3, chop 1; W C#3, chop 2 …)
        page.keyboard.press(key)
        page.wait_for_function(f"({P}._sk||[]).some(e=>e.j==={k})")
    lat = page.evaluate("CRATE.MX.vcLat")
    assert len(lat) == 4 and all(x["ms"] < 30 and x["ahead"] < 1 for x in lat), lat
    print("key → sound started (ms):", [x["ms"] for x in lat], "audio buffer (ms):", lat[0]["base"])
    page.evaluate(f"{P}._sk=[]")
    assert page.evaluate("CRATE.vcMidi(0x90,61,100,44)") is True                       # (C#3: chop 2)
    assert page.evaluate(f"({P}._sk||[]).map(e=>e.j)") == [1]
    assert page.evaluate("CRATE.vcMidi(0x90,60+40,100,44)") is False   # (no chop there)
    keys = page.evaluate(f"[...document.querySelectorAll('[data-sklane=\"{sid}\"] .vckey')].slice(0,3).map(e=>e.textContent)")
    assert keys == ["C3", "C#3", "D3"]
    # Record on, playing: a key goes on the nearest step
    if not page.evaluate("CRATE.VC_RECORD()"):
        pytest.skip("Record is shelved (VC_RECORD)")
    page.click(f'[data-mxrow="{sid}"] .vcrec')
    page.evaluate("CRATE.mxPlay(true)")
    page.wait_for_function(f"CRATE.MX.on&&({P}._sk||[]).some(e=>e.step!=null)", timeout=20000)
    before = page.evaluate(f"{P}.seq.slice()")
    n = min(17, page.evaluate(f"{P}.chops.length"))   # (the last chop a computer key plays)
    page.keyboard.press("awsedftgyhujkolp;"[n - 1])
    page.wait_for_function(f"JSON.stringify({P}.seq)!=={json.dumps(json.dumps(before))}", timeout=5000)
    page.click(f'[data-mxrow="{sid}"] .vcrec')
    after = page.evaluate(f"{P}.seq")
    assert any(a == n - 1 and b != n - 1 for a, b in zip(after, before))


def _held_voice(page, sid, j):
    """A key held on chop j (its longest, as it sings): -> how to read that voice's detune now (cents)"""
    page.evaluate(f"(()=>{{const p={P};(p._sk||[]).forEach(e=>e.end=0);p._sk=[];CRATE.vcKey({SID},{j},{{timeStamp:performance.now()}},'test')}})()")
    return f"(()=>{{const e={P}._sk.slice(-1)[0];return [e.srcs[0].detune.value,e.base]}})()"


def test_the_wheel_is_a_pitch_bend_in_key_that_springs_back_and_records(vpage):
    """The wheel: a real wheel in the chopper's own row (not a slider), up to 7 semitones either way, dragged or
    scrolled; let go, it springs back to 0 (a pitch bend). Turned, it bends the voices sounding now at once, from the
    key's note to the key's note (C major: never between), each within 50 ms; Tune off, whole semitones. MIDI's pitch
    bend and the mod wheel (0 at rest) turn it. Recorded while playing, its moves and its return are a line over the
    loops, and the hits there are bent as it was."""
    page = vpage
    sid = _chopper(page)
    page.evaluate("CRATE.MX.on&&CRATE.mxPlay(false)")
    wh = page.locator(f'[data-vcwheel="{sid}"]')
    assert wh.count() == 1 and wh.locator(".vcwslot .vcwdrum").count() == 1 and wh.get_attribute("role") == "slider"
    assert wh.get_attribute("aria-valuemin") == "-7" and wh.get_attribute("aria-valuemax") == "7"
    assert "double-click" not in wh.get_attribute("title") and "springs back" in wh.get_attribute("title")
    b = wh.locator(".vcwslot").bounding_box()
    cx, cy = b["x"] + b["width"] / 2, b["y"] + b["height"] / 2
    page.mouse.move(cx, cy)
    page.mouse.down()
    page.mouse.move(cx, cy - 300, steps=12)
    assert page.evaluate(f"{P}.wheel") == 7 and wh.locator("output").inner_text() == "+7 st"   # (held: up all the way)
    page.mouse.up()
    t0 = time.time()
    page.wait_for_function(f"!{P}.wheel", timeout=2000)
    assert time.time() - t0 < 0.3                                                         # (let go: back to 0 at once)
    page.mouse.move(cx, cy)
    page.mouse.down()
    page.mouse.move(cx, cy + 400, steps=12)
    assert page.evaluate(f"{P}.wheel") == -7
    page.mouse.up()
    page.wait_for_function(f"!{P}.wheel", timeout=2000)
    page.mouse.move(b["x"] + 10, b["y"] + 20)
    for _ in range(3):
        page.mouse.wheel(0, -60)
    page.wait_for_function(f"{P}.wheel===3")
    page.wait_for_function(f"!{P}.wheel", timeout=2000)                                  # (the scrolling stopped: back)
    page.evaluate("CRATE.mdKnobMidi(1)")
    assert page.evaluate(f"{P}.wheel") == 7
    page.evaluate("CRATE.mdKnobMidi(0)")
    assert page.evaluate(f"{P}.wheel||0") == 0                                           # (the mod wheel at rest: 0)
    page.evaluate("CRATE.vcMidi(0xE0,0,96,44)")
    assert page.evaluate(f"{P}.wheel") == 4                                              # (half way up: 3.5, rounded)
    page.evaluate("CRATE.vcMidi(0xE0,0,64,44)")
    assert page.evaluate(f"{P}.wheel||0") == 0
    if SHOTS:   # (the wheel held up a fifth, and its Record, with room round them)
        page.evaluate(f"CRATE.vcWheelSet({SID},7,false)")
        bb = page.locator(f'[data-mxrow="{sid}"] .vcwbox').bounding_box()
        page.screenshot(path=os.path.join(SHOTS, "wheel.png"), clip=dict(x=bb["x"] - 60, y=bb["y"] - 70, width=bb["width"] + 90, height=bb["height"] + 90))
        page.evaluate(f"CRATE.vcWheelSet({SID},0,false)")
    # a held chop bent live, from the key's note to the key's note, each within 50 ms
    j = page.evaluate(f"(()=>{{const p={P};let best=0;p.chops.forEach((c,i)=>{{if(CRATE.vcSung(p,i)!=null&&c[1]-c[0]>p.chops[best][1]-p.chops[best][0])best=i}});return best}})()")
    rd = _held_voice(page, sid, j)
    base = page.evaluate(rd)[1]
    assert base is not None and round(base) % 12 in (0, 2, 4, 5, 7, 9, 11)
    for w in range(1, 8):   # (each from the step below, on a voice sounding now: a chop is short)
        page.evaluate(f"CRATE.vcRelease('test');CRATE.vcWheelSet({SID},{w - 1},false)")
        rd = _held_voice(page, sid, j)
        page.evaluate(f"CRATE.vcWheelSet({SID},{w},true)")
        want = 100 * page.evaluate(f"SLICETUNE.chopBend({base},{w},SLICETUNE.keyOf('C'),true)")
        assert round(base + want / 100) % 12 in (0, 2, 4, 5, 7, 9, 11)
        page.wait_for_timeout(50)
        assert abs(page.evaluate(rd)[0] - want) < 6, (w, page.evaluate(rd), want)
    page.evaluate(f"CRATE.vcWheelSet({SID},7,true)")
    page.wait_for_timeout(50)
    page.evaluate("CRATE.vcRelease('test')")
    # Tune off: whole semitones
    page.evaluate(f"CRATE.vcTuneToggle({SID})")
    page.wait_for_function(f"{P}.tune&&{P}.tune.off===true")
    rd = _held_voice(page, sid, j)
    page.evaluate(f"CRATE.vcWheelSet({SID},2,true)")
    page.wait_for_timeout(60)
    assert abs(page.evaluate(rd)[0] - 200) < 6
    page.evaluate("CRATE.vcRelease('test')")
    page.evaluate(f"CRATE.vcWheelSet({SID},0,false)")
    page.evaluate(f"CRATE.vcTuneToggle({SID})")
    page.wait_for_function(f"!{P}.tune.off")
    # Record: turned to +7 while it plays, let go: the line holds +7, then the return, then 0
    if not page.evaluate("CRATE.VC_RECORD()"):
        pytest.skip("Record is shelved (VC_RECORD)")
    page.locator(f'[data-mxrow="{sid}"] .trname').click()
    page.click(f'[data-mxrow="{sid}"] .vcrec')
    page.evaluate("CRATE.mxPlay(true)")
    page.wait_for_function(f"CRATE.MX.on&&({P}._sk||[]).some(e=>e.step!=null)", timeout=20000)
    page.mouse.move(cx, cy)
    page.mouse.down()
    page.mouse.move(cx, cy - 72, steps=3)   # (+7)
    page.wait_for_timeout(900)
    assert page.evaluate(f"{P}.wheel") == 7
    page.mouse.up()
    t0 = time.time()
    page.wait_for_function(f"!{P}.wheel", timeout=2000)
    assert time.time() - t0 < 0.3
    page.wait_for_timeout(700)
    page.click(f'[data-mxrow="{sid}"] .vcrec')
    W = page.evaluate(f"{P}.wauto")
    assert W and 7 in W and 0 in W, W
    i7 = W.index(7)
    after = [x for x in W[i7:] + W[:i7] if x is not None]
    assert after[:after.index(0)] == sorted(after[:after.index(0)], reverse=True)       # (the bend's shape, then back to 0)
    page.evaluate(f"CRATE.vcWheelSet({SID},0,false);{P}._vlog=[]")
    page.wait_for_timeout(2500)
    got = page.evaluate(f"({P}._vlog||[]).map(e=>[e.step,e.wheel])")
    assert got, "no hits scheduled"
    PS = len(W)
    assert all((w == W[k % PS] if W[k % PS] is not None else w == 0) for k, w in got), (got, W)
    page.evaluate("CRATE.mxPlay(false)")


def test_a_key_plays_its_chop_while_held_and_a_new_hit_of_a_chop_stops_its_last(vpage):
    """A key or a MIDI note plays its chop as long as it is held (let go: it stops), else to the chop's end; recorded,
    its note is as long as it was held. A chop played again while it still sounds stops there: one voice a chop,
    different chops overlap."""
    page = vpage
    sid = _chopper(page)
    page.evaluate("CRATE.MX.on&&CRATE.mxPlay(false)")
    page.locator(f'[data-mxrow="{sid}"] .trname').click()
    j = page.evaluate(f"(()=>{{const p={P};let best=0;p.chops.forEach((c,i)=>{{if(i<17&&c[1]-c[0]>p.chops[best][1]-p.chops[best][0])best=i}});return best}})()")
    key = "awsedftgyhujkolp;"[j]
    page.evaluate(f"{P}._sk=[]")
    page.evaluate(f"(()=>{{const p={P},a=p._c.in.context.createAnalyser();p._c.in.connect(a);window.__vca=a}})()")   # (what reaches its chain)
    page.keyboard.down(key)
    page.wait_for_function(f"({P}._sk||[]).some(e=>e.j==={j})")
    page.wait_for_timeout(40)
    assert page.evaluate("(()=>{const a=window.__vca,d=new Float32Array(a.fftSize);a.getFloatTimeDomainData(d);return Math.max(...d.map(Math.abs))})()") > 1e-3   # (it sounds)
    t_down = page.evaluate("CRATE.acNow()")
    page.wait_for_timeout(60)
    page.keyboard.up(key)
    e = page.evaluate(f"(()=>{{const e={P}._sk.find(e=>e.j==={j});return [e.t,e.end]}})()")
    natural = page.evaluate(f"(()=>{{const p={P},c=p.chops[{j}];return (c[1]-c[0])*p._vm.dur}})()")
    assert e[1] - e[0] < natural - 0.02 and e[1] - t_down < 0.2                          # (let go: it stopped, before its end)
    # MIDI: note on, note off
    page.evaluate(f"{P}._sk=[];CRATE.vcMidi(0x90,60+{j},100,44)")
    assert page.evaluate(f"{P}._sk.length") == 1
    page.wait_for_timeout(40)
    page.evaluate(f"CRATE.vcMidi(0x80,60+{j},0,44)")
    e = page.evaluate(f"(()=>{{const e={P}._sk[0];return [e.t,e.end,CRATE.acNow()]}})()")
    assert e[1] <= e[2] + 0.01
    # a chop again while it sounds: the first stops where the second starts; another chop rings on beside it
    k2 = (j + 1) % page.evaluate(f"{P}.chops.length")
    page.evaluate(f"{P}._sk=[];CRATE.vcKey({SID},{j});CRATE.vcKey({SID},{k2})")
    page.wait_for_timeout(30)
    page.evaluate(f"CRATE.vcKey({SID},{j})")
    v = page.evaluate(f"{P}._sk.map(e=>[e.j,e.t,e.end])")
    first, other, second = v
    assert abs(first[2] - second[1]) < 1e-6 and other[2] > second[1]
    # recorded: a key held over three steps writes a note three steps long
    if not page.evaluate("CRATE.VC_RECORD()"):
        pytest.skip("Record is shelved (VC_RECORD)")
    page.click(f'[data-mxrow="{sid}"] .vcrec')
    page.evaluate("CRATE.mxPlay(true)")
    page.wait_for_function(f"CRATE.MX.on&&({P}._sk||[]).some(e=>e.step!=null)", timeout=20000)
    before = page.evaluate(f"{P}.seq.slice()")
    page.keyboard.down(key)
    page.wait_for_timeout(int(3 * 0.125 * 1000))
    page.keyboard.up(key)
    page.click(f'[data-mxrow="{sid}"] .vcrec')
    after = page.evaluate(f"{P}.seq")
    changed = [s for s in range(16) if after[s] == j and before[s] != j]
    runs = page.evaluate(f"SLICETUNE.chopRuns({P}.seq,null).filter(r=>r[2]==={j}).map(r=>r[1])")
    assert changed and max(runs) >= 3, (before, after)
    page.evaluate("CRATE.mxPlay(false)")


def test_tune_is_on_by_default_and_its_card_is_in_the_pitch_tab(vpage):
    """Tune lives on the Pitch tab's Tune card (the Vocals track's own card: on/off, Strength, Glide), with the key it
    tunes to, Voice and Chop notes; none in the header. On to start: a hit with no wheel is sung on its note in the key
    (a bake per chop and note, tape-style until it is back). Strength 0: as sung. Glide: how fast the wheel's steps slide
    on the voice sounding. Off: as sung, the wheel by whole semitones."""
    page = vpage
    sid = _chopper(page)
    page.evaluate("CRATE.MX.on&&CRATE.mxPlay(false)")
    assert page.locator(f'[data-mxrow="{sid}"] .trh [data-vctune], [data-mxrow="{sid}"] .trh [data-mxtune]').count() == 0
    page.click(f'[data-mxrow="{sid}"] .tractions button:has-text("Pitch")')
    card = page.locator('.mdock [data-dev="tune"]')
    card.wait_for()
    txt = card.inner_text()
    assert "Strength" in txt and "Glide" in txt and "the mix's key" in txt and "Voice" in txt and "Chop notes" in txt
    t = card.locator(f'[data-mxtune="{sid}"]')
    assert t.get_attribute("aria-pressed") == "true" and page.evaluate(f"{P}.tune") is None
    j = page.evaluate(f"{P}.chops.findIndex((c,j)=>CRATE.vcSung({P},j)!=null)")
    on = page.evaluate(f"CRATE.vcNote({P},{j},null,0)")
    assert on["tgt"] is not None and round(on["tgt"]) % 12 in (0, 2, 4, 5, 7, 9, 11)
    page.evaluate(f"{P}._sk=[]")
    page.click(f'[data-vcplay="{sid}:{j}"]')
    page.wait_for_function(f"(()=>{{const p={P};return [...(p._vcb||new Map()).values()].some(v=>v._tc&&[...v._tc.values()].some(x=>x.buf))}})()", timeout=20000)   # (the bake came back)
    page.evaluate(f"{P}._sk=[]")
    page.click(f'[data-vcplay="{sid}:{j}"]')
    assert page.evaluate(f"{P}._sk.slice(-1)[0].tuned") is True
    # Glide: 0, the wheel's step at once; 300 ms, still on its way after 40 ms
    def bent(glide):
        page.evaluate(f"(()=>{{const p={P};p.tune=Object.assign(p.tune||{{amt:1}},{{spd:{glide}}});(p._sk||[]).forEach(e=>e.end=0);p._sk=[];CRATE.vcWheelSet({SID},0,false);CRATE.vcKey({SID},{j},{{timeStamp:performance.now()}},'g')}})()")
        page.wait_for_timeout(20)
        page.evaluate(f"CRATE.vcWheelSet({SID},5,true)")
        want = page.evaluate(f"100*CRATE.SLICETUNE_BEND({P}._sk.slice(-1)[0].base,5)") if False else page.evaluate(f"(()=>{{const e={P}._sk.slice(-1)[0];return 100*SLICETUNE.chopBend(e.base,5,SLICETUNE.keyOf('C'),true)}})()")
        page.wait_for_timeout(40)
        got = page.evaluate(f"{P}._sk.slice(-1)[0].srcs[0].detune.value")
        page.evaluate("CRATE.vcRelease('g')")
        return got, want
    got, want = bent(0)
    assert abs(got - want) < 2
    got, want = bent(300)
    assert 5 < got < want - 20
    page.evaluate(f"CRATE.vcWheelSet({SID},0,false)")
    # Strength 0: as sung
    page.evaluate(f"(()=>{{const p={P};p.tune.amt=0}})()")
    assert page.evaluate(f"CRATE.vcNote({P},{j},null,0)")["tgt"] is None
    page.evaluate(f"(()=>{{const p={P};p.tune.amt=1;p.tune.spd=0;CRATE.mxSave()}})()")
    # off on the card: as sung, the wheel by its semitones
    card = page.locator('.mdock [data-dev="tune"]')
    card.locator(f'[data-mxtune="{sid}"]').click()
    page.wait_for_function(f"{P}.tune&&{P}.tune.off===true")
    off = page.evaluate(f"CRATE.vcNote({P},{j},null,0)")
    assert off["tgt"] is None and off["shift"] == 0
    assert page.evaluate(f"CRATE.vcNote({P},{j},null,3)")["shift"] == 3


def test_three_loops_its_chops_and_a_generated_roll(vpage):
    """Three loops (the Loops number): one waveform of the three, tinted by loop, its chops, and a generated roll."""
    page = vpage
    sid = _chopper(page, loops=3)
    bits = page.evaluate(f"{P}._vm.bits")
    assert {b[0] for b in bits} == {0, 1, 2}
    assert page.locator(f'[data-vcwave="{sid}"] .vcbit').count() == len(bits)
    page.click(f'[data-skrand="{sid}"]')
    page.wait_for_timeout(300)
    if SHOTS:
        page.evaluate("CRATE.mxPlay&&CRATE.MX.on||CRATE.mxPlay(true)")
        page.wait_for_function(f"document.querySelector('[data-vcbox=\"{sid}\"] .vcsec.now')", timeout=10000)
        page.locator(f'[data-mxrow="{sid}"]').screenshot(path=os.path.join(SHOTS, "chopper-3-loops.png"))


def test_bounce_to_a_layer_keeps_what_the_chopper_plays(vpage):
    """⋯ → Bounce to a layer: the server renders the chopper from the same joined waveform (its chops, line, feel and
    key) and keeps it in the library and in Layers under Vocals; the play strip asks the server for the same render."""
    page = vpage
    sid = _chopper(page)
    page.evaluate(f"CRATE.mxPlay(false)")
    page.click(f'[data-mxrow="{sid}"] [data-trmore]')
    page.click(f'[data-mxslbounce="{sid}"]')
    page.wait_for_selector("#slbntoast", timeout=90000)
    assert "Vocals" in page.inner_text("#slbntoast")
    r = page.evaluate(f"CRATE.api('api/stems/skiploop',{{bpm:CRATE.MX.bpm,skip:Object.assign({{groove:null,from:'vocals',n:1,res:16,seq:{P}.seq,key:'C',loops:{P}.loops.map(l=>({{track:l.track,bar0:l.bar0,n:1,k:l.k||1,semis:0}}))}},CRATE.skVarOut({P}))}})")
    assert r["url"].endswith(".wav")


def test_generate_starts_its_runs_where_the_chops_were_sung(vpage):
    """A run of Generate starts on a chop at the step where that chop was sung in its own bar (its onset) far more
    often than chance would put it there."""
    page = vpage
    sid = _chopper(page)
    from conftest import set_dens
    set_dens(page, sid, 1)
    page.wait_for_function(f"{P}.density===1")
    own = page.evaluate(f"{P}.chops.map((c,j)=>CRATE.vcOwnStep({P},j))")
    n = len(own)
    starts = on = 0
    for _ in range(40):
        page.click(f'[data-skrand="{sid}"]')
        s = page.evaluate(f"{P}.seq")
        for k, j in enumerate(s):
            if j >= 0 and (k == 0 or s[k - 1] != j):
                starts += 1
                on += own[j] == k
    assert starts and on / starts >= 2.0 / len(s), (on, starts, n)                     # (twice what chance gives)


def test_its_loops_take_their_whole_songs_and_bars_sets_them(vpage):
    """A chopper's loops start as their songs' whole vocals (Bars: All, a drag number beside Loops; each chip says
    "whole song") and the waveform and its chops cover all of it, its proposed chops spread over it; Bars at 2: each
    loop two bars, its chops found again."""
    page = vpage
    sid = _chopper(page)
    assert page.evaluate(f"{P}.loops.map(l=>[l.n,l.bar0])") == [[999, 0], [999, 0]]
    from conftest import sknum_val, set_sknum
    assert sknum_val(page, "vcbars", sid) == "999" and page.locator(f'[data-vcbars="{sid}"] output').inner_text() == "All"
    assert "whole song" in page.locator(f'[data-skmenu="{sid}:0"]').inner_text()
    bits = page.evaluate(f"{P}._vm.bits")
    assert max(b[4] for b in bits if b[0] == 0) > 40                                      # (its song's last bars are in it: 48 s a song here)
    ch = page.evaluate(f"{P}.chops")
    assert len(ch) == 5 and ch[0][0] < 0.2 and ch[-1][0] > 0.8                           # (the best five, over all of it: one a fifth)
    set_sknum(page, "vcbars", sid, 2)
    page.wait_for_function(f"{P}.loops.every(l=>l.n===2)&&!!{P}._vm&&JSON.parse({P}._vm.key).loops.every(l=>l.n===2)&&!{P}._vload", timeout=60000)
    assert max(b[4] for b in page.evaluate(f"{P}._vm.bits")) <= 2 * 2.0 + 0.05


def test_a_loops_bars_are_picked_on_its_song_and_only_its_chops_are_found_again(vpage):
    """A loop's ▾ opens its song's vocal as a stem track's waveform shows its song (the same picture and drags); the
    lit bars dragged later: that loop is dealt from there, its chops found again, the other loop's chops kept where
    their sound is. ▶ and ◀ step to the song's next and previous sung part."""
    page = vpage
    sid = _chopper(page)
    page.evaluate("CRATE.MX.on&&CRATE.mxPlay(false)")
    from conftest import set_sknum
    set_sknum(page, "vcbars", sid, 4)
    page.wait_for_function(f"{P}.loops.every(l=>l.n===4)&&!!{P}._vm&&JSON.parse({P}._vm.key).loops.every(l=>l.n===4)&&!{P}._vload", timeout=60000)
    page.wait_for_function(READY, timeout=60000)
    page.click(f'[data-vcpick="{sid}:0"]')
    wave = page.locator(f'.vcpick .trwave[data-mxwave="{sid}~0"]')
    page.wait_for_function(f"document.querySelector('.vcpick .trwave[data-mxwave=\"{sid}~0\"]').classList.contains('has-picture')", timeout=20000)
    if SHOTS:
        page.locator(f'[data-vcbox="{sid}"]').screenshot(path=os.path.join(SHOTS, "bar-picker.png"))
    # the other loop's chops, where their sound is in its song (its bit's place)
    def other(page):
        return page.evaluate(f"""(()=>{{const p={P},m=p._vm;return p.chops.map(c=>{{const t=c[0]*m.dur,b=m.bits.find(b=>t>=b[5]-1e-6&&t<=b[6]+1e-6);return b&&b[0]===1?Math.round((b[3]+t-b[5])*100)/100:null}}).filter(x=>x!=null)}})()""")
    keep = other(page)
    bar0 = page.evaluate(f"{P}.loops[0].bar0")
    b = wave.bounding_box()
    x0 = page.evaluate(f"""(()=>{{const box=document.querySelector('[data-mxwave="{sid}~0"]'),l={P}.loops[0],v=l._v,r=box.getBoundingClientRect();return r.left+r.width*0.5}})()""")
    page.keyboard.press("Escape")
    wave.focus()
    page.keyboard.press("ArrowLeft" if bar0 > 0 else "ArrowRight")                     # (the waveform's own keys: a bar earlier)
    page.wait_for_function(f"{P}.loops[0].bar0!=={bar0}&&!!{P}._vm&&JSON.parse({P}._vm.key).loops[0].bar0==={P}.loops[0].bar0&&!{P}._vload", timeout=60000)
    page.wait_for_function(READY, timeout=60000)
    assert other(page) == keep                                                           # (loop 2's chops kept, where they were in its song)
    # ◀ ▶: the song's previous and next sung parts
    b1 = page.evaluate(f"{P}.loops[0].bar0")
    page.click(f'[data-vcsect="{sid}:0:-1"]')
    page.wait_for_function(f"{P}.loops[0].bar0<{b1}", timeout=10000)
    b2 = page.evaluate(f"{P}.loops[0].bar0")
    page.click(f'[data-vcsect="{sid}:0:1"]')
    page.wait_for_function(f"{P}.loops[0].bar0>{b2}", timeout=10000)


def test_its_chops_sing_notes_spread_across_the_key_set_by_dragging_their_key_or_as_sung(vpage):
    """Chop notes spread across the key (the Pitch tab's default): the chops sing at least five different notes, all in C
    major; a chop's own pitch line dragged up 3: it sings the key's note nearest 3 above (+3 shown, on), double-click
    back to 0; "as sung" puts every chop back on its own sung note in the key."""
    page = vpage
    sid = _chopper(page, bars=4)
    _many(page, sid, 9)
    n = page.evaluate(f"{P}.chops.length")
    assert n >= 9
    tg = page.evaluate(f"{P}.chops.map((c,j)=>CRATE.vcNote({P},j,null,0).tgt)")
    sung = page.evaluate(f"{P}.chops.map((c,j)=>CRATE.vcSung({P},j))")
    assert len({round(x) for x in tg if x is not None}) >= 5 and all(round(x) % 12 in (0, 2, 4, 5, 7, 9, 11) for x in tg if x is not None)
    assert all(tg[j] != tg[j + 1] for j in range(min(n, 7) - 1))                          # (neighbouring keys differ)
    # a chop's own pitch: the line across its section dragged up 3 semitones; its note: the key's note nearest 3 above
    page.hover(f'[data-vcsec="{sid}:0"]')
    ln = page.locator(f'[data-vcoff="{sid}:0"]')
    b = ln.bounding_box()
    page.mouse.move(b["x"] + b["width"] / 2, b["y"] + b["height"] / 2)
    page.mouse.down()
    page.mouse.move(b["x"] + b["width"] / 2, b["y"] + b["height"] / 2 - 19, steps=5)   # (6 px a semitone)
    page.mouse.up()
    page.wait_for_function(f"Array.isArray({P}.coff)&&{P}.coff[0]===3")
    assert ln.inner_text() == "+3" and "on" in ln.get_attribute("class")
    up = page.evaluate(f"CRATE.vcNote({P},0,null,0).tgt")
    assert up == page.evaluate(f"SLICETUNE.chopSnap({tg[0]}+3,SLICETUNE.keyOf('C'))") and up % 12 in (0, 2, 4, 5, 7, 9, 11)
    ln.dblclick()
    page.wait_for_function(f"!{P}.coff")
    # as sung
    page.click(f'[data-mxrow="{sid}"] .tractions button:has-text("Pitch")')
    page.wait_for_selector(f'.mdock select[data-mdcmode="{sid}"]')
    assert page.locator(f'.mdock select[data-mdcmode="{sid}"]').input_value() == "spread"
    page.select_option(f'.mdock select[data-mdcmode="{sid}"]', "sung")
    page.wait_for_function(f"{P}.cmode==='sung'")
    tg2 = page.evaluate(f"{P}.chops.map((c,j)=>CRATE.vcNote({P},j,null,0).tgt)")
    want = page.evaluate(f"{P}.chops.map((c,j)=>{{const s=CRATE.vcSung({P},j);return s==null?null:SLICETUNE.chopSnap(s,SLICETUNE.keyOf('C'))}})")
    assert tg2 == want


def test_a_chop_is_taken_out_from_its_row_and_the_keys_close_up(vpage):
    """A row's key clicked selects its chop; Backspace takes it out: its notes go, the chops after it move down a key
    (the map stays from C3 up), their notes with them; ⌘Z brings it back. Its ✕ does the same."""
    page = vpage
    sid = _chopper(page)
    page.evaluate("CRATE.MX.on&&CRATE.mxPlay(false)")
    n = page.evaluate(f"{P}.chops.length")
    page.evaluate(f"(()=>{{const p={P};p.seq=p.seq.map((j,s)=>s%4===0?1:s%4===1?2:-1);CRATE.mxSave()}})()")   # (chop 2 on 0, 4, 8, 12; chop 3 on 1, 5, 9, 13)
    page.evaluate("CRATE.mxSync()")
    page.wait_for_timeout(700)
    seq0 = page.evaluate(f"{P}.seq")
    page.click(f'[data-vcplay="{sid}:1"]')
    page.keyboard.press("Backspace")
    page.wait_for_function(f"{P}.chops.length==={n - 1}")
    seq1 = page.evaluate(f"{P}.seq")
    assert seq1 == [-1 if j == 1 else j - 1 if j > 1 else j for j in seq0] and seq1[1] == 1   # (chop 3's notes now on C#3's row)
    keys = page.evaluate(f"[...document.querySelectorAll('[data-sklane=\"{sid}\"] .vckey')].map(e=>e.textContent)")
    assert keys[:4] == ["C3", "C#3", "D3", "D#3"] and len(keys) == n - 1
    page.keyboard.press("Meta+z")
    page.wait_for_function(f"{P}.chops.length==={n}", timeout=10000)
    assert page.evaluate(f"{P}.seq") == seq0
    page.locator(f'[data-vcrow="{sid}:1"] .vcl').hover()
    page.click(f'[data-vcdel="{sid}:1"]')
    page.wait_for_function(f"{P}.chops.length==={n - 1}")


def test_the_roll_takes_a_piano_rolls_gestures(vpage):
    """Live's piano-roll gestures in the roll: a drag across empty steps selects (marquee); Backspace deletes; a drag
    moves a note in time and to another chop's row; its right edge drags its length (up to the next note); ⌘D duplicates the selection right
    after itself; ⌘Z undoes each; a click on an empty step puts a one-step note there (the new selection); a double-click
    on an empty step puts one there too."""
    page = vpage
    sid = _chopper(page, bars=4)
    _many(page, sid, 8)
    page.evaluate("CRATE.MX.on&&CRATE.mxPlay(false)")
    page.evaluate(f"(()=>{{const p={P};p.seq=[0,0,-1,-1,1,-1,-1,-1,2,2,2,-1,-1,-1,-1,-1];CRATE.mxSave()}})()")
    page.evaluate("CRATE.mxSync()")
    page.wait_for_timeout(700)
    cell = lambda j, k: page.locator(f'[data-skcell="{sid}:{j}:{k}"]')
    seq = lambda: page.evaluate(f"{P}.seq")
    # a click on a note selects all of it; a click on an empty step puts a note there, the selection now (⌘Z: gone)
    cell(2, 9).click()
    assert sorted(page.evaluate(f"[...(CRATE.MX.skSel&&CRATE.MX.skSel.steps||[])]")) == [8, 9, 10]
    cell(5, 14).click()
    page.wait_for_function(f"{P}.seq[14]===5")
    assert sorted(page.evaluate("[...CRATE.MX.skSel.steps]")) == [14]
    page.wait_for_timeout(700)
    page.keyboard.press("Meta+z")
    page.wait_for_function(f"{P}.seq[14]===-1", timeout=10000)
    page.wait_for_function(f"{READY}&&!!document.querySelector('[data-skcell=\"{sid}:0:5\"]')", timeout=30000)
    page.wait_for_timeout(600)
    # marquee: from an empty step across rows 0..1, steps 0..5
    a, b = cell(0, 5).bounding_box(), cell(1, 0).bounding_box()
    page.mouse.move(a["x"] + 3, a["y"] + 3)
    page.mouse.down()
    page.mouse.move(b["x"] + 3, b["y"] + 3, steps=8)
    page.mouse.up()
    assert sorted(page.evaluate("[...CRATE.MX.skSel.steps]")) == [0, 1, 4]
    page.keyboard.press("Backspace")
    page.wait_for_function(f"{P}.seq[0]===-1&&{P}.seq[4]===-1")
    page.keyboard.press("Meta+z")
    page.wait_for_function(f"{P}.seq[0]===0&&{P}.seq[4]===1", timeout=10000)
    page.wait_for_function(f"{READY}&&!!document.querySelector('[data-skcell=\"{sid}:2:8\"]')", timeout=30000)   # (⌘Z: the mix as it was, drawn again)
    page.wait_for_timeout(600)
    # move: the note at 8..10 dragged two steps later and up a row (chop 2)
    s0, s2 = cell(2, 8).bounding_box(), cell(1, 10).bounding_box()
    page.mouse.move(s0["x"] + s0["width"] / 2, s0["y"] + s0["height"] / 2)
    page.mouse.down()
    page.mouse.move(s2["x"] + s2["width"] / 2, s2["y"] + s2["height"] / 2, steps=8)
    page.mouse.up()
    page.wait_for_function(f"{P}.seq[10]===1&&{P}.seq[11]===1&&{P}.seq[12]===1&&{P}.seq[8]===-1")
    # resize: the note at 0..1 dragged from its right edge to step 4
    e = cell(0, 1).bounding_box()
    t = cell(0, 4).bounding_box()
    page.mouse.move(e["x"] + e["width"] - 2, e["y"] + e["height"] / 2)
    page.mouse.down()
    page.mouse.move(t["x"] + t["width"] / 2, t["y"] + t["height"] / 2, steps=6)
    page.mouse.up()
    page.wait_for_function(f"{P}.seq.slice(0,5).join()==='0,0,0,0,1'")                   # (a tail stops at the next note's start)
    # duplicate: ⌘D puts the selection right after itself
    cell(0, 2).click()
    page.keyboard.press("Meta+d")
    page.wait_for_function(f"{P}.seq.slice(4,8).join()==='0,0,0,0'")
    page.keyboard.press("Meta+z")
    page.wait_for_function(f"{P}.seq[5]!==0", timeout=10000)
    page.wait_for_function(f"!!document.querySelector('[data-skcell=\"{sid}:3:15\"]')", timeout=30000)
    # a double-click on an empty step: a note there
    cell(3, 15).dblclick()
    page.wait_for_function(f"{P}.seq[15]===3")


def test_a_chop_dragged_on_the_waveform_plays_from_where_it_is_now(vpage):
    """While a section is dragged (before it is let go) the chop already plays from its new place: the hits scheduled
    from then on start there; let go, it is kept (one undo step)."""
    page = vpage
    sid = _chopper(page, bars=4)
    page.evaluate(f"(()=>{{const p={P};p.seq=p.seq.map((j,s)=>s%2?-1:1);CRATE.mxSave()}})()")   # (chop 2 on every other step)
    page.evaluate("CRATE.mxSync()")
    page.wait_for_timeout(500)
    if not page.evaluate("CRATE.MX.on"):
        page.evaluate("CRATE.mxPlay(true)")
    c0 = page.evaluate(f"{P}.chops[1].slice()")
    sec = page.locator(f'[data-vcsec="{sid}:1"]')
    b = sec.bounding_box()
    page.mouse.move(b["x"] + b["width"] / 2, b["y"] + b["height"] / 2)
    page.mouse.down()
    page.mouse.move(b["x"] + b["width"] / 2 + 25, b["y"] + b["height"] / 2, steps=5)
    page.wait_for_function(f"{P}.chops[1][0]>{c0[0]}+1e-4", timeout=3000)                # (live, not yet let go)
    now = page.evaluate(f"{P}.chops[1].slice()")
    page.evaluate(f"{P}._vlog=[]")
    page.wait_for_function(f"({P}._vlog||[]).some(e=>e.j===1)", timeout=5000)
    span = page.evaluate(f"{P}._vlog.find(e=>e.j===1).span")
    assert abs(span[0] - now[0]) < 1e-6
    page.mouse.up()
    page.wait_for_function(f"Math.abs({P}.chops.find(c=>Math.abs(c[1]-c[0]-({c0[1]}-{c0[0]}))<1e-3&&c[0]>{c0[0]})[0]-{now[0]})<0.01", timeout=5000)
    page.evaluate("CRATE.mxPlay(false)")



def test_the_computer_keyboard_is_lives_with_octaves_and_velocity(vpage):
    """Live's computer MIDI keyboard: A plays chop 1 (C3); X moves it up an octave (A: chop 13, C4), Z back; C and V
    velocity by 20 (100 to start); the header reads the range and velocity; a key let go stops its chop."""
    page = vpage
    sid = _chopper(page, bars=4)
    _many(page, sid, 16)
    page.evaluate("CRATE.MX.on&&CRATE.mxPlay(false)")
    page.locator(f'[data-mxrow="{sid}"] .trname').click()
    ro = page.locator(f'[data-mxrow="{sid}"] [data-vckeys]')
    assert ro.inner_text() == "Keys C3–E4 · vel 100"
    page.evaluate(f"{P}._sk=[]")
    page.keyboard.down("a")
    page.wait_for_function(f"({P}._sk||[]).some(e=>e.j===0)")
    page.keyboard.up("a")
    assert page.evaluate(f"{P}._sk[0].end") <= page.evaluate("CRATE.acNow()") + 0.02          # (let go: stopped)
    page.keyboard.press("x")
    assert ro.inner_text() == "Keys C4–E5 · vel 100"
    assert page.inner_text(f'[data-vcplay="{sid}:12"] kbd') == "A"
    if page.evaluate(f"{P}.chops.length") >= 13:
        page.evaluate(f"{P}._sk=[]")
        page.keyboard.press("a")
        page.wait_for_function(f"({P}._sk||[]).some(e=>e.j===12)")
    page.keyboard.press("z")
    page.keyboard.press("v")
    page.keyboard.press("c")
    page.keyboard.press("c")
    assert ro.inner_text() == "Keys C3–E4 · vel 80"


def test_a_marquee_selection_stays_lit_while_it_plays(vpage):
    """Notes selected with a marquee stay selected and lit (and their steps a band down the roll) while the mix plays,
    until Esc."""
    page = vpage
    sid = _chopper(page, bars=4)
    _many(page, sid, 8)
    page.evaluate(f"(()=>{{const p={P};p.seq=[0,-1,1,-1,2,-1,-1,-1,3,-1,-1,-1,-1,-1,-1,-1];CRATE.mxSave()}})()")
    page.evaluate("CRATE.mxSync()")
    page.wait_for_timeout(700)
    if not page.evaluate("CRATE.MX.on"):
        page.evaluate("CRATE.mxPlay(true)")
    cell = lambda j, k: page.locator(f'[data-skcell="{sid}:{j}:{k}"]')
    a, b = cell(0, 1).bounding_box(), cell(2, 5).bounding_box()
    page.mouse.move(a["x"] + a["width"] - 2, a["y"] + 3)
    page.mouse.down()
    page.mouse.move(b["x"] + b["width"] - 3, b["y"] + b["height"] - 3, steps=8)
    assert page.locator(f'[data-sklane="{sid}"] .skband').count() == 1                       # (the rectangle, while dragging)
    page.mouse.up()
    assert page.locator(f'[data-sklane="{sid}"] .skband').count() == 0
    page.wait_for_timeout(2000)
    assert sorted(page.evaluate("[...CRATE.MX.skSel.steps]")) == [2, 4]
    assert page.locator(f'[data-sklane="{sid}"] .mxskc.on.sel').count() == 2 and page.locator(f'[data-vcrow="{sid}:5"] .mxskc.tsel').count() == 2
    page.keyboard.press("Escape")
    assert page.locator(f'[data-sklane="{sid}"] .mxskc.sel').count() == 0
    page.evaluate("CRATE.mxPlay(false)")


def test_cmd_a_selects_every_step_wherever_focus_is(vpage):
    """⌘A selects every lit step of the selected chopper even when the roll does not have the focus, and the page's
    text is not selected."""
    page = vpage
    sid = _chopper(page)
    page.evaluate("CRATE.MX.on&&CRATE.mxPlay(false)")
    j, k = page.evaluate(f"(()=>{{const s={P}.seq,k=s.findIndex(x=>x>=0);return [s[k],k]}})()")
    page.locator(f'[data-skcell="{sid}:{j}:{k}"]').click()
    page.evaluate("document.activeElement&&document.activeElement.blur()")
    page.keyboard.press("Meta+a")
    lit = page.evaluate(f"{P}.seq.filter(x=>x>=0).length")
    assert page.locator(f'[data-sklane="{sid}"] .mxskc.on.sel').count() == lit
    assert page.evaluate("String(window.getSelection())") == ""


def test_clear_chops_then_a_click_on_the_waveform_adds_a_new_chop_long(vpage):
    """⋯ Clear chops: no chops, no notes, the roll says to click the waveform; ⌘Z brings them back. ⌘A over the waveform
    then Backspace clears them too. A click where no chop is: a chop from there (on an onset within 30 ms), New chop
    long (1/8 at the mix's tempo), selected, on C3; New chop 1/4: the next click's chop is a quarter, on C#3. Find
    chops brings the proposed chops back."""
    page = vpage
    sid = _chopper(page)
    page.evaluate("CRATE.MX.on&&CRATE.mxPlay(false)")
    n = page.evaluate(f"{P}.chops.length")
    page.click(f'[data-mxrow="{sid}"] [data-trmore]')
    page.click(f'[data-mxvcclear="{sid}"]')
    page.wait_for_function(f"!({P}.chops||[]).length&&{P}.seq.every(j=>j<0)&&{P}.handChops===true")
    assert "click the waveform to add a chop" in page.locator(f'[data-sklane="{sid}"]').inner_text()
    page.keyboard.press("Meta+z")
    page.wait_for_function(f"({P}.chops||[]).length==={n}&&{P}.seq.some(j=>j>=0)", timeout=10000)
    page.wait_for_timeout(300)
    b = page.evaluate(f"document.querySelector('[data-vcwave=\"{sid}\"]').getBoundingClientRect().toJSON()")
    page.mouse.move(b["x"] + b["width"] * 0.5, b["y"] + b["height"] / 2)
    page.keyboard.press("Meta+a")
    assert page.evaluate(f"document.querySelectorAll('[data-vcsec^=\"{sid}:\"].sel').length") == n
    page.keyboard.press("Backspace")
    page.wait_for_function(f"!({P}.chops||[]).length")
    _shot(page, f'[data-mxrow="{sid}"]', "cleared.png")
    # a click: a 1/8 chop there (0.25 s at 120), on an onset within 30 ms, selected, on C3
    dur = page.evaluate(f"{P}._vm.dur")
    page.mouse.click(b["x"] + b["width"] * 0.3, b["y"] + b["height"] / 2)
    page.wait_for_function(f"({P}.chops||[]).length===1")
    c = page.evaluate(f"{P}.chops[0]")
    assert abs(c[0] * dur - 0.3 * dur) <= 0.031 + dur / b["width"] and abs((c[1] - c[0]) * dur - 0.25) < 0.005, (c, dur)   # (a pixel of the whole vocal)
    assert page.evaluate("CRATE.MX.vcSel.j") == 0
    assert page.evaluate(f"document.querySelector('[data-vcrow=\"{sid}:0\"] .vckey').textContent") == "C3"
    # New chop 1/4: the next click's chop is half a second, on the next key (C#3) though it comes before the first
    from conftest import set_sknum
    set_sknum(page, "vcnew", sid, "1/4")
    page.wait_for_function(f"{P}.vnew==='1/4'")
    page.mouse.click(b["x"] + b["width"] * 0.05, b["y"] + b["height"] / 2)
    page.wait_for_function(f"({P}.chops||[]).length===2")
    c2 = page.evaluate(f"{P}.chops")
    assert c2[0] == c and abs((c2[1][1] - c2[1][0]) * dur - min(0.5, c[0] * dur - c2[1][0] * dur)) < 0.005, (c2, dur)
    assert page.evaluate("CRATE.MX.vcSel.j") == 1
    _shot(page, f'[data-mxrow="{sid}"]', "click-chops.png")
    # Find chops: the proposals again
    page.click(f'[data-mxrow="{sid}"] [data-trmore]')
    page.click(f'[data-mxvcfind="{sid}"]')
    page.wait_for_function(f"({P}.chops||[]).length==={n}&&!{P}.handChops&&{P}.seq.some(j=>j>=0)")


def test_every_pitch_control_retunes_a_held_voice_at_once(vpage):
    """THE RULE (pitch moves live): a chop held, its own line dragged up, its song's pitch number moved, Transpose
    moved: each time the voice sounding now changes its detune, before any new hit (the same voice, no other)."""
    page = vpage
    sid = _chopper(page)
    page.evaluate("CRATE.MX.on&&CRATE.mxPlay(false)")
    page.evaluate(f"(()=>{{const p={P},c=p.chops[0];p.chops[0]=[c[0],Math.min(1,c[0]+4/p._vm.dur)];p._vcb=new Map();p._vsn=new Map()}})()")   # (a long chop, 4 s: it sounds through the moves)
    read = _held_voice(page, sid, 0)
    page.wait_for_timeout(150)
    voice = f"(()=>{{const v={P}._sk;return v.length===1?v[0].t:null}})()"
    t0 = page.evaluate(voice)
    d0 = page.evaluate(read)[0]
    # its own line, dragged up 3 (6 px a semitone)
    page.hover(f'[data-vcsec="{sid}:0"]')
    b = page.locator(f'[data-vcoff="{sid}:0"]').bounding_box()
    page.mouse.move(b["x"] + b["width"] / 2, b["y"] + b["height"] / 2)
    page.mouse.down()
    page.mouse.move(b["x"] + b["width"] / 2, b["y"] + b["height"] / 2 - 19, steps=5)
    page.wait_for_function(f"Math.abs({read}[0]-({d0}))>=150", timeout=2000)
    page.mouse.up()
    assert page.evaluate(voice) == t0
    d1 = page.evaluate(read)[0]
    # its song's pitch number (its loop's chip) up 2
    from conftest import set_sknum
    lp = page.evaluate(f"CRATE.vcDebug({SID}).chops[0].loop")
    set_sknum(page, "vcsemi", f"{sid}:{lp}", 2)
    page.wait_for_function(f"Math.abs({read}[0]-({d1}))>=100", timeout=2000)
    assert page.evaluate(voice) == t0
    d2 = page.evaluate(read)[0]
    # Transpose down 5
    page.evaluate(f"CRATE.TR.P.vctrans.put({P},{SID},-5)")
    page.wait_for_function(f"Math.abs({read}[0]-({d2}))>=300", timeout=2000)
    assert page.evaluate(voice) == t0
    dbg = page.evaluate(f"CRATE.vcDebug({SID})")
    assert dbg["trans"] == -5 and dbg["chops"][0]["coff"] == 3 and dbg["chops"][0]["semis"] == 2 and dbg["last"]["j"] == 0
    page.evaluate("CRATE.vcRelease('test')")


def test_a_chop_the_tracker_heard_an_octave_up_for_a_while_is_baked_without_a_jump(vpage):
    """The page's own path (its chop's contour folded to its song's octave, the Worker's bake on its note): a chop
    whose contour the tracker read an octave up over most of it, and five others, each baked on its note: the baked
    voice's pitch never jumps 9 semitones from one frame to the next and sits on its note."""
    from scipy.signal import resample_poly
    from digitalcrate import retune
    page = vpage
    sid = _chopper(page)
    page.evaluate("CRATE.MX.on&&CRATE.mxPlay(false)")
    page.evaluate(f"""(()=>{{const p={P},m=p._vm,c=p.chops[1],a=Math.floor(c[0]*m.dur/m.hop),b=Math.ceil(c[1]*m.dur/m.hop),v=[];
      for(let i=a;i<b;i++)if(m.f0[i]>0)v.push(i);v.slice(Math.floor(v.length*0.2),Math.floor(v.length*0.8)).forEach(i=>m.f0[i]*=2);p._vsn=new Map();p._vcb=new Map()}})()""")
    n = min(6, page.evaluate(f"{P}.chops.length"))
    checked = 0
    for j in range(n):
        tgt = page.evaluate(f"CRATE.vcNote({P},{j},null,0).tgt")
        if tgt is None:
            continue
        page.wait_for_function(f"!!CRATE.vcBake({P},{j},{tgt},'move')", timeout=20000, polling=100)
        y, sr = page.evaluate(f"(()=>{{const b=CRATE.vcBake({P},{j},{tgt},'move');return [Array.from(b.getChannelData(0)),b.sampleRate]}})()")
        y = np.asarray(y, np.float32)
        if sr == 44100:
            y = resample_poly(y, 1, 2).astype(np.float32)
        hop, f0 = retune.fast_track(y)
        mid = 69 + 12 * np.log2(np.asarray(f0)[np.asarray(f0) > 0] / 440)
        assert len(mid) >= 5, j
        assert np.max(np.abs(np.diff(mid))) < 9, (j, tgt, np.round(mid, 1).tolist())
        assert abs(float(np.median(mid)) - tgt) < 1, (j, tgt, float(np.median(mid)))
        checked += 1
    assert checked >= 4


def test_a_key_held_lights_its_row_on_the_rolls_left_until_let_go(vpage):
    """A computer key held (A: chop 1, on C3): its row's key on the roll's left is lit at once, and stays lit past its
    chop's end while held; let go, it goes dark. A click on a row's key lights it while its chop plays."""
    page = vpage
    sid = _chopper(page)
    page.evaluate("CRATE.MX.on&&CRATE.mxPlay(false)")
    lab = f'[data-vcrow="{sid}:0"] .vcl'
    page.locator(f'[data-sklane="{sid}"]').focus()
    page.keyboard.down("a")
    page.wait_for_function(f"document.querySelector('{lab}').classList.contains('lit')", timeout=1000)
    assert page.locator(lab).inner_text().startswith("A") and "C3" in page.locator(lab).inner_text()
    page.wait_for_timeout(int(page.evaluate(f"({P}.chops[0][1]-{P}.chops[0][0])*{P}._vm.dur*1000")) + 300)
    assert "lit" in page.locator(lab).get_attribute("class")                              # (held past its chop's end)
    page.keyboard.up("a")
    page.wait_for_function(f"!document.querySelector('{lab}').classList.contains('lit')", timeout=1000)
    page.click(f'[data-vcplay="{sid}:2"]')
    page.wait_for_function(f"document.querySelector('[data-vcrow=\"{sid}:2\"] .vcl').classList.contains('lit')", timeout=1000)
    page.wait_for_function(f"!document.querySelector('[data-vcrow=\"{sid}:2\"] .vcl').classList.contains('lit')", timeout=5000)


def test_an_edit_to_the_chops_keeps_every_note_on_its_chop(vpage):
    """Only Generate, a new deal and Find chops write a new sequence: six notes in the roll, a chop added by a click,
    by a double-click, a chop's edge dragged: the same six notes on the same chops, the new chops with none."""
    page = vpage
    sid = _chopper(page)
    page.evaluate("CRATE.MX.on&&CRATE.mxPlay(false)")
    page.evaluate(f"(()=>{{const p={P};p.seq=p.seq.map((j,s)=>[0,2,5,7,9,12].includes(s)?[0,1,2,3,1,0][[0,2,5,7,9,12].indexOf(s)]:-1);CRATE.mxSave();CRATE.mxRoll&&0}})()")
    page.evaluate("CRATE.mxSync()")
    page.wait_for_timeout(500)
    notes = lambda: page.evaluate(f"(()=>{{const p={P};return p.seq.map((j,s)=>j>=0?[s,p.chops[j][0],p.chops[j][1]]:null).filter(Boolean)}})()")
    before = notes()
    assert len(before) == 6
    C = page.evaluate(f"{P}.chops")
    b = page.evaluate(f"document.querySelector('[data-vcwave=\"{sid}\"]').getBoundingClientRect().toJSON()")
    gaps = [(C[i][1] + C[i + 1][0]) / 2 for i in range(len(C) - 1) if C[i + 1][0] - C[i][1] > 0.004]
    n = len(C)
    page.mouse.click(b["x"] + b["width"] * gaps[0], b["y"] + 4)
    page.wait_for_function(f"{P}.chops.length==={n + 1}")
    assert sorted(map(tuple, notes())) == sorted(map(tuple, before))
    page.mouse.dblclick(b["x"] + b["width"] * gaps[-1], b["y"] + 4)
    page.wait_for_function(f"{P}.chops.length==={n + 2}")
    page.wait_for_timeout(300)
    assert sorted(map(tuple, notes())) == sorted(map(tuple, before))
    seq = page.evaluate(f"{P}.seq")
    assert n not in seq and n + 1 not in seq                                             # (the new chops: no notes)
    sec = page.locator(f'[data-vcsec="{sid}:3"] .vced.r')
    bb = sec.bounding_box()
    page.mouse.move(bb["x"] + bb["width"] / 2, bb["y"] + bb["height"] / 2)
    page.mouse.down()
    page.mouse.move(bb["x"] - 10, bb["y"] + bb["height"] / 2, steps=4)
    page.mouse.up()
    page.wait_for_timeout(300)
    j3 = page.evaluate(f"{P}.chops[3]")
    after = notes()
    assert [s for s, *_ in sorted(after)] == [s for s, *_ in sorted(before)]
    assert page.evaluate(f"{P}.seq") == seq and j3 != C[3]


def test_a_voice_stops_at_its_notes_end_or_its_chops_never_on_a_step(vpage):
    """The page: a chop 2.37 steps long under a 2-step note stops at the note's end; a 1.3-step chop under a 4-step
    note stops where its audio does (1.3 steps), its last 20 ms as loud as its source's there (only a 5 ms fade)."""
    page = vpage
    sid = _chopper(page)
    page.evaluate("CRATE.MX.on&&CRATE.mxPlay(false)")
    page.evaluate(f"(()=>{{const p={P};p.tune={{amt:1,spd:0,off:true}};p._vcb=new Map();p._vsn=new Map()}})()")   # (Tune off: read at its own speed)
    sl = page.evaluate("60/CRATE.MX.bpm/4")
    def voice(steps, notes):
        return page.evaluate(f"""(()=>{{const p={P},m=p._vm,c=p.chops[1],a=c[0]+0.01/m.dur;p.chops[1]=[a,a+{steps}*{sl}/m.dur];p._vcb=new Map();
          const t=CRATE.acNow()+0.05,e=CRATE.vcHit({SID},p,1,t,{notes}*{sl},{{}});if(e)(p._sk||(p._sk=[])).push(e);
          const b=CRATE.vcChopBuf(p,1),d=b.buf.getChannelData(0),sr=b.buf.sampleRate,n=Math.round(0.02*sr),A=Math.round((a*m.dur)*sr),
            src=m.buf.getChannelData(0),L=Math.round({steps}*{sl}*sr),rms=x=>10*Math.log10(x.reduce((s,v)=>s+v*v,0)/x.length+1e-20);
          return [e.end-e.t,rms(d.subarray(d.length-n)),rms(src.subarray(A+L-n,A+L))]}})()""")
    long_, _, _ = voice(2.37, 2)
    assert abs(long_ - 2 * sl) < 1e-6
    short, tail, src = voice(1.3, 4)
    assert abs(short - 1.3 * sl) < 0.002, (short, 1.3 * sl)
    assert src < -40 or tail > -40, (tail, src)
    assert tail > src - 3, (tail, src)


def _click_empty(page, sid, j, P_=P, avoid=()):
    """A click (no move) on an empty step of row j, as a hand does: -> the step it put a note on (it must)"""
    k = page.evaluate(f"(()=>{{const p={P_},a=p.seq,av={list(avoid)};for(let k=a.length-1;k>=0;k--)if(a[k]<0&&!av.includes(k)&&(k===0||a[k-1]!=={j})&&(k===a.length-1||a[k+1]!=={j}))return k;return -1}})()")
    assert k >= 0
    page.wait_for_selector(f'[data-skcell="{sid}:{j}:{k}"]')
    b = page.evaluate(f"document.querySelector('[data-skcell=\"{sid}:{j}:{k}\"]').getBoundingClientRect().toJSON()")
    page.mouse.click(b["x"] + b["width"] / 2, b["y"] + b["height"] / 2)
    page.wait_for_function(f"{P_}.seq[{k}]==={j}", timeout=3000)
    assert sorted(page.evaluate("[...CRATE.MX.skSel.steps]")) == [k]
    page.wait_for_timeout(650)   # (its own undo step)
    return k


def _states(page, sid, lane_P, row, waveform=True):
    """Each state a click on an empty step was swallowed in, then the click: it puts a note there every time."""
    cell = lambda j, k: f'[data-skcell="{sid}:{j}:{k}"]'
    box = lambda sel: page.evaluate(f"(()=>{{const r=document.querySelector({json.dumps(sel)}).getBoundingClientRect();return {{x:r.x,y:r.y,width:r.width,height:r.height}}}})()")
    done = []
    # stopped, nothing selected
    done.append(_click_empty(page, sid, row, lane_P, done))
    # with a selection (a note clicked)
    k = page.evaluate(f"{lane_P}.seq.findIndex(j=>j>=0)")
    page.click(cell(page.evaluate(f"{lane_P}.seq[{k}]"), k))
    done.append(_click_empty(page, sid, row, lane_P, done))
    # right after a marquee
    a, b = box(cell(0, 0)), box(cell(1, 3))
    page.mouse.move(a["x"] + 3, a["y"] + 3)
    page.mouse.down()
    page.mouse.move(b["x"] + 3, b["y"] + 3, steps=6)
    page.mouse.up()
    done.append(_click_empty(page, sid, row, lane_P, done))
    # after ⌘A
    page.keyboard.press("Meta+a")
    done.append(_click_empty(page, sid, row, lane_P, done))
    # after a key press, and unfocused (focus elsewhere)
    page.keyboard.press("a")
    page.evaluate("document.activeElement&&document.activeElement.blur()")
    done.append(_click_empty(page, sid, row, lane_P, done))
    # after a click on a waveform chop
    if waveform:
        v = box(f'[data-vcsec="{sid}:0"]')
        page.mouse.click(v["x"] + v["width"] / 2, v["y"] + v["height"] * 0.3)
        page.wait_for_function(f"CRATE.MX.vcSel&&CRATE.MX.vcSel.j===0")
        done.append(_click_empty(page, sid, row, lane_P, done))
    # while it plays
    page.evaluate("CRATE.MX.on||CRATE.mxPlay(true)")
    page.wait_for_function("CRATE.MX.on")
    page.wait_for_timeout(400)
    done.append(_click_empty(page, sid, row, lane_P, done))
    page.evaluate("CRATE.MX.on&&CRATE.mxPlay(false)")
    return done


def test_a_click_on_an_empty_step_puts_a_note_there_in_every_state(vpage):
    """A click on an empty step of the chopper's roll puts a one-step note of its row's chop there, the new selection,
    every time: stopped, with a selection, after a marquee, after ⌘A, after a key, unfocused, after a waveform chop's
    click, while it plays, and after its material is fetched again (as after a server restart)."""
    page = vpage
    sid = _chopper(page)
    page.evaluate("CRATE.MX.on&&CRATE.mxPlay(false)")
    page.evaluate(f"(()=>{{const p={P};p.seq=p.seq.map((j,s)=>s%4===0?0:-1);CRATE.mxSave()}})()")
    page.evaluate("CRATE.mxSync()")
    page.wait_for_timeout(700)
    assert len(_states(page, sid, P, 2)) == 7
    # the material fetched again (a server restarted mid-session): the roll still takes a click
    page.evaluate(f"(()=>{{const p={P};p._vm=null;CRATE.mxSync()}})()")
    page.wait_for_function(READY, timeout=60000)
    page.wait_for_timeout(500)
    _click_empty(page, sid, 3)


def test_a_click_on_an_empty_step_of_a_step_slicer_puts_a_step_there_in_every_state(vpage):
    from conftest import add_track
    page = vpage
    add_track(page, "skip")
    SK = "Object.keys(CRATE.MX.slots).find(k=>CRATE.MX.roles[k]==='skip'&&!CRATE.skIsVC(CRATE.MX.slots[k]))"
    PS = f"CRATE.MX.slots[{SK}]"
    page.wait_for_function(f"(()=>{{const p={PS};return p&&p.loops&&p.loops.length>=2&&p.loops.every(l=>l._buf)&&!p._loading}})()", timeout=60000)
    sid = page.evaluate(SK)
    page.evaluate("CRATE.MX.on&&CRATE.mxPlay(false)")
    page.evaluate(f"(()=>{{const p={PS};p.seq=p.seq.map((j,s)=>s%4===0?0:-1);CRATE.mxSave()}})()")
    page.evaluate("CRATE.mxSync()")
    page.wait_for_timeout(700)
    assert len(_states(page, sid, PS, 1, waveform=False)) == 6


def test_a_click_on_an_empty_step_of_the_cycle_shown_again_puts_the_note_in_the_cycle(vpage):
    """The roll longer than the cycle (the Pitch tab's line 2 bars): a click on an empty step of the cycle shown again
    puts the note on that step of the cycle."""
    page = vpage
    sid = _chopper(page)
    page.evaluate("CRATE.MX.on&&CRATE.mxPlay(false)")
    page.evaluate(f"(()=>{{const p={P};p.seq=p.seq.map((j,s)=>s%4===0?0:-1);CRATE.mdSetPlen({SID},2);CRATE.mxSave()}})()")
    page.evaluate("CRATE.mxSync()")
    page.wait_for_selector(f'[data-skrep="{sid}:2:18"]')
    page.click(f'[data-skrep="{sid}:2:18"]')
    page.wait_for_function(f"{P}.seq[2]===2")


def test_the_waveform_zooms_about_the_pointer_and_scrolls(vpage):
    """The joined vocal opens fitted; ⌘-scroll zooms it about the pointer (what is under the pointer stays there), its
    chops and read head with it; a sideways scroll and the strip under it move it; a click adds a chop where it lands
    in the zoomed view."""
    page = vpage
    sid = _chopper(page)
    page.evaluate("CRATE.MX.on&&CRATE.mxPlay(false)")
    w = page.evaluate(f"(()=>{{const r=document.querySelector('[data-vcwave=\"{sid}\"]').getBoundingClientRect();return {{x:r.x,y:r.y,width:r.width,height:r.height}}}})()")
    assert page.evaluate(f"!{P}._vz") and page.locator(f'[data-vcsb="{sid}"]').is_hidden()
    sec = lambda j: page.evaluate(f"(()=>{{const r=document.querySelector('[data-vcsec=\"{sid}:{j}\"]').getBoundingClientRect();return [r.left,r.width]}})()")
    l0, w0 = sec(3)
    page.mouse.move(l0, w["y"] + 10)
    page.keyboard.down("Meta")
    page.mouse.wheel(0, -200)
    page.keyboard.up("Meta")
    page.wait_for_function(f"!!{P}._vz&&{P}._vz.z>3")
    l1, w1 = sec(3)
    assert abs(l1 - l0) < 8 and w1 > 3 * w0                                              # (about the pointer; the chop wider)
    assert page.locator(f'[data-vcsb="{sid}"]').is_visible()
    s0 = page.evaluate(f"{P}._vz.s")
    page.mouse.wheel(300, 0)
    page.wait_for_function(f"{P}._vz.s>{s0}")
    _shot(page, f'[data-vcbox="{sid}"]', "zoomed.png")
    # a click in the zoomed view: a chop where it lands
    C = page.evaluate(f"{P}.chops")
    r = page.evaluate(f"(()=>{{const r=document.querySelector('[data-vcin=\"{sid}\"].vctop').getBoundingClientRect();return [r.left,r.width]}})()")
    v = page.evaluate(f"{P}._vz")
    frac = next(x for x in [v["s"] + (i + 0.5) / 40 / v["z"] for i in range(40)] if all(not (a - 0.01 <= x <= b + 0.01) for a, b in C))
    page.mouse.click(r[0] + r[1] * frac, w["y"] + 10)
    page.wait_for_function(f"{P}.chops.length==={len(C) + 1}")
    new = page.evaluate(f"{P}.chops.slice(-1)[0]")
    assert abs(new[0] - frac) * page.evaluate(f"{P}._vm.dur") <= 0.035



def test_the_roll_holds_notes_two_beginnings_retrigger_and_tails_drag(vpage):
    """Two adjacent steps drawn on one chop are two notes (two hits, a start edge each); a note's tail dragged from 1
    step to 3 is one note 3 steps long (one hit); dragged into the next note it stops at that note's start; a chopper
    saved without starts plays each run as one note."""
    page = vpage
    sid = _chopper(page, bars=4)
    page.evaluate("CRATE.MX.on&&CRATE.mxPlay(false)")
    page.evaluate(f"(()=>{{const p={P};p.seq=p.seq.map(()=>-1);delete p.nst;CRATE.mxSave()}})()")
    page.evaluate("CRATE.mxSync()")
    page.wait_for_timeout(600)
    box = lambda j, k: page.evaluate(f"(()=>{{const r=document.querySelector('[data-skcell=\"{sid}:{j}:{k}\"]').getBoundingClientRect();return {{x:r.x,y:r.y,width:r.width,height:r.height}}}})()")
    runs = f"CRATE.vcPassOf({P},0).runs.map(r=>[r[0],r[1],r[2]])"
    for k in (0, 1):
        b = box(0, k)
        page.mouse.click(b["x"] + b["width"] / 2, b["y"] + b["height"] / 2)
        page.wait_for_function(f"{P}.seq[{k}]===0")
        page.wait_for_timeout(650)
    assert page.evaluate(runs) == [[0, 1, 0], [1, 1, 0]]                                  # (two beginnings: it retriggers)
    assert page.evaluate(f"document.querySelectorAll('[data-skcell^=\"{sid}:0:\"].on.st').length") == 2
    # a tail dragged from 1 step to 3: one note (step 4 on its own first)
    b = box(0, 4)
    page.mouse.click(b["x"] + b["width"] / 2, b["y"] + b["height"] / 2)
    page.wait_for_function(f"{P}.seq[4]===0")
    page.wait_for_timeout(650)
    e, t = box(0, 4), box(0, 6)
    page.mouse.move(e["x"] + e["width"] - 2, e["y"] + e["height"] / 2)
    page.mouse.down()
    page.mouse.move(t["x"] + t["width"] / 2, t["y"] + t["height"] / 2, steps=6)
    page.mouse.up()
    page.wait_for_function(f"{P}.seq.slice(4,7).join()==='0,0,0'")
    assert [4, 3, 0] in page.evaluate(runs)
    # a tail dragged into the next note: it stops at that note's start
    b = box(0, 9)
    page.mouse.click(b["x"] + b["width"] / 2, b["y"] + b["height"] / 2)
    page.wait_for_function(f"{P}.seq[9]===0")
    page.wait_for_timeout(650)
    e, t = box(0, 6), box(0, 12)
    page.mouse.move(e["x"] + e["width"] - 2, e["y"] + e["height"] / 2)
    page.mouse.down()
    page.mouse.move(t["x"] + t["width"] / 2, t["y"] + t["height"] / 2, steps=8)
    page.mouse.up()
    page.wait_for_function(f"{P}.seq[8]===0")
    r = page.evaluate(runs)
    assert [4, 5, 0] in r and [9, 1, 0] in r, r
    # saved before starts: each run one note
    page.evaluate(f"(()=>{{const p={P};delete p.nst;p.seq=p.seq.map((j,s)=>s<3?1:-1);CRATE.mxSave()}})()")
    assert page.evaluate(runs) == [[0, 3, 1]]


def test_clean_vocal_is_a_checkable_menu_item_and_a_pending_clean_swaps_in_place(vpage):
    """⋯ → Clean vocal (lead only, no reverb): on to start (checked); off asks for the waveform with the songs as they
    are, on again with them clean. While the server says a song's clean vocals are still being made (clean_pending)
    the page asks again until they are, then swaps the audio in place: the same chops, still playing."""
    import json as _json
    page = vpage
    calls = []

    def pend(route):
        r = route.fetch()
        body = r.json()
        calls.append(body.get("dur"))
        if len(calls) == 1:
            body["clean_pending"] = True
        route.fulfill(response=r, body=_json.dumps(body))
    page.route("**/api/stems/vchop", pend)
    page.evaluate("CRATE.MX.vcPollMs=300")
    sid = _chopper(page)
    chops = page.evaluate(f"{P}.chops")
    page.wait_for_function(f"({P}._vcleaned||0)>=1", timeout=20000)
    assert page.evaluate(f"{P}.chops") == chops and page.evaluate("CRATE.MX.on") and len(calls) >= 2
    page.unroute("**/api/stems/vchop")
    page.click(f'[data-mxrow="{sid}"] [data-trmore]')
    it = page.locator(f'[data-mxvcclean="{sid}"]')
    assert it.get_attribute("aria-checked") == "true" and "Clean vocal" in it.inner_text()
    it.click()
    page.wait_for_function(f"{P}.clean===false&&!!{P}._vm&&JSON.parse({P}._vm.key).clean===false", timeout=60000)
    assert page.evaluate(f"{P}.chops") == chops
    assert page.evaluate(f"JSON.stringify(CRATE.skVarSig({P}))").find("clean") >= 0
    page.click(f'[data-mxrow="{sid}"] [data-trmore]')
    page.click(f'[data-mxvcclean="{sid}"]')
    page.wait_for_function(f"{P}.clean===undefined&&!!{P}._vm&&JSON.parse({P}._vm.key).clean===undefined", timeout=60000)


def test_the_tracks_die_deals_new_vocals_five_chops_and_a_generated_roll_one_undo(vpage):
    """The chopper's 🎲 (even chopped by hand before): new loops, the five best syllables spread over them (C3 to E3,
    each fifth's best), Generate run as its button does (a new seed, a roll), playing; ⌘Z: the chops and notes before."""
    page = vpage
    sid = _chopper(page)
    assert page.evaluate(f"{P}.chops.length") == 5 and page.evaluate(f"document.querySelector('[data-vcrow=\"{sid}:4\"] .vckey').textContent") == "E3"
    page.click(f'[data-mxrow="{sid}"] [data-trmore]')
    page.click(f'[data-mxvcclear="{sid}"]')
    page.wait_for_function(f"{P}.handChops===true&&!({P}.chops||[]).length")
    b = page.evaluate(f"document.querySelector('[data-vcwave=\"{sid}\"]').getBoundingClientRect().toJSON()")
    page.mouse.click(b["x"] + b["width"] * 0.4, b["y"] + 10)
    page.wait_for_function(f"({P}.chops||[]).length===1")
    page.wait_for_timeout(700)
    before = page.evaluate(f"[{P}.chops,{P}.seq,{P}.rseed,{P}._vm.key]")
    page.click(f'[data-mxroll="{sid}"]')
    page.wait_for_function(f"!!{P}._vm&&{P}._vm.key!=={json.dumps(before[3])}&&!{P}._vload&&({P}.chops||[]).length===5&&{P}.seq.some(j=>j>=0)", timeout=90000)
    assert page.evaluate(f"{P}.rseed") != before[2] and not page.evaluate(f"!!{P}.handChops") and page.evaluate("CRATE.MX.on")
    ch = page.evaluate(f"{P}.chops")
    assert ch[0][0] < 0.2 and ch[-1][0] > 0.6                                            # (spread over all of it)
    page.wait_for_timeout(700)
    page.keyboard.press("Meta+z")
    page.wait_for_function(f"JSON.stringify([{P}.chops,{P}.seq])==={json.dumps(json.dumps(before[:2], separators=(',', ':')))}", timeout=20000)


def test_a_chop_has_one_name_its_key(vpage):
    """No note name in the chopper but the chops' keys: section j's label is row j's key (C3, C♯3…); neither shows the
    note it sings (vcDebug does)."""
    page = vpage
    sid = _chopper(page)
    keys = page.evaluate(f"[...document.querySelectorAll('[data-sklane=\"{sid}\"] .vckey')].map(e=>e.textContent)")
    secs = page.evaluate(f"[...document.querySelectorAll('[data-vcwave=\"{sid}\"] .vcsec>b')].map(e=>e.textContent)")
    assert secs == keys == ["C3", "C#3", "D3", "D#3", "E3"]
    assert page.locator(f'[data-sklane="{sid}"] .vcn').count() == 0
    txt = page.evaluate(f"document.querySelector('[data-vcbox=\"{sid}\"]').innerText")
    names = set(re.findall(r"\b[A-G]#?\d\b", txt))
    assert names <= set(keys) | {"E4"}, names                                            # (E4: the keyboard's range, "Keys C3–E4")
    assert page.evaluate(f"CRATE.vcDebug({SID}).chops[0].key") == "C3"


def test_a_loops_own_die_keeps_its_chop_count_on_its_keys_and_the_roll(vpage):
    """Two songs with 3 and 4 chops; song 1's own 🎲: a new song in its place with 3 chops of its own on the same 3 keys,
    song 2's 4 chops where they were, the roll's notes as they were; one ⌘Z brings song 1 back."""
    page = vpage
    sid = _chopper(page)
    page.evaluate("CRATE.MX.on&&CRATE.mxPlay(false)")
    page.evaluate(f"""(()=>{{const p={P},m=p._vm,L=[];for(const b of m.bits){{const n=b[0]===0?3:4;
      for(let t=b[5];t+0.3<b[6]&&L.filter(x=>x.l===b[0]).length<n;t+=0.6)L.push({{l:b[0],c:[t/m.dur,(t+0.25)/m.dur]}})}}
      CRATE.vcCommit({SID},L.map(x=>({{c:x.c,from:-1}})),null);p.seq=CRATE.vcGen(p,3);CRATE.mxSave()}})()""")
    page.evaluate("CRATE.mxSync()")
    page.wait_for_function(f"{P}.chops.length===7")
    page.wait_for_timeout(700)
    lp = lambda: page.evaluate(f"CRATE.vcDebug({SID}).chops.map(c=>c.loop)")
    assert sorted(lp()) == [0, 0, 0, 1, 1, 1, 1]
    keys0 = [j for j, l in enumerate(lp()) if l == 0]
    seq0, ch0, song0 = page.evaluate(f"{P}.seq"), page.evaluate(f"{P}.chops"), page.evaluate(f"{P}.loops[0].track")
    page.click(f'[data-skdie="{sid}:0"]')
    page.wait_for_function(f"{P}.loops[0].track!=={song0}&&!!{P}._vm&&JSON.parse({P}._vm.key).loops[0].track==={P}.loops[0].track&&!{P}._vload&&{P}.chops.length===7", timeout=90000)
    page.wait_for_timeout(500)
    assert [j for j, l in enumerate(lp()) if l == 0] == keys0 and page.evaluate(f"{P}.seq") == seq0
    ch1 = page.evaluate(f"{P}.chops")
    assert all(ch1[j] != ch0[j] for j in keys0)
    page.keyboard.press("Meta+z")
    page.wait_for_function(f"{P}.loops[0].track==={song0}", timeout=20000)


def test_several_effects_and_a_chops_own_condition(vpage):
    """The card shows every effect as a row (Repeat, Reverse, Glide up, Glide down: a chance, 0 % off, its own Loop a of
    b, a glide's semitones). A chop selected (its key) aims the card at it: its condition holds for every hit of it,
    stays when deselected, goes with the chop when another is taken out; a step's own rows go over it; a saved
    single effect still plays."""
    page = vpage
    sid = _chopper(page, bars=4)
    page.evaluate("CRATE.MX.on&&CRATE.mxPlay(false)")
    page.evaluate(f"(()=>{{const p={P};p.seq=p.seq.map((j,s)=>s%4===0?1:s%4===2?2:-1);delete p.cond;delete p.ccond;delete p.nst;CRATE.mxSave()}})()")
    page.evaluate("CRATE.mxSync()")
    page.wait_for_timeout(600)
    page.click(f'[data-vcplay="{sid}:1"]')
    page.evaluate(f"CRATE.TR.select({SID},'vary')")
    page.wait_for_selector("#treditor .skvrail")
    assert page.eval_on_selector(f'#treditor [data-skvtgt="{sid}"]', "e=>e.selectedOptions[0].textContent") == "Chop C#3"
    assert [t.strip() for t in page.locator("#treditor .skfxrow > b").all_inner_texts()] == ["Repeat", "Reverse", "Glide up", "Glide down", "Pitch"]
    page.evaluate(f"CRATE.TR.set({SID},'skvc_reverse',100)")
    page.evaluate(f"CRATE.TR.set({SID},'skvc_glidedown',50)")
    page.evaluate(f"CRATE.TR.set({SID},'skvgd_glidedown',5)")
    cc = page.evaluate(f"{P}.ccond[1]")
    assert cc == {"fx": [{"fx": "reverse"}, {"fx": "glide", "fw": 0.5, "gd": -5}]} and not page.evaluate(f"{P}.cond"), cc
    assert page.evaluate(f"document.querySelector('[data-vcrow=\"{sid}:1\"] .vccm').textContent") == "◂↘"
    page.keyboard.press("Escape")
    page.evaluate("CRATE.MX.vcSel=null")
    flat = [f for ps in page.evaluate(f"[0,1,2,3,4,5,6,7].map(k=>CRATE.vcPassOf({P},k).runs.filter(r=>r[2]===1).map(r=>r[3]))") for f in ps]
    assert all(f and (f["fx"] == "reverse" or f["fx"] == "multi") for f in flat) and 0 < sum(f["fx"] == "multi" for f in flat) < len(flat)
    assert page.evaluate(f"{P}.ccond[1]") == cc
    page.evaluate(f"CRATE.skSetCond({SID},[0],{{fx:'repeat'}})")
    r0 = page.evaluate(f"CRATE.vcPassOf({P},0).runs.find(r=>r[0]===0)")
    assert r0[3] and (r0[3].get("fx") == "reverse" or any(x.get("fx") == "reverse" for x in r0[3].get("list", [])))   # (its own row added to its chop's)
    page.click(f'[data-vcdel="{sid}:0"]')
    page.wait_for_function(f"{P}.chops.length===4")
    assert page.evaluate(f"{P}.ccond[0]") == cc
    page.evaluate(f"(()=>{{const p={P};delete p.ccond;p.cond=p.seq.map((j,s)=>j>=0?{{fx:'reverse'}}:null);CRATE.mxSave()}})()")
    assert all(r[3] == {"fx": "reverse"} for r in page.evaluate(f"CRATE.vcPassOf({P},0).runs"))


def test_effects_on_their_own_loops_and_off_at_zero(vpage):
    """Reverse on loop 1 of 2 and Repeat on loop 2 of 4 on every step: reverse on passes 1, 3, 5…, the repeat on the
    second of every four; a row at 0 % never fires."""
    page = vpage
    sid = _chopper(page, bars=4)
    page.evaluate("CRATE.MX.on&&CRATE.mxPlay(false)")
    page.evaluate(f"(()=>{{const p={P};p.seq=p.seq.map((j,s)=>s%4===0?0:-1);delete p.cond;delete p.ccond;delete p.nst;CRATE.mxSave()}})()")
    page.evaluate(f"CRATE.TR.select({SID},'vary')")
    page.wait_for_selector("#treditor .skvrail")
    for k, a, b in (("reverse", 1, 2), ("repeat", 2, 4)):
        page.evaluate(f"CRATE.TR.set({SID},'skvc_{k}',100)")
        page.evaluate(f"CRATE.TR.set({SID},'skvb_{k}',{b})")
        page.evaluate(f"CRATE.TR.set({SID},'skva_{k}',{a})")
    runs = page.evaluate(f"[0,1,2,3,4,5,6,7].map(k=>CRATE.vcPassOf({P},k).runs.map(r=>[r[0],r[3]]))")
    for k, rr in enumerate(runs):
        rev = any(f and (f.get("fx") == "reverse" or any(x.get("fx") == "reverse" for x in f.get("list", []))) for s0, f in rr)
        rep = any(s0 % 4 == 1 for s0, f in rr)
        assert rev == (k % 2 == 0) and rep == (k % 4 == 1), (k, rr)
    page.evaluate(f"CRATE.TR.set({SID},'skvc_reverse',0)")
    page.evaluate(f"CRATE.TR.set({SID},'skvc_repeat',0)")
    assert not page.evaluate(f"{P}.cond") and page.locator('#treditor .skfxrow.off').count() == 5
    assert all(r[3] is None for k in range(8) for r in page.evaluate(f"CRATE.vcPassOf({P},{k}).runs"))

def test_no_dock_value_spills_out_of_its_card(vpage):
    """The Variations dock (Steps, Movement): every number's value fits its box and its card (Fill at "every 4
    loops" too), labels 12 px, values 14 px."""
    page = vpage
    sid = _chopper(page, bars=4)
    page.evaluate("CRATE.MX.on&&CRATE.mxPlay(false)")
    page.evaluate(f"CRATE.TR.select({SID},'vary')")
    page.wait_for_selector("#treditor .skvrail")
    page.evaluate(f"CRATE.TR.set({SID},'skfill',2)")
    page.wait_for_function("document.querySelector('#treditor').innerText.includes('every 4 loops')")
    bad = page.evaluate("""[...document.querySelectorAll('#treditor .trnum, #treditor .rvtype')].map(n=>{const card=n.closest('.trdev'),o=n.querySelector('output')||n,r=o.getBoundingClientRect(),c=card.getBoundingClientRect();
      return {t:n.innerText.replace(/\\n/g,' '),spill:o.scrollWidth>o.clientWidth+1||r.right>c.right+0.5||r.left<c.left-0.5,lab:n.querySelector('span')?getComputedStyle(n.querySelector('span')).fontSize:null,val:getComputedStyle(o).fontSize}}).filter(x=>x.spill)""")
    _shot(page, "#treditor", "variations-dock.png")
    page.evaluate(f"CRATE.TR.set({SID},'skvc_reverse',40);CRATE.TR.set({SID},'skvb_reverse',2)")
    _shot(page, "#treditor", "variations-dock-on.png")
    assert not bad, bad
    sizes = page.evaluate("[...document.querySelectorAll('#treditor .trnum')].map(n=>[n.querySelector('span')&&getComputedStyle(n.querySelector('span')).fontSize,getComputedStyle(n.querySelector('output')).fontSize])")
    assert all(v in ("14px", "12px") and (l in (None, "12px")) for l, v in sizes), sizes   # (an effect row's numbers: compact, 12 px)
    wide = page.evaluate("""[...document.querySelectorAll('#treditor .trnum')].map(n=>{const r=document.createRange();r.selectNodeContents(n);return [n.innerText.replace(/\\n/g,' '),n.getBoundingClientRect().width,r.getBoundingClientRect().width]}).filter(([t,w,c])=>n=0||w>c+16+10)""".replace("n=0||", ""))
    assert not [x for x in wide if x[0].strip() and len(x[0]) < 8], wide                    # (a short number never in a wide box)



def test_density_and_transients_are_the_headers_drag_numbers_live_as_they_move(vpage):
    """Density is a header drag number like Accent (a chopper has no Transients): dragged from 100 % down
    to 25 %, notes go a few at a time before the pointer is let go (four counts or more on the way), and back up they
    return; run is one chip of two numbers; no header number is wider than its content and 16 px."""
    page = vpage
    sid = _chopper(page, bars=4)
    page.evaluate("CRATE.MX.on&&CRATE.mxPlay(false)")
    from conftest import set_dens
    set_dens(page, sid, 1)
    page.wait_for_function(f"{P}.density===1")
    assert page.locator(f'[data-mxrow="{sid}"] [data-v="{sid}:tenv"]').count() == 0                  # (a chopper has no Transients)
    assert page.locator(f'[data-mxrow="{sid}"] .trh [data-v="{sid}:skrun0"]').count() == 1 and page.locator(f'[data-mxrow="{sid}"] .trh input[type=number]').count() == 0
    el = page.locator(f'[data-v="{sid}:vcdens"]')
    b = el.bounding_box()
    x, y = b["x"] + b["width"] / 2, b["y"] + b["height"] / 2
    page.mouse.move(x, y)
    page.mouse.down()
    counts = []
    for k in range(1, 25):
        page.mouse.move(x, y + k * 7)
        page.wait_for_timeout(40)
        counts.append(page.evaluate(f"{P}.seq.filter(j=>j>=0).length"))
    page.mouse.up()
    assert len(set(counts)) >= 4 and counts[-1] < counts[0], counts
    low = page.evaluate(f"{P}.seq.filter(j=>j>=0).length")
    set_dens(page, sid, 1)
    page.wait_for_function(f"{P}.seq.filter(j=>j>=0).length>{low}")
    wide = page.evaluate(f"""[...document.querySelectorAll('[data-mxrow="{sid}"] .trh .trnum, [data-mxrow="{sid}"] .trh .sknum')].map(n=>{{const r=document.createRange();r.selectNodeContents(n);return [n.innerText.replace(/\\n/g,' '),n.getBoundingClientRect().width,r.getBoundingClientRect().width]}}).filter(([t,w,c])=>w>c+16+10)""")
    _shot(page, f'[data-mxrow="{sid}"] .trh', "header.png")
    assert not wide, wide



def test_swap_chop_on_its_own_loops_and_an_old_rule_plays_as_before(vpage):
    """Swap chop 100 % on loop 2 of 2: another chop on even loops only. A rule saved before ("only in fills") plays as it
    did and shows on the row as an old rule whose ✕ takes it off."""
    page = vpage
    sid = _chopper(page, bars=4)
    page.evaluate("CRATE.MX.on&&CRATE.mxPlay(false)")
    page.evaluate(f"(()=>{{const p={P};p.seq=p.seq.map((j,s)=>s%4===0?0:-1);delete p.cond;delete p.ccond;delete p.nst;CRATE.mxSave()}})()")
    page.evaluate(f"CRATE.TR.select({SID},'vary')")
    page.wait_for_selector("#treditor .skvrail")
    page.evaluate(f"CRATE.TR.set({SID},'skvc_swap',100)")
    page.evaluate(f"CRATE.TR.set({SID},'skvb_swap',2)")
    page.evaluate(f"CRATE.TR.set({SID},'skva_swap',2)")
    for k in range(6):
        seq = page.evaluate(f"CRATE.vcPassOf({P},{k}).seq")
        hits = [j for s, j in enumerate(seq) if s % 4 == 0]
        assert all(j != 0 for j in hits) == (k % 2 == 1) and all(j >= 0 for j in hits), (k, hits)
    page.evaluate(f"(()=>{{const p={P};p.cond=p.seq.map(j=>j>=0?{{ab:'fill'}}:null);p.fill=2;CRATE.mxSave();CRATE.skDockPaint&&CRATE.skDockPaint({SID})}})()")
    page.wait_for_selector(f'#treditor [data-skvold="{sid}"]')
    assert "only in fills" in page.locator(f'#treditor [data-skvold="{sid}"]').inner_text()
    page.click(f'#treditor [data-skvold="{sid}"]')
    page.wait_for_function(f"!{P}.cond")



def test_an_effect_on_all_steps_is_the_tracks_own_and_stays_on(vpage):
    """Repeat 50 % with nothing selected is the track's own rule: its row is on as soon as its chance is over 0 (and off
    at 0, as it moves), it holds for every hit while it plays, through density moves and a new Generate, and still fires
    four seconds on; a chopper opens on its Variations."""
    page = vpage
    sid = _chopper(page, bars=4)
    assert page.evaluate("CRATE.TR.mode") == "vary" and page.locator("#treditor .skvrail").count() == 1   # (open on Variations)
    page.evaluate("CRATE.MX.on||CRATE.mxPlay(true)")
    row = f'#treditor .skfxrow[data-skfxk="repeat"]'
    assert "off" in page.get_attribute(row, "class")
    page.evaluate(f"CRATE.TR.set({SID},'skvc_repeat',50)")
    assert "off" not in page.get_attribute(row, "class")
    assert page.evaluate(f"{P}.acond") == {"fx": "repeat", "fw": 0.5} and not page.evaluate(f"{P}.cond")
    from conftest import set_dens
    set_dens(page, sid, 1)
    set_dens(page, sid, 0.5)                                                              # (rests for a repeat to land on)
    page.click(f'[data-skrand="{sid}"]')
    page.wait_for_timeout(4000)
    assert page.evaluate(f"CRATE.TR.P.skvc_repeat.get({P},{SID})") == 50
    fired = page.evaluate(f"[0,1,2,3,4,5].some(k=>CRATE.vcPassOf({P},k).runs.some(r=>r[3]&&(r[3].fx==='again'||(r[3].list||[]).some(x=>x.fx==='again'))))")
    assert fired
    page.evaluate(f"CRATE.TR.set({SID},'skvc_repeat',0)")
    assert "off" in page.get_attribute(row, "class") and not page.evaluate(f"{P}.acond")



def test_a_new_chopper_starts_from_its_built_in_settings_and_a_saved_default(vpage):
    """With nothing saved, a new chopper starts from its built-in settings (4 bars, 1/16, density 25 %, run 1–2, Accent 35 %,
    every hit's Repeat 40 %, Reverse 30 %, Glides 15 %, Pitch off, Change chops 35, Density drift 20 %, Fill every 4) and its roll is not
    empty; "Save as default for new Vocal Chopper tracks" makes the next one start like this one; Reset default goes back."""
    page = vpage
    page.evaluate(f"CRATE.vcStart({json.dumps(page.builtin)})")
    sid = _chopper(page)
    p = page.evaluate(f"(()=>{{const p={P};return {{vbars:p.vbars,res:p.res,density:p.density,run:p.run,accAmt:p.accAmt,vary:p.vary,drift:p.drift,fill:p.fill,fx:p.acond.fx.length,hits:p.seq.filter(j=>j>=0).length}}}})()")
    assert p == {"vbars": 4, "res": 16, "density": 0.25, "run": [1, 2], "accAmt": 35, "vary": 35, "drift": 20, "fill": 4, "fx": 4, "hits": p["hits"]} and p["hits"] > 0
    page.evaluate(f"CRATE.TR.set({SID},'vcdens',50);CRATE.TR.set({SID},'vcacc',70)")
    page.click(f'[data-mxrow="{sid}"] [data-trmore]')
    page.click(f'[data-mxkdsave="{sid}"]')
    page.wait_for_function("CRATE.mxState&&true")
    page.wait_for_timeout(800)
    add_track(page, "vchop")
    page.wait_for_function("Object.keys(CRATE.MX.slots).filter(k=>CRATE.skIsVC(CRATE.MX.slots[k])).length===2")
    sid2 = page.evaluate("Object.keys(CRATE.MX.slots).filter(k=>CRATE.skIsVC(CRATE.MX.slots[k])).pop()")
    page.wait_for_function(f"CRATE.MX.slots['{sid2}'].density===0.5&&CRATE.MX.slots['{sid2}'].accAmt===70", timeout=20000)
    assert page.evaluate(f"CRATE.MX.slots['{sid2}'].vbars") == 4
    page.click(f'[data-mxrow="{sid2}"] [data-trmore]')
    page.click(f'[data-mxkdreset="{sid2}"]')
    page.wait_for_timeout(800)
    add_track(page, "vchop")
    page.wait_for_function("Object.keys(CRATE.MX.slots).filter(k=>CRATE.skIsVC(CRATE.MX.slots[k])).length===3")
    sid3 = page.evaluate("Object.keys(CRATE.MX.slots).filter(k=>CRATE.skIsVC(CRATE.MX.slots[k])).pop()")
    assert page.evaluate(f"CRATE.MX.slots['{sid3}'].density") == 0.25



def test_the_cards_title_picks_its_target_and_esc_or_a_second_click_lets_a_chop_go(vpage):
    """The card's title is its target: a chop selected shows "Chop C#3"; choosing "All steps" there puts the card back on
    the track's own rule (its values); a target with rules on it has a dot; Esc and a second click on the chop let it
    go too."""
    page = vpage
    sid = _chopper(page, bars=4)
    page.evaluate("CRATE.MX.on&&CRATE.mxPlay(false)")
    page.evaluate(f"CRATE.TR.select({SID},'vary')")
    page.wait_for_selector("#treditor .skvrail")
    tgt = f'#treditor [data-skvtgt="{sid}"]'
    page.evaluate(f"CRATE.TR.set({SID},'skvc_reverse',40)")                              # (every hit: the track's own)
    page.click(f'[data-vcplay="{sid}:1"]')
    page.wait_for_function(f"document.querySelector('{tgt}').value==='c:1'")
    page.evaluate(f"CRATE.TR.set({SID},'skvc_repeat',70)")
    assert page.evaluate(f"CRATE.TR.P.skvc_reverse.get({P},{SID})") == 40                    # (what it plays with: the track's, inherited)
    opts = page.eval_on_selector_all(f"{tgt} option", "o=>o.map(x=>x.textContent)")
    assert opts[0] == "All steps •" and "Chop C#3 •" in opts
    page.select_option(tgt, "all")
    page.wait_for_function(f"document.querySelector('{tgt}').value==='all'&&!CRATE.MX.vcSel")
    assert page.evaluate(f"CRATE.TR.P.skvc_reverse.get({P},{SID})") == 40 and page.evaluate(f"CRATE.TR.P.skvc_repeat.get({P},{SID})") == 0
    page.click(f'[data-vcplay="{sid}:1"]')
    page.wait_for_function(f"document.querySelector('{tgt}').value==='c:1'")
    page.keyboard.press("Escape")
    page.wait_for_function(f"document.querySelector('{tgt}').value==='all'")
    page.click(f'[data-vcplay="{sid}:2"]')
    page.wait_for_function(f"document.querySelector('{tgt}').value==='c:2'")
    page.wait_for_timeout(600)                                                            # (not a double-click)
    page.click(f'[data-vcplay="{sid}:2"]')
    page.wait_for_function(f"document.querySelector('{tgt}').value==='all'")



def test_no_path_but_the_user_changes_a_variation(vpage):
    """THE RULE: the track's Repeat 40 % and chop D#3's Reverse 60 % stay byte for byte through Generate, density, a chop
    added by a click, Clear chops, Find chops, Bars changed, Clean vocal, a song's own 🎲, the track's 🎲 and a reload;
    D#3's card shows Repeat 40 % (inherited, quieter) and Reverse 60 % (its own)."""
    page = vpage
    sid = _chopper(page, bars=4)
    page.evaluate("CRATE.MX.on&&CRATE.mxPlay(false)")
    page.evaluate(f"CRATE.TR.select({SID},'vary')")
    page.wait_for_selector("#treditor .skvrail")
    page.evaluate(f"CRATE.TR.set({SID},'skvc_repeat',40)")
    page.click(f'[data-vcplay="{sid}:3"]')
    page.wait_for_function(f"document.querySelector('#treditor [data-skvtgt=\"{sid}\"]').value==='c:3'")
    page.evaluate(f"CRATE.TR.set({SID},'skvc_reverse',60)")
    assert page.evaluate(f"CRATE.TR.P.skvc_repeat.get({P},{SID})") == 40
    assert "inh" in page.get_attribute('#treditor .skfxrow[data-skfxk="repeat"]', "class")
    assert "inh" not in page.get_attribute('#treditor .skfxrow[data-skfxk="reverse"]', "class")
    page.keyboard.press("Escape")
    V = f"JSON.stringify((p=>[p.acond||null,p.ccond||null,p.cond||null,p.fill||0,p.vary||0,p.drift||0,p.pseed||1])({P}))"
    v0 = page.evaluate(V)
    ready = f"!!{P}._vm&&!{P}._vload&&!{P}._loading"
    from conftest import set_dens, set_sknum
    def same(what):
        page.wait_for_function(ready, timeout=90000)
        page.wait_for_timeout(400)
        assert page.evaluate(V) == v0, what
    page.click(f'[data-skrand="{sid}"]'); same("Generate")
    set_dens(page, sid, 0.25); set_dens(page, sid, 1); same("density")
    b = page.evaluate(f"document.querySelector('[data-vcwave=\"{sid}\"]').getBoundingClientRect().toJSON()")
    page.mouse.click(b["x"] + b["width"] * 0.97, b["y"] + 4); same("a chop added")
    page.click(f'[data-mxrow="{sid}"] [data-trmore]'); page.click(f'[data-mxvcclear="{sid}"]'); same("Clear chops")
    page.click(f'[data-mxrow="{sid}"] [data-trmore]'); page.click(f'[data-mxvcfind="{sid}"]'); same("Find chops")
    set_sknum(page, "vcbars", sid, 2); same("Bars")
    page.click(f'[data-mxrow="{sid}"] [data-trmore]'); page.click(f'[data-mxvcclean="{sid}"]'); same("Clean vocal")
    k0 = page.evaluate(f"{P}._vm.key")
    page.click(f'[data-skdie="{sid}:0"]')
    page.wait_for_function(f"{P}._vm&&{P}._vm.key!=={json.dumps(k0)}", timeout=90000); same("a song's own die")
    k1 = page.evaluate(f"{P}._vm.key")
    page.click(f'[data-mxroll="{sid}"]')
    page.wait_for_function(f"{P}._vm&&{P}._vm.key!=={json.dumps(k1)}", timeout=90000); same("the track's die")
    page.evaluate("CRATE.mxSave()")
    page.reload()
    page.wait_for_function(f"!!({SID})&&{ready}", timeout=90000); same("a reload")



def test_a_new_choppers_roll_is_its_cycle_alone(vpage):
    """A new chopper's roll is one measure (its cycle: res x n steps), no repeats shown grayed, even when a default was
    saved from a chopper whose line was longer."""
    page = vpage
    page.evaluate(f"CRATE.vcStart({json.dumps(page.builtin)})")
    sid = _chopper(page)
    page.evaluate(f"(()=>{{const p={P};p.plen=4;CRATE.mxSave()}})()")
    page.click(f'[data-mxrow="{sid}"] [data-trmore]')
    page.click(f'[data-mxkdsave="{sid}"]')
    page.wait_for_timeout(800)
    add_track(page, "vchop")
    page.wait_for_function("Object.keys(CRATE.MX.slots).filter(k=>CRATE.skIsVC(CRATE.MX.slots[k])).length===2")
    sid2 = page.evaluate("Object.keys(CRATE.MX.slots).filter(k=>CRATE.skIsVC(CRATE.MX.slots[k])).pop()")
    page.wait_for_function(f"(CRATE.MX.slots['{sid2}'].chops||[]).length>0&&!!document.querySelector('[data-vcrow=\"{sid2}:0\"]')", timeout=90000)
    p = page.evaluate(f"(()=>{{const p=CRATE.MX.slots['{sid2}'];return [p.n||1,p.res||16,p.plen||null]}})()")
    cells = page.evaluate(f"document.querySelectorAll('[data-vcrow=\"{sid2}:0\"] .mxskc').length")
    reps = page.evaluate(f"document.querySelectorAll('[data-sklane=\"{sid2}\"] .mxskc.rep').length")
    assert p[2] is None and cells == p[0] * p[1] and reps == 0, (p, cells, reps)
    page.click(f'[data-mxrow="{sid2}"] [data-trmore]')
    page.click(f'[data-mxkdreset="{sid2}"]')
    page.wait_for_timeout(500)


def test_a_drum_loops_transients_are_a_header_chip_heard_as_dragged(vpage):
    """A Drums track has Transients in its header (the same drag number as Accent, no card in its FX): dragged down
    while it plays, the loop it plays is reshaped before the pointer is let go."""
    page = vpage
    add_track(page, "drums")
    D = "Object.keys(CRATE.MX.slots).find(k=>CRATE.MX.roles[k]==='drums'&&CRATE.MX.slots[k]&&CRATE.MX.slots[k].track!=null)"
    page.wait_for_function(f"(()=>{{const id={D};return id&&CRATE.MX.slots[id]._s}})()", timeout=60000)
    did = page.evaluate(D)
    page.evaluate("CRATE.MX.on||CRATE.mxPlay(true)")
    chip = page.locator(f'[data-mxrow="{did}"] .trh [data-v="{did}:tenv"]')
    assert chip.count() == 1 and page.locator(f'[data-mxrow="{did}"] [data-dev="tenv"]').count() == 0
    page.wait_for_function(f"!!CRATE.MX.slots[{D}]._s")
    page.evaluate(f"window._b0=CRATE.MX.slots[{D}]._s.src.buffer")
    b = chip.bounding_box()
    x, y = b["x"] + b["width"] / 2, b["y"] + b["height"] / 2
    page.mouse.move(x, y)
    page.mouse.down()
    page.mouse.move(x, y + 120, steps=10)
    page.wait_for_function(f"CRATE.MX.slots[{D}].tenv<100&&CRATE.MX.slots[{D}]._s&&CRATE.MX.slots[{D}]._s.src.buffer!==window._b0", timeout=5000)   # (before it is let go)
    page.mouse.up()
    if os.environ.get("PR_SHOTS"):
        page.evaluate("CRATE.MX.on&&CRATE.mxPlay(false)")
        r = page.evaluate(f"document.querySelector('[data-mxrow=\"{did}\"] .trh').getBoundingClientRect().toJSON()")
        page.screenshot(path=os.path.join(os.environ["PR_SHOTS"], "11-drums-header.png"), clip={"x": r["x"] - 6, "y": r["y"] - 6, "width": r["width"] + 12, "height": r["height"] + 12})
