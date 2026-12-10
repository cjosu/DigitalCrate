"""A Vocal Chopper's vocals cleaned: a song's vocals stem with its backing voices taken out (a karaoke model's lead
vocal) and then its reverb (a de-reverb model), both by audio-separator (config.VCLEAN_MODELS). Made once a song, in
the background (its own process, below the app's priority, one song at a time) the first time a chopper deals that
song, and kept beside its stems (t<id>/vocals-clean<VCLEAN_V>.flac, sample for sample in time with vocals.flac). A
chopper's slot says whether it plays them (clean: on unless False); until a song's are made it plays the stem as it
is, so a chopper never waits for them."""
import subprocess
import sys
import threading

import numpy as np

from .. import config as C
from . import core

VCLEAN_V = 2   # bump when the models, their order or what is done to them change (the file's name carries it; 2: the
#               de-reverb softened, vclean_soft)


def vclean_file(track):
    return core.DIR / f"t{int(track)}" / f"vocals-clean{VCLEAN_V}.flac"


def vclean_ready(track):
    """True when the song's clean vocals are on disk and current (newer than its vocals stem)."""
    src = core.DIR / f"t{int(track)}" / "vocals.flac"
    try:
        return vclean_file(track).stat().st_mtime_ns >= src.stat().st_mtime_ns
    except OSError:
        return False


_VC_LOCK = threading.Lock()   # guards the sets below
_VC_RUN = threading.Lock()    # one song cleaned at a time
_VC_BUSY = set()              # tracks queued or running: asked for once
_VC_FAILED = set()            # tracks that could not be cleaned this run: played as they are, not asked again


def vclean_make(track):
    """Clean one song's vocals in a process of its own (vclean_song there), below the app's CPU and disk priority, so
    its models never sit in the app's memory. Raises when it fails (and at once with DIGITALCRATE_NO_VCLEAN set: the
    tests' songs are never run through the models)."""
    import os
    if os.environ.get("DIGITALCRATE_NO_VCLEAN"):
        raise RuntimeError("cleaning vocals is off (DIGITALCRATE_NO_VCLEAN)")
    r = subprocess.run([sys.executable, "-m", "digitalcrate.mix.vclean", str(int(track))], capture_output=True, text=True,
                       env=dict(os.environ, DC_PRIORITY="10,utility"))   # (as a job the app starts: __main__._priority)
    if r.returncode or not vclean_ready(track):
        raise RuntimeError(((r.stderr or r.stdout).strip().splitlines() or ["no file written"])[-1])


def vclean_start(track):
    """Clean the song's vocals in the background, once. -> True when they are now (or already) on their way; False when
    ready, failed before, or the song has no vocals stem."""
    t = int(track)
    with _VC_LOCK:
        if t in _VC_BUSY:
            return True
        if t in _VC_FAILED or vclean_ready(t) or not (core.DIR / f"t{t}" / "vocals.flac").exists():
            return False
        _VC_BUSY.add(t)

    def work():
        try:
            with _VC_RUN:
                if not vclean_ready(t):
                    vclean_make(t)
        except Exception as e:
            _VC_FAILED.add(t)
            print(f"    vocals not cleaned (t{t}): {str(e)[:120]}", flush=True)
        finally:
            with _VC_LOCK:
                _VC_BUSY.discard(t)

    threading.Thread(target=work, name=f"vclean-{t}", daemon=True).start()
    return True


def vclean_tracks(loops, clean=None):
    """The songs a chopper plays clean (its loops: a song's, or a bounce, never cleaned): clean None or True (its slot's
    clean, on unless False), those whose clean vocals are ready, the others started; a list, those already resolved
    (skip_render resolves them once, so its cache's name and its render agree); False, none. -> sorted track ids"""
    if clean is False:
        return []
    ts = {int(q["track"]) for q in loops or () if q and not q.get("bounce") and q.get("track") is not None}
    if isinstance(clean, (list, tuple)):
        return sorted(ts & {int(x) for x in clean})
    out = []
    for t in sorted(ts):
        if vclean_ready(t):
            out.append(t)
        else:
            vclean_start(t)
    return out


def vclean_pending(loops, clean=None):
    """True while a chopper with clean on plays a song as it is because its clean vocals are being made."""
    if clean is False:
        return False
    with _VC_LOCK:
        return any(q and not q.get("bounce") and q.get("track") is not None and int(q["track"]) in _VC_BUSY for q in loops or ())


