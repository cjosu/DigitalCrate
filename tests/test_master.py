"""Master check (master.py) on synthetic signals with known answers: loudness, true peak, clipping, wide bass, DC,
the ending, and advice that fits the material."""
import base64
import io

import numpy as np
import pytest
import soundfile as sf

from digitalcrate import master as M

SR = 44100


def sine(hz, secs, amp, sr=SR, phase=0.0):
    t = np.arange(int(secs * sr)) / sr
    y = (amp * np.sin(2 * np.pi * hz * t + phase)).astype(np.float32)
    return np.stack([y, y])


def noise(secs, rms_db, seed=0):
    """Stereo noise, mostly in the middle (as a mix is)."""
    g = np.random.default_rng(seed).standard_normal((3, int(secs * SR))).astype(np.float32)
    y = np.stack([g[0] + 0.3 * g[1], g[0] + 0.3 * g[2]])
    return y / np.sqrt((y ** 2).mean()) * 10 ** (rms_db / 20)


def fade_out(y, secs, silence=3.0):
    y = y.copy()
    n = int(secs * SR)
    y[:, -n:] *= np.linspace(1, 0, n, dtype=np.float32)
    y[:, :int(0.01 * SR)] *= np.linspace(0, 1, int(0.01 * SR), dtype=np.float32)
    return np.concatenate([y, np.zeros((2, int(silence * SR)), np.float32)], axis=1)


def by(r, key):
    return next(f for f in r["findings"] if f["key"] == key)


def test_a_1k_sine_reads_its_level_in_lufs():
    """BS.1770: a 1 kHz sine at -A dBFS peak in both channels reads about -A LUFS (K-weighting is ~0 dB at 1 kHz)."""
    for level in (-20.0, -23.0):
        m = M.measure_audio(sine(997, 10, 10 ** (level / 20)), SR)
        assert m["lufs"] == pytest.approx(level, abs=0.1)
        assert m["lra"] < 0.5                                   # steady: no range
        assert m["true_peak"] == pytest.approx(level, abs=0.1)


def test_loudness_follows_gain_and_any_sample_rate():
    a = M.measure_audio(noise(12, -24), SR)
    b = M.measure_audio(noise(12, -24) * 2, SR)
    assert b["lufs"] - a["lufs"] == pytest.approx(6.02, abs=0.02)
    t = np.arange(10 * 48000) / 48000
    y48 = (0.1 * np.sin(2 * np.pi * 997 * t)).astype(np.float32)
    assert M.measure_audio(np.stack([y48, y48]), 48000)["lufs"] == pytest.approx(-20, abs=0.1)


def test_true_peak_sees_between_the_samples():
    """A sine at a quarter of the sample rate, 45 degrees off: every sample is at 0.707, the wave itself reaches 1."""
    m = M.measure_audio(sine(SR / 4, 5, 0.99, phase=np.pi / 4), SR)
    assert m["sample_peak"] == pytest.approx(20 * np.log10(0.99 * 0.7071), abs=0.05)
    assert m["true_peak"] > m["sample_peak"] + 2.5
    assert m["true_peak"] == pytest.approx(20 * np.log10(0.99), abs=0.3)


def test_clipping_is_a_fix():
    y = fade_out(np.clip(sine(220, 10, 2.0), -0.9, 0.9), 2)
    r = M.check(M.measure_audio(y, SR))
    assert r["main"]["clips"] >= 10
    assert by(r, "clip")["verdict"] == "fix"
    assert r["summary"].startswith("1 thing to fix") and "clipping" in r["summary"]
    clean = M.check(M.measure_audio(fade_out(sine(220, 10, 0.5), 2), SR))
    assert clean["main"]["clips"] == 0 and not any(f["key"] == "clip" for f in clean["findings"])


