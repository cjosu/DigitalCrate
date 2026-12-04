"""Regression tests for the ALS review fixes (Live export: .adg pads, names, caches, number formatting)."""
import gzip
import math
import sqlite3
import sys
import types
import xml.etree.ElementTree as ET
from pathlib import Path

import numpy as np
import pytest
import soundfile as sf

from digitalcrate import ableton, als, drumkit, export

LIVE = Path("/Applications").glob("Ableton Live*/Contents/App-Resources/Core Library/Racks/Drum Racks/*/*.adg")
needs_live = pytest.mark.skipif(not any(True for _ in LIVE), reason="Ableton Live isn't installed")


def _wav(path, n=4410):
    sf.write(str(path), np.zeros((n, 2), np.float32) + 0.1, 44100)
    return path


def _branches(adg):
    root = ET.fromstring(gzip.open(adg).read().decode("utf-8"))
    return list(root.iter("DrumBranchPreset"))


def _manual(el, tag):
    return float(el.find(f"{tag}/Manual").get("Value"))


@needs_live
def test_adg_quiet_pad_level_goes_on_the_chain(tmp_path):  # ALS-1
    w = _wav(tmp_path / "a.wav")
    out = ableton.drum_rack([(w, "loud", 0, 0.0), (w, "quiet", 0, -24.0)], "Kit", tmp_path / "k.adg", vel_to_vol=1.0)
    loud, quiet = _branches(out)
    ds = als.drum_sampler_db(1.0, 127)
    assert _manual(loud.find(".//DrumCell"), "Volume") == pytest.approx(-ds, abs=1e-3)
    assert _manual(loud.find(".//AudioBranchMixerDevice"), "Volume") == pytest.approx(1.0)
    cell, chain = _manual(quiet.find(".//DrumCell"), "Volume"), _manual(quiet.find(".//AudioBranchMixerDevice"), "Volume")
    assert cell == pytest.approx(-36.0)
    assert cell + 20 * math.log10(chain) == pytest.approx(-24.0 - ds, abs=1e-3)   # the whole level, not clamped


@needs_live
def test_adg_caps_pads_at_note_127(tmp_path):  # ALS-2
    w = _wav(tmp_path / "a.wav")
    out = ableton.drum_rack([(w, f"pad {k}") for k in range(100)], "Big", tmp_path / "b.adg")
    notes = [int(b.find(".//ReceivingNote").get("Value")) for b in _branches(out)]
    assert len(notes) == ableton.MAX_PADS == 92
    assert min(notes) >= 1 and 128 - min(notes) == 127


@needs_live
def test_adg_names_drop_control_characters(tmp_path):  # ALS-13
    w = _wav(tmp_path / "a.wav")
    out = ableton.drum_rack([(w, "a\x01b & <c>")], "K\x02it", tmp_path / "c.adg")
    names = [e.get("Value") for e in ET.fromstring(gzip.open(out).read().decode()).iter("Name")]
    assert "ab & <c>" in names


def test_safe_names_stay_inside_the_export_folder():  # ALS-13
    assert export._safe("..") == "Export"
    assert export._safe("../x") == "-x"
    assert export._safe(".hidden") == "hidden"
    assert export._safe("a\x01b\nc") == "abc"
    assert export._safe("Night Session") == "Night Session"


def test_als_set_strips_control_characters():  # ALS-13
    e = ET.fromstring('<T><Name Value="" /></T>')
    als._set(e, "Name", "a\x01b\tc")
    ET.fromstring(ET.tostring(e, encoding="unicode"))  # well-formed
    assert e.find("Name").get("Value") == "ab\tc"


def test_clip_positions_keep_their_precision(tmp_path):  # ALS-14
    w = _wav(tmp_path / "p.wav", 44100)
    beats = 64 / 3
    clip = als._clip(0, dict(file=w, beats=beats), 0, False, 0, 3 * beats)
    assert float(clip.find("Loop/LoopEnd").get("Value")) == pytest.approx(beats, abs=1e-8)
    assert float(clip.find("CurrentEnd").get("Value")) == pytest.approx(3 * beats, abs=1e-8)
    assert "e" not in als._num(2_000_000.0)


