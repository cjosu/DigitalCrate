"""The Step Slicer's Variations (static/slicetune.js vary, cut, passes and their numpy twins in mix/slicetune.py): each
pass of the cycle drawn again from the one seed, a missed chance playing another layer, the passes a step plays, the
fill, vary and drift, stutter and reverse re-cut into the pass's audio, and the server's render of P
passes as one loop. The browser tests (ui) drive the Variations tab, the Pitch editor's Auto, knob and ● Record, and the
melody's own length on a vocals slicer."""
import json
import random
import subprocess
import time
from pathlib import Path

import numpy as np
import pytest

from digitalcrate.mix import slicetune as T
from conftest import SR, set_sknum, sknum_val

JSC = Path("/System/Library/Frameworks/JavaScriptCore.framework/Versions/Current/Helpers/jsc")
STATIC = Path(__file__).resolve().parent.parent / "digitalcrate" / "static"
needs_jsc = pytest.mark.skipif(not JSC.exists(), reason="needs JavaScriptCore's jsc")


def run_js(tmp_path, body, **data):
    """body run in jsc after slicetune.js, with D (the data, from JSON)."""
    (tmp_path / "data.json").write_text(json.dumps(data))
    src = (f"load({str(STATIC / 'slicetune.js')!r});const S=SLICETUNE;const D=JSON.parse(readFile({str(tmp_path / 'data.json')!r}));\n" + body)
    f = tmp_path / "t.js"
    f.write_text(src)
    r = subprocess.run([str(JSC), str(f)], capture_output=True, text=True, timeout=120)
    assert r.returncode == 0, r.stdout + r.stderr
    return r.stdout


def case(seed=7, cyc=16, L=3, seq=None, cond=None, fill=0, vary=0, drift=0, em=None, order=None):
    return {"seq": seq if seq is not None else [s % L for s in range(cyc)], "cond": T.skip_conds(cond, cyc) if cond else None,
            "layers": [{"order": (order or {}).get(j), "em": (em or {}).get(j)} for j in range(L)],
            "fill": fill, "vary": vary, "drift": drift, "seed": seed}


def random_cases(n, rnd):
    out = []
    for _ in range(n):
        cyc = rnd.choice([8, 16, 32])
        L = rnd.randint(1, 5)
        seq = [rnd.choice([-1] + list(range(L))) for _ in range(cyc)]
        cond = [rnd.choice([None, None, {"w": rnd.choice([0, .3, .7])}, {"ab": list(rnd.choice(T.SKIP_PLAYS))},
                            {"ab": rnd.choice(["fill", "nofill"])}, {"fx": rnd.choice(["stutter", "reverse"]), "fw": .5, "fxn": rnd.choice([2, 3, 4])},
                            {"w": .5, "fx": "reverse"}]) if seq[s] >= 0 else None for s in range(cyc)]
        layers = []
        for _ in range(L):
            o = list(range(cyc))
            rnd.shuffle(o)
            layers.append({"order": o if rnd.random() < .5 else None,
                           "em": [rnd.random() < .3 for _ in range(cyc)] if rnd.random() < .7 else None})
        out.append({"seq": seq, "cond": T.skip_conds(cond, cyc), "layers": layers, "fill": rnd.choice([0, 2, 4, 8]),
                    "vary": rnd.choice([0, -100, -40, -5, 30, 100]), "drift": rnd.choice([0, 10, 50]),
                    "seed": rnd.randint(1, 2 ** 31 - 2)})
    return out


PASSES = [0, 1, 2, 3, 5, 7, 40, 600]


@needs_jsc
def test_the_page_and_the_server_resolve_every_pass_alike(tmp_path):
    """The resolver, the draw, the conditions' cleaning and the pass count: the page's (slicetune.js) and the server's
    (slicetune.py) the same, pass for pass, on 80 random slicers (conditions, empty chops, orders, fill, vary, drift)."""
    cases = random_cases(80, random.Random(3))
    raw = [[None, {"w": 1.5, "ab": [2, 9]}, {"ab": [3, 4], "fx": "stutter", "fxn": 7}, {"fx": "reverse", "fw": 0.25, "w": "x"}, {"ab": "fill", "w": 0}]]
    out = json.loads(run_js(tmp_path, """
print(JSON.stringify({
 vary:D.cases.map(V=>D.passes.map(k=>S.vary(V,k))),
 draw:[[1,0,0,1],[5,-1,3,64],[2147483646,600,511,71]].map(a=>S.draw(...a)),
 conds:D.raw.map(c=>S.conds(c,5)),
 passes:D.cases.map(V=>S.passes(V.cond,V,V.seq.length,null)).concat([S.passes(null,{fill:0},16,new Array(64).fill(null)),S.passes([{ab:[1,8]}],{fill:4},16,new Array(48).fill(null))])}));""",
                            cases=cases, passes=PASSES, raw=raw))
    assert out["vary"] == [[T.skip_vary(V, k) for k in PASSES] for V in cases]
    assert out["draw"] == [T.skip_draw(*a) for a in [[1, 0, 0, 1], [5, -1, 3, 64], [2147483646, 600, 511, 71]]]
    assert out["conds"] == [T.skip_conds(c, 5) for c in raw]
    assert out["conds"][0] == [None, None, {"ab": [3, 4], "fx": "stutter", "fxn": 4}, {"fx": "reverse", "fw": 0.25}, {"w": 0, "ab": "fill"}]
    assert out["passes"] == [T.skip_passes(V["cond"], V, len(V["seq"])) for V in cases] + \
        [T.skip_passes(None, {"fill": 0}, 16, [None] * 64), T.skip_passes([{"ab": [1, 8]}], {"fill": 4}, 16, [None] * 48)]


