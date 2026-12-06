"""Master check: measure a finished mix for mastering and say, plainly, what (if anything) to do about it.

    measure(path)        the numbers: loudness (ITU-R BS.1770: K-weighting, gated integrated loudness), 4x true peak,
                         short-term loudness over time and its range, energy by band, stereo width (all of it and
                         below 120 Hz), DC offset, clipping, and the edges (silence, a fade, a cut-off start or end)
    check(main, refs)    findings for a musician: each a measurement, a verdict (fine / look / fix), why it matters,
                         what to do and the steps on Live's Main track; a one-line summary and the chain in order
    run(req)             the page's request (serve.py /api/master): files on disk, or dropped files (decoded in a
                         temporary folder, then deleted)

Reference tracks are measured to compare against and nothing else: never copied, never kept on disk.
Everything works in blocks, so an hour-long mix needs little memory; an 11-minute mix takes a few seconds.
"""
import base64
import hashlib
import math
import tempfile
import threading
from pathlib import Path

import numpy as np

TARGET = -14.0      # LUFS: Spotify, YouTube, Tidal, Amazon play at about this
APPLE = -16.0       # LUFS: Apple Music (Sound Check)
CEILING = -1.0      # dBTP: the peak ceiling the services ask for (lossy encoding adds a little to peaks)
LOW_HZ = 120        # "the low end" for the mono check
CHUNK_S = 30        # seconds per block of work
FINE, LOOK, FIX = "fine", "look", "fix"
BANDS = [(0, 40, "sub", "Sub", "below 40 Hz"), (40, 250, "bass", "Bass", "40-250 Hz"),
         (250, 1000, "lowmid", "Low mids", "250 Hz-1 kHz"), (1000, 4000, "mid", "Mids", "1-4 kHz"),
         (4000, 1e9, "high", "Highs", "above 4 kHz")]
OCTAVES = [31.5, 63, 125, 250, 500, 1000, 2000, 4000, 8000, 16000]
_LOCK = threading.Lock()   # one check at a time (a double click waits for the first)
_CACHE = {}                # (path, size, mtime) or the dropped bytes' digest -> measurement


# ---------------------------------------------------------------------------------------------------- reading

def load(path):
    """-> (y float32 (2, n), sr, info). Native sample rate where soundfile reads it; else ffmpeg at 44.1 kHz."""
    import soundfile as sf
    path = Path(path).expanduser()
    if not path.is_file():
        raise ValueError(f"no such file: {path}")
    try:
        inf = sf.info(str(path))
        y, sr = sf.read(str(path), dtype="float32", always_2d=True)
        y = y.T
        fmt = dict(format=inf.format, subtype=inf.subtype, sr=sr, channels=inf.channels)
    except Exception:
        from .audio import decode
        sr = 44100
        y = decode(path, sr)
        fmt = dict(format=path.suffix.lstrip(".").upper() or "?", subtype="decoded", sr=sr, channels=2)
    if y.shape[0] == 1:
        y = np.vstack([y, y])
    elif y.shape[0] > 2:
        y = y[:2]
    return np.ascontiguousarray(y), int(sr), fmt


# ---------------------------------------------------------------------------------------------------- measuring

def _kweight_sos(sr):
    """BS.1770's K-weighting (a high shelf, then a high pass) as two biquads, for any sample rate."""
    G, Q, fc = 4.0, 1 / np.sqrt(2), 1681.974450955533
    K = np.tan(np.pi * fc / sr)
    Vh = 10 ** (G / 20)
    Vb = Vh ** 0.4996667741545416
    a0 = 1 + K / Q + K * K
    b1 = [(Vh + Vb * K / Q + K * K) / a0, 2 * (K * K - Vh) / a0, (Vh - Vb * K / Q + K * K) / a0]
    a1 = [1, 2 * (K * K - 1) / a0, (1 - K / Q + K * K) / a0]
    fc, Q = 38.13547087602444, 0.5003270373238773
    K = np.tan(np.pi * fc / sr)
    a2 = [1, 2 * (K * K - 1) / (1 + K / Q + K * K), (1 - K / Q + K * K) / (1 + K / Q + K * K)]
    return np.array([b1 + a1, [1.0, -2.0, 1.0] + a2])


def _db(x, floor=-200.0):
    return float(10 * np.log10(x)) if x > 0 else floor


def _gated(z):
    """Integrated loudness from 400 ms block energies (BS.1770: absolute gate -70 LUFS, relative gate -10 LU)."""
    lk = -0.691 + 10 * np.log10(z + 1e-20)
    z = z[lk > -70]
    if not len(z):
        return None
    g = -0.691 + 10 * np.log10(z.mean()) - 10
    z = z[-0.691 + 10 * np.log10(z) > g]
    return float(-0.691 + 10 * np.log10(z.mean()))


def _true_peak(y, step):
    """4x oversampled peak (dBTP), in blocks with a margin so block edges don't matter."""
    from scipy.signal import resample_poly
    pad, n, top = 64, y.shape[1], 0.0
    for a in range(0, n, step):
        lo, hi = max(0, a - pad), min(n, a + step + pad)
        u = resample_poly(y[:, lo:hi], 4, 1, axis=1)
        s, e = (a - lo) * 4, (a - lo + min(step, n - a)) * 4
        top = max(top, float(np.abs(u[:, s:e]).max(initial=0.0)))
    return 20 * math.log10(top) if top > 0 else -200.0


