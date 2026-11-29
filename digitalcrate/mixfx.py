"""The Mashup mixer's channel effects, computed here as the page computes them, for a loop that goes round.

The page (studio.js: BLEND.mkChain, applyChain, mixOf, reverb) wires a channel like this, and this follows it:

    part -> low shelf 200 Hz -> bell 1 kHz (Q 0.8) -> high shelf 5 kHz -> fader -> out            (the dry sound)
    after the fader -> delay amount -> [delay line -> 4.5 kHz low-pass] -> out                     (the echoes)
                                        ^---- feedback <----'   (the low-pass is inside the loop: echo k has
                                                                 passed it k times, at amount x feedback^(k-1))
    after the fader -> reverb amount -> 180 Hz high-pass -> impulse response -> 9 kHz low-pass -> x 0.9 -> out

All of it is linear, and the fader is the Live track's, so the effects are worked out on the part at unity.
The filters are Web Audio's biquads (the Audio EQ Cookbook's, shelves with slope 1; a low-pass or high-pass Q is
in dB, and the page leaves those at Web Audio's default of 1). The delay line reads between samples by straight-line
interpolation, as Web Audio's does.

A clip loops, so what rings past its end has to come round into its start. For a sound that repeats every N samples
a linear effect's settled output also repeats every N samples, and is the input's spectrum (over exactly N samples)
times the effect's frequency response: so that is how it is computed, with no run-up and nothing cut off.

    channel(y, sr, bpm, fx, ir=None) -> the loop through the channel, the same shape as y
"""
import numpy as np

NOTES = {"1/4": 1 / 4, "1/8": 1 / 8, "3/16": 3 / 16, "1/16": 1 / 16}  # a delay's note value as a share of a bar
REVERB_WET = 0.9
DEFAULT_Q_DB = 1.0   # Web Audio's default Q, which the page's delay and reverb filters keep
MAX_DELAY = 1.9      # seconds: the page's cap on the delay line


def biquad(kind, sr, hz, q=DEFAULT_Q_DB, gain=0.0):
    """Web Audio's BiquadFilterNode coefficients -> (b, a), each of three, not normalized.
    kind: lowpass, highpass (q in dB), peaking (q as is), lowshelf, highshelf (gain in dB; slope 1)."""
    w = 2 * np.pi * hz / sr
    cw, sw = np.cos(w), np.sin(w)
    A = 10 ** (gain / 40)
    if kind in ("lowpass", "highpass"):
        al = sw / (2 * 10 ** (q / 20))
        b = ((1 - cw) / 2, 1 - cw, (1 - cw) / 2) if kind == "lowpass" else ((1 + cw) / 2, -(1 + cw), (1 + cw) / 2)
        return np.array(b), np.array((1 + al, -2 * cw, 1 - al))
    if kind == "peaking":
        al = sw / (2 * q)
        return np.array((1 + al * A, -2 * cw, 1 - al * A)), np.array((1 + al / A, -2 * cw, 1 - al / A))
    al = sw / 2 * np.sqrt(2.0)  # (A + 1/A)(1/S - 1) + 2 at slope S = 1
    r = 2 * al * np.sqrt(A)
    if kind == "lowshelf":
        return (np.array((A * ((A + 1) - (A - 1) * cw + r), 2 * A * ((A - 1) - (A + 1) * cw), A * ((A + 1) - (A - 1) * cw - r))),
                np.array(((A + 1) + (A - 1) * cw + r, -2 * ((A - 1) + (A + 1) * cw), (A + 1) + (A - 1) * cw - r)))
    if kind == "highshelf":
        return (np.array((A * ((A + 1) + (A - 1) * cw + r), -2 * A * ((A - 1) + (A + 1) * cw), A * ((A + 1) + (A - 1) * cw - r))),
                np.array(((A + 1) - (A - 1) * cw + r, 2 * ((A - 1) - (A + 1) * cw), (A + 1) - (A - 1) * cw - r)))
    raise ValueError(kind)