@needs_jsc
def test_the_page_and_the_server_cut_a_pass_alike(tmp_path):
    """A layer's loop cut in an order with a pass's effects (stutter, reverse): the page's cut and the server's
    skip_cut the same audio; the contour follows the same cut."""
    rnd = np.random.default_rng(1)
    N, cyc = 4410, 8
    y = (rnd.standard_normal((2, N)) * 0.3).astype(np.float32)
    order = [3, 1, 2, 2, -1, 5, 6, 7]
    fx = [None, {"fx": "reverse"}, None, {"fx": "stutter", "n": 3}, None, None, {"fx": "stutter", "n": 4}, None]
    m = (60 + np.sin(np.arange(60) / 5)).tolist()
    out = json.loads(run_js(tmp_path, """
const chs=D.y.map(a=>Float32Array.from(a)),o=S.cut(chs,44100,D.order,0.004,D.fx);
print(JSON.stringify({o:o.map(c=>Array.from(c)),m:Array.from(S.reorder(Float64Array.from(D.m),0.002,44100,D.N,D.order,D.fx),v=>Number.isNaN(v)?null:v)}));""",
                            y=y.tolist(), order=order, fx=fx, m=m, N=N))
    py = T.skip_cut(y, order, 0.004, fx)
    assert np.abs(np.array(out["o"]) - py).max() < 1e-6
    pm = T.contour_reorder(np.array(m), 0.002, SR, N, order, fx)
    assert np.allclose([np.nan if v is None else v for v in out["m"]], pm, equal_nan=True)


GOLDEN = Path(__file__).resolve().parent / "slicer_vary_golden.json"


def test_vary_and_drift_stay_as_colin_heard_them(tmp_path):
    """Frozen (Colin, on Vary and Drift: "i find it very musical so I dont want to loose that touch"): for fixed seeds
    (1, 12345), Vary -100/-50/0/+50/+100 and Drift 0/15/50, on a 1-bar and a 4-bar slicer of 4 layers with empty chops
    and a re-cut layer, the steps each layer plays and the chop orders of passes 0-7 are those recorded in
    slicer_vary_golden.json, on the server (slicetune.py) and on the page (slicetune.js, under jsc). A change here is a
    change in how the loop moves: only on his word."""
    cases = json.loads(GOLDEN.read_text())
    assert len(cases) == 60
    for c in cases:
        assert [{"seq": (r := T.skip_vary(c["V"], k))["seq"], "orders": r["orders"]} for k in range(8)] == c["passes"]
    if JSC.exists():
        got = json.loads(run_js(tmp_path, "print(JSON.stringify(D.cases.map(c=>[0,1,2,3,4,5,6,7].map(k=>{const r=S.vary(c.V,k);return {seq:r.seq,orders:r.orders}}))))", cases=cases))
        assert got == [c["passes"] for c in cases]


@needs_jsc
def test_a_steps_condition_resolves_without_layers_alike_on_both_sides(tmp_path):
    """stepPass / skip_step_pass: one step's condition on a pass, with no layers (what a drum rack's pads can reuse):
    the page's and the server's the same; 1:4 plays pass 0 of 4, fill on the fill pass, a chance about as often as it
    says, an effect only when the step plays."""
    conds = [None, {"ab": [1, 4]}, {"ab": "fill"}, {"ab": "nofill"}, {"w": 0.3}, {"fx": "stutter", "fxn": 2, "fw": 0.5},
             {"w": 0.5, "ab": [2, 3], "fx": "reverse"}]
    keys = [(c, k, key, fill) for c in conds for k in range(12) for key in (0, 5, 1030) for fill in (0, 4)]
    out = json.loads(run_js(tmp_path, "print(JSON.stringify(D.keys.map(([c,k,key,fill])=>S.stepPass(c,77,k,key,fill))))", keys=keys))
    assert out == [T.skip_step_pass(c, 77, k, key, fill) for c, k, key, fill in keys]
    assert [T.skip_step_pass({"ab": [1, 4]}, 1, k, 0)["plays"] for k in range(8)] == [True, False, False, False] * 2
    assert [T.skip_step_pass({"ab": "fill"}, 1, k, 0, 4)["plays"] for k in range(8)] == [False, False, False, True] * 2
    n = sum(T.skip_step_pass({"w": 0.3}, 9, k, 3)["plays"] for k in range(2000))
    assert 500 < n < 700
    assert all(not d["fx"] for d in (T.skip_step_pass({"w": 0.2, "fx": "reverse"}, 9, k, 3) for k in range(200)) if not d["plays"])


def test_the_same_seed_gives_the_same_passes_and_another_seed_others():
    """Every per-pass draw is a pure function of (seed, pass, step, lane): the same seed resolves the same passes
    (in any order asked), a new seed (the die) others."""
    V = case(cond=[{"w": 0.5}] * 16, vary=60, drift=20)
    a = [T.skip_vary(V, k) for k in range(8)]
    assert [T.skip_vary(V, k) for k in reversed(range(8))][::-1] == a
    assert [x["seq"] for x in a] != [a[0]["seq"]] * 8                                 # (the passes differ)
    b = [T.skip_vary(dict(V, seed=8), k) for k in range(8)]
    assert a != b


def test_a_missed_chance_plays_another_layer_that_sounds_there_never_a_rest():
    """A step whose chance misses plays another layer that sounds at that step (one whose chop there is not empty);
    where none does it plays its own. Only density makes rests."""
    em = {1: [s % 2 == 0 for s in range(16)]}                  # (layer 1 is empty on even steps)
    V = case(L=3, seq=[0] * 16, cond=[{"w": 0}] * 16, em=em)
    for k in range(20):
        r = T.skip_vary(V, k)
        assert all(j >= 0 for j in r["seq"])
        assert all(j != 0 for j in r["seq"])                                         # (chance 0: never its own while another sounds)
        assert all(not (j == 1 and s % 2 == 0) for s, j in enumerate(r["seq"]))       # (never a layer that is silent there)
    lone = case(L=2, seq=[0] * 16, cond=[{"w": 0}] * 16, em={1: [True] * 16})
    assert T.skip_vary(lone, 0)["seq"] == [0] * 16                                    # (none other sounds: its own)