def _psd(m, sr):
    """Welch's power spectral density of a mono signal (Hann, 50% overlap, as scipy's welch), in batches."""
    from scipy.signal import get_window
    nper = 1 << 15 if sr >= 32000 else 1 << 14
    if len(m) < nper:
        nper = 1 << max(8, int(math.log2(max(len(m), 256))))
        m = np.pad(m, (0, max(0, nper - len(m))))
    w = get_window("hann", nper).astype(np.float64)
    hop, acc, cnt = nper // 2, np.zeros(nper // 2 + 1), 0
    starts = np.arange(0, len(m) - nper + 1, hop)
    for k in range(0, len(starts), 32):
        seg = np.stack([m[s:s + nper] for s in starts[k:k + 32]]).astype(np.float64)
        seg -= seg.mean(1, keepdims=True)
        acc += (np.abs(np.fft.rfft(seg * w, axis=1)) ** 2).sum(0)
        cnt += len(seg)
    P = acc / cnt / (sr * (w ** 2).sum())
    P[1:-1] *= 2
    return np.fft.rfftfreq(nper, 1 / sr), P


def _clip_runs(y, peak):
    """Flat tops: runs of 4 or more samples sitting at the file's own peak (hard clipping, also clipping that was
    turned down afterwards). Counted per channel."""
    if peak < 0.5:
        return 0
    runs = 0
    for ch in y:
        at = np.abs(ch) >= peak - 1e-6
        if not at.any():
            continue
        d = np.diff(np.r_[0, at.astype(np.int8), 0])
        s, e = np.nonzero(d == 1)[0], np.nonzero(d == -1)[0]
        runs += int(((e - s) >= 4).sum())
    return runs


