"""A Vocal Chopper's clean vocals (mix/vclean.py: the lead alone, its reverb off): made once a song in the background
the first time a chopper deals it, the stem as it is played until then; kept and used again; a slot's clean False plays
the stem as it is; the material's cuts stay where they were, so a chop keeps its place; the play strip's render and the
Live set's chops play what the page plays; the de-reverb model shortens a reverb's tail (--slow: loads the model)."""
import threading
import time

import numpy as np
import pytest

from conftest import SR
from test_units import _fake_stem_song

BPM = 120


def _syllables(dur, on=0.3, every=1.0, hz=220.0):
    """A line of sung-like syllables (six harmonics, a little vibrato), on seconds of every every, silence between."""
    t = np.arange(int(dur * SR)) / SR
    f = hz * 2 ** (0.15 * np.sin(2 * np.pi * 5.5 * t) / 12)
    y = 0.25 * sum(np.sin(h * 2 * np.pi * np.cumsum(f) / SR) / h for h in range(1, 7))
    gate = (t % every) < on
    env = np.convolve(gate.astype(float), np.ones(int(0.01 * SR)) / int(0.01 * SR), "same")   # (10 ms fades)
    return (y * env).astype(np.float32)


@pytest.fixture
def song(tmp_path, stems_scratch, monkeypatch):
    """A prepared song whose vocals are syllables with silences between, and a stand-in for the models that waits for a
    gate (and counts its calls) and writes the stem upside down as its clean vocals (same level, same silences)."""
    import soundfile as sf
    stems = stems_scratch
    _fake_stem_song(tmp_path, 1, BPM, 0, "minor", 0)
    d = stems.DIR / "t1"
    v = _syllables(24 * 2.0)
    sf.write(str(d / "vocals.flac"), np.stack([v, v]).T, SR, format="FLAC", subtype="PCM_16")
    for s in ("_VC_BUSY", "_VC_FAILED"):
        getattr(stems, s).clear()
    gate, calls = threading.Event(), []

    def fake(track):
        calls.append(track)
        gate.wait(10)
        y, sr = sf.read(str(stems.DIR / f"t{int(track)}" / "vocals.flac"), dtype="float32", always_2d=True)
        sf.write(str(stems.vclean_file(track)), -y, sr, format="FLAC", subtype="PCM_16")
    monkeypatch.setattr(stems, "vclean_make", fake)
    stems.gate, stems.calls = gate, calls
    yield stems
    gate.set()
    _wait(stems)
    for s in ("_VC_BUSY", "_VC_FAILED"):
        getattr(stems, s).clear()


def _wait(stems):
    for _ in range(200):
        if not stems._VC_BUSY:
            return
        time.sleep(0.05)
    raise AssertionError("the clean vocals were never made")


def _read(f):
    import soundfile as sf
    y, _ = sf.read(str(f), dtype="float32", always_2d=True)
    return y.T


LOOPS = [dict(track=1, bar0=4, n=2, k=1)]


def test_a_songs_clean_vocals_are_made_once_in_the_background_and_used_from_then_on(song):
    stems = song
    t0 = time.time()
    m0 = stems.material(LOOPS, 2, 16, BPM)
    assert time.time() - t0 < 5 and stems.calls == [1] and stems.vclean_pending(LOOPS)   # (the stand-in still waits)
    assert m0["file"] == stems.material(LOOPS, 2, 16, BPM, clean=False)["file"]            # meanwhile: the stem as it is
    stems.gate.set()
    _wait(stems)
    assert stems.vclean_ready(1) and not stems.vclean_pending(LOOPS)
    m1 = stems.material(LOOPS, 2, 16, BPM)
    assert m1["file"] != m0["file"]
    # the clean vocals, cut where the stem is silent: the same bits, the same length, the same places
    assert m1["bits"] == m0["bits"] and m1["M"] == m0["M"]
    np.testing.assert_allclose(_read(m1["file"]), -_read(m0["file"]), atol=2e-3)
    # made once: asked again, by the material or by hand, nothing is made
    assert stems.material(LOOPS, 2, 16, BPM)["file"] == m1["file"]
    assert stems.vclean_start(1) is False and stems.calls == [1]


