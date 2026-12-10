"""A Step Slicer as playable chops in the Live set (export slicers="chops", mix/slicer_live.py): a Drum Rack with a
Simpler per chop and a MIDI clip of the sequence, a step's chance its note's Probability, an A:B step only on its
passes. No browser."""
import gzip
import xml.etree.ElementTree as ET

import numpy as np
import pytest

from conftest import SR
from test_units import _mash_env, _live_set


def _slicer(**kw):
    loops = [dict(track=1, bar0=4, n=1, k=1), dict(track=2, bar0=8, n=1, k=1, order=[3, 2, 1, 0] + list(range(4, 16)))]
    seq = [0, 0, 1, 1, 0, -1, 1, 0, 0, 1, 1, 1, 0, 0, -1, 1]
    cond = {0: dict(w=0.5), 4: dict(ab=[1, 2]), 6: dict(ab=[2, 2]), 7: dict(ab="fill", w=0.8),
            8: dict(fx="stutter", fw=0.5, fxn=3), 9: dict(fx="reverse", fw=1)}
    return dict(dict(stem="skip", loops=loops, seq=seq, res=16, n=1, artist="Kit", title="Song", db=-2, cond=cond, fill=2), **kw)


def _export(tmp_path, monkeypatch, stems_scratch, sk, **kw):
    import soundfile as sf
    stems, part, (A, B, C) = _mash_env(stems_scratch, tmp_path, monkeypatch)
    N = int(round(4 * 60 / 100 * SR))
    y = (0.3 * np.sin(2 * np.pi * 200 * np.arange(N) / SR)).astype(np.float32)
    f = tmp_path / "loop.wav"
    sf.write(str(f), np.stack([y, y]).T, SR, subtype="FLOAT")
    from digitalcrate.mix import loops as L
    monkeypatch.setattr(L, "render", lambda *a, **k: f)
    A["order"].append("sk1"); A["slots"]["sk1"] = sk
    r = stems.export("Unit chops", 100, "C", [A], reveal=False, effects="dry", slicers="chops", **kw)
    path = tmp_path / "ableton" / "Mashups" / "Unit chops" / r["als"]
    return r, path, _live_set(path)


def _rack_track(ls):
    (t,) = [t for t in ls.find("Tracks") if t.tag == "MidiTrack" and "Step Slicer" in t.find("Name/EffectiveName").get("Value")]
    return t


def _notes(t):
    """[(time, pitch, probability or None)] of the track's clip, in time order."""
    (clip,) = list(t.iter("MidiClip"))
    out = []
    for kt in clip.iter("KeyTrack"):
        pitch = int(kt.find("MidiKey").get("Value"))
        for n in kt.iter("MidiNoteEvent"):
            out.append((float(n.get("Time")), pitch, float(n.get("Probability")) if n.get("Probability") is not None else None))
    return sorted(out), clip


def test_the_plan_follows_the_sequence_and_the_passes():
    from digitalcrate.mix import slicer_live as S
    p = _slicer()
    assert S.passes(p) == 2                                   # (the A:B conditions' 2)
    pl = S.plan(p)
    assert pl["beats"] == 8.0 and pl["P"] == 2
    by = lambda t, s: [h for h in pl["hits"] if abs(h["t"] - (t * 16 + s) * 0.25) < 1e-6]
    # chances: step 0 at 0.5 on both passes, a plain step certain
    assert [h["prob"] for h in by(0, 0)] == [0.5] and [h["prob"] for h in by(1, 0)] == [0.5]
    assert [h["prob"] for h in by(0, 1)] == [1.0]
    # a rest and a chop taken out play nothing; layer 1's order puts chop 3 on step 2
    assert not by(0, 5) and not by(0, 14)
    assert [(h["layer"], h["chop"]) for h in by(0, 2)] == [(1, 1)] and [(h["layer"], h["chop"]) for h in by(0, 3)] == [(1, 0)]
    # A:B: step 4 (1:2) only on the first pass, step 6 (2:2) only on the second, a fill on the last
    assert [bool(by(t, 4)) for t in (0, 1)] == [True, False]
    assert [bool(by(t, 6)) for t in (0, 1)] == [False, True]
    assert [bool(by(t, 7)) for t in (0, 1)] == [False, True] and [h["prob"] for h in by(1, 7)] == [0.8]
    # a stutter at 0.5 beside the plain step at 0.5: three short notes; a reverse that always takes the step: no plain note
    s8 = [h for h in pl["hits"] if 2.0 <= h["t"] < 2.25]
    assert sorted(h["prob"] for h in s8) == [0.5] * 4 and sum(1 for h in s8 if h["kind"] == "stut") == 3 and sum(1 for h in s8 if h["kind"] == "") == 1   # (the plain step, three repeats on their own pad)
    assert [h["prob"] for h in by(0, 9)] == [1.0] and by(0, 9)[0]["kind"] == "rev" and len(by(0, 9)) == 1