def measure_audio(y, sr, fmt=None):
    """The numbers for one mix, y float32 (2, n)."""
    from scipy.signal import butter, sosfilt, sosfilt_zi
    n = y.shape[1]
    hop = int(round(0.1 * sr))
    step = hop * int(CHUNK_S * 10)
    kw = _kweight_sos(sr)
    lp = butter(4, LOW_HZ, "lowpass", fs=sr, output="sos")
    zk = np.zeros((kw.shape[0], 2, 2))
    zl = np.zeros((lp.shape[0], 2, 2))
    blocks = []                         # K-weighted energy per 100 ms
    S = dict(ll=0.0, rr=0.0, lr=0.0, l=0.0, r=0.0, mm=0.0, ss=0.0)   # whole mix
    Lo = dict(ll=0.0, rr=0.0, lr=0.0, l=0.0, r=0.0, mm=0.0, ss=0.0)  # below LOW_HZ
    frame = max(1, int(round(0.01 * sr)))
    env = []                            # peak per 10 ms, for the edges
    carry = np.zeros(0)
    for a in range(0, n, step):
        x = y[:, a:a + step].astype(np.float64)
        k, zk = sosfilt(kw, x, axis=1, zi=zk)
        e = np.r_[carry, (k * k).sum(0)]
        nb = len(e) // hop
        blocks.append(e[:nb * hop].reshape(nb, hop).sum(1))
        carry = e[nb * hop:]
        low, zl = sosfilt(lp, x, axis=1, zi=zl)
        for acc, v in ((S, x), (Lo, low)):
            L, R = v
            acc["ll"] += float(L @ L); acc["rr"] += float(R @ R); acc["lr"] += float(L @ R)
            acc["l"] += float(L.sum()); acc["r"] += float(R.sum())
            acc["mm"] += float(((L + R) ** 2).sum()); acc["ss"] += float(((L - R) ** 2).sum())
        pk = np.abs(x).max(0)
        m = len(pk) // frame * frame
        env.append(pk[:m].reshape(-1, frame).max(1) if m else pk[:0])
        if m < len(pk):
            env.append(np.array([pk[m:].max()]))
    blocks = np.concatenate(blocks) if blocks else np.zeros(0)
    env = np.concatenate(env) if env else np.zeros(0)
    dur = n / sr
    peak = float(np.abs(y).max(initial=0.0))
    if peak <= 10 ** (-90 / 20) or len(blocks) < 4:
        raise ValueError("the file is silent" if peak <= 10 ** (-90 / 20) else "the file is too short to measure (under half a second)")

    c = np.r_[0.0, np.cumsum(blocks)]
    mom = (c[4:] - c[:-4]) / (4 * hop)                       # 400 ms, every 100 ms
    integ = _gated(mom)
    st = (c[30:] - c[:-30]) / (30 * hop) if len(blocks) >= 30 else np.zeros(0)  # 3 s, every 100 ms
    st_db = -0.691 + 10 * np.log10(st + 1e-20)
    lra = None
    if len(st_db):
        g = st_db[st_db > -70]
        if len(g):
            rel = g[g > 10 * np.log10(np.mean(10 ** (g / 10))) - 20]
            lra = float(np.percentile(rel, 95) - np.percentile(rel, 10)) if len(rel) else None
    tp = _true_peak(y, step)

    # the short-term curve for the chart: at most ~1200 points, window centers in seconds
    every = max(10, int(math.ceil(len(st_db) / 1200))) if len(st_db) else 10
    curve = [[round((k * hop + 1.5 * sr) / sr, 2), round(max(-70.0, float(st_db[k])), 2)]
             for k in range(0, len(st_db), every)]
    st_max = (round(float(st_db.max()), 2), round(float(st_db.argmax() * hop / sr + 1.5), 1)) if len(st_db) else (None, None)

    # balance: the mid (mono) signal's spectrum
    mid = y.mean(0)
    f, P = _psd(mid, sr)
    tot = float(P.sum()) or 1e-30
    bands = {key: round(100 * float(P[(f >= lo) & (f < hi)].sum()) / tot, 3) for lo, hi, key, _, _ in BANDS}
    octs = []
    for fc in OCTAVES:
        sel = (f >= fc / math.sqrt(2)) & (f < min(fc * math.sqrt(2), sr / 2))
        octs.append(round(_db(float(P[sel].sum()) / tot, -90.0), 2) if sel.any() else None)
    del mid

    def width(acc):
        ratio = _db(acc["ss"] / acc["mm"]) if acc["mm"] > 0 else None
        ml, mr = acc["l"] / n, acc["r"] / n
        vl, vr = acc["ll"] / n - ml * ml, acc["rr"] / n - mr * mr
        corr = (acc["lr"] / n - ml * mr) / math.sqrt(vl * vr) if vl > 0 and vr > 0 else 1.0
        return (round(ratio, 2) if ratio is not None and ratio > -150 else None), round(float(corr), 3)

    side, corr = width(S)
    lside, lcorr = width(Lo)
    low_share = 100 * (Lo["mm"] + Lo["ss"]) / (S["mm"] + S["ss"]) if S["mm"] + S["ss"] > 0 else 0.0
    dc = [float(v) for v in y.mean(1, dtype=np.float64)]

    # the edges: where sound starts and stops (-60 dBFS), the first and last 20 ms, the fade
    thr = 10 ** (-60 / 20)
    loud = np.nonzero(env > thr)[0]
    first, last = (loud[0] * frame / sr, min(dur, (loud[-1] + 1) * frame / sr)) if len(loud) else (0.0, dur)
    w20 = max(1, int(0.02 * sr))
    w3 = max(1, int(0.003 * sr))
    rms = lambda v: 20 * math.log10(math.sqrt(float((v.astype(np.float64) ** 2).mean())) + 1e-12)
    body = 20 * math.log10(math.sqrt(S["mm"] / 4 / n) + 1e-12)   # the mix's RMS (mid), the reference for "loud"
    fade = None
    if len(st_db) > 30 and integ is not None:
        typ = float(np.median(st_db[st_db > -70])) if (st_db > -70).any() else integ
        above = np.nonzero(st_db >= typ - 3)[0]
        if len(above):
            fade = max(0.0, round(float(last - (above[-1] * hop / sr + 1.5)), 1))
    return dict(
        duration=round(dur, 2), sr=sr, format=fmt or {},
        lufs=round(integ, 2) if integ is not None else None, true_peak=round(tp, 2),
        sample_peak=round(20 * math.log10(peak), 2), plr=round(tp - integ, 2) if integ is not None else None,
        lra=round(lra, 2) if lra is not None else None, st_max=st_max[0], st_max_at=st_max[1], curve=curve,
        bands=bands, octaves=octs, side=side, corr=corr, low_side=lside, low_corr=lcorr, low_share=round(low_share, 2),
        dc=[round(v, 7) for v in dc], dc_db=round(20 * math.log10(max(abs(v) for v in dc) + 1e-12), 1),
        clips=_clip_runs(y, peak),
        edges=dict(lead=round(float(first), 2), tail=round(float(dur - last), 2), last=round(float(last), 2), fade=fade,
                   start_db=round(rms(y[:, :w3]), 1), end_db=round(rms(y[:, -w20:]), 1), body_db=round(body, 1),
                   first_sample=round(float(np.abs(y[:, 0]).max()), 5), last_sample=round(float(np.abs(y[:, -1]).max()), 5)))


def measure(path):
    """measure_audio of a file on disk, kept in memory while the file is unchanged."""
    p = Path(path).expanduser().resolve()
    if not p.is_file():
        raise ValueError(f"no such file: {p}")
    s = p.stat()
    key = (str(p), s.st_size, s.st_mtime_ns)
    if key not in _CACHE:
        y, sr, fmt = load(p)
        _remember(key, measure_audio(y, sr, fmt))
    return dict(_CACHE[key], name=p.name, path=str(p))


def _remember(key, m):
    _CACHE[key] = m
    while len(_CACHE) > 12:
        _CACHE.pop(next(iter(_CACHE)))


# ---------------------------------------------------------------------------------------------------- advice

