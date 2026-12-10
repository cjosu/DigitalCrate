"""The Vocal Chopper on the server (mix/vchop.py): its material (each vocal loop's empty parts cut out, the sounding
bits of every loop joined into one strip, chops proposed at its syllables), its passes (the page's chopPass and
chopNote, run here under JavaScriptCore's jsc against their numpy twins), its cycle rendered as audio (the play strip,
a bounce) and as chops for Live."""
import json
import random

import numpy as np
import pytest

from conftest import SR
from digitalcrate.mix import slicetune as T
from digitalcrate.mix import vchop as V
from test_slicer_variations import needs_jsc, run_js

BPM = 120
N = int(round(4 * 60 / BPM * SR))   # (a bar at 120: 2 s)
STEP = N // 16
NOTES = {1: (57, 60, 62, 64), 2: (67, 69, 71, 72)}   # (each loop sings four syllables, each its own note)


def test_only_empty_stretches_are_cut():
    """sung_spans: a stretch 30 dB under the loop's loud level (its residue, -45 dBFS here) or silent for 150 ms or more
    goes (25 ms kept either side of what is sung, the loop's silent start and end too); a short pause, a quiet syllable
    (-25 dB) and a tail stay; what is cut is quiet."""
    t = np.arange(SR * 3) / SR
    rnd = np.random.default_rng(0)
    y = np.zeros((2, len(t)), np.float32)
    y[:, (t >= .95) & (t < 1.5)] = 10 ** (-45 / 20) * rnd.standard_normal(int(np.sum((t >= .95) & (t < 1.5))))   # (residue)
    for a, b, amp in ((.2, .8, .3), (.85, .95, .3 * 10 ** (-25 / 20)), (1.5, 2.0, .3), (2.1, 2.5, .3)):
        i = (t >= a) & (t < b)
        y[:, i] = amp * np.sin(2 * np.pi * 220 * t[i])
    sp = [[round(a / SR, 3), round(b / SR, 3)] for a, b in V.sung_spans(y)]
    want = [[0.175, 0.975], [1.475, 2.525]]
    assert len(sp) == 2 and all(abs(x - y_) < 0.021 for u, v in zip(sp, want) for x, y_ in zip(u, v)), sp
    keep = np.zeros(y.shape[1], bool)
    for a, b in V.sung_spans(y):
        keep[a:b] = True
    gone = y[:, ~keep]
    assert 10 * np.log10(np.mean(gone ** 2) + 1e-20) <= -40                              # (nothing sung was cut)


def sung_loop(notes, on=(1, 4), seed=0):
    """A bar of a sung-like line: a syllable (six harmonics, a little vibrato) on each quarter's steps on[0]..on[1], its
    own note, silence between them."""
    t = np.arange(N) / SR
    y = np.zeros(N, np.float32)
    for q, m in enumerate(notes):
        a, b = (4 * q + on[0]) * STEP, (4 * q + on[1]) * STEP
        hz = 440 * 2 ** ((m - 69) / 12) * 2 ** (0.15 * np.sin(2 * np.pi * 5.5 * t[a:b]) / 12)
        ph = 2 * np.pi * np.cumsum(hz) / SR
        env = np.minimum(1, np.minimum(np.arange(b - a), np.arange(b - a)[::-1]) / (0.01 * SR))
        y[a:b] = (0.25 * env * sum(np.sin(h * ph) / h for h in range(1, 7))).astype(np.float32)
    return np.stack([y, y])


@pytest.fixture
def vc(tmp_path, monkeypatch, stems_scratch):
    """Two 1-bar vocal loops standing in for the vocals renders (four syllables each, silence between) -> (stems, part)"""
    import soundfile as sf
    from digitalcrate.mix import loops as L
    stems = stems_scratch
    wavs = {}
    for track, notes in NOTES.items():
        wavs[track] = sung_loop(notes)
        sf.write(str(tmp_path / f"v{track}.wav"), wavs[track].T, SR, subtype="FLOAT")
    made = []

    def fake(track, stem, bar0, n, bpm_, semis=0, k=1, **kw):
        made.append((track, stem))
        if track not in wavs:
            raise FileNotFoundError(track)
        return tmp_path / f"v{track}.wav"
    monkeypatch.setattr(L, "render", fake)

    def bars(track, bar0, n):   # (a chopper reads a song's bars as they are: here, the loop, a bar of 2 s)
        made.append((track, "vocals"))
        if track not in wavs:
            raise FileNotFoundError(track)
        return wavs[track].astype(np.float32), N / SR
    monkeypatch.setattr(V, "_vocal_bars", bars)
    monkeypatch.setattr(L.core, "CACHE", tmp_path / "cache")
    part = dict(stem="skip", **{"from": "vocals"}, loops=[dict(track=1, bar0=4, n=1, k=1), dict(track=2, bar0=8, n=1, k=1)],
                seq=[-1] * 16, res=16, n=1, artist="A", title="T")
    return stems, part, wavs, made