def test_a_slicer_with_chances_exports_a_drum_rack_of_simplers(tmp_path, monkeypatch, stems_scratch):
    from digitalcrate.mix import slicer_live as S
    p = _slicer()
    r, path, ls = _export(tmp_path, monkeypatch, stems_scratch, p)
    assert r["slicers"]["form"] == "chops" and r["slicers"]["tracks"] == 1
    t = _rack_track(ls)
    rack = next(t.iter("DrumGroupDevice"))
    branches = list(rack.find("Branches"))
    pl = S.plan(p)
    ok = lambda q, s_: True
    pl = S.plan(p, ok)
    want = {(h["layer"], h["chop"], h["kind"]) for h in pl["hits"]}
    assert len(branches) == len(want) == r["slicers"]["pads"]
    sims = [b.find(".//OriginalSimpler") for b in branches]
    assert all(s is not None for s in sims)                      # (a Simpler per chop)
    assert sum(1 for s in sims if s.find("Player/Reverse/Manual").get("Value") == "true") == 1   # (the reversed chop's own pad)
    for s in sims:   # (each Simpler plays its slice of a layer's loop: 1/16 of it)
        part = s.find(".//MultiSamplePart")
        a, b = int(part.find("SampleStart").get("Value")), int(part.find("SampleEnd").get("Value"))
        n = int(part.find("SampleRef/DefaultDuration").get("Value"))
        assert abs((b - a + 1) - n / 16) <= 1 and int(part.find("SampleRef/DefaultSampleRate").get("Value")) > 0
    assert len({b.find("BranchInfo/ReceivingNote").get("Value") for b in branches}) == len(branches)


def test_the_midi_notes_match_the_sequence_and_carry_probability(tmp_path, monkeypatch, stems_scratch):
    from digitalcrate.mix import slicer_live as S
    p = _slicer()
    r, path, ls = _export(tmp_path, monkeypatch, stems_scratch, p)
    t = _rack_track(ls)
    notes, clip = _notes(t)
    pl = S.plan(p, lambda q, s_: True)
    assert len(notes) == len(pl["hits"]) == r["slicers"]["notes"]
    assert [round(n[0], 6) for n in notes] == sorted(round(h["t"], 6) for h in pl["hits"])
    assert clip.find("Loop/LoopEnd").get("Value") == "8"       # (two passes of the one bar)
    # a note without a chance has no Probability written (Live's 1); one with it has it, within the unit
    probs = sorted({round(n[2], 3) for n in notes if n[2] is not None})
    assert probs == [0.2, 0.5, 0.8]                                      # (0.2: the other layer's note where 0.8 misses)
    assert all(n[2] is None for n in notes if abs(n[0] - 0.25) < 1e-6)   # (step 1: certain)
    first = [n for n in notes if abs(n[0]) < 1e-6]
    assert sorted(n[2] for n in first) == [0.5, 0.5]   # (its own note at w, the other layer's at 1 - w: independent, not Play One)
    assert len({n[1] for n in first}) == 2
    # the A:B steps: step 4 (beat 1) only on pass 1 (beats 0..4), step 6 (beat 1.5) only on pass 2 (4..8)
    at = lambda b: [n for n in notes if abs(n[0] - b) < 1e-6]
    assert at(1.0) and not at(5.0)
    assert not at(1.5) and at(5.5)