def _f(key, title, value, verdict, why, todo="", live=(), detail=""):
    return dict(key=key, title=title, value=value, verdict=verdict, why=why, todo=todo, live=list(live), detail=detail)


def _sgn(x):
    return f"{x:+.1f}".replace("+0.0", "0").replace("-0.0", "0")


def _half_down(x):
    return math.floor(x * 2 + 1e-9) / 2


def gain_plan(m):
    """How much to turn the mix up (or not), and how much of that a limiter has to take: (gain dB, limit dB, aim)."""
    I, tp, lra, plr = m["lufs"], m["true_peak"], m["lra"] or 0, m["plr"] or 0
    dynamic = lra >= 8 or plr >= 16
    need = TARGET - I
    room = CEILING - tp
    if need <= 1:
        return 0.0, 0.0, dynamic
    if need <= room:
        return _half_down(need) if need >= 1 else 0.0, 0.0, dynamic
    g = max(0.0, _half_down(room))
    rest = need - g
    if not dynamic and rest <= 4:
        return round(need * 2) / 2, round(rest * 2) / 2, dynamic
    return g, 0.0, dynamic


def findings(m, recorded=False):
    """Plain-language findings for one mix's measurements (m: measure())."""
    out = []
    I, tp, lra, plr = m["lufs"], m["true_peak"], m["lra"], m["plr"]
    gain, limit, dynamic = gain_plan(m)

    # ---- loudness
    need = TARGET - I
    if abs(need) <= 1:
        out.append(_f("loudness", "Loudness", f"{I:.1f} LUFS", FINE,
                      "Right where Spotify and YouTube play music (about -14 LUFS). Apple Music plays at -16 and will turn it down a little.",
                      "Nothing to do."))
    elif need < 0:
        down = -need
        out.append(_f("loudness", "Loudness", f"{I:.1f} LUFS", FINE if I <= -9 else LOOK,
                      f"Louder than streaming plays it: Spotify and YouTube will turn it down about {down:.0f} dB, Apple Music about {I - APPLE:.0f} dB. "
                      "Nothing is lost by that." + ("" if I <= -9 else " But a master this loud has usually been limited hard, and it will sound no louder than anyone else's once it's turned down."),
                      "Nothing to do." if I <= -9 else "If you used a limiter to get this loud, ease it back (less Gain on the Limiter) and compare: the services even out the level anyway.",
                      [] if I <= -9 else ["On the Main track's Limiter, lower Gain by 2-3 dB.", "Bounce again and check again here."]))
    else:
        services = ("YouTube never turns a track up and Spotify only as far as the peaks allow, "
                    "so a quiet master plays quieter than the songs around it.")
        if gain and not limit:
            after = I + gain
            out.append(_f("loudness", "Loudness", f"{I:.1f} LUFS", LOOK,
                          f"{'A bit' if need <= 3 else 'Well'} under the -14 LUFS that Spotify and YouTube play at. {services}",
                          f"Turn it up {gain:+.1f} dB, to about {after:.1f} LUFS. The peaks end up at {tp + gain:.1f} dBTP, so no limiting is needed: "
                          "the sound doesn't change, only the level. Don't go louder than that: "
                          + ("this music needs its quiet parts, and " if dynamic else "") + "the services would only turn it down again.",
                          [f"Utility on the Main track: Gain {gain:+.1f} dB."]))
        elif gain and limit:
            out.append(_f("loudness", "Loudness", f"{I:.1f} LUFS", LOOK,
                          f"Under the -14 LUFS that Spotify and YouTube play at, and the peaks leave only {CEILING - tp:.1f} dB of room. {services}",
                          f"Turn it up {gain:+.1f} dB in total; a limiter takes the last {limit:.1f} dB off the loudest peaks. That much limiting is gentle.",
                          [f"Limiter on the Main track: Ceiling {CEILING:.1f} dB, True Peak on, Gain {gain:+.1f} dB.",
                           "Watch its gain reduction: a few dB on the loudest hits only. If it is working all the time, use less Gain."]))
        else:
            reach = I + gain
            why = (f"Quieter than the -14 LUFS of Spotify and YouTube, and the peaks are already near the ceiling. "
                   f"Getting to -14 would take about {need - gain:.0f} dB of limiting, which would flatten the dynamics this music has.")
            todo = (f"Turn it up {gain:+.1f} dB (to about {reach:.1f} LUFS, peaks at {tp + gain:.1f} dBTP) and stop there. "
                    if gain else "Leave the level as it is. ") + \
                   "Quiet and dynamic is fine: it will play a little quieter than loud pop, and keep its life."
            out.append(_f("loudness", "Loudness", f"{I:.1f} LUFS", LOOK if gain else FINE, why, todo,
                          [f"Utility on the Main track: Gain {gain:+.1f} dB."] if gain else []))

    # ---- true peak (after the gain above)
    after_tp = tp + gain - limit
    if tp > 0:
        out.append(_f("peak", "True peak", f"{tp:+.1f} dBTP", FIX,
                      "Peaks go over full scale between samples. They will distort when the file is turned into MP3 or AAC for streaming.",
                      f"Bring the peaks down to {CEILING:.0f} dBTP with a true-peak limiter at the end of the chain.",
                      [f"Limiter last on the Main track: Ceiling {CEILING:.1f} dB, True Peak on.",
                       "If it has to work hard (more than 2-3 dB of reduction), turn the mix down before it with a Utility instead."]))
    elif tp > CEILING:
        out.append(_f("peak", "True peak", f"{tp:+.1f} dBTP", LOOK,
                      f"Peaks are above the {CEILING:.0f} dBTP the services ask for. Encoding to MP3 or AAC raises peaks a little, and they may then clip.",
                      f"Hold the peaks at {CEILING:.0f} dBTP with a limiter. It only needs to catch the odd peak.",
                      [f"Limiter last on the Main track: Ceiling {CEILING:.1f} dB, True Peak on."]))
    else:
        out.append(_f("peak", "True peak", f"{tp:+.1f} dBTP", FINE,
                      f"Below the {CEILING:.0f} dBTP ceiling, with {CEILING - tp:.1f} dB of room" +
                      (f" ({CEILING - after_tp:.1f} dB after the gain above)." if gain else "."),
                      "Nothing to do. A limiter at the end as a safety net does no harm."))

    # ---- clipping
    if m["clips"]:
        bad = m["clips"] >= 10
        out.append(_f("clip", "Clipping", f"{m['clips']} flat top{'s' if m['clips'] != 1 else ''}", FIX if bad else LOOK,
                      "The waveform is cut flat in places: something clipped before the file was written. A limiter can't undo it.",
                      "Find where it clips (the Main track's meter going red, or a track's) and turn that down, then bounce again.",
                      ["Turn the Main track (or the loudest track) down until its meter stays below 0 dB.",
                       "Export at 24-bit with Normalize off, then check the new file here."]))

    # ---- dynamics
    if lra is not None:
        squashed = plr is not None and plr < 8
        if squashed:
            out.append(_f("dyn", "Dynamics", f"range {lra:.1f} LU · peaks {plr:.0f} dB above", LOOK,
                          f"The peaks sit only {plr:.1f} dB above the average loudness: it has been compressed or limited hard. It can sound flat and tiring, and streaming turns it down anyway.",
                          "Add no more compression. If you can, ease off the limiter or compressor that is doing it.",
                          ["On the Main track, lower the Limiter's Gain (or the Compressor's Threshold) until it acts only on the loudest hits."]))
        elif lra < 3:
            out.append(_f("dyn", "Dynamics", f"range {lra:.1f} LU", FINE,
                          f"Very even from start to end, but not squashed: the peaks are still {plr:.0f} dB above the average.",
                          "Add no compression. The little movement it has is what keeps it alive."))
        elif lra > 15:
            out.append(_f("dyn", "Dynamics", f"range {lra:.1f} LU", LOOK,
                          "Very wide: quiet parts may get lost on a phone, in a car or with earbuds. That can be right for the music.",
                          "If the quiet parts disappear on small speakers, raise them by hand (clip gain or volume automation) rather than with heavy compression.",
                          ["Automate the Main track's Utility Gain up a few dB in the quietest passages, or",
                           "Glue Compressor on Main: Ratio 2:1, slow Attack (30 ms), Release Auto, 1-2 dB of reduction at most."]))
        else:
            out.append(_f("dyn", "Dynamics", f"range {lra:.1f} LU", FINE,
                          f"A healthy amount of movement between loud and quiet, and the peaks are {plr:.0f} dB above the average.",
                          "Add no compression for loudness. It doesn't need it."))

    # ---- low end
    ls, lc = m["low_side"], m["low_corr"]
    if m["low_share"] > 1:
        if ls is None:
            out.append(_f("low", "Low end in mono", "mono", FINE, "The bass sits in the middle, as it should.", "Nothing to do."))
        elif lc < 0.3 or ls > -6:
            out.append(_f("low", "Low end in mono", f"side {ls:.0f} dB · correlation {lc:.2f}", FIX,
                          "The bass is very wide or out of phase between left and right. On a mono speaker, a phone or a club system, the bass can thin out or vanish.",
                          "Make everything below about 100 Hz mono.",
                          ["Utility on the Main track: Bass Mono on, at 100 Hz.",
                           "Listen to the whole mix in mono (Utility Width 0%) for a moment: the bass should stay as strong."]))
        elif lc < 0.9 or ls > -15:
            out.append(_f("low", "Low end in mono", f"side {ls:.0f} dB · correlation {lc:.2f}", LOOK,
                          "The low end is a little wide. Small speakers, earbuds and vinyl prefer bass in the middle, and mono bass sounds tighter.",
                          "Make the lows mono below about 100 Hz. It changes very little on headphones.",
                          ["Utility on the Main track: Bass Mono on, at 100 Hz."]))
        else:
            out.append(_f("low", "Low end in mono", f"correlation {lc:.2f}", FINE,
                          "The bass sits in the middle, as it should.", "Nothing to do."))
    else:
        out.append(_f("low", "Low end in mono", "little bass", FINE, "There is very little below 120 Hz, so nothing to keep in the middle.", "Nothing to do."))

    # ---- width
    if m["side"] is None or m["corr"] > 0.995:
        out.append(_f("width", "Stereo", "mono", FINE, "Left and right are the same: the mix is mono.", "Nothing to do, if mono is what you meant."))
    elif m["corr"] < -0.1:
        out.append(_f("width", "Stereo", f"correlation {m['corr']:.2f}", FIX,
                      "Left and right partly cancel each other: in mono, parts of the mix get quieter or disappear.",
                      "Look for a track with its phase flipped on one side, or a stereo widener pushed too far.",
                      ["Utility on the suspect track: try Width 100% or less, and check Phase (Ø) is off on both sides.",
                       "Check the mix in mono (Utility Width 0% on Main) after each change."]))
    elif m["corr"] < 0.2:
        out.append(_f("width", "Stereo", f"side {m['side']:.0f} dB · correlation {m['corr']:.2f}", LOOK,
                      "Very wide. It sounds big on headphones, but parts may get quieter in mono (phones, some speakers).",
                      "Check it in mono. If something important drops away, narrow that track a little.",
                      ["Utility on Main: Width 0% for a moment to hear the mono version, then back to 100%."]))
    else:
        out.append(_f("width", "Stereo", f"side {m['side']:.0f} dB · correlation {m['corr']:.2f}", FINE,
                      "A comfortable width that holds up in mono.", "Nothing to do."))

    # ---- DC
    if m["dc_db"] > -40:
        out.append(_f("dc", "DC offset", f"{m['dc_db']:.0f} dBFS", FIX,
                      "The whole waveform is shifted off center. It wastes headroom and can click at the start and end.",
                      "Remove it with a DC filter.", ["Utility on the Main track: DC on."]))
    elif m["dc_db"] > -60:
        out.append(_f("dc", "DC offset", f"{m['dc_db']:.0f} dBFS", LOOK,
                      "A small offset off center. Harmless to the ear, but easy to remove.", "Remove it with a DC filter.",
                      ["Utility on the Main track: DC on."]))
    else:
        out.append(_f("dc", "DC offset", "none", FINE, "The waveform is centered.", "Nothing to do."))

    # ---- tone (no reference: describe, don't push)
    b = m["bands"]
    if b["high"] < 0.1:
        tone = "Dark: very little above 4 kHz."
        tip = ("That can be the sound. If it sounds closed on good speakers, try a high shelf of +1 dB at about 6-8 kHz at most, "
               "and compare it with the original at the same loudness.")
    elif b["high"] > 8:
        tone = "Bright: a lot of energy above 4 kHz."
        tip = "If it sounds harsh on good speakers, try a wide cut of about 1 dB around 3-5 kHz, and compare at the same loudness."
    else:
        tone = "Balanced between lows and highs."
        tip = "Nothing to do."
    if b["sub"] > 20:
        tone += " A lot of deep sub below 40 Hz."
        tip += " Most speakers can't play the deep sub: if it isn't on purpose, a gentle low cut at about 25-30 Hz cleans it up."
    out.append(_f("tone", "Tone", f"{b['bass'] + b['sub']:.0f}% lows · " + ("under 0.1%" if b["high"] < 0.1 else f"{b['high']:.1f}%") + " highs", FINE, tone, tip,
                  ["EQ Eight on the Main track, before the Utility gain: one wide band, 1 dB at most.",
                   "Toggle it off and on at the same loudness: if you can't hear a clear improvement, leave it off."] if tip != "Nothing to do." else []))

    # ---- edges (a bounce, not a recording from the mixer)
    if not recorded:
        e = m["edges"]
        if e["end_db"] > e["body_db"] - 20 and e["tail"] < 0.05:
            out.append(_f("end", "The ending", "cut off", FIX,
                          "The sound is still going when the file ends: it stops dead, often with a click.",
                          "Let it ring out or fade it, and leave a few seconds of silence after the last sound.",
                          ["In the Arrangement, draw a fade at the end of the clips (or automate the Main track's Utility Gain down over a few seconds).",
                           "In File > Export Audio/Video, set the length to run 2-4 seconds past the last sound."]))
        elif e["tail"] < 0.5:
            fd = f"It fades over about {e['fade']:.0f} s and ends" if e["fade"] and e["fade"] >= 1 else "It ends"
            out.append(_f("end", "The ending", f"{e['tail']:.1f} s of silence after", LOOK,
                          f"{fd} right at the end of the file. Players and encoders can cut off the very last of it.",
                          "Leave 2-4 s of silence after the last sound." + (" If the ending should linger, try a longer fade." if e["fade"] and e["fade"] < 15 else ""),
                          ["In File > Export Audio/Video, set the length to run 2-4 seconds past the last sound."]))
        elif e["tail"] > 10:
            out.append(_f("end", "The ending", f"{e['tail']:.0f} s of silence after", LOOK,
                          "A long stretch of silence at the end.", "Trim it to a few seconds, unless the silence is part of the piece.",
                          ["In File > Export Audio/Video, end the selection a few seconds after the last sound."]))
        else:
            fd = f" after a {e['fade']:.0f} s fade" if e["fade"] and e["fade"] >= 1 else ""
            out.append(_f("end", "The ending", f"{e['tail']:.1f} s of silence after", FINE,
                          f"It ends cleanly{fd}, with a little silence after.", "Nothing to do."))
        if e["first_sample"] > 0.02 or (e["lead"] < 0.005 and e["start_db"] > e["body_db"] - 12):
            out.append(_f("start", "The start", "starts mid-sound", LOOK,
                          "The file starts with sound already playing, which can click.",
                          "Add a very short fade-in (5-10 ms), or start the export a moment earlier.",
                          ["In the Arrangement, drag the clip's fade-in handle a few milliseconds, or start the export selection just before the first note."]))
        elif e["lead"] > 2:
            out.append(_f("start", "The start", f"{e['lead']:.1f} s of silence first", LOOK,
                          "A long silence before the music starts.", "Trim it to under half a second, unless it's on purpose.",
                          ["In File > Export Audio/Video, start the selection just before the first sound."]))
        else:
            out.append(_f("start", "The start", f"{e['lead']:.2f} s of silence first", FINE, "It starts cleanly.", "Nothing to do."))

    # ---- delivery
    fmt = m.get("format") or {}
    lossy = str(fmt.get("format", "")).upper() in ("MP3", "M4A", "AAC", "OGG", "OPUS") or fmt.get("subtype") in ("MPEG_LAYER_III", "VORBIS", "OPUS", "decoded")
    if recorded:
        out.append(_f("delivery", "Delivery", "recorded from the mixer", FINE,
                      "This is the mixer as it plays, a sketch of the finished track.",
                      "Before release, bounce it from Live and check the bounce here."))
    elif lossy:
        out.append(_f("delivery", "Delivery", str(fmt.get("format", "lossy")), LOOK,
                      "This is a compressed file (MP3, AAC...). It changes peaks and highs, so the numbers are a little off.",
                      "Check a WAV or AIFF bounce before release."))
    else:
        out.append(_f("delivery", "Delivery", _fmt_said(fmt, m["sr"]), FINE,
                      "Deliver WAV or FLAC at 24-bit with the ceiling at -1 dBTP; most distributors take that as it is.",
                      "For a CD, also make a 16-bit copy with dither on.",
                      ["File > Export Audio/Video: WAV, 24 bit, Normalize off. For CD: 16 bit with Dither on (Triangular or POW-r 1)."]))
    return out