def test_the_material_joins_each_loops_sounding_bits_with_no_long_silence(vc):
    stems, part, wavs, made = vc
    m = V.material(part["loops"], 1, 16, BPM)
    assert {t for t, s in made} == {1, 2} and all(s == "vocals" for t, s in made)
    import soundfile as sf
    y, sr = sf.read(m["file"], dtype="float32", always_2d=True)
    y = y.T
    assert sr == SR and y.shape[1] == round(m["dur"] * SR)
    # 2 loops x 4 syllables with a step's pause between (kept: only a silence over 0.2 s is cut), from the first
    # syllable (step 1) to the loop's end (the last ends there) with 30 ms before: the loop's silent start cut
    assert abs(y.shape[1] - 2 * (15 * STEP + int(0.03 * SR))) < 2 * int(0.02 * SR)
    # its bits: each loop's in its order, end to end, the loop they came from marked
    assert [b[0] for b in m["bits"]] == [0, 1]
    assert all(abs(b[6] - c[5]) < 1e-4 for b, c in zip(m["bits"], m["bits"][1:]))
    assert m["bits"][0][5] == 0 and abs(m["bits"][-1][6] - m["dur"]) < 1e-3
    # chops: fractions in order inside 0..1, one at least per syllable, their notes the sung ones
    ch = m["chops"]
    assert ch and all(0 <= a < b <= 1 for a, b in ch) and all(x[1] <= y_[0] + 1e-9 for x, y_ in zip(ch, ch[1:]))
    assert len(ch) == V.VC_PROPOSE                                                     # (the best five, spread over it)
    sung = [n for n in m["notes"] if n is not None]
    assert len(sung) >= 4 and all(min(abs(n - x) for x in NOTES[1] + NOTES[2]) < 0.6 for n in sung), m["notes"]
    # the page's own rule gives the same notes from the contour it is sent
    M = y.shape[1]
    for (a, b), n in zip(ch, m["notes"]):
        s = V.chop_sung(m["f0"], m["hop"], a, b, M)
        assert (s is None) == (n is None) and (s is None or abs(s - n) < 0.15), (s, n)
    # cached: the same loops, the same file, nothing rendered again
    k = len(made)
    assert V.material(part["loops"], 1, 16, BPM)["file"] == m["file"] and len(made) == k


def test_nothing_sung_is_a_plain_error(vc, tmp_path, monkeypatch):
    stems, part, wavs, made = vc
    import soundfile as sf
    wavs[1] = np.zeros((2, N), np.float32)   # (a song's bars with nothing sung in them)
    with pytest.raises(ValueError, match="nothing sung"):
        V.material([dict(track=1, bar0=0, n=1, k=1)], 1, 16, 100)


def chop_cases(n, rnd):
    out = []
    for _ in range(n):
        cyc = rnd.choice([8, 16, 32])
        cnt = rnd.randint(1, 12)
        seq = [rnd.choice([-1] + list(range(cnt))) for _ in range(cyc)]
        cond = [rnd.choice([None, None, {"w": rnd.choice([0, .3, .7])}, {"ab": list(rnd.choice(T.SKIP_PLAYS))},
                            {"ab": rnd.choice(["fill", "nofill"])}, {"fx": rnd.choice(["stutter", "reverse", "repeat"]), "fw": .5, "fxn": 3}])
                if seq[s] >= 0 else None for s in range(cyc)]
        out.append({"seq": seq, "cond": T.skip_conds(cond, cyc), "count": cnt, "fill": rnd.choice([0, 2, 4, 8]),
                    **({"nst": [rnd.choice([0, 1]) for _ in range(cyc)]} if rnd.random() < 0.5 else {}),
                    "vary": rnd.choice([0, -100, -40, 30, 100]), "drift": rnd.choice([0, 10, 50]), "seed": rnd.randint(1, 2 ** 31 - 2)})
    return out


@needs_jsc
def test_the_page_and_the_server_resolve_a_choppers_passes_alike(tmp_path):
    cases = chop_cases(60, random.Random(11))
    passes = [0, 1, 2, 3, 7, 40]
    js = json.loads(run_js(tmp_path, "print(JSON.stringify(D.cases.map(c=>D.passes.map(k=>{const r=S.chopPass(c,k);return [r.seq,r.fx,S.chopRuns(r.seq,r.fx)]}))))",
                           cases=cases, passes=passes))
    for c, got in zip(cases, js):
        for k, (seq, fx, runs) in zip(passes, got):
            r = V.chop_pass(c, k)
            assert r["seq"] == seq and r["fx"] == fx, (c, k)
            assert V.chop_runs(r["seq"], r["fx"]) == runs


@needs_jsc
def test_the_page_and_the_server_sing_a_hit_alike(tmp_path):
    rnd = random.Random(5)
    keys = ["C", "Am", "F#m", "Bb", "E minor", "Db major", "", "x"]
    cases = [[rnd.choice([None, round(rnd.uniform(45, 80), 2)]), rnd.choice([None, rnd.randint(-7, 14)]), rnd.randint(-24, 24),
              rnd.choice(keys), rnd.choice([True, False])] for _ in range(300)]
    js = json.loads(run_js(tmp_path, "print(JSON.stringify(D.cases.map(([s,m,w,k,t])=>{const K=S.keyOf(k);return [K,S.chopNote(s,m,w,K,t)]})))", cases=cases))
    for (s, m, w, k, t), (K, note) in zip(cases, js):
        assert V.key_of(k) == K, k
        got = V.chop_note(s, m, w, V.key_of(k), t)
        assert (got["tgt"] is None) == (note["tgt"] is None) and (got["tgt"] is None or abs(got["tgt"] - note["tgt"]) < 1e-9)
        assert abs(got["shift"] - note["shift"]) < 1e-9, (s, m, w, k, t, got, note)


def test_a_missed_chance_plays_another_chop_never_a_rest():
    seq = [s % 4 for s in range(16)]
    c = {"seq": seq, "cond": T.skip_conds([{"w": 0}] * 16, 16), "count": 4, "fill": 0, "vary": 0, "drift": 0, "seed": 9}
    for k in range(6):
        r = V.chop_pass(c, k)
        assert all(j >= 0 for j in r["seq"]) and all(j != seq[s] for s, j in enumerate(r["seq"]))
    # Vary changes chops, never to one that is not there; drift moves the density
    v = V.chop_pass(dict(c, cond=None, vary=100), 3)["seq"]
    assert v != seq and set(v) <= set(range(4))
    d = [sum(j >= 0 for j in V.chop_pass(dict(c, cond=None, drift=50, seq=[j if s % 2 else -1 for s, j in enumerate(seq)]), k)["seq"]) for k in range(12)]
    assert len(set(d)) > 1