def test_an_ab_step_appears_only_on_its_passes_and_without_conditions_one_pass(tmp_path, monkeypatch, stems_scratch):
    from digitalcrate.mix import slicer_live as S
    p = _slicer(cond={3: dict(ab=[2, 3]), 10: dict(ab=[3, 4])})
    assert S.passes(p) == 8   # (the lcm of 3 and 4 is 12, capped at 8)
    pl = S.plan(p)
    ts = lambda s: sorted(int(h["t"] // 4) for h in pl["hits"] if abs((h["t"] % 4) - s * 0.25) < 1e-6)
    assert ts(3) == [1, 4, 7] and ts(10) == [2, 6]
    assert S.passes(_slicer(cond=None, fill=0)) == 1 and S.plan(_slicer(cond=None, fill=0))["beats"] == 4.0   # (no cond: absent is fine)


def test_the_set_gunzips_and_parses(tmp_path, monkeypatch, stems_scratch):
    r, path, ls = _export(tmp_path, monkeypatch, stems_scratch, _slicer())
    assert ET.parse(gzip.open(path)).getroot().tag == "Ableton"
    # every id Live wants unique across the set's pointees survives a second parse
    ids = [e.get("Id") for e in ls.iter() if e.tag.endswith("Target") and e.get("Id")]
    assert len(ids) == len(set(ids))
    assert not [t for t in ls.find("Tracks") if t.tag == "AudioTrack" and "Step Slicer" in t.find("Name/EffectiveName").get("Value")]


def test_audio_stays_the_default(tmp_path, monkeypatch, stems_scratch):
    import soundfile as sf
    stems, part, (A, B, C) = _mash_env(stems_scratch, tmp_path, monkeypatch)
    N = int(round(4 * 60 / 100 * SR))
    f = tmp_path / "loop.wav"
    sf.write(str(f), np.zeros((N, 2), np.float32), SR, subtype="FLOAT")
    from digitalcrate.mix import loops as L
    monkeypatch.setattr(L, "render", lambda *a, **k: f)
    A["order"].append("sk1"); A["slots"]["sk1"] = _slicer()
    r = stems.export("Unit audio", 100, "C", [A], reveal=False, effects="dry")
    assert "slicers" not in r
    ls = _live_set(tmp_path / "ableton" / "Mashups" / "Unit audio" / r["als"])
    assert any(t.tag == "AudioTrack" and "Step Slicer" in t.find("Name/EffectiveName").get("Value") for t in ls.find("Tracks"))


def test_a_missed_chance_plays_the_other_layer_that_sounds(tmp_path, monkeypatch, stems_scratch):
    from digitalcrate.mix import slicer_live as S
    p = _slicer(cond={0: dict(w=0.3)})
    sounds = lambda q, s_: not (q == 1 and s_ == 0)
    h0 = [h for h in S.plan(p, sounds)["hits"] if h["t"] == 0]
    assert [(h["layer"], round(h["prob"], 3)) for h in h0] == [(0, 0.3)]   # (layer 1 is silent there: no other layer plays)
    assert [(h["layer"], round(h["prob"], 3)) for h in S.plan(p, lambda q, s_: True)["hits"] if h["t"] == 0] == [(0, 0.3), (1, 0.7)]
    assert [h for h in S.plan(p)["hits"] if h["t"] == 0 and h["layer"] == 1] == []   # (without a map of what sounds: none)
    # the empty-chop map: a loop silent in its second half
    y = np.zeros((2, 16000), np.float32)
    y[:, :8000] = 0.3 * np.sin(np.arange(8000) / 5.0)
    em = S.empty_map(y, 4, "drums")
    assert em == [False, False, True, True]


def test_a_stutter_is_a_pad_of_its_own_so_no_note_doubles(tmp_path, monkeypatch, stems_scratch):
    p = _slicer()
    r, path, ls = _export(tmp_path, monkeypatch, stems_scratch, p)
    notes, _ = _notes(_rack_track(ls))
    starts = [(n[0], n[1]) for n in notes]
    assert len(starts) == len(set(starts))   # (no two notes start together on one pad)