def test_plays_and_the_fill_count_the_passes():
    """1:4 plays on pass 0 of every 4 (a counted from 1), 3:4 on pass 2; with Fill every 4, a fill step plays on pass 3
    and a not-fill step on passes 0-2; off its passes a step plays another layer."""
    cond = [None] * 16
    cond[0], cond[1], cond[2], cond[3] = {"ab": [1, 4]}, {"ab": [3, 4]}, {"ab": "fill"}, {"ab": "nofill"}
    V = case(L=2, seq=[0] * 16, cond=cond, fill=4)
    got = [T.skip_vary(V, k)["seq"][:4] for k in range(8)]
    assert [g[0] == 0 for g in got] == [True, False, False, False] * 2
    assert [g[1] == 0 for g in got] == [False, False, True, False] * 2
    assert [g[2] == 0 for g in got] == [False, False, False, True] * 2
    assert [g[3] == 0 for g in got] == [True, True, True, False] * 2
    assert all(g[i] == 1 for g in got for i in range(4) if g[i] != 0)               # (off its passes: the other layer)
    assert T.skip_passes(V["cond"], V, 16) == 4


def test_vary_0_keeps_the_chops_and_plus_100_deals_a_new_order_each_pass_without_an_empty_chop():
    """Vary 0: no order changes (no per-pass buffers). +100: each pass the layer's places get a fresh shuffle of its
    sounding chops, a different one each pass, never an empty chop. Left of 0: a step's new chop is kept on later
    passes until it changes again."""
    em = {0: [s in (3, 7, 11) for s in range(16)]}
    V = case(L=1, seq=[0] * 16, em=em)
    assert all(T.skip_vary(V, k)["orders"] == [None] and not any(T.skip_vary(V, k)["fx"]) for k in range(6))
    orders = [T.skip_vary(dict(V, vary=100), k)["orders"][0] for k in range(6)]
    assert len({tuple(o) for o in orders}) == 6
    assert all(c not in (3, 7, 11) for o in orders for c in o)
    assert all(set(o) == set(range(16)) - {3, 7, 11} for o in orders)                 # (every sounding chop dealt before one again)
    left = [T.skip_vary(dict(V, vary=-50), k)["orders"][0] or list(range(16)) for k in range(30)]
    for k in range(1, 30):
        for s in range(16):
            if left[k][s] != left[k - 1][s]:                                          # (a change on pass k ...)
                assert left[k][s] not in (3, 7, 11)
    assert left[0] == list(range(16)) and any(left[k] != left[0] for k in range(30))
    kept = sum(left[k][s] == left[k - 1][s] != s for k in range(1, 30) for s in range(16))
    assert kept > 0                                                                   # (... and kept after)


def test_drift_keeps_the_strongest_steps():
    """Drift draws each pass a density within ±drift of what is placed: below it the weakest steps rest (the ends of
    runs first), above it rests fill with a layer that sounds there. The strongest steps (the start of each run)
    always play."""
    seq = [0] * 8 + [1] * 8
    V = case(L=2, seq=seq, drift=50)
    lit = [T.skip_vary(V, k)["seq"] for k in range(60)]
    assert any(sum(j >= 0 for j in r) < 16 for r in lit)
    assert all(r[s] == seq[s] for r in lit for s in (0, 1, 8, 9))
    rests = case(L=2, seq=[0, 0, -1, -1] * 4, drift=50, em={1: [True] * 16})
    grown = [T.skip_vary(rests, k)["seq"] for k in range(60)]
    assert any(sum(j >= 0 for j in r) > 8 for r in grown)
    assert all(j != 1 for r in grown for j in r)                                     # (filled only with a layer that sounds)


def test_stutter_and_reverse_change_the_pass_audio():
    """A reversed step reads its chop backwards (faded as any chop); a stutter plays the chop's first 1/n n times, each
    a little quieter; the steps around them are untouched."""
    N, cyc = 16 * 2205, 16
    t = np.arange(N) / SR
    y = np.stack([np.sin(2 * np.pi * 220 * t) * (t / t[-1])] * 2).astype(np.float32)   # (a rising level: backwards is falling)
    L_ = N // cyc
    rev = T.skip_cut(y, None, 0.004, [None] * 5 + [{"fx": "reverse"}] + [None] * 10)
    a = 5 * L_
    mid = slice(a + 400, a + L_ - 400)
    assert np.allclose(rev[:, mid], y[:, a:a + L_][:, ::-1][:, 400:L_ - 400], atol=1e-6)
    assert np.allclose(rev[:, :4 * L_ - 400], y[:, :4 * L_ - 400])
    st = T.skip_cut(y, None, 0.004, [None] * 9 + [{"fx": "stutter", "n": 4}] + [None] * 6)
    a, seg = 9 * L_, L_ // 4
    first = st[0, a + 200:a + seg - 200]
    for r in range(1, 4):
        again = st[0, a + r * seg + 200:a + (r + 1) * seg - 200]
        assert np.allclose(again, first * 0.8 ** r, atol=1e-5)
    assert np.abs(st[:, a:a + L_] - y[:, a:a + L_]).max() > 0.05