def _fmt_said(fmt, sr):
    sub = str(fmt.get("subtype", ""))
    bits = {"PCM_16": "16-bit", "PCM_24": "24-bit", "PCM_32": "32-bit", "FLOAT": "32-bit float", "DOUBLE": "64-bit float"}.get(sub, "")
    return " · ".join(x for x in (str(fmt.get("format", "")), f"{(fmt.get('sr') or sr) / 1000:g} kHz", bits) if x)


def compare(m, refs):
    """Findings against reference tracks (their average): balance, range, width. Plain differences; the
    reference's loudness is not a target."""
    if not refs:
        return []
    out = []
    avg = lambda k: float(np.mean([r["bands"][k] for r in refs]))
    diffs = []
    for lo, hi, key, label, rng in BANDS:
        a, r = m["bands"][key], avg(key)
        if a + r < 0.05:  # both all but empty: nothing to compare
            continue
        d = 10 * math.log10((a + 1e-4) / (r + 1e-4))
        diffs.append((d, label, rng))
    big = [x for x in sorted(diffs, key=lambda x: -abs(x[0])) if abs(x[0]) >= 3][:2]
    names = "the reference" if len(refs) == 1 else f"the {len(refs)} references"
    if big:
        said = "; ".join(f"{abs(d):.0f} dB {'more' if d > 0 else 'less'} {label.lower()} ({rng})" for d, label, rng in big)
        out.append(_f("ref_tone", "Balance vs reference", said.split(";")[0], LOOK,
                      f"Compared with {names}: {said}.",
                      "Only if you want it closer to the reference: a different balance can be the point. Use one wide EQ band, "
                      "1-2 dB at most, and compare at the same loudness. Big differences belong in the mix, not the master.",
                      ["EQ Eight on the Main track: a wide bell or shelf (Q about 0.7) toward the reference, 1-2 dB at most."]))
    else:
        out.append(_f("ref_tone", "Balance vs reference", "close", FINE, f"The balance of lows, mids and highs is close to {names}.", "Nothing to do."))
    rl = [r["lra"] for r in refs if r["lra"] is not None]
    if rl and m["lra"] is not None:
        r = float(np.mean(rl))
        word = "more even than" if m["lra"] < r - 2 else "more dynamic than" if m["lra"] > r + 2 else "about as dynamic as"
        out.append(_f("ref_dyn", "Dynamics vs reference", f"{m['lra']:.1f} vs {r:.1f} LU", FINE,
                      f"Yours is {word} {names}.", "Nothing to do: match the music, not the reference."))
    rs = [r["side"] for r in refs if r["side"] is not None]
    if rs and m["side"] is not None:
        r = float(np.mean(rs))
        d = m["side"] - r
        word = "wider than" if d > 3 else "narrower than" if d < -3 else "about as wide as"
        out.append(_f("ref_width", "Width vs reference", f"side {m['side']:.0f} vs {r:.0f} dB", FINE,
                      f"Yours is {word} {names}.", "Nothing to do unless it bothers you: width is mostly a mix decision."))
    loud = [r["lufs"] for r in refs if r["lufs"] is not None]
    if loud:
        r = float(np.mean(loud))
        out.append(_f("ref_loud", "Loudness vs reference", f"{m['lufs']:.1f} vs {r:.1f} LUFS", FINE,
                      f"{names[0].upper() + names[1:]} {'is' if len(refs) == 1 else 'are'} {abs(r - m['lufs']):.1f} dB {'louder' if r > m['lufs'] else 'quieter'}.",
                      "Don't chase it: streaming plays both at about -14 LUFS. Compare them at the same loudness."))
    return out


