"""The Step Slicer's drawn Tune (static/slicetune.js and its numpy twin mix/slicetune.py): a sung-like tone with a
vibrato pulled hard onto drawn steps and glides, the seeded per-pass resolver, the server's port against the page's
engine. The page's engine runs under JavaScriptCore's jsc (as test_fix_js does; skipped where it isn't there)."""
import json
import subprocess
from pathlib import Path

import numpy as np
import pytest

from digitalcrate.mix import slicetune as T

JSC = Path("/System/Library/Frameworks/JavaScriptCore.framework/Versions/Current/Helpers/jsc")
STATIC = Path(__file__).resolve().parent.parent / "digitalcrate" / "static"
needs_jsc = pytest.mark.skipif(not JSC.exists(), reason="needs JavaScriptCore's jsc")
SR = 44100
HOP = 256 / 22050
STEP = 0.25            # seconds a step: 8 steps, 2 s
CYC = 8


def sung(dur=CYC * STEP, hz=220.0, vib=0.4, rate=5.5, sound=(0.02, 0.23)):
    """A sung-like tone: six harmonics at hz with a ±vib semitone vibrato at rate Hz, sounding from sound[0] to
    sound[1] of each step (a 5 ms fade either side, silence between: an onset a step). -> (y, contour Hz, true MIDI)"""
    t = np.arange(int(round(dur * SR))) / SR
    inst = hz * 2 ** (vib * np.sin(2 * np.pi * rate * t) / 12)
    ph = 2 * np.pi * np.cumsum(inst) / SR
    y = sum(np.sin(h * ph) / h for h in range(1, 7)) * 0.2
    pos = t % STEP
    env = np.clip(np.minimum(pos - sound[0], sound[1] - pos) / 0.005, 0, 1)
    fr = np.arange(int(np.ceil(dur / HOP)) + 1) * HOP
    fp = fr % STEP
    ct = np.where((fp > sound[0] + 0.005) & (fp < sound[1] - 0.005), hz * 2 ** (vib * np.sin(2 * np.pi * rate * fr) / 12), 0.0)
    return (y * env).astype(np.float32), np.round(ct, 2), 69 + 12 * np.log2(inst / 440)


def f0_near(x, a, hz, W=1024):
    """x's pitch (Hz) in the W samples from a, looked for within 30% of hz: normalized autocorrelation, parabolic peak."""
    seg = x[a:a + W].astype(np.float64)

    def ac(tau):
        b = x[a + tau:a + tau + W].astype(np.float64)
        return np.dot(seg, b) / np.sqrt(np.dot(seg, seg) * np.dot(b, b) + 1e-12)
    lo, hi = int(SR / hz / 1.3), int(SR / hz * 1.3) + 2
    bt = lo + int(np.argmax([ac(t) for t in range(lo, hi)]))
    l, c, r = ac(bt - 1), ac(bt), ac(bt + 1)
    d = 0.5 * (l - r) / (l - 2 * c + r) if l - 2 * c + r else 0.0
    return SR / (bt + d)


def midi(hz):
    return 69 + 12 * np.log2(hz / 440)


def same(r):
    """A resolved pass with every number a float (JSON from the page writes 60, Python 60.0)."""
    f = lambda v: None if v is None else float(v)
    return None if r is None else {k: [f(x) for x in v] if isinstance(v, list) else f(v) for k, v in r.items()}


def onsets(x, thr=0.02):
    """Where each sounding stretch starts (samples): the first sample over thr after 10 ms under it."""
    a = np.abs(x) > thr
    out, quiet = [], 10 ** 9
    for i, v in enumerate(a):
        if v and quiet >= int(0.01 * SR):
            out.append(i)
        quiet = 0 if v else quiet + 1
    return out


def run_js(tmp_path, body, **data):
    """body run in jsc after slicetune.js, with D (the data, from JSON) and arrays of numbers read from files."""
    (tmp_path / "data.json").write_text(json.dumps(data))
    src = (f"load({str(STATIC / 'slicetune.js')!r});const S=SLICETUNE;const D=JSON.parse(readFile({str(tmp_path / 'data.json')!r}));\n"
           "const f32=a=>Float32Array.from(a);\n" + body)
    f = tmp_path / "t.js"
    f.write_text(src)
    r = subprocess.run([str(JSC), str(f)], capture_output=True, text=True, timeout=120)
    assert r.returncode == 0, r.stdout + r.stderr
    return r.stdout


