"""Rendering a part: n bars of one stem at the mixer's tempo and key, cleaned, cut, pitched by areas (render())."""
import hashlib
import re
import threading
from contextlib import nullcontext

import numpy as np

from .. import basscond, config as C
from . import core, prep
from .core import _cache_output, DRUM_ROLES, PEAK_RATE, ROLES
from .prep import library, PEAK_CEILING, TARGET_RMS, tops_prepared, tops_ready
from .groove import OFF_GRID, song_map


# ---------------------------------------------------------------- rendering a part

def src_bars(n, k):
    """How many of the song's bars a part of n mixer bars takes."""
    return max(1, int(n * k + 0.5))


def half_bar(x):
    """A part's first bar to the nearest quarter bar (the track's snap: 1, 1/2 or 1/4 bar); an int when whole, so a whole
    bar's cache keys and file names are as they were."""
    v = round(float(x) * 4) / 4
    return int(v) if v.is_integer() else v


def clean_fades(fade, beats):
    """A stem track's fade in and fade out, (in, out) in beats of its loop as it plays: neither below 0, the two
    together no longer than the loop. (0, 0) for none."""
    fi, fo = (list(fade or ()) + [0, 0])[:2]
    fi = max(0.0, min(float(fi or 0), beats))
    fo = max(0.0, min(float(fo or 0), beats - fi))
    return round(fi, 4), round(fo, 4)


def fade_loop(y, fi, fo, beat):
    """y (channels, frames), a loop, faded in over its first fi beats and out over its last fo (beat: frames a beat),
    each a straight line in level as the mixer plays it (TRACKS.faded) and the Live set's Utility draws it."""
    y = y.copy()
    a, b = int(round(fi * beat)), int(round(fo * beat))
    if a:
        y[:, :a] *= np.arange(a, dtype=np.float32) / a
    if b:
        y[:, -b:] *= np.arange(b, 0, -1, dtype=np.float32)[None, :] / b
    return y


def clean_tenv(v):
    """A stem track's Transients (BL.tenvOf: Live's Transient Envelope), 0..100; 100 (or none) for none."""
    try:
        return max(0, min(100, int(round(float(v)))))
    except (TypeError, ValueError):
        return 100