def chain(m, fs):
    """The steps on Live's Main track, in order (the devices the findings ask for, plus a limiter as a safety net)."""
    gain, limit, _ = gain_plan(m)
    by = {f["key"]: f for f in fs}
    steps = []
    if by.get("dc", {}).get("verdict") in (LOOK, FIX) or by.get("low", {}).get("verdict") in (LOOK, FIX):
        bits = []
        if by.get("low", {}).get("verdict") in (LOOK, FIX):
            bits.append("Bass Mono on, at 100 Hz")
        if by.get("dc", {}).get("verdict") in (LOOK, FIX):
            bits.append("DC on")
        steps.append(dict(device="Utility", what=", ".join(bits) + "."))
    if by.get("ref_tone", {}).get("verdict") == LOOK or (by.get("tone") and by["tone"]["live"]):
        steps.append(dict(device="EQ Eight (optional)", what="One wide band, 1 dB at most, only if you hear the need."))
    if gain and not limit:
        steps.append(dict(device="Utility", what=f"Gain {gain:+.1f} dB."))
    if limit:
        steps.append(dict(device="Limiter", what=f"Ceiling {CEILING:.1f} dB, True Peak on, Gain {gain:+.1f} dB. A few dB of reduction on the loudest hits only."))
    else:
        steps.append(dict(device="Limiter", what=f"Ceiling {CEILING:.1f} dB, True Peak on, Gain 0 dB: a safety net that should hardly ever act."))
    return steps


