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
GROOVE_FFT = {"drums": 512, "tops": 512}  # the warp's analysis window: short for drums and tops (their attacks land
GROOVE_FFT_DEFAULT = 2048                 # within 3 ms and smear less), long for the others (their tones hold better)
GROOVE_FADE_IN, GROOVE_FADE_OUT = 0.0005, 0.012  # seconds: where a warped loop comes round (its first anchor); the fade out
#                      covers the few ms the engine smears the next attack back into the loop's end
GROOVE_LEAD = 0.3    # seconds of the loop given to the engine before its first anchor and after its last, then cut away


def groove_tag(groove):
    """A target groove for a cache key: its 16 numbers to 3 places, hashed."""
    return hashlib.sha1(",".join(f"{float(v):.3f}" for v in groove).encode()).hexdigest()[:8]


def _pv_map(y, P, T, N, n_fft):
    """y (channels, frames) bent to a time map in one continuous phase vocoder pass, as Live's Complex warping does:
    output frame k (every hop) takes its spectrum from the input at the map's position for k·hop (P: input positions,
    T: output positions, increasing, T covering 0..N), magnitudes interpolated between the two analysis frames
    either side, phases carried on from frame to frame (identity phase locking: the bins round each spectral peak
    turn with it, so tones stay whole instead of phasing). Where the map runs at the input's own pace the pass gives
    the input back; where it does not, the stretch is smooth and, at the extreme, robotic, never a gap or a cut.
    -> (channels, N)"""
    import librosa
    hop = n_fft // 4
    out_times = np.arange(0, N + hop, hop, dtype=float)
    steps = np.interp(out_times, T, P) / hop                   # the analysis frame (fractional) each output frame reads
    phi_advance = hop * np.linspace(0, np.pi, n_fft // 2 + 1)  # expected phase advance a frame, per bin
    # the input's attacks: at an output frame that reaches one, the vocoder starts again from the input's own
    # spectrum and phases there (a phase reset), so a hit comes out as a hit, not a smear across the window. The
    # attacks are the groove detector's (onsets: the steepest rise of each hit), not the flux peaks: a soft kick
    # peaks 20 ms after it starts, and a reset there left the attack smeared until then, heard and seen 20 ms late
    from .groove import onsets as _onsets
    hits = set(int(round(t * C.SR / hop)) for t, _ in _onsets(y, C.SR, [0.0, y.shape[1] / C.SR]))
    out = np.zeros((y.shape[0], N), np.float32)
    for ch in range(y.shape[0]):
        D = librosa.stft(np.ascontiguousarray(y[ch]), n_fft=n_fft, hop_length=hop)
        D = np.pad(D, ((0, 0), (0, 2)))
        # the two analysis frames before an attack already hold some of it (their windows reach into it): read before
        # the reset, they put a smear of the hit a few ms ahead of it (a pre-echo at -30 dB, the softened attack of
        # every phase vocoder); they take the magnitudes of the last frame clear of the hit instead
        hold = np.arange(D.shape[1])
        for h in hits:
            if 0 <= h < D.shape[1]:
                hold[max(0, h - 2):h] = max(0, h - 3)
        Z = np.zeros((D.shape[0], len(steps)), np.complex64)
        phase = np.angle(D[:, 0])
        prev = -1.0
        for k, st in enumerate(steps):
            s0 = min(int(st), D.shape[1] - 2)
            c0, c1 = D[:, s0], D[:, s0 + 1]
            alpha = st - s0
            crossed = [f for f in range(int(np.floor(prev)) + 1, int(np.floor(st)) + 1) if f in hits] if st > prev else []
            prev = st
            if crossed:  # (an attack in the frames this output frame has reached: the input frame itself, phases and all)
                f = min(crossed[-1], D.shape[1] - 2)
                c0, c1, alpha = D[:, f], D[:, f + 1], 0.0
                phase = np.angle(c0)
            mag = np.abs(D[:, hold[s0]]) if hold[s0] != s0 and not crossed else (1.0 - alpha) * np.abs(c0) + alpha * np.abs(c1)
            a0 = np.angle(c0)
            # identity phase locking: each bin follows the nearest spectral peak of this frame
            pk = np.flatnonzero((mag[1:-1] > mag[:-2]) & (mag[1:-1] >= mag[2:])) + 1
            if len(pk) > 1:
                edges = (pk[:-1] + pk[1:]) // 2
                owner = pk[np.searchsorted(edges, np.arange(len(mag)))]
                locked = phase[owner] + (a0 - a0[owner])
            else:
                locked = phase
            Z[:, k] = mag * np.exp(1j * locked)
            dphase = np.angle(c1) - a0 - phi_advance
            dphase -= 2.0 * np.pi * np.round(dphase / (2.0 * np.pi))
            phase = locked + phi_advance + dphase
        out[ch] = librosa.istft(Z, hop_length=hop, n_fft=n_fft, length=N)
    return out


def _warped(y, warp, a, b, N, stem):
    """The plain loop y (N frames: the song's bars at the tempo) bent to the groove's map in one continuous pass, as
    Live's Complex warping bends a clip to its markers: no slice moved, no cut, no join. warp: (S: the song's anchors
    in its frames, T: where they go in the loop's frames, key, H: which anchors are the song's own hits). The plain
    loop is read round from its first anchor to its last (it loops: what follows its end is its start), each hit
    anchor a point of the map the phase vocoder follows exactly (_pv_map), the stretch between hits spread evenly.
    Faded where it comes round. Exactly N frames, the first anchor at T[0]."""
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
    z = _pv_map(src, np.array(pin), np.array(pout), N + 2 * lead_out, GROOVE_FFT.get(stem, GROOVE_FFT_DEFAULT))
    z = z[:, lead_out:lead_out + N]
    z = np.pad(z, ((0, 0), (0, max(0, N - z.shape[1]))))
    fi, fo = int(GROOVE_FADE_IN * C.SR), int(GROOVE_FADE_OUT * C.SR)
    z[:, :fi] *= np.linspace(0, 1, fi, dtype=np.float32)
    z[:, N - fo:] *= np.linspace(1, 0, fo, dtype=np.float32)
    out = np.zeros((y.shape[0], N), np.float32)
    out[:, (int(round(T[0])) + np.arange(N)) % N] = z
    return out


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
    that moves no 16th by GROOVE_TOL: as before, the same file. Its own file otherwise ("|pvg" in the key)."""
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
            key += f"|pvg{(m.get('groove') or {}).get('v') or 1}" + warp[2]  # (the song's groove pass version: read again, rendered again)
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

    if warp:  # (the loop as it plays plain, then bent to the groove in one continuous pass: _warped)
        plain = render(track, stem, bar0, n, bpm, semis, k, legacy=legacy, with_tops=with_tops, cond=cond, cut=cut, xf=xf, pr=pr)
        y = _warped(sf.read(str(plain), dtype="float32", always_2d=True)[0].T, warp, a, b, N, stem)
        with _cache_output(out) as tmp:
            sf.write(str(tmp), y.T, C.SR, subtype="PCM_16")
        return out
    if split:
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