def transient_hits(y, sr):
    """The hits in a loop y (channels, frames), as TR.hits finds them: frame indices, ascending."""
    d = np.asarray(y, dtype=np.float64).mean(axis=0)
    n, hop = len(d), 256
    d = d - np.roll(d, 1)   # (the first difference, round the loop's end)
    F = -(-n // hop)
    e = np.zeros(F * hop)
    e[:n] = d * d
    cnt = np.full(F, hop, dtype=np.float64)
    cnt[-1] = n - (F - 1) * hop
    E = 10 * np.log10((e.reshape(F, hop).sum(axis=1) + 1e-12) / cnt)
    N = E - np.maximum(np.roll(E, 1), np.roll(E, 2))
    gap, top = int(np.ceil(0.05 * sr / hop)), E.max()
    peaks = []
    for f in range(F):
        if N[f] < 6 or E[f] < top - 45 or N[f] < N[f - 1] or N[f] < N[(f + 1) % F]:
            continue
        if peaks and f - peaks[-1] < gap:
            if N[f] > N[peaks[-1]]:
                peaks[-1] = f
        else:
            peaks.append(f)
    if len(peaks) > 1 and peaks[0] + F - peaks[-1] < gap:
        peaks = peaks[:-1] if N[peaks[0]] >= N[peaks[-1]] else peaks[1:]
    pre, out = int(round(0.001 * sr)), []
    for f in peaks:
        a, b = max(0, (f - 1) * hop), min(n, (f + 1) * hop)
        w = np.abs(d[a:b])
        i = a + int(np.argmax(w >= w.max() / 4))
        out.append((i - pre) % n)
    return sorted(out)


def tenv_gain(n, sr, hits, v):
    """Transients' gain a frame (TR.tenvGain): at each hit, 1 ms up to full from where the last fade had got to, then
    down by e every 3 ms · 2^(v/10); before the first hit the last one's fade, a loop on. No hits: all 1."""
    g = np.ones(n, dtype=np.float32)
    if not hits:
        return g
    A, K = max(1, int(round(0.001 * sr))), 1 / (0.003 * 2 ** (v / 10) * sr)
    fade = lambda t: np.exp(-np.maximum(0, t - A) * K)
    starts = list(hits) + [n]
    first = hits[0]
    g[:first] = fade(np.arange(first) - (hits[-1] - n))
    for j, h in enumerate(hits):
        frm = g[h - 1] if h else float(fade(np.array([h - (hits[-1] - n)]))[0])
        t = np.arange(starts[j + 1] - h, dtype=np.float64)
        seg = fade(t)
        r = t < A
        seg[r] = frm + (1 - frm) * t[r] / A
        g[h:starts[j + 1]] = seg
    return g


def transients_loop(y, sr, v):
    """y (channels, frames), a loop, each sound faded out after its hit as the mixer plays it (TR.faded), v < 100."""
    return (y * tenv_gain(y.shape[1], sr, transient_hits(y, sr), v)[None, :]).astype(np.float32)


def tame(ref: np.ndarray) -> np.ndarray:
    """Hold the kit's peaks to PEAK_CEILING with a short, loop-aware gain curve."""
    from scipy.ndimage import maximum_filter1d, minimum_filter1d, uniform_filter1d

    w = int(0.004 * C.SR) | 1
    env = maximum_filter1d(np.abs(ref).max(0), w, mode="wrap")
    gain = np.minimum(1.0, PEAK_CEILING / np.maximum(env, 1e-9))
    return uniform_filter1d(minimum_filter1d(gain, w, mode="wrap"), w, mode="wrap").astype(np.float32)


STRETCHES = (0.5, 1.0, 2.0)  # a piece at twice the speed, as it is, or at half the speed (twice as long)


def clean_cut(cut, nb):
    """A splice as ((first bar, bars, backwards, stretch, repeats), ...); () if there is none. Bars are in half bars
    and inside the song. A piece comes in as [first bar, bars, backwards?, stretch?, repeats?]:
      first bar None: a rest (silence for that many bars);
      stretch: 0.5, 1 or 2: it takes that many times its length to play (its pitch kept);
      repeats: it plays that many times over before the next piece."""
    out = []
    for piece in cut or ():
        piece = list(piece) + [0, 1, 1][max(0, len(piece) - 2):]
        ln = max(0.5, round(float(piece[1]) * 2) / 2)
        st = min(STRETCHES, key=lambda v: abs(v - float(piece[3] or 1)))
        reps = max(1, min(16, int(piece[4] or 1)))
        if piece[0] is None:
            out.append((None, min(ln, 16.0), False, 1.0, reps))
            continue
        b = max(0.0, min(round(float(piece[0]) * 2) / 2, nb - 0.5))
        ln = min(ln, nb - b)
        if ln >= 0.5:
            out.append((b, ln, bool(piece[2]), st, reps))
    return tuple(out)


def cut_key(cut):
    """'2+1,10+0.5r,_+1,4+1s2x3': the pieces as text (r backwards, s stretch, x repeats, _ a rest)."""
    return ",".join(("_" if b is None else f"{b:g}") + f"+{ln:g}" + ("r" if rv else "") + (f"s{st:g}" if st != 1 else "")
                    + (f"x{reps}" if reps > 1 else "") for b, ln, rv, st, reps in cut)


def parse_cut(text):
    out = []
    for piece in (text or "").split(","):
        m = re.fullmatch(r"(_|[\d.]+)\+([\d.]+)(r?)(?:s([\d.]+))?(?:x(\d+))?", piece)
        if m:
            out.append([None if m[1] == "_" else float(m[1]), float(m[2]), bool(m[3]), float(m[4] or 1), int(m[5] or 1)])
    return out or None


def cut_bars(cut):
    """How many of the song's bars a splice takes to play."""
    return sum(ln * st * reps for _, ln, _, st, reps in cut)


# "Clean" on an Other or Vocals track: a separated stem keeps a little of the drums (quiet hits behind the part). A
# second separation pass finds almost none of it; splitting the stem's spectrogram into what holds (horizontal: notes)
# and what strikes (vertical: hits) by median filters, and keeping what holds, does: measured on three 8-bar parts of
# one song, how far the part's onsets follow the drums stem's fell from 0.50-0.61 to 0.09-0.13 (strength 1) for
# 0.4-0.5 dB of level, and to about 0 for 1 dB (strength 2). It can soften the part's own attacks: a switch, off unless
# you turn it on.
CLEANABLE = ("other", "vocals")
CLEAN_MARGIN = {1: 1.0, 2: 2.0}  # cond -> the margin by which a bin must be more held than struck to be kept whole
CLEAN_V = 1  # bump when Clean sounds different: its cuts and the renders made from them are keyed by it


def _declick(y, margin):
    """y (2, n) with its percussive part taken out (librosa's harmonic-percussive split, soft masks). Same length."""
    import librosa
    out = np.zeros_like(y)
    for c in range(y.shape[0]):
        S = librosa.stft(np.ascontiguousarray(y[c]), n_fft=2048, hop_length=512)
        H, _ = librosa.decompose.hpss(S, margin=float(margin), kernel_size=(31, 31))
        out[c] = librosa.istft(H, hop_length=512, length=y.shape[1])
    return out.astype(np.float32)


# "Tune" on a Vocals track: the part's notes pulled to the mixer's key (retune.note_curve: Strength, the share of the
# way; Glide, how slowly within a note, 0 the hard step). The loop is already shifted to that key (its semitones and
# cents), so its pitch is compared with the key's own notes. The voice is re-pitched by Rubber Band with its formants
# kept, its map moved onto the beat (retune.RB_LEAD), or by Praat's overlap-add where Rubber Band isn't installed; both
# keep its timing: the tape-style "vari"
# the sample editor uses moves it off the bar (a +30-cent pull held 2 s puts it 35 ms late). Its pitch is tracked once
# a song (contour(), beside the stem, as peaks() keeps its picture) and read from there for every loop.
TUNABLE = ("vocals",)
TUNE_V = 1         # bump when Tune sounds different: its renders are keyed by it
TUNE_GLIDE = 300   # ms: the longest glide
TUNE_CTX = 0.3     # seconds of the loop given to the engine before its start and after its end (it loops), then cut away


def clean_tune(tune):
    """A Tune request {amt: 0..1, spd: ms, key: the mixer's key} as (amt to 0.01, spd in whole ms, key); None when it
    does nothing (switched off: "off", no strength, or no key it can read)."""
    from ..conform import parse_key
    if not isinstance(tune, dict) or tune.get("off"):
        return None
    try:
        amt = round(max(0.0, min(1.0, float(tune.get("amt") or 0))), 2)
        spd = int(round(max(0.0, min(TUNE_GLIDE, float(tune.get("spd") or 0)))))
        key = str(tune.get("key") or "").strip()
        parse_key(key)
    except (TypeError, ValueError):
        return None
    return (amt, spd, key) if amt > 0 and key else None


def tune_key(tune):
    """'1-0-Fm': a Tune for a cache key or a one-shot's name (parse_tune reads it back); '' for none."""
    return f"{tune[0]:g}-{tune[1]}-{tune[2]}" if tune else ""


def parse_tune(text):
    m = re.fullmatch(r"([\d.]+)-(\d+)-(.+)", str(text or ""))
    return clean_tune(dict(amt=m[1], spd=m[2], key=m[3])) if m else None


CONTOUR_V = 1  # bump when the tracking changes: the songs are tracked again


TUNE_FOLD = 15   # contour frames either side: the register a frame is folded into (FOLD)


def contour_fold(a):
    """Each voiced frame (MIDI) an octave (or two) off the median of the voiced frames around it (TUNE_FOLD either side;
    within 3 semitones of a whole octave, so a real leap stays) folded back: a frame heard an octave off is put back, a
    lone octave jump is gone (slicetune.js fold)."""
    a = np.asarray(a, np.float64)
    out, n = a.copy(), len(a)
    for i in np.flatnonzero(np.isfinite(a)):
        w = a[max(0, i - TUNE_FOLD):min(n, i + TUNE_FOLD + 1)]
        med = float(np.median(w[np.isfinite(w)]))
        d = a[i] - med
        k = float(np.floor(d / 12 + 0.5))
        if abs(d) > 6 and abs(d - 12 * k) <= 3:   # (an octave off, give or take 3: not a real leap of a fifth or a sixth)
            out[i] = a[i] - 12 * k
    return out


def contour(track, stem="vocals"):
    """The stem's pitch, tracked once (retune.fast_track) and kept beside it ("vocals-f0v1.npy", made again when the
    stem changes) -> (seconds a frame, f0 in Hz with 0 unvoiced)."""
    import soundfile as sf
    from .. import retune
    source = core.DIR / f"t{int(track)}" / f"{stem}.flac"
    out = source.with_name(f"{stem}-f0v{CONTOUR_V}.npy")
    hop = 256 / (C.SR // 2)
    try:
        if out.stat().st_mtime_ns >= source.stat().st_mtime_ns:
            return hop, np.load(out)
    except (FileNotFoundError, ValueError, OSError):
        pass
    from scipy.signal import resample_poly
    y, sr = sf.read(str(source), dtype="float32", always_2d=True)
    m = resample_poly(y.mean(1), 1, 2) if sr == C.SR else resample_poly(y.mean(1), C.SR // 2, sr)
    hop, f0 = retune.fast_track(m)
    with _cache_output(out) as tmp:
        with open(tmp, "wb") as fh:
            np.save(fh, f0)
    return hop, f0


def _contour_prepared(track, meta):
    """A freshly prepared song's vocals pitch, tracked now so a Tune never waits for it when the song is dealt."""
    if "vocals" in (meta or {}).get("stems", ()):
        contour(track, "vocals")


prep.ON_PREPARED.append(_contour_prepared)


def contour_ready(track, stem="vocals"):
    """True when the stem's contour is on disk and current (what contour() would read without tracking)."""
    source = core.DIR / f"t{int(track)}" / f"{stem}.flac"
    try:
        return source.with_name(f"{stem}-f0v{CONTOUR_V}.npy").stat().st_mtime_ns >= source.stat().st_mtime_ns
    except OSError:
        return False


_CONTOUR_LOCK = threading.Lock()  # guards the sets below
_CONTOUR_RUN = threading.Lock()   # one contour tracked at a time
_CONTOUR_BUSY = set()             # (track, stem) queued or running: asked for once
_CONTOUR_FAILED = set()           # (track, stem) that could not be tracked this run: played untuned, not asked again


def contour_start(track, stem="vocals"):
    """Track the stem's contour in the background, one at a time, once a song. -> True when it is now (or already) on its way,
    False when it is ready or failed before."""
    key = (int(track), stem)
    with _CONTOUR_LOCK:
        if key in _CONTOUR_BUSY:
            return True
        if key in _CONTOUR_FAILED or contour_ready(*key):
            return False
        _CONTOUR_BUSY.add(key)

    def work():
        try:
            with _CONTOUR_RUN:
                if not contour_ready(*key):
                    contour(*key)
        except Exception as e:
            _CONTOUR_FAILED.add(key)
            print(f"    contour not tracked: {str(e)[:100]}", flush=True)
        finally:
            with _CONTOUR_LOCK:
                _CONTOUR_BUSY.discard(key)

    threading.Thread(target=work, name=f"contour-{key[0]}", daemon=True).start()
    return True


def defer_tune(track, stem, tune):
    """A tuned request that must not wait: -> (tune to render with, pending). Its contour not tracked yet, the part is
    rendered untuned at once (None) and pending is True while the contour is tracked in the background."""
    if not tune or stem not in TUNABLE or contour_ready(track, stem):
        return tune, False
    return None, contour_start(track, stem)


def _tuned(y, tune, src_at, shift_at, hop_c, f0):
    """y (2, N), a vocal loop, with its notes pulled to the key (TUNABLE). src_at(t): the song's second each of the
    loop's seconds t plays (NaN in a rest); shift_at(t): the semitones it is shifted there; hop_c, f0: the stem's
    contour(). Exactly N frames, its timing as it was."""
    import shutil
    from .. import retune
    from ..conform import parse_key
    amt, spd, key = tune
    tonic, mode = parse_key(key)
    N = y.shape[1]
    dur = N / C.SR
    t = np.arange(0, dur, hop_c)
    s = src_at(t)
    i = np.where(np.isfinite(s), np.round(np.nan_to_num(s, nan=-1) / hop_c), -1).astype(int)
    hz = np.where((i >= 0) & (i < len(f0)), f0[np.clip(i, 0, max(0, len(f0) - 1))] if len(f0) else 0, 0)
    midi = np.where(hz > 0, 69 + 12 * np.log2(np.maximum(hz, 1e-3) / 440) + shift_at(t), np.nan)
    midi = contour_fold(midi)   # (a frame heard an octave off put back in its register: never pulled an octave)
    if np.isfinite(midi).sum() < 3:
        return y
    # round the loop twice so where it comes round the curve is where it would be playing on (its note, its glide)
    c = retune.note_curve(np.r_[t, t + dur], np.r_[midi, midi], tonic % 12, mode, amt, spd)[0][len(t):]
    engine = "rb_formant" if shutil.which("rubberband") else "psola"
    X = min(int(TUNE_CTX * C.SR), N)
    ext = np.concatenate([y[:, N - X:], y, y[:, :X]], axis=1)
    te = np.r_[t[t >= dur - X / C.SR] - dur, t, t[t < X / C.SR] + dur] + X / C.SR
    ce = np.r_[c[t >= dur - X / C.SR], c, c[t < X / C.SR]]
    return retune.apply_curve(ext, te, ce, engine, rb_lead=retune.RB_LEAD)[:, X:X + N]


GROOVE_TOL = 0.001   # seconds: a groove that moves no 16th this far leaves the part as it plays plain
GROOVE_FADE_IN, GROOVE_FADE_OUT = 0.0005, 0.012  # seconds: where a warped loop comes round (its first anchor); the fade out
#                      covers the few ms the engine smears the next attack back into the loop's end
GROOVE_LEAD = 0.3    # seconds of the loop given to the engine before its first anchor and after its last, then cut away


def groove_tag(groove):
    """A target groove for a cache key: its 16 numbers to 3 places, hashed."""
    return hashlib.sha1(",".join(f"{float(v):.3f}" for v in groove).encode()).hexdigest()[:8]


def _warped(y, warp, a, b, N, stem):
    """The plain loop y (N frames: the song's bars at the tempo) bent to the groove's map by one Signalsmith Stretch
    stream (mix/ssmap.py), as Live's Complex warping bends a clip to its markers: no slice moved, no cut, no restart.
    warp: (S: the song's anchors in its frames, T: where they go in the loop's frames, key, H: which anchors are the
    song's own hits). The plain loop is read round from its first anchor to its last (it loops: what follows its end
    is its start), each hit anchor a point of the map the stream follows exactly, the stretch between hits spread
    evenly. Faded where it comes round. Exactly N frames, the first anchor at T[0]. None: the engine cannot be built
    (no C++ compiler), or too short a loop."""
    S, T, _, H = warp
    L = len(S) - 1
    P = (np.asarray(S, float) - a) * (N / max(1, b - a))   # the anchors in the plain loop's frames
    i0, i1 = int(round(P[0])), int(round(P[L]))
    M = i1 - i0
    if M < C.SR // 10 or N <= 0:
        return None
    # the engine settles over its first moments (a tone starts a quarter tone sharp for two 16ths), so it is given
    # GROOVE_LEAD of the loop before its first anchor (the loop comes round: that audio is real) and as much room after
    # its last, at the overall ratio, and only the middle is kept
    lead = int(GROOVE_LEAD * C.SR)
    lead_out = int(round(lead * N / M))
    # the run-out is the loop's start, exactly as it follows (silence or a repeated tail there, and the engine moves
    # the loop's stretch into that quiet and compresses the loop by a tenth); the next attack's smear, a few ms before
    # it, is faded out at the loop's end (GROOVE_FADE_OUT)
    src = y[:, np.arange(i0 - lead, i1 + lead) % N]
    pin, pout = [0.0, float(lead)], [0.0, float(lead_out)]
    for j in range(1, L):
        if not H[j]:
            continue
        i, o = float(P[j] - i0 + lead), float(T[j] - T[0] + lead_out)
        if i > pin[-1] and o > pout[-1] and i < M + lead and o < N + lead_out:
            pin.append(i)
            pout.append(o)
    pin += [float(M + lead), float(M + 2 * lead)]
    pout += [float(N + lead_out), float(N + 2 * lead_out)]
    from .ssmap import ss_map
    z = ss_map(src, np.array(pin), np.array(pout), N + 2 * lead_out)
    if z is None:
        return None
    z = z[:, lead_out:lead_out + N]
    z = np.pad(z, ((0, 0), (0, max(0, N - z.shape[1]))))
    fi, fo = int(GROOVE_FADE_IN * C.SR), int(GROOVE_FADE_OUT * C.SR)
    z[:, :fi] *= np.linspace(0, 1, fi, dtype=np.float32)
    z[:, N - fo:] *= np.linspace(1, 0, fo, dtype=np.float32)
    out = np.zeros((y.shape[0], N), np.float32)
    out[:, (int(round(T[0])) + np.arange(N)) % N] = z
    return out


def render(track, stem, bar0, n, bpm, semis=0.0, k=1, *, legacy=False, with_tops=None, cond=0, cut=None, xf=0, pr=None,
           fade=None, back=False, groove=None, tune=None, tenv=100):
    """n mixer bars of a stem from the song's bar bar0 (n * k of its bars), as a WAV exactly n bars long at bpm,
    shifted by semis. bar0 can be a half bar (12.5: from the middle of bar 12). Legacy saves retain the source span
    they played before track editing. -> path

    fade: (in, out) beats (clean_fades): the loop faded in at its start and out at its end, as the mixer plays a track
    with fades (the mixer fades its own copy; this is for the Live set's rendered parts). None or (0, 0): as before.
    back: the whole loop backwards, the exact mirror of the loop as it plays (a splice's pieces, each as it plays, and
    its pitch areas, which stay with the audio they shift), then faded: fade in at the start of what you hear. Its own
    file beside the plain one ("-b"); False: as before.

    cut: a splice, [[first bar, bars], ...] of the song (half bars allowed): those pieces one after the other instead
    of the one stretch from bar0; as long as they add up to at the tempo (their bars / k mixer bars).
    xf: milliseconds of crossfade at every join of a splice (and where the loop comes round): each piece runs on for
    that long into the song after its end, fading out under the next piece as it fades in. 0: a clean cut.
    pr: pitch areas, [[a, b, semis], ...] in 16th steps of the loop as it plays (clean_pr): those steps shifted that
    much more (fit_regions). Drums and tops have none. Without areas the render is exactly as before.
    cond: a bass: its conditioning (basscond.VERSION, "Even"). Other and vocals: "Clean", 1 or 2 (CLEAN_MARGIN): drum
    hits that leaked into the stem taken out of the cut before it is stretched (_declick). Drums and tops: ignored.
    groove: the mixer's groove (16 numbers a bar, mix/groove.py): the song's 16ths (its own hits, else its groove)
    moved to where the groove puts them by one continuous stretch stream (_warped); a split's kit and tops through
    the one map. None, a song without a groove, a splice, or a groove that moves no 16th by GROOVE_TOL: as before,
    the same file. Its own file otherwise ("|ssg" in the key).
    tune: Vocals only, {amt, spd, key} (clean_tune): its notes pulled to the key after it is fitted to its bars
    (_tuned), before a groove bends it, the mirror and the fades. None or no strength: as before, the same file.
    tenv: Transients, 0..99 (clean_tenv): after the mirror and before the fades, each sound faded out after its hit
    (transients_loop), as the mixer plays it. 100: as before. Its own file beside the plain one ("-t")."""
    import soundfile as sf
    from ..stretch import signalsmith
    tune = (tune if isinstance(tune, tuple) else clean_tune(tune)) if stem in TUNABLE else None
    tenv = clean_tenv(tenv)
    if fade and any(fade):
        plain = render(track, stem, bar0, n, bpm, semis, k, legacy=legacy, with_tops=with_tops, cond=cond, cut=cut, xf=xf, pr=pr,
                       back=back, groove=groove, tune=tune, tenv=tenv)
        beat = 60.0 / float(bpm) * C.SR
        fi, fo = clean_fades(fade, sf.info(str(plain)).frames / beat)
        if not (fi or fo):
            return plain
        out = plain.with_name(f"{plain.stem}-f{fi:g}-{fo:g}.wav")
        if not out.exists():
            y = sf.read(str(plain), dtype="float32", always_2d=True)[0].T
            with _cache_output(out) as tmp:
                sf.write(str(tmp), fade_loop(y, fi, fo, beat).T, C.SR, subtype="PCM_16")
        return out
    if tenv < 100:
        plain = render(track, stem, bar0, n, bpm, semis, k, legacy=legacy, with_tops=with_tops, cond=cond, cut=cut, xf=xf, pr=pr,
                       back=back, groove=groove, tune=tune)
        out = plain.with_name(f"{plain.stem}-t{tenv}.wav")
        if not out.exists():
            y = sf.read(str(plain), dtype="float32", always_2d=True)[0].T
            with _cache_output(out) as tmp:
                sf.write(str(tmp), transients_loop(y, C.SR, tenv).T, C.SR, subtype="PCM_16")
        return out
    if back:  # (read and written as 16-bit: the mirror sample for sample)
        plain = render(track, stem, bar0, n, bpm, semis, k, legacy=legacy, with_tops=with_tops, cond=cond, cut=cut, xf=xf, pr=pr,
                       groove=groove, tune=tune)
        out = plain.with_name(f"{plain.stem}-b.wav")
        if not out.exists():
            y = sf.read(str(plain), dtype="int16", always_2d=True)[0]
            with _cache_output(out) as tmp:
                sf.write(str(tmp), np.ascontiguousarray(y[::-1]), C.SR, subtype="PCM_16")
        return out
    track, requested = int(track), half_bar(bar0)
    cond = int(cond or 0) if stem == "bass" or stem in CLEANABLE else 0
    if stem == "bass" and cond not in (0, basscond.VERSION):
        raise ValueError(f"unknown bass conditioning version {cond}")
    if stem in CLEANABLE and cond not in (0, *CLEAN_MARGIN):
        raise ValueError(f"unknown clean strength {cond}")
    clean = CLEAN_MARGIN.get(cond) if stem in CLEANABLE else None  # (bass: cond is its conditioning; other, vocals: Clean)
    m = library()[track]
    split = stem in DRUM_ROLES and (tops_prepared(track, m) if with_tops is None else with_tops)
    if stem == "tops" and not split:
        raise KeyError((track, stem))
    semis = round(float(semis), 2) or 0.0
    bt = m["bars"]
    n, k = max(1, int(n)), float(k or 1)
    nb = len(bt) - 1
    old_ns = min(max(1, round(n * k)), max(1, nb - 1))
    ns = old_ns if legacy else min(src_bars(n, k), nb)
    bar0 = max(0, min(requested, nb - ns))
    cut = clean_cut(cut, nb)
    xf = max(0, min(1000, int(round(float(xf or 0))))) if cut else 0
    if cut:
        legacy = False
    L = int(round(16 * (cut_bars(cut) / k if cut else n)))  # the loop's 16th steps, as it plays
    pr = [] if stem in DRUM_ROLES else clean_pr(pr, L, whole=True)  # (a stem's areas: whole steps)
    at = lambda x: int(np.interp(x, np.arange(len(bt)), bt) * C.SR)  # a half bar: halfway between its bar lines
    a, b = at(bar0), at(bar0 + ns)  # (a whole bar: its bar line, as before)
    N = int(round((cut_bars(cut) / k if cut else n) * 240.0 / float(bpm) * C.SR))
    warp = None  # (the groove's map: (the song's anchors in its frames, where they go in the loop's frames, key))
    if groove is not None and not cut:
        tgt = [max(-OFF_GRID, min(OFF_GRID, float(v or 0))) for v in list(groove)[:16]]
        tgt += [0.0] * (16 - len(tgt))
        sm_ = song_map(m, bar0, ns, L, k)
        if sm_ is not None:
            S, H = np.asarray(sm_[0]) * C.SR, list(sm_[1])
            T = (np.arange(L + 1) + np.array([tgt[j % 16] for j in range(L + 1)])) * N / L
            if np.abs(T - (S - a) * N / max(1, b - a)).max() >= GROOVE_TOL * C.SR:
                warp = (S, T, groove_tag(tgt), H)

    def cached(start, pitch, version):
        key = f"{track}|{stem}|{start}|{n}|{k}|{float(bpm):.2f}|{pitch}|{version}"
        if cut:  # the pieces say it all (not the stretch they replace)
            key = f"{track}|{stem}|cut|{k}|{float(bpm):.2f}|{pitch}|{version}"
        if cond:  # (Clean's version only from 2 on: the renders made at 1 keep their names)
            key += f"|c{cond}" + (f"v{CLEAN_V}" if clean and CLEAN_V != 1 else "")
        if cut:
            key += "|x" + cut_key(cut) + (f"~{xf}" if xf else "")
        if pr:
            key += "|p" + pr_key(pr)
        if tune:
            key += f"|t{tune_key(tune)}v{TUNE_V}"
        if warp:
            key += f"|ssg{(m.get('groove') or {}).get('v') or 1}" + warp[2]  # (the song's groove pass version: read again, rendered again)
        return core.CACHE / f"{hashlib.sha1(key.encode()).hexdigest()[:16]}.wav"

    old_geometry = legacy and ns != min(src_bars(n, k), nb)
    suffix = "-legacy" if old_geometry else ""
    drum = stem in DRUM_ROLES
    version = "v7" if split else "v6" if drum else "v4"
    out = cached(bar0, f"{semis:.2f}", version + suffix)
    if out.exists():
        return out
    source = core.DIR / f"t{track}" / f"{stem}.flac"
    sources = (source.with_name("drums.flac"), source.with_name("tops.flac")) if split else (source,)
    # A prepared stem may have vanished while its previously rendered loop is still playable.
    if drum and not all(path.is_file() for path in sources):
        old = cached(bar0, f"{semis:.2f}", ("v5" if split else "v4") + suffix)
        if old.is_file():
            return old
    if not (split or cond or cut or pr or warp or tune) and (legacy or (ns == old_ns and not source.exists())) and semis.is_integer() and (stem != "drums" or semis == 0):
        old = cached(bar0, int(semis), "v3")
        if old.is_file():
            return old
    core.CACHE.mkdir(parents=True, exist_ok=True)
    mean_bar = float(np.median(np.diff(bt))) * C.SR  # (a rest is this long a bar)

    def read(path):
        if not cut:
            return sf.read(str(path), start=a, frames=b - a, dtype="float32", always_2d=True)[0].T
        X = min(int(xf / 1000 * C.SR), int(min(ln * st for _, ln, _, st, _ in cut) * mean_bar) // 2) if xf else 0
        events = []  # (audio: its body and X more frames to fade out over, body frames), in play order
        for b0, ln, rv, st, reps in cut:
            if b0 is None:  # a rest
                L = int(round(ln * mean_bar))
                events += [(np.zeros((2, L + X), np.float32), L)] * reps
                continue
            L, more = at(b0 + ln) - at(b0), int(np.ceil(X / st))
            if rv:  # backwards: it runs on into what came before it in the song
                lead = min(more, at(b0))
                y = sf.read(str(path), start=at(b0) - lead, frames=L + lead, dtype="float32", always_2d=True)[0].T[:, ::-1]
            else:
                y = sf.read(str(path), start=at(b0), frames=L + more, dtype="float32", always_2d=True)[0].T
            y = np.ascontiguousarray(y)
            if st != 1:  # twice as long, or half: its pitch kept
                y = signalsmith(y, 0.0, st)
                L = int(round(L * st))
            y = np.pad(y[:, :L + X], ((0, 0), (0, max(0, L + X - y.shape[1]))))
            events += [(y, L)] * reps
        total = sum(L for _, L in events)
        if not X:
            out = []
            for y, L in events:
                y = y[:, :L].copy()
                f = min(int(0.002 * C.SR), L // 2)  # 2 ms in and out of every piece: a join never clicks
                if f:
                    ramp = np.linspace(0, 1, f, dtype=np.float32)
                    y[:, :f] *= ramp
                    y[:, -f:] *= ramp[::-1]
                out.append(y)
            return np.concatenate(out, axis=1)
        # crossfaded: every piece fades in over X and runs X past its end (the song's own next moments) fading out,
        # under the piece that follows; the last one's tail lands on the start, where the loop comes round
        t = np.linspace(0, np.pi / 2, X, dtype=np.float32)
        fin, fout = np.sin(t), np.cos(t)  # equal power
        out, o = np.zeros((2, total), np.float32), 0
        for y, L in events:
            y = y.copy()
            y[:, :X] *= fin
            y[:, L:] *= fout
            np.add.at(out, (slice(None), (o + np.arange(L + X)) % total), y)
            o += L
        return out

    def fit_length(y, sm=semis):
        ratio = N / max(1, y.shape[1])
        if sm or abs(ratio - 1) > 1e-3:
            y = signalsmith(y, sm, ratio)
        return np.pad(y[:, :N], ((0, 0), (0, max(0, N - y.shape[1]))))

    def fit_regions(y):
        """fit_length with the pitch areas: each run of steps at one shift stretched on its own, from about 150 ms of
        the loop before it to 150 ms after (read round the loop point, so its edges render as its middle does), cut to
        its span and running 30 ms on into the next run, which fades in over it (equal power, as a splice's joins).
        A run across the loop point is one run; the last run's tail lands on the start. Exactly N frames."""
        runs = []  # [first step, end step, shift]
        for s in range(L):
            r = _pr_at(pr, s)
            if runs and runs[-1][2] == r:
                runs[-1][1] = s + 1
            else:
                runs.append([s, s + 1, r])
        if len(runs) > 1 and runs[0][2] == runs[-1][2]:
            runs[0][0] = runs.pop()[0] - L
        if len(runs) == 1:  # (one shift all through: the loop as a whole)
            return fit_length(y, semis + runs[0][2])
        S = y.shape[1]
        ratio, o = N / max(1, S), lambda s: int(round(s * N / L))
        X = min(int(0.03 * C.SR), min(o(b) - o(a) for a, b, _ in runs) // 2)
        ctx = int(0.15 * C.SR)
        t = np.linspace(0, np.pi / 2, X, dtype=np.float32)
        fin, fout = np.sin(t), np.cos(t)
        out = np.zeros((y.shape[0], N), np.float32)
        for a, b, r in runs:
            oa, ob = o(a), o(b)
            M, s0 = ob - oa + X, oa / ratio
            sa = int(np.floor(s0)) - ctx
            seg = np.take(y, np.arange(sa, int(np.ceil((ob + X) / ratio)) + ctx), axis=1, mode="wrap")
            z = signalsmith(seg, semis + r, ratio)
            at = int(round((s0 - sa) * ratio))
            z = z[:, at:at + M]
            z = np.pad(z, ((0, 0), (0, M - z.shape[1])))
            z[:, :X] *= fin
            z[:, M - X:] *= fout
            out[:, (oa + np.arange(M)) % N] += z
        return out

    def read_clean(path):
        """read(), with what leaked in from the drums taken out (kept by its place in the song: a loop moved back to
        it, or at another tempo or pitch, doesn't work it out again)."""
        if cut:
            return _declick(read(path), clean)
        keep = core.CACHE / ("cl-" + hashlib.sha1(f"{track}|{stem}|{a}|{b}|{clean}|{CLEAN_V}".encode()).hexdigest()[:16] + ".flac")
        if keep.exists():
            return sf.read(str(keep), dtype="float32", always_2d=True)[0].T
        y = _declick(read(path), clean)
        with _cache_output(keep) as tmp:
            sf.write(str(tmp), y.T, C.SR, format="FLAC", subtype="PCM_24")
        return y

    def src_at(t):
        """The song's second each of the loop's seconds t (as it plays, before a groove) comes from; NaN in a rest."""
        if not cut:
            return (a + np.asarray(t) * C.SR * (b - a) / N) / C.SR
        spans = []  # (where it starts before the loop is fitted to its bars, frames, the song's frame at 0, frames a frame)
        o = 0
        for b0, ln, rv, st, reps in cut:
            for _ in range(reps):
                if b0 is None:
                    Lr = int(round(ln * mean_bar))
                    spans.append((o, Lr, np.nan, 0.0))
                    o += Lr
                    continue
                Lb = at(b0 + ln) - at(b0)
                Lp = int(round(Lb * st)) if st != 1 else Lb
                spans.append((o, Lp, at(b0) + Lb if rv else at(b0), (-1.0 if rv else 1.0) / st))
                o += Lp
        u = np.asarray(t) * C.SR * o / N
        out = np.full(len(u), np.nan)
        for s0, Ls, f0_, rate in spans:
            w = (u >= s0) & (u < s0 + Ls)
            out[w] = (f0_ + (u[w] - s0) * rate) / C.SR
        return out

    if warp:  # (the loop as it plays plain, then bent to the groove in one continuous stream: _warped)
        plain = render(track, stem, bar0, n, bpm, semis, k, legacy=legacy, with_tops=with_tops, cond=cond, cut=cut, xf=xf, pr=pr,
                       tune=tune)
        y = _warped(sf.read(str(plain), dtype="float32", always_2d=True)[0].T, warp, a, b, N, stem)
        if y is None:   # (no engine on this machine: the part plays plain, and says nothing)
            return plain
        with _cache_output(out) as tmp:
            sf.write(str(tmp), y.T, C.SR, subtype="PCM_16")
        return out
    if split:
        kit, tops = map(read, sources)
        ref = fit_length(kit)
        y = fit_length(kit - tops if stem == "drums" else tops)
    else:
        y = ref = (fit_regions if pr else fit_length)((read_clean if clean else read)(source))
        if tune:
            y = ref = _tuned(y, tune, src_at, lambda t: semis + (np.array([_pr_at(pr, int(x)) for x in t / (N / C.SR) * L])
                                                                  if pr else 0.0), *contour(track, stem))
    if cond and stem == "bass":
        y = basscond.condition(y, C.SR)
        # Use the largest PCM-16 sample inside the ceiling on either side of zero.
        limit = np.floor(basscond.P["ceil"] * 32768) / 32768
        np.clip(y, -limit, limit, out=y)
    else:
        rms, peak = float(np.sqrt(np.mean(ref ** 2) + 1e-12)), float(np.abs(ref).max() + 1e-9)
        level = min(TARGET_RMS / rms, 0.9 / peak, 60.0)
        y = y * level
        if drum:
            y *= tame(ref * level)
    if not warp:  # (a warped loop comes round at its first anchor, faded there by fit_groove)
        f = int(0.002 * C.SR)  # 2 ms in and out: the loop point never clicks
        ramp = np.linspace(0, 1, f, dtype=np.float32)
        y[:, :f] *= ramp
        y[:, -f:] *= ramp[::-1]
    with _cache_output(out) as tmp:
        sf.write(str(tmp), y.T, C.SR, subtype="PCM_16")
    return out


def peaks(track, stem):
    """The whole stem's waveform, one normalized peak byte per 1/400 second."""
    import soundfile as sf

    track = int(track)
    m = library()[track]
    if stem not in ROLES:
        raise KeyError(stem)
    source = core.DIR / f"t{track}" / f"{stem}.flac"
    split = stem == "drums" and tops_ready(track, m)
    if stem == "tops" and not tops_ready(track, m):
        raise KeyError((track, stem))
    tops = source.with_name("tops.flac")
    out = source.with_name("drums-notops.pk") if split else source.with_suffix(".pk")
    modified = max(source.stat().st_mtime_ns, tops.stat().st_mtime_ns) if split else source.stat().st_mtime_ns
    with sf.SoundFile(source) as audio, (sf.SoundFile(tops) if split else nullcontext()) as hats:
        sr = audio.samplerate
        dur = audio.frames / sr
        n = (audio.frames * PEAK_RATE + sr - 1) // sr
        try:
            cached = out.stat()
        except FileNotFoundError:
            cached = None
        if not cached or cached.st_size != n or cached.st_mtime_ns < modified:
            peak = np.empty(n, dtype=np.float32)
            starts = np.arange(PEAK_RATE) * sr // PEAK_RATE
            for i, block in enumerate(audio.blocks(blocksize=sr, dtype="float32", always_2d=True)):
                if hats is not None:
                    block -= hats.read(len(block), dtype="float32", always_2d=True)
                values = np.maximum.reduceat(np.abs(block.mean(axis=1)), starts[starts < len(block)])
                offset = i * PEAK_RATE
                peak[offset:offset + len(values)] = values
            scale = (np.percentile(peak, 99.9) or peak.max()) if n else 0
            raw = (np.clip(peak / scale, 0, 1) * 255).astype(np.uint8) if scale else np.zeros(n, dtype=np.uint8)
            with _cache_output(out) as tmp:
                tmp.write_bytes(raw.tobytes())
    return dict(path=out, rate=PEAK_RATE, n=n, dur=dur, bars=m["bars"])


def sub_share(path):
    """The share of a rendered part's energy below 100 Hz: near 1 for a pure sub-bass, which small speakers can't
    play (it looks loud and sounds silent on a laptop)."""
    import soundfile as sf
    y, sr = sf.read(str(path), dtype="float32", always_2d=True)
    m = y.mean(1)
    S = np.abs(np.fft.rfft(m)) ** 2
    f = np.fft.rfftfreq(len(m), 1 / sr)
    return round(float(S[f < 100].sum() / (S.sum() + 1e-12)), 3)


# ---------------------------------------------------------------- pitch areas
# A one-shot, vocal one-shot or pad track can have areas of its cycle played at another pitch: "pr", a list of
# [a, b, semis] with a, b in 16th steps of one pass of the track's loop (16 * n) and semis added on top of the shift it
# plays at anyway (the key, your semitones and cents): to a cent (2.25: up 2 st 25 ct). pitch_options lists every
# shift an area can go to, best fit first.

PR_MAX = 12  # semitones an area can move, either way


def _pr_s(v):
    """An area's shift, to a cent: a whole number where it is one (so whole-semitone areas read, write and key the
    render cache as they always did)."""
    v = round(float(v), 2)
    return int(v) if v == int(v) else v


def _pr_n(v):
    """A place in 16th steps, to a quarter of a step: a whole number where it is one (so whole-step areas read and
    write as they always did)."""
    v = round(float(v) * 4) / 4
    return int(v) if v == int(v) else v


def clean_pr(pr, L, whole=False):
    """Areas as they play: [[a, b, semis], ...] inside 0..L, sorted, not overlapping (a later area wins where it
    overlaps an earlier one), equal neighbours merged, 0 dropped; [] for none.
    a and b are 16th steps, to a quarter of a step on a one-shot or pad track (whole numbers stay whole numbers).
    whole: a stem track's areas, on whole steps only (its loop is re-rendered beat by beat): fractions are cut off."""
    L = max(0, int(L))
    rows = []
    for x in pr or ():
        try:
            a, b, sm = float(x[0]), float(x[1]), _pr_s(x[2])
            a, b = (int(a), int(b)) if whole else (_pr_n(a), _pr_n(b))
        except (TypeError, ValueError, IndexError, OverflowError):
            continue
        rows.append((a, b, max(-PR_MAX, min(PR_MAX, sm))))
    q = 4 if any(a != int(a) or b != int(b) for a, b, _ in rows) else 1
    at = [0] * (L * q)
    for a, b, sm in rows:
        for i in range(max(0, int(round(a * q))), min(L * q, int(round(b * q)))):
            at[i] = sm
    out = []
    for i, sm in enumerate(at):
        if out and out[-1][1] == i and out[-1][2] == sm:
            out[-1][1] = i + 1
        elif sm:
            out.append([i, i + 1, sm])
    return out if q == 1 else [[_pr_n(a / q), _pr_n(b / q), sm] for a, b, sm in out]


def pr_key(pr):
    """'0-16+3,32-48-2': the areas as text (parse_pr reads it back); a quarter step as '8.5-9.25+12', cents as '0-16+2.25'."""
    return ",".join(f"{_pr_n(a)}-{_pr_n(b)}{_pr_s(sm):+}" for a, b, sm in pr or ())


def parse_pr(text):
    out = []
    for t in str(text or "").split(","):
        m = re.fullmatch(r"(\d+(?:\.\d+)?)-(\d+(?:\.\d+)?)([+-]\d+(?:\.\d+)?)", t.strip())
        if m:
            out.append([_pr_n(m[1]), _pr_n(m[2]), _pr_s(m[3])])
    return out


def _pr_at(pr, step):
    """The semitones the area holding this 16th step adds (0 outside every area), to a cent (_pr_s)."""
    for a, b, sm in pr or ():
        if a <= step < b:
            return _pr_s(sm)
    return 0