def summary(m, fs):
    gain, limit, _ = gain_plan(m)
    fixes = [f for f in fs if f["verdict"] == FIX]
    looks = [f for f in fs if f["verdict"] == LOOK and f["key"] != "loudness"]
    if fixes:
        names = ", ".join(f["title"].lower() for f in fixes)
        return f"{len(fixes)} thing{'s' if len(fixes) > 1 else ''} to fix before release: {names}."
    more = f" {len(looks)} more thing{'s' if len(looks) > 1 else ''} worth a look." if looks else ""
    if gain:
        how = f" ({limit:.1f} dB of it through a limiter)" if limit else ""
        return f"Ready to release with {gain:+.1f} dB of gain{how}.{more}"
    if looks:
        return f"Ready to release as it is.{more}"
    return "Ready to release as it is. Nothing needs doing."


def check(main, refs=(), recorded=False):
    refs = list(refs)
    fs = findings(main, recorded) + compare(main, refs)
    order = {FIX: 0, LOOK: 1, FINE: 2}
    fs.sort(key=lambda f: order[f["verdict"]])
    gain, limit, _ = gain_plan(main)
    return dict(summary=summary(main, fs), gain=gain, limit=limit, findings=fs, chain=chain(main, fs),
                main=main, refs=refs, targets=dict(streaming=TARGET, apple=APPLE, ceiling=CEILING))