def js_bake(tmp_path, y, ct, steps, seed=1, key="Am", n=0, mode="keep"):
    out = run_js(tmp_path, """
const res=S.resolve(D.steps,D.seed,D.cyc,D.pass,S.anchor(D.ct,S.rootOf(D.key)));
const y=f32(D.y),o=S.bake([y,y],44100,S.prep(D.ct),D.hop,res,D.mode);
print(JSON.stringify(res));print(Array.from(o[0],v=>v.toFixed(8)).join(' '));""",
                 y=[float(v) for v in y], ct=[float(v) for v in ct], hop=HOP, steps=steps, seed=seed, key=key, cyc=CYC,
                 mode=mode, **{"pass": n})
    res, samples = out.strip().split("\n")
    return json.loads(res), np.array(samples.split(), np.float64)


HARD = [{"n": 3}, {"n": -5}, None, {"n": 3}, {"n": -5}, {"n": 3}, {"n": -5}, {"n": 0}]


def formant(x, a, f0, W=8192):
    """Where x's resonance is (Hz), from W samples at a: the centre of its harmonics' power (multiples of f0)."""
    S = np.abs(np.fft.rfft(x[a:a + W] * np.hanning(W)))
    f = np.arange(1, int(4000 / f0)) * f0
    p = np.array([S[int(round(h * W / SR)) - 2:int(round(h * W / SR)) + 3].max() for h in f]) ** 2
    return float((f * p).sum() / p.sum())


@needs_jsc
@pytest.mark.parametrize("mode", ["keep", "move"])
def test_hard_steps_land_on_their_notes_and_keep_the_timing(tmp_path, mode):
    """A 220 Hz voice (an A, MIDI 57) with a ±40-cent vibrato, drawn +3, -5, (none), ... from the root of A minor, both
    ways (formants kept, the default, and moved): every targeted step sits within 10 cents of its note all through (the
    vibrato flattened), the untargeted step is the voice as it was, the length is the same and every onset is where it
    was, within 3 ms."""
    y, ct, true = sung()
    res, o = js_bake(tmp_path, y, ct, HARD, mode=mode)
    assert res["tgt"] == [60, 52, None, 60, 52, 60, 52, 57]                # (the root nearest the voice: A3, 57)
    assert len(o) == len(y)
    N = len(y)
    for s in range(CYC):
        tgt = res["tgt"][s]
        for k in range(6):   # windows over the step's sound, from 30 ms in
            a = int(s * N / CYC) + int(0.03 * SR) + k * int(0.028 * SR)
            exp = tgt if tgt is not None else true[a + 512]
            got = midi(f0_near(o.astype(np.float32), a, 440 * 2 ** ((exp - 69) / 12)))
            assert abs(got - exp) * 100 < 10, (s, k, tgt, (got - exp) * 100)
    oi, oo = onsets(y), onsets(o)
    assert len(oi) == len(oo) == CYC
    assert max(abs(a - b) for a, b in zip(oi, oo)) / SR * 1000 < 3
    # without a target the voice plays as it was there, on time
    a, b = int(2 * N / CYC) + int(0.03 * SR), int(3 * N / CYC) - int(0.03 * SR)
    assert np.abs(o[a:b] - y[a:b]).max() < 1e-4


@needs_jsc
def test_keep_holds_the_formants_and_move_moves_them(tmp_path):
    """A voice with a fixed formant (a resonance at 900 Hz on a 150 Hz voice) taken up to G3 (4.6 semitones): kept,
    its spectral envelope stays within 5% of where it was; moved, it goes up about as far as the pitch (over 20%)."""
    t = np.arange(CYC * int(STEP * SR)) / SR
    ph = 2 * np.pi * 150 * t
    y = sum(np.sin(h * ph) * np.exp(-((h * 150 - 900) / 500) ** 2) for h in range(1, 30)).astype(np.float32) * 0.2
    ct = np.full(int(np.ceil(len(y) / SR / HOP)) + 1, 150.0)
    a = len(y) // 2
    base = formant(y, a, 150)
    shifted = {}
    for mode in ("keep", "move"):
        _, o = js_bake(tmp_path, y, ct, [{"n": 5}] * CYC, key="D", mode=mode)
        assert abs(midi(f0_near(o.astype(np.float32), a, 196)) - 55) * 100 < 10   # (D3 is the root nearest: +5 is G3)
        shifted[mode] = formant(o, a, 196) / base
    assert abs(shifted["keep"] - 1) < 0.05, shifted
    assert shifted["move"] > 1.2, shifted


