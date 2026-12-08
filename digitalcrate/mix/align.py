"""Kick and bass phase alignment: a bass part moved a few milliseconds and/or inverted so its lows add to the kick's
(docs/guide.md, Mixing and effects). align = {ms, pol, corr}: ms how much later the bass plays (+ delayed, - advanced),
within +-MAX_MS; pol +1 or -1; corr the normalized low-band correlation reached. Nil: {ms: 0, pol: 1}."""
import numpy as np

from .render import render
from .core import DRUM_ROLES
from .prep import tops_prepared
from .groove import clean_groove

MAX_MS = 8.0        # half a cycle at 60 Hz; the polarity covers the other half
LOW_HZ = 150.0
MIN_CORR = 0.15     # a weaker peak is no alignment
NEAR_BEST = 0.95     # of the best |r|: among the lags this good, the smallest shift wins
MIN_KICK_DB = -60.0  # a kick low band quieter than this (RMS, dBFS) has nothing to align to
SMOOTH_MS = 20.0    # the kick's envelope weight
_CACHE = {}


def low(y, sr):
    """The mono sum of y (channels, frames) low-passed at LOW_HZ, zero phase."""
    from scipy.signal import butter, sosfiltfilt
    m = np.asarray(y, np.float64)
    m = m.mean(axis=0) if m.ndim == 2 else m
    if len(m) < 64:
        return m
    return sosfiltfilt(butter(4, LOW_HZ, "low", fs=sr, output="sos"), m)


def _nil(corr=0.0):
    return dict(ms=0.0, pol=1, corr=round(float(corr), 3))


def align(kick, bass, sr):
    """How to move bass (channels, frames) so it adds to kick (the same tempo; the shorter is tiled to the longer, as
    loops): the circular correlation of the low bands, the kick's envelope as weight, over +-MAX_MS. -> {ms, pol, corr}"""
    kick, bass = np.asarray(kick), np.asarray(bass)
    N = max(kick.shape[-1], bass.shape[-1])
    if N < 1024:
        return _nil()
    lk, lb = low(kick, sr), low(bass, sr)
    lk, lb = np.resize(lk, N), np.resize(lb, N)   # (np.resize repeats: a loop tiled)
    if float(np.sqrt(np.mean(lk ** 2))) < 10 ** (MIN_KICK_DB / 20):
        return _nil()
    win = max(1, int(SMOOTH_MS * sr / 1000))
    cs = np.concatenate(([0.0], np.cumsum(np.abs(np.concatenate((lk[-win:], lk))))))   # (circular moving average)
    env = (cs[win + 1:win + 1 + N] - cs[1:1 + N]) / win
    w = env / (env.max() or 1.0)
    a, b = w * lk, w * lb
    den = float(np.sqrt(np.sum(a * a) * np.sum(b * b)))
    if den <= 0:
        return _nil()
    r = np.fft.irfft(np.conj(np.fft.rfft(a)) * np.fft.rfft(b), N) / den   # r[t] = sum a[i] * b[i + t]
    reach = int(MAX_MS * sr / 1000)
    lags = np.arange(-reach, reach + 1)
    v = r[lags % N]
    a = np.abs(v)
    best = float(a.max())
    peaks = np.flatnonzero((a >= np.r_[a[1:], 0]) & (a >= np.r_[0, a[:-1]]) & (a >= NEAR_BEST * best))  # (the peaks as good as
    i = int(peaks[np.argmin(np.abs(lags[peaks]))])  # the best, within NEAR_BEST: of those, the smallest shift; a loop is never
    # moved 8 ms when a peak as good sits at 0.3)
    corr = abs(float(v[i]))
    if corr < MIN_CORR:
        return _nil(corr)
    ms = round(-float(lags[i]) * 1000.0 / sr, 1)   # (the bass is late by lags[i]: advance it back)
    return dict(ms=ms + 0.0, pol=1 if v[i] >= 0 else -1, corr=round(corr, 3))


def apply(y, sr, al):
    """y (channels, frames) shifted circularly by al["ms"] and multiplied by al["pol"] (nil or None: y itself)."""
    if not al or (not al.get("ms") and (al.get("pol") or 1) == 1):
        return y
    k = int(round(float(al.get("ms") or 0) * sr / 1000))
    return np.roll(y, k, axis=1) * (-1 if (al.get("pol") or 1) < 0 else 1)


def _render(req, bpm):
    """A part as the page's render request says (api/stems/render's reading of it). -> path"""
    from .render import parse_cut, parse_pr
    with_tops = req["stem"] in DRUM_ROLES and tops_prepared(req["track"]) and req.get("whole") is not True
    cut, xf = req.get("cut"), req.get("xf") or 0
    if isinstance(cut, str):
        text, _, x = cut.partition("~")
        cut, xf = parse_cut(text), int(x or 0)
    pr = req.get("pr")
    return render(req["track"], req["stem"], req["bar0"], req["n"], bpm, req.get("semis") or 0, req.get("k") or 1,
                  legacy=req.get("legacy") is True, with_tops=with_tops, cond=req.get("cond"), cut=cut, xf=xf,
                  pr=parse_pr(pr) if isinstance(pr, str) else pr, back=req.get("back") is True,
                  groove=clean_groove(req.get("groove")))


def align_parts(kick_req, bass_req, bpm):
    """The alignment of a bass part to a drums part, both as the page's render requests. Cached by the two rendered
    files. -> {ms, pol, corr}"""
    import soundfile as sf
    fk, fb = _render(kick_req, bpm), _render(bass_req, bpm)
    key = (fk.name, fb.name)
    if key not in _CACHE:
        k, ksr = sf.read(str(fk), dtype="float32", always_2d=True)
        b, bsr = sf.read(str(fb), dtype="float32", always_2d=True)
        _CACHE[key] = align(k.T, b.T, ksr) if ksr == bsr else _nil()
        if len(_CACHE) > 256:
            _CACHE.pop(next(iter(_CACHE)))
    return dict(_CACHE[key])
