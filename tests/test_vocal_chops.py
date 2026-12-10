"""A vocal's chops (ableton._vsegs, seg_notes, key_tune, vocal_slices), as the Vocal Chopper proposes them on its
material: cut at its syllables and words from its pitch contour, at most 16 chops in order, each with its sung note
and its tune to the key."""
import json

import numpy as np
import soundfile as sf

from digitalcrate import ableton as A
from digitalcrate import config as C

SR = C.SR
HOP = 256 / (SR // 2)  # (the contour's frame: retune.fast_track's)


def _phrase(notes, secs):
    """A sung phrase: notes [(start s, length s, MIDI note, level, consonant)], each a voice (a few harmonics) with a
    5 ms rise, and a 25 ms noise burst before it where consonant. -> (y (2, N), (hop, f0 a frame, 0 unvoiced))"""
    rng = np.random.default_rng(1)
    N = int(secs * SR)
    y = np.zeros(N, np.float32)
    f0 = np.zeros(int(np.ceil(secs / HOP)), np.float32)
    for t0, ln, note, lvl, cons in notes:
        a, n = int(t0 * SR), int(ln * SR)
        t = np.arange(n) / SR
        hz = 440 * 2 ** ((note - 69) / 12)
        v = sum(np.sin(2 * np.pi * hz * k * t) / k for k in (1, 2, 3))
        env = np.minimum(1, t / 0.005) * np.minimum(1, (ln - t) / 0.02)
        y[a:a + n] += (lvl * 0.4 * v * env).astype(np.float32)
        if cons:
            c = int(0.025 * SR)
            y[max(0, a - c):a] += (lvl * 0.5 * rng.standard_normal(min(c, a))).astype(np.float32)
        f0[int(np.ceil(t0 / HOP)):int((t0 + ln) / HOP)] = hz
    return np.stack([y, y]), (HOP, f0)


# four sung syllables: two apart, then a pair sung legato (no gap in the voice: the onset of the second splits them),
# a rest, one more, and a whisper-quiet one at the end
PHRASE = [(0.25, 0.35, 69.0, 1.0, True), (0.80, 0.30, 72.0, 1.0, True), (1.10, 0.40, 74.0, 1.0, True),
          (1.90, 0.45, 67.0, 1.0, True), (2.70, 0.30, 65.0, 0.003, False)]


def test_a_vocal_is_cut_at_its_gaps_and_onsets():
    y, voice = _phrase(PHRASE, 3.2)
    segs = [(a / SR, e / SR) for a, e in A._segs(y, 16, 0.08, voice)]
    assert len(segs) == 4, segs                                              # the quiet one: silence, dropped
    for (s, e), (t0, ln, *_) in zip(segs, PHRASE):
        assert t0 - A.V_LEAD - 0.01 <= s <= t0 + 0.01, (s, t0)              # on the syllable (or its consonant)
        assert e <= t0 + ln + A.V_TAIL + 0.01, (e, t0 + ln)
    assert segs[1][1] <= segs[2][0] + 1e-6                                   # the legato pair: split at the onset
    assert abs(segs[2][0] - 1.10) < 0.07
    assert segs[2][1] < 1.6 and segs[3][0] > 1.7                             # nothing of the rest is in a chop
    assert all(a < b for a, b in segs) and all(segs[i][1] <= segs[i + 1][0] for i in range(3))


def test_without_a_contour_a_vocal_is_cut_at_its_onsets():
    y, _ = _phrase(PHRASE, 3.2)
    segs = [(a / SR, e / SR) for a, e in A._segs(y, 16, 0.08, None)]
    assert 3 <= len(segs) <= 16 and all(segs[i][1] <= segs[i + 1][0] for i in range(len(segs) - 1))
    assert any(abs(s - 1.9) < 0.06 for s, _ in segs)                         # a syllable after the rest starts a chop
    assert all(e - s < 1.0 for s, e in segs)                                 # each cut short after its sound


def test_at_most_sixteen_chops_in_order():
    notes = [(0.1 + 0.3 * k, 0.18 + 0.04 * (k % 3), 60.0 + k % 7, 1.0, True) for k in range(30)]
    y, voice = _phrase(notes, 9.5)
    segs = A._segs(y, 16, 0.08, voice)
    assert len(segs) == 16
    assert all(segs[i][1] <= segs[i + 1][0] for i in range(15)) and all(a < e for a, e in segs)
    assert segs[0][0] / SR < 0.11 and segs[-1][1] / SR > notes[-1][0]       # first to last, merged, not dropped


def test_each_chop_has_its_sung_note_and_its_tune_to_the_key():
    detuned = [(t0, ln, note + d, lvl, c) for (t0, ln, note, lvl, c), d in zip(PHRASE, (0.3, -0.2, 0.45, 0.0, 0))]
    y, voice = _phrase(detuned, 3.2)
    segs = A._segs(y, 16, 0.08, voice)
    notes = A.seg_notes(segs, voice)
    assert np.allclose(notes, [69.3, 71.8, 74.45, 67.0], atol=0.02), notes
    assert [A.key_tune(x, "C") for x in notes] == [-0.3, 0.2, -0.45, 0.0]    # A, C, D, G: in C major
    assert A.key_tune(70.4, "C") == 0.6                                      # B♭ +40¢ -> B, the nearer of A and B
    assert A.key_tune(70.4, "Gm") == -0.4                                    # -> B♭, in G minor
    assert A.key_tune(61.0, "C") == -1.0                                     # C♯: between C and D, the lower
    assert A.key_tune(64.2, "F#") == 0.8 and A.key_tune(64.2, "F# minor") == -0.2     # E: E♯ in F♯ major, E in F♯ minor
    assert A.key_tune(None, "C") is None and A.key_tune(60.2, "") is None and A.key_tune(60.2, "nope") is None


def test_a_library_vocal_is_chopped_with_its_own_contour():
    y, _ = _phrase(PHRASE, 3.2)
    rel = "Vocals/Phrase/phrase_test.wav"
    (C.LIB_ROOT / rel).parent.mkdir(parents=True, exist_ok=True)
    sf.write(str(C.LIB_ROOT / rel), y.T, SR)
    r = A.vocal_slices(rel, key="C")
    assert r["by"] == "voice" and not r["pending"] and r["path"] == rel
    assert len(r["slices"]) == 4 and all(abs(s - t0) < 0.15 for (s, _), (t0, *_) in zip(r["slices"], PHRASE))
    assert np.allclose(r["notes"], [69, 72, 74, 67], atol=0.25), r["notes"]  # (pYIN on the audio itself)
    assert all(abs(t) <= 0.5 for t in r["tunes"])                           # each moved to its nearest C major note
    assert len(list((C.DATA_DIR / "chops").glob("f0-*.npy"))) >= 1          # the contour kept: tracked once
    assert A.vocal_slices(rel, key="C") == r


def test_a_songs_vocal_bars_are_cut_out_and_chopped(stems_scratch, monkeypatch):
    from digitalcrate.mix import render as R
    stems = stems_scratch
    bpm, nb = 60.0, 4
    bar = 240.0 / bpm
    one, _ = _phrase(PHRASE, bar)                                            # the phrase once a bar
    d = stems.DIR / "t7"
    d.mkdir(parents=True)
    sf.write(str(d / "vocals.flac"), np.tile(one, nb).T, SR, format="FLAC", subtype="PCM_16")
    (d / "meta.json").write_text(json.dumps(dict(track=7, artist="Singer", title="Song", bpm=bpm, pc=0, scale="major",
                                                 bars=[round(b * bar, 4) for b in range(nb + 1)], stems=["vocals"],
                                                 level={}, act={"vocals": [1.0] * nb})))
    started = []
    monkeypatch.setattr(R, "contour_start", lambda t, stem="vocals": started.append(t) or True)
    r = A.vocal_slices(track=7, bar0=1, bars=2, key="C")                     # its contour not tracked yet
    assert started == [7] and r["pending"] and r["by"] == "onsets" and set(r["tunes"]) == {None}
    assert r["path"] == "_data/chops/t7-vocals-1-2.wav" and (C.LIB_ROOT / r["path"]).exists()
    assert [r["bpm"], r["bars"], r["artist"], r["title"]] == [60.0, 2, "Singer", "Song"]
    assert abs(sf.info(str(C.LIB_ROOT / r["path"])).duration - 2 * bar) < 0.01
    R.contour(7)                                                             # (tracked: as the background job does)
    r = A.vocal_slices(track=7, bar0=1, bars=2, key="C")
    assert r["by"] == "voice" and not r["pending"] and len(r["slices"]) == 8  # four a bar, two bars
    assert all(abs(s - (k // 4) * bar - PHRASE[k % 4][0]) < 0.15 for k, (s, _) in enumerate(r["slices"]))
    assert np.allclose(r["notes"], [69, 72, 74, 67] * 2, atol=0.25)