@needs_jsc
@pytest.mark.parametrize("mode", ["keep", "move"])
def test_a_glide_follows_its_ramp(tmp_path, mode):
    """Glide 1 from +3 to -5: the pitch goes down the line between them over the step (within 25 cents, measured on
    23 ms windows); glide 0.5: the first half ramps, the second half sits on the note. From a step without a target, a
    glide pulls the voice's own pitch in."""
    y, ct, true = sung(sound=(0.0, 0.25))
    steps = [{"n": 3}, {"n": -5, "g": 1}, {"n": 3, "g": 0.5}, None, {"n": 0, "g": 1}, {"n": 0}, {"n": 0}, {"n": 0}]
    res, o = js_bake(tmp_path, y, ct, steps, mode=mode)
    N = len(y)
    for s, a_, b_ in ((1, 60, 52), (2, 52, 60)):
        g = steps[s]["g"]
        for k in range(1, 8):
            x = k / 9
            mid = int((s + x) * N / CYC)
            exp = a_ + (b_ - a_) * min(1, x / g)
            got = midi(f0_near(o.astype(np.float32), mid - 512, 440 * 2 ** ((exp - 69) / 12)))
            assert abs(got - exp) * 100 < 25, (s, x, exp, (got - exp) * 100)
    s = 4   # from no target: from the voice's own pitch to the note
    for k in range(1, 8):
        x = k / 9
        mid = int((s + x) * N / CYC)
        exp = true[mid] + (57 - true[mid]) * x
        got = midi(f0_near(o.astype(np.float32), mid - 512, 440 * 2 ** ((exp - 69) / 12)))
        assert abs(got - exp) * 100 < 25, (x, exp, (got - exp) * 100)


@needs_jsc
def test_a_glide_over_several_steps_is_one_slope(tmp_path):
    """A glide of 2.5 steps from +3 into a run of -5s: the pitch slides down one straight line over two and a half
    steps, then holds; a glide longer than the run of its note stops where the note does. The server lays it out the
    same."""
    y, ct, _ = sung(sound=(0.0, 0.25))
    steps = [{"n": 3}, {"n": -5, "g": 2.5}, {"n": -5}, {"n": -5}, {"n": -5}, {"n": 0, "g": 4}, {"n": 0}, {"n": 3}]
    res, o = js_bake(tmp_path, y, ct, steps)
    assert res["tgt"][:5] == pytest.approx([60, 60 - 8 / 2.5, 60 - 16 / 2.5, 52, 52], abs=1e-3)
    assert res["glide"][1:5] == [1, 1, 0.5, 0] and res["tgt"][5:7] == pytest.approx([54.5, 57]) and res["glide"][5:7] == [1, 1]
    assert same(T.pitch_resolve(steps, 1, CYC, 0, 57.0)) == same(res)
    N = len(y)
    for k in range(1, 12):
        x = k / 12 * 3                      # steps from the start of step 1
        mid = int((1 + x) * N / CYC)
        exp = 60 + (52 - 60) * min(1, x / 2.5)
        got = midi(f0_near(o.astype(np.float32), mid - 512, 440 * 2 ** ((exp - 69) / 12)))
        assert abs(got - exp) * 100 < 25, (x, exp, (got - exp) * 100)


ALTS = [{"n": 0, "w": 0.4, "alts": [{"n": 3, "w": 0.2}, {"n": 7, "w": 0.3}]}, {"n": 3}, None,
        {"n": -2, "g": 0.5, "w": 0.5, "alts": [{"n": 5, "g": 1, "w": 0.5}]}] * 2


@needs_jsc
def test_the_resolver_is_seeded_by_the_pass_and_the_server_resolves_the_same(tmp_path):
    """The same pass resolves the same twice; other passes draw anew (a note with chances changes between them, and
    its chances under 100% in all leave some passes sung as they are), and another seed gives other draws; a note with
    no chance set always plays. Python's resolver gives exactly the page's targets, pass for pass."""
    out = run_js(tmp_path, """
const R=[];for(const seed of [7,8])for(let k=-1;k<40;k++)R.push(S.resolve(D.steps,seed,8,k,57));
const again=S.resolve(D.steps,7,8,3,57);print(JSON.stringify({R,again}));""", steps=ALTS)
    d = json.loads(out)
    R = d["R"]
    assert d["again"] == R[4]                                                   # (seed 7, pass 3) twice
    passes = [json.dumps(r) for r in R[1:41]]
    assert len(set(passes)) > 5                                                # passes draw anew
    assert [r["tgt"][1] for r in R] == [60] * len(R)                           # (no chance set: always its note)
    assert passes != [json.dumps(r) for r in R[42:82]]                         # another seed: other draws
    firsts = [r["tgt"][0] for r in R]
    assert {None, 57, 60, 64} <= set(firsts)                                    # (10% of passes: sung as it is)
    for i, (seed, k) in enumerate((s_, k) for s_ in (7, 8) for k in range(-1, 40)):
        assert same(T.pitch_resolve(ALTS, seed, 8, k, 57.0)) == same(R[i]), (seed, k)