def test_a_hit_is_snapped_into_the_key_and_the_wheel_spans_two_octaves():   # (chop_note's wheel: the Live set's start of a bent hit)
    K = V.key_of("C")
    assert V.chop_note(61.3, None, 0, K, True) == {"tgt": 62, "shift": 0.7}           # (sung a little sharp of C#: D, the nearer)
    assert V.chop_note(61.0, None, 0, K, True)["tgt"] == 60                            # (a tie between C and D: the lower)
    for w in (-24, -12, -1, 0, 5, 24):
        n = V.chop_note(60.2, None, w, K, True)
        assert (n["tgt"] - 0) % 12 in V.VC_SCALE["major"] and abs(n["tgt"] - (60.2 + w)) <= 1
    assert V.chop_note(60.2, None, 24, K, True)["tgt"] == 84 and V.chop_note(60.2, None, -24, K, True)["tgt"] == 36
    assert V.chop_note(60.2, None, 7, K, False) == {"tgt": None, "shift": 7}           # (Tune off: tape-style, the wheel as it is)
    assert V.chop_note(None, None, -5, K, True) == {"tgt": None, "shift": -5}         # (unpitched: moved, not tuned)
    assert V.chop_note(63.0, 7, 0, K, True)["tgt"] == 67                               # (a melody note in the chop's own register)
    assert V.key_of("F#m") == {"root": 6, "minor": True} and V.key_of("") is None


def _energy(y, a, b):
    return float(np.sqrt(np.mean(y[:, a:b] ** 2))) if b > a else 0.0


def test_a_choppers_cycle_plays_its_hits_where_the_line_has_them(vc, tmp_path):
    import soundfile as sf
    stems, part, wavs, made = vc
    m = V.material(part["loops"], 1, 16, BPM)
    seq = [-1] * 16
    j0 = next(j for j, n_ in enumerate(m["notes"]) if n_ is not None and round(n_) % 12 not in (0, 1, 3, 5, 6, 8, 10))   # (a chop sung on a note C has and D♭ hasn't)
    for s in (0, 1, 2, 8, 9, 10):
        seq[s] = j0 if s < 8 else (j0 + 2) % len(m["chops"])
    p = dict(part, seq=seq, key="C")
    out = tmp_path / "c.wav"
    assert stems.skip_loop(p, BPM, out) == 4
    y = sf.read(str(out), dtype="float32")[0].T
    assert y.shape == (2, N)
    ch = m["chops"]
    L0 = (ch[j0][1] - ch[j0][0]) * m["dur"] * SR
    assert _energy(y, 200, int(min(L0, 3 * STEP)) - 200) > 0.02                         # (the hit on step 0)
    assert _energy(y, 4 * STEP + 200, 8 * STEP - 200) < 1e-4                            # (rests: silence)
    assert _energy(y, 8 * STEP + 200, 9 * STEP) > 0.02
    # its notes: in C (chop 0 sung on A3, in C major already: it stays; a key change re-tunes it)
    f1 = stems.skip_render(p, BPM)
    f2 = stems.skip_render(dict(p, key="Db"), BPM, key="Db")
    assert f1 != f2
    y2 = sf.read(str(f2), dtype="float32")[0].T
    assert not np.allclose(y[:, :3 * STEP], y2[:, :3 * STEP], atol=1e-3)
    # its chops, wheel and Tune are part of what it plays
    assert stems.skip_render(dict(p, wheel=5), BPM) != f1
    assert stems.skip_render(dict(p, autotune=False), BPM) != f1
    assert stems.skip_render(dict(p, chops=[[0.0, 0.1]] + ch[1:]), BPM) != f1
    assert stems.skip_render(dict(p, pseed=5), BPM) == f1                            # (a seed alone changes nothing)


def test_a_choppers_passes_render_as_one_loop(vc, tmp_path):
    import soundfile as sf
    stems, part, wavs, made = vc
    seq = [0] * 4 + [1] * 4 + [2] * 4 + [3] * 4
    out = tmp_path / "p.wav"
    assert stems.skip_loop(dict(part, seq=seq, cond=[{"ab": [1, 4]}] + [None] * 15), BPM, out) == 16
    assert sf.info(str(out)).frames == 4 * N
    assert stems.skip_loop(dict(part, seq=seq, vary=100), BPM, out) == 8
    if V.VC_RECORD:   # (Record shelved: a saved take is not played)
        assert stems.skip_loop(dict(part, seq=seq, wauto=[3] * 32, plen=2), BPM, out) == 8   # (the wheel's take: 2 bars)
    assert stems.skip_loop(dict(part, seq=seq), BPM, out) == 4


def test_a_hit_lasts_its_note_at_its_accent_and_a_saved_gate_or_octave_is_not_read(vc, tmp_path):
    """A hit sounds for its whole note (its run of steps); an accent changes its level only. A gate or an octave a
    chopper saved before is not read: it renders as without them."""
    import soundfile as sf
    stems, part, wavs, made = vc
    seq = [0, 0, 0, -1] + [-1] * 12
    out = tmp_path / "f.wav"
    stems.skip_loop(dict(part, seq=seq), BPM, out)
    a = sf.read(str(out), dtype="float32")[0].T
    assert _energy(a, 2 * STEP, 3 * STEP - 300) > 1e-4                                   # (the third step still sounds)
    stems.skip_loop(dict(part, seq=seq, glen=[0] * 16, oct=[12] * 16), BPM, out)
    assert np.array_equal(sf.read(str(out), dtype="float32")[0].T, a)
    stems.skip_loop(dict(part, seq=seq, acc=[0] * 16, accAmt=100), BPM, out)
    q = sf.read(str(out), dtype="float32")[0].T
    assert np.allclose(q[:, 300:STEP], a[:, 300:STEP] * 0.4, atol=1e-4)               # (unaccented: 100 - 60)


