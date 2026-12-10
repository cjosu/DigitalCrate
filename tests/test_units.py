"""Fast checks of the pure parts: genre mapping, key parsing, the stretch and tuning engines."""
from pathlib import Path

import numpy as np
import pytest

from conftest import SR, tone
from digitalcrate import genre
from digitalcrate.conform import parse_key
from digitalcrate.stretch import repitch, shift


@pytest.mark.parametrize("tag, fam", [
    ("Techno", "Electronic"),
    ("Disco/Deep House/Funk", "Electronic"),      # compound tag: Electronic beats Soul
    ("Ambient/Dark Ambient/Drone", "Ambient"),
    ("Broken Beat / Nu-Jazz, Classic House", "Electronic"),
    ("R&B", "Soul & R&B"),
    ("Folk Rock", "Folk"),
    ("Classical", "Classical"),
    ("Lo-Fi", "Other"),
    ("", None),
    (None, None),
])

def test_from_tag(tag, fam):
    assert genre.from_tag(tag) == fam


def test_family_order_of_evidence():
    ov = {"vladislav delay": "Electronic"}
    cons = {"gas": "Ambient"}
    assert genre.family("Vladislav  Delay", "Blues", ov, cons) == "Electronic"   # override beats a wrong tag
    assert genre.family("Gas", None, ov, cons) == "Ambient"                      # untagged: artist consensus
    assert genre.family("Gas", "Minimal", ov, cons) == "Electronic"              # a real tag beats consensus
    assert genre.family("Nobody", None, ov, cons) is None                        # left to the audio


@pytest.mark.parametrize("k, out", [("Fm", (5, "minor")), ("Ab", (8, "major")), ("C#m", (1, "minor"))])
def test_parse_key(k, out):
    assert parse_key(k) == out


def test_repitch_changes_length_like_tape():
    y = tone(440, 2.0)
    up = repitch(y, 12)                                  # an octave up = half as long
    assert abs(up.shape[1] / y.shape[1] - 0.5) < 0.01


def test_signalsmith_keeps_length_on_pitch_and_stretches_on_time():
    y = tone(440, 2.0)
    z, eng = shift(y, 3, 1.0, engine="signalsmith")
    assert eng == "signalsmith" and abs(z.shape[1] - y.shape[1]) < SR * 0.05
    z, _ = shift(y, 0, 1.25, engine="signalsmith")
    assert abs(z.shape[1] / y.shape[1] - 1.25) < 0.02


def test_auto_engine():
    y = tone(440, 1.0)
    assert shift(y, 2, 1.0)[1] == "repitch"
    assert shift(y, 0, 1.1)[1] == "signalsmith"


def _f0(y):
    import librosa
    f, v, _ = librosa.pyin(y[0], fmin=150, fmax=1000, sr=SR)
    return np.nanmedian(f[v])


def test_tune_pulls_a_flat_note_into_key():
    from digitalcrate.retune import tune
    flat = 440 * 2 ** (-0.4 / 12)                         # A, 40 cents flat
    y = tone(flat, 2.0)
    z = tune(y, "A", strength=1.0, speed_ms=0)
    before, after = abs(1200 * np.log2(_f0(y) / 440)), abs(1200 * np.log2(_f0(z) / 440))
    assert after < before / 2


def test_tune_note_bias_holds_a_vibrato_and_steps_at_a_note_change():
    """note_curve (Mashup's Tune): an A sung 25 cents sharp with a ±45-cent vibrato crosses halfway to A# at every
    peak. Without bias the target flips to A# there; with it (NOTE_BIAS) it stays on A all through, and a glide of 0
    puts every frame exactly on A. A real move a whole tone up still changes note, and at once even with a glide."""
    from digitalcrate.retune import note_curve
    t = np.arange(0, 3, 0.0116)
    held = 69.25 + 0.45 * np.sin(2 * np.pi * 5.5 * t)
    midi = np.where(t < 2, held, 71.0)
    _, flat = note_curve(t[t < 2], held[t < 2], 0, "chromatic", 1.0, 0, bias=0.0)
    assert set(flat) == {69, 70}                                            # (the trap: without bias it flips)
    c, aim = note_curve(t, midi, 0, "chromatic", 1.0, 0)
    assert set(aim[t < 2]) == {69} and set(aim[t >= 2]) == {71}
    assert np.allclose((midi + c)[t < 2], 69) and np.allclose((midi + c)[t >= 2], 71)
    c, aim = note_curve(t, midi, 0, "chromatic", 1.0, 150)                  # a glide: the vibrato stays, its centre comes in
    out = (midi + c)[(t > 1) & (t < 2)]
    assert set(aim[t < 2]) == {69} and np.ptp(out) > 0.4 and abs(out.mean() - 69) < 0.1
    assert abs((midi + c)[np.argmax(t >= 2)] - 71) < 1e-9                   # the new note: corrected from its first frame
    c, _ = note_curve(t, midi, 0, "chromatic", 0.5, 0)                       # half strength: half the way
    assert np.allclose(c[t < 2], (69 - held[t < 2]) / 2)


def test_tune_rubber_band_map_lands_on_time():
    """apply_curve with rb_lead=RB_LEAD (Mashup's Tune) shifts a tone by a step where the curve steps, not ~80 ms
    before it (Rubber Band reads its pitch map ahead of what it plays); Praat's overlap-add needs no lead."""
    import shutil
    import librosa
    from digitalcrate import retune
    if not shutil.which("rubberband"):
        pytest.skip("no rubberband")
    x = np.arange(int(3 * SR)) / SR
    y = sum(0.3 / k * np.sin(2 * np.pi * 220 * k * x) for k in range(1, 8)).astype(np.float32)
    t = np.arange(0, 3, 0.0116)
    for at in (1.0, 2.2):
        z = retune.apply_curve(np.stack([y, y]), t, np.where(t >= at, 1.0, 0.0), "rb_formant", rb_lead=retune.RB_LEAD)
        f, _, _ = librosa.pyin(z[0], fmin=100, fmax=400, sr=SR, frame_length=2048, hop_length=64)
        heard = np.argmax(12 * np.log2(np.nan_to_num(f, nan=220) / 220) > 0.5) * 64 / SR
        assert z.shape == (2, len(y)) and abs(heard - at) < 0.015, (at, heard)


def test_stems_are_aligned(tmp_path, monkeypatch):
    """Stems of different lengths come out trimmed to one length, with one shared gain, plus a reference mix."""
    import base64, io
    import soundfile as sf
    from digitalcrate import combos
    monkeypatch.setattr(combos.C, "ABLETON_SAMPLES", tmp_path)

    def wav(n, amp):
        b = io.BytesIO()
        sf.write(b, np.full((n, 2), amp, np.float32), 44100, format="WAV", subtype="FLOAT")
        return base64.b64encode(b.getvalue()).decode()
    r = combos.write_stems("Test", [dict(label="MEL a", wav=wav(44100, .9)), dict(label="KEYS b", wav=wav(44000, .6))],
                           key="Fm", bpm=80, reveal=False)
    files = sorted((tmp_path / "Sketches" / "Test (Fm, 80 bpm)").glob("*.wav"))
    assert [f.name for f in files] == ["00 mix (reference).wav", "01 MEL a.wav", "02 KEYS b.wav"]
    a, b = (sf.read(str(f))[0] for f in files[1:])
    assert len(a) == len(b) == 44000
    assert abs(a.max() / b.max() - 1.5) < 1e-3  # balance kept
    assert sf.read(str(files[0]))[0].max() <= 0.891


def test_harmony_theory():
    """Chord names are spelled for the key, Roman numerals are right, and fit prefers chords whose tones sound."""
    from digitalcrate.harmony import _vocab, _fit
    v = _vocab(5, "minor", "soulful")  # F minor
    names = {c["name"]: c["roman"] for c in v}
    assert names.get("Dbmaj9") == "bVImaj9" and names.get("Fm9") == "i9" and "C#maj9" not in names
    w = np.zeros(12); w[[0, 4, 7]] = 1 / 3  # C E G sounding
    plain = _vocab(0, "major", "plain")
    best = max(plain, key=lambda c: _fit(c, w))
    assert best["root"] == 0 and best["q"] in ("", "add9")
    clash = next(c for c in plain if c["root"] == 4)  # E minor over C E G: C is a semitone above B -> penalised
    assert _fit(clash, w) < _fit(best, w)


def test_voicings_use_only_chord_tones():
    """Every voiced note belongs to its chord (a 5-note voicing once fell back to wrong notes), root in the bass."""
    from digitalcrate.harmony import _vocab, _voicing, QUAL
    for tonic, mode in ((5, "minor"), (8, "major"), (2, "minor")):
        for style in ("soulful", "dark", "ethereal", "plain"):
            prev = None
            for ch in _vocab(tonic, mode, style):
                v = _voicing(ch, prev, 57, 76)
                assert {n % 12 for n in v} <= {(ch["root"] + i) % 12 for i in QUAL[ch["q"]]}, ch["name"]
                assert v[0] % 12 == ch["root"] and v[0] < min(v[1:])
                prev = v[1:]


def test_whisper_hallucinations_are_dropped():
    from digitalcrate.lyrics import _clean
    seg = lambda t, **k: dict(dict(text=t, no_speech_prob=0.0, avg_logprob=-0.3, compression_ratio=1.2,
                                   words=[dict(word=w, start=i * 0.4, end=i * 0.4 + 0.3, probability=0.9)
                                          for i, w in enumerate(t.split())]), **k)
    assert _clean(dict(segments=[seg(" Thank you.")]))[0] == ""
    assert _clean(dict(segments=[seg(" Ba-a-a-a-a-a-a-a-a")]))[0] == ""
    assert _clean(dict(segments=[seg(" oh love", avg_logprob=-1.4)]))[0] == ""
    text, words, _ = _clean(dict(segments=[seg(" How can I even try")], language="en"))
    assert text == "How can I even try" and words[1][0] == "can"


def test_style_families_and_search_phrases():
    from digitalcrate.styles import family_of
    from digitalcrate.related import phrase, _style_ok
    assert family_of([["Jazz---Hard Bop", 0.4], ["Jazz---Post Bop", 0.3]]) == "Jazz"
    assert family_of([["Electronic---Ambient", 0.5], ["Electronic---Drone", 0.4]]) == "Ambient"
    assert family_of([["Funk / Soul---Neo Soul", 0.05]]) is None  # nothing confident
    assert phrase("Classical---Modern") == "modern classical" and phrase("Funk / Soul---Neo Soul") == "neo soul"
    assert not _style_ok("Hip Hop---Boom Bap") and _style_ok("Electronic---Ambient") and not _style_ok("Rock---Punk")


def test_beat_this_bars_fall_back_without_a_grid(monkeypatch):
    import numpy as np
    from digitalcrate import analyze
    beats = np.arange(0, 60, 0.5)  # a steady 120 bpm, downbeat every 4th beat
    monkeypatch.setattr(analyze, "beat_this", lambda y: (beats, beats[::4]))
    tk = dict(beats=np.array([]), tempo_ok=False, bpm=0)
    bars, how = analyze.bars(tk, None, None)
    assert how == "beat_this" and tk["tempo_ok"] and abs(tk["bpm"] - 120) < 0.01 and len(bars) == 30
    rng = np.random.default_rng(0)  # rubato: no grid, and Essentia didn't trust its tempo either
    loose = np.cumsum(rng.uniform(0.3, 0.9, 80))
    monkeypatch.setattr(analyze, "beat_this", lambda y: (loose, loose[::4]))
    tk = dict(beats=np.array([]), tempo_ok=False, bpm=0)
    assert analyze.bars(tk, None, None)[1] == "none"


def test_setup_saves_folders(tmp_path, monkeypatch):
    """The setup page writes the two folders into the config in use, keeps other settings, and refuses bad choices."""
    from digitalcrate import app, config as C
    cfg = tmp_path / "digitalcrate.toml"
    cfg.write_text('reference_artists = ["X"]\nmusic = "/old"\n')
    monkeypatch.setattr(C, "CONFIG_FILE", cfg)
    music = tmp_path / "Music"; music.mkdir()
    (music / "a.mp3").write_bytes(b""); (music / "._a.mp3").write_bytes(b"")
    assert app.count_audio(music) == {"n": 1, "more": False}
    app.save_config(music, tmp_path / "Lib")
    import tomllib
    d = tomllib.loads(cfg.read_text())
    assert d["music"] == str(music) and d["library"] == str(tmp_path / "Lib") and d["reference_artists"] == ["X"]
    import pytest
    with pytest.raises(ValueError):
        app.save_config(tmp_path / "nope", tmp_path / "Lib")
    with pytest.raises(ValueError):
        app.save_config(music, music / "Lib")


def test_drum_hits_are_trimmed_to_the_impact():
    """Exported drum one-shots start on the hit (most mined hits open with 20-40 ms before it)."""
    import numpy as np
    from digitalcrate.export import trim_to_hit
    sr = 44100
    t = np.arange(int(0.3 * sr)) / sr
    hit = np.sin(2 * np.pi * 80 * t) * np.exp(-t * 20)
    y = np.stack([np.r_[np.zeros(int(0.03 * sr)), hit]] * 2).astype(np.float32)  # 30 ms before the impact
    z = trim_to_hit(y, sr)
    first = int(np.argmax(np.abs(z[0]) >= 0.25 * np.abs(z[0]).max())) / sr
    assert first < 0.004 and z.shape[1] < y.shape[1]
    assert trim_to_hit(z, sr).shape == z.shape  # already on the hit: left alone


def test_suggestions_are_precomputed_and_go_stale_on_a_rating(monkeypatch):
    """The editor's background precompute is used by ✨ (shown only then), the next press is precomputed, and a
    rating makes a precomputed run stale."""
    import time
    from digitalcrate import suggest as sg
    calls = []

    def fake(rel, pk=None, start=None, end=None, n=3, seed=None, log=True, commit=True):
        calls.append(rel)
        time.sleep(0.2)
        return dict(suggestions=[], _shown=dict(ids={len(calls)}, types=set(), families=set()), _rel=rel, _sid="x")
    monkeypatch.setattr(sg, "suggest", fake)
    monkeypatch.setattr(sg, "_PRE", {})
    monkeypatch.setattr(sg, "_SHOWN", {})
    sg.prefetch("a.wav", None, 0, 2)
    assert "a.wav" not in sg._SHOWN  # not shown yet
    r = sg.suggest_now("a.wav", None, 0, 2, log=False)
    assert r["precomputed"] and len(calls) == 2 and sg._SHOWN["a.wav"][-1]["ids"] == {1}  # the next is on its way
    ready = lambda: all(p["ev"].wait(10) for p in list(sg._PRE.values()))  # (the precompute runs in a thread)
    assert ready()
    assert sg.suggest_now("a.wav", None, 0, 2, log=False)["precomputed"]
    assert ready()
    sg.stale("a.wav")
    assert not sg.suggest_now("a.wav", None, 0, 2, log=False)["precomputed"]


def test_fits_my_track_key_and_tempo():
    import numpy as np
    from digitalcrate.mytrack import key_fit, tempo_fit
    # track in C major (pc 0). Samples: C major, A minor (relative), D major (+2 away), F# major, unkeyed
    fit, shift = key_fit(np.array([0, 9, 2, 6, 0]), np.array([False, True, False, False, False]),
                         np.array([True, True, True, True, False]), 0, False)
    assert shift[0] == 0 and shift[1] == 0 and shift[2] == -2 and abs(shift[3]) == 6
    assert fit[0] > fit[1] > fit[2] > fit[3] and fit[4] == 0.75
    tf, pct = tempo_fit(np.array([True, True, True, False]), np.array([90.0, 45.0, 100.0, 0.0]), 90.0)
    assert tf[0] == tf[1] == 1.0 and pct[2] > 10 and tf[2] < 0.2 and tf[3] == 1.0  # half time is on tempo


def _pad(sr=SR, secs=6.0, seed=1):
    """A synthetic pad: a soft attack, a steady chord with slow vibrato and some air, and a fade."""
    rng = np.random.default_rng(seed)
    t = np.arange(int(secs * sr)) / sr
    y = sum(np.sin(2 * np.pi * f * t + 0.3 * np.sin(2 * np.pi * 0.25 * t)) for f in (220.0, 277.18, 329.63)) / 3
    y = y + 0.02 * rng.standard_normal(len(t))
    env = np.minimum(1, t / 0.3) * np.minimum(1, (secs - t) / 0.8)
    return (0.5 * y * env).astype(np.float32)


def test_sustain_loop_is_seamless_and_survives_export(tmp_path):
    import soundfile as sf
    import struct
    from digitalcrate.loopfind import find_loop, seam, bake, write_smpl, MAX_SEAM
    y = _pad()
    lp = find_loop(y, SR)
    assert lp and 0.3 <= lp["start"] < lp["end"] <= 5.3 and lp["end"] - lp["start"] >= 0.5
    assert seam(y, SR, lp) <= MAX_SEAM
    assert find_loop(np.zeros(SR * 4, np.float32), SR) is None  # silence: nothing to loop
    b = bake(y, SR, dict(lp, xf=0.05))
    a, e, n = int(lp["start"] * SR), int(lp["end"] * SR), int(0.05 * SR)
    assert np.allclose(b[:e - n], y[:e - n]) and np.allclose(b[e:], y[e:])  # only the loop's last 50 ms change
    f = tmp_path / "pad.wav"
    sf.write(str(f), y, SR, subtype="PCM_24")
    write_smpl(f, a, e - 1)
    raw = f.read_bytes()
    assert struct.unpack("<I", raw[4:8])[0] == len(raw) - 8
    k = raw.index(b"smpl")
    assert struct.unpack("<6I", raw[k + 8 + 36:k + 8 + 60])[2:4] == (a, e - 1)
    assert sf.read(str(f))[0].shape[0] == len(y)  # still an ordinary WAV


def test_seam_loop_holds_any_piece():
    """∞ hold without a library loop: seam_loop makes one from the piece itself, after its attack and before it fades,
    inside the part asked for, with a 30-150 ms crossfade; baked, going round it jumps no more than the sound moves.
    Too short a piece: no loop."""
    from digitalcrate.loopfind import seam_loop, bake_at
    t = np.arange(int(1.5 * SR)) / SR
    y = (np.sin(2 * np.pi * 220 * t) * np.exp(-1.2 * t) * np.minimum(1, t / 0.01)).astype(np.float32)   # a struck note
    y[:400] += np.random.default_rng(1).standard_normal(400).astype(np.float32) * 0.5                   # its click
    lp = seam_loop(y, SR)
    assert lp and 0.375 <= lp["start"] < lp["end"] <= 1.5 and lp["end"] - lp["start"] >= 0.3
    assert 0.03 <= lp["xf"] <= 0.15
    a, b, F = int(round(lp["start"] * SR)), int(round(lp["end"] * SR)), int(round(lp["xf"] * SR))
    yb = bake_at(y, a, b, F)
    assert np.allclose(yb[:b - F], y[:b - F]) and np.allclose(yb[b:], y[b:])   # only the loop's last xf changes
    went = np.concatenate([yb[:b], yb[a:b], yb[a:b]])
    jump = np.abs(np.diff(went))
    assert jump[b - 3:b + 3].max() < 3 * np.abs(np.diff(y[a:b])).max()        # no click where it goes round
    part = seam_loop(y, SR, int(0.2 * SR), int(0.8 * SR))                       # a trimmed piece: inside it
    assert part and 0.2 <= part["start"] - part["xf"] and part["end"] <= 0.8
    assert seam_loop(y[:int(0.05 * SR)], SR) is None
    s = seam_loop(np.stack([y, y]), SR)                                         # stereo: by its mono mix
    assert s == lp


def test_a_held_one_shot_sustains_without_a_library_loop(tmp_path, monkeypatch):
    """A held hit of a sample with no seamless loop in the library still sounds at the end of its hold: round a loop
    made from the piece (trimmed, reversed too), as the mixer holds it; not held, it stops at its own end. The
    library's loop is used only when it lies inside the piece played."""
    import soundfile as sf
    from digitalcrate import conform, stems
    from digitalcrate.mix import loops
    t = np.arange(int(0.6 * SR)) / SR
    y = (0.5 * np.sin(2 * np.pi * 220 * t) * np.exp(-2 * t) * np.minimum(1, t / 0.005)).astype(np.float32)
    sample = tmp_path / "note.wav"
    sf.write(sample, np.stack([y, y]).T, SR, subtype="FLOAT")
    monkeypatch.setattr(conform, "render", lambda path, key=None: (sample, None))
    monkeypatch.setattr(loops, "_loop_points", lambda path: None)
    read = lambda f: sf.read(str(f), dtype="float32", always_2d=True)[0][:, 0]
    rms = lambda v, s0, s1: float(np.sqrt(np.mean(v[int(s0 * SR):int(s1 * SR)] ** 2)))
    part = dict(sample=sample.name, steps=[0], n=1, hold=True)                 # one hit: the whole bar, 2.4 s at 100 bpm
    for name, extra in (("held", {}), ("trim", dict(trim=[0.1, 0.8])), ("back", dict(back=True))):
        assert stems.oneshot_loop(dict(part, **extra), 100, None, tmp_path / f"{name}.wav") == 4
        h = read(tmp_path / f"{name}.wav")
        assert rms(h, 2.0, 2.3) > 0.01, name                                    # still sounding near the end
    stems.oneshot_loop(dict(part, hold=False), 100, None, tmp_path / "once.wav")
    assert rms(read(tmp_path / "once.wav"), 2.0, 2.3) < 1e-4                  # not held: once, then silence
    # the library's loop, inside the piece: used; trimmed off it: one made from the piece
    full = y.shape[0]
    monkeypatch.setattr(loops, "_loop_points", lambda path: (0.6, 0.2, 0.5, 0.02))
    assert loops.held_loop(y[None], "x", full) == (round(0.2 * SR), round(0.5 * SR), round(0.02 * SR))
    i0 = int(0.25 * SR)                                                         # trimmed to start after the loop's start
    got = loops.held_loop(y[None, i0:], "x", full, i0)
    assert got and got[0] >= 0 and got[1] <= full - i0 and got[0] != round(0.2 * SR) - i0
    assert loops.held_loop(y[None, :100], "x", full) is None                   # too short to loop


def test_neighborhood_attention_matches_a_direct_reference():
    """The plain-PyTorch NATTEN functions (for All-In-One's song sections), against a slow obvious version."""
    import torch
    from digitalcrate import _natten as N

    def ref_1d(q, k, rpb, K, d):
        n = q.shape[2]
        out = torch.zeros(*q.shape[:3], K)
        for i in range(n):
            g, ig = i % d, i // d
            members = list(range(g, n, d))
            s = min(max(ig - K // 2, 0), len(members) - K)
            for j in range(K):
                nb = members[s + j]
                out[:, :, i, j] = (q[:, :, i] * k[:, :, nb]).sum(-1) + rpb[:, s + j - ig + K - 1]
        return out
    torch.manual_seed(0)
    for n, K, d in [(20, 5, 1), (23, 3, 4), (30, 7, 2)]:
        q, k, v = (torch.randn(1, 2, n, 4) for _ in range(3))
        rpb = torch.randn(2, 2 * K - 1)
        a = N.natten1dqkrpb(q, k, rpb, K, d)
        assert torch.allclose(a, ref_1d(q, k, rpb, K, d), atol=1e-5)
        p = a.softmax(-1)
        nb, _ = N._idx(n, K, d, "cpu")
        direct = torch.stack([(p[:, :, i, :, None] * v[:, :, nb[i]]).sum(2) for i in range(n)], 2)
        assert torch.allclose(N.natten1dav(p, v, K, d), direct, atol=1e-5)
    q, k = torch.randn(1, 2, 4, 9, 4), torch.randn(1, 2, 4, 9, 4)
    rpb = torch.zeros(2, 5, 5)
    a = N.natten2dqkrpb(q, k, rpb, 3, 1)
    assert a.shape == (1, 2, 4, 9, 9)
    # 2D with no bias is the product of the two 1D neighbourhoods: corner (0, 0) sees rows 0-2, columns 0-2
    assert torch.allclose(a[0, 0, 0, 0, 4], (q[0, 0, 0, 0] * k[0, 0, 1, 1]).sum(), atol=1e-5)


def test_song_sections_label_samples_and_steer_mining():
    from digitalcrate.sections import of_sample, adjust
    secs = [(0.0, 20.0, "intro"), (20.0, 50.0, "verse"), (50.0, 70.0, "chorus"), (70.0, 80.0, "outro")]
    assert of_sample(secs, 18.0, 30.0) == "verse" and of_sample(secs, 72.0, 75.0) == "outro"
    assert of_sample([], 1, 2) is None
    c = adjust([dict(start=2.0, end=6.0, quality=0.5, kind="free"),       # in the intro: a little bonus
                dict(start=30.0, end=34.0, quality=0.5, kind="free"),     # in a verse: unchanged
                dict(start=46.0, end=54.0, quality=0.5, kind="loop"),     # a loop across verse -> chorus
                dict(start=52.0, end=60.0, quality=0.5, kind="loop")], secs)
    assert c[0]["quality"] > 0.5 and c[1]["quality"] == 0.5 and c[2]["quality"] < 0.5 and c[3]["quality"] == 0.5
    assert [x["section"] for x in c] == ["intro", "verse", "verse", "chorus"]


def _chords(seq, secs_each, sr=SR):
    """Held triads with a little air, one after another: seq like [(57, 'm'), (53, '')] (root MIDI note, quality)."""
    out = []
    rng = np.random.default_rng(3)
    for root, q in seq:
        t = np.arange(int(secs_each * sr)) / sr
        notes = [root, root + (3 if q == "m" else 4), root + 7, root + 12]
        y = sum(np.sin(2 * np.pi * 440 * 2 ** ((n - 69) / 12) * t) for n in notes) / len(notes)
        out.append(y + 0.01 * rng.standard_normal(len(t)))
    y = np.concatenate(out)
    return (0.4 * y).astype(np.float32)


def test_pads_hold_their_chords_and_moving_passages_dont(tmp_path):
    pytest.importorskip("madmom")
    import pretty_midi
    from digitalcrate import pads
    a = pads.analyze(_chords([(57, "m")], 10.0))  # A minor, held
    assert a["names"] == ["Am"] and pads.is_pad(a)
    b = pads.analyze(_chords([(57, "m"), (53, ""), (48, ""), (55, "")], 3.0))  # Am F C G: a progression
    assert b["n"] >= 3 and not pads.is_pad(b)
    assert pads.where(dict(subtype="Free", instrument="strings"), b) == (pads.STRINGS, "Free")
    assert pads.where(dict(subtype="Free", instrument="pad"), a) == (pads.PADS, "Free")
    # two chords rocking back and forth is still a pad
    c = pads.analyze(_chords([(57, "m"), (53, ""), (57, "m"), (53, "")], 3.0))
    assert set(c["names"]) == {"Am", "F"} and c["n"] == 2
    # mining: a held stretch then a moving one; with bar lines the cut is whole bars from the chord change
    y = np.concatenate([_chords([(57, "m")], 8.0), _chords([(48, ""), (55, ""), (50, "m"), (52, "")], 1.0)])
    found = pads.find(y, SR, bar_times=np.arange(0, 12.1, 2.0))
    assert found and found[0][0] == 0.0 and found[0][2] in (2, 4) and found[0][1] <= 8.2
    assert pads.find(y, SR)[0][2] is None  # no tempo: a free cut along the hold
    # the chords as MIDI, and the note that plays the pad as recorded
    mid = pads.chord_midi([(0, 4, "Am"), (4, 8, "F")], tmp_path / "c.mid", bpm=90)
    pm = pretty_midi.PrettyMIDI(str(mid))
    first = sorted(n.pitch % 12 for n in pm.instruments[0].notes if n.start == 0)
    assert first == [0, 4, 9] and len(pm.instruments[0].notes) == 6
    assert pads.root_note([(0, 6, "Am"), (6, 8, "F")]) == 57 and pads.root_note([(0, 6, "D")]) == 62


MOVE_SCRIPT = r'''
import json, soundfile as sf, numpy as np
from digitalcrate import config as C
from digitalcrate.db import connect
from digitalcrate.recat import move_sample
con = connect()
old = "Pads & Atmospheres/Free/Pad_08A-Am_free_X-Y_0m10s_abc123.wav"
(C.LIB_ROOT / old).parent.mkdir(parents=True, exist_ok=True)
sf.write(str(C.LIB_ROOT / old), np.zeros((4410, 2), np.float32), 44100)
con.execute("INSERT INTO tracks (id, path, status) VALUES (1, 'x.wav', 'done')")
con.execute("INSERT INTO samples (id, track_id, category, subtype, kind, path) VALUES ('abc123', 1, 'Pads & Atmospheres', 'Free', 'free', ?)", (old,))
con.execute("CREATE TABLE IF NOT EXISTS sketches (name TEXT, state TEXT)")
con.execute("INSERT INTO sketches (name, state) VALUES ('s', ?)", (json.dumps({"lanes": [{"path": old}]}),))
con.execute("INSERT INTO events (ts, path, sample_id, type) VALUES (0, ?, 'abc123', 'play')", (old,))
new = move_sample(con, con.execute("SELECT * FROM samples WHERE id='abc123'").fetchone(), "Strings & Orchestral", "Free")
con.commit()
assert new.startswith("Strings & Orchestral/Free/Strings_"), new
assert (C.LIB_ROOT / new).exists() and not (C.LIB_ROOT / old).exists()
assert json.loads(con.execute("SELECT state FROM sketches").fetchone()[0])["lanes"][0]["path"] == new
assert con.execute("SELECT path FROM events").fetchone()[0] == new
assert con.execute("SELECT new FROM moved WHERE old=?", (old,)).fetchone()[0] == new
print("MOVED OK")
'''


def test_moving_a_sample_keeps_every_reference(tmp_path):
    import os, subprocess, sys
    env = dict(os.environ, DIGITALCRATE_LIBRARY=str(tmp_path / "lib"), DIGITALCRATE_MUSIC=str(tmp_path / "m"),
               DIGITALCRATE_CONFIG=str(tmp_path / "cfg.toml"))
    (tmp_path / "cfg.toml").write_text(f'library = "{tmp_path / "lib"}"\nmusic = "{tmp_path / "m"}"\n')
    r = subprocess.run([sys.executable, "-c", MOVE_SCRIPT], env=env, capture_output=True, text=True)
    assert "MOVED OK" in r.stdout, r.stderr[-2000:]


def test_a_struck_key_is_not_a_pad():
    pytest.importorskip("madmom")
    from digitalcrate import pads
    t = np.arange(int(2.5 * SR)) / SR
    notes = (57, 60, 64)
    key = sum(np.sin(2 * np.pi * 440 * 2 ** ((n - 69) / 12) * t) for n in notes) * np.exp(-t * 2.5) / 3  # struck, dies away
    pad = sum(np.sin(2 * np.pi * 440 * 2 ** ((n - 69) / 12) * t) for n in notes) * np.minimum(1, t / 0.2) / 3  # held
    a, b = pads.analyze(key.astype(np.float32)), pads.analyze(pad.astype(np.float32))
    assert pads.where(dict(kind="oneshot", subtype="One-Shots", instrument="strings"), a) == ("Chords & Keys", "One-Shots")
    assert pads.where(dict(kind="oneshot", subtype="One-Shots", instrument="pad"), b) == (pads.PADS, "One-Shots")


def _job_env(tmp_path):
    """The env for a job run as a subprocess: its own library and the slots on (conftest's DIGITALCRATE_NO_MEMWAIT
    carries over, so memguard never sits waiting for memory)."""
    import os
    (tmp_path / "c.toml").write_text(f'library = "{tmp_path / "lib"}"\n')
    env = dict(os.environ, DIGITALCRATE_LIBRARY=str(tmp_path / "lib"), DIGITALCRATE_CONFIG=str(tmp_path / "c.toml"),
               DIGITALCRATE_NO_MEMWAIT="1")
    env.pop("DIGITALCRATE_NO_SLOT", None)
    return env


def test_heavy_jobs_take_turns(tmp_path):
    """Jobs that load the big models wait for a slot: one for jobs you start, one for library passes."""
    import subprocess, sys, time
    env = _job_env(tmp_path)
    hold = "from digitalcrate.__main__ import _slot;import time,sys;_slot(sys.argv[1]);print('got',flush=True);time.sleep(float(sys.argv[2]))"
    a = subprocess.Popen([sys.executable, "-c", hold, "ytscout", "3"], env=env, stdout=subprocess.PIPE, text=True)
    assert a.stdout.readline().strip() == "got"
    t = time.time()
    b = subprocess.run([sys.executable, "-c", hold, "ingest", "0"], env=env, capture_output=True, text=True)
    assert "waiting for ytscout" in b.stdout and time.time() - t > 1.5  # another job you started: waits its turn
    a.wait()
    t = time.time()
    a = subprocess.Popen([sys.executable, "-c", hold, "ytscout", "3"], env=env, stdout=subprocess.PIPE, text=True)
    a.stdout.readline()
    c = subprocess.run([sys.executable, "-c", hold, "pads", "0"], env=env, capture_output=True, text=True)
    assert "waiting" not in c.stdout  # a library pass has its own slot
    a.wait()


def test_separation_grain_is_measured():
    """A stem that is the mix has no grain; one whose mask flickers frame to frame (musical noise) does."""
    from digitalcrate import grain
    rng = np.random.default_rng(0)
    t = np.arange(3 * SR) / SR
    music = (np.sin(2 * np.pi * 1500 * t) + 0.5 * np.sin(2 * np.pi * 3000 * t) + 0.1 * rng.standard_normal(len(t))).astype(np.float32)
    assert grain.score(music, music) < 0.02
    # musical noise: a separator's mask flickering per frequency, frame to frame
    import librosa
    X = librosa.stft(music, n_fft=2048, hop_length=512)
    noisy = librosa.istft(X * (rng.random(X.shape) > 0.5), hop_length=512, length=len(music))
    assert grain.score(noisy, music) > 0.1  # (the 0.28 line for "grainy" was set by ear on real music)
    assert grain.penalty(0.03) == 1.0 and abs(grain.penalty(0.1) - 0.8) < 1e-6 and abs(grain.penalty(0.5) - 0.6) < 1e-6


def test_alternate_takes_grouping_rules():
    from digitalcrate.takes import same_take, _toks
    s = lambda cat, sub, start, dur: dict(category=cat, subtype=sub, start=start, dur=dur)
    kick1, kick2, snare = s("Percussion", "Kick", 1.0, 0.3), s("Percussion", "Kick", 9.0, 0.3), s("Percussion", "Snare", 5.0, 0.3)
    assert same_take(kick1, kick2, 0.9, 0, set(), set())            # the same drum again
    assert not same_take(kick1, snare, 0.95, 0, set(), set())       # another drum
    assert not same_take(kick1, kick2, 0.99999, 0, set(), set())    # the very same audio
    v1, v2 = s("Vocals", "Phrases", 10, 2.0), s("Vocals", "Phrases", 60, 2.2)
    assert same_take(v1, v2, 0.8, 0.3, _toks("my love"), _toks("oh my love"))        # the same words, pitch differs
    assert not same_take(v1, v2, 0.8, 0.9, _toks("my love"), _toks("don't go now"))  # other words
    p1, p2 = s("Chords & Keys", "Free", 10, 8.0), s("Chords & Keys", "Free", 40, 8.5)
    assert same_take(p1, p2, 0.95, 0.95, set(), set()) and not same_take(p1, p2, 0.95, 0.6, set(), set())  # same notes
    # the same figure again in a changed arrangement: same notes, similar sound, the same shape over time
    assert same_take(p1, p2, 0.85, 0.98, set(), set(), env_sim=0.7)
    assert not same_take(p1, p2, 0.85, 0.98, set(), set(), env_sim=-0.2)   # same key and instruments, another passage
    assert not same_take(p1, s("Chords & Keys", "Free", 12, 8.0), 0.95, 0.95, set(), set())  # overlapping cuts
    assert not same_take(p1, s("Chords & Keys", "Free", 40, 2.0), 0.95, 0.95, set(), set())  # very different lengths


def _fake_stem_song(tmp, tid, bpm, pc, scale, chroma_pc, monkeypatch=None):
    """A prepared song for the stem mixer without a separator: 24 bars of a held triad on each stem."""
    import json, soundfile as sf
    from digitalcrate import stems
    d = stems.DIR / f"t{tid}"
    d.mkdir(parents=True, exist_ok=True)
    bar = 240.0 / bpm
    nb = 24
    t = np.arange(int(nb * bar * SR)) / SR
    y = (0.3 * sum(np.sin(2 * np.pi * 220 * 2 ** ((chroma_pc + k - 9) / 12) * t) for k in (0, 4, 7))).astype(np.float32)
    for k in stems.STEMS:
        sf.write(str(d / f"{k}.flac"), np.stack([y, y]).T, SR, format="FLAC", subtype="PCM_16")
    ch = np.zeros(12); ch[[chroma_pc, (chroma_pc + 4) % 12, (chroma_pc + 7) % 12]] = 1; ch /= np.linalg.norm(ch)
    e = np.zeros((4, 512), np.float16); e[:, tid % 512] = 1
    np.save(d / "emb.npy", e)
    meta = dict(track=tid, artist=f"A{tid}", title=f"T{tid}", bpm=bpm, pc=pc, scale=scale, camelot="8B",
                bars=[round(b * bar, 4) for b in range(nb + 1)], act={k: [1.0] * nb for k in stems.STEMS},
                chroma=[ch.round(3).tolist()] * nb, stems=list(stems.STEMS), separated=False)
    (d / "meta.json").write_text(json.dumps(meta))


def test_stem_mixer_renders_fits_and_learns(tmp_path, monkeypatch, stems_scratch):
    import soundfile as sf
    stems = stems_scratch
    _fake_stem_song(tmp_path, 1, 100, 0, "major", 0)    # C major, playing C
    _fake_stem_song(tmp_path, 2, 110, 2, "major", 2)    # D major, playing D
    _fake_stem_song(tmp_path, 3, 100, 0, "major", 6)    # says C major but plays F#: a wrong key on file
    _fake_stem_song(tmp_path, 4, 140, 0, "major", 0)    # too fast for drums at 100, and too slow for half-time
    _fake_stem_song(tmp_path, 5, 200, 0, "major", 0)    # twice the tempo: fits half-time (two of its bars per bar)
    lib = stems.library()
    assert set(lib) == {1, 2, 3, 4, 5}
    # a part is exactly n bars at the mixer's tempo, whatever the song's own tempo
    f = stems.render(2, "other", 4, 2, 100, semis=-2)
    info = sf.info(str(f))
    assert info.frames == round(2 * 240 / 100 * SR)
    # keys: D major comes down two semitones to C; relative minor counts as the same key
    assert stems.key_semis(lib[2], (0, "major")) == -2 and stems.key_semis(lib[1], (9, "minor")) == 0
    assert stems.parse_key("F#m") == (6, "minor") and stems.parse_key("Bb") == (10, "major")
    # harmony fit: the same notes after shifting = 1; a song that plays something else than its key says, low
    a, b, c = (lib[1], 0, 4, 0), (lib[2], 0, 4, -2), (lib[3], 0, 4, 0)
    assert stems.fit(a, b) > 0.98 and stems.fit(a, c) < 0.4
    # picking a bass part under song 1's "other": never the too-fast song, and the one that fits wins
    con = stems._db()
    state = dict(bpm=100, key=None, slots=dict(other=dict(track=1, bar0=0, n=4, off=0)))
    picks = [stems.pick("bass", state, rng=np.random.default_rng(k)) for k in range(12)]
    assert all(p["track"] != 1 for p in picks)             # not the song already playing
    assert sum(p["track"] == 3 for p in picks) <= 1        # the one that clashes loses
    # a slot's own semitones move that slot against the key; they don't move the key (and so every other slot)
    st2 = dict(bpm=100, key=None, slots=dict(other=dict(track=1, bar0=0, n=4, off=0), bass=dict(track=2, bar0=0, n=4, off=0)))
    i0 = stems.info(st2)
    st2["slots"]["other"]["off"] = 3
    i1 = stems.info(st2)
    assert i1["key"] == i0["key"] and i1["slots"]["bass"]["semis"] == i0["slots"]["bass"]["semis"]
    assert i1["slots"]["other"]["semis"] == i0["slots"]["other"]["semis"] + 3
    # the dice moves through the library: songs a slot dealt lately sit out (up to a quarter of what's on offer)
    assert 5 in {stems.pick("bass", state, rng=np.random.default_rng(k))["track"] for k in range(6)}
    assert 5 not in {stems.pick("bass", state, rng=np.random.default_rng(k), avoid=[5])["track"] for k in range(6)}
    # tempo: drums stretch well only within about -20% / +25%, at the song's tempo, half or double
    assert stems.best_k(lib[4], 100, "drums") is None and stems.best_k(lib[5], 100, "drums")[0] == 2
    drums = [stems.pick("drums", state, rng=np.random.default_rng(k)) for k in range(12)]
    assert all(p["track"] != 4 for p in drums) and any(p["track"] == 5 and p["k"] == 2 for p in drums)
    f2 = stems.render(5, "drums", 0, 2, 100, k=2)          # 2 mixer bars = 4 of its bars, still exactly 2 bars long
    assert sf.info(str(f2)).frames == round(2 * 240 / 100 * SR)
    # you chose the song: its best bars, even at a tempo the dice would skip
    assert stems.pick("drums", state, track=4)["track"] == 4
    # one chord throughout is as still as it gets
    assert stems.still(lib[1], 0, 4) > 0.99
    assert stems.info(dict(state, slots=dict(state["slots"], bass=dict(track=2, bar0=0, n=4, off=0))))["fit"] > 0.98
    # any number of slots, several of one stem: slots have ids and carry their stem
    two = dict(bpm=100, key=None, slots=dict(a=dict(stem="other", track=1, bar0=0, n=4, off=0),
                                             b=dict(stem="other", track=2, bar0=0, n=4, off=0)))
    assert set(stems.info(two)["slots"]) == {"a", "b"} and stems.info(two)["fit"] > 0.98
    p = stems.pick("other", two, slot="b", rng=np.random.default_rng(0))
    assert p["stem"] == "other" and p["track"] not in (1, 2)   # not what a plays, not what b had
    assert stems.log("like", two) == 2 and stems.log("kept", two, "b") == 1
    stems._db().execute("DELETE FROM stem_events").connection.commit()
    # other stretches of the same stem in the same song, for stepping through its takes
    al = stems.alts(two, "b")
    assert len(al) >= 2 and all(a["track"] == 2 for a in al) and len({a["bar0"] for a in al}) == len(al)
    # every part comes out equally loud, and a stem that is all but silent in its song isn't offered
    import json as _json
    y, _ = sf.read(str(stems.render(1, "other", 0, 2, 100)))
    assert abs(float(np.sqrt(np.mean(y ** 2))) - stems.TARGET_RMS) < 0.01
    sf.write(str(stems.DIR / "t3" / "drums.flac"), np.zeros((24 * int(2.4 * SR), 2), np.float32), SR, format="FLAC", subtype="PCM_16")
    m3 = _json.loads((stems.DIR / "t3" / "meta.json").read_text()); m3.pop("level", None); m3["stems"] = list(stems.STEMS)
    assert "drums" not in stems._levels(3, m3)["stems"] and "other" in m3["stems"]
    # learning: the guesses until a dozen ratings; then the weights move toward what you rated
    w0, n0 = stems.weights(con)
    assert n0 == 0 and np.allclose(w0, stems.W0)
    good = dict(state, slots=dict(state["slots"], bass=dict(track=2, bar0=0, n=4, off=0)))
    bad = dict(state, slots=dict(state["slots"], bass=dict(track=3, bar0=0, n=4, off=0)))
    for _ in range(8):
        stems.log("like", good, "bass"); stems.log("dislike", bad, "bass")
    w1, n1 = stems.weights(con)
    assert n1 == 16 and w1[stems.FEATURES.index("fit")] > stems.W0[stems.FEATURES.index("fit")]


def test_a_saved_loop_keeps_its_length_and_its_start(monkeypatch):
    """Loop crossfade: the file is exactly the selection, its start untouched, and its end leads back into its start
    (it used to blend the tail into the head: a ghost of the ending at the start, and a file shorter than selected)."""
    from digitalcrate import edit
    t = np.arange(3 * SR) / SR
    src = np.stack([np.sin(2 * np.pi * 220 * t) * (0.4 + 0.3 * t / 3)] * 2).astype(np.float32)  # rising, so head != tail
    monkeypatch.setattr(edit, "_load", lambda rel: src.copy())
    y, _ = edit.render("x.wav", dict(start=1.0, end=2.0, loop_xfade=50, normalize=False))
    a, n = SR, SR
    assert y.shape[1] == n                                              # exactly the selection: one second, not less
    assert np.allclose(y[:, :2000], src[:, a:a + 2000], atol=1e-4)      # the start is the source's, nothing blended in
    assert abs(float(y[0, -1]) - float(src[0, a - 1])) < 0.02           # the end arrives where the start picks up
    jump = abs(float(y[0, 0]) - float(y[0, -1]))
    raw = abs(float(src[0, a]) - float(src[0, a + n - 1]))
    assert jump < 0.03 and jump < raw                                    # seamless at the loop point
    # nothing before the selection to blend from: still the exact length, with a 3 ms fade either side
    z, _ = edit.render("x.wav", dict(start=0.0, end=1.0, loop_xfade=50, normalize=False))
    assert z.shape[1] == SR and abs(float(z[0, 0])) < 1e-3 and abs(float(z[0, -1])) < 1e-3
    # stretched: the length is the stretched selection's, and the start is still clean
    w, _ = edit.render("x.wav", dict(start=1.0, end=2.0, stretch=1.5, loop_xfade=50, normalize=False))
    assert abs(w.shape[1] - 1.5 * SR) < 0.02 * SR


def test_pause_stops_jobs_and_resume_lists_them(tmp_path):
    """⏸ pause: a job stops at its next checkpoint and notes itself; resume gives the list back and clears the pause."""
    import subprocess, sys
    env = _job_env(tmp_path)
    job = "import sys;sys.argv=['x','pads','--mine'];from digitalcrate.memguard import breathe;breathe();print('RAN')"
    run = lambda code: subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True)
    assert "RAN" in run(job).stdout                                       # not paused: carries on
    run("from digitalcrate.memguard import pause;pause()")
    r = run(job)
    assert "RAN" not in r.stdout and "PAUSED" in r.stdout and r.returncode == 0   # paused: stops cleanly
    run(job)                                                              # noted once, not twice
    out = run("from digitalcrate.memguard import paused_jobs,resume,paused;print(paused_jobs()['jobs']);print(resume());print(paused())").stdout
    assert out.count("{'kind': 'pads', 'args': ['--mine']}") == 2 and out.strip().endswith("False")
    assert "RAN" in run(job).stdout                                       # resumed: runs again


def test_stem_snapshot_counts_as_a_weak_yes(tmp_path, monkeypatch, stems_scratch):
    """📸 a snapshot teaches the stem mixer like locking a part does: a yes of weight 0.6, for the slots it names."""
    stems = stems_scratch
    _fake_stem_song(tmp_path, 1, 100, 0, "major", 0)
    _fake_stem_song(tmp_path, 2, 110, 2, "major", 2)
    state = dict(bpm=100, key="C", slots=dict(other=dict(stem="other", track=1, bar0=0, n=4, off=0),
                                              bass=dict(stem="bass", track=2, bar0=0, n=4, off=0)))
    assert stems.log("snap", state, "bass") == 1      # one slot
    assert stems.log("snap", state) == 2              # every slot
    rows = stems._db().execute("SELECT kind, stem, y, w FROM stem_events ORDER BY rowid").fetchall()
    assert [(r["kind"], r["y"], r["w"]) for r in rows] == [("snap", 1, 0.6)] * 3
    assert rows[0]["stem"] == "bass"


def test_stem_picture_is_the_whole_stem(tmp_path, monkeypatch, stems_scratch):
    stems = stems_scratch
    _fake_stem_song(tmp_path, 1, 100, 0, "major", 0)
    m = stems.library()[1]
    r = stems.peaks(1, "other")
    pk = np.fromfile(r["path"], dtype=np.uint8)
    assert r["rate"] == 400 and r["n"] == len(pk) and abs(len(pk) - r["dur"] * 400) <= 1
    assert abs(r["dur"] - m["bars"][-1]) < 0.5 and r["bars"] == m["bars"] and pk.max() == 255
    made = r["path"].stat().st_mtime_ns
    assert stems.peaks(1, "other")["path"].stat().st_mtime_ns == made          # made once, then kept
    with pytest.raises(KeyError):
        stems.peaks(999, "other")


def test_parts_take_fractions_of_a_semitone_and_drums_take_your_offset(tmp_path, stems_scratch):
    import soundfile as sf
    stems = stems_scratch
    _fake_stem_song(tmp_path, 1, 100, 0, "major", 0)    # C major
    _fake_stem_song(tmp_path, 2, 110, 2, "major", 2)    # D major
    a, b, c = (stems.render(1, "other", 0, 2, 100, semis=s) for s in (0, 0.5, 1))
    assert len({a, b, c}) == 3 and sf.info(str(b)).frames == round(2 * 240 / 100 * SR)
    assert stems.render(1, "other", 0, 2, 100, semis=0.5) == b
    d0, d2 = stems.render(1, "drums", 0, 2, 100, semis=0), stems.render(1, "drums", 0, 2, 100, semis=2)
    assert d0 != d2 and not np.allclose(sf.read(str(d0))[0], sf.read(str(d2))[0])
    st = dict(bpm=100, key="C", slots=dict(drums=dict(stem="drums", track=1, bar0=0, n=2, off=2),
                                           bass=dict(stem="bass", track=2, bar0=0, n=2, off=1)))
    i = stems.info(st)["slots"]
    assert i["drums"]["semis"] == 2 and i["bass"]["semis"] == -1
    # a pitch area of +0.4 st sounds so, but its notes are named by the nearest semitone: the harmony as without it
    near = dict(st, slots=dict(st["slots"], bass=dict(st["slots"]["bass"], pr=[[0, 32, 0.4]])))
    up, one = (dict(st, slots=dict(st["slots"], bass=dict(st["slots"]["bass"], pr=[[0, 32, v]]))) for v in (0.6, 1))
    assert stems.info(near)["slots"]["bass"]["pr"][0]["semis"] == 0.4
    (W0, _), (W4, _), (W6, _), (W1, _) = (stems._cycle_long(x, 2) for x in (st, near, up, one))
    assert np.allclose(W0, W4) and np.allclose(W1, W6) and not np.allclose(W0, W1)


def test_a_cached_legacy_loop_survives_a_missing_stem(tmp_path, monkeypatch, stems_scratch):
    import hashlib

    stems = stems_scratch
    _fake_stem_song(tmp_path, 1, 100, 0, "major", 0)
    made = stems.render(1, "other", 1, 4, 100, semis=-1)
    legacy_key = hashlib.sha1(b"1|other|1|4|1.0|100.00|-1|v3").hexdigest()[:16]
    old = made.rename(stems.CACHE / f"{legacy_key}.wav")
    (stems.DIR / "t1" / "other.flac").unlink()
    with pytest.raises(FileNotFoundError):
        stems.peaks(1, "other")
    assert stems.render(1, "other", 1, 4, 100, semis=-1) == old
    with pytest.raises(RuntimeError):
        stems.render(1, "other", 1, 4, 100, semis=-1.5)


def test_legacy_whole_song_loops_keep_their_original_source_span(tmp_path, monkeypatch, stems_scratch):
    import soundfile as sf

    stems = stems_scratch
    _fake_stem_song(tmp_path, 1, 100, 0, "major", 0)
    bars = len(stems.library()[1]["bars"]) - 1
    source = np.zeros(bars * round(2.4 * SR), dtype=np.float32)
    source[-round(2.4 * SR):] = tone(220, 2.4)[0]
    sf.write(stems.DIR / "t1" / "other.flac", source, SR)
    kept = stems.render(1, "other", 0, bars, 100, legacy=True)
    full = stems.render(1, "other", 0, bars, 100)
    assert kept != full and sf.info(kept).frames == sf.info(full).frames
    assert np.max(np.abs(sf.read(kept)[0])) == 0
    assert np.max(np.abs(sf.read(full)[0])) > 0.1


def _mash_env(stems_scratch, tmp_path, monkeypatch):
    """Two fake songs in a scratch library for the Mashup export tests -> (stems, part(stem, track, **kw), sections)"""
    from digitalcrate import als
    stems = stems_scratch
    try:
        als.template()
    except FileNotFoundError:
        pytest.skip("needs Ableton Live installed (its empty set is the starting point)")
    if not hasattr(als, "_shipped_extras"):
        als._shipped_extras = als.DEFAULT_EXTRAS
    monkeypatch.setattr(als, "DEFAULT_EXTRAS", ())   # (these tests look at the set without the harmonics, glue and master devices,
    #                                                   which have their own test: test_mashup_export_extras)
    monkeypatch.setattr(stems.C, "ABLETON_SAMPLES", tmp_path / "ableton")
    monkeypatch.setattr(stems.C, "MASHUPS_DIR", tmp_path / "ableton" / "Mashups")
    split = _fake_kit_song(tmp_path, 1, 100)
    stems.make_tops(1, split=split, embed=lambda _: np.ones(512, np.float32))
    _fake_stem_song(tmp_path, 2, 110, 2, "major", 2)
    part = lambda stem, track, **kw: dict(dict(stem=stem, track=track, bar0=4, n=4, k=1, off=0, db=-2), **kw)
    A = dict(label="A", order=["drums", "other", "tops", "bass"], roles={},
             slots=dict(drums=part("drums", 1), other=part("other", 2, ct=25), tops=part("tops", 1), bass=part("bass", 1, cond=1)))
    B = dict(label="B", order=["drums", "other", "bass"], roles={},
             slots=dict(drums=part("drums", 1, db=-8), other=part("other", 2, mute=True), bass=part("bass", 1)))
    C = dict(label="C", order=["bass"], roles={}, slots=dict(bass=part("bass", 1, n=2, k=2, cond=1)))
    return stems, part, [A, B, C]


def _live_set(path):
    import gzip, xml.etree.ElementTree as ET
    return ET.parse(gzip.open(path)).getroot().find("LiveSet")


def test_mashup_exports_a_live_set(tmp_path, monkeypatch, stems_scratch):
    """The mashup as a Live set, dry: a track per slot, the sections end to end with a locator each, every part a
    looping clip of exactly its bars; a snapshot's own level is the clip's gain, and a muted slot has no clip."""
    import gzip, xml.etree.ElementTree as ET
    import soundfile as sf
    stems, part, (A, B, C) = _mash_env(stems_scratch, tmp_path, monkeypatch)
    r = stems.export("Unit mash", 100, "C", [A, B, C], bars=8, reveal=False, layout="arrangement")
    assert (r["layout"], r["scenes"]) == ("arrangement", 0)
    assert (r["tracks"], r["clips"], r["sections"]) == (4, 7, 3)
    dest = tmp_path / "ableton" / "Mashups" / "Unit mash"
    ls = ET.parse(gzip.open(dest / r["als"])).getroot().find("LiveSet")
    assert [(l.find("Time").get("Value"), l.find("Name").get("Value")) for l in ls.iter("Locator")] == [("0", "A"), ("32", "B"), ("64", "C")]
    tr = [t for t in ls.find("Tracks") if t.tag == "AudioTrack"]
    clips = [list(t.iter("AudioClip")) for t in tr]
    assert [len(c) for c in clips] == [2, 1, 1, 3]                              # the muted "other" has no clip in B
    d0, d1 = clips[0]
    assert (d0.get("Time"), d0.find("CurrentEnd").get("Value"), d0.find("Loop/LoopEnd").get("Value"), d0.find("Loop/LoopOn").get("Value")) == ("0", "32", "16", "true")
    assert abs(float(d1.find("SampleVolume").get("Value")) - 10 ** (-6 / 20)) < 1e-3   # 6 dB lower in B: the clip's gain
    assert abs(float(tr[0].find("DeviceChain/Mixer/Volume/Manual").get("Value")) - 10 ** (-2 / 20)) < 1e-3
    for f in (dest / "Parts").glob("*.wav"):                                    # every part is exactly its bars at the tempo
        i = sf.info(str(f))
        assert i.frames == round(4 * 240 / 100 * SR) or (f.name.startswith("Bass") and i.frames == round(2 * 240 / 100 * SR))
    assert "-1.75st" in next(f.name for f in (dest / "Parts").glob("Other*"))  # D major to C plus 25 cents
    assert tr[2].find("Name/EffectiveName").get("Value").startswith("Tops")
    assert next((dest / "Parts").glob("Tops*")).read_bytes() == stems.render(1, "tops", 4, 4, 100).read_bytes()
    bass_files = {f.read_bytes() for f in (dest / "Parts").glob("Bass*")}
    assert bass_files == {stems.render(1, "bass", 4, n, 100, k=k, cond=cond).read_bytes()
                          for n, k, cond in [(4, 1, 0), (4, 1, 1), (2, 2, 1)]}
    assert len(bass_files) == 3


def test_mashup_exports_session_scenes(tmp_path, monkeypatch, stems_scratch):
    """Session layout: a scene per snapshot named after it, as many clip slots on every track; a clip where the
    track plays, looping over the part's own length; an empty slot with its stop button where it is muted or absent;
    nothing in the Arrangement. "both" adds the arrangement as the "arrangement" layout writes it."""
    import xml.etree.ElementTree as ET
    stems, part, (A, B, C) = _mash_env(stems_scratch, tmp_path, monkeypatch)
    dest = tmp_path / "ableton" / "Mashups" / "Unit mash"
    r = stems.export("Unit mash", 100, "C", [A, B, C], bars=8, reveal=False)
    assert (r["layout"], r["scenes"], r["tracks"], r["clips"]) == ("session", 3, 4, 7)
    ls = _live_set(dest / r["als"])
    assert [s.find("Name").get("Value") for s in ls.find("Scenes")] == ["A", "B", "C"]
    assert len({s.get("Id") for s in ls.find("Scenes")}) == 3
    assert not list(ls.iter("Locator"))
    tr = [t for t in ls.find("Tracks") if t.tag == "AudioTrack"]
    assert not [c for t in tr for c in t.iter("ArrangerAutomation") if list(c.iter("AudioClip"))]
    for t in tr:
        for seq in ("MainSequencer", "FreezeSequencer"):
            csl = t.find(f"DeviceChain/{seq}/ClipSlotList")
            assert [s.get("Id") for s in csl] == ["0", "1", "2"]
            assert all(s.find("HasStop").get("Value") == "true" for s in csl)
        assert not list(t.find("DeviceChain/FreezeSequencer").iter("AudioClip"))
        assert t.find("DeviceChain/Mixer/Speaker/Manual").get("Value") == "true"
    for t in ls.find("Tracks"):
        if t.tag == "ReturnTrack":
            assert not len(t.find("DeviceChain/FreezeSequencer/ClipSlotList"))
    slot = lambda t, k: t.find(f"DeviceChain/MainSequencer/ClipSlotList")[k].find("ClipSlot/Value/AudioClip")
    names = [t.find("Name/EffectiveName").get("Value").split(" ")[0] for t in tr]
    assert names == ["Drums", "Other", "Tops", "Bass"]
    played = [[slot(t, k) is not None for k in range(3)] for t in tr]
    assert played == [[True, True, False], [True, False, False], [True, False, False], [True, True, True]]
    d1 = slot(tr[0], 1)
    v = lambda c, p: c.find(p).get("Value")
    assert (d1.get("Time"), v(d1, "CurrentStart"), v(d1, "CurrentEnd"), v(d1, "Loop/LoopStart"), v(d1, "Loop/LoopEnd"),
            v(d1, "Loop/LoopOn"), v(d1, "Loop/OutMarker"), v(d1, "IsWarped")) == ("0", "0", "16", "0", "16", "true", "16", "true")
    assert abs(float(v(d1, "SampleVolume")) - 10 ** (-6 / 20)) < 1e-3       # the snapshot's own level: the clip's gain
    assert v(slot(tr[3], 2), "Loop/LoopEnd") == "8"                          # C's bass is 2 bars: the clip loops 2 bars
    clips = list(ls.iter("AudioClip"))
    assert len(clips) == 7 and len({c.get("Id") for c in clips}) == 7
    targets = [e.get("Id") for e in ls.iter() if als_pointee(e.tag) and e.get("Id")]
    assert len(targets) == len(set(targets)) and max(map(int, targets)) < int(ls.find("NextPointeeId").get("Value"))
    ET.tostring(ls)

    arr = _live_set(dest / stems.export("Unit mash", 100, "C", [A, B, C], bars=8, reveal=False, layout="arrangement")["als"])
    both = _live_set(dest / stems.export("Unit mash", 100, "C", [A, B, C], bars=8, reveal=False, layout="both")["als"])
    ev = lambda l: [[(c.get("Time"), ET.tostring(c.find("Loop"))) for c in t.iter("ArrangerAutomation") for c in c.iter("AudioClip")]
                    for t in l.find("Tracks") if t.tag == "AudioTrack"]
    assert ev(both) == ev(arr) and sum(map(len, ev(arr))) == 7
    assert len(arr.find("Scenes")) == 8                                       # the arrangement layout leaves the template's scenes
    assert [s.find("Name").get("Value") for s in both.find("Scenes")] == ["A", "B", "C"]
    assert len(list(both.iter("AudioClip"))) == 14
    with pytest.raises(ValueError):
        stems.export("Unit mash", 100, "C", [A], reveal=False, layout="clips")


def test_strip_run_is_planned_as_the_play_strip_plays():
    """The strip's run (mix/strip.py), as studio.js's BL and PB play it: rows by slot (same, change, enter, exit,
    empty), a layer's settings from its own transition or the nearest earlier one (else filter handoff over it all),
    every snapshot held `hold` bars then the transition over its own bars, ending on the last after its hold; a part's
    span from its window in to its window out, a cut at the midpoint with a short ramp, and a layer that stays carries
    on (its level glides)."""
    from digitalcrate.mix import strip as S
    shot = lambda **kw: dict(dict(stem="oneshot", sample="Vocals/x.wav", steps=[0, 8], n=1, every=1, db=0), **kw)
    part = lambda **kw: dict(dict(stem="bass", track=1, bar0=4, n=4, k=1, off=0, db=-2), **kw)
    A = dict(order=["os", "bass", "pad"], roles={}, slots=dict(os=shot(), bass=part(), pad=shot(stem="pad", steps=[0])))
    B = dict(order=["os", "bass", "pad"], roles={}, slots=dict(os=shot(db=-6), bass=part(db=-8), pad=shot(stem="pad", steps=[0], mute=True)))
    C = dict(order=["os", "bass", "pad"], roles={}, slots=dict(os=shot(db=-6), bass=part(bar0=8), pad=shot(stem="pad", steps=[])))
    rows = S.strip_rows(A, B)
    assert [(r["id"], r["kind"]) for r in rows] == [("os", "change"), ("bass", "same"), ("pad", "exit")]  # a one-shot's level is a change
    assert [r["kind"] for r in S.strip_rows(B, C)] == ["same", "change", "empty"]                     # no steps: absent
    trans = [dict(bars=4, layers=dict(os=dict(style="xfade", win="second"))), dict(bars=3, layers={})]
    assert S.strip_trans(trans, 0, rows)["layers"] == dict(os=dict(style="xfade", win="second"), pad=dict(style="filter", win="all"))
    assert S.strip_trans(trans, 1, S.strip_rows(B, C)) == dict(bars=8, layers=dict(bass=dict(style="filter", win="all")))  # 3: not a length
    assert S.hold_of(16) == 16 and S.hold_of(None) == 8 and S.hold_of(5) == 8
    trans[1] = dict(bars=2, layers=dict(bass=dict(style="xfade", win="cut")))
    P = S.strip_plan([A, B, C], trans, 4, 100)
    assert P["starts"] == [0, 32, 56] and P["end"] == 72 and P["hold"] == 4
    assert [(t["start"], t["end"], t["label"]) for t in P["trans"]] == [(16, 32, "A › B"), (48, 56, "B › C")]
    sp = P["spans"]
    assert set(sp) == {(0, "os"), (0, "bass"), (0, "pad"), (1, "os"), (1, "bass"), (2, "os"), (2, "bass")}
    assert (sp[0, "os"]["start"], sp[0, "os"]["end"], sp[0, "os"]["out"]) == (0, 32, (24, 32, "xfade", False))
    assert (sp[1, "os"]["start"], sp[1, "os"]["ins"]) == (24, (24, 32, "xfade", False))
    assert sp[0, "bass"]["end"] == 32 and sp[0, "bass"]["glide"] == (16, 32, -6) and sp[1, "bass"]["cont"] == 0
    cut = 0.03 * 100 / 60
    assert sp[1, "bass"]["out"] == (52, 52 + cut, "xfade", True) and sp[2, "bass"]["start"] == 52
    assert sp[0, "pad"]["out"] == (16, 32, "filter", False) and sp[2, "os"]["cont"] == 1 and sp[2, "os"]["end"] == 72
    lanes = S.strip_lanes(sp)
    assert lanes[0, "os"] == 0 and lanes[1, "os"] == 1 and lanes[2, "os"] == 1      # (it carries on where it is)
    assert lanes[0, "bass"] == lanes[1, "bass"] == 0 and lanes[2, "bass"] == 1
    two = {(0, "x"): dict(start=0, end=10, cont=None), (1, "x"): dict(start=20, end=30, cont=None)}
    assert S.strip_lanes(two) == {(0, "x"): 0, (1, "x"): 0}                         # one after the other: one track
    assert S.strip_lanes(two, sig=lambda k: k[0]) == {(0, "x"): 0, (1, "x"): 1}     # devices set another way: another
    # the envelopes: a crossfade's cosine out, the glide's level, the filter handoff's cutoff and edges, a cut's ramp
    val = lambda ev, t: float(np.interp(t, [e[0] for e in ev], [e[1] for e in ev]))
    g = S.strip_envelopes([sp[0, "os"]])["gain"]
    assert g[0] == (S.ENV_START, 1.0) and abs(val(g, 28) - np.cos(np.pi / 4)) < 1e-9 and g[-1] == (32, 0.0)
    g = S.strip_envelopes([sp[0, "bass"], sp[1, "bass"]])["gain"]
    assert abs(val(g, 24) - 10 ** (-3 / 20)) < 1e-9 and (32, 10 ** (-6 / 20)) in g and (32, 1.0) in g   # glides, then B's own level
    assert abs(val(g, 52 + cut / 2) - 0.5) < 1e-9 and g[-1][1] == 0
    e = S.strip_envelopes([sp[0, "pad"]])
    assert e["lp"] is None and e["hp"][0] == (S.ENV_START, S.HP_PARK) and abs(val(e["hp"], 24) - 20 * 1000 ** 0.5) < 1e-6
    assert e["hp"][-1] == (32, S.HP_PARK) and val(e["gain"], 16.8) == 1.0 and abs(val(e["gain"], 31.6) - 0.5) < 1e-9
    e = S.strip_envelopes([sp[2, "bass"]])
    assert e["gain"][0] == (S.ENV_START, 0.0) and e["gain"][1] == (52, 0.0) and e["gain"][-1] == (72, 1.0) and e["hp"] is None


def test_livecal_compares_a_strip_bounce_with_the_strip(tmp_path):
    """livecal.analyze_strip: a bounce of the strip export against the strip's render, lined up (the bounce 5 ms
    late), brought to one level (the bounce 6 dB down), then bar by bar between the locators: a bar that differs
    stands out, the rest match."""
    import soundfile as sf
    from digitalcrate import livecal
    rng = np.random.default_rng(3)
    bpm, sr = 120.0, 8000
    bar = int(2.0 * sr)
    ref = rng.standard_normal((6 * bar, 2)) * 0.1
    bounce = np.concatenate([np.zeros((40, 2)), ref * 0.5])[:6 * bar]   # 40 samples: 5 ms late
    bounce[4 * bar + 100:5 * bar] = rng.standard_normal((bar - 100, 2)) * 0.05   # bar 5: something else
    sf.write(tmp_path / "b.wav", bounce, sr); sf.write(tmp_path / "r.wav", ref, sr)
    r = livecal.analyze_strip(tmp_path / "b.wav", tmp_path / "r.wav", bpm, [(0, "A"), (8, "A › B"), (16, "B")], 24, sr=sr)
    assert r["lag_ms"] == 5.0
    assert [(x["name"], x["bars"]) for x in r["stretches"]] == [("A", [1, 2]), ("A › B", [3, 4]), ("B", [5, 6])]
    assert r["stretches"][0]["corr_min"] > 0.99 and abs(r["stretches"][0]["level_db"]) < 0.3
    assert r["worst"][0][0] == 5 and r["worst"][0][2] < 0.2


def test_snapshot_letters_and_names_in_the_strip():
    """Sixteen snapshots, lettered A to P as the page letters them (BL.LETTERS); a named one is called by its name in
    the run's transitions, while its letter stays its label (what the breath's clear points name)."""
    from digitalcrate.mix import strip as S
    assert S.LETTERS == "ABCDEFGHIJKLMNOP" and S.MAX_SNAPS == 16
    secs = [dict(order=[], roles={}, slots={}) for _ in range(16)]
    secs[9]["name"], secs[10]["name"] = "Second chorus", "   "
    assert [S.section_label(x, k) for k, x in enumerate(secs)] == list(S.LETTERS)
    assert S.section_name(secs[9], 9) == "Second chorus" and S.section_name(secs[10], 10) == "K"
    P = S.strip_plan(secs, [], 4, 100)
    assert P["labels"] == list(S.LETTERS) and P["names"][9] == "Second chorus"
    assert [t["label"] for t in P["trans"]][8:10] == ["I › Second chorus", "Second chorus › K"]


def test_named_snapshots_name_the_scenes_and_locators(tmp_path, monkeypatch, stems_scratch):
    """A snapshot with a name (sent as the section's name) names its scene and its locators; one without keeps its
    letter."""
    stems, part, (A, B, C) = _mash_env(stems_scratch, tmp_path, monkeypatch)
    B = dict(B, name="Chorus")
    r = stems.export("Unit named", 100, "C", [A, B, C], bars=8, reveal=False, layout="both")
    ls = _live_set(tmp_path / "ableton" / "Mashups" / "Unit named" / r["als"])
    assert [s.find("Name").get("Value") for s in ls.find("Scenes")] == ["A", "Chorus", "C"]
    assert [l.find("Name").get("Value") for l in ls.iter("Locator")] == ["A", "Chorus", "C"]
    r = stems.export("Unit named strip", 100, "C", [A, B, C], reveal=False, layout="strip", hold=4, trans=[])
    ls = _live_set(tmp_path / "ableton" / "Mashups" / "Unit named strip" / r["als"])
    assert [l.find("Name").get("Value") for l in ls.iter("Locator")] == ["A", "A › Chorus", "Chorus", "Chorus › C", "C"]


def test_mashup_exports_the_strip_as_it_plays(tmp_path, monkeypatch, stems_scratch):
    """layout "strip": the play strip's run in the Arrangement. Clips where each part sounds, their loops in phase
    with bar 1; a second track where a slot's parts overlap; a Blend Utility first on every track, its Gain automated
    (crossfades, a cut, a level that glides) and a Blend filter EQ Eight where a part is handed over by filter;
    locators at each snapshot and transition; the loop brace over the run. And each snapshot a scene, as "both" has
    them: a part's Session clip on the track it plays on in the run (a second track's clips there too), at the
    snapshot's own level, looping from its start."""
    import xml.etree.ElementTree as ET
    stems, part, (A, B, C) = _mash_env(stems_scratch, tmp_path, monkeypatch)
    trans = [dict(bars=4, layers=dict(bass=dict(style="xfade", win="cut"))), dict(bars=2, layers={})]
    dest = tmp_path / "ableton" / "Mashups" / "Unit mash"
    r = stems.export("Unit mash", 100, "C", [A, B, C], reveal=False, layout="strip", hold=4, trans=trans)
    assert (r["layout"], r["scenes"], r["tracks"], r["clips"]) == ("strip", 3, 5, 7)
    assert r["strip"] == dict(hold=4, bars=18, transitions=2, tracks=1)
    ls = _live_set(dest / r["als"])
    assert [(l.find("Time").get("Value"), l.find("Name").get("Value")) for l in ls.iter("Locator")] == \
        [("0", "A"), ("16", "A › B"), ("32", "B"), ("48", "B › C"), ("56", "C")]
    assert (ls.find("Transport/LoopStart").get("Value"), ls.find("Transport/LoopLength").get("Value")) == ("0", "72")
    assert [s.find("Name").get("Value") for s in ls.find("Scenes")] == ["A", "B", "C"]   # (not the transitions)
    tr = [t for t in ls.find("Tracks") if t.tag == "AudioTrack"]
    names = [t.find("Name/EffectiveName").get("Value") for t in tr]
    assert [n.split(" ")[0] for n in names] == ["Drums", "Other", "Tops", "Bass", "Bass"] and names[4].endswith("(2)")
    v = lambda c, p: c.find(p).get("Value")
    clips = [[(c.get("Time"), v(c, "CurrentEnd"), v(c, "Loop/LoopEnd"), v(c, "Loop/StartRelative"))
              for c in t.find("DeviceChain/MainSequencer/Sample/ArrangerAutomation").iter("AudioClip")] for t in tr]
    cut = f"{24 + 0.05:g}"
    assert clips[0] == [("0", "32", "16", "0"), ("32", "56", "16", "0")]       # drums: A, then B carrying on (out by filter)
    assert clips[1] == [("0", "32", "16", "0")] and clips[2] == [("0", "32", "16", "0")]   # other (muted in B) and tops: out
    assert clips[3] == [("0", cut, "16", "0"), ("52", "72", "8", "4")]         # bass A, cut at 24; C from the cut at 52, in phase
    assert clips[4] == [("24", "52.05", "16", "8")]                           # bass B on the second track, 8 beats into its loop
    assert abs(float(v(next(tr[0].iter("AudioClip")), "SampleVolume")) - 1) < 1e-6   # (the snapshot's level: the clip gain, as ever)
    slot = lambda t, k: t.find("DeviceChain/MainSequencer/ClipSlotList")[k].find("ClipSlot/Value/AudioClip")
    assert [[slot(t, k) is not None for k in range(3)] for t in tr] == \
        [[True, True, False], [True, False, False], [True, False, False], [True, False, True], [False, True, False]]
    d1, b2 = slot(tr[0], 1), slot(tr[4], 1)
    assert abs(float(v(d1, "SampleVolume")) - 10 ** (-6 / 20)) < 1e-3          # drums in B: B's own level, 6 dB down
    assert [(v(c, "CurrentStart"), v(c, "CurrentEnd"), v(c, "Loop/LoopStart"), v(c, "Loop/StartRelative")) for c in (d1, b2)] == \
        [("0", "16", "0", "0")] * 2                                            # from its start, over its own length
    assert all(s.find("HasStop").get("Value") == "true" for t in tr for s in t.find("DeviceChain/MainSequencer/ClipSlotList"))
    for t in tr:
        devs = list(t.find("DeviceChain/DeviceChain/Devices"))
        user = [d.find("UserName").get("Value") if d.find("UserName") is not None else "" for d in devs]
        assert "Blend" in user and user.index("Blend") <= 1                   # first, or after the Blend filter
        assert t.find("DeviceChain/Mixer/Speaker/Manual").get("Value") == "true"
    env = lambda t: {e.find("EnvelopeTarget/PointeeId").get("Value"): [(float(x.get("Time")), float(x.get("Value"))) for x in e.iter("FloatEvent")]
                     for e in t.find("AutomationEnvelopes/Envelopes")}
    def lane(t, path, user="Blend"):
        d = next(d for d in t.find("DeviceChain/DeviceChain/Devices") if d.find("UserName") is not None and d.find("UserName").get("Value") == user)
        return env(t)[d.find(f"{path}/AutomationTarget").get("Id")]
    val = lambda ev, x: float(np.interp(x, [e[0] for e in ev], [e[1] for e in ev]))
    g = lane(tr[0], "Gain")                                                    # drums: B is 6 dB down, gliding over A › B
    assert abs(val(g, 24) - 10 ** (-3 / 20)) < 1e-6 and abs(val(g, 33) - 1) < 1e-9 and g[-1] == (56, 0)
    hp = lane(tr[0], "Bands.0/ParameterA/Freq", "Blend filter")                 # out by filter handoff over B › C
    assert hp == lane(tr[0], "Bands.1/ParameterA/Freq", "Blend filter") and abs(val(hp, 52) - 632.456) < 1e-2 and hp[-1] == (56, 10)
    filt = next(d for d in tr[0].find("DeviceChain/DeviceChain/Devices") if d.tag == "Eq8" and d.find("UserName").get("Value") == "Blend filter")
    assert [filt.find(f"Bands.{j}/ParameterA/Mode/Manual").get("Value") for j in range(2)] == ["1", "1"]
    assert filt.find("Bands.2/ParameterA/IsOn/Manual").get("Value") == "false"
    g = lane(tr[4], "Gain")                                                    # bass B: in at the cut, out at the next
    assert g[0][1] == 0 and abs(val(g, 24.025) - 0.5) < 1e-6 and val(g, 40) == 1 and abs(val(g, 52.025) - 0.5) < 1e-6
    targets = [e.get("Id") for e in ls.iter() if als_pointee(e.tag) and e.get("Id")]
    assert len(targets) == len(set(targets)) and max(map(int, targets)) < int(ls.find("NextPointeeId").get("Value"))
    with pytest.raises(ValueError):
        stems.export("Unit mash", 100, "C", [A], reveal=False, layout="stripes")


def test_mashup_export_names_tracks_by_their_numbers(tmp_path, monkeypatch, stems_scratch):
    """nums: the mixer's track numbers lead each Live track's name; a slot's second track has its number and "b", its
    Shadow track its number; a slot without one (or an odd value) is named as before."""
    assert [stems_scratch.track_tag({"a": 3}, "a"), stems_scratch.track_tag({"a": 3}, "a", 1), stems_scratch.track_tag({"a": "x"}, "a"),
            stems_scratch.track_tag({"a": 0}, "a"), stems_scratch.track_tag(None, "a")] == ["3", "3b", None, None, None]
    stems, part, (A, B, C) = _mash_env(stems_scratch, tmp_path, monkeypatch)
    dest = tmp_path / "ableton" / "Mashups" / "Unit nums"
    br = dict(v=2, on=True, seed=2, tracks=dict(other=dict(hall=0.6, shadow=1)))
    r = stems.export("Unit nums", 100, "C", [A, B, C], reveal=False, layout="strip", hold=4,
                     trans=[dict(bars=4, layers=dict(bass=dict(style="xfade", win="cut"))), dict(bars=2, layers={})],
                     breath=br, nums=dict(drums=1, other=2, bass=3, tops=5))
    ls = _live_set(dest / r["als"])
    names = [t.find("Name/EffectiveName").get("Value") for t in ls.find("Tracks") if t.tag == "AudioTrack"]
    assert [n.split(" ")[0] for n in names] == ["1", "2", "2", "5", "3", "3b"], names
    assert names[1].startswith("2 Other · ") and names[2].startswith("2 Shadow · Other") and names[5].startswith("3b Bass") and "(2)" not in names[5]
    r = stems.export("Unit nums", 100, "C", [A, B, C], reveal=False, layout="arrangement", nums=dict(bass=7))
    names = [t.find("Name/EffectiveName").get("Value") for t in _live_set(dest / r["als"]).find("Tracks") if t.tag == "AudioTrack"]
    assert [n.split(" ")[0] for n in names] == ["Drums", "Other", "Tops", "7"]


def test_mashup_export_pitch_areas_rendered_or_as_envelopes(tmp_path, monkeypatch, stems_scratch):
    """Pitch areas in the Live export. By default they are rendered into the part (another file than the part without
    them) and every clip is in Beats mode, which plays a file at its own tempo untouched. areas="live": the part is the
    plain one and each area is a step in the clip's Transposition envelope (pointing at its track's transposition
    target, in the clip's beats), the clip in Complex Pro. Drums never get areas."""
    stems, part, (A, B, C) = _mash_env(stems_scratch, tmp_path, monkeypatch)
    dest = tmp_path / "ableton" / "Mashups" / "Unit pitch"
    A["slots"]["other"]["pr"] = [[0, 8, 5], [8, 16, -2], [40, 48, 3]]
    A["slots"]["drums"]["pr"] = [[0, 16, 4]]
    names = lambda: sorted(f.name for f in (dest / "Parts").glob("Other*"))
    plain = stems.export("Unit pitch", 100, "C", [dict(A, slots=dict(A["slots"], other=part("other", 2, ct=25)))], reveal=False)
    assert plain["areas"] == 0 and len(names()) == 1
    dry = names()

    r = stems.export("Unit pitch", 100, "C", [A], reveal=False, layout="both")
    assert (r["areas"], r["areas_as"]) == (3, "baked")
    ls = _live_set(dest / r["als"])
    assert not list(ls.iter("ClipEnvelope"))
    assert {c.find("WarpMode").get("Value") for c in ls.iter("AudioClip")} == {"0"}
    assert len(names()) == 2                                                 # the part with its areas is its own file
    import soundfile as sf
    a, b = (sf.read(str(dest / "Parts" / f))[0] for f in names())
    assert a.shape == b.shape and float(np.abs(a - b).max()) > 1e-3

    r = stems.export("Unit pitch", 100, "C", [A], reveal=False, layout="both", areas="live")
    assert (r["areas"], r["areas_as"]) == (3, "live") and len(names()) == 2
    ls = _live_set(dest / r["als"])
    tr = {t.find("Name/EffectiveName").get("Value").split(" ")[0]: t for t in ls.find("Tracks") if t.tag == "AudioTrack"}
    assert not list(tr["Drums"].iter("ClipEnvelope")) and not list(tr["Bass"].iter("ClipEnvelope"))
    assert {c.find("WarpMode").get("Value") for c in tr["Bass"].iter("AudioClip")} == {"0"}
    clips = list(tr["Other"].iter("AudioClip"))
    assert len(clips) == 2                                                   # the scene's and the arrangement's
    target = tr["Other"].find("DeviceChain/MainSequencer/TranspositionModulationTarget").get("Id")
    for c in clips:
        (env,) = c.findall("Envelopes/Envelopes/ClipEnvelope")
        assert env.find("EnvelopeTarget/PointeeId").get("Value") == target
        ev = [(float(e.get("Time")), float(e.get("Value"))) for e in env.iter("FloatEvent")]
        assert ev == [(-63072000, 5), (2, 5), (2, -2), (4, -2), (4, 0), (10, 0), (10, 3), (12, 3), (12, 0)]
        assert len({e.get("Id") for e in env.iter("FloatEvent")}) == len(ev)
        assert c.find("IsWarped").get("Value") == "true" and c.find("WarpMode").get("Value") == "6"
        assert c.find("SampleRef/FileRef/Path").get("Value").rsplit("/", 1)[-1] in dry
    A["slots"]["other"]["pr"] = [[0, 8, 2.25], [8, 16, -0.4]]                # cents: the exact value, rendered or in the envelope
    r = stems.export("Unit pitch", 100, "C", [A], reveal=False, areas="live")
    (env,) = [e for e in _live_set(dest / r["als"]).iter("ClipEnvelope")]
    assert [float(e.get("Value")) for e in env.iter("FloatEvent")] == [2.25, 2.25, -0.4, -0.4, 0]
    r = stems.export("Unit pitch", 100, "C", [A], reveal=False)
    assert r["areas"] == 2 and len(names()) == 3                             # (its own render: another file again)
    with pytest.raises(ValueError):
        stems.export("Unit pitch", 100, "C", [A], reveal=False, areas="both")


def test_mashup_export_writes_the_effects_as_live_devices(tmp_path, monkeypatch, stems_scratch):
    """The mixer's EQ, delay and reverb in the Live set, from Live's own default presets: an EQ Eight with the three
    bands, a Delay at the note value and feedback with its Dry/Wet from the amount (and the dry made up in the clip's
    gain), and a Hybrid Reverb on the track playing our impulse response, its own EQ as the mixer's filters round the
    reverb and its Dry/Wet from the amount (the dry made up too; with a delay the two make-ups multiply). The returns
    and sends stay as Live's template has them. A track without an effect gets no device; effects=False is dry."""
    import xml.etree.ElementTree as ET
    import soundfile as sf
    from digitalcrate import als, mixfx
    stems, part, (A, B, C) = _mash_env(stems_scratch, tmp_path, monkeypatch)
    try:
        als.devices_ok()
    except FileNotFoundError:
        pytest.skip("needs Live's default device presets")
    dest = tmp_path / "ableton" / "Mashups" / "Unit fx"
    A["slots"]["other"].update(eq=[3, 0, -4.5], dly=0.25, dt="3/16", fb=0.5, rev=0.4)
    A["slots"]["bass"].update(eq=[2, 0, 0], eqOn=False, dly=0.3, dlyOn=False, rev=0.6, revOn=False)
    A["slots"]["drums"].update(rev=0.1)
    B["slots"]["drums"].update(rev=0.9, eq=[6, 6, 6])                        # a later snapshot's settings: not carried
    r = stems.export("Unit fx", 100, "C", [A, B, C], reveal=False, reverb=dict(type="hall", decay=2.0))
    assert r["effects"] == dict(mode="live", eq=2, delay=1, reverb=2, not_carried=1)   # (B's drums; an EQ off is none)
    rs = stems.export("Unit fx strip", 100, "C", [A, B, C], reveal=False, layout="strip", hold=4, trans=[], reverb=dict(type="hall", decay=2.0))
    assert "not_carried" not in rs["effects"] and "drums" in rs["strip"]["note"]   # the strip says so itself (a layer that stays)
    ls = _live_set(dest / r["als"])
    tr = {t.find("Name/EffectiveName").get("Value").split(" ")[0]: t for t in ls.find("Tracks") if t.tag == "AudioTrack"}
    devs = lambda t: list(t.find("DeviceChain/DeviceChain/Devices"))
    man = lambda d, k: d.find(k + "/Manual").get("Value")
    assert [[d.tag for d in devs(tr[k])] for k in ("Drums", "Other", "Tops", "Bass")] == [["Hybrid"], ["Eq8", "AudioEffectGroupDevice"], [], ["Eq8"]]
    assert [d.get("Id") for d in devs(tr["Other"])] == ["0", "1"]
    eq, fxr = devs(tr["Other"])                                              # a delay and a reverb: side by side in a rack, as the mixer
    chains = list(fxr.find("Branches"))
    assert [b.find("Name/EffectiveName").get("Value") for b in chains] == ["Dry", "Delay", "Reverb"] and not len(chains[0].find("DeviceChain")[0].find("Devices"))
    dl, hy = (chains[i].find("DeviceChain")[0].find("Devices")[0] for i in (1, 2))
    band = lambda d, i: (man(d, f"Bands.{i}/ParameterA/IsOn"), man(d, f"Bands.{i}/ParameterA/Mode"),
                         float(man(d, f"Bands.{i}/ParameterA/Freq")), float(man(d, f"Bands.{i}/ParameterA/Gain")))
    assert [band(eq, i) for i in range(3)] == [("true", "2", 200, 3), ("true", "3", 1000, 0), ("true", "5", 5000, -4.5)]
    assert abs(float(man(eq, "Bands.1/ParameterA/Q")) - 0.8) < 1e-6 and man(eq, "On") == "true" and man(eq, "AdaptiveQ") == "false"
    assert all(man(eq, f"Bands.{i}/Parameter{ab}/IsOn") == "false" for i in range(8) for ab in "AB" if (i, ab) not in ((0, "A"), (1, "A"), (2, "A")))
    assert man(devs(tr["Bass"])[0], "On") == "false"                         # its EQ is switched off: the device too
    assert (man(dl, "DelayLine_SyncL"), man(dl, "DelayLine_SyncR"), man(dl, "DelayLine_SyncedSixteenthL"),
            man(dl, "DelayLine_SyncedSixteenthR"), man(dl, "DelayLine_Link"), man(dl, "Filter_On")) == ("true", "true", "2", "2", "true", "true")
    assert abs(float(man(dl, "Feedback")) - 0.5) < 1e-6 and float(man(dl, "DryWet")) == 1 and float(man(hy, "DryWet")) == 1   # all wet: the chains set the levels
    assert dl.find("DryWetMode").get("Value") == "0"
    clip = lambda t: next(t.iter("AudioClip"))
    lv = als.ir_level(mixfx.reverb_filtered(stems.reverb_ir("hall", 2.0), 44100))   # (Hybrid plays the file at level 1)
    rw = lambda amount: als.reverb_wet(0.9 * amount, lv)                       # (Dry/Wet, what it leaves of the dry)
    assert abs(float(clip(tr["Other"]).find("SampleVolume").get("Value")) - 1.25 / rw(0.4)[1]) < 1e-3   # the dry at its level again: delay 1 + amount, the reverb's knob
    assert abs(float(clip(tr["Bass"]).find("SampleVolume").get("Value")) - 1) < 1e-4
    assert abs(float(clip(tr["Drums"]).find("SampleVolume").get("Value")) - 1 / rw(0.1)[1]) < 1e-3
    m = 1.25 / rw(0.4)[1]                                                      # (the clip's make-up, taken back out on the chains)
    assert np.allclose([float(man(b, "MixerDevice/Volume")) for b in chains], [1 / m, 0.25 / m, 0.36 * lv / als.HR_WET / m], atol=1e-5)
    assert abs(float(man(devs(tr["Drums"])[0], "DryWet")) - rw(0.1)[0]) < 1e-5
    # the knob's curve as measured in Live: at w the dry is cos(pi/2 s), the reverb sin(pi/2 s) x 0.708, s = sin^2(w pi/2)
    for amount in (0.1, 0.4, 1.0):
        w, dry = als.reverb_wet(0.9 * amount)
        s_ = np.sin(w * np.pi / 2) ** 2
        assert abs(dry - np.cos(np.pi / 2 * s_)) < 1e-9 and abs(np.sin(np.pi / 2 * s_) * 0.708 / dry - 0.9 * amount) < 1e-9
    assert abs(als.reverb_wet(0.708)[0] - 2 / np.pi * np.arcsin(np.sqrt(0.5))) < 1e-9 and als.reverb_wet(0)[0] == 0
    assert (float(man(dl, "Filter_Frequency")), float(man(dl, "Filter_Bandwidth"))) == (221, 9)
    tracks = lambda l: ET.tostring(l.find("Tracks"))
    rets = [t for t in ls.find("Tracks") if t.tag == "ReturnTrack"]
    for t in ls.find("Tracks"):
        sends = t.find("DeviceChain/Mixer/Sends")
        assert len(sends) == len(rets) == len(ls.find("SendsPre"))
        assert all(round(float(h.find("Send/Manual").get("Value")), 6) == 0.000316 for h in sends)
    assert (man(hy, "Routing"), man(hy, "Eq_On"), man(hy, "Eq_PreAlgo"), float(man(hy, "PreDelay_Time"))) == ("3", "false", "false", 0)   # (EQ off: the file has the filters)
    assert (man(hy, "Eq_LowBandType"), float(man(hy, "Eq_LowBandFrequency")), man(hy, "Eq_HighBandType"), float(man(hy, "Eq_HighBandFrequency"))) == ("0", 180, "0", 9000)
    assert hy.find("Convolution_IrPostProcessingOn").get("Value") == "false"
    ref = hy.find("ImpulseResponseHandler/SampleSlot/Value/SampleRef")
    from pathlib import Path as Path_
    ir = Path_(ref.find("FileRef/Path").get("Value"))
    assert ir.exists() and ir.parent == dest / "Parts" and (dest / ref.find("FileRef/RelativePath").get("Value")) == ir
    assert ref.find("FileRef/RelativePathType").get("Value") == "1" and not len(hy.find("ImpulseResponseHandler/SampleSlotTrueStereo/Value"))
    y, sr = sf.read(str(ir), dtype="float32")
    assert (sr, y.shape[1], int(ref.find("DefaultDuration").get("Value"))) == (44100, 2, len(y))
    assert ir.name.endswith("filtered.wav") and np.array_equal(y.T, mixfx.reverb_filtered(stems.reverb_ir("hall", 2.0), 44100))   # one file for every track
    assert len(list((dest / "Parts").glob("Reverb*.wav"))) == 1
    ids = [e.get("Id") for e in ls.iter() if als_pointee(e.tag) and e.get("Id")]
    assert len(ids) == len(set(ids)) and max(map(int, ids)) < int(ls.find("NextPointeeId").get("Value"))
    ET.tostring(ls)

    dry = stems.export("Unit fx", 100, "C", [A, B, C], reveal=False, effects=False)
    assert dry["effects"] == dict(mode="dry", eq=0, delay=0, reverb=0)
    ld = _live_set(dest / dry["als"])
    for t in A["slots"].values():
        for k in ("eq", "eqOn", "dly", "dlyOn", "dt", "fb", "rev", "revOn"):
            t.pop(k, None)
    B["slots"]["drums"].pop("rev"); B["slots"]["drums"].pop("eq")
    plain = _live_set(dest / stems.export("Unit fx", 100, "C", [A, B, C], reveal=False, effects=False)["als"])
    assert ET.tostring(ld) == ET.tostring(plain)                             # nothing of the effects in a dry set
    rt = lambda l: [ET.tostring(t) for t in l.find("Tracks") if t.tag == "ReturnTrack"]
    assert rt(ls) == rt(plain)                                               # the returns as Live's template has them
    there = tmp_path / "elsewhere" / "My set.als"                            # a place you chose: the response beside it
    r2 = stems.export("Unit fx", 100, "C", [dict(A, slots=dict(A["slots"], drums=dict(A["slots"]["drums"], rev=0.5)))], reveal=False, to=str(there))
    h2 = next(_live_set(there).iter("Hybrid")).find("ImpulseResponseHandler/SampleSlot/Value/SampleRef/FileRef")
    assert r2["effects"]["reverb"] == 1 and (there.parent / h2.find("RelativePath").get("Value")).exists()
    assert Path_(h2.find("Path").get("Value")).parent == there.parent / "My set Parts"
    assert not [d for t in ld.find("Tracks") if t.tag == "AudioTrack" for d in t.find("DeviceChain/DeviceChain/Devices")]
    none = stems.export("Unit fx", 100, "C", [A, B, C], reveal=False)          # nothing in use: no devices, the return left alone
    ln = _live_set(dest / none["als"])
    assert none["effects"] == dict(mode="live", eq=0, delay=0, reverb=0) and ET.tostring(ln) == ET.tostring(plain)
    monkeypatch.setattr(als, "device", lambda name: (_ for _ in ()).throw(FileNotFoundError("no presets")))
    assert stems.export("Unit fx", 100, "C", [A, B, C], reveal=False)["effects"] == dict(mode="dry", eq=0, delay=0, reverb=0, note="none: no presets")


def test_mixer_effects_port_against_known_answers():
    """mixfx against answers worked out without it. The delay: an impulse gives echoes at whole multiples of the delay
    time, the first at the send's level, each next one down by the feedback (below the low-pass's corner). The EQ: flat
    at 0 dB; a +6 dB low shelf lifts 50 Hz by 6 dB and leaves 5 kHz. The reverb: the input high-passed, convolved with
    the impulse response, low-passed, times the send and 0.9 (done here with scipy and numpy, the long way)."""
    from scipy.signal import lfilter
    from digitalcrate import mixfx
    sr, bpm = 44100, 120
    n = sr * 8
    x = np.zeros((2, n)); x[:, 0] = 1
    fx = dict(delay=dict(note="1/8", feedback=0.5, amount=0.4))
    y = mixfx.channel(x, sr, bpm, fx).astype(np.float64)
    D = int(round(0.25 * sr))                                                # an eighth at 120: a quarter second
    assert abs(y[0, 0] - 1) < 1e-4                                           # the dry impulse, untouched
    b, a = mixfx.biquad("lowpass", sr, 4500)
    lp = lambda v: lfilter(b / a[0], a / a[0], v)
    imp = np.zeros(2048); imp[0] = 1
    e1, e2 = 0.4 * lp(imp), 0.4 * 0.5 * lp(lp(imp))                          # echo k: through the low-pass k times
    assert np.abs(y[0, D:D + 2048] - e1).max() < 1e-4 and np.abs(y[0, 2 * D:2 * D + 2048] - e2).max() < 1e-4
    assert np.abs(y[0, 200:D - 200]).max() < 1e-4 and int(np.argmax(np.abs(y[0, 100:]))) + 100 in range(D, D + 8)
    low = lambda seg: np.abs(np.fft.rfft(seg))[1:20].mean()                  # below 430 Hz: the low-pass is flat there
    ratios = [low(y[0, (k + 1) * D:(k + 1) * D + 2048]) / low(y[0, k * D:k * D + 2048]) for k in (1, 2, 3)]
    assert all(abs(r - 0.5) < 0.01 for r in ratios)
    s = np.sin(2 * np.pi * np.arange(n) / sr * 50) + np.sin(2 * np.pi * np.arange(n) / sr * 5000)
    amp = lambda v, hz: np.abs(np.fft.rfft(v))[int(hz * n / sr)] / (n / 2)
    flat = mixfx.channel(np.stack([s, s]), sr, bpm, dict(eq=[0, 0, 0]))
    assert np.abs(flat[0] - s).max() < 1e-5
    up = mixfx.channel(np.stack([s, s]), sr, bpm, dict(eq=[6, 0, 0]))[0]
    assert abs(20 * np.log10(amp(up, 50)) - 6) < 0.3 and abs(20 * np.log10(amp(up, 5000))) < 0.1
    rng = np.random.default_rng(3)
    ir = rng.standard_normal((2, 3000)) * np.exp(-np.arange(3000) / 600) * 0.05
    z = np.zeros((2, n)); z[:, :2000] = rng.standard_normal((2, 2000)) * 0.3
    got = mixfx.channel(z, sr, bpm, dict(send=0.5), ir).astype(np.float64)
    hp, lo9 = mixfx.biquad("highpass", sr, 180), mixfx.biquad("lowpass", sr, 9000)
    for ch in range(2):
        v = lfilter(hp[0] / hp[1][0], hp[1] / hp[1][0], z[ch])
        v = np.convolve(v, ir[ch])[:n]
        v = lfilter(lo9[0] / lo9[1][0], lo9[1] / lo9[1][0], v)
        assert np.abs(got[ch] - (z[ch] + 0.5 * 0.9 * v)).max() < 1e-4
    q = mixfx.biquad("lowpass", sr, 1000, q=-3.0103)                         # Q in dB: this one is Butterworth, -3 dB at 1 kHz
    w = np.exp(-2j * np.pi * 1000 / sr)
    assert abs(20 * np.log10(abs((q[0][0] + q[0][1] * w + q[0][2] * w * w) / (q[1][0] + q[1][1] * w + q[1][2] * w * w))) + 3.01) < 0.01


def test_eq_high_knob_rolls_off_the_top_past_minus_6():
    """The high knob's cut: down to -6 dB the 5 kHz shelf alone, as it always was; past that also two Butterworth
    low-passes, the cutoff from 20 kHz down to 1.2 kHz at -12 on a log scale. At hi -12 bright noise loses at least
    15 dB above 2 kHz; with the mid at -12 too it is the variant picked by ear (bell, shelf, two 1.2 kHz low-passes).
    The harmonics go through the EQ with the part, so the cut takes the clipper's treble off as well."""
    from digitalcrate import mixfx
    sr, bpm, n = 44100, 100, 44100
    old = lambda g: [mixfx.biquad("lowshelf", sr, 200, gain=g[0]), mixfx.biquad("peaking", sr, 1000, q=0.8, gain=g[1]),
                     mixfx.biquad("highshelf", sr, 5000, gain=g[2])]
    for g in ([2, -3, -6], [0, -12, -5.5], [1, 0, 4], [0, 0, 12], [-12, 12, 0]):
        new = mixfx.eq_filters(g, sr)
        assert len(new) == 3 and all(np.array_equal(a, b) for x, y in zip(new, old(g)) for a, b in zip(x, y))
    hz = [mixfx.eq_lowpass_hz(g) for g in np.arange(-6.5, -12.01, -0.5)]
    assert mixfx.eq_lowpass_hz(-6) is None and mixfx.eq_lowpass_hz(0) is None and mixfx.eq_lowpass_hz(12) is None
    assert abs(hz[-1] - 1200) < 1e-6 and all(a > b for a, b in zip(hz, hz[1:])) and 15000 < hz[0] < 18000
    steps = np.log2(np.array(hz[:-1]) / np.array(hz[1:]))                    # a third of an octave a step, every step
    assert np.allclose(steps, steps[0]) and abs(steps[0] - np.log2(20000 / 1200) / 12) < 1e-9
    lp = mixfx.biquad("lowpass", sr, 1200, q=-3.0103)
    want = old([0, -12, -12]) + [lp, lp]
    got = mixfx.eq_filters([0, -12, -12], sr)
    assert len(got) == 5 and all(np.allclose(a, b) for x, y in zip(got, want) for a, b in zip(x, y))
    x = np.random.default_rng(7).standard_normal((2, n)) * 0.1               # bright: white noise
    top = lambda v: 10 * np.log10((np.abs(np.fft.rfft(v[0])) ** 2)[np.fft.rfftfreq(n, 1 / sr) > 2000].sum())
    flat = mixfx.channel(x, sr, bpm, dict(eq=[0, 0, 0]))
    assert top(flat) - top(mixfx.channel(x, sr, bpm, dict(eq=[0, 0, -12]))) >= 15
    assert top(flat) - top(mixfx.channel(x, sr, bpm, dict(eq=[0, 0, -6]))) < 6      # (the shelf alone: quieter, not darker)
    t = np.arange(n) / sr
    tone = 0.3 * np.sin(2 * np.pi * 440 * t)                                 # driven: its overtones go far up
    harm = lambda eq: mixfx.harmonics(tone, sr, 1.0, eq=eq)
    (y0, c0), (y1, c1) = harm(None), harm([0, 0, -12])
    assert c0 == c1                                                          # (the compensation: measured before the EQ)

    def eqd(v):
        for ba in mixfx.eq_filters([0, 0, -12], sr):
            v = mixfx._filt(ba, v)
        return v
    w0, w1 = y0 / c0 - tone, y1 / c1 - eqd(tone)                             # the harmonics alone
    assert np.allclose(w1, eqd(mixfx.harm_path(tone, sr)))
    above = lambda v: 10 * np.log10((np.abs(np.fft.rfft(v[n // 2:])) ** 2)[np.fft.rfftfreq(n - n // 2, 1 / sr) > 2000].sum())
    assert above(w0) - above(w1) >= 15


def test_mixer_eq_in_live_has_the_high_knobs_low_pass():
    """EQ Eight for the mixer's EQ: the three bands, and past -6 dB on the high knob bands 4 and 5 as 12 dB high cuts
    at Q 0.7071 (two in a row: the mixer's 24 dB pair) at its cutoff; left off above that."""
    from digitalcrate import als, mixfx
    try:
        als.devices_ok()
    except FileNotFoundError:
        pytest.skip("needs Ableton Live 12 Suite installed, with its presets")
    band = lambda d, i, k: d.find(f"Bands.{i}/ParameterA/{k}/Manual").get("Value")
    for g in ([0, 0, 0], [3, -2, -6], [0, 0, 12]):
        d = als.mixer_eq(g)
        assert [band(d, i, "IsOn") for i in range(8)] == ["true"] * 3 + ["false"] * 5
    for hi in (-9.0, -12.0):
        d = als.mixer_eq([0, -12, hi])
        assert [band(d, i, "IsOn") for i in range(8)] == ["true"] * 5 + ["false"] * 3
        hz = mixfx.eq_lowpass_hz(hi)
        for i in (3, 4):
            assert band(d, i, "Mode") == "6" and abs(float(band(d, i, "Freq")) - hz) < 1e-3
            assert float(band(d, i, "Q")) == pytest.approx(0.7071) and float(band(d, i, "Gain")) == 0
        assert float(band(d, 2, "Gain")) == hi and band(d, 2, "Mode") == "5"
    assert abs(float(band(als.mixer_eq([0, 0, -12]), 3, "Freq")) - 1200) < 1e-3


def test_mixer_effects_wrap_round_the_loop():
    """A loop through the channel is what you'd hear once it has gone round long enough: the same as playing it many
    times through the effects one sample at a time (done here the long way) and keeping the last time round; twice as
    many times round gives the same. The length doesn't change."""
    from scipy.signal import lfilter
    from digitalcrate import mixfx, stems
    sr, bpm = 44100, 100
    n = int(round(4 * 60 / bpm * sr))                                        # one bar
    rng = np.random.default_rng(5)
    x = np.zeros((2, n)); x[:, 1000:3000] = rng.standard_normal((2, 2000)) * 0.2; x[:, n - 4000:n - 3000] = 0.3
    ir = stems.reverb_ir("room", 0.7, sr).astype(np.float64)
    fx = dict(eq=[3, -2, 4], delay=dict(note="3/16", feedback=0.6, amount=0.5), send=0.4)
    y = mixfx.channel(x, sr, bpm, fx, ir)
    assert y.shape == (2, n) and y.dtype == np.float32

    def long_way(times):
        v = np.tile(x, (1, times))
        for b, a in mixfx.eq_filters(fx["eq"], sr):
            v = lfilter(b / a[0], a / a[0], v, axis=1)
        D = mixfx.delay_seconds("3/16", bpm) * sr
        i, f = int(D), D - int(D)
        lp = mixfx.biquad("lowpass", sr, 4500)
        hp, lo9 = mixfx.biquad("highpass", sr, 180), mixfx.biquad("lowpass", sr, 9000)
        out = v.copy()
        e = 0.5 * v
        for _ in range(40):                                                  # echo after echo: 0.6^40 is nothing
            d = np.zeros_like(e)
            d[:, i:] += (1 - f) * e[:, :e.shape[1] - i]
            d[:, i + 1:] += f * e[:, :e.shape[1] - i - 1]
            e = lfilter(lp[0] / lp[1][0], lp[1] / lp[1][0], d, axis=1)
            out += e
            e = 0.6 * e
        for ch in range(2):
            w = lfilter(hp[0] / hp[1][0], hp[1] / hp[1][0], v[ch])
            w = np.convolve(w, ir[ch])[:v.shape[1]]
            out[ch] += 0.4 * 0.9 * lfilter(lo9[0] / lo9[1][0], lo9[1] / lo9[1][0], w)
        return out[:, -n:]
    a, b = long_way(8), long_way(16)
    assert np.abs(a - b).max() < 2e-4                                        # settled
    assert np.abs(y - b).max() < 2e-3 and np.abs(y - b).max() < 0.02 * np.abs(b).max()
    assert np.abs(y[:, :900]).max() > 1e-3                                   # the tail has come round into the start


def test_mashup_export_renders_the_effects_into_the_parts(tmp_path, monkeypatch, stems_scratch):
    """effects="rendered": no devices; a part with an effect in use is another file than the dry one, as long, and the
    same as the dry part through mixfx.channel; each snapshot's clip has that snapshot's settings; a part with its
    effects off or at zero is the dry file. "live" (the default) writes devices and plays the dry files; "dry" neither."""
    import soundfile as sf
    from digitalcrate import mixfx
    stems, part, (A, B, C) = _mash_env(stems_scratch, tmp_path, monkeypatch)
    dest = tmp_path / "ableton" / "Mashups" / "Unit baked"
    A["slots"]["other"].update(eq=[3, 0, -4.5], dly=0.25, dt="3/16", fb=0.5, rev=0.4)
    A["slots"]["bass"].update(eq=[2, 0, 0], eqOn=False, dly=0.3, dlyOn=False, rev=0.6, revOn=False)
    A["slots"]["drums"].update(rev=0.1)
    B["slots"]["drums"].update(rev=0.5)
    B["slots"]["bass"].update(eq=[0, 0, 0], dly=0, rev=0)
    files = lambda ls: {t.find("Name/EffectiveName").get("Value").split(" ")[0]:
                        [c.find("SampleRef/FileRef/Path").get("Value") for c in t.find("DeviceChain/MainSequencer/ClipSlotList").iter("AudioClip")]
                        for t in ls.find("Tracks") if t.tag == "AudioTrack"}
    devices = lambda ls: [d.tag for t in ls.find("Tracks") if t.tag == "AudioTrack" for d in t.find("DeviceChain/DeviceChain/Devices")]
    gains = lambda ls: sorted(round(float(c.find("SampleVolume").get("Value")), 4) for c in ls.iter("AudioClip"))
    dry = stems.export("Unit baked", 100, "C", [A, B, C], reveal=False, effects="dry")
    ld = _live_set(dest / dry["als"]); fd = files(ld)
    r = stems.export("Unit baked", 100, "C", [A, B, C], reveal=False, effects="rendered", reverb=dict(type="room", decay=0.7))
    assert r["effects"] == dict(mode="rendered", eq=1, delay=1, reverb=2)
    lr = _live_set(dest / r["als"]); fr = files(lr)
    assert not devices(lr) and not devices(ld) and gains(lr) == gains(ld)
    assert fr["Bass"] == fd["Bass"] and fr["Tops"] == fd["Tops"]             # effects off or at zero: the dry file
    assert fr["Other"] != fd["Other"] and " fx" in fr["Other"][0]
    assert fr["Drums"][0] != fd["Drums"][0] and fr["Drums"][1] != fd["Drums"][1] and fr["Drums"][0] != fr["Drums"][1]   # each snapshot its own
    x, sr = sf.read(fd["Other"][0], dtype="float32", always_2d=True)
    y, _ = sf.read(fr["Other"][0], dtype="float32", always_2d=True)
    want = mixfx.channel(x.T, sr, 100, dict(eq=[3, 0, -4.5], delay=dict(note="3/16", feedback=0.5, amount=0.25), send=0.4),
                         stems.reverb_ir("room", 0.7, sr))
    assert y.shape == x.shape and np.abs(y.T - want).max() < 1e-6 and np.abs(y - x).max() > 1e-3
    assert stems.export("Unit baked", 100, "C", [A, B, C], reveal=False, effects="rendered", reverb=dict(type="hall"))["effects"]["reverb"] == 2
    lh = files(_live_set(dest / dry["als"]))
    assert lh["Other"] != fr["Other"] and lh["Bass"] == fr["Bass"]           # another reverb: another file
    live = stems.export("Unit baked", 100, "C", [A, B, C], reveal=False)
    assert live["effects"]["mode"] == "live"
    try:
        from digitalcrate import als
        als.devices_ok()
        ll = _live_set(dest / live["als"])
        assert devices(ll) and files(ll) == fd                               # devices, on the dry files
    except FileNotFoundError:
        pass
    assert stems.export("Unit baked", 100, "C", [A, B, C], reveal=False, effects=True)["effects"]["mode"] == live["effects"]["mode"]
    with pytest.raises(ValueError):
        stems.export("Unit baked", 100, "C", [A, B, C], reveal=False, effects="wet")


def test_live_calibration_reads_a_bounce(tmp_path):
    """livecal.analyze on a bounce made here with known answers (no Live): every test's slot holds the test signal
    through a stand-in device with chosen gains, echo times, a chosen filter and a scaled, delayed reverb, the whole
    thing 37 samples late. The report gives those numbers back."""
    import json
    import soundfile as sf
    from scipy.signal import lfilter
    from digitalcrate import livecal, mixfx, stems
    sr = 44100
    sig = livecal.signal(sr).astype(np.float64)
    assert len(sig) == 16 * sr and sig[0] == 0.5 and not sig[1:4 * sr].any() and abs(np.abs(sig[4 * sr:5 * sr]).max() - 10 ** (-12 / 20)) < 0.01
    ir = stems.reverb_ir("plate", None, sr).astype(np.float64)[0]
    (tmp_path / "Parts").mkdir()
    sf.write(str(tmp_path / "Parts" / "Reverb plate.wav"), np.stack([ir, ir]).T, sr, subtype="FLOAT")
    man = livecal.manifest(sr=sr, ir="Parts/Reverb plate.wav")
    (tmp_path / "manifest.json").write_text(json.dumps(man))
    six = sr * 60 / 120 / 4
    steps = [1, 2, 3, 4, 5, 6, 8, 16]
    lp = mixfx.biquad("lowpass", sr, 3000, q=-3.0103)
    filt = lambda v: lfilter(lp[0] / lp[1][0], lp[1] / lp[1][0], v)
    def shift(v, k):
        o = np.zeros_like(v); k = int(round(k)); o[k:] = v[:len(v) - k]
        return o
    out = []
    for t in man["tests"]:
        P = t["params"]
        if t["kind"] == "reference":
            y = sig.copy()
        elif t["device"] == "delay":
            D = steps[P["sync"]] * six
            dry, wet = (1 - P["wet"], P["wet"]) if P["mode"] == 0 else (np.cos(P["wet"] * np.pi / 2), np.sin(P["wet"] * np.pi / 2))
            y, e = dry * sig, wet * shift(sig, D)
            for _ in range(12):
                e = filt(e) if P["filter"] else e
                y = y + e
                e = 0.8 * P["feedback"] * shift(e, D)                        # (a knob that gives 0.8 of what it says)
        elif t["device"] == "eq":
            b, a = mixfx.biquad("lowshelf", sr, 200, gain=P["gains"][0])
            y = lfilter(b / a[0], a / a[0], sig)
        else:
            w = 0.7 * shift(np.convolve(sig, ir)[:len(sig)], 0.010 * sr)     # the response at 0.7, 10 ms late
            y = w if P["wet"] == 1 else 0.5 * sig + 0.5 * w
        out.append(y)
    bounce = 0.9 * shift(np.concatenate(out), 37)                            # the export 37 samples late, a little quieter
    sf.write(str(tmp_path / "bounce.wav"), np.stack([bounce, bounce]).T, sr, subtype="FLOAT")
    R = livecal.analyze(tmp_path / "bounce.wav", tmp_path / "manifest.json")
    assert R["reference"]["click_at_samples"] == 37 and abs(R["reference"]["click"] - 0.45) < 1e-4
    a = R["delay drywet 25 mode 0"]; b = R["delay drywet 50 mode 1"]
    assert (a["dry_gain"], a["wet_gain"], a["echo_sixteenths"]) == (0.75, 0.25, 4.0)
    assert abs(b["dry_gain"] - 0.7071) < 1e-3 and abs(b["wet_gain"] - 0.7071) < 1e-3
    assert [R[f"delay time index {i}"]["echo_sixteenths"] for i in range(8)] == [float(v) for v in steps]
    assert R["delay time index 5"]["dry_gain"] == 0 and R["delay time index 5"]["wet_gain"] == 1
    assert abs(R["delay feedback 50"]["repeat_ratio"] - 0.4) < 1e-3 and abs(R["delay feedback 35"]["repeat_ratio"] - 0.28) < 1e-3
    assert abs(R["delay feedback 50"]["repeat_ratio_next"] - 0.4) < 1e-3
    f1, f2 = R["delay filter feedback 50"]["first_echo_db"], R["delay filter feedback 50"]["second_echo_db"]
    w8 = np.exp(-2j * np.pi * 8000 / sr)
    at8k = 20 * np.log10(abs((lp[0][0] + lp[0][1] * w8 + lp[0][2] * w8 * w8) / (lp[1][0] + lp[1][1] * w8 + lp[1][2] * w8 * w8)))
    assert abs(f1["200"]) < 0.2 and abs(f1["8000"] - at8k) < 0.5            # the first echo: once through the filter
    assert abs((f2["500"] - f1["500"]) - 20 * np.log10(0.4)) < 0.3          # the second: the repeat's gain,
    assert abs((f2["8000"] - f1["8000"]) - (20 * np.log10(0.4) + at8k)) < 0.7   # and the filter once more
    e = R["eq +6 dB"]["response_db"]
    assert abs(e["50"] - 6) < 0.3 and abs(e["5000"]) < 0.2 and abs(R["eq -6 dB"]["response_db"]["50"] + 6) < 0.3
    v = R["reverb wet 100"]
    assert abs(v["ir"]["gain"] - 0.7) < 0.01 and abs(v["ir"]["lag_ms"] - 10) < 0.1 and v["ir"]["correlation"] > 0.999
    assert v["ir_filtered"]["correlation"] < v["ir"]["correlation"] and abs(v["dry_gain"]) < 1e-3
    h = R["reverb wet 50"]
    assert abs(h["dry_gain"] - 0.5) < 1e-3 and abs(h["ir"]["gain"] - 0.35) < 0.01 and h["ir"]["correlation"] > 0.99


def test_live_calibration_set_is_written(tmp_path, monkeypatch):
    """livecal.write: one track per test with its device (none on the reference), each clip in its own 8 bars of the
    Arrangement at 120, the same signal file, faders at 0 dB, Beats mode, the loop brace over everything, ids unique;
    the manifest lists every test's place and the values written."""
    import json
    import xml.etree.ElementTree as ET
    from digitalcrate import als, livecal
    try:
        als.devices_ok()
    except FileNotFoundError:
        pytest.skip("needs Ableton Live installed, with its default device presets")
    monkeypatch.setattr(livecal.C, "ABLETON_SAMPLES", tmp_path / "ableton")
    assert livecal.default_dest() == tmp_path / "ableton" / "Mashups" / "_Calibration"
    f = livecal.write()
    assert f == tmp_path / "ableton" / "Mashups" / "_Calibration" / "Calibration.als"
    man = json.loads((f.parent / "manifest.json").read_text())
    ls = _live_set(f)
    tr = [t for t in ls.find("Tracks") if t.tag == "AudioTrack"]
    assert len(tr) == len(man["tests"]) == 22 and man["bpm"] == 120
    want = {None: [], "delay": ["Delay"], "eq": ["Eq8"], "reverb": ["Hybrid"]}
    for k, (t, m) in enumerate(zip(tr, man["tests"])):
        assert t.find("Name/EffectiveName").get("Value") == f"{k + 1:02d} {m['name']}"
        assert [d.tag for d in t.find("DeviceChain/DeviceChain/Devices")] == want[m["device"]]
        (c,) = list(t.iter("AudioClip"))
        assert (float(c.get("Time")), float(c.find("CurrentEnd").get("Value"))) == (k * 32, k * 32 + 32) == (m["start_beat"], m["start_beat"] + m["beats"])
        assert c.find("WarpMode").get("Value") == "0" and c.find("SampleRef/FileRef/Path").get("Value").endswith("Calibration signal.wav")
        assert float(t.find("DeviceChain/Mixer/Volume/Manual").get("Value")) == 1 and float(c.find("SampleVolume").get("Value")) == 1
        assert not list(t.find("DeviceChain/MainSequencer/ClipSlotList").iter("AudioClip"))
    d = tr[3].find("DeviceChain/DeviceChain/Devices/Delay")                 # "delay drywet 25 mode 1"
    assert (d.find("DryWet/Manual").get("Value"), d.find("DryWetMode").get("Value"), d.find("Filter_On/Manual").get("Value")) == ("0.250000", "1", "false")
    assert man["tests"][3]["written"]["DryWetMode"] == "1" and man["tests"][-1]["written"]["Eq_On"] == "false"
    assert float(tr[-2].find("DeviceChain/DeviceChain/Devices/Hybrid/DryWet/Manual").get("Value")) == 0.5
    assert (f.parent / man["reverb"]["ir"]).exists() and "Convolution_IrSize" in man["tests"][-1]["written"]
    tp = ls.find("Transport")
    assert (float(tp.find("LoopStart").get("Value")), float(tp.find("LoopLength").get("Value")), tp.find("LoopOn").get("Value")) == (0, 22 * 32, "true")
    ids = [e.get("Id") for e in ls.iter() if als_pointee(e.tag) and e.get("Id")]
    assert len(ids) == len(set(ids)) and max(map(int, ids)) < int(ls.find("NextPointeeId").get("Value"))
    ET.tostring(ls)


def test_mixer_port_of_harmonics_duck_and_compressor_known_answers():
    """The parts of mixfx that are not linear, against answers worked out without them. Harmonics: a quiet tone comes
    out of the driven path 18 times as loud (x6 into tanh(3x)), less its 110 Hz filters, 192 samples late; a loud one
    is clipped flat. Octave: a 60 Hz tone comes out at 120 Hz. The level compensation: 1 / (1 + a) when the harmonics
    are the part itself. Duck: a strong drum holds the bass's shelf down by the full depth, a silent one leaves the
    bass alone. Compressor: nothing happens under the threshold; far above the knee the level rises by 1 / ratio;
    the output is 6 ms late."""
    from scipy.signal import lfilter
    from digitalcrate import mixfx
    sr = 44100
    t = np.arange(sr) / sr
    amp = lambda v, hz: 2 * abs(np.dot(v, np.exp(-2j * np.pi * hz * np.arange(len(v)) / sr))) / len(v)
    q = 1e-4 * np.sin(2 * np.pi * 1000 * t)
    d = mixfx.drive_path(q, sr)
    hp = mixfx.biquad("highpass", sr, 110)
    w = np.exp(-2j * np.pi * 1000 / sr)
    h1k = abs((hp[0][0] + hp[0][1] * w + hp[0][2] * w * w) / (hp[1][0] + hp[1][1] * w + hp[1][2] * w * w)) ** 2
    assert abs(amp(d[sr // 2:sr // 2 + 4410], 1000) / 1e-4 - 18 * h1k) < 0.05
    nz = 1e-4 * np.random.default_rng(1).standard_normal(sr)                 # quiet noise: the shaper is a plain x18 for it
    want = 18 * lfilter(hp[0] / hp[1][0], hp[1] / hp[1][0], lfilter(hp[0] / hp[1][0], hp[1] / hp[1][0], nz))
    got = mixfx.drive_path(nz, sr)
    lag = int(np.argmax(np.correlate(got[20000:24000 + 800], want[20000:24000], "valid")))
    assert lag == mixfx.SHAPER_LATE == 192
    loud = mixfx.drive_path(0.5 * np.sin(2 * np.pi * 1000 * t), sr)
    assert abs(amp(loud[sr // 2:sr // 2 + 4410], 1000) - 4 / np.pi * np.tanh(3) * h1k) < 0.03     # a square wave's fundamental
    o = mixfx.octave_path(0.3 * np.sin(2 * np.pi * 60 * t), sr)[sr // 2:]
    assert amp(o, 120) > 0.03 and amp(o, 60) < 0.01 * amp(o, 120)
    x = np.sin(2 * np.pi * 300 * t)
    assert mixfx.harm_comp(x, 0 * x, 0.7) == 1 and abs(mixfx.harm_comp(x, x, 0.5) - 1 / 1.5) < 1e-9 and mixfx.harm_comp(x, x, 0) == 1
    y, c = mixfx.harmonics(q, sr, 0.5)
    assert abs(c - mixfx.harm_comp(q, mixfx.harm_path(q, sr), 0.5)) < 1e-12 and np.allclose(y, c * (q + 0.5 * mixfx.harm_path(q, sr)))
    bass = 0.25 * np.sin(2 * np.pi * 50 * t)
    key = 0.5 * np.sign(np.sin(2 * np.pi * 50 * t))                         # lows that never let go: the envelope stays at 1
    env = mixfx.duck_env(key, sr)
    assert env[sr // 2:].min() > 0.999 and mixfx.duck_env(0 * key, sr).max() == 0
    held = mixfx.duck(bass, key, sr, 6)
    b, a = mixfx.biquad("lowshelf", sr, 120, gain=-6)
    assert np.abs(held[sr // 2:] - lfilter(b / a[0], a / a[0], bass)[sr // 2:]).max() < 1e-3
    assert np.abs(mixfx.duck(bass, 0 * key, sr, 6) - bass).max() < 1e-9
    assert mixfx.duck(np.stack([bass, bass]), key, sr, 6).shape == (2, sr)
    quiet = 0.01 * np.sin(2 * np.pi * 200 * t)
    yq, g = mixfx.compressor(quiet, sr, **mixfx.GLUE)
    D = int(mixfx.LOOKAHEAD * sr)
    assert np.abs(g - 1).max() < 1e-9 and np.abs(yq[D:] - quiet[:-D]).max() < 1e-12 and not yq[:D].any()
    lvl = lambda a: 20 * np.log10(mixfx.compressor(a * np.sin(2 * np.pi * 200 * np.arange(2 * sr) / sr), sr, **mixfx.GLUE)[1][-1])
    g1, g2 = lvl(10 ** (-3 / 20)), lvl(1.0)                                  # both above the knee's top (-6 dB)
    assert abs((g2 - g1) + 1.5) < 0.2 and g1 < -2                            # 3 dB more in, 1.5 dB more out
    m = mixfx.master(0.001 * np.sin(2 * np.pi * 1000 * np.arange(sr) / sr), sr)
    assert abs(amp(m[sr // 2:sr // 2 + 4410], 1000) / 0.001 - 0.9) < 0.01    # quiet: just the master's level


def test_live_calibration_2_ranks_its_grids(tmp_path):
    """livecal.analyze2 on a bounce made here (no Live): one setting in each grid gets the mixer's own version of the
    test (the "expected" audio), the others something else, the whole bounce 23 samples late. The report names those
    settings as the winners, at a distance near 0, and reads the reverb's dry and wet gains back."""
    import json
    import soundfile as sf
    from digitalcrate import livecal, mixfx
    sr = 44100
    files, ir, exp = livecal.prepare2(tmp_path)
    man = livecal.manifest2(tmp_path, "full", files, ir, exp)
    assert man["seconds"] < 12 * 60 and [t["name"] for t in man["tests"] if t["risky"]] == [t["name"] for t in man["tests"]][-21:]
    (tmp_path / "manifest.json").write_text(json.dumps(man))
    load = lambda rel: sf.read(str(tmp_path / rel), dtype="float64", always_2d=True)[0][:, 0]
    sig = {k: load(v) for k, v in man["signals"].items()}
    assert all(not y[:int(0.45 * sr)].any() for y in sig.values())            # every signal starts a beat in
    h = load(man["reverb"]["ir"])
    win = {"delay filter": "delay filter 560 Hz width 9", "saturator": "saturator type 3 drive 24", "roar": "roar type 6 amount 50",
           "glue": "glue threshold -15 rms", "limiter": "limiter", "duck": "duck multiband threshold -24 ratio -0.75"}
    lp = mixfx.biquad("lowpass", sr, 1500, q=-3.0103)
    from scipy.signal import lfilter
    dull = lambda v: lfilter(lp[0] / lp[1][0], lp[1] / lp[1][0], v)
    out = []
    for t in man["tests"]:
        x, e = sig[t["signal"]], t.get("expected")
        if t["kind"] == "reference":
            y = x
        elif t["kind"] == "hybrid":
            w = t["params"]["wet"]
            y = (1 - w) * x + 0.5 * w * np.convolve(x, h)[:len(x)]
        elif t["kind"] == "duck":
            y = load(e["6"]) if t["name"] == win["duck"] else x * 0.9
        elif t["name"] in win.values() or not t.get("grid"):
            y = load(e) * (1.5 if t["kind"] == "shaper" and t.get("grid") else 1.0)   # (a shaper's own level doesn't count against it)
            if t["kind"] == "dyn":                                           # (Live makes up for a device's delay; the mixer's compressor is 6 ms late)
                late = int(mixfx.LOOKAHEAD * sr)
                y = np.concatenate([y[late:], np.zeros(late)])
        elif t["kind"] == "dfilt":
            y = dull(load(e))
        elif t["kind"] == "shaper":
            y = np.clip(4 * x, -0.2, 0.3)
        else:
            y = x
        out.append(y)
    bounce = np.concatenate([np.zeros(23), np.concatenate(out)])
    sf.write(str(tmp_path / "bounce.wav"), np.stack([bounce, bounce]).T, sr, subtype="FLOAT")
    R = livecal.analyze(tmp_path / "bounce.wav", tmp_path / "manifest.json")
    assert R["offset_samples"] == 23 and abs(R["reference_gain"] - 1) < 1e-3
    W = R["winners"]
    assert {g: W[g] for g in ("delay filter", "saturator", "roar", "glue", "limiter")} == {g: win[g] for g in ("delay filter", "saturator", "roar", "glue", "limiter")}
    assert W["duck 6 dB"] == win["duck"] and R["grids"]["duck 6 dB"][0]["distance"] < 0.2
    for g in ("delay filter", "saturator", "roar", "glue", "limiter"):
        assert R["grids"][g][0]["distance"] < 0.3 < R["grids"][g][1]["distance"], g
    assert abs(R["grids"]["saturator"][0]["level_offset_db"] - 20 * np.log10(1.5)) < 0.2
    T = R["tests"]
    assert abs(T["reverb wet 25"]["dry_gain"] - 0.75) < 0.02 and abs(T["reverb wet 25"]["wet_gain"] - 0.125) < 0.01
    assert abs(T["reverb wet 90"]["wet_gain"] - 0.45) < 0.02 and T["reverb blend 0"]["likeness"] > 0.98 and abs(T["reverb blend 0"]["dry_gain"]) < 0.02
    assert T["harmonics rack 60"]["distance"] < 0.3 and T["glue on a group"]["distance"] < 0.3 and T["master chain"]["distance"] < 0.3
    f1 = T["delay filter 560 Hz width 9"]["first_echo_db"]
    assert abs(f1["500"]) < 0.5 and f1["8000"] < -8                          # the mixer's 4.5 kHz low-pass on the echo
    assert T["duck multiband threshold -24 ratio -0.75"]["most_reduction_db"] < -3 and T["glue threshold -15 rms"]["most_reduction_db"] < -2
    tab = T["saturator type 3 drive 24"]["expected_harmonics_db"]
    assert tab["220 Hz -6 dB"][2] > tab["220 Hz -6 dB"][1] + 20              # tanh: odd harmonics, hardly any even ones
    short = np.concatenate([np.zeros(23), np.concatenate(out[:40])])
    sf.write(str(tmp_path / "short.wav"), np.stack([short, short]).T, sr, subtype="FLOAT")
    S = livecal.analyze(tmp_path / "short.wav", tmp_path / "manifest.json")
    assert S["tests"]["limiter"] == dict(error="the bounce ends before this test") and S["winners"]["delay filter"] == win["delay filter"]


def test_live_calibration_reads_a_bounce_without_its_click(tmp_path):
    """The first calibration set's analysis when Live has taken the click at each clip's start away (its fade-in):
    the same numbers, read from the sweeps instead."""
    import json
    import soundfile as sf
    from digitalcrate import livecal, stems
    sr = 44100
    sig = livecal.signal(sr).astype(np.float64)
    sig[0] = 0                                                               # the click is gone
    ir = stems.reverb_ir("plate", None, sr).astype(np.float64)[0]
    (tmp_path / "Parts").mkdir()
    sf.write(str(tmp_path / "Parts" / "Reverb plate.wav"), np.stack([ir, ir]).T, sr, subtype="FLOAT")
    man = livecal.manifest(sr=sr, ir="Parts/Reverb plate.wav")
    (tmp_path / "manifest.json").write_text(json.dumps(man))
    six = sr * 60 / 120 / 4
    steps = [1, 2, 3, 4, 5, 6, 8, 16]
    def shift(v, k):
        o = np.zeros_like(v); k = int(round(k)); o[k:] = v[:len(v) - k]
        return o
    out = []
    for t in man["tests"]:
        P = t["params"]
        if t["device"] == "delay":
            D = steps[P["sync"]] * six
            y, e = (1 - P["wet"]) * sig, P["wet"] * shift(sig, D)
            for _ in range(8):
                y = y + e
                e = P["feedback"] * shift(e, D)
        elif t["device"] == "reverb":
            w = 0.7 * np.convolve(sig, ir)[:len(sig)]
            y = w if P["wet"] == 1 else 0.5 * sig + 0.5 * w
        else:
            y = sig.copy()
        out.append(y)
    bounce = np.concatenate(out)
    sf.write(str(tmp_path / "bounce.wav"), np.stack([bounce, bounce]).T, sr, subtype="FLOAT")
    R = livecal.analyze(tmp_path / "bounce.wav", tmp_path / "manifest.json")
    assert R["reference"]["read_from"] == "sweep"
    a = R["delay drywet 25 mode 0"]
    assert abs(a["dry_gain"] - 0.75) < 0.01 and abs(a["wet_gain"] - 0.25) < 0.01 and abs(a["echo_sixteenths"] - 4) < 0.01
    assert [round(R[f"delay time index {i}"]["echo_sixteenths"], 2) for i in range(8)] == [float(v) for v in steps]
    assert abs(R["delay feedback 50"]["repeat_ratio"] - 0.5) < 0.01 and abs(R["delay feedback 35"]["repeat_ratio"] - 0.35) < 0.01
    v = R["reverb wet 100"]
    assert abs(v["ir"]["gain"] - 0.7) < 0.05 and v["ir"]["correlation"] > 0.8 and abs(R["reverb wet 50"]["dry_gain"] - 0.5) < 0.01


def test_live_calibration_2_set_is_written(tmp_path, monkeypatch):
    """livecal.write2: the full set and the safe one, each with its manifest. A track per test in its own stretch of
    the Arrangement, the clips' Fade off; ids unique; the racks hold a dry and a wet chain; every duck device listens
    to the key track; the glue's group track comes before its two members, which play into it; Main has devices only
    in the full set; the safe set has no rack, side-chain or group."""
    import json
    import xml.etree.ElementTree as ET
    from digitalcrate import als, livecal
    try:
        als.devices_ok(); als._rack_template(); als._group_template()
        for n in ("Saturator", "Roar", "Compressor", "Multiband Dynamics", "Limiter"):
            als.device(n)
    except FileNotFoundError:
        pytest.skip("needs Ableton Live 12 Suite installed, with its presets, lessons and templates")
    monkeypatch.setattr(livecal.C, "ABLETON_SAMPLES", tmp_path / "ableton")
    f = livecal.write2()
    dest = tmp_path / "ableton" / "Mashups" / "_Calibration2"
    assert f == dest / "Calibration 2.als" and (dest / "Calibration 2 safe.als").exists()
    for nm, mf in (("Calibration 2.als", "manifest.json"), ("Calibration 2 safe.als", "manifest safe.json")):
        man = json.loads((dest / mf).read_text())
        ls = _live_set(dest / nm)
        full = mf == "manifest.json"
        tr = [t for t in ls.find("Tracks") if t.tag == "AudioTrack"]
        by = {t.find("Name/EffectiveName").get("Value"): t for t in tr}
        tests = man["tests"]
        assert man["seconds"] < 12 * 60 and man["version"] == 2 and len(tr) == len(tests) + (2 if full else 0)
        for k, m in enumerate(tests):
            t = by[f"{k + 1:02d} {m['name']}"]
            (c,) = list(t.iter("AudioClip"))
            assert (float(c.get("Time")), float(c.find("CurrentEnd").get("Value"))) == (m["start_beat"], m["start_beat"] + m["beats"])
            assert c.find("Fade").get("Value") == "false" and c.find("WarpMode").get("Value") == "0"
            assert c.find("SampleRef/FileRef/Path").get("Value").endswith(f"Calibration {m['signal']}.wav")
            assert (m["kind"] == "reference") == (not len(t.find("DeviceChain/DeviceChain/Devices")))  or m["params"].get("device") == "group"
            if m.get("expected"):
                assert all((dest / e).exists() for e in (m["expected"].values() if isinstance(m["expected"], dict) else [m["expected"]]))
        ids = [e.get("Id") for e in ls.iter() if als_pointee(e.tag) and e.get("Id")]
        assert len(ids) == len(set(ids)) and max(map(int, ids)) < int(ls.find("NextPointeeId").get("Value"))
        for e in ls.iter():
            if e.tag in ("Devices", "Branches", "Tracks", "Slots"):
                own = [c.get("Id") for c in e if c.get("Id") is not None]
                assert len(own) == len(set(own)), e.tag
        racks, groups = list(ls.iter("AudioEffectGroupDevice")), [t for t in ls.find("Tracks") if t.tag == "GroupTrack"]
        chained = [e for e in ls.iter() if e.find("SideChain/RoutedInput/Routable/Target") is not None
                   and e.find("SideChain/RoutedInput/Routable/Target").get("Value") != "AudioIn/None"]
        main = [d.tag for d in ls.find("MainTrack/DeviceChain/DeviceChain/Devices")]
        tp = ls.find("Transport")
        assert float(tp.find("LoopLength").get("Value")) == man["total_beats"] and tp.find("LoopOn").get("Value") == "true"
        if not full:
            assert not racks and not groups and not chained and not main and not any(m["risky"] for m in tests)
            continue
        assert main == ["Eq8", "Compressor2"] and len(racks) == 5 and len(groups) == 1 and len(chained) == 14
        for r in racks:
            names = [b.find("Name/EffectiveName").get("Value") for b in r.find("Branches")]
            assert names[0] == "Dry" and names[1] in ("Harmonics", "Octave") and [b.get("Id") for b in r.find("Branches")] == ["0", "1"]
            wet = [d.tag for d in r.find("Branches")[1].find("DeviceChain")[0].find("Devices")]
            assert wet == (["Saturator", "Eq8"] if names[1] == "Harmonics" else ["Eq8", "Roar", "Eq8"])
        r60 = by[next(n for n in by if "harmonics rack 60" in n)].find("DeviceChain/DeviceChain/Devices/AudioEffectGroupDevice")
        assert [float(b.find("MixerDevice/Volume/Manual").get("Value")) for b in r60.find("Branches")] == [1.0, 0.21]   # 0.35 x 60%
        key = by["Duck key"]
        assert len(list(key.iter("AudioClip"))) == 15 and float(key.find("DeviceChain/Mixer/Volume/Manual").get("Value")) < 0.001
        assert {e.find("SideChain/RoutedInput/Routable/Target").get("Value") for e in chained} == {f"AudioIn/Track.{key.get('Id')}/PostFxOut"}
        assert all(e.find("SideChain/OnOff/Manual").get("Value") == "true" for e in chained)
        order = [t for t in ls.find("Tracks")]
        gi = order.index(groups[0])
        members = [t for t in tr if t.find("TrackGroupId").get("Value") == groups[0].get("Id")]
        assert members == order[gi + 1:gi + 3] and all(t.find("DeviceChain/AudioOutputRouting/Target").get("Value") == "AudioOut/GroupTrack" for t in members)
        assert [d.tag for d in groups[0].find("DeviceChain/DeviceChain/Devices")] == ["Compressor2"]
        assert len(groups[0].find("Slots")) == len(ls.find("Scenes")) and len(groups[0].find("DeviceChain/Mixer/Sends")) == 2
        assert all(t.find("DeviceChain/AudioOutputRouting/Target").get("Value") == "AudioOut/Main" for t in tr if t not in members)
        sat = by[next(n for n in by if "saturator type 3 drive 24" in n)].find("DeviceChain/DeviceChain/Devices/Saturator")
        assert (sat.find("Type/Manual").get("Value"), float(sat.find("PreDrive/Manual").get("Value")), sat.find("ColorOn/Manual").get("Value")) == ("3", 24, "false")
        df = by[next(n for n in by if n.endswith("delay filter 560 Hz width 9"))].find("DeviceChain/DeviceChain/Devices/Delay")
        assert (float(df.find("Filter_Frequency/Manual").get("Value")), float(df.find("Filter_Bandwidth/Manual").get("Value")), float(df.find("DryWet/Manual").get("Value"))) == (560, 9, 1)
        ET.tostring(ls)


def test_mashup_export_extras(tmp_path, monkeypatch, stems_scratch):
    """The rest of the mixer as Live devices. By default harmonics, glue and master (the duck only when asked for);
    extras=False leaves them all out. A track with harmonics gets a rack before its EQ (the dry chain empty, the shaper
    and filters on the other at the mixer's gain for that path, both turned down by the part's level compensation times
    the delay's make-up, which then isn't in the clip's gain); with the duck the bass gets a compressor keyed from the
    drums track; drums and tops play into a group track with a compressor, the tops moved up beside the drums; Main
    gets the master chain and its fader at 0.9."""
    import xml.etree.ElementTree as ET
    from digitalcrate import als, mixfx
    stems, part, (A, B, C) = _mash_env(stems_scratch, tmp_path, monkeypatch)
    try:
        als.devices_ok(); als._rack_template(); als._group_template()
        for n in ("Saturator", "Roar", "Compressor", "Multiband Dynamics"):
            als.device(n)
    except FileNotFoundError:
        pytest.skip("needs Ableton Live 12 Suite installed, with its presets, lessons and templates")
    dest = tmp_path / "ableton" / "Mashups" / "Unit extras"
    A["slots"]["other"].update(eq=[3, 0, 0], harm=0.5, dly=0.25)
    A["slots"]["bass"].update(harm=0.8, hk="oct")
    plain = stems.export("Unit extras", 100, "C", [A, B, C], reveal=False, extras=False)
    lp = _live_set(dest / plain["als"])
    assert "extras" not in plain["effects"] and not list(lp.iter("AudioEffectGroupDevice")) and not list(lp.iter("GroupTrack"))
    assert not len(lp.find("MainTrack/DeviceChain/DeviceChain/Devices"))
    assert als._shipped_extras == ("harmonics", "glue", "master")
    monkeypatch.setattr(als, "DEFAULT_EXTRAS", als._shipped_extras)
    d0 = stems.export("Unit extras", 100, "C", [A, B, C], reveal=False)
    l0 = _live_set(dest / d0["als"])
    assert d0["effects"]["extras"] == dict(glue=2, harmonics=2, master=1) and not list(l0.iter("MultibandDynamics"))
    assert len(list(l0.iter("GroupTrack"))) == 1 and len(l0.find("MainTrack/DeviceChain/DeviceChain/Devices")) == 3
    assert not [e for e in l0.iter("Compressor2") if e.find("SideChain/OnOff/Manual").get("Value") == "true"]   # no duck
    r = stems.export("Unit extras", 100, "C", [dict(A, duck=dict(bass=dict(on=True, db=6))), B, C], reveal=False, extras=True)
    assert r["effects"]["extras"] == dict(duck=1, glue=2, harmonics=2, master=1)
    ls = _live_set(dest / r["als"])
    order = [t for t in ls.find("Tracks") if t.tag != "ReturnTrack"]
    names = [(t.tag, t.find("Name/EffectiveName").get("Value").split(" ")[0]) for t in order]
    assert names == [("GroupTrack", "Drums"), ("AudioTrack", "Drums"), ("AudioTrack", "Tops"), ("AudioTrack", "Other"), ("AudioTrack", "Bass")]
    grp, drums, tops, other, bass = order
    assert drums.find("TrackGroupId").get("Value") == tops.find("TrackGroupId").get("Value") == grp.get("Id")
    assert other.find("TrackGroupId").get("Value") == "-1" and [d.tag for d in grp.find("DeviceChain/DeviceChain/Devices")] == ["Compressor2"]
    devs = lambda t: list(t.find("DeviceChain/DeviceChain/Devices"))
    assert [d.tag for d in devs(other)] == ["AudioEffectGroupDevice", "Eq8", "Delay"] and [d.tag for d in devs(bass)] == ["AudioEffectGroupDevice", "Compressor2"]
    rk = devs(other)[0]
    chains = [(b.find("Name/EffectiveName").get("Value"), [d.tag for d in b.find("DeviceChain")[0].find("Devices")],
               float(b.find("MixerDevice/Volume/Manual").get("Value"))) for b in rk.find("Branches")]
    import soundfile as sf
    x, sr = sf.read(next(other.iter("AudioClip")).find("SampleRef/FileRef/Path").get("Value"), dtype="float64", always_2d=True)
    comp = mixfx.harm_comp(x.T, mixfx.harm_path(x.T, sr, "drive"), 0.5)
    assert [c[:2] for c in chains] == [("Dry", []), ("Harmonics", ["Saturator", "Eq8"])]
    assert abs(chains[0][2] - comp * 1.25) < 1e-4 and abs(chains[1][2] - 0.35 * 0.5 * comp * 1.25) < 1e-4
    assert all(float(b.find("MixerDevice/Panorama/Manual").get("Value")) == 0 for b in rk.find("Branches"))
    sat = rk.find("Branches")[1].find("DeviceChain")[0].find("Devices")[0]
    assert (sat.find("Type/Manual").get("Value"), float(sat.find("PreDrive/Manual").get("Value"))) == ("1", 23)
    assert abs(float(next(other.iter("AudioClip")).find("SampleVolume").get("Value")) - 1) < 1e-4       # the make-up is on the rack
    owet = devs(bass)[0].find("Branches")[1]
    pre, ro, post = owet.find("DeviceChain")[0].find("Devices")
    assert (pre.tag, ro.tag, post.tag) == ("Eq8", "Roar", "Eq8")
    assert (ro.find("Stage1_Shaper_Type/Manual").get("Value"), float(ro.find("Stage1_Shaper_Amount/Manual").get("Value"))) == ("6", 0.25)
    pad = lambda e, i: (e.find(f"Bands.{i}/ParameterA/Mode/Manual").get("Value"), float(e.find(f"Bands.{i}/ParameterA/Freq/Manual").get("Value")),
                        float(e.find(f"Bands.{i}/ParameterA/Gain/Manual").get("Value")))
    assert pad(pre, 2) == ("2", 22000, -12) and pad(post, 3) == ("2", 22000, 12)     # 12 dB off before the Roar, back after it
    xb, sb = sf.read(next(bass.iter("AudioClip")).find("SampleRef/FileRef/Path").get("Value"), dtype="float64", always_2d=True)
    cb = mixfx.harm_comp(xb.T, mixfx.harm_path(xb.T, sb, "oct"), 0.8)
    assert abs(float(owet.find("MixerDevice/Volume/Manual").get("Value")) - 1.35 * 0.8 * 10 ** (-8.23 / 20) * cb) < 1e-4
    dk = devs(bass)[1]
    assert dk.find("SideChain/RoutedInput/Routable/Target").get("Value") == f"AudioIn/Track.{drums.get('Id')}/PostFxOut"
    assert abs(20 * np.log10(float(dk.find("Threshold/Manual").get("Value"))) + 30) < 0.01 and float(dk.find("Ratio/Manual").get("Value")) == 2   # (6 dB asked: the deep setting)
    gc = grp.find("DeviceChain/DeviceChain/Devices/Compressor2")
    assert abs(20 * np.log10(float(gc.find("Threshold/Manual").get("Value"))) + 12) < 0.01
    assert (float(gc.find("Attack/Manual").get("Value")), float(gc.find("Release/Manual").get("Value")), float(gc.find("Knee/Manual").get("Value"))) == (10, 60, 12)
    main = ls.find("MainTrack")
    assert [d.tag for d in main.find("DeviceChain/DeviceChain/Devices")] == ["Eq8", "Compressor2", "Compressor2"]
    assert abs(float(main.find("DeviceChain/Mixer/Volume/Manual").get("Value")) - 0.9) < 1e-6
    thr = [20 * np.log10(float(d.find("Threshold/Manual").get("Value"))) for d in main.find("DeviceChain/DeviceChain/Devices") if d.tag == "Compressor2"]
    assert abs(thr[0] - (-12 + 0.915)) < 0.01 and abs(thr[1] - (-3 + 0.915)) < 0.01
    ids = [e.get("Id") for e in ls.iter() if als_pointee(e.tag) and e.get("Id")]
    assert len(ids) == len(set(ids)) and max(map(int, ids)) < int(ls.find("NextPointeeId").get("Value"))
    assert len(grp.find("Slots")) == len(ls.find("Scenes")) == 3
    some = stems.export("Unit extras", 100, "C", [A, B, C], reveal=False, extras=["harmonics"], glue=False, master=False)
    l2 = _live_set(dest / some["als"])
    assert some["effects"]["extras"] == dict(harmonics=2) and not list(l2.iter("GroupTrack")) and not list(l2.iter("MultibandDynamics"))
    off = stems.export("Unit extras", 100, "C", [A, B, C], reveal=False, extras=True, glue=False, master=False)
    assert off["effects"]["extras"] == dict(duck=1, glue=0, harmonics=2, master=0)
    assert "extras" not in stems.export("Unit extras", 100, "C", [A, B, C], reveal=False, effects="rendered", extras=True)["effects"]
    with pytest.raises(ValueError):
        stems.export("Unit extras", 100, "C", [A, B, C], reveal=False, extras=["sparkle"])
    ET.tostring(ls)


def test_the_reverb_impulse_response_is_the_pages():
    """reverb_ir follows the page's makeIR: the same seeded noise (its first draws checked against the generator run
    by hand), silent through the pre-delay, unit energy per channel, the length from the decay, the same every time."""
    from digitalcrate import stems
    a = stems.reverb_ir("plate", 1.8, 44100)
    assert a.shape == (2, int(np.ceil((1.8 * 1.25 + 0.012) * 44100))) and a.dtype == np.float32
    assert not a[:, :int(0.012 * 44100) + 1].any() and abs(float((a ** 2).sum()) / 2 - 1) < 1e-4
    assert np.array_equal(a, stems.reverb_ir("plate", 1.8, 44100)) and not np.array_equal(a[0], a[1])
    seed, u = 1234567, []
    for _ in range(12):
        seed = (seed * 1664525 + 1013904223) % 2 ** 32
        u.append(seed / 4294967296)
    kL, kH = np.exp(-2 * np.pi * 350 / 44100), np.exp(-2 * np.pi * 3500 / 44100)
    att, pre, lp, lp2, raw = int(0.012 * 44100), int(0.012 * 44100), 0.0, 0.0, []
    for k in range(3):                                                       # the page's loop, its first three samples
        x, t = (sum(u[4 * k:4 * k + 4]) - 2) * 1.2, k / 44100
        lp, lp2 = kL * lp + (1 - kL) * x, kH * lp2 + (1 - kH) * x
        raw.append((lp * 10 ** (-3 * t / (1.8 * 1.15)) * 1.6 + (lp2 - lp) * 10 ** (-3 * t / 1.8)
                    + (x - lp2) * 10 ** (-3 * t / (1.8 * (0.35 + 0.45 * 0.9))) * 0.9) * min(1, k / att))
    b = a.astype(np.float64)
    assert b[0, pre] == 0 and raw[1] and abs(b[0, pre + 2] / b[0, pre + 1] - raw[2] / raw[1]) < 1e-4
    assert stems.reverb_ir("hall", 3.2, 44100).shape[1] > a.shape[1]
    assert abs(float(np.abs(stems.reverb_ir("room")).max()) - float(np.abs(stems.reverb_ir("room", 0.7)).max())) < 1e-9


def test_clean_takes_leaked_drum_hits_out_of_a_part(tmp_path, monkeypatch, stems_scratch):
    """Clean on an Other (or Vocals) part: the render with cond 1 (and 2, stronger) is another file of exactly the
    same length in which a click train that leaked into the stem is mostly gone and a held tone stays within about a
    dB. Drums never get it; an unknown strength is refused; the Live export writes the cleaned part."""
    import soundfile as sf
    stems, part, (A, B, C) = _mash_env(stems_scratch, tmp_path, monkeypatch)
    bar = 240.0 / 110
    n = int(24 * bar * SR)
    t = np.arange(n) / SR
    tone = (0.2 * np.sin(2 * np.pi * 330 * t)).astype(np.float32)
    rng = np.random.default_rng(3)
    clicks = np.zeros(n, np.float32)
    for k in range(24 * 4):                                                 # a hit on every beat: 6 ms of noise
        a0 = int(k * bar / 4 * SR) + 500
        clicks[a0:a0 + 265] = rng.standard_normal(265).astype(np.float32) * 0.2 * np.hanning(265)
    y = tone + clicks
    sf.write(str(stems.DIR / "t2" / "other.flac"), np.stack([y, y]).T, SR, format="FLAC", subtype="PCM_16")
    raw = np.stack([y, y])[:, :int(8 * bar * SR)]
    def parts_of(x):                                                       # (the tone's level, the hits' level above 3 kHz)
        X = np.abs(np.fft.rfft(x[0])) ** 2; f = np.fft.rfftfreq(x.shape[1], 1 / SR)
        return 10 * np.log10(X[(f > 300) & (f < 360)].sum()), 10 * np.log10(X[f > 3000].sum() + 1e-12)
    t0, c0 = parts_of(raw)
    for margin, least in ((1.0, 10), (2.0, 12)):
        z = stems._declick(raw, margin)
        t1, c1 = parts_of(z)
        assert z.shape == raw.shape and abs(t1 - t0) < 1.0 and c0 - c1 > least, (margin, t1 - t0, c0 - c1)
    read = lambda f: sf.read(str(f), dtype="float32", always_2d=True)[0].T
    r0 = stems.render(2, "other", 4, 4, 110, 0)
    r1 = stems.render(2, "other", 4, 4, 110, 0, cond=1)
    r2 = stems.render(2, "other", 4, 4, 110, 0, cond=2)
    assert len({r0, r1, r2}) == 3 and stems.render(2, "other", 4, 4, 110, 0, cond=1) == r1
    a, b, c = read(r0), read(r1), read(r2)
    assert a.shape == b.shape == c.shape
    rel = lambda x: (lambda tc: tc[1] - tc[0])(parts_of(x))                 # the hits beside the tone (the part is leveled)
    assert rel(a) - rel(b) > 10 and rel(a) - rel(c) > 12
    assert stems.render(2, "vocals", 4, 4, 110, 0, cond=1) != stems.render(2, "vocals", 4, 4, 110, 0)
    assert stems.render(1, "drums", 4, 4, 110, 0, cond=1) == stems.render(1, "drums", 4, 4, 110, 0)   # ignored
    with pytest.raises(ValueError):
        stems.render(2, "other", 4, 4, 110, 0, cond=3)
    assert len(list(stems.CACHE.glob("cl-*.flac"))) == 3                     # the cleaned cuts are kept (other 1, 2; vocals 1)
    stems.render(2, "other", 4, 4, 100, 2, cond=1)                           # another tempo and pitch: the same cleaned cut
    assert len(list(stems.CACHE.glob("cl-*.flac"))) == 3
    A2 = dict(A, order=["other"], slots=dict(other=part("other", 2, cond=1)))
    r = stems.export("Unit clean", 110, "C", [A2], reveal=False, effects="dry")
    ls = _live_set(tmp_path / "ableton" / "Mashups" / "Unit clean" / r["als"])
    (clip,) = list(ls.iter("AudioClip"))
    f = clip.find("SampleRef/FileRef/Path").get("Value")
    assert " clean1" in f and rel(a) - rel(read(f)) > 10


def _sung(nb, bpm, hz):
    """A vocals stem: a voice-like note (harmonics) on every beat, 300 ms with a sharp attack, at hz."""
    bar = 240.0 / bpm
    t = np.arange(int(nb * bar * SR)) / SR
    y = sum(0.25 / k * np.sin(2 * np.pi * hz * k * t) for k in range(1, 6))
    env = np.zeros_like(t)
    for j in range(nb * 4):
        a0 = int(j * bar / 4 * SR)
        env[a0:a0 + int(0.3 * SR)] = np.minimum(1, np.arange(min(int(0.3 * SR), len(t) - a0)) / (0.004 * SR))
    return (y * env).astype(np.float32)


def _onsets(y, sr=SR):
    """Where each note starts (seconds): the 2 ms level crossing a tenth of the loudest, rising."""
    e = np.abs(y).reshape(-1)[:len(y) // 88 * 88].reshape(-1, 88).max(1)
    up = np.flatnonzero((e[1:] > 0.1 * e.max()) & (e[:-1] <= 0.1 * e.max())) + 1
    return up * 88 / sr


def test_tune_pulls_a_vocal_part_to_the_key_on_the_bar(tmp_path, monkeypatch, stems_scratch):
    """Tune on a Vocals part: an A sung 30 cents flat, rendered at another tempo, comes out at 440 Hz in a file of
    its own, exactly as many frames as the plain part, every note starting where it did (no drift). The song's pitch
    is tracked once: a second Tune setting reads the kept contour. Off, no strength or another stem: the plain file."""
    import soundfile as sf
    from digitalcrate import retune
    stems = stems_scratch
    _fake_stem_song(tmp_path, 1, 100, 9, "major", 9)
    nb = len(stems.library()[1]["bars"]) - 1
    flat = 440 * 2 ** (-0.3 / 12)
    y = _sung(nb, 100, flat)
    sf.write(str(stems.DIR / "t1" / "vocals.flac"), np.stack([y, y]).T, SR, format="FLAC", subtype="PCM_16")
    calls = []
    real = retune.fast_track
    monkeypatch.setattr(retune, "fast_track", lambda *a, **k: calls.append(1) or real(*a, **k))
    read = lambda f: sf.read(str(f), dtype="float32", always_2d=True)[0].T
    plain = stems.render(1, "vocals", 4, 4, 110)
    hard = stems.render(1, "vocals", 4, 4, 110, tune=dict(amt=1, spd=0, key="A"))
    a, b = read(plain), read(hard)
    assert hard != plain and a.shape == b.shape
    assert len(calls) == 1 and (stems.DIR / "t1" / f"vocals-f0v{stems.CONTOUR_V}.npy").exists()
    oa, ob = _onsets(a[0]), _onsets(b[0])
    assert len(oa) >= 15 and len(ob) == len(oa) and np.abs(ob - oa).max() < 0.004, np.abs(ob - oa).max()
    cents = lambda z: 1200 * np.log2(_f0(z) / 440)
    assert cents(a) < -25 and abs(cents(b)) < 8, (cents(a), cents(b))
    soft = stems.render(1, "vocals", 4, 4, 110, tune=dict(amt=0.8, spd=60, key="A"))
    assert soft not in (plain, hard) and read(soft).shape == a.shape and len(calls) == 1   # (the contour, kept)
    assert stems.render(1, "vocals", 4, 4, 110, tune=dict(amt=1, spd=0, key="A")) == hard
    assert stems.render(1, "vocals", 4, 4, 110, tune=dict(amt=1, spd=0, key="A", off=True)) == plain
    assert stems.render(1, "vocals", 4, 4, 110, tune=dict(amt=0, spd=0, key="A")) == plain
    assert stems.render(1, "other", 4, 4, 110, tune=dict(amt=1, spd=0, key="A")) == stems.render(1, "other", 4, 4, 110)
    assert stems.parse_tune(stems.tune_key(stems.clean_tune(dict(amt=0.8, spd=60, key="F#m")))) == (0.8, 60, "F#m")
    cut = [[4, 1], [None, 1], [6, 1, 1]]                                   # a splice (a rest, a piece backwards): its length
    sp = stems.render(1, "vocals", 0, 4, 110, cut=cut, tune=dict(amt=1, spd=0, key="A"))
    assert sf.info(str(sp)).frames == sf.info(str(stems.render(1, "vocals", 0, 4, 110, cut=cut))).frames


def test_mashup_export_writes_a_tuned_vocal_part(tmp_path, monkeypatch, stems_scratch):
    """A Vocals part with Tune in a snapshot: the Live set's clip is the tuned render ("tuned" in its name)."""
    import soundfile as sf
    stems, part, (A, B, C) = _mash_env(stems_scratch, tmp_path, monkeypatch)
    y = _sung(24, 110, 440 * 2 ** (-0.3 / 12))
    sf.write(str(stems.DIR / "t2" / "vocals.flac"), np.stack([y, y]).T, SR, format="FLAC", subtype="PCM_16")
    V = dict(A, order=["vocals"], slots=dict(vocals=part("vocals", 2, tune=dict(amt=1, spd=0))))
    r = stems.export("Unit tune", 110, "D", [V], reveal=False, effects="dry")
    ls = _live_set(tmp_path / "ableton" / "Mashups" / "Unit tune" / r["als"])
    (clip,) = list(ls.iter("AudioClip"))
    assert " tuned" in clip.find("SampleRef/FileRef/Path").get("Value")


def test_mashup_exports_go_to_the_folder_you_set(tmp_path, monkeypatch, stems_scratch):
    """The mashups folder is a setting of its own (config key "mashups"): export_root(folder) writes it to the config
    file and exports go there at once, each in a folder of its own."""
    from digitalcrate import app
    stems, part, (A, B, C) = _mash_env(stems_scratch, tmp_path, monkeypatch)
    cfg = tmp_path / "cfg.toml"
    cfg.write_text('music = "/x"\nmashups = "/old"\n')
    monkeypatch.setattr(stems.C, "CONFIG_FILE", cfg)
    monkeypatch.setattr(stems.C, "MASHUPS_DIR", tmp_path / "ableton" / "Mashups")
    new = tmp_path / "drive" / "My mashups"
    assert stems.export_root(str(new)) == new and stems.export_root() == new
    assert cfg.read_text() == f'music = "/x"\nmashups = "{new}"\n'
    r = stems.export("Unit mash", 100, "C", [A], reveal=False)
    assert r["dest"] == str(new / "Unit mash") and (new / "Unit mash" / r["als"]).exists()
    assert stems.export_default("Unit mash") == new / "Unit mash" / "Unit mash.als"
    assert not (tmp_path / "ableton" / "Mashups").exists()


def test_a_drum_rack_slot_renders_and_exports(tmp_path, monkeypatch, stems_scratch):
    """A drum rack slot (pads of library drum hits with steps): its loop has each pad's hits where its steps are, at
    the pad's level and each hit's own strength, muted pads left out, as long as the cycle (times "every"); the Live
    export's audio form (racks="audio") writes it as an audio track of its own; and the functions that read the
    mixer's state pass over it."""
    import soundfile as sf
    stems, part, (A, B, C) = _mash_env(stems_scratch, tmp_path, monkeypatch)
    lib = tmp_path / "lib"
    (lib / "Percussion").mkdir(parents=True)
    monkeypatch.setattr(stems.C, "LIB_ROOT", lib)
    n = int(0.05 * SR)
    for name, hz in (("kick", 80), ("hat", 6000), ("muted", 1000)):
        t = np.arange(n) / SR
        y = (0.5 * np.sin(2 * np.pi * hz * t) * np.linspace(1, 0, n)).astype(np.float32)
        sf.write(lib / "Percussion" / f"{name}.wav", np.stack([y, y]).T, SR, subtype="FLOAT")
    rack = dict(stem="rack", n=1, every=1, db=-2, artist="Kit", title="Song", pads=[
        dict(sample="Percussion/kick.wav", kind="kick", steps=[0, 8], vel={"8": 0.5}, db=0),
        dict(sample="Percussion/hat.wav", kind="hat", steps=[4], db=-6),
        dict(sample="Percussion/muted.wav", kind="perc", steps=[2], mute=True),
        dict(sample="../outside.wav", kind="perc", steps=[1])])                # (not a library file: left out)
    out = tmp_path / "rack.wav"
    assert stems.rack_loop(rack, 120, out) == 4
    y, sr = sf.read(str(out), dtype="float32")
    step = 60 / 120 / 4 * SR
    assert sr == SR and len(y) == int(round(4 * 60 / 120 * SR))
    peak = lambda k: float(np.abs(y[int(k * step):int(k * step) + n, 0]).max())
    raw = lambda name: float(np.abs(sf.read(str(lib / "Percussion" / f"{name}.wav"), dtype="float32")[0]).max())
    assert abs(peak(0) - raw("kick")) < 0.01 and abs(peak(8) - 0.5 * raw("kick")) < 0.01   # the second kick at half strength
    assert abs(peak(4) - raw("hat") * 10 ** (-6 / 20)) < 0.01                  # the hat at its pad's level
    assert peak(2) < 1e-4 and peak(1) < 1e-4 and peak(12) < 1e-4               # the muted pad, the stray path, silence
    assert stems.rack_loop(dict(rack, every=2, n=2), 120, out) == 16
    y2, _ = sf.read(str(out), dtype="float32")
    assert len(y2) == 4 * len(y) and float(np.abs(y2[len(y2) // 2:]).max()) < 1e-4   # the rest: the other time round

    A["order"].append("rk1"); A["slots"]["rk1"] = rack
    state = dict(bpm=100, key="C", slots=A["slots"])
    assert "rk1" not in stems.info(state)["slots"] and "rk1" not in stems.sample_fits(state)   # nothing to fit
    r = stems.export("Unit rack", 100, "C", [A], reveal=False, effects="dry", racks="audio")
    ls = _live_set(tmp_path / "ableton" / "Mashups" / "Unit rack" / r["als"])
    names = [t.find("Name/EffectiveName").get("Value") for t in ls.find("Tracks") if t.tag == "AudioTrack"]
    assert r["tracks"] == 5 and any(nm.startswith("Drum rack") for nm in names)
    (clip,) = [c for t in ls.find("Tracks") if t.tag == "AudioTrack" and t.find("Name/EffectiveName").get("Value").startswith("Drum rack")
               for c in t.iter("AudioClip")]
    f = clip.find("SampleRef/FileRef/Path").get("Value")
    assert clip.find("Loop/LoopEnd").get("Value") == "4" and abs(sf.info(f).frames / SR - 4 * 60 / 100) < 1e-3
    assert "(drum rack)" in clip.find("Name").get("Value")
    A["slots"]["rk1"] = dict(rack, pads=[])                                     # an empty rack: no track
    assert stems.export("Unit rack", 100, "C", [A], reveal=False, effects="dry", racks="audio")["tracks"] == 4


def _skip_env(tmp_path, monkeypatch, stems_scratch):
    """Two 1-bar stereo drum loops (a 100 Hz and a 1 kHz tone) standing in for the drums renders -> (stems, skip part, wavs)"""
    import soundfile as sf
    stems = stems_scratch
    bpm = 120
    N = int(round(4 * 60 / bpm * SR))
    t = np.arange(N) / SR
    made = []
    wavs = {}
    for track, hz in ((1, 100), (2, 1000)):
        y = (0.5 * np.sin(2 * np.pi * hz * t)).astype(np.float32)
        f = tmp_path / f"loop{track}.wav"
        sf.write(str(f), np.stack([y, y * 0.5]).T, SR, subtype="FLOAT")
        wavs[track] = np.stack([y, y * 0.5])
    def fake(track, stem, bar0, n, bpm_, semis=0, k=1, **kw):
        made.append((track, stem, kw.get("with_tops")))
        if track not in wavs:
            raise FileNotFoundError(track)
        return tmp_path / f"loop{track}.wav"
    from digitalcrate.mix import loops as L
    monkeypatch.setattr(L, "render", fake)
    monkeypatch.setattr(stems.C, "CACHE", tmp_path / "cache", raising=False)
    monkeypatch.setattr(L.core, "CACHE", tmp_path / "cache")
    part = dict(stem="skip", loops=[dict(track=1, bar0=4, n=1, k=1), dict(track=2, bar0=8, n=1, k=1)],
                seq=[0] * 16, res=16, n=1, artist="A", title="T")
    return stems, part, wavs, made, bpm


def test_a_drum_skipper_plays_its_loops_by_step(tmp_path, monkeypatch, stems_scratch):
    """The skipper's cycle: each step plays its loop's own samples at that place; neighbouring steps on one loop are that
    loop exactly; at a hop the leaving loop fades out over the 4 ms before the line and the entering one fades in from it
    (1 ms on drums), so nothing of the leaving loop sounds after the line; a rest or an index with no loop is silence;
    and its render is cached."""
    import soundfile as sf
    stems, part, wavs, made, bpm = _skip_env(tmp_path, monkeypatch, stems_scratch)
    lv = {k: v * stems.skip_gain(v) for k, v in wavs.items()}   # (each loop level-matched with the others, as the mixer plays it)
    N = wavs[1].shape[1]
    L = N // 16
    X = int(round(0.004 * SR))
    b2 = int(round(2 * N / 16))                                      # (where step 2 starts)
    out = tmp_path / "skip.wav"
    assert stems.skip_loop(part, bpm, out) == 4
    y, sr = sf.read(str(out), dtype="float32")
    assert sr == SR and y.shape == (N, 2) and all(m == (1, "drums", False) for m in made)
    assert np.allclose(y.T, lv[1], atol=1e-6)                      # one loop all through: that loop, seams and all
    seq = [0, 0, 1, 1, -1, -1, 0, 5, -3, None, 1, 1, 1, 0, 0, 1]     # a hop, rests, indices with no loop
    stems.skip_loop(dict(part, seq=seq), bpm, out)
    y = sf.read(str(out), dtype="float32")[0].T
    at = lambda s: slice(s * L + X, (s + 1) * L - X)
    assert np.allclose(y[:, at(0)], lv[1][:, at(0)], atol=1e-6)
    assert np.allclose(y[:, 0 * L + X:2 * L - X], lv[1][:, X:2 * L - X], atol=1e-6)   # across the boundary of two steps on A
    assert np.allclose(y[:, at(2)], lv[2][:, at(2)], atol=1e-6)                      # a step on B
    for s in (4, 5, 7, 8, 9):                                                          # rests (7: no loop 5; 8: negative; 9: None)
        assert np.abs(y[:, at(s)]).max() == 0
    XI = int(round(0.001 * SR))                                                        # (drums: a 1 ms fade in)
    w = (np.arange(X) + 0.5) / X
    assert np.allclose(y[:, b2 - X:b2], lv[1][:, b2 - X:b2] * (1 - w), atol=1e-5)      # A -> B: A fades out over the 4 ms before the line
    assert np.allclose(y[:, b2:b2 + XI], lv[2][:, b2:b2 + XI] * ((np.arange(XI) + 0.5) / XI), atol=1e-5)   # B fades in from the line: nothing of A after it
    assert np.allclose(y[:, b2 + XI:b2 + 4 * X], lv[2][:, b2 + XI:b2 + 4 * X], atol=1e-5)
    b4 = int(round(4 * N / 16))
    assert np.abs(y[:, b4:b4 + 4 * X]).max() == 0 and np.allclose(y[:, b4 - X:b4], lv[2][:, b4 - X:b4] * (1 - w), atol=1e-5)   # before a rest: out by the line
    stems.skip_loop(dict(part, loops=[dict(track=9, bar0=0, n=1, k=1)] + part["loops"][1:], seq=[0, 1] + [-1] * 14), bpm, out)
    y = sf.read(str(out), dtype="float32")[0].T                                        # a loop that fails is silence
    assert np.abs(y[:, :L - X]).max() == 0 and np.abs(y[:, L + X:2 * L - X]).max() > 0.1
    assert stems.skip_loop(dict(part, n=1, seq=[]), bpm, out) == 4 and np.abs(sf.read(str(out))[0]).max() == 0

    made.clear()
    f1 = stems.skip_render(part, bpm)
    n1 = len(made)
    assert n1 == 1 and f1.name.startswith("sk-") and f1.exists()
    assert stems.skip_render(dict(part, artist="other", db=-3), bpm) == f1 and len(made) == n1   # cached; mix fields don't count
    assert stems.skip_render(dict(part, seq=[1] * 16), bpm) != f1

def test_a_step_slicer_layer_plays_its_chops_in_its_order(tmp_path, monkeypatch, stems_scratch):
    """A layer's order (loops[i].order, the loop's own step that plays at each step): the loop is re-cut with the same
    4 ms seams, so a step plays its chop's samples and steps on chops that neighbour in the song's order are the loop
    itself; the loop's own order, or a malformed one, is no order; the render's cache key and the strip's signature carry it."""
    import soundfile as sf
    from digitalcrate.mix import loops as L_, strip as ST
    stems, part, wavs, made, bpm = _skip_env(tmp_path, monkeypatch, stems_scratch)
    N = wavs[1].shape[1]
    X = int(round(0.004 * SR))
    t = np.arange(N) / SR
    amp = np.repeat(np.arange(1, 17) / 20, int(np.ceil(N / 16)))[:N]        # chop s at amplitude (s + 1) / 20: the chops tell apart
    y3 = (amp * np.sin(2 * np.pi * 1000 * t)).astype(np.float32)
    sf.write(str(tmp_path / "loop3.wav"), np.stack([y3, y3 * 0.5]).T, SR, subtype="FLOAT")
    wavs[3] = np.stack([y3, y3 * 0.5])
    lv = wavs[3] * stems.skip_gain(wavs[3])
    a = lambda s: int(round(s * N / 16))
    assert L_._skip_order(list(range(16)), 16) is None and L_._skip_order([1, 0] + list(range(2, 16)), 8) is None
    assert L_._skip_order([0] * 16, 16) == [0] * 16 and L_._skip_order([-1] * 16, 16) == [-1] * 16   # repeats and holes are orders
    assert L_._skip_order([16] + [0] * 15, 16) is None and L_._skip_order([-2] + [0] * 15, 16) is None
    assert L_._skip_order("abc", 16) is None and L_._skip_order(None, 16) is None
    assert L_._skip_order([1.0, 0] + list(range(2, 16)), 16) == [1, 0] + list(range(2, 16))
    assert L_._skip_runs([0] * 16, [dict(order=[-1, 1] + list(range(2, 16)))], 16) == [(1, 15, 0, 1)]   # a hole is no run
    assert L_._skip_runs([0] * 16, [dict(order=[2, 2] + list(range(2, 16)))], 16) == [(0, 1, 0, 2), (1, 1, 0, 2), (2, 14, 0, 2)]   # a repeat: a run of its own each time
    rot = list(range(3, 16)) + [0, 1, 2]
    assert L_._skip_runs([0] * 16, [dict(order=[1, 0] + list(range(2, 16)))], 16) == [(0, 1, 0, 1), (1, 1, 0, 0), (2, 14, 0, 2)]
    assert L_._skip_runs([0] * 16, [dict(order=rot)], 16) == [(0, 16, 0, 3)]               # a rotation: one run, the loop turned
    assert L_._skip_runs([0, 0, 1, -1, 0, 0], [dict(), dict()], 6) == [(4, 4, 0, 4), (2, 1, 1, 2)]   # a run over the end joins the start
    swap = [1, 0] + list(range(2, 16))
    one = dict(part, loops=[dict(track=3, bar0=0, n=1, k=1, order=swap)], seq=[0] * 16)
    assert L_._skip_shape(one)[2] == [dict(track=3, bar0=0, n=1, k=1, semis=None, order=swap)]
    assert "order" not in L_._skip_shape(dict(one, loops=[dict(one["loops"][0], order=list(range(16)))]))[2][0]
    out = tmp_path / "sk.wav"
    stems.skip_loop(one, bpm, out)
    y = sf.read(str(out), dtype="float32")[0].T
    M = 4000
    assert np.allclose(y[:, a(0) + X:a(0) + X + M], lv[:, a(1) + X:a(1) + X + M], atol=1e-6)     # step 0 plays chop 1
    assert np.allclose(y[:, a(1) + X:a(1) + X + M], lv[:, a(0) + X:a(0) + X + M], atol=1e-6)     # step 1 plays chop 0
    assert np.allclose(y[:, a(2) + X:N - X], lv[:, a(2) + X:N - X], atol=1e-6)                   # steps 2..15: the loop itself, seams and all
    XI = int(round(0.001 * SR))
    n0 = a(1) - a(0)                                                                   # (step 0's length: its chop's samples run that long from the chop's start)
    assert np.allclose(y[:, a(1) - X:a(1)], lv[:, a(1) + n0 - X:a(1) + n0] * (1 - (np.arange(X) + 0.5) / X), atol=1e-6)   # chop 1 fades out over the 4 ms before the line: none of chop 2 after it
    assert np.allclose(y[:, a(1):a(1) + XI], lv[:, a(0):a(0) + XI] * ((np.arange(XI) + 0.5) / XI), atol=1e-6)  # chop 0 fades in from the line
    stems.skip_loop(dict(one, loops=[dict(one["loops"][0], order=rot)]), bpm, out)
    assert np.allclose(sf.read(str(out), dtype="float32")[0].T, np.roll(lv, a(13), axis=1), atol=1e-6)   # a rotation: the loop turned, no seam
    dup = [2, 2, 2, -1] + list(range(4, 16))                                          # chop 2 three times, nothing at step 3
    stems.skip_loop(dict(one, loops=[dict(one["loops"][0], order=dup)]), bpm, out)
    y = sf.read(str(out), dtype="float32")[0].T
    for s in (0, 1, 2):
        assert np.allclose(y[:, a(s) + X:a(s) + X + M], lv[:, a(2) + X:a(2) + X + M], atol=1e-6)
    assert np.abs(y[:, a(3):a(4)]).max() == 0 and np.allclose(y[:, a(4) + X:N - X], lv[:, a(4) + X:N - X], atol=1e-6)
    rev = list(range(15, -1, -1))
    stems.skip_loop(dict(one, loops=[dict(one["loops"][0], order=rev)]), bpm, out)
    y = sf.read(str(out), dtype="float32")[0].T
    for s in (0, 5, 15):
        assert np.allclose(y[:, a(s) + X:a(s) + X + M], lv[:, a(15 - s) + X:a(15 - s) + X + M], atol=1e-6)
    stems.skip_loop(dict(one, loops=[dict(one["loops"][0], order=list(range(16)))]), bpm, out)   # the loop's own order: the loop
    assert np.allclose(sf.read(str(out), dtype="float32")[0].T, lv, atol=1e-6)
    plain = dict(one, loops=[dict(track=3, bar0=0, n=1, k=1)])
    assert stems.skip_render(plain, bpm) != stems.skip_render(one, bpm)                           # cached apart
    assert stems.skip_render(plain, bpm) == stems.skip_render(dict(one, loops=[dict(one["loops"][0], order=list(range(16)))]), bpm)
    assert ST._skip_sig(plain) != ST._skip_sig(one) and ST._skip_sig(one) == ST._skip_sig(dict(one, loops=[dict(one["loops"][0])]))



def test_a_drum_skipper_in_the_strip_and_layers(tmp_path):
    from digitalcrate import layers
    from digitalcrate.mix import strip
    sk = lambda **kw: dict(dict(stem="skip", loops=[dict(track=1, bar0=4, n=1, k=1), dict(track=2, bar0=8, n=1, k=1)],
                                seq=[0, 1, -1, 0], res=8, n=1, db=-2), **kw)
    rests = sk(seq=[-1, -1, -1, -1])
    assert strip.audible(sk()) and not strip.audible(rests) and not strip.audible(sk(mute=True)) and not strip.audible(sk(seq=[7, None]))
    assert strip.same_audio(sk(), sk(db=-9, artist="x")) and not strip.same_audio(sk(), sk(seq=[1, 0, -1, 0]))
    assert not strip.same_audio(sk(), rests) and not strip.same_audio(rests, rests)           # (silent is not "the same audio")
    assert not strip.same_audio(sk(), dict(stem="drums", track=1, bar0=4, n=1))
    assert strip.part_sig(sk()) == strip.part_sig(sk(artist="y")) != strip.part_sig(sk(seq=[1, 0, -1, 0])) != strip.part_sig(sk(db=-9))
    assert strip.part_sig(sk()) != strip.part_sig(rests)
    assert layers.kind_of("skip") == "skip" and "skip" in layers.ROLES
    k = layers.layer_key("skip", sk())
    assert k.startswith("skip:skip:") and k == layers.layer_key("skip", sk(db=-9, mute=True)) != layers.layer_key("skip", sk(seq=[0]))
    with pytest.raises(ValueError):
        layers.save("skip", dict(stem="skip", loops=[], seq=[]), con=None)


def test_a_drum_skipper_exports_as_audio(tmp_path, monkeypatch, stems_scratch):
    """A skipper slot is always an audio track, whatever racks says, labelled (step slicer); one with nothing playing has none."""
    import soundfile as sf
    stems, part, (A, B, C) = _mash_env(stems_scratch, tmp_path, monkeypatch)
    N = int(round(4 * 60 / 100 * SR))
    y = (0.3 * np.sin(2 * np.pi * 200 * np.arange(N) / SR)).astype(np.float32)
    f = tmp_path / "loop.wav"
    sf.write(str(f), np.stack([y, y]).T, SR, subtype="FLOAT")
    from digitalcrate.mix import loops as L
    monkeypatch.setattr(L, "render", lambda *a, **kw: f)
    sk = dict(stem="skip", loops=[dict(track=1, bar0=4, n=1, k=1), dict(track=1, bar0=8, n=1, k=1)], seq=[0, 1, 0, 1] * 4,
              res=16, n=1, artist="Kit", title="Song", db=-2)
    A["order"].append("sk1"); A["slots"]["sk1"] = sk
    for racks in ("midi", "audio"):
        r = stems.export("Unit skip", 100, "C", [A], reveal=False, effects="dry", racks=racks)
        ls = _live_set(tmp_path / "ableton" / "Mashups" / "Unit skip" / r["als"])
        trk = [t for t in ls.find("Tracks") if t.tag == "AudioTrack" and t.find("Name/EffectiveName").get("Value").startswith("Step Slicer")]
        assert r["tracks"] == 5 and len(trk) == 1
        (clip,) = list(trk[0].iter("AudioClip"))
        assert "(step slicer)" in clip.find("Name").get("Value") and clip.find("Loop/LoopEnd").get("Value") == "4"
        assert abs(sf.info(clip.find("SampleRef/FileRef/Path").get("Value")).frames / SR - 4 * 60 / 100) < 1e-3
    A["slots"]["sk1"] = dict(sk, seq=[-1] * 16)
    assert stems.export("Unit skip", 100, "C", [A], reveal=False, effects="dry")["tracks"] == 4


def _rack_lib(tmp_path, monkeypatch, stems):
    """Drum hits in a scratch library for the rack export tests: kick, hat, snare, and a take with 20 ms of silence
    before its hit."""
    import soundfile as sf
    lib = tmp_path / "lib"
    (lib / "Percussion").mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(stems.C, "LIB_ROOT", lib)
    n = int(0.1 * SR)
    t = np.arange(n) / SR
    for name, hz in (("kick", 70), ("hat", 7000), ("snare", 300)):
        y = (0.5 * np.sin(2 * np.pi * hz * t) * np.linspace(1, 0, n)).astype(np.float32)
        sf.write(lib / "Percussion" / f"{name}.wav", np.stack([y, y]).T, SR, subtype="FLOAT")
    y = np.zeros(n + int(0.02 * SR), np.float32)
    y[int(0.02 * SR):] = 0.4 * np.sin(2 * np.pi * 6000 * t) * np.linspace(1, 0, n)
    sf.write(lib / "Percussion" / "hat take.wav", np.stack([y, y]).T, SR, subtype="FLOAT")
    return lib


def _rack_slot(**kw):
    """A rack with swing, humanize, a flam, softer hits, trims, tune, decay, a choke group, a take (three hits, two
    takes: the pattern twice round before they line up), a pad muted throughout and a stray path."""
    return dict(dict(stem="rack", n=1, every=1, db=-2, artist="Kit", title="Song", swing=0.25, human=0.5, seed=3,
                     dly=0.3, dt="1/8", rev=0.2, eq=[2, 0, -1], pads=[
        dict(sample="Percussion/kick.wav", kind="kick", label="Boom", steps=[0, 8], vel={"8": 0.5}, flam=[8], db=-3,
             start=0.01, end=0.06, tune=2, choke=1),
        dict(sample="Percussion/hat.wav", kind="hat", steps=[2, 7, 10], takes=["Percussion/hat take.wav"], db=0, decay=0.03,
             choke=1),
        dict(sample="Percussion/snare.wav", kind="snare", steps=[4, 12], mute=True, db=-1),
        dict(sample="../outside.wav", kind="perc", steps=[1])]), **kw)


def _rack_track(ls):
    (t,) = [t for t in ls.find("Tracks") if t.tag == "MidiTrack"]
    return t


def _ids_ok(path):
    import collections, gzip, xml.etree.ElementTree as ET
    root = ET.parse(gzip.open(path)).getroot()
    ids = collections.Counter(int(e.get("Id")) for e in root.iter() if "Id" in e.attrib and als_pointee(e.tag))
    return not [k for k, v in ids.items() if v > 1] and max(ids) < int(root.find("LiveSet/NextPointeeId").get("Value"))


def test_a_drum_rack_exports_as_a_drum_rack_with_midi(tmp_path, monkeypatch, stems_scratch):
    """By default a rack slot is a MIDI track in the Live set: a Drum Rack (from Live's own files) with a pad per rack
    pad and per take, named after the pad, playing its sample copied into the parts (trim, tune, decay, level, choke
    group, and a pad muted throughout as a muted pad), then a Utility with the make-up an audio track puts in its clips'
    gain, then the EQ, Delay and Hybrid Reverb as any track has them. Each scene and each section has a MIDI clip of the
    pattern: every hit of rack_hits at its exact time with its velocity, flams and takes on their own notes, looping
    over cycle x every x rack_passes. Ids stay unique and below NextPointeeId."""
    import xml.etree.ElementTree as ET
    import soundfile as sf
    from digitalcrate import als
    stems, part, (A, B, C) = _mash_env(stems_scratch, tmp_path, monkeypatch)
    lib = _rack_lib(tmp_path, monkeypatch, stems)
    rack = _rack_slot()
    A["order"].append("rk1"); A["slots"]["rk1"] = rack
    B["order"].append("rk1"); B["slots"]["rk1"] = dict(rack)
    bpm = 100
    r = stems.export("Unit rack midi", bpm, "C", [A, B, C], reveal=False, layout="both")
    dest = tmp_path / "ableton" / "Mashups" / "Unit rack midi"
    assert r["racks"] == dict(form="midi", tracks=1, pads=4, notes=r["racks"]["notes"]) and r["tracks"] == 5
    ls = _live_set(dest / r["als"])
    assert _ids_ok(dest / r["als"])
    t = _rack_track(ls)
    assert t.find("Name/EffectiveName").get("Value").startswith("Drum rack")
    assert [d.tag for d in t.find("DeviceChain/DeviceChain/Devices")] == ["DrumGroupDevice", "StereoGain", "Eq8", "AudioEffectGroupDevice"]
    # the pads
    rk = t.find("DeviceChain/DeviceChain/Devices/DrumGroupDevice")
    br = list(rk.find("Branches"))
    assert [b.find("Name/EffectiveName").get("Value") for b in br] == ["Boom", "hat", "hat take 2", "snare"]
    assert [128 - int(b.find("BranchInfo/ReceivingNote").get("Value")) for b in br] == [36, 37, 38, 39]
    assert [b.find("BranchInfo/ChokeGroup").get("Value") for b in br] == ["1", "1", "1", "0"]
    assert [b.find("MixerDevice/Speaker/Manual").get("Value") for b in br] == ["true", "true", "true", "false"]   # the muted pad
    assert [round(float(b.find("MixerDevice/Volume/Manual").get("Value")), 4) for b in br] == [round(10 ** (-3 / 20), 4), 1, 1, round(10 ** (-1 / 20), 4)]
    cells = [b.find("DeviceChain/MidiToAudioDeviceChain/Devices/DrumCell") for b in br]
    refs = [c.find("UserSample/Value/SampleRef/FileRef") for c in cells]
    files = [dest / f.find("RelativePath").get("Value") for f in refs]
    assert all(f.exists() and f.parent == dest / "Parts" for f in files) and all(f.find("RelativePathType").get("Value") == "1" for f in refs)
    assert [f.read_bytes() for f in files] == [(lib / "Percussion" / n).read_bytes() for n in ("kick.wav", "hat.wav", "hat take.wav", "snare.wav")]
    par = lambda c, k: float(c.find(f"{k}/Manual").get("Value"))
    dur = 0.1
    assert par(cells[0], "Voice_Transpose") == 2 and abs(par(cells[0], "Voice_PlaybackStart") - 0.01 / dur) < 1e-5
    assert abs(par(cells[0], "Voice_PlaybackLength") - 0.05 / dur) < 1e-5 and abs(par(cells[0], "Voice_Envelope_Hold") - (0.05 / 2 ** (2 / 12) - 0.004)) < 1e-5
    assert abs(par(cells[1], "Voice_Envelope_Decay") - 0.03 * 2.1) < 1e-6 and abs(par(cells[1], "Voice_Envelope_Hold") - 0.005) < 1e-6   # (Live's falls 2.1x as fast)
    assert abs(par(cells[0], "Voice_Envelope_Decay") - 0.004 * 2.1) < 1e-6                                # (the 4 ms fade at a set end too)
    assert abs(par(cells[2], "Voice_PlaybackStart") - stems.hit_start(sf.read(str(files[2]), always_2d=True)[0].T, SR) / 0.12) < 1e-5   # a take from its hit
    assert all(par(c, "Voice_VelocityToVolume") == 1 and c.find("Effect_On/Manual").get("Value") == "false" for c in cells)
    assert all(abs(par(c, "Volume") + als.DRUM_SAMPLER_DB) < 1e-6 for c in cells)          # (Live's Drum Sampler plays 22.33 dB up)
    # the make-up, on the Utility: the delay's and the reverb's, as the audio tracks' clips have it
    from digitalcrate import mixfx
    lv = als.ir_level(mixfx.reverb_filtered(stems.reverb_ir("plate"), 44100))   # (the default reverb's file, as Hybrid weighs it)
    makeup = (1 + 0.3) / als.reverb_wet(stems.REVERB_WET * 0.2, lv)[1]
    assert abs(float(t.find(".//StereoGain/Gain/Manual").get("Value")) - makeup) < 1e-5
    assert abs(float(t.find("DeviceChain/Mixer/Volume/Manual").get("Value")) - 10 ** (-2 / 20)) < 1e-4
    # the clips: Session (A, B; none in C) and Arrangement
    step, P = 60 / bpm / 4, stems.rack_passes(rack)
    assert P == 2
    q = dict(rack, pads=[dict(x, mute=False) for x in rack["pads"]])
    want = sorted((round((k / 4 + dt * bpm / 60) % (4 * P), 6), [36, 37, 39][j] + w, als.drum_velocity(v))
                  for k in range(16 * P) for j, dt, v, w, g in stems.rack_hits(q, k, step) if j < 3)
    assert any(g for k in range(16) for *_, g in stems.rack_hits(q, k, step))          # (a flam is in it)
    def notes(c):
        return sorted((float(n.get("Time")), int(kt.find("MidiKey").get("Value")), int(n.get("Velocity")))
                      for kt in c.iter("KeyTrack") for n in kt.iter("MidiNoteEvent"))
    slots = t.find("DeviceChain/MainSequencer/ClipSlotList")
    sess = [s.find("ClipSlot/Value/MidiClip") for s in slots]
    arr = list(t.find("DeviceChain/MainSequencer/ClipTimeable/ArrangerAutomation/Events"))
    assert sess[2] is None and len([c for c in sess if c is not None]) == 2 and len(arr) == 2
    for c in sess[:2] + arr:
        got = notes(c)
        assert len(got) == len(want) and all(abs(a[0] - b[0]) < 1e-6 and a[1:] == b[1:] for a, b in zip(got, want))
        assert c.find("Loop/LoopEnd").get("Value") == str(4 * P) and c.find("Loop/LoopOn").get("Value") == "true"
        assert int(c.find("Notes/NoteIdGenerator/NextId").get("Value")) == len(got) + 1
        assert sorted(int(n.get("NoteId")) for n in c.iter("MidiNoteEvent")) == list(range(1, len(got) + 1))
        assert not len(c.find("Envelopes/Envelopes"))                                        # the same level throughout
    for c in sess[:2] + arr:                                     # every note ends before the next on its key
        ev = sorted((float(n.get("Time")), int(kt.find("MidiKey").get("Value")), float(n.get("Duration")))
                    for kt in c.iter("KeyTrack") for n in kt.iter("MidiNoteEvent"))
        for key in {e[1] for e in ev}:
            k_ = [e for e in ev if e[1] == key]
            assert all(a_[0] + a_[2] < b_[0] for a_, b_ in zip(k_, k_[1:])) and k_[-1][0] + k_[-1][2] < k_[0][0] + 4 * P
    assert {n[1] for n in notes(arr[0])} == {36, 37, 38, 39}                                 # takes on their own note
    hat = [n[1] for n in notes(arr[0]) if n[1] in (37, 38)]
    assert hat == [37, 38, 37, 38, 37, 38]                                                   # in turn, hit by hit
    kick = [n for n in notes(arr[0]) if n[1] == 36]
    assert len(kick) == 6                                                                    # two hits and a grace hit, twice round
    assert [(c.get("Time"), c.find("CurrentEnd").get("Value")) for c in arr] == [("0", "32"), ("32", "64")]
    # a snapshot's own level: the Utility's gain as a clip envelope, per clip
    B["slots"]["rk1"] = dict(rack, db=-8)
    B["slots"]["rk1"]["pads"] = [dict(x, mute=True) if x["kind"] == "hat" else x for x in rack["pads"]]   # the hat muted in B only
    r = stems.export("Unit rack midi", bpm, "C", [A, B, C], reveal=False, layout="session")
    t = _rack_track(_live_set(dest / r["als"]))
    target = t.find(".//StereoGain/Gain/AutomationTarget").get("Id")
    cl = [s.find("ClipSlot/Value/MidiClip") for s in t.find("DeviceChain/MainSequencer/ClipSlotList")][:2]
    lv = [[(e.get("Time"), float(e.get("Value"))) for e in c.iter("FloatEvent")] for c in cl]
    assert all(c.find("Envelopes/Envelopes/ClipEnvelope/EnvelopeTarget/PointeeId").get("Value") == target for c in cl)
    assert lv[0][0][0] == "-63072000" and abs(lv[0][0][1] - makeup) < 1e-4 and abs(lv[1][0][1] - makeup * 10 ** (-6 / 20)) < 1e-4
    assert {n[1] for n in notes(cl[0])} == {36, 37, 38, 39} and {n[1] for n in notes(cl[1])} == {36, 39}   # hat muted in B: left out there
    assert [b.find("MixerDevice/Speaker/Manual").get("Value") for b in t.iter("DrumBranch")] == ["true", "true", "true", "false"]


def test_a_drum_rack_export_audio_form_and_fallbacks(tmp_path, monkeypatch, stems_scratch):
    """racks="audio" writes the rack exactly as before (its pattern as a rendered loop on an audio track); a mashup
    without racks is written the same either way; with effects rendered, or a Live without what the MIDI form needs,
    racks are audio and the result says why; dry, the MIDI rack has no devices after it."""
    import gzip
    from digitalcrate import als
    stems, part, (A, B, C) = _mash_env(stems_scratch, tmp_path, monkeypatch)
    _rack_lib(tmp_path, monkeypatch, stems)
    dest = tmp_path / "ableton" / "Mashups" / "Unit forms"
    sets = [gzip.open(dest / stems.export("Unit forms", 100, "C", [A, B, C], reveal=False, layout="both", racks=f)["als"]).read()
            for f in ("midi", "audio")]
    assert sets[0] == sets[1]                                                                # no rack: the same set
    A["order"].append("rk1"); A["slots"]["rk1"] = _rack_slot()
    r = stems.export("Unit forms", 100, "C", [A], reveal=False, racks="audio")
    assert r["racks"] == dict(form="audio", tracks=1)
    ls = _live_set(dest / r["als"])
    assert not [t for t in ls.find("Tracks") if t.tag == "MidiTrack"]
    (clip,) = [c for t in ls.find("Tracks") if t.tag == "AudioTrack" and t.find("Name/EffectiveName").get("Value").startswith("Drum rack")
               for c in t.iter("AudioClip")]
    f = dest / clip.find("SampleRef/FileRef/RelativePath").get("Value")
    out = tmp_path / "loop.wav"
    stems.rack_loop(_rack_slot(), 100, out)
    assert f.read_bytes() == out.read_bytes() and clip.find("Loop/LoopEnd").get("Value") == "8"
    r = stems.export("Unit forms", 100, "C", [A], reveal=False, effects="rendered")
    assert r["racks"]["form"] == "audio" and "rendered" in r["racks"]["note"]
    monkeypatch.setattr(als, "drums_ok", lambda: (_ for _ in ()).throw(FileNotFoundError("no factory Drum Rack")))
    r = stems.export("Unit forms", 100, "C", [A], reveal=False)
    assert r["racks"] == dict(form="audio", tracks=1, note="as audio: no factory Drum Rack")
    monkeypatch.undo()
    stems, part, _ = _mash_env(stems_scratch, tmp_path, monkeypatch)
    _rack_lib(tmp_path, monkeypatch, stems)
    r = stems.export("Unit forms", 100, "C", [A], reveal=False, effects="dry")
    t = _rack_track(_live_set(dest / r["als"]))
    assert [d.tag for d in t.find("DeviceChain/DeviceChain/Devices")] == ["DrumGroupDevice"] and r["racks"]["form"] == "midi"
    with pytest.raises(ValueError):
        stems.export("Unit forms", 100, "C", [A], reveal=False, racks="loop")


def test_a_drum_rack_exports_with_an_editable_groove(tmp_path, monkeypatch, stems_scratch):
    """racks="groove": the notes on the grid (a flam's grace hit still 20 ms before its hit, the velocities as the
    baked form's), the swing and humanize as a groove in the set's Groove Pool, one per distinct setting, named after
    the swing: its reference bar has every other 16th where the mixer's swing puts it, base 1/16, Timing 100%, Random
    from the humanize, Velocity and Quantize 0; every clip of a rack points at its groove; a rack with no swing and no
    humanize gets none; the global groove amount at 100%. The baked form keeps the timing in the notes and no groove."""
    from digitalcrate import als
    stems, part, (A, B, C) = _mash_env(stems_scratch, tmp_path, monkeypatch)
    _rack_lib(tmp_path, monkeypatch, stems)
    rack = _rack_slot()
    A["order"] += ["rk1", "rk2", "rk3"]
    A["slots"].update(rk1=rack, rk2=_rack_slot(swing=0.1, human=0, seed=5), rk3=_rack_slot(swing=0, human=0))
    B["order"].append("rk1"); B["slots"]["rk1"] = dict(rack)
    bpm = 100
    r = stems.export("Unit rack groove", bpm, "C", [A, B, C], reveal=False, layout="both", racks="groove")
    dest = tmp_path / "ableton" / "Mashups" / "Unit rack groove"
    assert r["racks"]["form"] == "groove" and r["racks"]["tracks"] == 3 and r["racks"]["grooves"] == 2
    assert _ids_ok(dest / r["als"])
    ls = _live_set(dest / r["als"])
    own = als.groove_template()[0].get("Id")                     # (Live's empty set's own groove stays in the pool)
    pool = {g.get("Id"): g for g in ls.find("GroovePool/Grooves")}
    ours = {i: g for i, g in pool.items() if i != own}
    assert sorted(g.find("Name").get("Value") for g in ours.values()) == ["DigitalCrate swing 10%", "DigitalCrate swing 25% humanize 50%"]
    assert all(float(e.find("Manual").get("Value")) == 100 for e in ls.iter("GlobalGrooveAmount"))
    by_name = {g.find("Name").get("Value"): (i, g) for i, g in ours.items()}
    for name, swing, human in (("DigitalCrate swing 25% humanize 50%", 0.25, 0.5), ("DigitalCrate swing 10%", 0.1, 0)):
        i, g = by_name[name]
        v = lambda k: float(g.find(k).get("Value"))
        assert v("Grid") == 3 and v("TimingAmount") == 100 and v("QuantizationAmount") == 0 and v("VelocityAmount") == 0
        assert v("RandomAmount") == als.groove_random(human, bpm) and (v("RandomAmount") > 0) == bool(human)
        assert v("RandomAmount") == (9.8 if human else 0)                        # (humanize 0.5 at 100 BPM: Random 9.8%)
        ref = sorted(float(n.get("Time")) for n in g.iter("MidiNoteEvent"))
        assert len(ref) == 16 and all(abs(t - (k / 4 + (swing / 4 if k % 2 else 0))) < 1e-6 for k, t in enumerate(ref))
        assert g.find("Clip/Value/MidiClip/Loop/LoopEnd").get("Value") == "4"
        assert g.find("Clip/Value/MidiClip/Name").get("Value") == name and not len(g.find("SourceContext"))
    mt = [t for t in ls.find("Tracks") if t.tag == "MidiTrack"]
    assert len(mt) == 3
    clips = lambda t: [c for c in t.iter("MidiClip")]
    gid = lambda c: c.find("GrooveSettings/GrooveId").get("Value")
    grooves_of = {tuple(sorted({gid(c) for c in clips(t)})) for t in mt}
    assert grooves_of == {(by_name["DigitalCrate swing 25% humanize 50%"][0],), (by_name["DigitalCrate swing 10%"][0],), ("-1",)}
    rk1 = next(t for t in mt if {gid(c) for c in clips(t)} == {by_name["DigitalCrate swing 25% humanize 50%"][0]})
    assert len(clips(rk1)) == 4                                                             # two scenes, two sections
    # the notes: on the grid (grace hits 20 ms before), the baked form's velocities
    step, P, bps = 60 / bpm / 4, stems.rack_passes(rack), bpm / 60
    q = dict(rack, pads=[dict(x, mute=False) for x in rack["pads"]])
    want = sorted((round((k / 4 - (0.02 * bps if g_ else 0)) % (4 * P), 6), [36, 37, 39][j] + w, als.drum_velocity(v))
                  for k in range(16 * P) for j, dt, v, w, g_ in stems.rack_hits(q, k, step) if j < 3)
    for c in clips(rk1):
        got = sorted((float(n.get("Time")), int(kt.find("MidiKey").get("Value")), int(n.get("Velocity")))
                     for kt in c.iter("KeyTrack") for n in kt.iter("MidiNoteEvent"))
        assert len(got) == len(want) and all(abs(a[0] - b[0]) < 1e-6 and a[1:] == b[1:] for a, b in zip(got, want))
        assert any(abs(t * 4 - round(t * 4)) > 1e-6 for t, *_ in got)                      # (the grace hits)
        assert all(abs(t * 4 - round(t * 4)) < 1e-6 or abs((t + 0.02 * bps) * 4 - round((t + 0.02 * bps) * 4)) < 1e-6 for t, *_ in got)
    # the baked form: the same racks with their timing in the notes and no groove of ours
    r = stems.export("Unit rack groove", bpm, "C", [A, B, C], reveal=False, layout="both", racks="midi")
    ls = _live_set(dest / r["als"])
    assert r["racks"]["form"] == "midi" and "grooves" not in r["racks"]
    assert [g.get("Id") for g in ls.find("GroovePool/Grooves")] == [own]
    assert all(gid(c) == "-1" for c in ls.find("Tracks").iter("MidiClip"))
    import gzip, xml.etree.ElementTree as ET
    empty = ET.parse(gzip.open(als.template())).getroot()
    assert [e.find("Manual").get("Value") for e in ls.iter("GlobalGrooveAmount")] == [e.find("Manual").get("Value") for e in empty.iter("GlobalGrooveAmount")]
    # swung past what a groove carries (Live reads a 16th pushed past half a 16th as the next): that rack baked, named
    A2 = dict(A, order=list(A["order"]), slots=dict(A["slots"], rk1=_rack_slot(swing=0.6)))
    r = stems.export("Unit rack groove", bpm, "C", [A2], reveal=False, racks="groove")
    assert r["racks"]["form"] == "groove" and r["racks"]["baked"] == ["Kit — Song"] and r["racks"]["grooves"] == 1
    assert r["racks"]["note"] == "timing in the notes for Kit — Song (swing 60%): a groove carries at most 50% swing"
    ls = _live_set(dest / r["als"])
    (t1,) = [t for t in ls.find("Tracks") if t.tag == "MidiTrack" and {gid(c) for c in clips(t)} == {"-1"}
             and any(abs(float(n.get("Time")) * 4 % 1 - 0.6) < 0.1 for n in t.iter("MidiNoteEvent"))]   # (its swing in the notes)
    assert [g.find("Name").get("Value") for g in ls.find("GroovePool/Grooves") if g.get("Id") != own] == ["DigitalCrate swing 10%"]
    # no groove to build on: the timing goes in the notes, and the result says so
    monkeypatch.setattr(als, "groove_template", lambda: (_ for _ in ()).throw(FileNotFoundError("no groove")))
    r = stems.export("Unit rack groove", bpm, "C", [A], reveal=False, racks="groove")
    assert r["racks"]["form"] == "midi" and r["racks"]["note"] == "timing in the notes: no groove"


def test_rack_check_set(tmp_path, monkeypatch):
    """livecal.write_rack: Calibration 3 answers the baked form's and the groove form's questions in one bounce. A
    click pad at swing 0, 30 and 60% as baked MIDI, groove MIDI and rendered audio, the groove at Timing 50% too; the
    groove's Random at three settings beside the mixer's humanize at the amounts they are taken to match, 64 hits each;
    the small rack (4 pads, swing, a flam, a take, a Delay) as baked MIDI, groove MIDI and audio. Every test in its own
    stretch on a bar, a locator at each, the grooves in the pool, all listed in the manifest; under 6 minutes."""
    import json
    import soundfile as sf
    from digitalcrate import als, livecal, stems
    try:
        als.template(); als.drums_ok(); als.groove_template()
    except (FileNotFoundError, KeyError):
        pytest.skip("needs Ableton Live installed")
    monkeypatch.setattr(livecal.C, "ABLETON_SAMPLES", tmp_path / "ableton")
    assert livecal.default_dest3() == tmp_path / "ableton" / "Mashups" / "_Calibration3"
    f = livecal.write_rack()
    assert f.parent == livecal.default_dest3() and _ids_ok(f)
    ls = _live_set(f)
    man = json.loads((f.parent / "manifest rack.json").read_text())
    assert man["version"] == 4 and man["seconds"] < 360
    tr = {t.find("Name/EffectiveName").get("Value"): t for t in ls.find("Tracks") if t.tag in ("MidiTrack", "AudioTrack")}
    assert list(tr) == ["Click baked", "Click groove", "Click audio", "Rack baked", "Rack groove", "Rack audio"]
    assert [tr[k].tag for k in tr] == ["MidiTrack", "MidiTrack", "AudioTrack"] * 2
    assert [d.tag for d in tr["Rack baked"].find("DeviceChain/DeviceChain/Devices")] == ["DrumGroupDevice", "StereoGain", "Delay"]
    assert [d.tag for d in tr["Rack audio"].find("DeviceChain/DeviceChain/Devices")] == ["Delay"]
    assert [d.tag for d in tr["Click groove"].find("DeviceChain/DeviceChain/Devices")] == ["DrumGroupDevice"]
    tests = {t["name"]: t for t in man["tests"]}
    kinds = [(t["kind"], t["form"]) for t in man["tests"]]
    assert kinds.count(("timing", "baked")) == 3 and kinds.count(("timing", "audio")) == 3 and kinds.count(("timing", "groove")) == 5
    assert kinds.count(("random", "groove")) == 3 and kinds.count(("random", "audio")) == 3
    assert [t["form"] for t in man["tests"] if t["kind"] == "rack"] == ["baked", "groove", "audio"]
    assert all(len(t["hits"]) >= 64 for t in man["tests"] if t["kind"] == "random")
    assert [t["groove"]["random"] for t in man["tests"] if t["kind"] == "random" and t["form"] == "groove"] == [als.groove_random(h, livecal.BPM) for h in livecal.HUMANS]
    # every stretch on a bar, apart, in time order, with its locator; the clips where the manifest says
    spans = [(t["start"], t["end"]) for t in man["tests"]]
    assert all(a % 4 == 0 for a, _ in spans) and all(b0 < a1 for (_, b0), (a1, _) in zip(spans, spans[1:]))
    assert [(float(l.find("Time").get("Value")), l.find("Name").get("Value")) for l in ls.iter("Locator")] == [(t["start"], t["name"]) for t in man["tests"]]
    for t in man["tests"]:
        c = [c for c in tr[t["track"]].iter("MidiClip" if t["form"] != "audio" else "AudioClip") if float(c.get("Time")) == t["start"]]
        assert len(c) == 1 and float(c[0].find("CurrentEnd").get("Value")) == t["end"]
    # the grooves: one per setting, Timing 50% where asked, the clips pointing at theirs; groove clips on the grid
    pool = {g.find("Name").get("Value"): g for g in ls.find("GroovePool/Grooves")}
    for t in man["tests"]:
        c = next(c for c in tr[t["track"]].iter("MidiClip" if t["form"] != "audio" else "AudioClip") if float(c.get("Time")) == t["start"])
        if t["form"] == "audio":
            continue
        g = t["groove"]
        gid = c.find("GrooveSettings/GrooveId").get("Value")
        if g is None:
            assert gid == "-1"
            continue
        el = pool[g["name"]]
        assert el.get("Id") == gid and float(el.find("TimingAmount").get("Value")) == g["timing"] and float(el.find("RandomAmount").get("Value")) == g["random"]
        if t["kind"] == "timing":
            assert all(abs(float(n.get("Time")) * 4 - round(float(n.get("Time")) * 4)) < 1e-6 for n in c.iter("MidiNoteEvent"))
    assert float(pool["DigitalCrate swing 60% timing 50%"].find("TimingAmount").get("Value")) == 50
    # analyze_rack on a bounce made here: the audio tests as rendered; the baked clicks where the mixer puts them; the
    # groove clicks 0.5 ms late at Timing 100%, half the swing at 50%; Random r spreading up to 0.3 x r ms either way;
    # the rack's baked stretch 1 dB louder than its audio, the groove one the same
    sr, bpm = man["sr"], man["bpm"]
    spb = 60 / bpm * sr
    y = np.zeros((int(man["total_beats"] * spb) + sr, 2))
    click = sf.read(str(f.parent / "Samples" / "click.wav"), dtype="float64", always_2d=True)[0]
    rng = np.random.default_rng(1)
    def put(x, at):
        at = int(round(at))
        y[at:at + len(x)] += x
    for t in man["tests"]:
        if t["form"] == "audio" or t["kind"] == "rack":
            ref = t["name"].replace(" baked", " audio").replace(" groove", " audio")    # (the rack's MIDI stretches: its audio)
            loop = sf.read(str(f.parent / "Parts" / (("Rack " if t["kind"] == "rack" else "Click ") + ref + ".wav")), dtype="float64", always_2d=True)[0]
            g = 10 ** (1 / 20) if t["name"] == "rack baked" else 1.0
            for k in range(int(round((t["end"] - t["start"]) / t["beats"]))):
                put(g * loop, (t["start"] + k * t["beats"]) * spb)
            continue
        g = t["groove"] or {}
        for at, grid, s16, _ in t["hits"]:
            if t["kind"] == "random":
                at = grid + rng.uniform(-1, 1) * 0.0003 * g["random"]
            elif g.get("timing") == 50:
                at = grid + 0.5 * (at - grid)
            elif t["form"] == "groove":
                at += 0.0005
            put(click, at * sr)
    sf.write(str(tmp_path / "bounce.wav"), y, sr, subtype="FLOAT")
    R = livecal.analyze_rack(tmp_path / "bounce.wav", f.parent / "manifest rack.json")
    T = R["tests"]
    assert set(T) == {t["name"] for t in man["tests"] if t["kind"] != "rack"}
    assert all(r["missing"] == 0 and r["clipped"] == 0 for r in T.values())
    for k in ("swing 0 baked", "swing 30 baked", "swing 60 audio", "humanize 50 audio"):
        assert abs(T[k]["offset"]["mean_ms"]) < 0.02 and T[k]["offset"]["sd_ms"] < 0.02 and T[k]["offset"]["n"] == len(tests[k]["hits"]), (k, T[k])
    assert abs(T["swing 60 groove"]["offset"]["mean_ms"] - 0.5) < 0.02 and T["swing 60 groove"]["offset"]["sd_ms"] < 0.02
    step_ms = 60 / bpm / 4 * 1000
    assert abs(T["swing 30 audio"]["odd_late_ms"] - 0.3 * step_ms) < 0.02 and T["swing 30 audio"]["mixer_late_ms"] == round(0.3 * step_ms, 3)
    for s in ("30", "60"):
        L_ = R["timing_law"][f"swing {s} groove timing 50"]
        assert abs(L_["share_at_50"] - 0.5) < 0.002 and abs(L_["share_of_mixer_at_100"] - 1) < 0.002
    rnd = R["random"]
    assert set(rnd["live_sd_ms"]) == {f"{als.groove_random(h, livecal.BPM):g}" for h in livecal.HUMANS} and set(rnd["humanize_sd_ms"]) == {"0.25", "0.5", "1"}
    assert abs(rnd["sd_ms_per_humanize"] - 12 / np.sqrt(3)) < 0.8                       # the mixer's: up to 12 ms, uniform
    assert abs(rnd["random_ms_at_100"] - 30) < 4 and abs(rnd["random_for_humanize_1"] - 40) < 7
    assert rnd["random_ms_guess"] == round(als.groove_random_ms(livecal.BPM), 1)
    rk = R["rack"]
    assert abs(rk["rack baked"]["difference_db"] - 1) < 0.01 and abs(rk["rack groove"]["difference_db"]) < 0.01
    assert all(v["lag_samples"] == 0 and v["likeness"] > 0.999 and len(v["per_16th_db"]) == 16 for v in rk.values())


def test_drum_sampler_level_velocity_and_groove_limits():
    """Calibration 4's laws: the Drum Sampler plays a sample -0.47 + vel_to_vol x 0.40 x (velocity - 70) dB louder
    than it is at Volume 0 (22.33 at Vel > Vol 100% and velocity 127), so a hit's strength v becomes the velocity
    127 + 20 log10(v) / (0.40 x vel_to_vol); Live's Random at 100% spreads up to 0.41 of a 16th either way, the
    mixer's humanize 12 ms (so its Random changes with the tempo); a groove carries up to 50% swing."""
    from digitalcrate import als
    # the law against every note Calibration 4 measured (velocity, Vel > Vol, Volume: dB)
    measured = [(127, 1, 0, 22.33), (112, 1, 0, 16.33), (96, 1, 0, 9.93), (80, 1, 0, 3.53), (64, 1, 0, -2.87), (48, 1, 0, -9.27),
                (32, 1, 0, -15.67), (16, 1, 0, -22.07), (1, 1, 0, -28.07), (127, 0.5, 0, 10.93), (96, 0.5, 0, 4.73),
                (64, 0.5, 0, -1.67), (32, 0.5, 0, -8.07), (1, 0.5, 0, -14.27), (127, 0.35, 0, 7.51), (64, 0.35, 0, -1.31),
                (1, 0.35, 0, -10.13), (127, 0, 0, -0.47), (32, 0, 0, -0.47), (127, 0, -12, -12.47), (127, 1, -12, 10.33), (64, 1, -12, -14.87)]
    assert all(abs(als.drum_sampler_db(k, v) + vol - db) < 0.011 for v, k, vol, db in measured)
    assert abs(als.DRUM_SAMPLER_DB - 22.33) < 1e-9 and als.DRUM_SAMPLER_DB == als.drum_sampler_db(1.0, 127)
    assert abs(als.drum_sampler_db(0.35) - 7.51) < 1e-9 and als.drum_sampler_db(0) == als.DRUM_FLOOR_DB == als.drum_sampler_db(1, 70)
    assert [als.drum_velocity(v) for v in (1.0, 0.6, 0.5, 0.45, 0.3, 0.05, 0.0, 1.3)] == [127, 116, 112, 110, 101, 62, 1, 127]
    assert [als.drum_velocity(v, 0.35) for v in (1.0, 0.6, 0.3, 0.05)] == [127, 95, 52, 1] and als.drum_velocity(0.5, 0) == 127
    for k in (1.0, 0.5, 0.35):   # a strength comes out at its own gain, within half a velocity step
        for v in np.linspace(10 ** (-126 * 0.4 * k / 20) * 1.01, 1, 40):
            got = als.drum_sampler_db(k, als.drum_velocity(v, k)) - als.drum_sampler_db(k, 127)
            assert abs(got - 20 * np.log10(v)) <= 0.2 * k + 1e-9
    # Random: Calibration 3 (120 BPM) +-51.3 ms at 100%, Calibration 4 (90 BPM) +-68.2: both 0.41 of a 16th
    assert abs(als.groove_random_ms(120) - 51.3) < 0.1 and abs(als.groove_random_ms(90) - 68.2) < 0.2
    assert [als.groove_random(h, 120) for h in (0, 0.25, 0.5, 1)] == [0.0, 5.9, 11.7, 23.4]
    assert [als.groove_random(h, 90) for h in (0, 0.25, 0.5, 1)] == [0.0, 4.4, 8.8, 17.6]
    assert als.groove_random(1, 30) == 5.9 and als.groove_random(1, 600) == 100.0     # (in ms the same spread at any tempo, up to 100%)
    assert als.GROOVE_SWING_MAX == 0.5
    assert als.groove_fits(0) and als.groove_fits(0.3) and als.groove_fits(0.46) and als.groove_fits(0.5) and not als.groove_fits(0.51) and not als.groove_fits(0.6)
    # the decay: Live's Decay at the page's x 2.1 (84 dB over Live's Decay against 40 over the page's)
    assert als.DRUM_DECAY_RATIO == 2.1


def test_rack_notes_end_before_the_next_on_their_key():
    """A swung note that overlapped the next 16th's note on its key silenced it in Live (Calibration 3, swing 30 and
    60% baked): every note ends 5 ms before the next on its key, round the loop too; velocities as the Drum Sampler
    plays the page's strengths."""
    from digitalcrate import als, stems
    rack = dict(n=1, every=1, swing=0.6, human=0.5, seed=2, pads=[dict(sample="x.wav", steps=list(range(16)), vel={"3": 0.5}, flam=[8])])
    notes, beats = stems.rack_notes(rack, 120, lambda j, w: 36)
    assert beats == 4 and len(notes) == 17
    for a, b in zip(notes, notes[1:] + [(notes[0][0] + beats,)]):
        assert a[0] + a[2] <= b[0] - 0.005 * 2 + 1e-9
    assert max(n[2] for n in notes) <= 0.225 and min(n[2] for n in notes) > 0
    step = 60 / 120 / 4
    assert sorted(n[3] for n in notes) == sorted(als.drum_velocity(v) for k in range(16) for _, _, v, _, _ in stems.rack_hits(rack, k, step))
    plain = stems.rack_notes(dict(rack, swing=0, human=0, pads=[dict(rack["pads"][0], steps=[0, 8], flam=[])]), 120, lambda j, w: 36)[0]
    assert [n[2] for n in plain] == [0.225, 0.225]                                          # room to spare: 0.9 of a 16th


def test_click_times_marks_missing_hits():
    """When the bounce has fewer clicks than hits, each click goes to its nearest hit (the closest first) and the hits
    left without one are missing, not given a neighbor's click: Calibration 3's baked swing lost its even 16ths."""
    from digitalcrate import livecal
    sr = 44100
    y = np.zeros(sr * 3)
    click = livecal.click_signal(sr)[0]
    peak = livecal.click_peak(click) / sr
    hits = [(0.1 + k * 0.125 + (0.0375 if k % 2 else 0), 0.1 + k * 0.125, k % 16, False) for k in range(16)]
    for k, h in enumerate(hits):
        if k % 2 or k == 0:
            a = int(round(h[0] * sr))
            y[a:a + len(click)] += click
    got = livecal.click_times(y, sr, hits, peak)
    assert all(abs(g - h[0]) < 2e-5 for k, (g, h) in enumerate(zip(got, hits)) if k % 2 or k == 0)
    assert all(g != g for k, g in enumerate(got) if k and not k % 2)
    for h in hits:
        a = int(round(h[0] * sr))
        y[a:a + len(click)] += click * (0 if abs(h[0] - hits[2][0]) > 1e-9 else 1)
    assert sum(g != g for g in livecal.click_times(y, sr, hits, peak)) == 6


def test_calibration_4_set(tmp_path, monkeypatch):
    """livecal.write_cal4: Calibration 4 asks what Calibration 3 left open, under 2 minutes at 90 BPM. The quiet tone on
    Drum Sampler pads set apart (Vel > Vol, Volume, a float file, a louder tone, a chain at -6 dB, the export's own pad
    at three strengths), the export's envelopes on a long tone, swing 60% baked and grooves at 46 and 50%, Random 40%,
    an audio clip starting on a click with Live's edge fades as written and off, the rack baked and as audio at -6 dB.
    analyze4 reads the laws back from a bounce made here."""
    import json
    import soundfile as sf
    from digitalcrate import als, livecal, stems
    try:
        als.template(); als.drums_ok(); als.groove_template()
    except (FileNotFoundError, KeyError):
        pytest.skip("needs Ableton Live installed")
    monkeypatch.setattr(livecal.C, "ABLETON_SAMPLES", tmp_path / "ableton")
    assert livecal.default_dest4() == tmp_path / "ableton" / "Mashups" / "_Calibration4"
    f = livecal.write_cal4()
    d = f.parent
    assert f.name == "Calibration 4.als" and _ids_ok(f)
    man = json.loads((d / "manifest 4.json").read_text())
    assert man["seconds"] < 120 and man["bpm"] == 90 and man["sampler_db"] == als.DRUM_SAMPLER_DB
    ls = _live_set(f)
    tr = {t.find("Name/EffectiveName").get("Value"): t for t in ls.find("Tracks") if t.tag in ("MidiTrack", "AudioTrack")}
    assert list(tr) == ["Tone audio", "Levels", "Click", "Click audio", "Rack baked", "Rack audio"]
    cells = {b.find("Name/EffectiveName").get("Value"): b.find(".//DrumCell") for b in tr["Levels"].iter("DrumBranch")}
    par = lambda c, k: float(c.find(f"{k}/Manual").get("Value"))
    assert [(k, par(c, "Volume"), par(c, "Voice_VelocityToVolume")) for k, c in cells.items()][:6] == [
        ("vel 100%", 0, 1), ("vel 50%", 0, 0.5), ("vel 35%", 0, 0.35), ("vel 0%", 0, 0), ("volume -12 vel 0%", -12, 0), ("volume -12 vel 100%", -12, 1)]
    assert abs(par(cells["as exported"], "Volume") + als.DRUM_SAMPLER_DB) < 1e-6 and abs(par(cells["decay 60 ms"], "Voice_Envelope_Decay") - 0.06 * 2.1) < 1e-6
    assert [round(float(b.find("MixerDevice/Volume/Manual").get("Value")), 4) for b in tr["Levels"].iter("DrumBranch")][8] == round(10 ** (-6 / 20), 4)
    assert [n["velocity"] for n in man["tests"][1]["notes"] if n["pad"] == "as exported"] == [127, 116, 101]
    fades = [c.find("Fades/IsDefaultFadeIn").get("Value") for c in tr["Click audio"].iter("AudioClip")]
    assert fades == ["true", "false"]
    pool = [g.find("Name").get("Value") for g in ls.find("GroovePool/Grooves")][1:]
    assert pool == ["DigitalCrate swing 46%", "DigitalCrate swing 50%", "DigitalCrate random 40%"]
    assert [round(float(t.find("DeviceChain/Mixer/Volume/Manual").get("Value")), 4) for k, t in tr.items() if k.startswith("Rack")] == [0.5012] * 2
    # a bounce made here: Live's laws as Calibration 4 measured them, the envelopes as the page plays them
    sr, spb = man["sr"], 60 / man["bpm"]
    y = np.zeros(int(man["seconds"] * sr) + sr)
    def put(x, t):
        a = int(round(t * sr))
        y[a:a + len(x)] += x[:len(y) - a]
    S = lambda name: sf.read(str(d / "Samples" / name), always_2d=True)[0][:, 0]
    T = {t["name"]: t for t in man["tests"]}
    put(S("tone.wav"), T["tone reference"]["start"] * spb)
    for n in T["levels"]["notes"]:
        g = -0.47 + n["vel_to_vol"] * 0.4 * (n["velocity"] - 70) + (n["cell_db"] if n["cell_db"] is not None else -22.33) + 20 * np.log10(n["chain"])
        put(10 ** (g / 20) * S(n["file"]), n["beat"] * spb)
    for e in T["levels"]["envelopes"]:
        put(stems._rk_voice(e["x"], sf.read(str(d / "Samples" / e["file"]), always_2d=True)[0].T.astype(np.float32), False, 1.0)[0], e["beat"] * spb)
    click = S("click.wav")
    for t in man["tests"]:
        for k, h in enumerate(t.get("hits") or ()):
            if t["kind"] == "edge" and k == 0 and t["name"].endswith("as written"):
                put(click * 0.02, h[0])                                             # (Live's fade-in at the clip's start)
            else:
                put(click, h[0])
    loop = sf.read(str(d / "Parts" / "Rack audio.wav"), always_2d=True)[0][:, 0]
    for nm in ("rack baked", "rack audio"):
        t = T[nm]
        for k in range(int((t["end"] - t["start"]) / t["beats"])):
            put(loop * (10 ** (1 / 20) if nm == "rack baked" else 1), (t["start"] + k * t["beats"]) * spb)
    sf.write(str(tmp_path / "bounce.wav"), np.stack([y, y]).T, sr, subtype="FLOAT")
    R = livecal.analyze4(tmp_path / "bounce.wav", dict(man, _dir=str(d)))
    law = R["law"]
    assert abs(R["reference_db"]) < 0.01 and abs(law["sampler_db"] - 22.33) < 0.01 and abs(law["sampler_db_vel_0"] + 0.47) < 0.01
    assert abs(law["volume_minus_12"] + 12) < 0.01
    assert abs(law["curve_100"]["64"] + 0.4 * 63) < 0.02 and abs(law["curve_50"]["64"] + 0.2 * 63) < 0.02 and law["curve_0"]["32"] == 0
    assert abs(law["chain_minus_6"] + 6) < 0.01 and abs(law["float_file"]) < 0.01 and abs(law["low_tone"]) < 0.01
    assert all(abs(v) < 0.1 for v in law["as_exported"].values()) and set(law["as_exported"]) == {"1", "0.6", "0.3"}
    assert all(e["rms_diff_db"] < 0.01 and e["live_ms_to_minus_20"] == e["page_ms_to_minus_20"] for e in R["envelopes"].values())
    assert all(r["missing"] == 0 and abs(r["offset"]["mean_ms"]) < 0.02 for r in R["tests"].values())
    assert R["tests"]["swing 60 baked"]["offset"]["n"] == 32 and abs(R["tests"]["swing 60 baked"]["odd_late_ms"] - 100) < 0.02
    assert R["edges"]["clip start, edges as written"]["first_db"] < -30 and abs(R["edges"]["clip start, edge fades off"]["first_db"]) < 0.01
    assert abs(R["rack"]["difference_db"] - 1) < 0.01 and R["rack"]["clipped"] == 0


def test_sketchpad_drum_rack_levels(tmp_path, monkeypatch):
    """The drum lane's ⇩ MIDI + rack (drumexport, ableton.drum_rack): each Drum Sampler at Vel > Vol 100% with its
    Volume so velocity 127 plays the pad at its level in the lane (its fader and normalizing: 0 dB at both is the
    sample's own level), each step's strength at the velocity that plays it at that gain by Calibration 4's law (it was
    Volume 0 at the factory kit's 35% with velocity strength x 127: +7.5 dB at a full hit, +4.7 at 0.55); the factory
    kit's own Saturator and return Delay off. The chops' and kits' racks keep the kit's 35%, at its own level at 127."""
    import gzip, re
    import soundfile as sf
    from digitalcrate import als, ableton, drumexport, edit
    try:
        ableton._template()
    except FileNotFoundError:
        pytest.skip("needs Ableton Live installed")
    from digitalcrate import config as C
    monkeypatch.setattr(C, "ABLETON_SAMPLES", tmp_path / "ableton")
    monkeypatch.setattr(edit, "render", lambda rel, p: (np.full((2, 4410), 0.1, np.float32), None))
    pads = [dict(path="a.wav", label="kick", steps=[1, 0, 0.55, 0] * 4, flams=[0, 0, 0, 0, 1] + [0] * 11, db=-3, norm=2.0),
            dict(path="b.wav", label="hat", steps=[0, 0.3] * 8, flams=[], takes=["c.wav"], norm=0.5, tknorm={"c.wav": 4.0}),
            dict(path="d.wav", label="off", steps=[1] * 16, mute=True)]
    r = drumexport.drum_export("Unit lane", 120, 1, 0.0, pads, reveal=False)
    x = gzip.open(Path(r["dest"]) / r["rack"][0]).read().decode()
    man = lambda tag: [float(v) for v in re.findall(rf'<{tag}>\s*<LomId Value="0" />\s*<Manual Value="([^"]*)"', x)]
    cells = x[x.index("<DrumBranchPreset"):x.rindex("</DrumBranchPreset>")]
    vols = [float(v) for v in re.findall(r'<DrumCell .*?<Volume>\s*<LomId Value="0" />\s*<Manual Value="([^"]*)"', cells, re.S)]
    assert len(vols) == 3                                          # kick, hat, hat's take (the muted pad left out)
    want = [20 * np.log10(2.0) - 3, 20 * np.log10(0.5), 20 * np.log10(4.0)]
    assert all(abs(v - (w - als.DRUM_SAMPLER_DB)) < 1e-3 for v, w in zip(vols, want))
    assert [float(v) for v in re.findall(r'<Voice_VelocityToVolume>\s*<LomId Value="0" />\s*<Manual Value="([^"]*)"', cells)] == [1.0] * 3
    for dev in ("Saturator", "Delay"):                             # (the factory kit's own effects: off)
        i = x.index(f"<{dev} Id=")
        assert re.search(r'<On>.*?<Manual Value="(\w+)"', x[i:], re.S).group(1) == "false"
    import pretty_midi
    notes = pretty_midi.PrettyMIDI(str(Path(r["dest"]) / r["midi"])).instruments[0].notes
    vel = sorted({(n.pitch, n.velocity) for n in notes})
    assert vel == [(36, als.drum_velocity(0.45)), (36, als.drum_velocity(0.55)), (36, 127), (37, als.drum_velocity(0.3)), (38, als.drum_velocity(0.3))]
    assert [als.drum_velocity(v) for v in (0.45, 0.55, 0.3)] == [110, 114, 101]
    # what each plays at, by the law: the strength's gain plus the pad's level, within half a velocity step
    for (pitch, v), s_ in zip(vel, (0.45, 0.55, 1, 0.3, 0.3)):
        got = als.drum_sampler_db(1.0, v) + vols[pitch - 36]
        assert abs(got - (20 * np.log10(s_) + want[pitch - 36])) <= 0.2 + 1e-9
    # a rack of chops or a kit: the factory kit's Vel > Vol (35%), velocity 127 at the sample's own level
    f = tmp_path / "one.wav"
    sf.write(str(f), np.zeros((100, 2)), 44100)
    x = gzip.open(ableton.drum_rack([(f, "one"), (f, "two", 1, -6.0)], "Unit kit", tmp_path / "kit.adg")).read().decode()
    assert man("Voice_VelocityToVolume") == [0.35, 0.35]
    vols = [float(v) for v in re.findall(r'<DrumCell .*?<Volume>\s*<LomId Value="0" />\s*<Manual Value="([^"]*)"', x, re.S)]
    assert [round(v, 2) for v in vols] == [-7.51, -13.51]


def test_mashup_export_to_a_place_you_choose(tmp_path, monkeypatch, stems_scratch):
    """export(to=...): the set is written at that path under that name, its parts in "<name> Parts" beside it, the
    clips pointing there; nothing goes to the default Mashups folder. Without it, the default place (export_default)."""
    stems, part, (A, B, C) = _mash_env(stems_scratch, tmp_path, monkeypatch)
    to = tmp_path / "elsewhere" / "My set.als"
    r = stems.export("Unit mash", 100, "C", [A], reveal=False, to=str(to))
    assert to.exists() and r["als"] == "My set.als" and r["dest"] == str(to.parent)
    parts = to.parent / "My set Parts"
    assert len(list(parts.glob("*.wav"))) >= 4 and not (tmp_path / "ableton" / "Mashups").exists()
    ls = _live_set(to)
    for c in ls.iter("AudioClip"):
        assert c.find("SampleRef/FileRef/RelativePath").get("Value").startswith("My set Parts/")
        assert Path(c.find("SampleRef/FileRef/Path").get("Value")).exists()
        # Live's own fades off (Calibration 4: its default fade-in cut a clip's first hit to -35 dB); the parts don't click
        assert [c.find(k).get("Value") for k in ("Fade", "Fades/IsDefaultFadeIn", "Fades/IsDefaultFadeOut")] == ["false"] * 3
    r = stems.export("Unit mash", 100, "C", [A], reveal=False)
    assert Path(r["dest"]) / r["als"] == stems.export_default("Unit mash")


def test_mashup_export_carries_mute_and_solo(tmp_path, monkeypatch, stems_scratch):
    """Muted in every snapshot: the track keeps its clips and its mute button is off. Muted in some: an empty slot
    with its stop button there. Soloed the same everywhere: the track's solo button; otherwise soloed away = muted."""
    stems, part, (A, B, C) = _mash_env(stems_scratch, tmp_path, monkeypatch)
    A["slots"]["tops"]["mute"] = True                                        # tops is only in A: muted throughout
    dest = tmp_path / "ableton" / "Mashups" / "Unit mash"
    for layout in ("session", "arrangement"):
        r = stems.export("Unit mash", 100, "C", [A, B, C], bars=8, reveal=False, layout=layout)
        tr = {t.find("Name/EffectiveName").get("Value").split(" ")[0]: t for t in _live_set(dest / r["als"]).find("Tracks") if t.tag == "AudioTrack"}
        spk = {k: t.find("DeviceChain/Mixer/Speaker/Manual").get("Value") for k, t in tr.items()}
        assert spk == dict(Drums="true", Other="true", Tops="false", Bass="true")
        assert len(list(tr["Tops"].iter("AudioClip"))) == 1                  # its clip is there, in a muted track
        assert len(list(tr["Other"].iter("AudioClip"))) == 1                 # muted in B only: no clip in B
        if layout == "session":
            b = tr["Other"].find("DeviceChain/MainSequencer/ClipSlotList")[1]
            assert not len(b.find("ClipSlot/Value")) and b.find("HasStop").get("Value") == "true"
    # no snapshots, muted: the one section's slot keeps its clip, the track is muted
    r = stems.export("Solo mash", 100, "C", [dict(A, label="Solo mash")], reveal=False)
    tr = [t for t in _live_set(tmp_path / "ableton" / "Mashups" / "Solo mash" / r["als"]).find("Tracks") if t.tag == "AudioTrack"]
    assert len(tr) == 4 and tr[2].find("DeviceChain/Mixer/Speaker/Manual").get("Value") == "false"

    S = lambda **kw: dict(slots={k: dict(v, track=1) for k, v in kw.items()})
    keep, solo, off = stems._export_mutes([S(a={"solo": True}, b={}), S(a={"solo": True}, b={"mute": True})])
    assert (solo, off, keep) == ({"a"}, set(), {(0, "a"), (0, "b"), (1, "a")})   # same solo throughout: Live's solo
    keep, solo, off = stems._export_mutes([S(a={"solo": True}, b={}), S(a={}, b={})])
    assert (solo, off, keep) == (set(), set(), {(0, "a"), (1, "a"), (1, "b")})   # soloed away in one: muted there
    keep, solo, off = stems._export_mutes([S(a={"mute": True}), S(a={"mute": True}, b={})])
    assert (off, keep) == ({"a"}, {(0, "a"), (1, "a"), (1, "b")})


def test_session_scenes_beyond_the_template(tmp_path):
    """More scenes than the template's 8 (and clip slots to match on every track)."""
    import soundfile as sf
    from digitalcrate import als
    try:
        als.template()
    except FileNotFoundError:
        pytest.skip("needs Ableton Live installed (its empty set is the starting point)")
    f = tmp_path / "Parts" / "a.wav"
    f.parent.mkdir()
    sf.write(str(f), np.zeros((int(2.4 * SR), 2), np.float32), SR)
    clips = [dict(file=f, start=k * 4, end=k * 4 + 4, beats=4, scene=k, label="x") for k in range(0, 11, 2)]
    out = als.write_mashup(tmp_path, "Many", [dict(label="T", clips=clips, solo=True)], 100, 44, scenes=[f"S{k}" for k in range(11)],
                           arrangement=False)
    ls = _live_set(out)
    assert [s.find("Name").get("Value") for s in ls.find("Scenes")] == [f"S{k}" for k in range(11)]
    t = next(t for t in ls.find("Tracks") if t.tag == "AudioTrack")
    csl = t.find("DeviceChain/MainSequencer/ClipSlotList")
    assert len(csl) == 11 and [k for k in range(11) if len(csl[k].find("ClipSlot/Value"))] == [0, 2, 4, 6, 8, 10]
    assert len(t.find("DeviceChain/FreezeSequencer/ClipSlotList")) == 11
    assert t.find("DeviceChain/Mixer/SoloSink").get("Value") == "true"           # the track's solo button


def test_one_shot_export_uses_warp_length_and_fractional_pitch(tmp_path, monkeypatch):
    import soundfile as sf

    from digitalcrate import conform, stems
    sample = tmp_path / "sample.wav"
    sf.write(sample, tone(220, 0.6).T, SR)
    monkeypatch.setattr(conform, "render", lambda path, key=None: (sample, None))
    warped = []

    def warp(path, key, trim, beats, bpm, semis):
        warped.append((beats, semis))
        return sample

    monkeypatch.setattr(stems, "oneshot_warp", warp)
    part = dict(sample=sample.name, fit=[0.9], steps=[0], n=1, off=2, ct=25)
    assert stems.oneshot_loop(part, 100, None, tmp_path / "unwarped.wav") == 4
    assert warped == []
    assert stems.oneshot_loop(dict(part, warp=1), 100, None, tmp_path / "warped.wav") == 4
    assert warped == [(1, 2.25)]


def _fake_kit_song(tmp, tid, bpm, hats=True, kick=True, *, kick_len=0.25, kick_hz=60, kick_amp=0.5):
    """_fake_stem_song, with drums that are a 60 Hz kick on every beat and an 8 kHz hat on every off-beat."""
    import soundfile as sf
    from digitalcrate import stems
    _fake_stem_song(tmp, tid, bpm, 0, "major", 0)
    n = sf.info(str(stems.DIR / f"t{tid}" / "drums.flac")).frames
    t, beat = np.arange(n) / SR, 60.0 / bpm
    k = (kick_amp * (np.modf(t / beat)[0] < kick_len) * np.sin(2 * np.pi * kick_hz * t)).astype(np.float32) * kick
    h = (0.2 * (np.modf(t / beat + 0.5)[0] < 0.1) * np.sin(2 * np.pi * 8000 * t)).astype(np.float32) * hats
    sf.write(str(stems.DIR / f"t{tid}" / "drums.flac"), np.stack([k + h, k + h]).T, SR, format="FLAC", subtype="PCM_16")
    z = np.zeros((2, n), np.float32)
    return lambda drums: dict(kick=np.stack([k, k]), snare=z, toms=z, hh=np.stack([h, h]), ride=z, crash=z)


def test_tame_holds_peaks_and_leaves_the_rest():
    from digitalcrate import stems
    n = stems.C.SR
    t = np.arange(n) / n
    y = 0.1 * np.sin(2 * np.pi * 200 * t)
    y[n // 2:n // 2 + 200] += 0.8 * np.hanning(200)                    # one hit, far over the ceiling
    ref = np.stack([y, 0.5 * y]).astype(np.float32)
    g = stems.tame(ref)
    assert abs(20 * np.log10(stems.PEAK_CEILING) + 8) < 1e-9
    assert g.shape == (n,) and g.dtype == np.float32 and g.max() <= 1.0
    assert np.abs(ref * g).max() <= stems.PEAK_CEILING + 1e-4
    assert np.abs(ref * g).max() > 0.95 * stems.PEAK_CEILING            # held at the ceiling, not pushed under it
    away = np.r_[0:n // 2 - 1000, n // 2 + 1200:n]
    assert g[away].min() > 0.9999                                       # nothing away from the hit is touched
    assert stems.tame(0.9 * stems.PEAK_CEILING * np.sign(ref)).min() > 0.9999   # a part under the ceiling: untouched


def test_drum_peaks_are_tamed_at_render_and_the_kit_still_adds_up(tmp_path, monkeypatch, stems_scratch):
    import soundfile as sf
    stems = stems_scratch
    split = _fake_kit_song(tmp_path, 1, 100, kick_len=0.02, kick_hz=200, kick_amp=0.9)   # a spiky kit: its hits level to about -3 dBFS
    read = lambda f: sf.read(str(f), dtype="float32", always_2d=True)[0]
    c = stems.PEAK_CEILING
    calls, real = [], stems.tame
    monkeypatch.setattr(stems, "tame", lambda ref: calls.append(1) or real(ref))
    stems.render(1, "bass", 4, 4, 100)
    assert not calls                                                    # only Drums and Tops are tamed
    kit = read(stems.render(1, "drums", 4, 4, 100))
    assert calls and 0.95 * c < np.abs(kit).max() <= c + 1e-3
    stems.make_tops(1, split=split, embed=lambda s: np.ones(512, np.float32))
    d, t = stems.render(1, "drums", 4, 4, 100), stems.render(1, "tops", 4, 4, 100)
    assert np.abs(read(d) + read(t) - kit).max() < 2e-4                 # one curve, the kit's: they still add up
    assert np.abs(read(d)).max() <= c + 1e-3


@pytest.mark.parametrize("version", [5, 7])
def test_cached_split_plays_when_the_tops_source_is_missing(tmp_path, monkeypatch, version, stems_scratch):
    import hashlib
    stems = stems_scratch

    split = _fake_kit_song(tmp_path, 1, 100)
    stems.make_tops(1, split=split, embed=lambda s: np.ones(512, np.float32))
    cached = {}
    for role in ("drums", "tops"):
        path = stems.render(1, role, 4, 4, 100)
        key = hashlib.sha1(f"1|{role}|4|4|1.0|100.00|0.00|v{version}".encode()).hexdigest()[:16]
        cached[role] = path.rename(stems.CACHE / f"{key}.wav") if version == 5 else path

    (stems.DIR / "t1" / "tops.flac").unlink()
    assert not stems.tops_ready(1)
    for role, path in cached.items():
        assert stems.render(1, role, 4, 4, 100, with_tops=True) == path
        assert stems.render(1, role, 4, 4, 100) == path


def test_a_songs_tops_are_made_and_known(tmp_path, monkeypatch, stems_scratch):
    import json, soundfile as sf
    stems = stems_scratch
    one = lambda seg: np.ones(512, np.float32)
    split = _fake_kit_song(tmp_path, 1, 100)
    assert "tops" not in stems.library()[1]["stems"] and not stems.has_tops(1)
    assert not stems._emb(1, "tops").any()                           # no row for it yet: zeros, never an error
    before = stems.library()[1]["level"]["drums"]
    m = stems.make_tops(1, split=split, embed=one)
    tops, _ = sf.read(str(stems.DIR / "t1" / "tops.flac"), dtype="float32", always_2d=True)
    assert stems.has_tops(1) and np.abs(tops.T - split(None)["hh"]).max() < 1e-4
    assert m["stems"][-1] == "tops" and len(m["act"]["tops"]) == 24 and m["level"]["tops"] < m["level"]["drums"] <= before
    assert stems.library()[1]["stems"] == m["stems"]                 # seen without a new song being added
    assert np.load(stems.DIR / "t1" / "emb.npy").shape == (5, 512) and stems._emb(1, "tops").any()
    kit = np.load(stems.DIR / "t1" / "kit.npy")                      # kick, snare, toms, tops: how loud, 86 times a second
    assert kit.shape[0] == 4 and abs(kit.shape[1] - tops.shape[0] / 512) <= 1 and kit[0].max() > kit[3].max() > 0 and not kit[1].any()
    # 2. all hats: Drums go; no hats: Tops are not offered. Neither is boosted.
    assert "drums" not in stems.make_tops(2, split=_fake_kit_song(tmp_path, 2, 100, kick=False), embed=one)["stems"]
    m3 = stems.make_tops(3, split=_fake_kit_song(tmp_path, 3, 100, hats=False), embed=one)
    assert "tops" not in m3["stems"] and stems.has_tops(3)
    # a song that gives only its vocals gives no Tops, and no file
    _fake_kit_song(tmp_path, 4, 100)
    mp = stems.DIR / "t4" / "meta.json"
    mp.write_text(json.dumps({**json.loads(mp.read_text()), "stems": ["vocals"]}))
    stems._LIB.update(n=-1, lib={})
    assert stems.make_tops(4, split=split, embed=one) is None and not stems.has_tops(4)


def test_drums_and_tops_add_back_up_to_the_kit(tmp_path, monkeypatch, stems_scratch):
    import soundfile as sf
    stems = stems_scratch
    split = _fake_kit_song(tmp_path, 1, 100)
    read = lambda f: sf.read(str(f), dtype="float32", always_2d=True)[0]
    db = lambda y: 20 * np.log10(np.sqrt(np.mean(y ** 2)) + 1e-9)
    kit, kit110 = stems.render(1, "drums", 4, 4, 100), stems.render(1, "drums", 4, 4, 110)   # the kit as it is today
    whole = stems.peaks(1, "drums")["path"]
    stems.make_tops(1, split=split, embed=lambda s: np.ones(512, np.float32))
    d, t = stems.render(1, "drums", 4, 4, 100), stems.render(1, "tops", 4, 4, 100)
    assert d != kit and np.abs(read(d) + read(t) - read(kit)).max() < 2e-4                  # exactly, at the song's own tempo
    assert db(read(t)) < db(read(d)) - 6                                                    # hats are as quiet as hats are
    d2, t2 = stems.render(1, "drums", 4, 4, 110), stems.render(1, "tops", 4, 4, 110)
    assert abs(db(read(d2) + read(t2)) - db(read(kit110))) < 1.0                            # very nearly, once stretched
    assert stems.render(1, "tops", 4, 4, 100, semis=2) != t                                 # your own pitch
    p = stems.peaks(1, "drums")
    assert p["path"].name == "drums-notops.pk" and p["path"] != whole and stems.peaks(1, "tops")["n"] == p["n"]
    with pytest.raises(Exception):
        stems.render(2, "tops", 0, 4, 100)                                                  # a song that has none


def test_tops_are_picked_like_drums(tmp_path, monkeypatch, stems_scratch):
    stems = stems_scratch
    one = lambda seg: np.ones(512, np.float32)
    for tid in (1, 2):
        stems.make_tops(tid, split=_fake_kit_song(tmp_path, tid, 100), embed=one)
    _fake_kit_song(tmp_path, 3, 100)                               # prepared, but no tops yet
    st = dict(bpm=100, key="D", slots=dict(drums=dict(stem="drums", track=1, bar0=0, n=4)))
    got = {stems.pick("tops", st, rng=np.random.default_rng(k), slot="tops")["track"] for k in range(12)}
    assert got == {2}                                              # not the song already playing, never the one without tops
    p = stems.pick("tops", st, track=1, slot="tops")
    assert p["stem"] == "tops" and p["semis"] == 0 and p["k"] == 1
    st["slots"]["tops"] = dict(p, off=3)
    assert stems.info(st)["slots"]["tops"]["semis"] == 3
    assert stems.pick("tops", dict(st, bpm=140), slot="tops") is None            # out of what drums stretch to
    assert stems.alts(st, "tops")[0]["stem"] == "tops" and stems.log("like", st) == 2


def test_the_tops_pass_tops_up_times_itself_and_survives(tmp_path, monkeypatch, capsys, stems_scratch):
    stems = stems_scratch
    one = lambda seg: np.ones(512, np.float32)
    splits = {tid: _fake_kit_song(tmp_path, tid, 100) for tid in (1, 2, 3, 4)}
    stems.make_tops(1, split=splits[1], embed=one)
    calls = []
    def split(drums):
        calls.append(1)
        if len(calls) == 2:
            raise RuntimeError("model fell over")
        return splits[2](drums)
    assert stems.top_up(split=split, embed=one) == 2                        # three to do, one failed
    out = capsys.readouterr().out
    assert "TASK making Tops for 3 songs" in out and "tops: 1/3 [1 ready]" in out and "about" in out and "model fell over" in out
    assert out.count("s for this song") == 1 and "TASK DONE Tops made for 2 songs" in out
    left = [t for t in (2, 3, 4) if not stems.has_tops(t)]
    assert len(left) == 1 and "tops" not in stems.library()[left[0]]["stems"] and "tops" not in stems.library()[left[0]]["act"]
    def stop(drums):
        raise KeyboardInterrupt
    with pytest.raises(KeyboardInterrupt):
        stems.top_up(split=stop, embed=one)
    kept = sorted(f.name for f in (stems.DIR / f"t{left[0]}").glob("*.flac"))
    assert kept == ["bass.flac", "drums.flac", "other.flac", "vocals.flac"]                 # nothing half-made
    assert stems.top_up(limit=1, split=splits[left[0]], embed=one) == 1 and stems.top_up(split=split, embed=one) == 0


def test_tops_pass_retries_if_the_song_metadata_was_left_unfinished(tmp_path, monkeypatch, stems_scratch):
    stems = stems_scratch

    split = _fake_kit_song(tmp_path, 1, 100)
    embed = lambda _: np.ones(512, np.float32)
    stems.library()
    meta = stems.DIR / "t1" / "meta.json"
    before = meta.read_text()
    stems.make_tops(1, split=split, embed=embed)
    meta.write_text(before)  # the audio was published just before the metadata write was interrupted
    assert stems.has_tops(1)
    assert not stems.tops_ready(1)
    assert stems.top_up(split=split, embed=embed) == 1
    assert "tops" in stems.library()[1]["stems"]


def _bass(kind, secs=4.8, sr=SR):
    """Three basses and a near-silence, each a stereo loop."""
    t = np.arange(int(secs * sr)) / sr
    note = (np.modf(t / 0.6)[0] < 0.8) * np.exp(-3 * np.modf(t / 0.6)[0])            # a note every 0.6 s
    if kind == "sub":      x = 0.3 * np.sin(2 * np.pi * 45 * t) * note
    elif kind == "mid":    x = 0.3 * (np.sin(2 * np.pi * 110 * t) + 0.5 * np.sin(2 * np.pi * 220 * t)) * note
    elif kind == "both":   x = (0.3 * np.sin(2 * np.pi * 45 * t) + 0.04 * np.sin(2 * np.pi * 110 * t)) * note
    elif kind == "spiky":  x = 0.1 * np.sin(2 * np.pi * 80 * t) * note; x[::int(0.6 * sr)] += 0.9
    else:                  x = 1e-5 * np.sin(2 * np.pi * 80 * t)
    return np.stack([x, x]).astype(np.float32)


def test_bass_parts_are_evened_out():
    import time
    from digitalcrate import basscond as BC
    db = lambda v: 20 * np.log10(v + 1e-12)
    rms = lambda y: float(np.sqrt(np.mean(y ** 2)))
    crest = lambda y: db(np.abs(y).max()) - db(rms(y))
    flat = lambda y: y * min(0.08 / (rms(y) + 1e-12), 0.9 / (np.abs(y).max() + 1e-9), 60.0)     # the level every part gets today
    share = lambda y: (lambda X, f: X[(f >= 30) & (f < 60)].sum() / X.sum())(np.abs(np.fft.rfft(y[0])) ** 2, np.fft.rfftfreq(y.shape[1], 1 / SR))
    out = {k: BC.condition(_bass(k), SR) for k in ("sub", "mid", "both", "spiky", "quiet")}
    for k, y in out.items():
        assert y.shape == _bass(k).shape and y.dtype == np.float32 and np.isfinite(y).all() and np.abs(y).max() <= 0.9, k
    heard = lambda y: db(BC.heard(y[0], SR))
    apart0 = heard(flat(_bass("mid"))) - heard(flat(_bass("sub")))
    apart1 = heard(out["mid"]) - heard(out["sub"])
    assert apart0 > 6 and apart1 < apart0 * 0.65                                    # closer by ear: about half the gap is made up
    for k in ("sub", "mid", "both"):
        assert abs(db(rms(out[k])) - db(0.08)) <= 4.1, k                            # and never more than 4 dB from the energy match
    assert db(rms(out["sub"])) > db(0.08) + 2                                       # 1. a pure sub comes up, and is not shelved away
    assert share(out["sub"]) > 0.95 and share(out["both"]) < share(_bass("both")) - 0.02
    assert crest(_bass("spiky")) > 18 and crest(out["spiky"]) < 12.6                # stray peaks held
    assert abs(crest(out["mid"]) - crest(flat(_bass("mid")))) < 3.5                 # a plain bass keeps its shape
    assert rms(out["quiet"]) <= rms(flat(_bass("quiet"))) * 1.6                     # 2. near-silence is not pulled up
    # 3. seamless: a loop twice over comes out as the loop twice over; a one-bar and a sixteen-bar loop both work
    y = _bass("mid"); twice = BC.condition(np.tile(y, 2), SR)
    assert np.abs(twice[:, :y.shape[1]] - twice[:, y.shape[1]:]).max() < 2e-3
    assert np.abs(twice[:, :y.shape[1]] - out["mid"]).max() < 0.02
    for secs in (1.2, 38.4):
        z = _bass("both", secs); assert BC.condition(z, SR).shape == z.shape
    t0 = time.perf_counter(); BC.condition(_bass("spiky", 19.2), SR)
    assert time.perf_counter() - t0 < 1.0                                           # (8 bars at 100 bpm; the aim is 0.25 s)


def test_even_bass_does_not_raise_a_quiet_loop_with_a_click():
    from digitalcrate import basscond

    y = _bass("quiet", 2.4) * 10
    middle = y.shape[1] // 2
    y[:, middle] = -0.65
    out = basscond.condition(y, SR)
    before_click = slice(0, middle // 2)
    legacy_gain = 0.9 / abs(y[0, middle])
    assert np.abs(out[:, before_click]).max() <= np.abs(y[:, before_click]).max() * legacy_gain * 1.001
    y[:, middle] = -0.2
    assert float(np.abs(basscond.condition(y, SR)).max()) <= 0.9
    bed = []
    for amplitude in (0.0019, 0.0020):
        y = _bass("quiet", 2.4) * (amplitude / 1e-5)
        y[:, middle] = -0.65
        bed.append(float(np.abs(basscond.condition(y, SR)[:, before_click]).max()))
    assert bed[1] / bed[0] < 1.2


def test_new_bass_parts_are_rendered_even_and_old_ones_as_before(tmp_path, monkeypatch, stems_scratch):
    import soundfile as sf
    from digitalcrate import basscond
    stems = stems_scratch
    _fake_stem_song(tmp_path, 1, 100, 0, "major", 0)
    _fake_stem_song(tmp_path, 2, 100, 0, "major", 0)
    y = _bass("spiky", 24 * 2.4)                                                     # song 1's bass has stray peaks
    sf.write(str(stems.DIR / "t1" / "bass.flac"), y.T, SR, format="FLAC", subtype="PCM_16")
    raw = stems.render(1, "bass", 0, 4, 100)
    before = raw.read_bytes()
    even = stems.render(1, "bass", 0, 4, 100, cond=1)
    read = lambda f: sf.read(str(f), dtype="float32", always_2d=True)[0]
    crest = lambda a: 20 * np.log10(np.abs(a).max() / np.sqrt(np.mean(a ** 2)))
    assert even != raw and crest(read(even)) < crest(read(raw)) - 4 and len(read(even)) == len(read(raw))
    assert stems.render(1, "bass", 0, 4, 100) == raw and raw.read_bytes() == before  # 4. an old part: the same file
    assert stems.render(1, "drums", 0, 4, 100, cond=1) == stems.render(1, "drums", 0, 4, 100)   # (drums have none; on other and vocals it is Clean)
    st = dict(bpm=100, key="C", slots={})
    assert stems.pick("bass", st, slot="bass")["cond"] == basscond.VERSION and "cond" not in stems.pick("other", st, slot="other")
    st["slots"]["bass"] = dict(stems.pick("bass", st, track=1, slot="bass"))
    assert all(a.get("cond") == basscond.VERSION for a in stems.alts(st, "bass"))
    quiet = _bass("quiet", 2.4)
    quiet[:, quiet.shape[1] // 2] = -0.2
    sf.write(str(stems.DIR / "t2" / "bass.flac"), quiet.T, SR, format="FLAC", subtype="PCM_16")
    assert float(np.abs(read(stems.render(2, "bass", 0, 1, 100, cond=1))).max()) <= 0.9


def test_a_songs_keys_follow_its_chords():
    """One chord a bar; the key of each stretch is the one whose chords cover it. The filed key is believed unless
    the chords clearly say otherwise, and a borrowed chord isn't a change of key."""
    from digitalcrate import songkeys as K
    assert K.parse("B♭m") == (10, True) and K.parse("F♯") == (6, False) and K.parse("C") == (0, False) and K.parse("N") is None
    bars = [b * 2.0 for b in range(5)]
    assert K.bar_chords([(0, 2.1, "C"), (2.1, 3.0, "G"), (3.0, 5.9, "Am"), (7.8, 8, "F")], bars) == ["C", "Am", "Am", None]
    # 40 bars of A♭ major / F minor (filed: F minor), then 40 bars of C, G, Am, F: a second key, from bar 41
    first, second = ["Fm", "B♭m", "D♭", "E♭"] * 10, ["C", "G", "Am", "F"] * 10
    keys = K.local_keys(first + second, (5, "minor"))
    assert [(pc, sc) for _, pc, sc in keys] == [(5, "minor"), (0, "major")] and abs(keys[1][0] - 40) <= 2
    m = dict(pc=5, scale="minor", bars=list(range(81)), keys=keys)
    assert K.key_at(m, 8, 4) == (5, "minor") and K.key_at(m, 60, 4) == (0, "major") and K.key_at(m) == (5, "minor")
    assert K.key_at(dict(pc=5, scale="minor", bars=[0, 1]), 0, 1) == (5, "minor")        # not analysed: the filed key
    # two borrowed bars in the middle of a song don't change its key; nor do chords the filed key shares with a neighbor
    assert len(K.local_keys(["C", "F", "G", "Am"] * 6 + ["B♭", "E♭"] + ["C", "F", "G", "Am"] * 6, (0, "major"))) == 1
    assert K.local_keys(["C", "F"] * 20, (0, "major")) == [[0, 0, "major"]]               # (C and F are also in F major)
    assert K.local_keys(["A", "D", "E"] * 12, (6, "minor")) == [[0, 6, "minor"]]          # the relative major's chords: its name stays
    assert K.local_keys([None] * 30 + ["C"], (0, "major")) == []                          # too little to go on
    # a second opinion from the notes: a stretch leaves the filed key only if its notes fit the new key better
    tri = lambda *pcs: [1.0 if k in pcs else 0.0 for k in range(12)]
    in_c, in_ab = tri(0, 2, 4, 5, 7, 9, 11), tri(8, 10, 0, 1, 3, 5, 7)
    assert len(K.local_keys(first + second, (5, "minor"), [in_ab] * 40 + [in_c] * 40)) == 2      # the notes agree: two keys
    assert K.local_keys(first + second, (5, "minor"), [in_ab] * 80) == [[0, 5, "minor"]]         # they don't: the filed key
    assert K.notes_fit(in_c, 0) > K.notes_fit(in_c, 8) + 0.5


def test_parts_are_shifted_by_the_key_of_their_own_bars(tmp_path, monkeypatch, stems_scratch):
    """A song that changes key: a part from its second stretch is shifted from that stretch's key, not the filed one."""
    import json
    stems = stems_scratch
    _fake_stem_song(tmp_path, 1, 100, 0, "major", 0)          # C major throughout
    _fake_stem_song(tmp_path, 2, 100, 5, "minor", 5)          # filed F minor ...
    monkeypatch.setattr(stems.songkeys, "SWITCH", 2.0)        # (24 bars: a change of key has little time to show)
    heard = {}
    def chords(y, sr):                                        # ... but its second half is C, G, Am, F
        heard["n"] = len(y)
        bar = 2.4
        return [(b * bar, (b + 1) * bar, (["Fm", "B♭m", "D♭", "E♭"] if b < 12 else ["C", "G", "Am", "F"])[b % 4]) for b in range(24)]
    m = stems.make_chords(2, chords)
    assert heard["n"] > 0 and m["chords"][0] == "Fm" and m["chords"][13] == "G"
    rel = stems.songkeys._major_of                             # (C major and A minor are the same chords)
    assert [rel(pc, sc) for _, pc, sc in m["keys"]] == [8, 0]
    assert json.loads((stems.DIR / "t2" / "meta.json").read_text())["keys"] == m["keys"]
    lib = stems.library()
    assert stems.key_semis(lib[2], (0, "major"), 2, 4) == 4 and stems.key_semis(lib[2], (0, "major"), 16, 4) == 0
    state = dict(bpm=100, key="C", slots=dict(other=dict(track=1, bar0=0, n=4, off=0), bass=dict(track=2, bar0=16, n=4, off=0)))
    i = stems.info(state)
    assert i["slots"]["bass"]["semis"] == 0 and i["slots"]["bass"]["key"] in ("C", "Am")
    state["slots"]["bass"]["bar0"] = 2
    assert stems.info(state)["slots"]["bass"]["semis"] == 4 and stems.info(state)["slots"]["bass"]["key"] == "Fm"
    # a combination saved while the song had only its filed key (the bass there was shifted +4, by hand -1 more: +3)
    # opens sounding the same: the part's own offset takes up the difference, in the mixer and in its snapshots
    old = dict(stem="bass", track=2, bar0=16, n=4, off=-1, semis=3)
    saved = stems.as_saved(dict(bpm=100, key="C", slots=dict(bass=dict(old)), snaps=[dict(slots=dict(bass=dict(old)))]))
    assert saved["slots"]["bass"]["off"] == 3 and saved["snaps"][0]["slots"]["bass"]["off"] == 3
    assert stems.info(dict(bpm=100, key="C", slots=saved["slots"]))["slots"]["bass"]["semis"] == 3
    assert stems.as_saved(dict(bpm=100, key="C", slots=dict(bass=dict(old, bar0=2, semis=3))))["slots"]["bass"]["off"] == -1
    # a stem part turned into a one-shot plays that part, rendered at the tempo
    import soundfile as sf
    src = stems.shot_source("stem:1:other:4:2:1:0:0:0", "C", 120)
    assert src == stems.render(1, "other", 4, 2, 120, 0, 1) and sf.info(str(src)).frames == round(2 * 240 / 120 * SR)
    # the pass: songs without chords yet get them; one already done is left alone
    out = []
    monkeypatch.setattr("builtins.print", lambda *a, **k: out.append(" ".join(map(str, a))))
    assert stems.chord_up(chords=chords) == 1 and "chords" in stems.library()[1]
    assert stems.chord_up(chords=chords) == 0


def test_one_shot_export_plays_backwards_and_in_part(tmp_path, monkeypatch):
    """In the Live set as in the mixer: a reversed one-shot is written backwards, and a hit set to play half of the
    piece stops there."""
    import soundfile as sf
    from digitalcrate import conform, stems
    n = int(0.4 * SR)
    ramp = np.linspace(0.05, 0.9, n, dtype=np.float32)                 # quiet at its start, loud at its end
    sample = tmp_path / "ramp.wav"
    sf.write(sample, np.stack([ramp, ramp]).T, SR, subtype="FLOAT")
    monkeypatch.setattr(conform, "render", lambda path, key=None: (sample, None))
    part = dict(sample=sample.name, steps=[0], n=1)
    read = lambda f: sf.read(str(f), dtype="float32", always_2d=True)[0][:, 0]
    stems.oneshot_loop(part, 100, None, tmp_path / "a.wav")
    stems.oneshot_loop(dict(part, back=True), 100, None, tmp_path / "b.wav")
    stems.oneshot_loop(dict(part, gate={"0": 0.5}), 100, None, tmp_path / "c.wav")
    a, b, c = read(tmp_path / "a.wav"), read(tmp_path / "b.wav"), read(tmp_path / "c.wav")
    q = n // 4
    assert a[q] < a[3 * q] and b[q] > b[3 * q]                         # the other way round
    assert abs(c[q] - a[q]) < 1e-3 and abs(c[3 * q]) < 1e-4 and abs(a[3 * q]) > 0.5   # the first half only


def test_one_shot_export_renders_pitch_areas(tmp_path, monkeypatch, stems_scratch):
    """A one-shot's pitch areas in the Live set's loop, as the mixer plays them: a hit in an area sounds at its shift
    (here an octave up), one outside doesn't; a held hit changes pitch at the area's edge without a gap; the loop is
    as long as without areas, and areas=False leaves them out."""
    import soundfile as sf
    from digitalcrate import conform
    stems = stems_scratch
    t = np.arange(int(3.0 * SR)) / SR
    tone = (0.5 * np.sin(2 * np.pi * 220 * t)).astype(np.float32)
    sample = tmp_path / "tone.wav"
    sf.write(sample, np.stack([tone, tone]).T, SR, subtype="FLOAT")
    monkeypatch.setattr(conform, "render", lambda path, key=None: (sample, None))
    read = lambda f: sf.read(str(f), dtype="float32", always_2d=True)[0][:, 0]
    step = 60 / 100 / 4 * SR
    def hz(y, s0, s1):
        seg = y[int(s0 * step) + 400:int(s1 * step) - 400]
        return np.argmax(np.abs(np.fft.rfft(seg * np.hanning(len(seg))))) * SR / len(seg)
    part = dict(sample=sample.name, steps=[0, 8], n=1, gate={"0": 0.1, "8": 0.1}, pr=[[8, 16, 12]])
    stems.oneshot_loop(part, 100, None, tmp_path / "a.wav")
    stems.oneshot_loop(part, 100, None, tmp_path / "b.wav", areas=False)
    a, b = read(tmp_path / "a.wav"), read(tmp_path / "b.wav")
    assert len(a) == len(b)
    assert abs(hz(a, 0, 3) - 220) < 12 and abs(hz(a, 8, 10) - 440) < 12 and abs(hz(b, 8, 10) - 220) < 12
    held = dict(sample=sample.name, steps=[0], n=1, hold=True, pr=[[8, 16, 12]])
    stems.oneshot_loop(held, 100, None, tmp_path / "c.wav")
    c = read(tmp_path / "c.wav")
    assert len(c) == len(a) and abs(hz(c, 2, 7) - 220) < 12 and abs(hz(c, 9, 15) - 440) < 12
    env = np.abs(c[int(7.5 * step):int(7.5 * step) + 6600]).reshape(-1, 220).max(1)   # across the edge: no hole
    assert env.min() > 0.2
    rung = dict(sample=sample.name, steps=[0], n=1, pr=[[8, 12, 12]])          # not held: it rings into the area and out again
    stems.oneshot_loop(rung, 100, None, tmp_path / "d.wav")
    d = read(tmp_path / "d.wav")
    assert len(d) == len(a) and abs(hz(d, 2, 7) - 220) < 12 and abs(hz(d, 9, 11) - 440) < 12 and abs(hz(d, 13, 15) - 220) < 12
    assert np.abs(d[int(7.5 * step):int(7.5 * step) + 6600]).reshape(-1, 220).max(1).min() > 0.2


def test_a_sample_is_judged_where_the_tracks_hits_are():
    """A track with hits placed keeps them when its sample changes, so a sample's fit is taken at the bars those hits
    sound in, by how long it sounds in each (wrapping at the end of the cycle); a track without hits: its best bar."""
    from digitalcrate import stems
    F = np.array([[1.0, 0.0, 0.0, 0.0], [0.0, 0.5, 1.0, 0.0], [0.2, 0.2, 0.2, 1.0]])
    bar, long = 2.0, np.array([1.0, 3.0, 4.0])
    assert list(stems._fit_where_played(F, None, 4, bar, long)) == [1.0, 1.0, 1.0]
    assert list(stems._fit_where_played(F, dict(sample="x", steps=[]), 4, bar, long)) == [1.0, 1.0, 1.0]
    got = stems._fit_where_played(F, dict(sample="x", steps=[16]), 4, bar, long)   # a hit at bar 2
    assert abs(got[0]) < 1e-6 and abs(got[1] - (0.5 + 0.5 * 1.0) / 1.5) < 1e-6 and abs(got[2] - 0.2) < 1e-6
    got = stems._fit_where_played(F, dict(sample="x", steps=[56]), 4, bar, long)   # half way through the last bar
    assert abs(got[0] - 0.0) < 1e-6                                              # half a bar long: all in bar 4
    assert abs(got[2] - (0.5 * 1.0 + 1.0 * 0.2 + 0.5 * 0.2) / 2.0) < 1e-6          # two bars long: round into bars 1 and 2


def test_pitch_areas_are_kept_clean():
    """A track's pitch areas: inside its loop, sorted, a later one winning where they overlap, equal neighbours merged,
    0 dropped, at most an octave; as text and back."""
    from digitalcrate import stems
    assert stems.clean_pr([[40, 70, 3], [0, 16, 2], [8, 24, 5], [16, 20, 5], [30, 34, 0], [24, 28, -20]], 64) == [
        [0, 8, 2], [8, 24, 5], [24, 28, -12], [40, 64, 3]]
    assert stems.clean_pr([[0, 8, 2], [8, 16, 2]], 32) == [[0, 16, 2]] and stems.clean_pr(None, 16) == []
    assert stems.clean_pr([[4, 2, 1], ["x", 3, 1]], 16) == []                     # (empty or unreadable: nothing)
    pr = [[0, 16, 3], [32, 48, -2]]
    assert stems.pr_key(pr) == "0-16+3,32-48-2" and stems.parse_pr(stems.pr_key(pr)) == pr
    assert [stems._pr_at(pr, s) for s in (0, 15, 16, 32, 47, 48)] == [3, 3, 0, -2, -2, 0]


def test_pitch_areas_to_a_cent():
    """An area's shift can be a fraction of a semitone, kept to a cent, at most an octave; whole semitones stay whole
    numbers (so old areas read, key the render cache and compare as before); as text and back. A tiny shift is none."""
    from digitalcrate import stems
    got = stems.clean_pr([[0, 16, 2.254], [16, 32, 3.0], [32, 48, -0.4], [48, 56, 0.001], [56, 64, 12.5]], 64)
    assert got == [[0, 16, 2.25], [16, 32, 3], [32, 48, -0.4], [56, 64, 12]] and isinstance(got[1][2], int)
    assert stems.clean_pr([[0, 8, 2.25], [8, 16, 2.25], [16, 24, 2.26]], 32) == [[0, 16, 2.25], [16, 24, 2.26]]
    assert stems.clean_pr([[0.5, 4, -0.4]], 16) == [[0.5, 4, -0.4]] and stems.clean_pr([[0, 4, "1.5"]], 16, whole=True) == [[0, 4, 1.5]]
    pr = [[0, 16, 2.25], [16, 32, 3], [32, 48, -0.4], [48, 52, -2.05]]
    assert stems.pr_key(pr) == "0-16+2.25,16-32+3,32-48-0.4,48-52-2.05" and stems.parse_pr(stems.pr_key(pr)) == pr
    assert stems.pr_key([[0, 16, 3.0], [32, 48, -2]]) == "0-16+3,32-48-2"         # (whole: as before)
    assert all(isinstance(r[2], int) for r in stems.parse_pr("0-16+3,32-48-2"))
    assert [stems._pr_at(pr, s) for s in (0, 16, 32, 50, 60)] == [2.25, 3, -0.4, -2.05, 0]
    assert stems._area_label((0, False), 0.4, (0, "major"))["chord"] == stems._area_label((0, False), 0, (0, "major"))["chord"]
    assert stems._area_label((0, False), 1.75, (0, "major"))["chord"] == stems._area_label((0, False), 2, (0, "major"))["chord"]


def test_pitch_areas_to_a_quarter_step(tmp_path, monkeypatch):
    """A one-shot or pad track's areas can begin and end on a quarter of a step: kept to quarters, whole numbers staying
    whole (so whole-step areas read and key as before), as text and back; a stem's areas (whole=True) are cut to whole
    steps. In the exported loop a ringing tone is an octave up from step 8.5 to 9.25 only, and the loop is as long."""
    import soundfile as sf
    from digitalcrate import conform, stems
    assert stems.clean_pr([[8.5, 9.25, 12]], 16) == [[8.5, 9.25, 12]]
    assert stems.clean_pr([[8.6, 9.3, 12], [9.25, 12, 12], [0, 4, 3]], 16) == [[0, 4, 3], [8.5, 12, 12]]   # to quarters, merged
    got = stems.clean_pr([[0, 4.0, 3], [4, 8, -2]], 16)
    assert got == [[0, 4, 3], [4, 8, -2]] and all(isinstance(v, int) for r in got for v in r)             # whole: whole numbers
    assert stems.clean_pr([[8.5, 9.25, 12]], 16, whole=True) == [[8, 9, 12]] and stems.clean_pr([[8.25, 8.75, 5]], 16, whole=True) == []
    pr = [[0, 4, 3], [8.5, 9.25, 12]]
    assert stems.pr_key(pr) == "0-4+3,8.5-9.25+12" and stems.parse_pr(stems.pr_key(pr)) == pr
    assert stems.pr_key([[0.0, 16.0, 3]]) == "0-16+3"
    assert [stems._pr_at(pr, v) for v in (8.25, 8.5, 9, 9.25)] == [0, 12, 12, 0]

    t = np.arange(int(3.0 * SR)) / SR
    tone = (0.5 * np.sin(2 * np.pi * 220 * t)).astype(np.float32)
    sample = tmp_path / "tone.wav"
    sf.write(sample, np.stack([tone, tone]).T, SR, subtype="FLOAT")
    monkeypatch.setattr(conform, "render", lambda path, key=None: (sample, None))
    read = lambda f: sf.read(str(f), dtype="float32", always_2d=True)[0][:, 0]
    step = 60 / 100 / 4 * SR

    def hz(y, s0, s1):
        seg = y[int(s0 * step) + 700:int(s1 * step) - 700]
        return np.argmax(np.abs(np.fft.rfft(seg * np.hanning(len(seg)), 1 << 16))) * SR / (1 << 16)
    part = dict(sample=sample.name, steps=[0], n=1, pr=[[8.5, 9.25, 12]])
    stems.oneshot_loop(part, 100, None, tmp_path / "a.wav")
    stems.oneshot_loop(dict(part, pr=None), 100, None, tmp_path / "b.wav")
    a, b = read(tmp_path / "a.wav"), read(tmp_path / "b.wav")
    assert len(a) == len(b)
    assert abs(hz(a, 8.5, 9.25) - 440) < 25 and abs(hz(b, 8.5, 9.25) - 220) < 25
    assert abs(hz(a, 7.5, 8.5) - 220) < 25 and abs(hz(a, 9.25, 10.25) - 220) < 25                  # either side: as it was
    assert np.abs(a[int(8 * step):int(10 * step)])[:13200].reshape(-1, 220).max(1).min() > 0.2      # no hole at the joins
    held = dict(sample=sample.name, steps=[0], n=1, hold=True, pr=[[8.5, 9.25, 12]])               # a held one, the same
    stems.oneshot_loop(held, 100, None, tmp_path / "c.wav")
    c = read(tmp_path / "c.wav")
    assert len(c) == len(a) and abs(hz(c, 8.5, 9.25) - 440) < 25 and abs(hz(c, 9.25, 10.25) - 220) < 25


def test_a_pitch_area_renders_at_its_pitch_in_its_steps_only(tmp_path, monkeypatch, stems_scratch):
    """A 440 Hz tone with bar 2 of a 2-bar loop moved up 3: about 440 Hz in bar 1 and 523 Hz in bar 2, exactly as long
    as without the area, its level steady across the joins (also where the loop comes round). Its own cache file;
    without areas the file and its name are as before; a whole-loop area sounds as that many semitones would. Drums
    have no areas; a splice with an area keeps its length."""
    import hashlib

    import soundfile as sf
    from digitalcrate import config as C
    stems = stems_scratch
    _fake_stem_song(tmp_path, 1, 100, 0, "major", 0)
    sr, nb = C.SR, len(stems.library()[1]["bars"]) - 1
    t = np.arange(int(nb * 2.4 * sr)) / sr
    y = (0.3 * np.sin(2 * np.pi * 440 * t)).astype(np.float32)
    sf.write(str(stems.DIR / "t1" / "other.flac"), np.stack([y, y]).T, sr, format="FLAC", subtype="PCM_16")
    plain = stems.render(1, "other", 0, 2, 100)
    assert plain.name == hashlib.sha1(b"1|other|0|2|1.0|100.00|0.00|v4").hexdigest()[:16] + ".wav"   # (as before)
    assert stems.render(1, "other", 0, 2, 100, pr=[]) == plain and stems.render(1, "other", 0, 2, 100, pr=[[0, 8, 0]]) == plain
    moved = stems.render(1, "other", 0, 2, 100, pr=[[16, 32, 3]])
    z, B = sf.read(str(moved))[0][:, 0], round(2.4 * sr)
    assert moved != plain and len(z) == sf.info(str(plain)).frames == 2 * B
    peak = lambda a: np.argmax(np.abs(np.fft.rfft(a * np.hanning(len(a))))) * sr / len(a)
    assert abs(peak(z[2000:B - 2000]) - 440) < 5 and abs(peak(z[B + 2000:2 * B - 2000]) - 523.25) < 5
    fine = stems.render(1, "other", 0, 2, 100, pr=[[16, 32, 2.5]])           # cents: at the exact shift, its own file
    zf = sf.read(str(fine))[0][:, 0]
    assert fine not in (plain, moved) and abs(peak(zf[B + 2000:2 * B - 2000]) - 440 * 2 ** (2.5 / 12)) < 5
    w = round(0.025 * sr)
    rms = lambda c: np.sqrt(np.mean(np.take(z, np.arange(c - w // 2, c + w // 2), mode="wrap") ** 2))
    ref = rms(B // 2)
    for j in (B, 0):   # the join into the area, and where the loop comes round out of it
        assert min(20 * np.log10(rms(c) / ref) for c in range(j - 3 * w, j + 3 * w, w // 4)) > -3, j
    whole = stems.render(1, "other", 0, 2, 100, pr=[[0, 32, 3]])
    assert np.array_equal(sf.read(str(whole))[0], sf.read(str(stems.render(1, "other", 0, 2, 100, semis=3)))[0])
    assert stems.render(1, "drums", 0, 2, 100, pr=[[0, 16, 3]]) == stems.render(1, "drums", 0, 2, 100)
    cut = [[2, 1], [8, 1, 1]]
    sp = stems.render(1, "other", 0, 2, 100, cut=cut, pr=[[8, 24, 2]])
    assert sp != stems.render(1, "other", 0, 2, 100, cut=cut) and sf.info(str(sp)).frames == 2 * B


def test_a_part_starts_on_a_half_bar_and_fades(tmp_path, monkeypatch, stems_scratch):
    """A part from the middle of a bar (bar0 12.5) plays the song from there, its own cache file; a whole bar renders
    the file it always did (a saved mashup's 4 and 4.0 both). Fades: the loop rises from silence over its first beats
    and falls over its last, a straight line in level, the rest untouched; too long a fade is cut to the loop."""
    import hashlib

    import soundfile as sf
    from digitalcrate import config as C
    stems = stems_scratch
    _fake_stem_song(tmp_path, 1, 100, 0, "major", 0)
    sr, nb, bar = C.SR, len(stems.library()[1]["bars"]) - 1, round(2.4 * C.SR)
    y = (0.2 * np.random.default_rng(3).standard_normal(nb * bar)).astype(np.float32)   # (no two half bars alike)
    sf.write(str(stems.DIR / "t1" / "other.flac"), np.stack([y, y]).T, sr, format="FLAC", subtype="PCM_16")
    assert (stems.half_bar(4), stems.half_bar(4.0), stems.half_bar("4.5"), stems.half_bar(4.26)) == (4, 4, 4.5, 4.25)
    whole = stems.render(1, "other", 4.0, 1, 100)
    assert whole == stems.render(1, "other", 4, 1, 100)
    assert whole.name == hashlib.sha1(b"1|other|4|1|1.0|100.00|0.00|v4").hexdigest()[:16] + ".wav"   # (as before)
    half = stems.render(1, "other", 4.5, 1, 100)
    assert half != whole and half.name == hashlib.sha1(b"1|other|4.5|1|1.0|100.00|0.00|v4").hexdigest()[:16] + ".wav"
    z = sf.read(str(half))[0][:, 0]
    assert len(z) == bar
    corr = lambda a, b: float(np.corrcoef(a[500:-500], b[500:-500])[0, 1])
    assert corr(z, y[int(4.5 * bar):int(5.5 * bar)]) > 0.99            # from the middle of bar 5 (bar 4 counting from 0)
    assert abs(corr(z, y[4 * bar:5 * bar])) < 0.1
    assert stems._line(stems.library()[1], dict(bar0=4.5, n=1))[1](0.6) == 5   # (which of the song's bars plays there)
    got = stems._shot_part("stem:1:other:4.5:1:1:0:0:0")                # turned into a one-shot, and learned from, as its bar
    assert got[1]["bar0"] == 4.5 and stems.shot_source("stem:1:other:4.5:1:1:0:0:0", None, 100) == half
    assert stems.RL.part(1, "other", 4.5, 1) == stems.RL.part(1, "other", "4", 1) == ("part", 1, "other", 4, 1)
    from digitalcrate import layers
    assert layers.layer_key("other", dict(track=1, bar0=4.5, n=1)) != layers.layer_key("other", dict(track=1, bar0=4, n=1))
    assert layers.layer_key("other", dict(track=1, bar0=4.0, n=1)) == layers.layer_key("other", dict(track=1, bar0=4, n=1))
    # fades, in beats: one in, half a beat out, on a one-bar loop at 100 bpm (a beat: 0.6 s)
    assert stems.clean_fades((1, 0.5), 4) == (1, 0.5) and stems.clean_fades((3, 3), 4) == (3, 1) and stems.clean_fades(None, 4) == (0, 0)
    assert stems.render(1, "other", 4.5, 1, 100, fade=(0, 0)) == half
    f = stems.render(1, "other", 4.5, 1, 100, fade=(1, 0.5))
    assert f != half and f == stems.render(1, "other", 4.5, 1, 100, fade=[1, 0.5])
    w = sf.read(str(f))[0][:, 0]
    beat = round(0.6 * sr)
    assert len(w) == len(z) and np.allclose(w[beat + 10:bar - beat // 2 - 10], z[beat + 10:bar - beat // 2 - 10], atol=1e-4)
    for at in (0.1, 0.5, 0.9):                                          # up over the first beat, down over the last half
        g = np.sqrt(np.mean(w[int(at * beat) - 200:int(at * beat) + 200] ** 2) / np.mean(z[int(at * beat) - 200:int(at * beat) + 200] ** 2))
        assert abs(g - at) < 0.03, (at, g)
        e = bar - int(at * beat / 2)
        g = np.sqrt(np.mean(w[e - 100:e + 100] ** 2) / np.mean(z[e - 100:e + 100] ** 2))
        assert abs(g - at) < 0.05, (at, g)


def test_a_part_plays_backwards_after_its_splice_and_before_its_fades(tmp_path, monkeypatch, stems_scratch):
    """Shape's reverse on a stem part: the render's exact mirror (its own file beside the plain one, which is as it was
    with reverse off). On a splice the whole loop as it plays is mirrored: the last piece first, each one backwards
    (a piece already backwards comes out forwards). The fades come after: in at the start of what you hear, out at its
    end. Pitch areas stay with the audio they shift. A layer played backwards is another layer."""
    import hashlib

    import soundfile as sf
    from digitalcrate import layers
    stems = stems_scratch
    _fake_stem_song(tmp_path, 1, 100, 0, "major", 0)
    f = stems.DIR / "t1" / "vocals.flac"                                   # each bar at its own level, rising inside the bar
    n, bar = sf.info(str(f)).frames, int(2.4 * SR)
    ramp = np.linspace(0.5, 1, bar, dtype=np.float32)
    y = np.concatenate([0.02 * (b + 1) * ramp for b in range(24)])[:n]
    sf.write(str(f), np.stack([y, y]).T, SR, format="FLAC", subtype="PCM_16")
    plain = stems.render(1, "vocals", 2, 2, 100)
    assert plain == stems.render(1, "vocals", 2, 2, 100, back=False)       # off: the file it always was
    assert plain.name == hashlib.sha1(b"1|vocals|2|2|1.0|100.00|0.00|v4").hexdigest()[:16] + ".wav"
    rev = stems.render(1, "vocals", 2, 2, 100, back=True)
    assert rev != plain and rev.name == plain.stem + "-b.wav"
    a, b = (sf.read(str(x), dtype="int16", always_2d=True)[0] for x in (plain, rev))
    assert np.array_equal(b, a[::-1])                                      # sample for sample the mirror
    # a splice: bar 3, then bar 11 backwards; reversed: bar 11 forwards, then bar 3 backwards
    cut = [[2, 1], [10, 1, 1]]
    sp = sf.read(str(stems.render(1, "vocals", 2, 4, 100, cut=cut)), dtype="float32", always_2d=True)[0][:, 0]
    rs = sf.read(str(stems.render(1, "vocals", 2, 4, 100, cut=cut, back=True)), dtype="float32", always_2d=True)[0][:, 0]
    assert np.allclose(rs, sp[::-1], atol=1e-4)
    lv = lambda z, t: float(np.abs(z[int(t * SR) - 100:int(t * SR) + 100]).mean())
    assert lv(rs, 1.2) > 2.5 * lv(rs, 2.4 + 1.2)                            # bar 11 first, then bar 3
    assert lv(rs, 0.3) < lv(rs, 2.1) and lv(rs, 2.4 + 0.3) > lv(rs, 2.4 + 2.1)   # bar 11 rising (forwards), bar 3 falling
    # the fades after reversing: in over the first beat of what you hear, out over the last half beat
    beat = round(0.6 * SR)
    fr = stems.render(1, "vocals", 2, 4, 100, cut=cut, back=True, fade=(1, 0.5))
    assert fr.name.endswith("-b-f1-0.5.wav")
    w = sf.read(str(fr), dtype="float32", always_2d=True)[0][:, 0]
    assert np.allclose(w, stems.fade_loop(rs[None, :], 1, 0.5, 0.6 * SR)[0], atol=2e-4)
    assert lv(w, 0.3 * 0.6) < 0.4 * lv(rs, 0.3 * 0.6) and abs(lv(w, 2.4) - lv(rs, 2.4)) < 1e-3
    # pitch areas are rendered first: they stay on the audio they shift, and come out mirrored
    pr = [[0, 8, 3]]
    pa = sf.read(str(stems.render(1, "vocals", 2, 2, 100, pr=pr)), dtype="int16", always_2d=True)[0]
    pb = sf.read(str(stems.render(1, "vocals", 2, 2, 100, pr=pr, back=True)), dtype="int16", always_2d=True)[0]
    assert np.array_equal(pb, pa[::-1])
    # a layer played backwards is another layer; off, the key it always had
    assert layers.layer_key("vocals", dict(track=1, bar0=2, n=2, back=True)) != layers.layer_key("vocals", dict(track=1, bar0=2, n=2))
    assert layers.layer_key("vocals", dict(track=1, bar0=2, n=2, back=False)) == layers.layer_key("vocals", dict(track=1, bar0=2, n=2))


def test_mashup_export_places_half_bars_and_keeps_fades_editable(tmp_path, monkeypatch, stems_scratch):
    """A part from a half bar exports as the mixer renders it (named for its bars, 5.5-8.5). A track's fades: a Utility
    first on its track and, on each of its clips, an envelope on its Gain from 0 up to 1 and back down over each pass
    of the loop; the part itself is the plain one. A track without fades has neither. "effects rendered": the fades in
    the audio, no envelope."""
    import soundfile as sf
    stems, part, (A, B, C) = _mash_env(stems_scratch, tmp_path, monkeypatch)
    dest = tmp_path / "ableton" / "Mashups" / "Unit fades"
    A["slots"]["other"].update(bar0=4.5, fadein=1, fadeout=2)
    r = stems.export("Unit fades", 100, "C", [A], reveal=False, layout="both")
    assert r["fades"] == dict(clips=1, form="envelope")
    ls = _live_set(dest / r["als"])
    tr = {t.find("Name/EffectiveName").get("Value").split(" ")[0]: t for t in ls.find("Tracks") if t.tag == "AudioTrack"}
    (other,) = (dest / "Parts").glob("Other*")
    assert " b5.5-8.5 " in other.name
    semis = stems.info(dict(bpm=100, key="C", slots=A["slots"]))["slots"]["other"]["semis"] + 0.25
    assert other.read_bytes() == stems.render(2, "other", 4.5, 4, 100, semis).read_bytes()
    devs = list(tr["Other"].find("DeviceChain/DeviceChain/Devices"))
    assert devs[0].tag == "StereoGain"                                         # (Utility), before the effects
    gain = devs[0].find("Gain/AutomationTarget").get("Id")
    clips = list(tr["Other"].iter("AudioClip"))
    assert len(clips) == 2                                                     # the scene's and the arrangement's
    for c in clips:
        (env,) = c.findall("Envelopes/Envelopes/ClipEnvelope")
        assert env.find("EnvelopeTarget/PointeeId").get("Value") == gain
        ev = [(float(e.get("Time")), float(e.get("Value"))) for e in env.iter("FloatEvent")]
        assert ev == [(-63072000, 0), (0, 0), (1, 1), (14, 1), (16, 0)] and c.find("Loop/LoopEnd").get("Value") == "16"
    for name in ("Drums", "Bass", "Tops"):
        assert not [d for d in tr[name].find("DeviceChain/DeviceChain/Devices") if d.tag == "StereoGain"]
        assert not list(tr[name].iter("ClipEnvelope"))
    targets = [e.get("Id") for e in ls.iter() if als_pointee(e.tag) and e.get("Id")]
    assert len(targets) == len(set(targets)) and max(map(int, targets)) < int(ls.find("NextPointeeId").get("Value"))

    r = stems.export("Unit fades", 100, "C", [A], reveal=False, effects="rendered")
    assert r["fades"] == dict(clips=1, form="rendered")
    ls = _live_set(dest / r["als"])
    assert not list(ls.iter("ClipEnvelope")) and not list(ls.iter("StereoGain"))
    f = max((dest / "Parts").glob("Other*"), key=lambda q: q.stat().st_mtime)
    y, plain = sf.read(str(f))[0][:, 0], sf.read(str(other))[0][:, 0]
    beat = round(0.6 * SR)
    assert len(y) == len(plain) and np.sqrt(np.mean(y[:beat // 4] ** 2)) < 0.3 * np.sqrt(np.mean(plain[:beat // 4] ** 2))


def test_a_reversed_slot_scores_parts_as_they_will_sound():
    """The dice and Best fits score a part for a slot played backwards (Shape's reverse, kept across deals) by its bars
    last first: of two twins, the one whose reversed chords meet the others' ranks first there, the forward one with
    reverse off; off, the scores are those of a slot with no back at all."""
    from digitalcrate import stems

    def song(tid, chords):
        ch = []
        for c in chords:
            v = np.zeros(12); r = {"C": 0, "F": 5}[c]; v[[r, (r + 4) % 12, (r + 7) % 12]] = 1; ch.append((v / np.linalg.norm(v)).tolist())
        return dict(track=tid, bpm=100, pc=0, scale="major", bars=[i * 2.4 for i in range(len(chords) + 1)], chords=list(chords),
                    chroma=ch, act={"other": [1.0] * len(chords)}, stems=["other"])
    fw, bw = song(9101, ["C", "F"]), song(9102, ["F", "C"])        # the others play C, then F
    A = np.full((2, 12), -1 / 3)
    for row, r in ((0, 0), (1, 5)):
        A[row, [r, (r + 4) % 12, (r + 7) % 12]] = 1 / 3
    tgt = ("new", A, None, None)
    assert stems.part_fit(fw, 0, 2, 0, 1, tgt) > stems.part_fit(bw, 0, 2, 0, 1, tgt)
    assert stems.part_fit(bw, 0, 2, 0, 1, tgt, back=True) > stems.part_fit(fw, 0, 2, 0, 1, tgt, back=True)
    assert stems.part_fit(fw, 0, 2, 0, 1, tgt, back=False) == stems.part_fit(fw, 0, 2, 0, 1, tgt)
    lib = {9101: fw, 9102: bw}
    x = lambda m, slots: stems.features("other", m, 0, 2, dict(bpm=100, slots=slots), lib, {}, (0, "major"), slot="o", tgt=tgt)[0][3]
    for back, first, second in ((True, bw, fw), (False, fw, bw)):
        slots = dict(o=dict(stem="other", track=9101, bar0=0, n=2, back=back))
        assert x(first, slots) > x(second, slots), back
    assert x(fw, dict(o=dict(stem="other", track=9101, bar0=0, n=2, back=False))) == x(fw, {})


def test_mashup_export_writes_a_reversed_part_and_keeps_its_fades_editable(tmp_path, monkeypatch, stems_scratch):
    """A part played backwards (Shape) exports as reversed audio (Live has no reverse to switch on a clip), and its
    fades stay the Utility's Gain envelope, at the start and end of what you hear. Editable pitch areas land where
    they sound: mirrored."""
    stems, part, (A, B, C) = _mash_env(stems_scratch, tmp_path, monkeypatch)
    dest = tmp_path / "ableton" / "Mashups" / "Unit back"
    A["slots"]["other"].update(back=True, fadein=1, fadeout=2, pr=[[0, 8, 2]])
    r = stems.export("Unit back", 100, "C", [A], reveal=False, areas="live")
    assert r["fades"] == dict(clips=1, form="envelope")
    ls = _live_set(dest / r["als"])
    tr = {t.find("Name/EffectiveName").get("Value").split(" ")[0]: t for t in ls.find("Tracks") if t.tag == "AudioTrack"}
    (other,) = (dest / "Parts").glob("Other*")
    semis = stems.info(dict(bpm=100, key="C", slots=A["slots"]))["slots"]["other"]["semis"] + 0.25
    plain = stems.render(2, "other", 4, 4, 100, semis)
    assert other.read_bytes() == stems.render(2, "other", 4, 4, 100, semis, back=True).read_bytes() != plain.read_bytes()
    assert other.stem.endswith("-b")
    devs = list(tr["Other"].find("DeviceChain/DeviceChain/Devices"))
    assert devs[0].tag == "StereoGain"
    gain = devs[0].find("Gain/AutomationTarget").get("Id")
    for c in tr["Other"].iter("AudioClip"):
        envs = c.findall("Envelopes/Envelopes/ClipEnvelope")
        (fade,) = [e for e in envs if e.find("EnvelopeTarget/PointeeId").get("Value") == gain]
        assert [(float(e.get("Time")), float(e.get("Value"))) for e in fade.iter("FloatEvent")] == [(-63072000, 0), (0, 0), (1, 1), (14, 1), (16, 0)]
        (pitch,) = [e for e in envs if e is not fade]                         # the area: beats 0-2 of the loop, heard last
        ev = [(float(e.get("Time")), float(e.get("Value"))) for e in pitch.iter("FloatEvent")]
        assert any(abs(t - 14) < 1e-6 and v == 2 for t, v in ev) and not any(t == 0 and v == 2 for t, v in ev), ev
    # rendered effects: the fades in the reversed audio
    r = stems.export("Unit back", 100, "C", [A], reveal=False, effects="rendered")
    assert r["fades"] == dict(clips=1, form="rendered")


def test_a_part_can_be_spliced_from_pieces(tmp_path, monkeypatch, stems_scratch):
    """A part made of pieces of the song, one after the other (half bars allowed): as long as they add up to."""
    import soundfile as sf
    stems = stems_scratch
    _fake_stem_song(tmp_path, 1, 100, 0, "major", 0)
    f = stems.DIR / "t1" / "vocals.flac"                                   # each bar at its own level: bar b is 0.02 * (b + 1)
    n = sf.info(str(f)).frames
    bar = int(2.4 * SR)
    y = np.concatenate([np.full(bar, 0.02 * (b + 1), np.float32) for b in range(24)])[:n]
    sf.write(str(f), np.stack([y, y]).T, SR, format="FLAC", subtype="PCM_16")
    assert stems.clean_cut([[2.2, 1], [30, 2], [5, 0.2, 1], [23.5, 4], [None, 1], [3, 1, 0, 2, 3]], 24) == (
        (2.0, 1.0, False, 1.0, 1), (23.5, 0.5, False, 1.0, 1), (5.0, 0.5, True, 1.0, 1), (23.5, 0.5, False, 1.0, 1),
        (None, 1.0, False, 1.0, 1), (3.0, 1.0, False, 2.0, 3))
    c = stems.clean_cut([[2, 1], [10, 0.5, 1], [None, 1], [4, 1, 0, 2, 3]], 24)
    assert stems.cut_key(c) == "2+1,10+0.5r,_+1,4+1s2x3" and stems.clean_cut(stems.parse_cut(stems.cut_key(c)), 24) == c
    assert stems.cut_bars(c) == 1 + 0.5 + 1 + 6
    out = stems.render(1, "vocals", 2, 4, 100, 0, 1, cut=[[2, 1], [10, 0.5], [5, 1.5]])
    a, sr = sf.read(str(out), dtype="float32", always_2d=True)
    assert len(a) == round(3 * 2.4 * SR)                                   # 3 bars in all
    lv = lambda t: float(np.abs(a[int(t * SR), 0]))
    one, two, three = lv(1.2), lv(2.4 + 0.6), lv(3.6 + 1.8)                # the middle of each piece
    assert abs(two / one - 11 / 3) < 0.05 and abs(three / one - 6 / 3) < 0.05   # bar 3, then bar 11, then bar 6
    assert out != stems.render(1, "vocals", 2, 4, 100, 0, 1) and out != stems.render(1, "vocals", 2, 4, 100, 0, 1, cut=[[2, 1], [10, 1]])
    # crossfaded joins: the same length; across a join the level glides from one piece to the next (no step), and the
    # last piece's tail lands on the start, where the loop comes round
    xo = stems.render(1, "vocals", 2, 4, 100, 0, 1, cut=[[2, 1], [10, 1]], xf=200)
    hard = sf.read(str(stems.render(1, "vocals", 2, 4, 100, 0, 1, cut=[[2, 1], [10, 1]])), dtype="float32", always_2d=True)[0][:, 0]
    x = sf.read(str(xo), dtype="float32", always_2d=True)[0][:, 0]
    j = int(2.4 * SR)
    assert len(x) == len(hard) == 2 * j
    assert abs(hard[j + 400]) > 2.5 * abs(hard[j - 400])                    # a clean cut: bar 3's level, then bar 11's at once
    mid = abs(x[j + int(0.1 * SR)])                                         # halfway through the 200 ms: between the two
    assert abs(x[j - 400]) < mid < abs(x[j + int(0.3 * SR)])
    assert abs(x[int(0.1 * SR)]) > 1.3 * abs(x[int(0.6 * SR)])              # bar 11 running on under the start of bar 3
    assert stems.shot_source("stem:1:vocals:2:2:1:0:0:0:2+1,10+1~200", None, 100) == xo
    # a piece played backwards: bars 3-4 forwards get louder at their middle; backwards, quieter
    fw = sf.read(str(stems.render(1, "vocals", 2, 4, 100, 0, 1, cut=[[2, 2], [10, 1]])), dtype="float32", always_2d=True)[0][:, 0]
    bw_f = stems.render(1, "vocals", 2, 4, 100, 0, 1, cut=[[2, 2, 1], [10, 1]])
    bw = sf.read(str(bw_f), dtype="float32", always_2d=True)[0][:, 0]
    assert abs(fw[j + 2000]) > 1.2 * abs(fw[j - 2000]) and abs(bw[j - 2000]) > 1.2 * abs(bw[j + 2000])
    assert abs(bw[2 * j + 2000] - fw[2 * j + 2000]) < 1e-4                 # the piece after it is as it was
    assert stems.shot_source("stem:1:vocals:2:3:1:0:0:0:2+2r,10+1", None, 100) == bw_f
    # a rest, a piece twice as long, a piece three times over: bar 3, a bar of nothing, bar 11 over two bars, bar 6 x3
    mix = sf.read(str(stems.render(1, "vocals", 2, 4, 100, 0, 1, cut=[[2, 1], [None, 1], [10, 1, 0, 2], [5, 1, 0, 1, 3]])),
                  dtype="float32", always_2d=True)[0][:, 0]
    assert len(mix) == 7 * j
    m = lambda bar_: float(np.abs(mix[int((bar_ + 0.5) * j)]))
    assert m(1) < 1e-4 and m(0) > 0.001                                     # the rest is silent
    assert abs(m(2) / m(0) - 11 / 3) < 0.15 and abs(m(3) / m(0) - 11 / 3) < 0.15   # bar 11, for two bars
    assert all(abs(m(b) / m(0) - 6 / 3) < 0.1 for b in (4, 5, 6))           # bar 6, three times
    # as a one-shot, and in the Live set, the same splice
    assert stems.shot_source("stem:1:vocals:2:3:1:0:0:0:2+1,10+0.5,5+1.5", None, 100) == out


def test_mining_can_keep_a_songs_stems_for_mashup(tmp_path, monkeypatch, stems_scratch):
    """Mining with "also prepare for Mashup": the stems mining separated are kept as they are, with the bars and key it
    found; nothing is decoded or separated a second time."""
    import json
    import soundfile as sf
    from digitalcrate import audio, models
    stems = stems_scratch
    monkeypatch.setattr(audio, "decode", lambda *a, **k: (_ for _ in ()).throw(AssertionError("decoded again")))
    monkeypatch.setattr(models, "separate", lambda *a, **k: (_ for _ in ()).throw(AssertionError("separated again")))
    monkeypatch.setattr(models, "clap", lambda: type("C", (), {"embed_audio": staticmethod(lambda xs: np.ones((len(xs), 512), np.float32))})())
    monkeypatch.setattr(stems, "make_tops", lambda *a, **k: None)
    monkeypatch.setattr(stems, "make_chords", lambda *a, **k: None)
    monkeypatch.setattr(stems, "contour", lambda *a, **k: None)   # (its pitch is tracked once prepared: tests/test_tune_async.py)
    bar, nb = 2.4, 20
    t = np.arange(int(nb * bar * SR)) / SR
    part = lambda hz: np.stack([0.2 * np.sin(2 * np.pi * hz * t)] * 2).astype(np.float32)
    have = dict(tk=dict(bpm=100.0, pc=0, scale="major", camelot="8B", tempo_ok=True), bars=[b * bar for b in range(nb + 1)],
                stems=dict(drums=part(100), bass=part(55), vocals=part(440), other=part(330)))
    row = dict(id=7, path="/nowhere.flac", artist="A", title="T", policy="source", genre="")
    m = stems.prepare_track(None, row, have=have)
    assert m["track"] == 7 and m["bpm"] == 100 and len(m["bars"]) == nb + 1 and set(m["stems"]) == set(stems.STEMS)
    assert sf.info(str(stems.DIR / "t7" / "bass.flac")).frames == len(t) and 7 in stems.library()
    assert json.loads((stems.DIR / "t7" / "meta.json").read_text())["separated"] is True
    # no steady 4/4: not prepared
    assert stems.prepare_track(None, dict(row, id=8), have=dict(have, tk=dict(have["tk"], tempo_ok=False))) is None


def test_a_job_does_not_wait_for_itself(tmp_path, monkeypatch):
    """A batch holds the jobs slot through its own lyrics step, whose breathe() waits while "a job you started" runs:
    that job must not be the batch itself (it stalled three hours every 25 samples on a 16 GB Mac)."""
    import fcntl, os, subprocess, sys
    from digitalcrate import config as C, memguard as M
    monkeypatch.setattr(C, "DATA_DIR", tmp_path)
    assert not M._job_running()                                           # no slot file at all
    held = open(tmp_path / "slot-jobs.lock", "a+")
    fcntl.flock(held, fcntl.LOCK_EX)
    held.write(f"process (pid {os.getpid()})")
    held.flush()
    assert not M._job_running()                                           # held by this very process
    other = ("import fcntl,sys;from digitalcrate import config as C, memguard as M;from pathlib import Path;"
             "C.DATA_DIR=Path(sys.argv[1]);print(M._job_running())")
    r = subprocess.run([sys.executable, "-c", other, str(tmp_path)], capture_output=True, text=True)
    assert r.stdout.strip() == "True", r.stderr                           # anyone else sees a job running
    held.close()
    assert not M._job_running()


def test_the_drag_window_only_takes_library_files(tmp_path, monkeypatch):
    """A path outside the library is refused, and following the selection never opens a window by itself."""
    from digitalcrate import config, dragpad
    monkeypatch.setattr(config, "LIB_ROOT", tmp_path / "lib")
    (tmp_path / "lib").mkdir()
    (tmp_path / "lib" / "a.wav").write_bytes(b"x")
    (tmp_path / "out.wav").write_bytes(b"x")
    monkeypatch.setattr(dragpad, "_PROC", None)
    assert "error" in dragpad.show("../out.wav")
    assert "error" in dragpad.show("missing.wav")
    assert dragpad.show("a.wav", start=False) == {"alive": False}


def test_the_drag_window_carries_a_real_file(tmp_path):
    """The helper builds, and what it puts on a drag is the file itself (what Live takes), not a promise."""
    import shutil
    import subprocess
    from digitalcrate import dragpad
    if not shutil.which("swiftc"):
        pytest.skip("no Swift compiler")
    exe = dragpad.build(tmp_path / "bin")
    assert dragpad.build(tmp_path / "bin") == exe  # (kept, not rebuilt)
    f = tmp_path / "a sample.wav"
    f.write_bytes(b"x")
    r = subprocess.run([str(exe), "--check", str(f)], capture_output=True, text=True, timeout=30)
    assert r.returncode == 0 and "public.file-url" in r.stdout
    assert r.stdout.strip().splitlines()[-1].endswith("a sample.wav")


def test_the_grip_helper_answers_each_place_and_hide(tmp_path):
    """The helper's stdin protocol: laying the grip and taking it away are each answered once done (what the page's
    hover waits for), a line it can't read doesn't end it, and it ends when the server goes (stdin closes). The grip is
    laid far off any screen."""
    import shutil
    import subprocess
    from digitalcrate import dragpad
    if not shutil.which("swiftc"):
        pytest.skip("no Swift compiler")
    f = tmp_path / "a sample.wav"
    f.write_bytes(b"x")
    p = subprocess.Popen([str(dragpad.build(tmp_path / "bin")), "-"], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                         text=True, bufsize=1)
    try:
        def ask(line):
            p.stdin.write(line + "\n")
            p.stdin.flush()
            return p.stdout.readline().rstrip("\n")
        assert ask(f"GRIP\t1\t-20000\t-20000\t14\t40\t2\t3\t{f}") == "AT\t1"
        assert ask(f"GRIP\t2\t-20000\t-19950\t14\t52\t1\t4\t{f}") == "AT\t2"   # (moved to the next row)
        assert ask("HIDE\t3") == "AT\t3"
        assert ask("GRIP\t4\tnot a number") == "AT\t4"                        # ignored, still there
        assert p.poll() is None
        p.stdin.close()
        assert p.wait(timeout=10) == 0
    finally:
        if p.poll() is None:
            p.kill()


def test_the_grip_reaches_the_helper_and_its_news_the_page(tmp_path, monkeypatch):
    """dragpad.grip starts the helper on first use and returns once the grip is in place (with the time it took);
    hide does the same; the helper's clicks, drags and leaving come back as events for the page, its save dialog's
    answer goes to the save, and the drag window closing stops the selection following into it. Under the tests' no-window switch nothing is started."""
    import io
    import shutil
    from digitalcrate import config, dragpad
    lib = tmp_path / "lib"
    lib.mkdir()
    (lib / "a.wav").write_bytes(b"x")
    monkeypatch.setattr(config, "LIB_ROOT", lib)
    monkeypatch.setattr(config, "DATA_DIR", tmp_path / "data")
    monkeypatch.setattr(dragpad, "_PROC", None)
    monkeypatch.setattr(dragpad, "_EVENTS", [])
    monkeypatch.setenv("DIGITALCRATE_NO_DIALOG", "1")
    assert dragpad.grip("a.wav", [0, 0, 14, 40]) == {"alive": False, "off": True}
    assert dragpad._PROC is None
    monkeypatch.delenv("DIGITALCRATE_NO_DIALOG")
    assert "error" in dragpad.grip("../x.wav", [0, 0, 14, 40])
    assert dragpad.hide() == {"alive": False}                                   # (nothing running: nothing to do)

    class Fake:
        stdout = io.StringIO("CLICK\t4\nDONE\t4\ttaken\tLive\nOUT\nSAVED\t/a/b.als\nAT\t99\nCLOSED\n")
    monkeypatch.setattr(dragpad, "_PAD", True)
    dragpad._read(Fake)
    assert dragpad._PAD is False                                                # the drag window closed: no more following
    assert dragpad.events(0) == [{"ev": "click", "i": 4}, {"ev": "drag", "i": 4, "taken": True, "app": "Live"},
                                 {"ev": "out"}]
    assert dragpad.events(0.05) == []
    assert dragpad._SAVED.get_nowait() == "/a/b.als"

    if not shutil.which("swiftc"):
        pytest.skip("no Swift compiler")
    try:
        r = dragpad.grip("a.wav", [-20000, -20000, 14, 40], 2, 7, wait=30)       # (built and started here)
        assert r["alive"] and r["acked"] and r["ms"] >= 0
        r = dragpad.grip("a.wav", [-20000, -19950, 14, 40], 2, 8)
        assert r["alive"] and r["acked"] and r["ms"] < 500
        assert dragpad.hide()["acked"]
    finally:
        if dragpad._PROC is not None:
            dragpad._PROC.kill()
            dragpad._PROC.wait()


def test_a_drum_rack_loop_plays_what_the_page_plays(tmp_path, monkeypatch):
    """The rack's loop has the drum lane's features as the page plays them (stems.rack_hits is rkPlan): swing moves
    every other 16th late, a flam adds a soft grace hit 20 ms before (ringing round from the end when it falls before
    the start), takes go round hit by hit with the loop made long enough for them to line up, humanize is seeded (the
    same file every time, every hit within 12 ms), a pad's tune, trim, decay and choke group are heard, and none of
    swing, humanize and flams changes the loop's length."""
    import soundfile as sf
    from digitalcrate import stems
    lib = tmp_path / "lib"
    (lib / "Percussion").mkdir(parents=True)
    monkeypatch.setattr(stems.C, "LIB_ROOT", lib)
    n = int(0.2 * SR)
    def write(name, amp, length=n):
        y = np.zeros(length, np.float32)
        y[:] = amp * np.sin(2 * np.pi * 200 * np.arange(length) / SR)
        y[0] = amp  # a sharp start, to find it by
        sf.write(lib / "Percussion" / f"{name}.wav", np.stack([y, y]).T, SR, subtype="FLOAT")
    write("a", 0.5); write("b", 0.25); write("long", 0.4, SR); write("c", 0.5, int(0.005 * SR))
    bpm, step = 120, 60 / 120 / 4
    N = int(round(4 * 60 / bpm * SR))

    def render(**kw):
        out = tmp_path / "r.wav"
        beats = stems.rack_loop(dict(dict(stem="rack", n=1, every=1), **kw), bpm, out)
        return beats, sf.read(str(out), dtype="float32")[0][:, 0]

    def onsets(y, thr=0.02):
        on = np.flatnonzero(np.abs(y) > thr)
        return [int(on[0])] + [int(b) for a, b in zip(on, on[1:]) if b - a > int(0.01 * SR)] if len(on) else []

    pad = lambda name, steps, **kw: dict(dict(sample=f"Percussion/{name}.wav", kind="hat", steps=steps), **kw)
    beats, y = render(pads=[pad("a", [0, 3])])
    assert beats == 4 and len(y) == N and onsets(y) == [0, int(round(3 * step * SR))]
    beats, y = render(pads=[pad("a", [0, 3])], swing=0.5)                  # swing: the odd 16th half a step late
    assert beats == 4 and len(y) == N and onsets(y) == [0, int(round(3.5 * step * SR))]
    beats, y = render(pads=[pad("c", [4], flam=[4], vel={"4": 0.5})])     # a flam: the grace hit 20 ms before, softer
    on = onsets(y, 0.01)
    assert beats == 4 and on == [int(round((4 * step - 0.02) * SR)), int(round(4 * step * SR))]
    assert abs(np.abs(y[on[0]:on[0] + 200]).max() - 0.5 * 0.5 * 0.45) < 0.01 and abs(np.abs(y[on[1]:on[1] + 200]).max() - 0.25) < 0.01
    beats, y = render(pads=[pad("c", [0], flam=[0])])                      # (before the start: from the end of the loop)
    assert onsets(y, 0.01)[-1] == N - int(round(0.02 * SR))
    # takes: the pad's own sample, then its take, the loop twice as long so they line up
    beats, y = render(pads=[pad("a", [0], takes=["Percussion/b.wav"])])
    assert beats == 8 and len(y) == 2 * N
    assert abs(np.abs(y[:n]).max() - 0.5) < 0.01 and abs(np.abs(y[N:N + n]).max() - 0.25) < 0.01
    beats, y = render(pads=[pad("a", [0, 4, 8], takes=["Percussion/b.wav"])])   # three hits, two takes: a, b, a | b, a, b
    lv = [round(float(np.abs(y[int(round(k * step * SR)):][:n]).max()), 2) for k in (0, 4, 8, 16, 20, 24)]
    assert beats == 8 and lv == [0.5, 0.25, 0.5, 0.25, 0.5, 0.25]
    lead = np.zeros((2, int(0.03 * SR) + n), np.float32)
    lead[:, int(0.03 * SR):] = 0.25
    sf.write(lib / "Percussion" / "lead.wav", lead.T, SR, subtype="FLOAT")
    assert abs(stems.hit_start(lead, SR) - 0.029) < 0.0005
    _, y = render(pads=[pad("c", [0], takes=["Percussion/lead.wav"])])      # a take plays from its own hit
    assert abs(onsets(y)[-1] - N) < 0.0015 * SR
    beats, y = render(pads=[pad("a", [0, 4], takes=["Percussion/b.wav"], pins={"4": 2})])   # pinned to take 2
    assert beats == 4 and [round(float(np.abs(y[int(round(k * step * SR)):][:n]).max()), 2) for k in (0, 4)] == [0.5, 0.25]
    # humanize: within 12 ms, the same every render, a different seed a different feel
    rack = dict(pads=[pad("a", [0, 4, 8, 12])], human=1, seed=7)
    beats, y1 = render(**rack)
    _, y2 = render(**rack)
    _, y3 = render(**dict(rack, seed=8))
    on = onsets(y1)
    assert beats == 4 and len(y1) == N and np.array_equal(y1, y2) and not np.array_equal(y1, y3)
    assert len(on) == 4 and all(abs(((o - k * step * SR + N / 2) % N) - N / 2) <= 0.012 * SR + 1 for o, k in zip(sorted(on), (0, 4, 8, 12)))
    assert [stems.rack_hits(dict(rack, n=1), k, step) for k in range(16)] == [stems.rack_hits(dict(rack, n=1), k, step) for k in range(16)]
    # tune (tape: an octave up is half as long), trim, decay
    _, y = render(pads=[pad("long", [0])])
    _, yt = render(pads=[pad("long", [0], tune=12)])
    ring = lambda z: int(np.flatnonzero(np.abs(z) > 0.01)[-1])
    assert abs(ring(yt) - ring(y) / 2) < 0.01 * SR
    _, yc = render(pads=[pad("long", [0], start=0.1, end=0.3)])
    assert abs(ring(yc) - 0.2 * SR) < 0.005 * SR
    _, yd = render(pads=[pad("long", [0], decay=0.2)])
    assert ring(yd) < 0.3 * SR and np.abs(yd[int(0.25 * SR):]).max() < 0.02
    # choke: the long hit is cut off by the next one in its group; without the group it rings on
    _, y = render(pads=[pad("long", [0], choke=1), pad("a", [4], choke=1)])
    cut = int(round(4 * step * SR))
    late = lambda z: float(np.abs(z[cut + int(0.25 * SR):cut + int(0.4 * SR)]).max())
    _, y0 = render(pads=[pad("long", [0]), pad("a", [4])])
    assert late(y) < 1e-4 and late(y0) > 0.3


# ---------------------------------------------------------------- saved drum-rack beats

def _beats_db(tmp_path):
    import sqlite3
    from digitalcrate.db import SCHEMA
    con = sqlite3.connect(tmp_path / "beats.sqlite")
    con.executescript(SCHEMA)
    return con


def _beat_rack(samples, hits=((0, 8),), **kw):
    kinds = ["kick", "snare", "hat", "perc", "clap", "tom"]
    pads = [dict(sample=s, name=f"Song {j}", kind=kinds[j % len(kinds)], steps=list(hits[j % len(hits)]), db=0, mute=False)
            for j, s in enumerate(samples)]
    return dict(pads=pads, n=1, every=1, **kw)


def test_a_beat_keeps_every_field_and_overwrites_only_when_asked(tmp_path):
    from digitalcrate import beats
    con = _beats_db(tmp_path)
    pad = dict(sample="Percussion/a.wav", name="A — Song", label="Boom", kind="kick", steps=[0, 6, 16], vel={"6": 0.6},
               flam=[16], pins={"0": 2}, db=-3.5, mute=True, tune=-2, start=0.012, end=0.4, decay=0.3, choke=2,
               takes=["Percussion/a2.wav"], order="shuffle", seed=11)
    rack = dict(pads=[pad, dict(sample="Percussion/b.wav", name="B", kind="snare", steps=[4, 12], db=0, mute=False)],
                n=2, every=2, swing=0.25, human=0.5, seed=7, artist="Some Artist", title="Some Song", _junk=1)
    b = beats.save("Night groove", rack, bpm=92, con=con)
    assert (b["pads"], b["hits"], b["bars"], b["swing"], b["bpm"]) == (2, 5, 2, 0.25, 92)
    got = beats.get("Night groove", con)
    assert got["state"]["pads"][0] == pad and got["state"]["pads"][1]["steps"] == [4, 12]
    assert {k: got["state"][k] for k in ("n", "every", "swing", "human", "seed", "artist", "title")} == \
        dict(n=2, every=2, swing=0.25, human=0.5, seed=7, artist="Some Artist", title="Some Song")
    assert "_junk" not in got["state"] and got["created_at"] and got["updated_at"]
    # the same name again: only with overwrite
    other = _beat_rack(["Percussion/a.wav", "Percussion/b.wav"], hits=((0,),))
    assert beats.save("Night groove", other, con=con) == dict(exists=True, name="Night groove")
    assert beats.get("Night groove", con)["hits"] == 5
    assert beats.save("Night groove", other, bpm=100, overwrite=True, con=con)["hits"] == 2
    assert beats.get("Night groove", con)["bpm"] == 100 and len(beats.kits(con)[0]["beats"]) == 1
    with pytest.raises(ValueError):
        beats.save("  ", other, con=con)
    with pytest.raises(ValueError):
        beats.save("Empty", dict(pads=[]), con=con)


def test_beats_group_by_kit_whatever_the_pad_order(tmp_path):
    from digitalcrate import beats
    con = _beats_db(tmp_path)
    k1 = ["P/kick.wav", "P/snare.wav", "P/hat.wav"]
    beats.save("one", _beat_rack(k1), con=con)
    beats.save("two", _beat_rack(list(reversed(k1))), kit_name="Dusty kit", con=con)   # the same kit, its pads the other way round
    beats.save("three", _beat_rack(["P/kick2.wav", "P/snare.wav"]), con=con)
    beats.save("four", _beat_rack(k1[:1] + k1[1:]), con=con)                           # a new beat on a named kit takes its name
    assert beats.kit_sig(k1) == beats.kit_sig(reversed(k1)) != beats.kit_sig(k1[:2])
    g = beats.kits(con)
    assert [x["kit_name"] for x in g] == ["Dusty kit", ""]
    assert [b["name"] for b in g[0]["beats"]] == ["four", "two", "one"] and g[0]["samples"] == sorted(k1)   # newest first
    assert all(b["kit_name"] == "Dusty kit" for b in g[0]["beats"])
    assert beats.name_kit(g[1]["kit"], "Thin kit", con) == 1 and beats.kits(con)[1]["kit_name"] == "Thin kit"


def test_beats_for_a_kit_exact_first_then_most_shared(tmp_path):
    from digitalcrate import beats
    con = _beats_db(tmp_path)
    beats.save("exact", _beat_rack(["k", "s", "h", "p"]), con=con)
    beats.save("two shared", _beat_rack(["k", "s", "x"]), con=con)
    beats.save("three shared", _beat_rack(["k", "s", "h", "y", "z"]), con=con)
    beats.save("none shared", _beat_rack(["q"]), con=con)
    beats.save("one shared", _beat_rack(["p", "w"]), con=con)
    got = beats.for_kit(["p", "h", "s", "k"], con)
    assert [(g["beats"][0]["name"], g["exact"], g["shared"]) for g in got] == [
        ("exact", True, 4), ("three shared", False, 3), ("two shared", False, 2), ("one shared", False, 1), ("none shared", False, 0)]
    assert [g["shared"] for g in beats.for_kit([], con)] == [0] * 5 and not any(g["exact"] for g in beats.for_kit([], con))


def test_beats_rename_and_delete(tmp_path):
    from digitalcrate import beats
    con = _beats_db(tmp_path)
    beats.save("a", _beat_rack(["k"]), con=con)
    beats.save("b", _beat_rack(["k"]), con=con)
    with pytest.raises(ValueError):
        beats.rename("a", "b", con)
    assert beats.rename("a", "c", con)["name"] == "c" and beats.get("a", con) is None and beats.get("c", con)["pads"] == 1
    assert beats.delete("c", con) == 1 and beats.delete("c", con) == 0
    assert [b["name"] for g in beats.kits(con) for b in g["beats"]] == ["b"]


def als_pointee(tag):
    from digitalcrate.als import pointee
    return pointee(tag)


def test_song_draw_spreads_over_songs():
    """The one-shot and pad dice draw over songs (each its best sample), and songs dealt lately sit out."""
    import numpy as np
    from digitalcrate import stems as SM
    rows = [dict(path=f"s{t}_{j}", track_id=t) for t in range(300) for j in range(10)]
    score = np.array([-(t + j * 0.01) for t in range(300) for j in range(10)], float)
    cand, rng, avoid, songs = np.arange(len(rows)), np.random.default_rng(0), [], []
    for _ in range(200):
        pool, p, k = SM._song_draw(rng, cand, score, rows, avoid)
        assert abs(sum(p) - 1) < 1e-9 and len(pool) == len(rows) and k in pool
        avoid.append(rows[k]["path"])
        songs.append(rows[k]["track_id"])
    assert len(set(songs)) >= 120  # (drawn over samples: ten songs took a quarter of the rolls)
    assert all(rows[k]["path"].endswith("_0") for k in [pool[0]])  # each song offers its best sample
    _, _, k = SM._song_draw(rng, cand, score, rows, [f"s{t}_3" for t in range(300)])  # everything avoided: all back
    assert 0 <= k < len(rows)


def test_a_favorite_layer_keeps_its_part_and_favoriting_it_again_updates_it(tmp_path):
    from digitalcrate import layers as LY
    con = _beats_db(tmp_path)
    part = dict(stem="bass", track=901, bar0=4, n=4, k=1, off=0, ct=-12, db=-3.5, eq=[0, 1, 0], cond=1, artist="A", _c={},
                buf=None, imp=55, cut=[[4, 2, 0], [8, 2, 1]], xf=1)
    a = LY.save("bass", part, source="A — Song", bpm=92, song_key="Am", tags=[" Dark ", "dark", "late night"], con=con)
    assert (a["role"], a["kind"], a["source"], a["bpm"], a["song_key"], a["tags"], a["fav"]) == \
        ("bass", "stem", "A — Song", 92, "Am", ["dark", "late night"], True)
    assert a["part"] == {k: v for k, v in part.items() if k not in ("_c", "buf", "imp")}
    assert a["key"] == 'stem:bass:[901,4,4,1,[[4,2,0],[8,2,1]],1,0]' == LY.layer_key("bass", part)
    b = LY.save("bass", dict(part, db=0, k=1.0), bpm=100, tags=["warm"], name="ignored", con=con)   # the same bars: the same layer
    assert b["id"] == a["id"] and b["part"]["db"] == 0 and b["bpm"] == 100 and b["tags"] == ["dark", "late night", "warm"]
    assert len(LY.layers(con)) == 1
    c = LY.save("bass", dict(part, bar0=8), con=con)                                                  # other bars: another
    assert c["id"] != a["id"] and [x["id"] for x in LY.layers(con)] == [c["id"], a["id"]]
    with pytest.raises(ValueError):
        LY.save("bass", dict(stem="bass"), con=con)
    with pytest.raises(ValueError):
        LY.save("nope", part, con=con)


def test_layers_by_kind_role_order_tags_rename_unfav_and_remove(tmp_path):
    from digitalcrate import layers as LY
    con = _beats_db(tmp_path)
    shot = LY.save("vox", dict(sample="Vocals/a.wav", steps=[0, 8], n=1, every=1, semis=2), key="sample:vox:[\"Vocals/a.wav\"]",
                   tags="Airy, chop", con=con)
    rack = LY.save("rack", dict(stem="rack", pads=[dict(sample="P/k.wav", kind="kick", steps=[8, 0])], n=1), con=con)
    drums = LY.save("drums", dict(track=3, bar0=0, n=2), tags=["chop"], con=con)
    assert (shot["kind"], rack["kind"], drums["kind"]) == ("sample", "rack", "stem")
    assert shot["key"] == 'sample:vox:["Vocals/a.wav"]' and rack["key"] == 'rack:rack:[["P/k.wav",[0,8]]]'
    assert [x["role"] for x in LY.layers(con)] == ["drums", "vox", "rack"]                            # the mixer's order
    assert LY.all_tags(con) == [("chop", 2), ("airy", 1)]
    assert LY.set_tags(shot["id"], ["Breathy", "breathy ", ""], con)["tags"] == ["breathy"]
    assert LY.rename(shot["id"], "  Sigh ", con)["name"] == "Sigh"
    assert LY.unfav(key=shot["key"], con=con) == 1 and [x["role"] for x in LY.layers(con)] == ["drums", "rack"]
    assert len(LY.layers(con, all_=True)) == 3
    again = LY.save("vox", dict(sample="Vocals/a.wav", steps=[4]), key=shot["key"], con=con)          # back, with its name and tags
    assert (again["id"], again["name"], again["tags"], again["fav"], again["part"]["steps"]) == (shot["id"], "Sigh", ["breathy"], True, [4])
    assert LY.unfav(rack["id"], con=con) == 1 and LY.remove(rack["id"], con) == 1 and LY.get(rack["id"], con) is None
    assert LY.clean_tags("a,, B  c ,a") == ["a", "b c"]


def test_a_part_bar_rounds_to_a_quarter():
    from digitalcrate.stems import half_bar
    assert half_bar(4) == 4 and isinstance(half_bar(4.0), int) and half_bar(4.5) == 4.5
    assert half_bar(4.25) == 4.25 and half_bar(4.3) == 4.25 and half_bar(4.9) == 5



def test_stems_for_named_folders(monkeypatch, tmp_path):
    """stems FOLDER...: every mined song under those folders (or those files) that Mashup lacks, never a
    reference-only, unmined or unsteady song, and nothing from a folder that merely starts with the same name."""
    import sqlite3
    from digitalcrate import stems
    a, b = tmp_path / "Singer" / "Album", tmp_path / "Other"
    con = sqlite3.connect(":memory:")
    con.row_factory = sqlite3.Row
    con.executescript("""CREATE TABLE tracks (id INTEGER PRIMARY KEY, path TEXT, artist TEXT, album TEXT, status TEXT,
                                              policy TEXT, tempo_ok INTEGER);
                         CREATE TABLE samples (id INTEGER PRIMARY KEY, track_id INTEGER);""")
    rows = [(1, f"{a}/1.flac", "S", "X", "done", None, 1), (2, f"{a}/cd2/2.flac", "S", "X", "done", None, 1),
            (3, f"{a}/3.flac", "S", "X", "done", None, 0), (4, f"{a}/4.flac", "S", "X", "new", None, 1),
            (5, f"{b}/5.mp3", "O", "Y", "done", None, 1), (6, f"{a}/6.flac", "R", "X", "done", "reference", 1),
            (7, f"{a}/7.flac", "S", "X", "done", None, 1), (8, f"{a} Deluxe/8.flac", "S", "Z", "done", None, 1)]
    con.executemany("INSERT INTO tracks VALUES (?,?,?,?,?,?,?)", rows)
    con.executemany("INSERT INTO samples (track_id) VALUES (?)", [(r[0],) for r in rows])
    monkeypatch.setattr(stems, "library", lambda: {7: {}})
    assert stems.choose_folders(con, [str(a)]) == [1, 2]
    assert stems.choose_folders(con, [str(a), str(b)]) == [5, 1, 2]  # (path order)
    assert stems.choose_folders(con, [f"{b}/5.mp3"]) == [5]
    assert stems.choose_folders(con, [" "]) == []


def test_ingest_keeps_mashup_stems(monkeypatch, tmp_path):
    """A source added by ingest (the scout's add source, the add source box) is mined with its stems kept for Mashup,
    unless mashup=False (ingest --no-mashup)."""
    from digitalcrate import ingest as I, process as P

    class Con:
        def execute(self, q, a=()):
            class R:
                def __iter__(s): return iter([{"id": 1, "policy": None}])
                def fetchone(s): return [0]
            return R()
    (tmp_path / "a.flac").write_bytes(b"")
    monkeypatch.setattr(I, "catalogue", lambda files, meta=None: [1])
    monkeypatch.setattr(I, "connect", lambda: Con())
    got = []
    monkeypatch.setattr(P, "run", lambda *a, **k: got.append(k.get("mashup")))
    I.ingest(str(tmp_path), rebuild=False)
    I.ingest(str(tmp_path), rebuild=False, mashup=False)
    assert got == [True, False]


def test_ingest_takes_several_folders(monkeypatch, tmp_path):
    """ingest FOLDER FOLDER...: the audio files of every target are catalogued together (one mining run, one rebuild),
    a single target still works, and a missing one is an error."""
    from digitalcrate import ingest as I
    for d, names in {"one": ["a.flac", "b.mp3", "notes.txt", "._a.flac"], "two/cd1": ["c.wav"]}.items():
        (tmp_path / d).mkdir(parents=True)
        for n in names:
            (tmp_path / d / n).write_bytes(b"")
    seen = []
    monkeypatch.setattr(I, "catalogue", lambda files, meta=None: seen.append([f.name for f in files]) or [])
    I.ingest([str(tmp_path / "one"), str(tmp_path / "two")])
    assert seen == [["a.flac", "b.mp3"], ["c.wav"]]
    seen.clear()
    I.ingest(str(tmp_path / "two"))
    assert seen == [["c.wav"]]
    with pytest.raises(FileNotFoundError):
        I.ingest([str(tmp_path / "missing")])


def test_saved_mashups_list_names_and_open_one_with_its_state(monkeypatch, tmp_path):
    """The Mashup menu gets names, dates and counts only; a mix's state (readied by as_saved, which measures its parts) comes
    when it's opened, by name. full: every one with its state, as the route answered before."""
    import sqlite3
    from digitalcrate import stems
    def _con():
        c = sqlite3.connect(tmp_path / "t.sqlite"); c.row_factory = sqlite3.Row
        return c
    monkeypatch.setattr(stems, "connect", _con)
    readied = []
    monkeypatch.setattr(stems, "as_saved", lambda st: readied.append(st["bpm"]) or dict(st, ready=True))
    stems.save_mix("older", dict(bpm=90, slots={}))
    stems._db().execute("UPDATE stem_mixes SET updated_at='2020-01-01 00:00:00'").connection.commit()
    stems.save_mix("newer", dict(bpm=120, slots={"a": {}, "b": {}}, snaps=[{}, {}, {}]))
    menu = stems.mixes()
    assert [m["name"] for m in menu] == ["newer", "older"]
    assert all(set(m) == {"name", "updated_at", "tracks", "snaps"} for m in menu)   # (counts, read without the states)
    assert [(m["tracks"], m["snaps"]) for m in menu] == [(2, 3), (0, 0)]
    assert readied == []
    one = stems.mixes("older")
    assert len(one) == 1 and one[0]["state"] == dict(bpm=90, slots={}, ready=True) and readied == [90]
    assert stems.mixes("gone") == []
    assert [m["state"]["bpm"] for m in stems.mixes(full=True)] == [120, 90]


def test_jobs_run_below_the_app(monkeypatch, tmp_path):
    """Jobs the app starts ask for a lower CPU and disk priority (the job sets them itself, as it starts): library
    passes lowest, a mining run just below the app, the rest in between."""
    import os
    import subprocess
    import sys
    from digitalcrate import config as C, serve
    assert serve.priority("stems") == "15,throttle" and serve.priority("process") == "5,utility"
    assert serve.priority("ingest") == serve.priority("ytscout") == "10,utility"
    got = {}

    class P:
        pid = 1

        def __init__(self, cmd, env=None, **k):
            got.update(cmd=cmd, env=env)
    with monkeypatch.context() as m:
        m.setattr(C, "DATA_DIR", tmp_path)
        m.setattr(subprocess, "Popen", P)
        serve.start_job("ingest", ["/music/x"], "x")
    assert got["cmd"][-2:] == ["ingest", "/music/x"] and got["env"]["DC_PRIORITY"] == "10,utility"
    code = ("from digitalcrate.__main__ import _priority; import ctypes, os; _priority('{}'); "
            "print(os.getpriority(os.PRIO_PROCESS, 0), ctypes.CDLL(None).getiopolicy_np(0, 0))")
    run = lambda spec: subprocess.run([sys.executable, "-c", code.format(spec)], capture_output=True, text=True,
                                      cwd=str(C.PROJECT_DIR), env=dict(os.environ, DC_PRIORITY="")).stdout.split()
    assert run("10,utility") == ["10", "4"]                   # IOPOL_UTILITY
    assert run("15,throttle") == ["15", "3"]                  # IOPOL_THROTTLE
    assert run("")[0] == str(os.getpriority(os.PRIO_PROCESS, 0))  # (started by hand: as it was; CI runners start at -10)


def test_taste_serves_the_last_fit_while_it_refits(monkeypatch):
    """The page's taste requests don't wait for a refit (seconds; every listen and every new sample asks for one):
    they get the last fit, and the refit runs in the background for the next request."""
    import sqlite3
    import threading
    import time
    from digitalcrate import taste as T
    con = sqlite3.connect(":memory:", check_same_thread=False)
    con.execute("CREATE TABLE samples (path TEXT)")
    con.executemany("INSERT INTO samples VALUES (?)", [("a",), ("b",)])
    lib = dict(key=(2, 2), durs={}, X=None)
    labels = {"a": (1, 1.0)}
    gate, fits = threading.Event(), []

    def fit(recent_hours, labels=None):
        fits.append(dict(labels))
        if len(fits) > 1:
            gate.wait(10)
        return dict(paths=["a", "b"], score=[len(fits), 0.0], discover=[0.0, 0.0], n_labels=len(labels), n_pos=1)
    monkeypatch.setattr(T, "_FIT", {})
    monkeypatch.setattr(T, "_db", lambda: con)
    monkeypatch.setattr(T, "_library", lambda c: dict(lib, key=tuple(c.execute("SELECT COUNT(*), MAX(rowid) FROM samples").fetchone())))
    monkeypatch.setattr(T, "item_labels", lambda c, r, durs=None: dict(labels))
    monkeypatch.setattr(T, "fit", fit)
    assert T._old_payload(3, wait=False)["score"] == {"a": 1, "b": 0}   # nothing fitted yet: it waits for the first
    labels["b"] = (0, 1.0)                                               # a listen
    t = time.time()
    assert T._old_payload(3, wait=False)["score"]["a"] == 1             # the last fit, at once
    assert time.time() - t < 1 and 3 in T._REFITTING
    for _ in range(100):
        if len(fits) == 2:
            break
        time.sleep(0.05)
    con.execute("INSERT INTO samples VALUES ('c')")                      # and a new sample meanwhile: still the last
    assert T._old_payload(3, wait=False)["score"]["a"] == 1 and len(fits) == 2   # (one refit at a time)
    gate.set()

    def settled():
        for _ in range(100):
            if 3 not in T._REFITTING:
                return
            time.sleep(0.05)
    settled()
    assert T._old_payload(3, wait=False)["score"]["a"] >= 2              # the refit's
    settled()
    assert T._old_payload(3)["score"]["a"] == len(fits) and fits[-1] == labels   # wait=True (why, Taste page): current


def test_shared_taste_model_waits_longer_for_new_samples_than_for_ratings(monkeypatch):
    """While a mining run adds samples, the shared model isn't refitted every MIN_GAP seconds (each refit takes the
    server ~10 s): only the library growing waits SAMPLES_GAP; a rating still counts after MIN_GAP."""
    import threading
    from digitalcrate.reco import live
    started = []
    monkeypatch.setattr(live, "CHECK_EVERY", 0)
    monkeypatch.setattr(live, "_go", lambda: (started.append(1), live._S.update(busy=False)))
    monkeypatch.setattr(threading.Thread, "start", lambda self: self.run())
    key = [((5, 5),) * 5 + ((100, 100),)]
    monkeypatch.setattr(live, "evidence_key", lambda c: key[0])
    live._S.update(fit=object(), key=key[0], busy=False, last=__import__("time").time() - 60, checked=0)
    key[0] = key[0][:5] + ((101, 101),)                                  # a new sample, a minute after the last fit
    live.fitted(con=object())
    assert started == []
    key[0] = ((6, 6),) + key[0][1:]                                      # a rating
    live._S["checked"] = 0
    live.fitted(con=object())
    assert started == [1]


def test_new_samples_answer_is_kept_until_the_library_changes(monkeypatch):
    """Every reload of a page asks for the samples newer than it (scoring their partners takes seconds): the same
    question about the same library is answered from memory."""
    import sqlite3
    from digitalcrate import live as L
    con = sqlite3.connect(":memory:")
    con.execute("CREATE TABLE samples (path TEXT)")
    con.execute("INSERT INTO samples VALUES ('a')")
    made = []
    monkeypatch.setattr(L, "connect", lambda: con)
    monkeypatch.setattr(L, "_new_rows", lambda c, since, known=(): made.append(since) or dict(samples=[since]))
    monkeypatch.setattr(L, "_ROWS", {})
    assert L.new_rows(100) == L.new_rows(100) == dict(samples=[100]) and made == [100]
    L.new_rows(101)
    con.execute("INSERT INTO samples VALUES ('b')")
    L.new_rows(100)
    assert made == [100, 101, 100]


def test_a_skipper_levels_its_loops_by_what_sounds(stems_scratch):
    stems = stems_scratch
    """A sparse loop (one hit a bar) and a dense one (a hit every 16th) at the same whole-bar RMS are brought to the same
    loudness of what sounds, so the hops do not jump; the gain never lifts a peak past 0.95 nor beyond x6."""
    sr = 44100
    bar = int(2.0 * sr)
    hit = np.exp(-np.arange(int(0.05 * sr)) / sr * 60).astype(np.float32)
    dense, sparse = np.zeros(bar, np.float32), np.zeros(bar, np.float32)
    for k in range(16):
        dense[k * bar // 16:k * bar // 16 + len(hit)] = hit
    sparse[:len(hit)] = hit
    dense *= 0.08 / np.sqrt(np.mean(dense ** 2))
    sparse *= 0.08 / np.sqrt(np.mean(sparse ** 2))                                 # the same whole-bar RMS, as render() leaves them
    assert np.abs(sparse).max() > 3 * np.abs(dense).max()                          # but the sparse loop's hit is far louder
    gd, gs = stems.skip_gain(np.stack([dense, dense])), stems.skip_gain(np.stack([sparse, sparse]))
    gate = 10 ** (-50 / 20)
    loud = lambda y, g: np.sqrt(np.mean((y[np.abs(y) > gate] * g) ** 2))
    assert abs(loud(dense, gd) - loud(sparse, gs)) / loud(dense, gd) < 0.05       # the same loudness of what sounds
    assert np.abs(sparse).max() * gs <= 0.95 + 1e-6 and gd <= 6 and gs <= 6
    assert stems.skip_gain(np.zeros((2, 100), np.float32)) <= 6                    # silence: a finite gain