@needs_jsc
@pytest.mark.parametrize("mode", ["keep", "move"])
def test_the_server_port_matches_the_page(tmp_path, mode):
    """mix/slicetune.tune_bake (the strip and the Live set) gives the page's samples (within 1e-4) and so its pitch
    (within 2 cents), both ways; with glides, a step without a target, chances and a seed."""
    y, ct, _ = sung()
    steps = [{"n": 3}, {"n": -5, "g": 0.6}, None, {"n": 2, "g": 1}, {"n": -5, "w": 0.5, "alts": [{"n": 7, "w": 0.5}]},
             {"n": 3, "g": 1}, {"n": -5}, {"n": 0}]
    for n in (0, 5):
        res, o = js_bake(tmp_path, y, ct, steps, seed=3, n=n, mode=mode)
        py_res = T.pitch_resolve(steps, 3, CYC, n, T.pitch_anchor(ct, T.key_root("Am")))
        assert same(py_res) == same(res)
        p = T.tune_bake(np.stack([y, y]), SR, T.contour_prep(ct), HOP, py_res, mode)[0]
        assert p.shape == o.shape and np.abs(p - o).max() < 1e-4, np.abs(p - o).max()
        for s in range(CYC):
            a = int(s * len(y) / CYC) + int(0.12 * SR)
            near = 440 * 2 ** (((res["tgt"][s] if res["tgt"][s] is not None else 57) - 69) / 12)
            hj, hp = f0_near(o.astype(np.float32), a, near), f0_near(p, a, near)
            assert abs(midi(hp) - midi(hj)) * 100 < 2


@needs_jsc
def test_chops_cut_in_and_their_contour_as_the_page_does(tmp_path):
    """A re-cut layer: the server's skip_reorder is the page's skReorder (its chop runs, their fades), sample for
    sample, and its contour re-cut (contour_reorder) is the page's reorder."""
    js = (STATIC / "studio.js").read_text()
    import re
    funcs = "".join(re.search(rf" function {f}\(.*?\n(?= (function|const|//))", js, re.S).group(0)
                    for f in ("skChopRuns", "skReorder"))
    y, ct, _ = sung()
    order = [3, 4, 5, 0, -1, 1, 1, 7]
    out = run_js(tmp_path, """
var AC={createBuffer:(c,n,sr)=>{const d=Array.from({length:c},()=>new Float32Array(n));return {numberOfChannels:c,length:n,sampleRate:sr,getChannelData:i=>d[i]}}};
""" + funcs + """
const y=f32(D.y),b={numberOfChannels:1,length:y.length,sampleRate:44100,getChannelData:()=>y};
const o=skReorder(b,D.order,0.004).getChannelData(0);
print(Array.from(o,v=>v.toFixed(8)).join(' '));
print(JSON.stringify(Array.from(S.reorder(S.prep(D.ct),D.hop,44100,y.length,D.order),v=>Number.isNaN(v)?null:+v.toFixed(6))));""",
                 y=[float(v) for v in y], ct=[float(v) for v in ct], hop=HOP, order=order)
    a, b = out.strip().split("\n")
    page = np.array(a.split(), np.float64)
    server = T.skip_reorder(np.stack([y, y]), order, 0.004)[0]
    assert np.abs(page - server).max() < 1e-6
    mr = T.contour_reorder(T.contour_prep(ct), HOP, SR, len(y), order)
    pj = np.array([np.nan if v is None else v for v in json.loads(b)])
    assert len(pj) == len(mr) and np.allclose(np.nan_to_num(pj, nan=-1), np.nan_to_num(mr, nan=-1), atol=1e-5)


def test_a_melody_is_cleaned_and_keyed():
    """A saved melody: notes cleaned (to a cent, a glide in steps, a chance in 0..1, left out at 0 and 1, null where
    nothing), none at all is None; the key's root read from any spelling; the anchor is the root nearest the voice's
    median."""
    p = T.pitch_clean([{"n": "3.004", "g": 3, "w": 1}, {"g": 1}, None, {"n": -5, "w": 0.25, "alts": [{"n": 2, "w": 2}, {"x": 1}]}], 6)
    assert p == [{"n": 3.0, "g": 3.0}, None, None, {"n": -5.0, "w": 0.25, "alts": [{"n": 2.0}]}, None, None]
    assert T.pitch_clean([None, {"n": None}], 4) is None
    assert [T.key_root(k) for k in ("Am", "F#", "Bb minor", "E♭", "x")] == [9, 6, 10, 3, None]
    assert T.pitch_anchor(np.array([0, 220, 220, 233, 0]), 0) == 60.0 and T.pitch_anchor(np.array([220.0]), 9) == 57.0
    assert T.pitch_anchor(np.zeros(4), 0) is None