def test_the_wheel_bends_a_hit_from_the_keys_note_to_the_keys_note():
    """chop_bend (slicetune.js chopBend): a tuned hit bent by the wheel lands on the key's notes only (C major: from E,
    +1 is F, +2 F again, +3 G); Tune off or unpitched, whole semitones."""
    K = V.key_of("C")
    assert [V.chop_bend(64, w, K, True) for w in range(0, 8)] == [0, 1, 1, 3, 3, 5, 5, 7]
    assert all((64 + V.chop_bend(64, w, K, True)) % 12 in (0, 2, 4, 5, 7, 9, 11) for w in range(-12, 13))
    assert V.chop_bend(64, 2.6, K, False) == 3 and V.chop_bend(None, -5, K, True) == -5


def test_a_drum_slicer_hashes_as_before(tmp_path, monkeypatch, stems_scratch):
    """A regression guard: the chopper's fields never reach a slicer of another stem's render key."""
    import hashlib
    from test_units import _skip_env
    stems, part, wavs, made, bpm = _skip_env(tmp_path, monkeypatch, stems_scratch)
    f = stems.skip_render(part, bpm)
    q = {"from": "drums", "loops": [dict(track=1, bar0=4.0, n=1, k=1, semis=None), dict(track=2, bar0=8.0, n=1, k=1, semis=None)],
         "seq": [0] * 16, "res": 16, "n": 1}
    from digitalcrate.mix.loops import _skip_shape
    n, res, loops, seq, frm = _skip_shape(part)
    q = {"from": frm, "loops": loops, "seq": seq, "res": res, "n": n}
    h = hashlib.sha1(json.dumps([q, float(bpm)], sort_keys=True, default=str).encode()).hexdigest()[:16]
    assert f.name == f"sk-{h}.wav"
    assert stems.skip_render(dict(part, chops=[[0, .5]], wheel=3, autotune=False), bpm) == f


def test_a_chopper_goes_to_live_as_chops_and_its_notes(vc, tmp_path):
    from digitalcrate.mix import slicer_live as SL
    stems, part, wavs, made = vc
    seq = [0, 0, 1, -1, 2, 2, 2, 2, -1, 3, -1, -1, 0, 0, 0, 0]
    reg = dict(pads=[], keys={})
    parts = tmp_path / "parts"
    parts.mkdir()
    p = dict(part, seq=seq, key="C", cond=[None, None, {"fx": "reverse"}] + [None] * 13, acc=[1] + [0] * 15)
    notes, beats = SL.build(p, BPM, parts, reg, tmp_path, key="C")
    assert beats == 8                                                                  # (an effect: 2 passes)
    assert [round(t * 4) for t, *_ in notes] == [0, 2, 4, 9, 12, 16, 18, 20, 25, 28]   # (a note a hit, on its step)
    assert [round(d * 4 / 0.98) for _, _, d, *_ in notes][:5] == [2, 1, 4, 1, 4]       # (its run's length)
    assert notes[0][3] > notes[1][3]                                                   # (the accent)
    names = [x["name"] for x in reg["pads"]]
    assert all(n.startswith("chop ") for n in names) and any(n.endswith(" rev") for n in names), names
    assert not any("rack" in n.lower() or "drum" in n.lower() for n in names)
    assert list(parts.glob("Chopper - *.wav"))


def test_the_page_and_the_server_bend_a_hit_alike(tmp_path):
    """The wheel's bend on a hit, page (slicetune.js chopBend) and server (chop_bend), for any note, wheel, key and Tune."""
    rnd = random.Random(9)
    keys = ["C", "Am", "F#m", "Bb", "E minor", "", "x"]
    cases = [[rnd.choice([None, rnd.randint(45, 80)]), rnd.choice([rnd.randint(-12, 12), round(rnd.uniform(-12, 12), 2)]), rnd.choice(keys), rnd.choice([True, False])] for _ in range(300)]
    js = json.loads(run_js(tmp_path, "print(JSON.stringify(D.cases.map(([n,w,k,t])=>S.chopBend(n,w,S.keyOf(k),t))))", cases=cases))
    for (n, w, k, t), b in zip(cases, js):
        assert V.chop_bend(n, w, V.key_of(k), t) == b, (n, w, k, t)


@pytest.mark.skipif(not V.VC_RECORD, reason="Record is shelved (VC_RECORD)")
def test_a_recorded_bend_steps_the_hit_in_key_on_the_server(vc, tmp_path):
    """Record's line under a long hit: the plan bends it a step at a time (chop_bend of the line there, from its own
    note), and the render reads it faster where it is bent up, gliding between; without a line, as it is."""
    stems, part, wavs, made = vc
    pl = V.chop_plan(dict(part, seq=[0] * 4 + [-1] * 12, wauto=[0, 0, 9, 7] + [None] * 12, autotune=False), BPM)
    h = next(h for h in pl["hits"] if h["s0"] == 0)
    assert h["bend"] == [0, 0, 7, 7] and h["note0"] == h["note"]                           # (the bend at most 7 semitones)
    t = np.arange(4000) / 44100
    z = np.stack([np.sin(2 * np.pi * 441 * t)] * 2).astype(np.float32)
    y = V.bend_read(z, 4000, [0, 12], 1000)
    assert y.shape[1] < 4000                                                             # (read faster: it runs out sooner)
    zc = lambda x: int(np.sum(np.diff(np.sign(x)) != 0))
    assert abs(zc(y[0, 1100:1900]) / zc(y[0, 100:900]) - 2) < 0.1                        # (an octave up, from its step)
    assert np.allclose(V.bend_read(z, 3000, [0, 0, 0], 1000), z[:, :3000], atol=1e-6)