def test_clean_false_plays_the_stem_as_it_is_and_starts_nothing(song):
    stems = song
    m = stems.material(LOOPS, 2, 16, BPM, clean=False)
    assert stems.calls == [] and not stems.vclean_pending(LOOPS, False)
    stems.vclean_start(1)
    stems.gate.set()
    _wait(stems)
    assert stems.vclean_ready(1)
    assert stems.material(LOOPS, 2, 16, BPM, clean=False)["file"] == m["file"]   # (ready, and still the stem as it is)


def test_the_play_strip_and_the_live_set_play_the_material_the_page_plays(song, tmp_path):
    """skip_render (the play strip, a bounce, the Live set's audio) names its file by the songs it plays clean, resolved
    once; chop_plan (the Live set's chops) reads the slot's clean as material does."""
    stems = song
    part = {"stem": "skip", "from": "vocals", "loops": LOOPS, "seq": [0, -1, -1, -1] * 8, "res": 16, "n": 2,
            "tune": {"off": True}, "key": "Am"}
    before = stems.skip_render(part, BPM)
    stems.gate.set()
    _wait(stems)
    on, off = stems.skip_render(part, BPM), stems.skip_render(dict(part, clean=False), BPM)
    assert on != before and off == before                     # (the clean render once they are made; off: as before)
    a, b = _read(on), _read(off)
    assert np.abs(b).max() > 0.01
    np.testing.assert_allclose(a, -b, atol=3e-3)              # (each hit plays the same spot of the clean vocals)
    pl, pl0 = stems.chop_plan(part, BPM), stems.chop_plan(dict(part, clean=False), BPM)
    assert pl["meta"]["sig"] != pl0["meta"]["sig"] and pl["meta"]["file"] == stems.material(LOOPS, 2, 16, BPM)["file"]


def test_a_song_that_cannot_be_cleaned_plays_as_it_is_and_is_not_asked_again(song, monkeypatch):
    stems = song
    calls = []
    monkeypatch.setattr(stems, "vclean_make", lambda t: (calls.append(t), (_ for _ in ()).throw(RuntimeError("no model")))[0])
    m = stems.material(LOOPS, 2, 16, BPM)
    _wait(stems)
    assert stems.material(LOOPS, 2, 16, BPM)["file"] == m["file"] and calls == [1]
    assert stems.vclean_start(1) is False


def test_a_stage_that_takes_all_of_a_sung_stretch_gives_it_back_and_keeps_what_it_took_elsewhere():
    """vclean_keep: a karaoke model that hears no lead in a stretch (all of it gone) leaves it as it was; where it took
    only part of the voice (a harmony, a tail 25 dB down), its output stands."""
    from digitalcrate.mix.vclean import vclean_keep
    x = np.stack([_syllables(6.0, on=0.8, every=1.5)] * 2)
    y = x * 0.7                                          # (a harmony out: 3 dB less)
    a, b = int(3.0 * SR), int(3.8 * SR)
    y[:, a:b] = 0                                        # (the third syllable: all of it taken)
    z = vclean_keep(x, y)
    np.testing.assert_allclose(z[:, a + int(0.25 * SR):b - int(0.25 * SR)], x[:, a + int(0.25 * SR):b - int(0.25 * SR)], atol=1e-6)
    np.testing.assert_allclose(z[:, :int(2.5 * SR)], y[:, :int(2.5 * SR)], atol=1e-6)
    q = x.copy()
    t = _syllables(0.5)
    q[:, int(0.9 * SR):int(0.9 * SR) + len(t)] = 0.05 * t   # (a quiet tail, 26 dB down, then taken off)
    assert np.array_equal(vclean_keep(q, x), x)