# ---------------------------------------------------------------- in the page, against a real server
@pytest.fixture(scope="module")
def vocal_site(tmp_path_factory):
    """A server on a throwaway library of two synthetic songs in C at 120 bpm with drums, bass and a sung vocal (an A
    and a B with a vibrato, a note a beat)."""
    import os
    import socket
    import sys
    import time
    import urllib.request
    root = tmp_path_factory.mktemp("slicetune")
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
    y = (0.1 * np.sin(2 * np.pi * 110 * t)).astype(np.float32)
    inst = hz * 2 ** (0.4 * np.sin(2 * np.pi * 5.5 * t) / 12)
    ph = 2 * np.pi * np.cumsum(inst) / sr
    pos = t % 0.5
    v = (sum(np.sin(h * ph) / h for h in range(1, 7)) * 0.2 * np.clip(np.minimum(pos - 0.03, 0.45 - pos) / 0.005, 0, 1)).astype(np.float32)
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
        yield base, root / "lib"
    finally:
        server.terminate()
        server.wait(timeout=10)
        log.close()


@pytest.fixture
def vpage(vocal_site):
    from playwright.sync_api import sync_playwright
    with sync_playwright() as pw:
        browser = pw.chromium.launch(args=["--autoplay-policy=no-user-gesture-required"])
        page = browser.new_page(viewport={"width": 1440, "height": 1000})
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto(vocal_site[0])
        page.click("#tabM")
        page.wait_for_selector("#mxaddrole")
        yield page
        browser.close()
        assert not errors, errors


SID = "Object.keys(CRATE.MX.slots).find(k=>CRATE.MX.roles[k]==='skip')"
MELODY = [{"n": 0}, {"n": 0}, {"n": 0}, {"n": 0}, {"n": 4}, {"n": 4}, {"n": 4}, {"n": 4},
          {"n": -3}, {"n": -3}, {"n": -3}, {"n": -3}, {"n": 2, "g": 1}, {"n": 2}, None, None]