def test_a_chopper_plays_a_saved_stutter_plain(vc, tmp_path):
    """A chopper has no stutter: a step that had one saved renders as a plain hit (a reverse still reverses)."""
    import soundfile as sf
    stems, part, wavs, made = vc
    seq = [0, 0, 0, -1] + [-1] * 12
    out = tmp_path / "s.wav"
    stems.skip_loop(dict(part, seq=seq), BPM, out)
    a = sf.read(str(out), dtype="float32")[0]
    stems.skip_loop(dict(part, seq=seq, cond=[{"fx": "stutter", "fxn": 4}] + [None] * 15), BPM, out)
    b = sf.read(str(out), dtype="float32")[0]
    assert np.allclose(a, b[:len(a)], atol=1e-6)                                         # (its first pass: as plain)
    stems.skip_loop(dict(part, seq=seq, cond=[{"fx": "reverse"}] + [None] * 15), BPM, out)
    assert not np.allclose(a, sf.read(str(out), dtype="float32")[0][:len(a)], atol=1e-3)


def test_the_tune_cards_strength_and_glide_reach_the_render(vc, tmp_path):
    """The Tune card's numbers: Strength 0 renders as Tune off (as sung), under 100 % a part of the way; Glide slides
    a recorded bend's steps (bend_read) where 0 steps hard."""
    import soundfile as sf
    stems, part, wavs, made = vc
    seq = [0, 0, 0, -1, 1, 1, -1, -1] + [-1] * 8
    out = tmp_path / "t.wav"
    stems.skip_loop(dict(part, seq=seq, key="C", tune={"amt": 0, "spd": 0}), BPM, out)
    a = sf.read(str(out), dtype="float32")[0]
    stems.skip_loop(dict(part, seq=seq, key="C", autotune=False), BPM, out)
    assert np.allclose(a, sf.read(str(out), dtype="float32")[0], atol=1e-6)
    assert V.tune_of({"tune": {"amt": 0.5, "spd": 80}}) == (True, 0.5, 80.0) and V.tune_of({"tune": {"off": True}})[0] is False
    t = np.arange(6000) / 44100
    z = np.stack([np.sin(2 * np.pi * 441 * t)] * 2).astype(np.float32)
    hard, soft = V.bend_read(z, 3000, [0, 7], 1000), V.bend_read(z, 3000, [0, 7], 1000, 0.02)
    assert not np.allclose(hard[:, 1000:1400], soft[:, 1000:1400], atol=1e-3) and np.allclose(hard[:, :1000], soft[:, :1000])


def test_a_songs_note_is_octave_robust_and_a_chop_is_read_in_its_songs_octave():
    """song_median: a quarter of the frames doubled (the tracker an octave up) does not move the song's note;
    chop_fold: a chop detected an octave (or two) off reads within 6 semitones of it, and says what it took off."""
    rnd = np.random.default_rng(1)
    z = list(60 + rnd.normal(0, 1.5, 300)) + list(72 + rnd.normal(0, 1.5, 100))
    assert abs(V.song_median(z) - 60) < 0.5 and V.song_median([60, 61]) is None
    assert V.chop_fold(72.3, 60) == (60.3, 12) and V.chop_fold(36.2, 60.4) == (60.2, -24)
    assert V.chop_fold(65.5, 60) == (65.5, 0) and V.chop_fold(None, 60) == (None, 0) and V.chop_fold(70, None) == (70, 0)


def spread_cases(rnd, n=300):
    keys = ["C", "Am", "F#m", "Bb", "E minor", "Db major", "", "x"]
    return [[[rnd.choice([None, round(rnd.uniform(40, 84), 2), round(rnd.uniform(40, 84), 2)]) for _ in range(rnd.randint(1, 20))],
             rnd.choice(keys)] for _ in range(n)]


def test_the_spread_moves_a_chop_at_most_six_semitones_in_key_and_unlike_its_neighbour():
    sc = {False: V.VC_SCALE["major"], True: V.VC_SCALE["minor"]}
    for sung, k in spread_cases(random.Random(4)):
        K, out = V.key_of(k), V.chop_spread(sung, V.key_of(k))
        assert len(out) == len(sung)
        for j, (s, t) in enumerate(zip(sung, out)):
            if s is None or not K:
                assert t is None
                continue
            assert abs(t - s) <= 6 and (t - K["root"]) % 12 in sc[K["minor"]], (s, t, k)
            if j and out[j - 1] is not None:
                assert t != out[j - 1], (sung, out, k)   # (seven degrees: one always differs)


@needs_jsc
def test_the_page_and_the_server_spread_alike(tmp_path):
    cases = spread_cases(random.Random(9), 200)
    js = json.loads(run_js(tmp_path, "print(JSON.stringify(D.cases.map(([s,k])=>S.chopSpread(s,S.keyOf(k)))))", cases=cases))
    for (sung, k), got in zip(cases, js):
        assert V.chop_spread(sung, V.key_of(k)) == got, (sung, k)