def test_transpose_envelope_layout(tmp_path):  # ALS-10: _transpose through _envelope, Live's stepped layout
    w = _wav(tmp_path / "p.wav", 44100)
    clip = als._clip(0, dict(file=w, beats=16), 0, False, 0, 16)
    als._transpose(clip, 77, [(4, 8, 2), (8, 12, -1.5)])
    ev = [(float(e.get("Time")), float(e.get("Value"))) for e in clip.iter("FloatEvent")]
    assert ev == [(-63072000, 0), (4, 0), (4, 2), (8, 2), (8, -1.5), (12, -1.5), (12, 0)]
    assert [e.get("Id") for e in clip.iter("FloatEvent")] == [str(k) for k in range(7)]
    assert clip.find("Envelopes/Envelopes/ClipEnvelope/EnvelopeTarget/PointeeId").get("Value") == "77"


def _drum_db():
    con = sqlite3.connect(":memory:")
    con.row_factory = sqlite3.Row
    con.execute("CREATE TABLE samples (path TEXT, subtype TEXT, track_id TEXT, clap BLOB, quality REAL, category TEXT,"
                " kind TEXT, parent_id TEXT)")
    rng = np.random.default_rng(0)
    for k, sub in enumerate(["Kick", "Snare", "Kick", "Snare"]):
        con.execute("INSERT INTO samples VALUES (?,?,?,?,?,?,?,?)", (f"Percussion/{sub}/h{k}.wav", sub, f"t{k % 2}",
                    rng.standard_normal(8).astype(np.float16).tobytes(), 0.5, "Percussion", "oneshot", None))
    return con


def test_drumkit_cache_follows_a_recategorised_hit():  # ALS-3
    drumkit._C.clear()
    con = _drum_db()
    H = drumkit._hits(con)
    assert "Percussion/Snare/h1.wav" in H["pos"]
    con.execute("UPDATE samples SET path='Percussion/Kick/h1.wav', subtype='Kick' WHERE path='Percussion/Snare/h1.wav'")
    H = drumkit._hits(con)
    assert "Percussion/Kick/h1.wav" in H["pos"] and "Percussion/Snare/h1.wav" not in H["pos"]
    assert H["sub"][H["pos"]["Percussion/Kick/h1.wav"]] == "Kick"
    drumkit._C.clear()


def test_midi_cache_keyed_by_bpm(tmp_path, monkeypatch):  # ALS-7
    import pretty_midi
    from digitalcrate import config as C, midi
    monkeypatch.setattr(C, "LIB_ROOT", tmp_path)
    monkeypatch.setattr(midi, "MIDI_DIR", tmp_path / "_data" / "midi")
    monkeypatch.setattr(midi, "_model", lambda: None)
    calls = []

    def predict(*a, **k):
        calls.append(1)
        return None, pretty_midi.PrettyMIDI(), [(0.0, 7.5, 60, 0.8), (0.0, 7.5, 64, 0.8), (0.0, 7.5, 67, 0.8)]
    fake = types.ModuleType("basic_pitch.inference")
    fake.predict = predict
    monkeypatch.setitem(sys.modules, "basic_pitch.inference", fake)
    _wav(tmp_path / "s.wav", 44100 * 8)
    slow, fast, none = midi.transcribe("s.wav", 90), midi.transcribe("s.wav", 120), midi.transcribe("s.wav")
    assert len(calls) == 3 and len({slow["midi"], fast["midi"], none["midi"]}) == 3
    tempo = lambda r: round(float(pretty_midi.PrettyMIDI(str(tmp_path / r["midi"])).get_tempo_changes()[1][0]))
    assert (tempo(slow), tempo(fast)) == (90, 120)
    assert midi.transcribe("s.wav", 90) == slow and len(calls) == 3   # cached per bpm