def _resp(ba, z1):
    """A biquad's frequency response at z^-1 = z1."""
    b, a = ba
    return (b[0] + b[1] * z1 + b[2] * z1 * z1) / (a[0] + a[1] * z1 + a[2] * z1 * z1)


def eq_filters(gains, sr):
    """The channel EQ's three biquads for [low, mid, high] dB."""
    lo, mid, hi = (float(g or 0) for g in (list(gains or []) + [0, 0, 0])[:3])
    return [biquad("lowshelf", sr, 200, gain=lo), biquad("peaking", sr, 1000, q=0.8, gain=mid), biquad("highshelf", sr, 5000, gain=hi)]


def delay_seconds(note, bpm):
    return min(MAX_DELAY, 240.0 / float(bpm) * NOTES.get(note, 1 / 8))


def responses(n, sr, bpm, fx, ir=None):
    """The channel's frequency response over a loop of n samples, at rfft's bins: (dry, wet), each (2, n // 2 + 1)
    (per side: the reverb's impulse response has two). dry is the EQ; wet the echoes and the reverb, EQ included.
    fx: {eq: [3 dB], delay: {note, feedback, amount}, send: reverb amount}, each optional. ir: (2, m) at sr."""
    z1 = np.exp(-2j * np.pi * np.arange(n // 2 + 1) / n)
    E = np.ones(len(z1), complex)
    if fx.get("eq") and any(fx["eq"]):
        for ba in eq_filters(fx["eq"], sr):
            E = E * _resp(ba, z1)
    wet = np.zeros((2, len(z1)), complex)
    d = fx.get("delay")
    if d and float(d.get("amount") or 0) > 0:
        D = delay_seconds(d.get("note"), bpm) * sr
        i, f = int(np.floor(D)), D - np.floor(D)
        line = (1 - f) * z1 ** i + f * z1 ** (i + 1)          # the delay line, read between two samples
        H = line * _resp(biquad("lowpass", sr, 4500), z1)     # once round: the line, then the low-pass
        fb = 0.35 if d.get("feedback") is None else float(d["feedback"])
        wet += float(d["amount"]) * H / (1 - fb * H)
    send = float(fx.get("send") or 0)
    if send > 0 and ir is not None:
        ir = np.asarray(ir, np.float64)
        ir = ir if ir.ndim == 2 else np.stack([ir, ir])
        w = np.zeros((2, n))
        for ch in range(2):                                   # a response longer than the loop comes round on itself
            np.add.at(w[ch], np.arange(ir.shape[1]) % n, ir[ch])
        R = np.fft.rfft(w, axis=1)
        wet += send * REVERB_WET * _resp(biquad("highpass", sr, 180), z1) * R * _resp(biquad("lowpass", sr, 9000), z1)
    return np.stack([E, E]), wet * E


def channel(y, sr, bpm, fx, ir=None):
    """A loop (channels, n) as it sounds through the mixer's channel once it has gone round long enough to settle:
    the EQ, and the echoes and reverb on top, their tails wrapped into the loop. The same length as y."""
    y = np.asarray(y, np.float64)
    y = y if y.ndim == 2 else y[None]
    if y.shape[0] == 1:
        y = np.repeat(y, 2, 0)
    n = y.shape[1]
    dry, wet = responses(n, sr, bpm, fx, ir)
    return np.fft.irfft(np.fft.rfft(y, axis=1) * (dry + wet), n, axis=1).astype(np.float32)


def in_use(fx):
    """Which of a slot's effects change the sound: {eq, delay, reverb} -> bool"""
    return dict(eq=bool(fx.get("eq") and any(fx["eq"])), delay=bool(fx.get("delay") and float(fx["delay"].get("amount") or 0) > 0),
                reverb=float(fx.get("send") or 0) > 0)
