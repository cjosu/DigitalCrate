"""The Mashup mixer's channel effects, computed here as the page computes them, for a loop that goes round.

The page (studio.js: BLEND.mkChain, applyChain, mixOf, reverb) wires a channel like this, and this follows it:

    part -> low shelf 200 Hz -> bell 1 kHz (Q 0.8) -> high shelf 5 kHz -> [low-pass x2] -> fader -> out   (the dry sound)
                                                                          ^ the high knob past -6 dB (eq_lowpass_hz)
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
REVERB_HC = 9000.0   # Hz: the reverb's own low-pass; a track's high cut (fx["rvb"]["hc"]) is a second one below it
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


# The high knob's cut past EQ_LP_FROM dB also rolls the top off: two Butterworth low-passes after the shelf (24 dB an
# octave), the cutoff gliding on a log scale from EQ_LP_TOP Hz at EQ_LP_FROM to EQ_LP_HZ at -12 (about a third of an
# octave per half dB). A shelf alone only made a cut part quieter, not darker: 2-4 kHz sits between the bell and the
# shelf. At -12 with the mid at -12 it is the variant picked by ear in a level-matched A/B (a vocal's energy above
# 2 kHz 34 dB down against the EQ flat, where the shelf and bell alone took 3.5 dB).
# At or above EQ_LP_OFF Hz the pair is left out (the page parks it at Nyquist, where Web Audio's low-pass is exactly 1),
# so at -6 dB and above the EQ is what it was. studio.js (BLEND.EQ_LP, eqLowpassHz) has the same numbers.
EQ_LP_FROM = -6.0     # dB on the high knob where the low-pass comes in
EQ_LP_TOP = 20000.0   # Hz there
EQ_LP_HZ = 1200.0     # Hz at -12 dB
EQ_LP_OFF = 18000.0   # Hz: at or above, no low-pass
EQ_LP_Q_DB = -3.0103  # Q 0.7071, no resonance (Web Audio's low-pass Q is in dB: the page's BL.Q)


def eq_lowpass_hz(hi):
    """The high knob's low-pass cutoff in Hz for hi dB, None when it is off (hi above EQ_LP_FROM, or the cutoff at or
    above EQ_LP_OFF)."""
    hi = max(-12.0, float(hi or 0))
    if hi >= EQ_LP_FROM:
        return None
    hz = EQ_LP_TOP * (EQ_LP_HZ / EQ_LP_TOP) ** ((EQ_LP_FROM - hi) / (EQ_LP_FROM + 12))
    return None if hz >= EQ_LP_OFF else hz


def eq_filters(gains, sr):
    """The channel EQ's biquads for [low, mid, high] dB: the three bands, then the high knob's low-pass pair when on."""
    lo, mid, hi = (float(g or 0) for g in (list(gains or []) + [0, 0, 0])[:3])
    out = [biquad("lowshelf", sr, 200, gain=lo), biquad("peaking", sr, 1000, q=0.8, gain=mid), biquad("highshelf", sr, 5000, gain=hi)]
    hz = eq_lowpass_hz(hi)
    return out + [biquad("lowpass", sr, hz, q=EQ_LP_Q_DB)] * 2 if hz and hz < sr / 2 else out   # (Web Audio: 1 at Nyquist)


# Optional EQ Eight and ordered insert routing. Missing keys keep the original channel.
FX_ORDER = ("spatial", "harm", "eq", "duck", "dly", "rev")
EQ_TYPES = ("lowshelf", "peaking", "highshelf", "lowpass", "highpass")


def fx_order(order):
    """Unique supported devices, completing a partial order with the default tail."""
    return list(dict.fromkeys([x for x in (order if isinstance(order, list) else []) if x in FX_ORDER] + list(FX_ORDER)))


def eq8_bands(bands):
    """Eight validated Web Audio bands. Pass-filter Q is in dB; peaking Q is linear."""
    def number(value, default, lo, hi):
        try:
            value = float(value)
        except (TypeError, ValueError):
            value = default
        return max(lo, min(hi, value)) if np.isfinite(value) else default
    out = []
    for i in range(8):
        b = bands[i] if isinstance(bands, list) and i < len(bands) and isinstance(bands[i], dict) else {"on": False}
        kind = b.get("type") if b.get("type") in EQ_TYPES else "peaking"
        out.append(dict(type=kind, hz=number(b.get("hz"), 1000, 20, 20000), gain=number(b.get("gain"), 0, -15, 15),
                        q=number(b.get("q"), 1, -12 if kind in ("lowpass", "highpass") else 0.1,
                                 24 if kind in ("lowpass", "highpass") else 18), on=b.get("on") is not False))
    return out


def eq8_filters(bands, sr):
    return [biquad(b["type"], sr, min(b["hz"], sr / 2 - 1e-6), q=b["q"], gain=b["gain"])
            for b in eq8_bands(bands) if b["on"]]


def delay_seconds(note, bpm):
    return min(MAX_DELAY, 240.0 / float(bpm) * NOTES.get(note, 1 / 8))


def responses(n, sr, bpm, fx, ir=None):
    """The channel's frequency response over a loop of n samples, at rfft's bins: (dry, wet), each (2, n // 2 + 1)
    (per side: the reverb's impulse response has two). dry is the EQ; wet the echoes and the reverb, EQ included.
    fx: {eq: [3 dB], delay: {note, feedback, amount}, send: reverb amount}, each optional. ir: (2, m) at sr."""
    z1 = np.exp(-2j * np.pi * np.arange(n // 2 + 1) / n)
    E = np.ones(len(z1), complex)
    if fx.get("eq8") is not None or (fx.get("eq") and any(fx["eq"])):
        for ba in (eq8_filters(fx["eq8"], sr) if fx.get("eq8") is not None else eq_filters(fx["eq"], sr)):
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
        R = R * _resp(biquad("highpass", sr, 180), z1) * _resp(biquad("lowpass", sr, REVERB_HC), z1)
        hc = float((fx.get("rvb") or {}).get("hc") or REVERB_HC)
        if hc < REVERB_HC:   # (the track's high cut: a Butterworth low-pass on what it sends, the page's c.hcf)
            R = R * _resp(biquad("lowpass", sr, hc, q=EQ_LP_Q_DB), z1)
        wet += send * REVERB_WET * R
    return np.stack([E, E]), wet * E


def reverb_filtered(ir, sr, pad=2048, hc=REVERB_HC):
    """An impulse response (2, m) with the reverb bus's own filters in it, the page's 180 Hz high-pass and 9 kHz
    low-pass (Web Audio's biquads at Q 1 dB: +1.9 dB at 250 Hz, +1.8 dB at 8 kHz before they fall), and a track's high
    cut below that (hc: a Butterworth low-pass, the page's c.hcf), pad samples longer for their ring. For a convolver that plays it flat: the Live export's Hybrid Reverb, its EQ off (als.convolver).
    -> float32 (2, m + pad)"""
    from scipy.signal import lfilter
    x = np.pad(np.asarray(ir, np.float64), ((0, 0), (0, pad)))
    hc = float(hc or REVERB_HC)
    for b, a in (biquad("highpass", sr, 180), biquad("lowpass", sr, REVERB_HC)) + ((biquad("lowpass", sr, hc, q=EQ_LP_Q_DB),) if hc < REVERB_HC else ()):
        x = lfilter(b / a[0], a / a[0], x, axis=1)
    return x.astype(np.float32)


def channel(y, sr, bpm, fx, ir=None):
    """A loop (channels, n) as it sounds through the mixer's channel once it has gone round long enough to settle:
    the EQ, and the echoes and reverb on top, their tails wrapped into the loop. The same length as y."""
    y = np.asarray(y, np.float64)
    y = y if y.ndim == 2 else y[None]
    if y.shape[0] == 1:
        y = np.repeat(y, 2, 0)
    n = y.shape[1]
    if fx.get("fxOrder") is not None:
        original = y.copy()
        for effect in fx_order(fx["fxOrder"]):
            if effect == "harm" and fx.get("harm"):
                amount = fx["harm"]["amount"]
                y = y + amount * harm_path(y, sr, fx["harm"].get("kind", "drive"))
            elif effect == "eq":
                y = channel(y, sr, bpm, {k: fx[k] for k in ("eq", "eq8") if k in fx})
            elif effect == "dly" and fx.get("delay"):
                y = channel(y, sr, bpm, {"delay": fx["delay"]})
            elif effect == "rev" and fx.get("send"):
                y = channel(y, sr, bpm, {"send": fx["send"], **({"rvb": fx["rvb"]} if fx.get("rvb") else {})}, ir)
        # The live fader's compensation is measured on the original source, independent of insert order.
        h = fx.get("harm")
        if h and not h.get("up"):
            y = y * harm_comp(original, harm_path(original, sr, h.get("kind", "drive")), h["amount"])
        return np.asarray(y, np.float32)
    dry, wet = responses(n, sr, bpm, fx, ir)
    return np.fft.irfft(np.fft.rfft(y, axis=1) * (dry + wet), n, axis=1).astype(np.float32)


def in_use(fx):
    """Which of a slot's effects change the sound: {eq, delay, reverb} -> bool"""
    return dict(eq=bool(any(b["on"] for b in eq8_bands(fx["eq8"])) if fx.get("eq8") is not None else fx.get("eq") and any(fx["eq"])), delay=bool(fx.get("delay") and float(fx["delay"].get("amount") or 0) > 0),
                reverb=float(fx.get("send") or 0) > 0)


# ---------------------------------------------------------------- the paths that are not linear: harmonics, duck, glue, master
# These follow the page too (studio.js: harmonicsPath, BLEND.HARM, harmComp, duckEnv / duckBus, drumGroup, masterChain),
# one sample after another, on a sound from its start (no wrapping: they are what the calibration set is compared with,
# not part of the rendered export).
#
#   part -> x6 -> tanh(3x) between -1 and 1 (4x oversampled, 192 samples late) -> two 110 Hz high-passes -> x 0.35 x amount
#   part -> two 100 Hz low-passes -> |x| -> two 50 Hz high-passes -> 240 Hz low-pass -> x 1.35 x amount      (octave)
#   both taken before the EQ and added back before it too (the EQ shapes them with the part: a cut, its low-pass
#   with it, takes the clipper's treble off), so before the duck and the fader; the fader is turned down by
#   harm_comp so the part is as loud with them as without (measured before the EQ, as the page measures it).
#   duck: the drums after their fader -> 100 Hz low-pass -> |x| -> 20 Hz low-pass (critically damped) -> x13 ->
#   held between 0 and 1; the bass's 120 Hz low shelf, after its EQ, is set to -(depth dB) x that, sample by sample.
#   glue (drums and tops together) and the master's glue and limiter: Web Audio's DynamicsCompressorNode, with its
#   built-in make-up gain divided out again (the page measures it with a quiet tone and does that).
#   master: x0.9 -> 30 Hz high-pass (Q 0.707) -> 12 kHz high shelf -1.5 dB -> glue -> limiter.

HARM = {"drive": dict(gain=0.35), "oct": dict(gain=1.35, lp=100.0, hp=50.0, top=240.0)}
BUTTER_DB = -3.0103                                                      # the page's BL.Q: no resonance
DUCK = dict(fc=120.0, key_lp=100.0, smooth=20.0, scale=13.0, db=3.0, max=12.0)
GLUE = dict(threshold=-18.0, knee=12.0, ratio=2.0, attack=0.03, release=0.25)
LIMITER = dict(threshold=-3.0, knee=0.0, ratio=20.0, attack=0.001, release=0.1)
MASTER_LEVEL = 0.9
SHAPER_LATE = 192                                                        # samples: Chromium's 4x oversampled WaveShaper, measured at 44.1 kHz
LOOKAHEAD = 0.006                                                        # seconds: the compressor node's own delay


def _filt(ba, x):
    from scipy.signal import lfilter
    b, a = ba
    return lfilter(b / a[0], a / a[0], x, axis=-1)


def drive_path(x, sr):
    """The driven harmonics before their gain: the part pushed through a soft clipper, its lows taken off."""
    from scipy.signal import resample_poly
    x = np.asarray(x, np.float64)
    up = resample_poly(x, 4, 1, axis=-1)                                  # (the page's shaper runs 4x oversampled)
    y = resample_poly(np.tanh(3 * np.clip(6 * up, -1, 1)), 1, 4, axis=-1)[..., :x.shape[-1]]
    hp = biquad("highpass", sr, 110)
    y = _filt(hp, _filt(hp, y))
    late = min(SHAPER_LATE, y.shape[-1])                                  # the browser's oversampled shaper answers late
    return np.concatenate([np.zeros(y.shape[:-1] + (late,)), y[..., :y.shape[-1] - late]], axis=-1)


def octave_path(x, sr):
    """The octave before its gain: the lows, turned the same way up (which doubles their frequency), tidied."""
    x = np.asarray(x, np.float64)
    o = HARM["oct"]
    lp, hp, top = (biquad("lowpass", sr, o["lp"], q=BUTTER_DB), biquad("highpass", sr, o["hp"], q=BUTTER_DB),
                   biquad("lowpass", sr, o["top"], q=BUTTER_DB))
    y = np.abs(np.clip(_filt(lp, _filt(lp, x)), -1, 1))
    return _filt(top, _filt(hp, _filt(hp, y)))


def harm_path(x, sr, kind="drive"):
    """A part's harmonics at amount 1 (kind: "drive" or "oct")."""
    return HARM["oct" if kind == "oct" else "drive"]["gain"] * (octave_path(x, sr) if kind == "oct" else drive_path(x, sr))


def harm_comp(x, wet, amount):
    """What the page turns the fader down by so the part with its harmonics is as loud as without (BLEND.harmComp).
    wet: harm_path(x). -> a gain, at most a little over 1"""
    a = max(0.0, min(1.0, float(amount or 0)))
    x, wet = np.asarray(x, np.float64), np.asarray(wet, np.float64)
    dd = float((x * x).sum())
    if not dd or not a:
        return 1.0
    ratio = 1 + 2 * a * float((x * wet).sum()) / dd + a * a * float((wet * wet).sum()) / dd
    return 1 / np.sqrt(ratio) if ratio > 0 else 1.0


def harmonics(x, sr, amount, kind="drive", eq=None):
    """A part with its harmonics, as the channel plays it before the fader's own level: EQ(part + amount x path) x
    the level compensation. -> (the sound, the compensation)"""
    x = np.asarray(x, np.float64)
    wet = harm_path(x, sr, kind)
    c = harm_comp(x, wet, amount)
    y = x + max(0.0, min(1.0, float(amount or 0))) * wet
    for ba in (eq_filters(eq, sr) if eq and any(eq) else ()):
        y = _filt(ba, y)
    return c * y, c


def duck_env(key, sr):
    """How hard the drums' lows press, 0 to 1 (the page's duckBus): key is the drums after their fader, one channel
    (the page's key bus sums what feeds it; a stereo key should be given as left + right... as the graph mixes it down
    to the filter's input, the two sides are averaged)."""
    key = np.asarray(key, np.float64)
    key = key.mean(0) if key.ndim == 2 else key
    y = np.abs(np.clip(_filt(biquad("lowpass", sr, DUCK["key_lp"], q=BUTTER_DB), key), -1, 1))
    y = _filt(biquad("lowpass", sr, DUCK["smooth"], q=-6.0206), y)
    return np.clip(DUCK["scale"] * y, 0, 1)


def duck(bass, key, sr, db=None):
    """The bass with its lows pushed down by the drums: a 120 Hz low shelf whose gain follows -db x duck_env(key),
    its coefficients worked out afresh for every sample. bass: (channels, n) or (n,). -> the same shape"""
    db = DUCK["db"] if db is None else max(0.0, min(DUCK["max"], float(db)))
    bass = np.asarray(bass, np.float64)
    g = -db * duck_env(key, sr)[:bass.shape[-1]]
    w = 2 * np.pi * DUCK["fc"] / sr
    cw, al = np.cos(w), np.sin(w) / 2 * np.sqrt(2.0)
    A = 10 ** (g / 40)
    r = 2 * al * np.sqrt(A)
    b0, b1, b2 = A * ((A + 1) - (A - 1) * cw + r), 2 * A * ((A - 1) - (A + 1) * cw), A * ((A + 1) - (A - 1) * cw - r)
    a0, a1, a2 = (A + 1) + (A - 1) * cw + r, -2 * ((A - 1) + (A + 1) * cw), (A + 1) + (A - 1) * cw - r
    b0, b1, b2, a1, a2 = (v / a0 for v in (b0, b1, b2, a1, a2))
    out = np.zeros_like(bass)
    for ch in ([None] if bass.ndim == 1 else range(bass.shape[0])):
        x = bass if ch is None else bass[ch]
        y = np.zeros(len(x))
        x1 = x2 = y1 = y2 = 0.0
        for n, (xn, c0, c1, c2, d1, d2) in enumerate(zip(x.tolist(), b0.tolist(), b1.tolist(), b2.tolist(), a1.tolist(), a2.tolist())):
            yn = c0 * xn + c1 * x1 + c2 * x2 - d1 * y1 - d2 * y2
            x2, x1, y2, y1 = x1, xn, y1, yn
            y[n] = yn
        if ch is None:
            out = y
        else:
            out[ch] = y
    return out


def compressor(x, sr, threshold=-24.0, knee=30.0, ratio=12.0, attack=0.003, release=0.25):
    """Web Audio's DynamicsCompressorNode (Chromium's kernel), without the make-up gain it adds by itself: the page
    divides that out again. x: (channels, n) or (n,); the output comes LOOKAHEAD later than the input, as the node's
    does. -> (the sound, the gain it applied to each sample)"""
    import math
    x = np.asarray(x, np.float64)
    mono = x.ndim == 1
    X = x[None] if mono else x
    n = X.shape[1]
    lin = lambda db: 10 ** (db / 20)
    todb = lambda v: 20 * math.log10(v) if v > 0 else -1000.0
    lt, knee_db = lin(threshold), threshold + knee
    kt = lin(knee_db)
    slope = 1 / ratio

    def knee_curve(v, k):
        return v if v < lt else lt + (1 - math.exp(-k * (v - lt))) / k

    def slope_at(v, k):
        if v < lt:
            return 1.0
        v2 = v * 1.001
        return (todb(knee_curve(v2, k)) - todb(knee_curve(v, k))) / (todb(v2) - todb(v))

    lo, hi, k = 0.1, 10000.0, 5.0
    for _ in range(15):                                                  # the knee's curve: its slope at the knee's top is 1 / ratio
        if slope_at(kt, k) < slope:
            hi = k
        else:
            lo = k
        k = math.sqrt(lo * hi)
    yknee_db = todb(knee_curve(kt, k))

    def saturate(v):
        return knee_curve(v, k) if v < kt else lin(yknee_db + slope * (todb(v) - knee_db))

    attack_frames = max(0.001, attack) * sr
    rf = sr * release
    y1, y2, y3, y4 = rf * 0.09, rf * 0.16, rf * 0.42, rf * 0.98           # the release gets slower as it lets go
    kA = 0.9999999999999998 * y1 + 1.8432219684323923e-16 * y2 - 1.9373394351676423e-16 * y3 + 8.824516011816245e-18 * y4
    kB = -1.5788320352845888 * y1 + 2.3305837032074286 * y2 - 0.9141194204840429 * y3 + 0.1623677525612032 * y4
    kC = 0.5334142869106424 * y1 - 1.272736789213631 * y2 + 0.9258856042207512 * y3 - 0.18656310191776226 * y4
    kD = 0.08783463138207234 * y1 - 0.1694162967925622 * y2 + 0.08588057951595272 * y3 - 0.00429891410546283 * y4
    kE = -0.042416883008123074 * y1 + 0.1115693827987602 * y2 - 0.09764676325265872 * y3 + 0.028494263462021576 * y4
    sat_release_frames = 0.0025 * sr
    peak = np.abs(X).max(0).tolist()
    gain = np.ones(n)
    det, cg, max_att = 1.0, 1.0, -1.0
    half_pi = math.pi / 2
    for d0 in range(0, n, 32):
        desired = det
        scaled = math.asin(max(-1.0, min(1.0, desired))) / half_pi
        releasing = scaled > cg
        diff_db = todb(cg / scaled) if scaled > 0 else 0.0
        if releasing:
            max_att = -1.0
            v = 0.25 * (max(-12.0, min(0.0, diff_db)) + 12)
            frames = kA + kB * v + kC * v * v + kD * v ** 3 + kE * v ** 4
            rate = lin(5.0 / frames)
        else:
            if max_att == -1 or max_att < diff_db:
                max_att = diff_db
            rate = 1 - (0.25 / max(0.5, max_att)) ** (1 / attack_frames)
        for i in range(d0, min(n, d0 + 32)):
            a = peak[i]
            att = 1.0 if a <= 0.0001 else saturate(a) / a
            att_db = max(2.0, -todb(att))
            sat_rate = lin(att_db / sat_release_frames) - 1
            det += (att - det) * (sat_rate if att > det else 1.0)
            det = min(1.0, det)
            if rate < 1:
                cg += (scaled - cg) * rate
            else:
                cg = min(1.0, cg * rate)
            gain[i] = math.sin(half_pi * cg)
    D = int(LOOKAHEAD * sr)
    delayed = np.concatenate([np.zeros((X.shape[0], D)), X[:, :n - D]], axis=1) if D < n else np.zeros_like(X)
    out = delayed * gain
    return (out[0] if mono else out), gain


def master(x, sr):
    """The whole mix through the mixer's master: its level, the two filters, the glue, the limiter."""
    y = MASTER_LEVEL * np.asarray(x, np.float64)
    y = _filt(biquad("highpass", sr, 30, q=20 * np.log10(0.707)), y)
    y = _filt(biquad("highshelf", sr, 12000, gain=-1.5), y)
    return compressor(compressor(y, sr, **GLUE)[0], sr, **LIMITER)[0]