def _pitch(z, sr=SR):
    """The note (MIDI) a steady harmonic tone sounds: its autocorrelation's first peak, 60-1000 Hz."""
    x = z.mean(0).astype(np.float64)
    x = x[len(x) // 4: len(x) * 3 // 4]
    x = x - x.mean()
    r = np.correlate(x, x, "full")[len(x) - 1:]
    lo, hi = int(sr / 1000), int(sr / 60)
    lag = lo + int(np.argmax(r[lo:hi]))
    return 69 + 12 * np.log2(sr / lag / 440)


def test_a_chop_the_tracker_doubled_is_tuned_in_its_songs_octave(vc, monkeypatch, tmp_path):
    """A chop whose whole contour the tracker read an octave up (the bug: that chop then baked an octave from its
    neighbours): its note is folded to its song's (within 6 semitones), its contour read the same way, so the bake
    sings the spread note in the voice's own register; every automatic move is at most 6 semitones."""
    stems, part, wavs, made = vc
    real = V.material(part["loops"], 1, 16, BPM)
    ch, M = real["chops"], round(real["dur"] * SR)
    j = next(i for i, (a, b) in enumerate(ch) if real["notes"][i] is not None and abs(real["notes"][i] - 62) < 0.6)
    f0 = list(real["f0"])
    a, b = ch[j]
    for i in range(max(0, int(a * real["dur"] / real["hop"]) - 1), min(len(f0), int(np.ceil(b * real["dur"] / real["hop"])) + 1)):
        f0[i] = f0[i] * 2 if f0[i] > 0 else 0   # (the tracker an octave up over that whole chop)
    bad = dict(real, f0=f0)
    assert abs(V.chop_sung(f0, real["hop"], a, b, M) - 74) < 0.6
    monkeypatch.setattr(V, "material", lambda *x, **k: bad)
    K = V.key_of("C")
    sung = [V.chop_fold(V.chop_sung(f0, real["hop"], x, y, M), real["lmed"][0 if x * real["dur"] < real["bits"][0][6] else 1])[0] for x, y in ch]
    ctgt = V.chop_spread(sung, K)
    seq = [i % len(ch) for i in range(16)]
    pl = V.chop_plan(dict(part, chops=ch, seq=seq, key="C", ctgt=ctgt), BPM, None, "C")
    assert abs(pl["sung"][j] - 62) < 0.6
    hits = [h for h in pl["hits"] if h["note"]["tgt"] is not None]
    assert hits and all(abs(h["note"]["tgt"] - h["sung"]) <= 6 for h in hits)
    h = next(h for h in hits if h["j"] == j)
    assert h["note"].get("oct") == 12 and abs(h["note"]["tgt"] - 62) <= 6
    z = V.chop_audio({}, pl["mat"], pl["f0"], pl["hop"], h["A"], h["B"], h["note"], pl["mode"])
    assert abs(_pitch(z) - h["note"]["tgt"]) < 0.7, (_pitch(z), h["note"])   # (sung on its note, not an octave under it)


def test_a_chopper_cleared_by_hand_plays_nothing_and_says_so_in_its_hash(vc, tmp_path):
    import soundfile as sf
    stems, part, wavs, made = vc
    out = tmp_path / "c.wav"
    seq = [0, 1, 2, 3] * 4
    assert V.chop_plan(dict(part, seq=seq, handChops=True), BPM)["hits"] == []
    stems.skip_loop(dict(part, seq=seq, handChops=True), BPM, out)
    assert np.abs(sf.read(str(out), dtype="float32")[0]).max() < 1e-6
    assert V.chopper_fields(dict(part, handChops=True))["handChops"] is True and "handChops" not in V.chopper_fields(part)


@needs_jsc
def test_the_page_and_the_server_glide_alike(tmp_path):
    rnd = random.Random(12)
    keys = ["C", "Am", "F#m", "Bb", "", "x"]
    cases = [[rnd.choice([None, round(rnd.uniform(45, 80), 2)]), rnd.randint(-12, 12), rnd.choice(keys), rnd.choice([True, False])] for _ in range(300)]
    js = json.loads(run_js(tmp_path, "print(JSON.stringify(D.cases.map(([t,d,k,u])=>S.chopGlide(t,d,S.keyOf(k),u))))", cases=cases))
    for (t, d, k, u), got in zip(cases, js):
        assert [round(x, 6) for x in V.chop_glide(t, d, V.key_of(k), u)] == [round(x, 6) for x in got], (t, d, k, u)


def test_a_glide_steps_through_the_keys_notes_over_its_hit(vc, tmp_path):
    """A step with the glide effect (down 7, the default): its hit's bend is a staircase from its note, each step a
    note of the key (C major), down to the key's note nearest 7 under it; rendered, its end sounds there."""
    stems, part, wavs, made = vc
    seq = [0] * 8 + [-1] * 8
    cond = [{"fx": "glide", "fw": 1, "gd": -7}] + [None] * 15
    pl = V.chop_plan(dict(part, seq=seq, cond=cond, key="C"), BPM, None, "C")
    h = next(h for h in pl["hits"] if h["s0"] == 0)
    assert h["gsteps"] == len(h["bend"]) > 2 and h["fx"] is None
    t0 = h["note"]["tgt"]
    assert t0 is not None and all((t0 + b) % 12 in (0, 2, 4, 5, 7, 9, 11) for b in h["bend"])
    assert all(b > c for b, c in zip(h["bend"], h["bend"][1:])) and t0 + h["bend"][-1] == V.chop_snap(t0 - 7, V.key_of("C"))


def test_a_hit_stops_at_its_notes_end_or_its_chops_whichever_is_first_never_on_a_step():
    """hit_audio: a chop 0.37 steps longer than its 2-step note stops at the note's end; a 4-step note on a chop 1.3
    steps long stops where the chop's audio does, its tail kept (only its last 5 ms faded)."""
    step = STEP
    t = np.arange(int(2.37 * step)) / SR
    z = np.stack([0.3 * np.sin(2 * np.pi * 220 * t)] * 2).astype(np.float32)
    y = V.hit_audio(z, 2 * step, None)
    assert y.shape[1] == 2 * step
    z13 = z[:, :int(1.3 * step)]
    y = V.hit_audio(z13, 4 * step, None)
    assert y.shape[1] == z13.shape[1]                                                     # (its audio's end, not a step's)
    tail = y[:, -int(0.02 * SR):]
    assert 10 * np.log10(np.mean(tail ** 2)) > -40 and np.allclose(y[:, -int(0.02 * SR):-int(0.0055 * SR)], z13[:, -int(0.02 * SR):-int(0.0055 * SR)])



def test_a_repeat_plays_the_hit_again_on_the_next_step_only_where_it_rests():
    """The repeat effect at chance 100: a hit before an empty step plays again one step later (a hit of its own, the
    same chop); before a filled step, only once. The page's resolver does the same (the parity test above)."""
    cyc = 16
    seq = [0, -1, 1, 2] + [-1] * 12
    cond = [{"fx": "repeat"}, None, {"fx": "repeat"}, None] + [None] * 12
    r = V.chop_pass({"seq": seq, "cond": T.skip_conds(cond, cyc), "count": 3, "fill": 0, "vary": 0, "drift": 0, "seed": 1}, 0)
    runs = V.chop_runs(r["seq"], r["fx"])
    assert [(s0, L, j) for s0, L, j, f in runs] == [(0, 1, 0), (1, 1, 0), (2, 1, 1), (3, 1, 2)]
    # a held note: the repeat lands after its run
    r = V.chop_pass({"seq": [0, 0, 0, -1] + [-1] * 12, "cond": T.skip_conds([{"fx": "repeat"}] + [None] * 15, cyc), "count": 1,
                     "fill": 0, "vary": 0, "drift": 0, "seed": 1}, 0)
    assert [(s0, L, j) for s0, L, j, f in V.chop_runs(r["seq"], r["fx"])] == [(0, 3, 0), (3, 1, 0)]


def test_a_slicers_repeat_is_its_step_again_on_the_next_step_where_it_rests():
    from digitalcrate.mix import slicer_live as SL
    seq = [0, -1, 1, 1] + [-1] * 12
    cond = [{"fx": "repeat"}, None, {"fx": "repeat"}, None] + [None] * 12
    V_ = {"seq": seq, "cond": T.skip_conds(cond, 16), "layers": [{"order": None, "em": None}, {"order": [5] * 16, "em": None}],
          "fill": 0, "vary": 0, "drift": 0, "seed": 1}
    r = T.skip_repeats(T.skip_vary(V_, 0), V_)
    assert r["seq"][:4] == [0, 0, 1, 1] and r["fx"][1] == {"fx": "again"} and r["fx"][0] is None
    assert r["orders"][0][1] == 0                                                          # (step 0's chop again)
    p = dict(stem="skip", loops=[dict(track=1, bar0=0), dict(track=2, bar0=0)], seq=seq, cond=cond, res=16, n=1)
    hits = SL.plan(p)["hits"]
    assert sorted((h["step"], h["chop"], round(h["prob"], 3)) for h in hits) == [(0, 0, 1.0), (1, 0, 1.0), (2, 2, 1.0), (3, 3, 1.0)]


@needs_jsc
def test_the_page_and_the_server_lay_out_a_slicers_repeats_alike(tmp_path):
    rnd = random.Random(21)
    cases = []
    for _ in range(80):
        cyc, L = rnd.choice([8, 16]), rnd.randint(1, 4)
        seq = [rnd.choice([-1, -1] + list(range(L))) for _ in range(cyc)]
        cond = [rnd.choice([None, {"fx": "repeat"}, {"fx": "repeat", "fw": .5}, {"w": .5, "fx": "repeat"}]) if seq[s] >= 0 else None for s in range(cyc)]
        cases.append({"seq": seq, "cond": T.skip_conds(cond, cyc), "layers": [{"order": rnd.choice([None, [rnd.randrange(cyc) for _ in range(cyc)]]), "em": None} for _ in range(L)],
                      "fill": 0, "vary": rnd.choice([0, 40]), "drift": 0, "seed": rnd.randint(1, 10 ** 6)})
    js = json.loads(run_js(tmp_path, "print(JSON.stringify(D.cases.map(V=>[0,1,3].map(k=>S.repeats(S.vary(V,k),V)))))", cases=cases))
    for V_, got in zip(cases, js):
        for k, g in zip([0, 1, 3], got):
            r = T.skip_repeats(T.skip_vary(V_, k), V_)
            assert r["seq"] == g["seq"] and r["fx"] == g["fx"] and r["orders"] == g["orders"], (V_, k)



def test_notes_begin_where_their_starts_say_not_where_runs_merge():
    """The roll's notes: two notes of one chop side by side (each its start) are two hits; a note's tail steps (no start)
    one hit; a chopper saved without starts plays its runs as one note each, as before."""
    base = {"cond": None, "count": 2, "fill": 0, "vary": 0, "drift": 0, "seed": 1}
    seq = [0, 0, 0, 0, -1, 1, 1] + [-1] * 9
    runs = lambda r: [(s0, L, j) for s0, L, j, f in V.chop_runs(r["seq"], r["fx"])]
    assert runs(V.chop_pass(dict(base, seq=seq), 0)) == [(0, 4, 0), (5, 2, 1)]
    nst = [1, 1, 0, 1, 0, 1, 0] + [0] * 9
    assert runs(V.chop_pass(dict(base, seq=seq, nst=nst), 0)) == [(0, 1, 0), (1, 2, 0), (3, 1, 0), (5, 2, 1)]
    assert V._clean_nst(nst, 16) == nst and V._clean_nst(nst, 8) is None and V.chopper_fields({"nst": nst, "n": 1, "res": 16})["nst"] == nst


def test_the_strip_tells_a_chopper_played_clean_from_one_played_as_it_is():
    from digitalcrate.mix import strip as S
    p = dict(stem="skip", **{"from": "vocals"}, loops=[dict(track=1, bar0=0, n=4)], seq=[0] * 16, res=16, n=1)
    assert S._skip_sig(p) != S._skip_sig(dict(p, clean=False)) and S._skip_sig(p) == S._skip_sig(dict(p, clean=True))


def test_two_effects_on_a_step_each_come_at_their_chance_and_the_server_merges_a_chops_condition():
    """A step with a reverse (always) and a glide at 50 %: every pass reversed, the glide on some; the first effect's
    draws are the ones a single effect had. A chop's condition holds on all its hits, a step's own rows over it."""
    cyc = 16
    c = T.skip_cond_clean({"fx": [{"fx": "reverse"}, {"fx": "glide", "gd": 5, "fw": 0.5}]})
    assert c == {"fx": [{"fx": "reverse"}, {"fx": "glide", "gd": 5, "fw": 0.5}]}
    assert T.skip_cond_clean({"fx": [{"fx": "reverse", "fw": 0.3}]}) == {"fx": "reverse", "fw": 0.3}   # (one: as it always was)
    got = [T.skip_step_pass(c, 7, k, 3, 0)["fx"] for k in range(40)]
    assert all(T.skip_fx_of(f, "reverse") for f in got) and 5 < sum(bool(T.skip_fx_of(f, "glide")) for f in got) < 35
    one = {"fx": "glide", "gd": 5, "fw": 0.5}
    assert [bool(T.skip_step_pass(one, 7, k, 3, 0)["fx"]) for k in range(40)] == [bool(T.skip_step_pass({"fx": [one, {"fx": "reverse"}]}, 7, k, 3, 0)["fx"] and T.skip_fx_of(T.skip_step_pass({"fx": [one, {"fx": "reverse"}]}, 7, k, 3, 0)["fx"], "glide")) for k in range(40)]
    p = {"seq": [0, -1, 1, -1] + [-1] * 12, "cond": [None, None, {"fx": "repeat"}] + [None] * 13, "ccond": [{"fx": "reverse"}, {"fx": "reverse"}]}
    m = V.chop_conds(p, cyc, 2)
    assert m[0] == {"fx": "reverse"} and m[2] == {"fx": [{"fx": "reverse"}, {"fx": "repeat"}]} and m[1] is None   # (a step's own row added to its chop's)


def test_each_effect_comes_on_its_own_loops_on_the_server_and_in_live():
    c = T.skip_cond_clean({"fx": [{"fx": "reverse", "ab": [1, 2]}, {"fx": "repeat", "ab": [2, 4]}, {"fx": "glide", "gd": 3, "fw": 0}]})
    assert c == {"fx": [{"fx": "reverse", "ab": [1, 2]}, {"fx": "repeat", "ab": [2, 4]}, {"fx": "glide", "gd": 3, "fw": 0.0}]} or c["fx"][:2] == [{"fx": "reverse", "ab": [1, 2]}, {"fx": "repeat", "ab": [2, 4]}]
    for k in range(8):
        f = T.skip_step_pass(c, 3, k, 0, 0)["fx"]
        assert bool(T.skip_fx_of(f, "reverse")) == (k % 2 == 0) and bool(T.skip_fx_of(f, "repeat")) == (k % 4 == 1)
        assert not T.skip_fx_of(f, "glide")                                                # (0 %: never)
    assert T.skip_passes([c], {"fill": 0}, 16) == 4
    from digitalcrate.mix import slicer_live as SL
    p = dict(stem="skip", loops=[dict(track=1, bar0=0)], seq=[0, -1] + [-1] * 14, res=16, n=1, cond=[{"fx": [{"fx": "repeat", "ab": [2, 4]}]}] + [None] * 15)
    pl = SL.plan(p)
    assert pl["P"] == 4 and sorted(round(h["t"] * 4) for h in pl["hits"] if h["step"] == 1) == [16 + 1]   # (pass 2 only)



def test_a_pitch_effect_moves_the_whole_hit_on_its_loops(vc, tmp_path):
    """Pitch +5 at 100 % on loop 2 of 2: the hits of the even loops sound 5 semitones up, on the key's nearest note
    (Tune on, C major); the odd loops as they were."""
    stems, part, wavs, made = vc
    seq = [0] * 4 + [-1] * 12
    cond = [{"fx": [{"fx": "pitch", "ps": 5, "ab": [2, 2]}]}] + [None] * 15
    pl = V.chop_plan(dict(part, seq=seq, cond=cond, key="C"), BPM, None, "C")
    base = V.chop_plan(dict(part, seq=seq, key="C"), BPM, None, "C")["hits"][0]["note"]["tgt"]
    by = {h["k"]: h["note"]["tgt"] for h in pl["hits"] if h["s0"] == 0}
    K = V.key_of("C")
    assert pl["P"] == 2 and by[0] == base and by[1] == V.chop_snap(base + 5, K) and by[1] != base


def test_the_tracks_own_rule_holds_on_every_hit_on_the_server_and_in_live():
    """p["acond"] (the card with nothing selected): every lit step has it, a step's own wins, the chopper and the slicer
    render it and the Live clip writes it."""
    from digitalcrate.mix import slicer_live as SL
    p = {"seq": [0, -1, 1, 0] + [-1] * 12, "cond": [None, None, None, {"fx": "reverse"}] + [None] * 12, "acond": {"fx": "repeat", "fw": 0.5}}
    m = T.skip_conds_all(p, 16)
    assert m[0] == {"fx": "repeat", "fw": 0.5} and m[1] is None and m[3] == {"fx": [{"fx": "repeat", "fw": 0.5}, {"fx": "reverse"}]}
    assert V.chop_conds(p, 16, 2)[0] == {"fx": "repeat", "fw": 0.5}
    assert SL._cond(dict(p, loops=[{"track": 1}]), 0) == {"fx": "repeat", "fw": 0.5} and V.chopper_fields(dict(p, chops=[[0, .5], [.5, 1]]))["acond"] == {"fx": "repeat", "fw": 0.5}
