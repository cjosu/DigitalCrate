"""Kick and bass phase alignment (mix/align.py): synthetic 60 Hz kick and bass, the sign convention, nil cases."""
import numpy as np

SR = 44100
BPM = 100.0


def _loop(delay_ms=0.0, amp=0.8):
    """2 bars at 100 bpm: 60 Hz decaying bursts on beats 1 and 3, started delay_ms late (circular)."""
    n = int(round(2 * 4 * 60 / BPM * SR))
    y = np.zeros(n)
    t = np.arange(int(0.25 * SR)) / SR
    burst = amp * np.sin(2 * np.pi * 60 * t) * np.exp(-t / 0.08)
    for beat in (0, 2, 4, 6):
        a = int(round(beat * 60 / BPM * SR))
        y[a:a + len(burst)] += burst[:n - a]
    return np.roll(y, int(round(delay_ms * SR / 1000)))[None, :]


def _low_rms(y):
    from digitalcrate.mix.align import low
    return float(np.sqrt(np.mean(low(y, SR) ** 2)))


def test_delayed_inverted_bass():
    from digitalcrate.mix import align as A
    kick = _loop()
    bass = -_loop(3.5)
    r = A.align(kick, bass, SR)
    assert abs(r["ms"] - -3.5) <= 0.3 and r["pol"] == -1 and r["corr"] > 0.5
    fixed = A.apply(bass, SR, r)
    assert _low_rms(kick + fixed) > _low_rms(kick + bass)


def test_sign_convention_plain_delay():
    from digitalcrate.mix import align as A
    r = A.align(_loop(), _loop(2.0), SR)   # a bass that is the kick delayed by d: ms = -d, pol +1
    assert abs(r["ms"] - -2.0) <= 0.3 and r["pol"] == 1


def test_same_signal_and_silence_are_nil():
    from digitalcrate.mix import align as A
    k = _loop()
    r = A.align(k, k.copy(), SR)
    assert r["ms"] == 0 and r["pol"] == 1
    assert A.align(np.zeros_like(k), k, SR)["ms"] == 0
    z = A.align(k, np.zeros_like(k), SR)
    assert z["ms"] == 0 and z["pol"] == 1


def test_shorter_part_is_tiled():
    from digitalcrate.mix import align as A
    k = _loop()
    one_bar = _loop(2.0)[:, :k.shape[1] // 2]
    r = A.align(k, one_bar, SR)
    assert abs(r["ms"] - -2.0) <= 0.3


def test_apply_rolls_and_flips():
    from digitalcrate.mix import align as A
    y = np.random.default_rng(1).standard_normal((2, 5000))
    out = A.apply(y, SR, dict(ms=2, pol=-1))
    assert np.array_equal(out, np.roll(y, round(2 * SR / 1000), axis=1) * -1)
    assert A.apply(y, SR, None) is y and A.apply(y, SR, dict(ms=0, pol=1)) is y