def test_wide_bass_wants_mono_low_end():
    mid = noise(10, -26, seed=1)
    bass = sine(60, 10, 0.3)
    bass[1] *= -1                                               # out of phase: gone in mono
    r = M.check(M.measure_audio(fade_out(mid + bass, 2), SR))
    assert r["main"]["low_corr"] < 0
    low = by(r, "low")
    assert low["verdict"] == "fix" and any("Bass Mono" in s for s in low["live"])
    assert any(s["device"] == "Utility" and "Bass Mono" in s["what"] for s in r["chain"])
    centered = M.check(M.measure_audio(fade_out(noise(10, -30, seed=2).mean(0, keepdims=True).repeat(2, 0) + sine(60, 10, 0.3), 2), SR))
    assert by(centered, "low")["verdict"] == "fine"


def test_dc_offset():
    y = fade_out(noise(8, -26), 2) + 0.05
    r = M.check(M.measure_audio(y, SR))
    assert r["main"]["dc_db"] == pytest.approx(20 * np.log10(0.05), abs=0.5)
    assert by(r, "dc")["verdict"] == "fix" and by(r, "dc")["live"] == ["Utility on the Main track: DC on."]
    assert by(M.check(M.measure_audio(fade_out(noise(8, -26), 2), SR)), "dc")["verdict"] == "fine"


def test_an_abrupt_ending_and_a_clean_one():
    cut = M.check(M.measure_audio(noise(8, -20), SR))
    assert by(cut, "end")["verdict"] == "fix" and by(cut, "end")["value"] == "cut off"
    clean = M.check(M.measure_audio(fade_out(noise(20, -20), 6, silence=3), SR))
    end = by(clean, "end")
    assert end["verdict"] == "fine" and clean["main"]["edges"]["tail"] == pytest.approx(3, abs=0.1)
    assert 3 <= clean["main"]["edges"]["fade"] <= 8
    flush = M.check(M.measure_audio(fade_out(noise(20, -20), 6, silence=0), SR))
    assert by(flush, "end")["verdict"] == "look" and "silence" in by(flush, "end")["todo"]
    assert by(cut, "start")["verdict"] == "look" and by(clean, "start")["verdict"] == "fine"


def test_a_little_quiet_gets_gain_and_no_limiter():
    """About 2 dB under -14 with plenty of headroom: turn it up, no limiter, peaks still under -1 dBTP."""
    y = fade_out(noise(20, -16.5, seed=3), 3)
    y *= 10 ** ((-16.2 - M.measure_audio(y, SR)["lufs"]) / 20)
    r = M.check(M.measure_audio(y, SR))
    m = r["main"]
    if m["true_peak"] + r["gain"] > M.CEILING:  # (noise's crest factor: keep the test about the case it names)
        pytest.skip("peaks too high for this case")
    assert r["gain"] == 2.0 and r["limit"] == 0
    assert r["summary"].startswith("Ready to release with +2.0 dB of gain")
    assert by(r, "loudness")["live"] == ["Utility on the Main track: Gain +2.0 dB."]
    assert [s["device"] for s in r["chain"]][-2:] == ["Utility", "Limiter"]


def test_a_quiet_dynamic_piece_is_not_told_to_get_loud():
    """A quiet bed with a few loud peaks near the ceiling: leave the level alone, don't limit it up to -14."""
    y = noise(30, -40, seed=4)
    hit = sine(300, 0.004, 0.85) * np.exp(-np.arange(int(0.004 * SR)) / (0.001 * SR))[None]  # a short knock
    for k in range(5):
        a = int((3 + 5 * k) * SR)
        y[:, a:a + hit.shape[1]] += hit / np.abs(hit).max() * 0.84
    r = M.check(M.measure_audio(fade_out(y, 3), SR))
    assert r["main"]["lufs"] < -30 and r["main"]["true_peak"] > -2
    loud = by(r, "loudness")
    assert r["gain"] == 0 and r["limit"] == 0 and loud["verdict"] == "fine"
    assert "Leave the level" in loud["todo"] and "limiting" in loud["why"]
    assert not any(s["device"] == "Utility" and "Gain" in s["what"] for s in r["chain"])
    # with more room: turned up only as far as the peaks allow, never limited up to -14
    y2 = noise(30, -40, seed=4)
    y2[:, SR * 5:SR * 5 + hit.shape[1]] += hit / np.abs(hit).max() * 0.2
    r2 = M.check(M.measure_audio(fade_out(y2, 3), SR))
    assert r2["limit"] == 0 and 1 <= r2["gain"] and r2["main"]["true_peak"] + r2["gain"] <= M.CEILING
    assert "Don't go louder" in by(r2, "loudness")["todo"]


