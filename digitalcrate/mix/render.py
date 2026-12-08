"""Rendering a part: n bars of one stem at the mixer's tempo and key, cleaned, cut, pitched by areas (render())."""
import hashlib
import re
from contextlib import nullcontext

import numpy as np

from .. import basscond, config as C
from . import core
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


GROOVE_TOL = 0.001   # seconds: a groove that moves no 16th this far leaves the part as it plays plain
GROOVE_CTX = 0.15    # seconds of the song either side of a groove stretch that is stretched with it, then cut away
GROOVE_CLAMP = (0.5, 2.0)     # a groove stretch's own stretch, as a share of the part's tempo stretch (a pathological map only)
GROOVE_ATTACK = 0.02  # seconds: a drum hit's attack, never stretched in a warp (at least this much of each hit is kept as it is)
GROOVE_SEAM = 0.006   # seconds: the equal-power blend from the kept part of a hit into its stretched end, in the quiet of its decay
GROOVE_SQUEEZE = 0.3  # the least a drum hit's stretched end is squeezed to (a share of its length)
GROOVE_HARD = 0.002  # seconds: a drum stretch fades out this long before the next attack (which starts where the hit starts)
GROOVE_SOFT = 0.03   # seconds: the other stems join with an equal-power blend this long (as pitch areas do)


def groove_tag(groove):
    """A target groove for a cache key: its 16 numbers to 3 places, hashed."""
    return hashlib.sha1(",".join(f"{float(v):.3f}" for v in groove).encode()).hexdigest()[:8]