def test_a_softened_stage_keeps_its_steady_cut_loses_its_flicker_and_leaves_the_top_alone():
    """vclean_soft: a stage whose mask is steady (half the level) passes as it is under 6 kHz; one whose mask flickers
    frame to frame (the hiss and aliasing heard on the de-reverb) comes out far steadier; above 6 kHz the input stands."""
    import scipy.signal as ss
    from digitalcrate.mix.vclean import vclean_soft
    rng = np.random.default_rng(3)
    x = (0.1 * rng.standard_normal((2, 4 * SR))).astype(np.float32)   # (broadband, like breath and sibilance)

    def band(z, lo, hi):
        f, _, Z = ss.stft(z.mean(0), SR, nperseg=2048, noverlap=1536)
        return np.abs(Z[(f > lo) & (f < hi)])

    def flicker(z):   # (the frame-to-frame change of its mask on x, 1-5 kHz)
        R = band(z, 1000, 5000) / (band(x, 1000, 5000) + 1e-9)
        return float(np.abs(np.diff(R, axis=1)).mean())
    half = vclean_soft(x, x * 0.5)
    r = band(half, 500, 5000).sum() / band(x, 500, 5000).sum()
    assert 0.45 < r < 0.55
    f, t, X = ss.stft(x, SR, nperseg=2048, noverlap=1536)
    M = (rng.random(X.shape[1:]) > 0.5).astype(np.float32)              # (a mask flickering on and off, bin by bin)
    y = ss.istft(X * M[None], SR, nperseg=2048, noverlap=1536)[1][:, :x.shape[1]].astype(np.float32)
    z = vclean_soft(x, y)
    assert flicker(z) < 0.5 * flicker(y), (flicker(z), flicker(y))
    np.testing.assert_allclose(band(z, 7000, 20000), band(x, 7000, 20000), rtol=1e-3, atol=1e-4)


@pytest.mark.slow
def test_the_dereverb_model_shortens_a_reverb_tail(tmp_path):
    """A dry sung line through a synthetic room (decaying noise, 1.2 s to -60 dB, each side its own) has a long tail
    after each syllable; the de-reverb model (config.VCLEAN_MODELS' last) takes most of it off."""
    import soundfile as sf
    from digitalcrate import config as C, models
    dry = _syllables(8.0, on=0.4, every=1.6)
    rng = np.random.default_rng(1)
    t = np.arange(int(1.5 * SR)) / SR
    ir = [rng.standard_normal(len(t)) * 10 ** (-3 * t / 1.2) for _ in range(2)]
    for h in ir:
        h[0] = 0
        h *= 0.6 / np.sqrt(np.sum(h ** 2))
        h[0] = 1.0
    wet = np.stack([np.convolve(dry, h)[:len(dry)] for h in ir]).astype(np.float32)
    wet *= 0.5 / np.abs(wet).max()
    f = tmp_path / "wet.wav"
    sf.write(str(f), wet.T, SR, subtype="FLOAT")
    model, stem, _ = C.VCLEAN_MODELS[-1]
    out = models.separator_stem(f, wet.shape[1], model, stem)

    def tail(y):   # (dB: the 300 ms after each syllable against the syllable)
        m = (y.mean(0) ** 2).astype(np.float64)
        r = []
        for k in range(5):
            a, b = int(k * 1.6 * SR + 0.05 * SR), int((k * 1.6 + 0.4) * SR)
            r.append(10 * np.log10(m[b + int(0.05 * SR):b + int(0.35 * SR)].mean() / m[a:b].mean()))
        return float(np.mean(r))
    assert tail(out) < tail(wet) - 6, (tail(wet), tail(out))
    from digitalcrate.mix.vclean import vclean_soft
    soft = vclean_soft(wet, out)                          # (as the clean vocals take it: smoothed, under 6 kHz)
    assert tail(soft) < tail(wet) - 6, (tail(wet), tail(soft))
    assert abs(10 * np.log10((out ** 2).mean() / (wet ** 2).mean())) < 6   # (the voice itself kept)


def test_the_tests_songs_never_reach_the_models(tmp_path, stems_scratch):
    """conftest sets DIGITALCRATE_NO_VCLEAN: a song a test deals to a chopper fails to clean at once (played as it is),
    no models loaded, nothing downloaded."""
    import os
    stems = stems_scratch
    assert os.environ.get("DIGITALCRATE_NO_VCLEAN")
    _fake_stem_song(tmp_path, 2, BPM, 0, "minor", 0)
    stems._VC_FAILED.discard(2)
    assert stems.vclean_start(2) is True
    _wait(stems)
    assert 2 in stems._VC_FAILED and not stems.vclean_ready(2)
    stems._VC_FAILED.discard(2)