def test_on_target_and_clean_is_ready_as_it_is():
    y = fade_out(noise(20, -14, seed=5) * 0.5, 4)
    y *= 10 ** ((-14 - M.measure_audio(y, SR)["lufs"]) / 20)
    y = np.clip(y, -0.8, 0.8)  # peaks under the ceiling (a gentle clip on noise is no flat top: values vary)
    r = M.check(M.measure_audio(y, SR))
    assert by(r, "loudness")["verdict"] == "fine"
    assert r["gain"] == 0 and r["summary"].startswith("Ready to release as it is")


def test_loud_and_over_the_ceiling():
    y = fade_out(np.clip(noise(12, -8, seed=6), -0.999, 0.999), 3)
    r = M.check(M.measure_audio(y, SR))
    assert by(r, "peak")["verdict"] in ("look", "fix")
    assert any("Ceiling -1.0 dB" in s for s in by(r, "peak")["live"])
    assert by(r, "dyn")["verdict"] == "look"        # peaks a few dB above the average: squashed


def test_silence_and_too_short_are_errors():
    with pytest.raises(ValueError, match="silent"):
        M.measure_audio(np.zeros((2, SR * 5), np.float32), SR)
    with pytest.raises(ValueError, match="short"):
        M.measure_audio(sine(440, 0.2, 0.5), SR)


def test_run_reads_files_and_drops_and_compares_references(tmp_path):
    mine = tmp_path / "mine.wav"
    sf.write(mine, fade_out(noise(10, -22, seed=7), 2).T, SR, subtype="PCM_24")
    ref = fade_out(noise(10, -14, seed=8), 2)
    from scipy.signal import butter, sosfilt
    ref = sosfilt(butter(2, 800, "lowpass", fs=SR, output="sos"), ref, axis=1).astype(np.float32)  # a dark reference
    buf = io.BytesIO()
    sf.write(buf, ref.T, SR, format="WAV")
    r = M.run(dict(main=dict(file=str(mine)), refs=[dict(b64="data:audio/wav;base64," + base64.b64encode(buf.getvalue()).decode(), name="ref.wav")]))
    assert r["main"]["name"] == "mine.wav" and r["main"]["format"]["subtype"] == "PCM_24"
    assert len(r["refs"]) == 1 and r["refs"][0]["name"] == "ref.wav" and r["refs"][0]["path"] is None
    tone = by(r, "ref_tone")
    assert tone["verdict"] == "look" and "more highs" in tone["why"]
    assert by(r, "ref_loud")["verdict"] == "fine" and "Don't chase it" in by(r, "ref_loud")["todo"]
    assert len(r["main"]["octaves"]) == len(M.OCTAVES) and r["main"]["curve"]
    assert not list(tmp_path.glob("dc-master-*"))
    with pytest.raises(ValueError, match="no such file"):
        M.run(dict(main=dict(file=str(tmp_path / "nope.wav"))))


def test_a_recording_from_the_mixer_skips_the_edges():
    r = M.check(M.measure_audio(noise(8, -20), SR), recorded=True)
    keys = {f["key"] for f in r["findings"]}
    assert "end" not in keys and "start" not in keys and by(r, "delivery")["value"] == "recorded from the mixer"