@needs_jsc
def test_a_racks_passes_resolve_alike_on_the_page_and_the_server(tmp_path):
    """rackPass / rack_pass (a drum rack's pads as the voices, Vary and Drift the slicer's own frozen functions):
    the page's and the server's the same on 60 random racks over passes 0-7 and 40."""
    rnd = random.Random(5)
    racks = []
    for _ in range(60):
        n = rnd.choice([1, 2])
        cyc = 16 * n
        pads = []
        for j in range(rnd.randint(1, 6)):
            steps = sorted(rnd.sample(range(cyc), rnd.randint(0, cyc // 2)))
            cond = [rnd.choice([None, None, {"w": .4}, {"ab": [1, 4]}, {"ab": "fill"}, {"fx": "stutter", "fxn": 3, "fw": .5}]) if q in steps else None
                    for q in range(cyc)]
            pads.append({"steps": steps, "cond": T.skip_conds(cond, cyc), "ok": rnd.random() < .85})
        racks.append({"cyc": cyc, "pads": pads, "fill": rnd.choice([0, 4]), "vary": rnd.choice([0, -60, 40, 100]),
                      "drift": rnd.choice([0, 20, 50]), "seed": rnd.randint(1, 10 ** 6)})
    ks = [0, 1, 2, 3, 4, 5, 6, 7, 40]
    got = json.loads(run_js(tmp_path, "print(JSON.stringify(D.racks.map(R=>D.ks.map(k=>S.rackPass(R,k)))))", racks=racks, ks=ks))
    assert got == [[T.rack_pass(R, k) for k in ks] for R in racks]


def _rack(lib):
    import soundfile as sf
    (lib / "Percussion").mkdir(parents=True, exist_ok=True)
    n = int(0.05 * SR)
    for name, hz in (("kick", 80), ("hat", 6000), ("snare", 1000), ("muted", 300)):
        t = np.arange(n) / SR
        y = (0.5 * np.sin(2 * np.pi * hz * t) * np.linspace(1, 0, n)).astype(np.float32)
        sf.write(lib / "Percussion" / f"{name}.wav", np.stack([y, y]).T, SR, subtype="FLOAT")
    return dict(stem="rack", n=1, every=1, pads=[
        dict(sample="Percussion/kick.wav", kind="kick", steps=[0, 8]),
        dict(sample="Percussion/hat.wav", kind="hat", steps=[2, 6, 10, 14]),
        dict(sample="Percussion/snare.wav", kind="snare", steps=[4, 12]),
        dict(sample="Percussion/muted.wav", kind="perc", steps=[1], mute=True)])


def test_a_rack_plays_its_steps_conditions_and_vary_and_drift_pass_by_pass(tmp_path):
    """A drum rack's Variations: a hit's condition lives on its pad (x["cond"][step]); 1:4 plays the first pass of four
    (the rack's passes become 4), a missed chance rests (pads play together: no other layer to fall to), a stutter
    adds its repeats through the step, each 0.8 of the one before. Vary +100 puts another pad that plays on a lead hit
    each pass (never a muted one); Drift rests some hits and fills some rests. Without them the rack plays as before."""
    from digitalcrate.mix.loops import rack_hits, rack_passes
    rack = _rack(tmp_path)
    step = 0.125
    plain = [rack_hits(rack, k, step) for k in range(16)]
    pads = rack["pads"]
    pads[0]["cond"] = [{"ab": [1, 4]}] + [None] * 15
    pads[2]["cond"] = [None] * 4 + [{"w": 0}] + [None] * 7 + [{"fx": "stutter", "fxn": 3}] + [None] * 3
    assert rack_passes(rack) == 4
    on = lambda k, j: [h for h in rack_hits(rack, k, step) if h[0] == j]
    assert [bool(on(16 * c, 0)) for c in range(8)] == [True, False, False, False] * 2
    assert all(not on(16 * c + 4, 2) for c in range(8))                                 # (chance 0: a rest)
    st = on(12, 2)
    assert [round(h[1] / step * 3, 6) for h in st] == [0, 1, 2] and abs(st[2][2] - 0.64) < 1e-9
    del pads[0]["cond"], pads[2]["cond"]
    assert [rack_hits(rack, k, step) for k in range(16)] == plain and rack_passes(rack) == 1
    vary = dict(rack, vary=100, pseed=3)
    leads = [[h[0] for h in rack_hits(vary, 16 * c + q, step)] for c in range(6) for q in (0, 2, 4, 6, 8)]
    assert all(3 not in x for x in leads) and len({tuple(map(tuple, leads[i:i + 5])) for i in range(0, 30, 5)}) > 1
    drift = dict(rack, drift=50, pseed=9)
    counts = [sum(len(rack_hits(drift, 16 * c + q, step)) for q in range(16)) for c in range(12)]
    assert min(counts) < 8 < max(counts)
    assert all(h[0] != 3 for c in range(12) for q in range(16) for h in rack_hits(drift, 16 * c + q, step))


def test_a_rack_with_variations_renders_its_passes_as_one_loop(tmp_path):
    """rack_loop renders P passes (here 4, for a 1:4 kick): the kick sounds on the first bar only; the strip's render
    is keyed by the Variations, and a rack without them hashes and renders as before."""
    import soundfile as sf
    from digitalcrate.mix.loops import rack_loop
    rack = _rack(tmp_path)
    rack["pads"][0]["cond"] = [{"ab": [1, 4]}] + [None] * 7 + [{"ab": [1, 4]}] + [None] * 7
    out = tmp_path / "r.wav"
    assert rack_loop(rack, 120, out, root=tmp_path) == 16
    y = sf.read(str(out), dtype="float32")[0][:, 0]
    bar = len(y) // 4
    low = lambda a: float(np.abs(np.fft.rfft(a[:2048])[:8]).max())                     # (80 Hz: the kick)
    assert low(y[:]) > 10 * low(y[bar:]) + 1e-6
    assert rack_loop(_rack(tmp_path), 120, out, root=tmp_path) == 4


def _env(tmp_path, monkeypatch, stems_scratch):
    from test_units import _skip_env
    return _skip_env(tmp_path, monkeypatch, stems_scratch)


def test_the_server_renders_p_passes_as_one_loop(tmp_path, monkeypatch, stems_scratch):
    """A slicer with Variations renders P passes as one loop (P: the plays' periods, the fill's, 2 for a chance, vary,
    drift or an effect, at most 8), each pass as the resolver draws it: a 1:4 step on loop A plays A on pass 0 only,
    B on the others. Without Variations it renders one cycle as before; the strip's render is keyed by them."""
    import soundfile as sf
    stems, part, wavs, made, bpm = _env(tmp_path, monkeypatch, stems_scratch)
    N = wavs[1].shape[1]
    L_ = N // 16
    out = tmp_path / "v.wav"
    p = dict(part, seq=[1] * 16, cond=[{"ab": [1, 4]}] + [None] * 15)
    p["seq"][0] = 0
    assert stems.skip_loop(p, bpm, out) == 16
    y = sf.read(str(out), dtype="float32")[0].T
    assert y.shape[1] == 4 * N
    lv = {k: v * stems.skip_gain(v) for k, v in wavs.items()}
    at = slice(200, L_ - 200)
    assert np.allclose(y[:, at], lv[1][:, at], atol=1e-5)                            # (pass 0: A)
    for k in (1, 2, 3):
        assert np.allclose(y[:, k * N:][:, at], lv[2][:, at], atol=1e-5)             # (passes 1-3: B in its place)
    assert stems.skip_loop(dict(part, vary=100), bpm, out) == 8                       # (vary: 2 passes)
    assert stems.skip_loop(dict(part, fill=8, cond=[{"ab": "fill"}] + [None] * 15), bpm, out) == 32
    assert stems.skip_loop(dict(part, cond=[{"ab": [1, 3]}, {"ab": [1, 8]}] + [None] * 14), bpm, out) == 32   # (at most 8)
    assert stems.skip_loop(part, bpm, out) == 4
    f0 = stems.skip_render(part, bpm)
    assert stems.skip_render(dict(part, pseed=99), bpm) == f0                         # (a seed alone changes nothing)
    assert stems.skip_render(dict(part, vary=-40), bpm) != f0
    assert sf.info(str(stems.skip_render(dict(part, drift=20), bpm))).frames == 2 * N


def test_the_signatures_carry_the_variations():
    """The strip's part signature (strip._skip_sig, the page's BL.skipSig) changes with a condition, fill, vary,
    drift or the melody's own length, not with a seed alone."""
    from digitalcrate.mix import strip
    a = {"loops": [{"track": 1}], "seq": [0] * 16, "n": 1, "res": 16}
    sig = strip._skip_sig(a)
    assert strip._skip_sig(dict(a, pseed=5)) == sig
    for more in ({"cond": [{"w": 0.5}] + [None] * 15}, {"fill": 4}, {"vary": 10}, {"drift": 5}, {"plen": 4}):
        assert strip._skip_sig(dict(a, **more)) != sig, more


def test_the_server_reads_empty_chops_as_the_page_does():
    """skip_empty (the page's skEmpty): a chop holding only a quiet tail, or nothing, is empty; one with a hit sounds."""
    from digitalcrate.mix.loops import skip_empty
    N = 16 * 2205
    y = np.zeros((2, N), np.float32)
    for c in (0, 4, 9):
        y[:, c * 2205:c * 2205 + 600] = 0.5 * np.sin(np.arange(600) / 3)
    y[:, 12 * 2205:13 * 2205] = 0.0005                                                # (a tail far under the level)
    e = skip_empty(y, "drums", 16)
    assert [c for c in range(16) if not e[c]] == [0, 4, 9]
    assert skip_empty(np.zeros((2, N)), "vocals", 16) == [True] * 16


# ---------- the browser


def _site():
    from test_slicer_tune import vocal_site, vpage   # noqa: F401  (the vocals site, two sung songs in C at 120 bpm)
    return vocal_site, vpage


vocal_site, vpage = _site()
SID = "Object.keys(CRATE.MX.slots).find(k=>CRATE.MX.roles[k]==='skip')"


def slicer(page, vocals=True):
    from conftest import add_track
    add_track(page, "skip")
    page.wait_for_function(f"(()=>{{const id={SID};const p=id&&CRATE.MX.slots[id];return p&&p.loops&&p.loops.length&&p.loops.every(l=>l._buf)&&!p._loading}})()", timeout=60000)
    sid = page.evaluate(SID)
    if page.evaluate("CRATE.MX.on"):
        page.click("#mxplay")
    if vocals:
        page.select_option(f'[data-skfrom="{sid}"]', "vocals")
        page.wait_for_function(f"(()=>{{const p=CRATE.MX.slots['{sid}'];return p&&p.from==='vocals'&&p.loops.length&&p.loops.every(l=>l._buf&&String(l._bk).startsWith('vocals|'))&&!p._loading}})()", timeout=60000)
        if page.evaluate("CRATE.MX.on"):
            page.click("#mxplay")
    page.wait_for_function("!!window.SLICETUNE")
    time.sleep(0.7)   # (saves within 600 ms of each other are one undo step)
    return sid


def slot(page, sid, expr="p"):
    return page.evaluate(f"(()=>{{const p=CRATE.MX.slots['{sid}'];return {expr}}})()")


def click_step(page, sid, k, add=False):
    j = slot(page, sid, f"p.seq[{k}]")
    loc = page.locator(f'[data-skcell="{sid}:{j}:{k}"]')
    if add:
        loc.click(modifiers=["Shift"])
    else:
        loc.click()


def save_gap():
    time.sleep(0.7)


@pytest.mark.ui
def test_the_variations_tab_edits_steps_and_the_track_and_it_all_travels_and_stays(vpage, tmp_path):
    """The Variations tab is on Step Slicer rows only. Its Steps half writes the selected lit steps' conditions (chance,
    plays, effect and its chance), its Track half fill, vary and drift, its die a new seed. A condition travels with its
    chop (a drag, ⌘D), is kept by a deal, repeated by a longer length, undone by ⌘Z and back after a reload."""
    page = vpage
    sid = slicer(page, vocals=False)
    assert page.locator(f'[data-tredit="{sid}:vary"]').count() == 1
    others = page.evaluate(f"CRATE.MX.order.filter(id=>id!=='{sid}'&&CRATE.MX.slots[id])")
    for o in others:
        assert page.locator(f'[data-tredit="{o}:vary"]').count() == 0
    assert page.locator(f'[data-tredit="{sid}:pitch"]').count() == 1
    page.evaluate(f"(()=>{{const p=CRATE.MX.slots['{sid}'];p.seq=p.seq.map((j,s)=>s%4===2?-1:s<8?0:1);CRATE.skSetCond('{sid}',[],null);CRATE.mxSave()}})()")
    page.evaluate(f"CRATE.TR.select('{sid}','vary')")
    page.wait_for_selector("#treditor .skvrail")
    lit = slot(page, sid, "p.seq.filter(j=>j>=0).length")
    sel = f'#treditor [data-skvtgt="{sid}"]'                                                  # (the title picks the target)
    assert page.eval_on_selector(sel, "e=>e.selectedOptions[0].textContent").startswith("All steps")
    assert page.locator("#treditor .sub, #treditor .trpitchpurpose").count() == 0              # (no hint strings)
    save_gap()
    click_step(page, sid, 0)
    click_step(page, sid, 1, add=True)
    assert page.eval_on_selector(sel, "e=>e.selectedOptions[0].textContent") == "2 selected steps"
    assert page.locator('#treditor .skfxrow').count() == 3 and page.locator('#treditor .skfxrow.off').count() == 3   # (every effect a row, off at 0 %)
    page.evaluate(f"CRATE.TR.set('{sid}','skvc_swap',60)")                                    # (Swap chop: as typed into its number)
    page.evaluate(f"CRATE.TR.set('{sid}','skvb_swap',4)")
    page.evaluate(f"CRATE.TR.set('{sid}','skva_swap',2)")
    page.evaluate(f"CRATE.TR.set('{sid}','skvc_stutter',50)")
    page.evaluate(f"CRATE.TR.set('{sid}','skvn',3)")
    want = {"sw": 0.6, "sab": [2, 4], "fx": "stutter", "fw": 0.5, "fxn": 3}
    assert slot(page, sid, "p.cond.slice(0,3)") == [want, want, None]
    page.locator(f'#treditor [data-v="{sid}:skfill"]').focus()
    page.keyboard.press("ArrowUp")
    page.keyboard.press("ArrowUp")
    assert "every 4" in page.locator(f'#treditor [data-v="{sid}:skfill"]').inner_text()
    page.locator(f'#treditor [data-v="{sid}:skvary"]').focus()
    for _ in range(3):
        page.keyboard.press("ArrowUp")
    page.locator(f'#treditor [data-v="{sid}:skdrift"]').focus()
    page.keyboard.press("ArrowUp")
    assert slot(page, sid, "[p.fill,p.vary,p.drift]") == [4, 3, 1]
    seed = slot(page, sid, "p.pseed||1")
    page.click(f'#treditor [data-skvdie="{sid}"]')
    assert slot(page, sid, "p.pseed") != seed
    page.locator("#treditor").screenshot(path=str(tmp_path / "variations-dock.png"))
    # scroll over a lit step outside the selection: its chance alone, 10% at a time
    box = page.locator(f'[data-skcell="{sid}:0:5"]').bounding_box()
    page.mouse.move(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
    page.mouse.wheel(0, 40)
    page.wait_for_function(f"(CRATE.MX.slots['{sid}'].cond||[])[5]&&CRATE.MX.slots['{sid}'].cond[5].w===0.9")
    page.mouse.wheel(0, -40)
    page.wait_for_function(f"!(CRATE.MX.slots['{sid}'].cond||[])[5]")
    # marks at rest: dimmed by the chance, the passes and the stutter, the rule in the tooltip
    c0 = page.locator(f'[data-skcell="{sid}:0:0"]')
    assert "cw" in c0.get_attribute("class") and c0.locator(".skm").inner_text() == "2/4⁞"
    assert "loop 2 of every 4" in c0.get_attribute("title") and "stutters ×3" in c0.get_attribute("title")
    page.locator(f'[data-mxrow="{sid}"]').screenshot(path=str(tmp_path / "variations.png"))
    save_gap()
    # a drag to step 3 (a rest) takes the condition along
    a = page.locator(f'[data-skcell="{sid}:0:1"]').bounding_box()
    b = page.locator(f'[data-skcell="{sid}:0:3"]').bounding_box()
    page.locator(f'[data-skcell="{sid}:0:1"]').click()
    page.mouse.move(a["x"] + a["width"] / 2, a["y"] + a["height"] / 2)
    page.mouse.down()
    page.mouse.move(b["x"] + b["width"] / 2, b["y"] + b["height"] / 2, steps=6)
    page.mouse.up()
    assert slot(page, sid, "[p.seq[1],p.seq[3]]") == [-1, 0] and slot(page, sid, "p.cond[3]") == want and slot(page, sid, "p.cond[1]") is None
    save_gap()
    # ⌘D: steps 0 and 3 copied after their span (4 and 7), conditions too
    page.evaluate(f"CRATE.MX.skSel={{id:'{sid}',steps:new Set([0,3])}}")
    page.locator(f'[data-sklane="{sid}"]').focus()
    page.keyboard.press("Meta+d")
    assert slot(page, sid, "[p.cond[4],p.cond[7]]") == [want, want]
    save_gap()
    # a deal keeps them; a longer length repeats them; ⌘Z takes the length back
    before = slot(page, sid, "JSON.stringify(p.cond)")
    page.evaluate(f"window._old=CRATE.MX.slots['{sid}']")
    page.click(f'[data-mxroll="{sid}"]')
    page.wait_for_function(f"CRATE.MX.slots['{sid}']!==window._old&&CRATE.MX.slots['{sid}'].loops.every(l=>l._buf)&&!CRATE.MX.slots['{sid}']._loading", timeout=60000)
    assert slot(page, sid, "JSON.stringify(p.cond)") == before and slot(page, sid, "[p.fill,p.vary,p.drift]") == [4, 3, 1]
    save_gap()
    set_sknum(page, "sklen", sid, 2)
    page.wait_for_function(f"CRATE.MX.slots['{sid}'].n===2&&!CRATE.MX.slots['{sid}']._loading", timeout=60000)
    assert slot(page, sid, "p.cond.length") == 32 and slot(page, sid, "p.cond[16]") == want
    save_gap()
    page.locator(f'[data-sklane="{sid}"]').focus()
    page.keyboard.press("Meta+z")
    page.wait_for_function(f"(CRATE.MX.slots['{sid}'].n||1)===1", timeout=20000)
    assert slot(page, sid, "JSON.stringify(p.cond)") == before
    saved = json.loads(page.evaluate("CRATE.mxSave()"))["slots"][sid]
    assert saved["cond"][0] == want and saved["fill"] == 4 and saved["vary"] == 3 and saved["drift"] == 1
    save_gap()
    page.reload()
    page.click("#tabM")
    page.wait_for_function(f"!!CRATE.MX.slots['{sid}']", timeout=20000)
    assert slot(page, sid, "JSON.stringify(p.cond)") == before and slot(page, sid, "[p.fill,p.vary,p.drift]") == [4, 3, 1]


@pytest.mark.ui
def test_the_mixer_plays_the_resolved_passes(vpage):
    """Playing, the gate follows each pass as resolved (CRATE.skPass): a missed chance hands its steps to another
    layer that sounds there, never a rest; vary 0 makes no per-pass buffers, vary +100 a different order each pass with
    no empty chop; a stutter or a reverse makes a buffer of its pass. The page resolves as the server does."""
    page = vpage
    sid = slicer(page, vocals=False)
    page.evaluate(f"""(()=>{{const p=CRATE.MX.slots['{sid}'];p.seq=p.seq.map((j,s)=>s<8?0:1);CRATE.mxSave()}})()""")
    em = page.evaluate(f"CRATE.MX.slots['{sid}'].loops.map((l,j)=>CRATE.skEmpty('{sid}',j))")
    page.evaluate(f"CRATE.skSetCond('{sid}',[0,1,2,3,4,5,6,7],{{w:0}})")
    for k in range(6):
        r = page.evaluate(f"CRATE.skPass('{sid}',{k})")
        for s in range(8):
            j = r["seq"][s]
            sounds = [q for q in range(len(em)) if q != 0 and not (em[q] and em[q][s])]
            assert j == (sounds and j) or j == 0 and not sounds
            assert j >= 0
    # the page's passes are the server's: the same resolver input, slicetune.py
    got = page.evaluate(f"(()=>{{const V=CRATE.skPassInput('{sid}');return {{V,passes:[0,1,2,3].map(k=>CRATE.skPass('{sid}',k))}}}})()")
    assert [T.skip_vary(got["V"], k) for k in range(4)] == got["passes"]
    page.evaluate("CRATE.skTune.cuts=0")
    page.click("#mxplay")
    time.sleep(2.5)
    assert page.evaluate("CRATE.skTune.cuts") == 0                                    # (vary 0, no effects: the loops as placed)
    page.evaluate(f"CRATE.skSetTrackVar('{sid}','vary',100)")
    page.wait_for_function("CRATE.skTune.cuts>=2", timeout=10000)
    orders = [page.evaluate(f"CRATE.skPass('{sid}',{k}).orders[1]") for k in range(4)]
    assert len({json.dumps(o) for o in orders}) == 4
    assert all(not em[1] or not em[1][c] for o in orders for c in o)
    page.evaluate(f"CRATE.skSetTrackVar('{sid}','vary',0);CRATE.skSetCond('{sid}',[8,9,10],{{fx:'reverse'}});CRATE.skTune.cuts=0")
    page.wait_for_function("CRATE.skTune.cuts>=1", timeout=10000)
    assert page.evaluate(f"CRATE.skTune.log.filter(x=>x.id==='{sid}'&&x.j===1).slice(-2).every(x=>x.cut)")
    page.click("#mxplay")


@pytest.mark.ui
def test_a_drum_rack_has_the_variations_tab_too(vpage, tmp_path):
    """A drum rack gets the same Variations tab: its Steps card edits every lit hit (each hit's condition on its pad,
    no reverse: a rack's hits are samples), its Movement card the rack's Vary, Drift and Fill; ⌥-scroll over a hit
    steps its chance (scroll alone stays its strength); kept in the mix as saved and undone by ⌘Z."""
    from conftest import add_track
    page = vpage
    add_track(page, "rack")
    rid = page.wait_for_function("Object.keys(CRATE.MX.slots).find(k=>CRATE.MX.roles[k]==='rack'&&CRATE.MX.slots[k]&&Array.isArray(CRATE.MX.slots[k].pads))", timeout=60000).json_value()
    if page.evaluate("CRATE.MX.on"):
        page.click("#mxplay")
    page.evaluate(f"""(()=>{{const p=CRATE.MX.slots['{rid}'];p.pads=[{{sample:'Percussion/kick.wav',name:'kick',kind:'kick',steps:[0,8]}},{{sample:'Percussion/hat.wav',name:'hat',kind:'hat',steps:[2,6,10]}}];p.tall=true;CRATE.mxSave();CRATE.TR.select('{rid}','vary')}})()""")
    page.wait_for_selector("#treditor .skvrail")
    assert page.locator(f'[data-tredit="{rid}:vary"]').count() == 1
    assert page.locator("#treditor [data-dev=steps] .trfxlabel").text_content().startswith("All 5 hits")
    assert page.locator(f'#treditor [data-skvfx="{rid}"] option[value="reverse"]').count() == 0
    time.sleep(0.7)
    page.evaluate(f"CRATE.TR.set('{rid}','skvw',50)")
    page.select_option(f'#treditor [data-skvab="{rid}"]', "1:4")
    page.evaluate(f"CRATE.TR.set('{rid}','skvary',40)")
    pads = page.evaluate(f"CRATE.MX.slots['{rid}'].pads.map(x=>x.cond||null)")
    assert pads[0][0] == {"w": 0.5, "ab": [1, 4]} and pads[1][6] == {"w": 0.5, "ab": [1, 4]} and pads[0][1] is None
    saved = json.loads(page.evaluate("CRATE.mxSave()"))["slots"][rid]
    assert saved["pads"][1]["cond"][10] == {"w": 0.5, "ab": [1, 4]} and saved["vary"] == 40
    cell = page.locator(f'.mxrklane i[data-rkstep="{rid}:0:8"]')
    assert "plays pass 1 of every 4" in cell.get_attribute("title") and cell.locator(".skm").text_content() == "1/4"
    page.locator(f'[data-mxrow="{rid}"]').screenshot(path=str(tmp_path / "rack-variations.png"))
    time.sleep(0.7)   # (saves within 600 ms of each other are one undo step)
    box = cell.bounding_box()
    page.mouse.move(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
    page.keyboard.down("Alt")
    page.mouse.wheel(0, 40)
    page.keyboard.up("Alt")
    page.wait_for_function(f"CRATE.MX.slots['{rid}'].pads[0].cond[8].w===0.4")
    assert page.evaluate(f"CRATE.MX.slots['{rid}'].pads[0].vel||null") in (None, {})        # (its strength as it was)
    time.sleep(0.7)
    page.locator(f'[data-mxrow="{rid}"] .mxrklane').click(position={"x": 2, "y": 2})
    page.keyboard.press("Meta+z")
    page.wait_for_function(f"(CRATE.MX.slots['{rid}'].pads[0].cond||[])[8]?.w===0.5", timeout=10000)


def test_a_playing_slicers_variations_change_what_plays_on_the_next_pass(vpage):
    """A playing Step Slicer: Reverse 100 % on every step (the track's rule) → the next passes play cut and reversed;
    Stutter on a selected step → that step's pass has it; Reverse back to 0 → the passes after play plain again."""
    page = vpage
    sid = slicer(page, vocals=False)
    page.evaluate("CRATE.MX.on||CRATE.mxPlay(true)")
    page.evaluate(f"CRATE.TR.select('{sid}','vary')")
    page.wait_for_selector("#treditor .skvrail")
    page.wait_for_timeout(600)
    n0 = page.evaluate("CRATE.skTune.log.length")
    page.evaluate(f"CRATE.TR.set('{sid}','skvc_reverse',100)")
    assert page.evaluate(f"CRATE.MX.slots['{sid}'].acond") == {"fx": "reverse"}
    page.wait_for_function(f"CRATE.skTune.log.slice({n0}).some(x=>x.id==='{sid}'&&x.cut)", timeout=8000)   # (the next pass: cut)
    fx = page.evaluate(f"CRATE.skPass('{sid}',1).fx")
    assert any(f and f.get("fx") == "reverse" for f in fx)
    k = page.evaluate(f"CRATE.MX.slots['{sid}'].seq.findIndex(j=>j>=0)")
    click_step(page, sid, k)
    page.evaluate(f"CRATE.TR.set('{sid}','skvc_stutter',100)")
    f0 = page.evaluate(f"CRATE.skPass('{sid}',1).fx[{k}]")
    assert f0 and f0["fx"] == "multi" and {x["fx"] for x in f0["list"]} == {"reverse", "stutter"}
    page.keyboard.press("Escape")
    page.evaluate(f"CRATE.skSetCond('{sid}',[{k}],null)")
    page.evaluate(f"CRATE.TR.set('{sid}','skvc_reverse',0)")
    assert not page.evaluate(f"CRATE.MX.slots['{sid}'].acond")
    page.wait_for_function(f"(CRATE.MX.slots['{sid}']._sk||[]).length&&(CRATE.MX.slots['{sid}']._sk||[]).every(e=>!e.passes)", timeout=8000)   # (plain again)


def test_the_server_plays_a_slicers_track_rule_and_its_effect_rows(tmp_path, monkeypatch, stems_scratch):
    """The track's rule (acond: Reverse 100 % on every step) renders reversed on the server and keys the strip; at 0 it
    is gone and the render is as before."""
    import soundfile as sf
    from digitalcrate.mix import strip as S
    stems, part, wavs, made, bpm = _env(tmp_path, monkeypatch, stems_scratch)
    out = tmp_path / "r.wav"
    p = dict(part, seq=[0] * 16)
    stems.skip_loop(p, bpm, out)
    plain = sf.read(str(out), dtype="float32")[0].T
    rev = dict(p, acond={"fx": [{"fx": "reverse"}]})
    stems.skip_loop(rev, bpm, out)
    y = sf.read(str(out), dtype="float32")[0].T
    assert not np.allclose(y[:, :plain.shape[1]], plain, atol=1e-4)
    assert stems.skip_render(rev, bpm) != stems.skip_render(p, bpm) and S._skip_sig(rev) != S._skip_sig(p)