def vclean_loops(L, clean=None):
    """A chopper's loops (vchop's, cleaned) with {"clean": 1} on those that play their song's clean vocals
    (vclean_tracks), so the material's cache name says so."""
    ts = set(vclean_tracks(L, clean))
    return [dict(q, clean=1) if not q.get("bounce") and q.get("track") is not None and int(q["track"]) in ts else q for q in L]


def vclean_bars(track, bar0, n):
    """The song's bars of its clean vocals, cut as vchop._vocal_bars cuts the stem's, at the library's rate. -> (2, N)"""
    import soundfile as sf
    from .prep import library
    bt = library()[int(track)]["bars"]
    nb = len(bt) - 1
    bars = max(1, min(int(n), nb))
    bar0 = max(0.0, min(float(bar0 or 0), nb - bars))
    a, b = (float(np.interp(x, np.arange(len(bt)), bt)) for x in (bar0, bar0 + bars))
    src = vclean_file(track)
    info = sf.info(str(src))
    y, sr = sf.read(str(src), start=int(a * info.samplerate), frames=max(1, int((b - a) * info.samplerate)), dtype="float32",
                    always_2d=True)
    y = np.ascontiguousarray(y.T)
    if sr != C.SR:
        from math import gcd
        from scipy.signal import resample_poly
        g = gcd(int(sr), int(C.SR))
        y = resample_poly(y, int(C.SR) // g, int(sr) // g, axis=1).astype(np.float32)
    return y


def vclean_audio(q, y, n, tv=100):
    """A chopper loop's audio as its material takes it: its song's clean vocals over the same bars (level-matched and
    its Transients shaped as y, the stem as it is, was) when q is marked clean, else y. The material's cuts come from
    y, so a chop sits on the same spot either way. A clean file that cannot be read, or reads another length: y."""
    if not q.get("clean"):
        return y
    from .loops import skip_gain
    from .render import transients_loop
    try:
        z = vclean_bars(q["track"], q.get("bar0") or 0, n)
    except (FileNotFoundError, KeyError, OSError, TypeError, ValueError, IndexError, RuntimeError):
        return y
    if z.shape[0] == 1:
        z = np.repeat(z, 2, 0)
    z = z[:2]
    if z.shape != y.shape:
        return y
    z = (z * skip_gain(z)).astype(np.float32)
    return transients_loop(z, C.SR, tv) if tv < 100 else z


# ---- the work itself (in its own process: python -m digitalcrate.mix.vclean <track>)
VCLEAN_GONE = 15.0   # dB: a stage that leaves less than this of a sounding stretch took it all for what it removes
VCLEAN_WIN = 0.4     # s: judged over this window, and faded back in over it
VCLEAN_SPLIT = 6000.0   # Hz: a softened stage acts below this only (its mask flickers into a hiss above it)
VCLEAN_MED = 9          # STFT frames (12 ms apart): a softened stage's mask, a median over this many in time...
VCLEAN_BINS = 5         # ...then a mean over this many bins (21.5 Hz apart) in frequency


def vclean_keep(x, y, sr=None):
    """A stage's output y, except where it took all of a sung stretch of its input x (within 20 dB of x's loud level,
    y VCLEAN_GONE dB or more under it over VCLEAN_WIN): a karaoke model hears a chorus of stacked voices, or a voice it
    takes for backing, as no lead at all. There x stays, faded in and out over the window, so a chop is never left
    silent. (2, n) each -> (2, n)"""
    sr = sr or C.SR
    F = max(1, int(0.01 * sr))
    nf = x.shape[1] // F
    if not nf:
        return y

    def e(z):   # (the energy over the window, in 10 ms frames)
        f = (z[:, :nf * F].astype(np.float64) ** 2).mean(0).reshape(nf, F).mean(1)
        W = max(1, int(VCLEAN_WIN * sr / F))
        return np.convolve(f, np.ones(W) / W, "same") + 1e-12
    ex, ey = e(x), e(y)
    dx = 10 * np.log10(ex)
    gone = (dx > np.percentile(dx, 95) - 20) & (10 * np.log10(ey) < dx - VCLEAN_GONE)
    if not gone.any():
        return y
    W = max(1, int(VCLEAN_WIN * sr / F))
    m = np.clip(np.convolve(gone.astype(np.float64), np.ones(W) / W, "same") * 2, 0, 1)   # (all of x inside, faded at the edges)
    m = np.interp(np.arange(x.shape[1]), np.arange(nf) * F + F / 2, m).astype(np.float32)
    return (y * (1 - m) + x * m).astype(np.float32)


def vclean_soft(x, y, sr=None):
    """A stage's output y made gentler on its input x: y's own mask (|Y|/|X|, at most 1) smoothed (a median over
    VCLEAN_MED frames, a mean over VCLEAN_BINS bins) and laid on x, so it no longer flickers from frame to frame (the
    watery, hissing "musical noise"); and above VCLEAN_SPLIT x as it was (a zero-phase crossover, 1 kHz wide). By ear,
    the de-reverb's hiss and aliasing on wet, lossy vocals was there; measured on 9 songs it halves the mask's flicker
    under 8 kHz and takes it to the input's own above, for about 4 dB less taken off the reverb tails. (2, n) -> (2, n)"""
    import scipy.signal as ss
    from scipy.ndimage import median_filter, uniform_filter1d
    sr = sr or C.SR
    n, hop = 2048, 512
    z = np.zeros_like(y)
    for ch in range(y.shape[0]):
        _, _, X = ss.stft(x[ch], sr, nperseg=n, noverlap=n - hop)
        _, _, Y = ss.stft(y[ch], sr, nperseg=n, noverlap=n - hop)
        G = np.clip(np.abs(Y) / (np.abs(X) + 1e-8), 0, 1).astype(np.float32)
        del Y
        G = uniform_filter1d(median_filter(G, size=(1, VCLEAN_MED)), VCLEAN_BINS, axis=0)
        z[ch] = ss.istft(X * G, sr, nperseg=n, noverlap=n - hop)[1][:y.shape[1]]
    F = np.fft.rfft(z - x, axis=1)
    f = np.fft.rfftfreq(x.shape[1], 1 / sr)
    g = 0.5 - 0.5 * np.cos(np.pi * np.clip((VCLEAN_SPLIT + 500 - f) / 1000, 0, 1))   # (1 below, 0 above, raised cosine)
    return (x + np.fft.irfft(F * g, x.shape[1], axis=1)).astype(np.float32)


def vclean_song(track):
    """Clean one song's vocals stem: each of config.VCLEAN_MODELS in turn (audio-separator, its wanted stem; then
    vclean_keep or vclean_soft as it is marked), the result the stem's length, written beside it."""
    import soundfile as sf
    from .. import models
    from .core import _cache_output
    src = core.DIR / f"t{int(track)}" / "vocals.flac"
    x, sr = sf.read(str(src), dtype="float32", always_2d=True)
    x = np.ascontiguousarray(x.T)
    if sr != C.SR:
        from scipy.signal import resample_poly
        x = resample_poly(x, C.SR, sr, axis=1).astype(np.float32)
    if x.shape[0] == 1:
        x = np.repeat(x, 2, 0)
    tmp = C.DATA_DIR / "tmp_sep"
    tmp.mkdir(parents=True, exist_ok=True)
    cur, made = src, []
    try:
        for model, stem, how in C.VCLEAN_MODELS:
            y = models.separator_stem(cur, x.shape[1], model, stem)
            x = vclean_keep(x, y) if how == "keep" else vclean_soft(x, y) if how == "soft" else y
            cur = tmp / f"vclean-t{int(track)}-{len(made)}.wav"
            sf.write(str(cur), x.T, C.SR, subtype="FLOAT")
            made.append(cur)
        with _cache_output(vclean_file(track)) as out:
            sf.write(str(out), x.T, C.SR, format="FLAC", subtype="PCM_16")
    finally:
        for f in made:
            f.unlink(missing_ok=True)


if __name__ == "__main__":
    from ..__main__ import _priority
    from ..memguard import wait
    _priority()
    wait("cleaning vocals")
    vclean_song(int(sys.argv[1]))


# loops (before this module) hashes a chopper's clean songs through this (its VOCAL hooks)
from . import loops as _LP   # noqa: E402
_LP.VOCAL["clean"] = vclean_tracks