@pytest.mark.ui
def test_a_vocal_slicer_plays_its_drawn_melody_a_pass_at_a_time_untuned_while_the_worker_is_slow(vpage, vocal_site):
    """A vocals Step Slicer with a melody drawn on its first layer (no controls yet: CRATE.skTune.set): with the worker
    slowed, every pass is scheduled in time and plays the layer as it is; with it back, the passes play the bake. The
    strip's render of the slicer (the server's port) is the page's pass sample for sample, its level aside."""
    import time
    page = vpage
    page.select_option("#mxaddrole", "skip")
    page.click("#mxadd")
    page.wait_for_function(f"(()=>{{const id={SID};const p=id&&CRATE.MX.slots[id];return p&&p.loops&&p.loops.length&&p.loops.every(l=>l._buf)&&!p._loading}})()", timeout=60000)
    sid = page.evaluate(SID)
    if page.evaluate("CRATE.MX.on"):
        page.click("#mxplay")
    page.select_option(f'[data-skfrom="{sid}"]', "vocals")
    page.wait_for_function(f"(()=>{{const p=CRATE.MX.slots['{sid}'];return p&&p.from==='vocals'&&p.loops.length&&p.loops.every(l=>l._buf&&String(l._bk).startsWith('vocals|'))&&!p._loading}})()", timeout=60000)
    if page.evaluate("CRATE.MX.on"):
        page.click("#mxplay")
    page.wait_for_function("!!window.SLICETUNE&&!!CRATE.skTune.worker")
    page.evaluate(f"(()=>{{const p=CRATE.MX.slots['{sid}'];p.seq=p.seq.map(()=>0);CRATE.skTune.slow=60000;CRATE.skTune.log.length=0;"
                  f"CRATE.skTune.set('{sid}',{json.dumps(MELODY)})}})()")
    page.wait_for_function(f"(()=>{{const l=CRATE.MX.slots['{sid}'].loops[0];return l._ct&&l._ct.hz}})()", timeout=60000)
    saved = page.evaluate(f"JSON.parse(CRATE.mxSave()).slots['{sid}'].pitch")
    assert saved[4] == {"n": 4} and saved[14] is None                         # (in the mix as saved)
    page.click("#mxplay")
    page.wait_for_function(f"CRATE.skTune.log.filter(x=>x.id==='{sid}'&&x.j===0).length>=3", timeout=20000)
    slow = page.evaluate(f"CRATE.skTune.log.filter(x=>x.id==='{sid}'&&x.j===0)")
    assert [x["tuned"] for x in slow] == [False] * len(slow)                    # (the bake isn't back: as it is, on time)
    assert all(b["pass"] == a["pass"] + 1 for a, b in zip(slow, slow[1:]))
    page.evaluate(f"CRATE.skTune.slow=0;CRATE.skTune.set('{sid}',{json.dumps(MELODY[:15] + [{'n': 7}])})")   # (another melody: a new bake)
    page.wait_for_function(f"CRATE.skTune.log.filter(x=>x.id==='{sid}'&&x.j===0&&x.tuned).length>=2", timeout=20000)
    late = page.evaluate(f"CRATE.skTune.log.filter(x=>x.id==='{sid}'&&x.j===0)")
    first = next(i for i, x in enumerate(late) if x["tuned"])
    assert all(x["tuned"] for x in late[first:])                                 # (from then on, every pass tuned)
    page.click("#mxplay")
    # the strip's render (api/stems/skiploop) of the same slicer: the server's port, tuned to pass 0
    got = page.evaluate(f"""(async()=>{{const MX=CRATE.MX,p=MX.slots['{sid}'],l=p.loops[0];
      const skip={{from:'vocals',n:p.n||1,res:p.res||16,seq:p.seq,key:MX.key||(MX.info&&MX.info.key),pitch:p.pitch,loops:p.loops.map(x=>({{track:x.track,bar0:x.bar0,n:p.n||1,k:x.k||1,semis:x.semis||0}}))}};
      const r=await CRATE.api('api/stems/skiploop',{{bpm:MX.bpm,skip}});
      const v=[...l._tc.values()].map(x=>x.buf).filter(Boolean).pop(),c=v.getChannelData(0);
      return {{url:r.url,gain:l._gain,key:skip.key,page:Array.from(c.filter((_,i)=>i%5===0)),plain:Array.from(l._buf.getChannelData(0).filter((_,i)=>i%5===0))}}}})()""")
    import soundfile as sf
    y = sf.read(str(vocal_site[1] / got["url"]), dtype="float64", always_2d=True)[0][:, 0] / got["gain"]
    page_, plain = np.array(got["page"]), np.array(got["plain"])
    server = y[::5][:len(page_)]
    assert len(server) == len(page_)
    assert np.abs(server - page_).max() < 2e-3, np.abs(server - page_).max()       # the strip sounds like the slicer
    assert np.abs(plain - page_).max() > 0.05                                    # (and that is not the layer as it was)
    assert got["key"] in ("C", "Cmaj", "C major")
    full = sf.read(str(vocal_site[1] / got["url"]), dtype="float32", always_2d=True)[0][:, 0]
    step = len(full) // 16
    for s_, note in ((1, 60), (5, 64), (9, 57)):   # (the root C nearest the voice is C4, 60: +4 is E4, -3 is A3)
        hz = f0_near(full, s_ * step + step // 4, 440 * 2 ** ((note - 69) / 12))
        assert abs(midi(hz) - note) * 100 < 10, (s_, note, midi(hz))


def vocal_slicer(page):
    """A Step Slicer of vocals, its layers rendered, the mixer quiet. -> its id"""
    page.select_option("#mxaddrole", "skip")
    page.click("#mxadd")
    page.wait_for_function(f"(()=>{{const id={SID};const p=id&&CRATE.MX.slots[id];return p&&p.loops&&p.loops.length&&p.loops.every(l=>l._buf)&&!p._loading}})()", timeout=60000)
    sid = page.evaluate(SID)
    if page.evaluate("CRATE.MX.on"):
        page.click("#mxplay")
    page.select_option(f'[data-skfrom="{sid}"]', "vocals")
    page.wait_for_function(f"(()=>{{const p=CRATE.MX.slots['{sid}'];return p&&p.from==='vocals'&&p.loops.length&&p.loops.every(l=>l._buf&&String(l._bk).startsWith('vocals|'))&&!p._loading}})()", timeout=60000)
    if page.evaluate("CRATE.MX.on"):
        page.click("#mxplay")
    page.wait_for_function("!!window.SLICETUNE")
    page.wait_for_selector(f'[data-skmel="{sid}"]')
    import time
    time.sleep(0.7)   # (saves within 600 ms of each other are one undo step)
    return sid


def strip_xy(page, sid, step, n):
    """Where step's note n sits in the melody strip (two octaves round the root drawn)."""
    b = page.locator(f'[data-skmel="{sid}"]').bounding_box()
    cyc = page.evaluate(f"(CRATE.MX.slots['{sid}'].n||1)*(CRATE.MX.slots['{sid}'].res||16)")
    return b["x"] + (step + 0.5) * b["width"] / cyc, b["y"] + 4 + (12 - n) / 24 * (b["height"] - 8)


def melody(page, sid):
    return page.evaluate(f"CRATE.MX.slots['{sid}'].pitch||null")


def notes(page, sid):
    m = melody(page, sid) or []
    return [x and x["n"] for x in m]


@pytest.mark.ui
def test_the_melody_strip_paints_glides_and_survives_chop_edits(vpage, tmp_path):
    """On a vocals slicer: painting across the melody strip gives each step crossed the key's note under the pointer;
    the jump between two notes dragged sideways is a glide over that many steps; dragging a chop, shuffling a layer's
    chops and the density down and up again leave the melody as it was; it is in the mix as saved and comes back
    after a reload."""
    import time
    page = vpage
    sid = vocal_slicer(page)
    assert page.locator(f'[data-mxskmel="{sid}"] .mxskml').inner_text().startswith("melody · C")
    # paint steps 0..3 at E (+4), then 4..7 at G below the root (-5)
    x0, y0 = strip_xy(page, sid, 0, 4.2)
    x1, _ = strip_xy(page, sid, 3, 4.2)
    page.mouse.move(x0, y0)
    page.mouse.down()
    page.mouse.move(x1, y0, steps=8)
    page.mouse.up()
    assert notes(page, sid)[:5] == [4, 4, 4, 4, None]
    x0, y0 = strip_xy(page, sid, 4, -4.8)
    x1, _ = strip_xy(page, sid, 7, -4.8)
    page.keyboard.down("Alt")                                                  # (⌥: any semitone; -5 is in the key anyway)
    page.mouse.move(x0, y0)
    page.mouse.down()
    page.mouse.move(x1, y0, steps=8)
    page.mouse.up()
    page.keyboard.up("Alt")
    assert notes(page, sid)[:9] == [4, 4, 4, 4, -5, -5, -5, -5, None]
    # off the key without ⌥: C# snaps to a C or D
    x, y = strip_xy(page, sid, 10, 1.1)
    page.mouse.click(x, y)
    assert notes(page, sid)[10] in (0, 2)
    # the jump between steps 3 and 4 dragged two steps right: a glide of 2
    b = page.locator(f'[data-skmel="{sid}"]').bounding_box()
    sw = b["width"] / 16
    xb, ymid = b["x"] + 4 * sw, (strip_xy(page, sid, 0, 4)[1] + strip_xy(page, sid, 0, -5)[1]) / 2
    page.mouse.move(xb, ymid)
    page.mouse.down()
    page.mouse.move(xb + 2 * sw, ymid, steps=8)
    page.mouse.up()
    assert melody(page, sid)[4] == {"n": -5, "g": 2}
    page.wait_for_function(f"CRATE.MX.slots['{sid}'].loops.some(l=>l._ct&&l._ct.hz)", timeout=30000)   # (the voices' own pitch, drawn behind)
    time.sleep(0.2)
    page.locator(f'[data-mxrow="{sid}"]').screenshot(path=str(tmp_path / "melody-strip.png"))   # (a look, for whoever runs it)
    want = melody(page, sid)
    time.sleep(0.7)
    # a chop dragged along the bar: the melody stays on its steps
    seq = page.evaluate(f"CRATE.MX.slots['{sid}'].seq")
    k = next(s for s in range(15) if seq[s] >= 0 and seq[s + 1] != seq[s])
    a = page.locator(f'[data-skcell="{sid}:{seq[k]}:{k}"]').bounding_box()
    c = page.locator(f'[data-skcell="{sid}:{seq[k]}:{k + 1}"]').bounding_box()
    page.mouse.move(a["x"] + a["width"] / 2, a["y"] + a["height"] / 2)
    page.mouse.down()
    page.mouse.move(c["x"] + c["width"] / 2, c["y"] + c["height"] / 2, steps=6)
    page.mouse.up()
    assert page.evaluate(f"CRATE.MX.slots['{sid}'].seq") != seq and melody(page, sid) == want
    # a layer's chops shuffled: the melody stays
    seq = page.evaluate(f"CRATE.MX.slots['{sid}'].seq")
    j = max(set(x for x in seq if x >= 0), key=seq.count)                    # (the layer playing most: its chops stay shuffled where it plays)
    page.click(f'[data-skmenu="{sid}:{j}"]')
    page.click(f'[data-skshuf="{sid}:{j}"]')
    assert page.evaluate(f"!!CRATE.MX.slots['{sid}'].loops[{j}].order") and melody(page, sid) == want
    # density to nothing and back: the rests keep their notes
    page.locator(f'[data-skdens="{sid}"]').fill("0")
    page.locator(f'[data-skdens="{sid}"]').dispatch_event("change")
    assert all(j < 0 for j in page.evaluate(f"CRATE.MX.slots['{sid}'].seq")) and melody(page, sid) == want
    page.locator(f'[data-skdens="{sid}"]').fill("1")
    page.locator(f'[data-skdens="{sid}"]').dispatch_event("change")
    assert melody(page, sid) == want
    assert "notes" in page.locator(f'[data-mxrow="{sid}"] .trsrc').inner_text()
    # saved with the mix, and back after a reload
    assert json.loads(page.evaluate("CRATE.mxSave()"))["slots"][sid]["pitch"] == want
    time.sleep(0.8)
    page.reload()
    page.click("#tabM")
    page.wait_for_function(f"!!CRATE.MX.slots['{sid}']", timeout=20000)
    assert melody(page, sid) == want


@pytest.mark.ui
def test_the_pitch_editor_edits_the_selected_notes(vpage):
    """The Pitch editor of a vocals slicer edits the notes selected in the strip: the note, its glide, another note
    with a chance, a new draw, the formants; keys move them in the strip, Backspace takes them out."""
    page = vpage
    sid = vocal_slicer(page)
    page.evaluate(f"CRATE.skTune.set('{sid}',[{{n:0}},{{n:0}},{{n:4}},{{n:4}}])")
    x, y = strip_xy(page, sid, 2, 4)
    page.mouse.click(x, y)                                                     # a click on a note selects it
    x, y = strip_xy(page, sid, 3, 4)
    page.keyboard.down("Shift")
    page.mouse.click(x, y)
    page.keyboard.up("Shift")
    page.click(f'[data-tredit="{sid}:pitch"]')
    dock = page.locator("#treditor .mdock")
    assert "2 notes selected" in dock.inner_text()
    dock.locator('[data-mdalt="0"]').select_option("7")
    assert notes(page, sid)[:4] == [0, 0, 7, 7]
    page.locator('#treditor [data-mdglide]').fill("0.5")
    page.locator('#treditor [data-mdglide]').dispatch_event("change")
    assert [x.get("g") for x in melody(page, sid)[2:4]] == [0.5, 0.5]
    page.click('#treditor [data-mdaltadd]')
    assert [len(x.get("alts", [])) for x in melody(page, sid)[2:4]] == [1, 1]
    page.locator('#treditor [data-mdw="1"]').fill("30")
    page.locator('#treditor [data-mdw="1"]').dispatch_event("change")
    page.locator('#treditor [data-mdw="0"]').fill("60")
    page.locator('#treditor [data-mdw="0"]').dispatch_event("change")
    m = melody(page, sid)[2]
    assert m["w"] == 0.6 and m["alts"][0]["w"] == 0.3 and "sung as it is 10%" in page.locator("#treditor .mdock").inner_text()
    seed = page.evaluate(f"CRATE.MX.slots['{sid}'].pseed||1")
    page.click('#treditor [data-mddie]')
    assert page.evaluate(f"CRATE.MX.slots['{sid}'].pseed") != seed
    page.click('#treditor [data-mdfmt="move"]')
    assert page.evaluate(f"CRATE.MX.slots['{sid}'].formant") == "move"
    page.click('#treditor [data-mdfmt="keep"]')
    assert page.evaluate(f"CRATE.MX.slots['{sid}'].formant") is None
    # the strip's keys on the selection: ↑ a degree, → a step, Backspace out
    page.locator(f'[data-skmel="{sid}"]').focus()
    page.keyboard.press("ArrowUp")
    assert notes(page, sid)[:4] == [0, 0, 9, 9]                                # (G to A in C major)
    page.keyboard.press("ArrowRight")
    assert notes(page, sid)[:5] == [0, 0, None, 9, 9]
    page.keyboard.press("Backspace")
    assert notes(page, sid)[:5] == [0, 0, None, None, None]