# ---------------------------------------------------------------------------------------------------- the page's request

def _one(item):
    """A file on disk ({file}) or one dropped into the page ({b64, name}; {wav, name}: the mixer recorded): measured."""
    if item.get("file"):
        return measure(item["file"])
    data = item.get("b64") or item.get("wav")
    if not data:
        raise ValueError("no file given")
    raw = base64.b64decode(str(data).split(",")[-1])
    key = ("bytes", hashlib.sha1(raw).hexdigest())
    name = Path(str(item.get("name") or "dropped.wav")).name
    if key not in _CACHE:
        with tempfile.TemporaryDirectory(prefix="dc-master-") as tmp:  # analysed here, then deleted
            p = Path(tmp) / ("audio" + (Path(name).suffix or ".wav"))
            p.write_bytes(raw)
            y, sr, fmt = load(p)
        _remember(key, measure_audio(y, sr, fmt))
    return dict(_CACHE[key], name=name, path=None)


def run(req):
    """serve.py's /api/master: {main: {file} | {b64, name} | {wav, name}, refs: [...], recorded: bool}."""
    with _LOCK:
        main = _one(req.get("main") or {})
        refs = []
        for r in (req.get("refs") or [])[:4]:
            try:
                refs.append(_one(r))
            except Exception as e:
                raise ValueError(f"reference {r.get('file') or r.get('name') or ''}: {e}")
        return check(main, refs, recorded=bool(req.get("recorded")))