def render(track, stem, bar0, n, bpm, semis=0.0, k=1, *, legacy=False, with_tops=None, cond=0, cut=None, xf=0, pr=None,
           fade=None, back=False, groove=None):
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
    groove: the mixer's groove (16 numbers a bar, mix/groove.py): the song's 16ths (its own hits where it has strong
    ones, else its groove) moved to where the groove puts them, each stretch between two stretched on its own
    (fit_groove); a split's kit and tops through the one map. None, a song without a groove, a splice, or a groove
    that moves no 16th by GROOVE_TOL: as before, the same file. Its own file otherwise ("|g" in the key)."""
    import soundfile as sf
    from ..stretch import signalsmith
    if fade and any(fade):
        plain = render(track, stem, bar0, n, bpm, semis, k, legacy=legacy, with_tops=with_tops, cond=cond, cut=cut, xf=xf, pr=pr,
                       back=back, groove=groove)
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
    if back:  # (read and written as 16-bit: the mirror sample for sample)
        plain = render(track, stem, bar0, n, bpm, semis, k, legacy=legacy, with_tops=with_tops, cond=cond, cut=cut, xf=xf, pr=pr,
                       groove=groove)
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
        if warp:
            key += f"|g{(m.get('groove') or {}).get('v') or 1}" + warp[2]  # (the song's groove pass version: read again, rendered again)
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
    if not (split or cond or cut or pr or warp) and (legacy or (ns == old_ns and not source.exists())) and semis.is_integer() and (stem != "drums" or semis == 0):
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

    def fit_groove(path, cleaned=None):
        """The loop on the groove's map (warp): the song read round its anchors and each stretch between two anchors
        (from one of the song's hits to the next, breaking too where a pitch area changes the shift) put in its place
        in the loop. No slices moved about, no gaps, no cut but at an attack: the audio runs on from one hit to the next.
        Drums and tops: a hit's attack and body are copied as they are, never stretched; only the quiet end of its decay
        (the last half of the piece, more when it must shrink a lot, never the attack: GROOVE_ATTACK) is stretched by
        Signalsmith to reach the next attack exactly, blended in over GROOVE_SEAM of the decay (where the ear cannot
        tell), and faded GROOVE_HARD before the next attack (which starts where the hit really starts, a quiet place).
        A hit too short to split, or one to be shifted in pitch, is stretched whole, with silence round it (no next hit
        smeared back into it).
        The other stems: each stretch made with GROOVE_CTX of the song either side, cut to its span and running
        GROOVE_SOFT on into the next, which blends in over it (equal power, as pitch areas do). Round the loop point:
        the last stretch's tail lands on the start. Exactly N frames."""
        S, T, _, H = warp
        ctx = int(GROOVE_CTX * C.SR)
        lo, hi = int(np.floor(S.min())) - 2 * ctx, int(np.ceil(S.max())) + 2 * ctx
        if cleaned is not None:
            src = cleaned(lo, hi)
        else:
            src = sf.read(str(path), start=max(0, lo), frames=hi - max(0, lo), dtype="float32", always_2d=True)[0].T
            src = np.pad(src, ((0, 0), (max(0, -lo), max(0, hi - lo - max(0, -lo) - src.shape[1]))))
        s_at = S - lo
        ratio = N / max(1, b - a)
        segs = []  # [first step, end step, shift]: a stretch runs from one of the song's hits to the next (a cut is only
        # ever at an attack, where the hit masks it; a step with no hit of its own rides inside the stretch, so the map is
        # exact at every hit and smooth between), and breaks where a pitch area changes the shift
        for j in range(L):
            sh = _pr_at(pr, j)
            if segs and not H[j] and segs[-1][2] == sh:
                segs[-1][1] = j + 1
            else:
                segs.append([j, j + 1, sh])
        o = [int(round(T[g[0]])) for g in segs] + [int(round(T[L]))]
        out = np.zeros((src.shape[0], N), np.float32)
        clamp = lambda r: min(max(r, GROOVE_CLAMP[0] * ratio), GROOVE_CLAMP[1] * ratio)

        def stretched(piece, sm, t):
            """piece stretched to t times its length with silence either side (a clean start), cut to its own span."""
            z = signalsmith(np.ascontiguousarray(np.pad(piece, ((0, 0), (ctx, ctx)))), sm, t)
            at, M = int(round(ctx * t)), int(round(piece.shape[1] * t))
            z = z[:, at:at + M]
            return np.pad(z, ((0, 0), (0, max(0, M - z.shape[1]))))

        if stem in DRUM_ROLES:
            A, F = int(GROOVE_ATTACK * C.SR), int(GROOVE_SEAM * C.SR)
            fi, fo = int(0.0005 * C.SR), int(GROOVE_HARD * C.SR)
            least = int(0.005 * C.SR)
            for i, (s_, e_, sh) in enumerate(segs):
                oa, ob = o[i], o[i + 1]
                sa_, sb_ = int(round(s_at[s_])), int(round(s_at[e_]))
                M, S_ = ob - oa, sb_ - sa_
                if M <= 0 or S_ <= 0:
                    continue
                piece, sm = src[:, sa_:sb_].copy(), semis + sh
                g = min(int(0.003 * C.SR), S_ // 4)  # (the piece ends in the quiet before the next attack: eased to nothing, so
                piece[:, S_ - g:] *= np.linspace(1, 0, g, dtype=np.float32)  # the stretcher sees no step there)
                a_ = min(A, S_ // 2)
                # what is stretched: the last G of the piece (the quiet end of the decay), the attack and the body kept as
                # they are; G is half the piece, more when the piece must shrink a lot (so the stretched end is never
                # squeezed below GROOVE_SQUEEZE), never the attack
                G = min(S_ - a_, max(S_ // 2, int(np.ceil((S_ - M) / (1 - GROOVE_SQUEEZE)))))
                keep, f = S_ - G, min(F, (S_ - G) // 2, G // 2)
                if not sm and abs(M / S_ - 1) <= 1e-3:
                    z = np.pad(piece[:, :M], ((0, 0), (0, max(0, M - piece.shape[1]))))
                elif not sm and G >= least and M - keep >= least:
                    t = (M - keep) / G
                    end = signalsmith(np.ascontiguousarray(np.pad(piece[:, keep - f:], ((0, 0), (ctx, ctx)))), 0.0, t)
                    st = int(round((ctx + f) * t)) - f  # (its sample f is the input's `keep`: the seam is aligned where the
                    end = end[:, max(0, st):max(0, st) + M - keep + f]  # stretched side has come up to full level)
                    end = np.pad(end, ((0, 0), (0, max(0, M - keep + f - end.shape[1]))))
                    z = np.zeros((piece.shape[0], M), np.float32)
                    z[:, :keep] = piece[:, :keep]
                    if f:
                        q = np.linspace(0, np.pi / 2, f, dtype=np.float32)
                        z[:, keep - f:keep] *= np.cos(q)
                        end[:, :f] *= np.sin(q)
                    z[:, keep - f:] += end
                else:  # (too short to split, or shifted in pitch: as one, the attack with it)
                    z = stretched(piece, sm, clamp(M / S_))
                    z = np.pad(z[:, :M], ((0, 0), (0, max(0, M - z.shape[1]))))
                if fi:
                    z[:, :fi] *= np.linspace(0, 1, fi, dtype=np.float32)
                w = min(fo, M)
                z[:, M - w:] *= np.linspace(1, 0, w, dtype=np.float32)
                out[:, (oa + np.arange(M)) % N] += z
            return out
        X = max(0, min(int(GROOVE_SOFT * C.SR), int(min(np.diff(o))) // 2))
        q = np.linspace(0, np.pi / 2, X, dtype=np.float32)
        fin, fout = np.sin(q), np.cos(q)
        for i, (s_, e_, sh) in enumerate(segs):
            oa, ob = o[i], o[i + 1]
            sa_, sb_ = s_at[s_], s_at[e_]
            r = clamp((ob - oa) / max(1.0, sb_ - sa_))
            M = ob - oa + X
            i0 = max(0, int(np.floor(sa_)) - ctx)
            seg = src[:, i0:int(np.ceil(sa_ + M / r)) + ctx]
            z = signalsmith(np.ascontiguousarray(seg), semis + sh, r)
            st0 = max(0, int(round((sa_ - i0) * r)))
            z = z[:, st0:st0 + M]
            z = np.pad(z, ((0, 0), (0, M - z.shape[1])))
            if X:
                z[:, :X] *= fin
                z[:, M - X:] *= fout
            out[:, (oa + np.arange(M)) % N] += z
        return out

    def clean_span(path, lo, hi):
        """The song from frame lo to hi (silence outside it) with what leaked in from the drums taken out, kept as
        read_clean keeps its span."""
        keep = core.CACHE / ("cl-" + hashlib.sha1(f"{track}|{stem}|{lo}|{hi}|{clean}|{CLEAN_V}".encode()).hexdigest()[:16] + ".flac")
        if keep.exists():
            return sf.read(str(keep), dtype="float32", always_2d=True)[0].T
        y = sf.read(str(path), start=max(0, lo), frames=hi - max(0, lo), dtype="float32", always_2d=True)[0].T
        y = _declick(np.pad(y, ((0, 0), (max(0, -lo), max(0, hi - lo - max(0, -lo) - y.shape[1])))), clean)
        with _cache_output(keep) as tmp:
            sf.write(str(tmp), y.T, C.SR, format="FLAC", subtype="PCM_24")
        return y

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

    if warp:  # (a split: the kit and its tops through the one map, so they still take away sample for sample)
        if split:
            kit, tops = map(fit_groove, sources)
            ref, y = kit, (kit - tops if stem == "drums" else tops)
        else:
            y = ref = fit_groove(source, (lambda lo, hi: clean_span(source, lo, hi)) if clean else None)
    elif split:
        kit, tops = map(read, sources)
        ref = fit_length(kit)
        y = fit_length(kit - tops if stem == "drums" else tops)
    else:
        y = ref = (fit_regions if pr else fit_length)((read_clean if clean else read)(source))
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
