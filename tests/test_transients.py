"""Transients (Live's Transient Envelope) on the server: the hits, the fade after each, the Live clip's own envelope."""
import numpy as np
import pytest

from digitalcrate import als
from digitalcrate.mix import strip
from digitalcrate.mix.render import clean_tenv, tenv_gain, transient_hits, transients_loop

SR = 44100


def _loop():
    """Two seconds of a quiet hum with a hit every quarter second, 300 frames in."""
    x = 0.01 * np.sin(2 * np.pi * 110 * np.arange(2 * SR) / SR)
    i = np.arange(2000)
    for k in range(8):
        x[k * SR // 4 + 300 + i] += 0.8 * np.exp(-i / 300) * np.sin(i * 0.7)
    return np.stack([x, x]).astype(np.float32)


def test_the_hits_are_where_they_are():
    hits = transient_hits(_loop(), SR)
    assert len(hits) == 8
    assert all(abs(h - (k * SR // 4 + 300)) < 0.002 * SR for k, h in enumerate(hits))


def test_the_fade_after_each_hit():
    y = _loop()
    hits = transient_hits(y, SR)
    at = SR // 4 + 300
    g0, g50, g99 = (tenv_gain(y.shape[1], SR, hits, v) for v in (0, 50, 99))
    assert g0[at + 10] > 0.9 and g0[at + int(0.03 * SR)] < 1e-3          # 0: clicks on the hits
    assert 0.5 < g50[at + int(0.03 * SR)] < 0.9                           # 50: a tenth of a second or so
    assert g99[at + int(0.03 * SR)] > 0.98
    assert g0[:hits[0]].max() < 1e-3                                       # before the first hit: the last one's fade
    out = transients_loop(y, SR, 0)
    assert out.shape == y.shape and np.abs(out[:, at + int(0.03 * SR):at + int(0.2 * SR)]).max() < 1e-4   # (the hum between hits: gone)
    assert np.array_equal(tenv_gain(100, SR, [], 0), np.ones(100, dtype=np.float32))   # no hits: as it is


def test_clean_tenv():
    assert [clean_tenv(v) for v in (None, "", 40.4, -3, 250, "77")] == [100, 100, 40, 0, 100, 77]


def test_transients_change_the_audio_in_the_strip():
    a = dict(stem="drums", track=1, bar0=0, n=4)
    assert strip.same_audio(a, dict(a))
    assert not strip.same_audio(a, dict(a, tenv=50))
    assert strip.same_audio(dict(a, tenv=100), a) and strip.part_sig(dict(a, tenv=100)) == strip.part_sig(a)
    assert strip.part_sig(dict(a, tenv=20)) != strip.part_sig(a)


def test_the_live_clip_carries_the_transient_envelope(tmp_path):
    import soundfile as sf
    f = tmp_path / "loop.wav"
    sf.write(str(f), _loop().T, SR)
    c = dict(file=f, beats=4, gain=1.0)
    env = lambda c: als._clip(1, c, 0, True, 0, 4).find("TransientEnvelope").get("Value")
    assert env(c) == "100" and env(dict(c, tenv=35)) == "35"
    assert als._clip(1, dict(c, tenv=35), 0, True, 0, 4).find("WarpMode").get("Value") == str(als.WARP["beats"])


def test_the_ableton_export_carries_transients(tmp_path, monkeypatch, stems_scratch):
    """With Live devices, the part is the plain render and its clips carry Live's own Transient Envelope (Beats);
    with effects rendered, the envelope is in the audio and the clip's is off. Tracks without it: 100."""
    import soundfile as sf
    from test_units import _live_set, _mash_env
    stems, part, (A, B, C) = _mash_env(stems_scratch, tmp_path, monkeypatch)
    dest = tmp_path / "ableton" / "Mashups" / "Unit transients"
    A["slots"]["drums"]["tenv"] = 30
    r = stems.export("Unit transients", 100, "C", [A], reveal=False, layout="both")
    ls = _live_set(dest / r["als"])
    tr = {t.find("Name/EffectiveName").get("Value").split(" ")[0]: t for t in ls.find("Tracks") if t.tag == "AudioTrack"}
    envs = lambda t: {c.find("TransientEnvelope").get("Value") for c in t.iter("AudioClip")}
    assert envs(tr["Drums"]) == {"30"} and envs(tr["Other"]) == {"100"}
    assert {c.find("WarpMode").get("Value") for c in tr["Drums"].iter("AudioClip")} == {"0"}
    (drums,) = (dest / "Parts").glob("Drums*")
    assert "-t30" not in drums.name
    r = stems.export("Unit transients", 100, "C", [A], reveal=False, effects="rendered")
    ls = _live_set(dest / r["als"])
    assert {c.find("TransientEnvelope").get("Value") for c in ls.iter("AudioClip")} == {"100"}
    f = max((dest / "Parts").glob("Drums*"), key=lambda q: q.stat().st_mtime)
    y, plain = sf.read(str(f))[0], sf.read(str(drums))[0]
    assert len(y) == len(plain) and (y ** 2).sum() < 0.9 * (plain ** 2).sum()


def test_a_step_slicer_shapes_each_layer_before_its_chops(tmp_path, monkeypatch, stems_scratch):
    """Transients on a Step Slicer: each layer's whole loop, level-matched, is shaped (transients_loop) before its chops
    are cut, so one layer all through is that layer shaped; the play strip's render is its own file, and 100 (or none)
    renders as before."""
    import soundfile as sf
    from digitalcrate.mix.render import transients_loop
    from test_units import _skip_env
    stems, part, wavs, made, bpm = _skip_env(tmp_path, monkeypatch, stems_scratch)
    lv = {k: v * stems.skip_gain(v) for k, v in wavs.items()}
    out = tmp_path / "skip.wav"
    stems.skip_loop(dict(part, tenv=0), bpm, out)
    y = sf.read(str(out), dtype="float32")[0].T
    assert np.allclose(y, transients_loop(lv[1].astype(np.float32), SR, 0), atol=1e-5)
    assert (y ** 2).sum() < (lv[1] ** 2).sum()
    f0 = stems.skip_render(part, bpm)
    assert stems.skip_render(dict(part, tenv=100), bpm) == f0                     # (off: the same file)
    assert stems.skip_render(dict(part, tenv=30), bpm) != f0
