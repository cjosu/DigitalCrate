"""The Vocal Chopper on the server: its material (each dealt vocal loop with its empty parts cut out, the sounding
bits joined end to end into one strip), its passes (the page's static/slicetune.js chopPass, chopRuns, keyOf,
chopSnap, chopNote, line for line) and its cycle rendered as audio for the play strip, a bounce and the Live set.

A chopper is a Step Slicer part whose from is "vocals": {loops (the vocal loops it was dealt), n, res, seq (the chop
each step plays, -1 a rest), chops ([[a, b]]: its highlighted sections, as fractions of its material), the slicer's
Variations (cond, fill, vary, drift, pseed), a melody (pitch, plen), wauto (the wheel's recorded offsets, one a melody
step), wheel (semitones, -7..7), tune (the Vocals track's {amt, spd, off}: on, all the way, hard, by default; autotune False, saved before: off), formant ("keep": its tone kept; else it shifts with its pitch, tape-style)}.
Every hit is hard-tuned into the key by default (the chop's sung note, or its melody note in its own register, plus
the wheel, snapped to the key's scale), by the same engine as the slicer's drawn Tune (slicetune.tune_bake); with Tune
off a hit is moved tape-style by the wheel (and its melody note) instead.
"""
import hashlib
import json
from math import gcd

import numpy as np

from .. import config as C
from . import core
from . import loops as LP
from .loops import _amt, _feel_arr, feel_fields   # (the feel's fields: loops reads them too)
from .core import _cache_output
from .render import clean_tenv
from .vclean import vclean_audio, vclean_loops
from .slicetune import (_js_round, chop_register, skip_repeats, skip_fx_of, skip_fx_without, skip_cond_clean, contour_prep, key_root, pitch_clean, pitch_resolve_at, skip_conds, skip_passes,
                        skip_track, skip_vary, tune_bake)

VC_V = 10          # bump when the material or a chopper's render sounds different (the caches are keyed by it)
VC_MAX = 24       # the most chops proposed
VC_QUIET = -50.0  # dBFS: below this (a 5 ms frame's RMS) a loop is silent
VC_GAP = 0.15     # s: only an empty stretch at least this long is cut out of the material
VC_KEEP = 0.025   # s: kept either side of what is sung
VC_REL = 30.0     # dB: under a loop's loud level (its 95th percentile 20 ms frame) by this much, a stretch is empty
VC_JOIN = 0.005   # s: each bit of the material faded in and out at the joins
VC_X = 0.004      # s: a hit's fade in from its line and out over its last 4 ms
VC_XS = 0.002     # s: a stutter's repeats' fades
VC_RECORD = False  # the chopper's Record shelved: a line it saved (wauto) is not played, rendered or exported
VC_PROPOSE = 5    # chops proposed on a new material (a new chopper, its 🎲, Find chops): the best five, spread over it
VC_LONG = 1.2     # s: a proposed chop at most (a syllable or a word, not a phrase)
VC_XO = 0.005     # s: a hit's fade where it stops (its note's end or its chop's, whichever is first: never a step's)
VC_SCALE = {"major": (0, 2, 4, 5, 7, 9, 11), "minor": (0, 2, 3, 5, 7, 8, 10)}
NAMES = ("C", "C♯", "D", "D♯", "E", "F", "F♯", "G", "G♯", "A", "A♯", "B")


# ---- the page's twins (slicetune.js chopPass, chopRuns, keyOf, chopSnap, chopNote): keep them together
def _isint(j):
    return isinstance(j, (int, np.integer)) and not isinstance(j, bool)


def chop_pass(C_, k):
    """Pass k of a chopper (slicetune.js chopPass): C_ {seq, cond, count, fill, vary, drift, seed} -> {seq, fx}."""
    n = int(C_.get("count") or 0)
    seq0 = [int(j) if _isint(j) and 0 <= j < n else -1 for j in (C_.get("seq") or [])]
    cyc, seed = len(seq0), C_.get("seed") or 1
    layers = [{"order": None, "em": None} for _ in range(n)]
    r = skip_vary({"seq": seq0, "cond": C_.get("cond") or None, "layers": layers, "fill": C_.get("fill") or 0, "vary": 0,
                   "drift": C_.get("drift") or 0, "seed": seed}, k)
    seq = r["seq"]
    if C_.get("vary") and n:
        W = max(cyc, n)   # (more chops than steps: the line padded with rests, so any chop can be drawn)
        lead = list(seq)
        first = next((s for s, j in enumerate(lead) if j >= 0), -1)
        if first >= 0:
            for i in range(1, cyc + 1):
                s = (first + i) % cyc
                if lead[s] < 0:
                    lead[s] = lead[(s - 1 + cyc) % cyc]
        order = [0 if j < 0 else j for j in lead] + [0] * (W - cyc)
        em = [c >= n for c in range(W)]
        v = skip_vary({"seq": [0 if j >= 0 else -1 for j in seq] + [-1] * (W - cyc), "cond": None, "layers": [{"order": order, "em": em}],
                       "fill": 0, "vary": C_["vary"], "drift": 0, "seed": seed}, k)
        o = v["orders"][0]
        if o:
            seq = [o[s] if j >= 0 else -1 for s, j in enumerate(seq)]
    fx, ns = r["fx"], C_.get("nst")
    if isinstance(ns, (list, tuple)):   # (a note that begins right after the same chop's: a hit of its own)
        fx = list(fx)
        for s in range(1, cyc):
            if seq[s] >= 0 and seq[s - 1] == seq[s] and s < len(ns) and ns[s] and not fx[s]:
                fx[s] = {"fx": "again"}
    return skip_repeats({"seq": seq, "fx": fx}, None, True)


def chop_runs(seq, fx):
    """A pass's hits (slicetune.js chopRuns): [[first step, steps, chop, its effect or None]]."""
    runs = []
    for s, j in enumerate(seq):
        if not (_isint(j) and j >= 0):
            continue
        f = (fx[s] if fx and s < len(fx) else None) or None
        l = runs[-1] if runs else None
        if not f and l and (not l[3] or l[3].get("fx") == "again") and l[2] == j and l[0] + l[1] == s:   # ("again": a note's own beginning, its tail goes on)
            l[1] += 1
        else:
            runs.append([s, 1, int(j), f])
    return runs


def key_of(key):
    """A key -> {"root", "minor"}, or None (slicetune.js keyOf)."""
    import re
    root = key_root(key)
    if root is None:
        return None
    rest = re.sub(r"^[A-Ga-g][#♯b♭]?", "", str(key).strip(), count=1).strip().lower()
    return {"root": root, "minor": (rest == "m" or rest.startswith("min")) and not rest.startswith("maj")}


def chop_snap(v, K):
    """The key's note nearest v, the lower on a tie (slicetune.js chopSnap)."""
    if not K:
        return v
    sc, lo, best = VC_SCALE["minor" if K["minor"] else "major"], int(np.floor(v)) - 2, None
    for x in range(lo, lo + 6):
        if (x - K["root"]) % 12 in sc and (best is None or abs(x - v) < abs(best - v)):
            best = x
    return v if best is None else best


def chop_bend(tgt, wheel, K, tune=True):
    """The semitones the wheel bends a hit sounding tgt by (slicetune.js chopBend): tuned (on, a key, a note) from the
    key's note to the key's note, the nearest to tgt plus the wheel, never between; else the wheel's whole semitones."""
    try:
        w = float(wheel)
        w = 0.0 if w != w else w
    except (TypeError, ValueError):
        w = 0.0
    if tune is not False and K and tgt is not None:
        return float(chop_snap(float(tgt) + w, K) - float(tgt))
    return float(_js_round(w))




def chop_glide(tgt, d, K, tune=True):
    """The glide effect's staircase on a hit sounding tgt (slicetune.js chopGlide): with Tune on every note of the key
    between tgt and the key's note nearest tgt + d, off every semitone. -> its steps after the first, semitones from tgt"""
    try:
        n = int(_js_round(float(d)))
    except (TypeError, ValueError):
        n = 0
    if not n:
        return []
    sg = 1 if n > 0 else -1
    if tune is not False and K and tgt is not None:
        t0, end = float(tgt), chop_snap(float(tgt) + n, K)
        sc = VC_SCALE["minor" if K["minor"] else "major"]
        out, x = [], int(_js_round(t0)) + sg
        while (x <= end if sg > 0 else x >= end):
            if (x - K["root"]) % 12 in sc:
                out.append(x - t0)
            x += sg
        return out
    return [sg * i for i in range(1, abs(n) + 1)]


def bend_read(z, D, bend, steps, glide=0.0):
    """z read as a hit bent by the wheel plays it (the page's detune): bend, the semitones a step of its run (chop_bend
    of Record's line there), each step's change gliding over glide seconds (the Tune's Glide; 0: a hard step); D
    samples, steps a step. -> z as heard (shorter when it runs out)"""
    D = int(D)
    if not D or not z.shape[1]:
        return z[:, :0]
    c = np.asarray(bend, np.float64)[np.minimum(len(bend) - 1, (np.arange(D) // float(steps)).astype(np.int64))]   # (a step's bend, sample by sample)
    G = int(round(float(glide or 0) * C.SR))
    for i in (np.flatnonzero(np.diff(c)) + 1 if G > 0 else ()):   # (each change: a glide)
        a, b = c[i - 1], c[i]
        e = min(D, i + G)
        c[i:e] = a + (b - a) * (np.arange(1, e - i + 1) / G)
        if e < D:
            c[e:e + 1] = b
    pos = np.concatenate([[0.0], np.cumsum(2.0 ** (c[:-1] / 12))])
    pos = pos[pos <= z.shape[1] - 1]
    i0 = np.floor(pos).astype(np.int64)
    i1 = np.minimum(i0 + 1, z.shape[1] - 1)
    fr = (pos - i0).astype(np.float32)
    return (z[:, i0] * (1 - fr) + z[:, i1] * fr).astype(np.float32)


def chop_note(sung, mel, wheel, K, tune=True):
    """What a hit sings (slicetune.js chopNote) -> {tgt: MIDI or None, shift: semitones from the chop as it is}."""
    try:
        w = float(wheel)
        w = 0.0 if w != w else w
    except (TypeError, ValueError):
        w = 0.0
    w = int(_js_round(w))
    try:
        sung = float(sung)
        if not np.isfinite(sung):
            raise ValueError
    except (TypeError, ValueError):
        return {"tgt": None, "shift": w}
    base = K["root"] + 12 * np.floor((sung - K["root"]) / 12 + 0.5) + float(mel) if mel is not None and K else sung
    if tune is not False and K:
        t = chop_snap(base + w, K)
        return {"tgt": t, "shift": _js_round((t - sung) * 100) / 100}
    return {"tgt": None, "shift": _js_round((base + w - sung) * 100) / 100}


def song_median(z):
    """A song's vocal note, octave-robust: of the voiced frames z (MIDI), the median of those inside the 12-semitone
    window (+-6) that holds most of them (a doubled or halved stretch of the contour falls outside it). None with fewer
    than 3."""
    z = np.asarray([x for x in (z if z is not None else []) if x is not None and np.isfinite(x)], np.float64)
    if len(z) < 3:
        return None
    md, best = float(np.median(z)), None
    for c in np.arange(np.floor(z.min()), np.ceil(z.max()) + 1):
        k = int(np.sum(np.abs(z - c) <= 6))
        if best is None or k > best[0] or (k == best[0] and abs(c - md) < abs(best[1] - md)):
            best = (k, c)
    return _js_round(float(np.median(z[np.abs(z - best[1]) <= 6])) * 100) / 100


def chop_fold(s, med):
    """A chop's sung note s folded by whole octaves to within +-6 semitones of its song's note med (song_median): a
    detection an octave off reads as the performance it is part of. -> (folded, the octaves taken off in semitones)"""
    if s is None or med is None:
        return s, 0
    o = 12 * _js_round((float(s) - float(med)) / 12)
    return (_js_round((float(s) - o) * 100) / 100, int(o)) if o else (s, 0)


def chop_spread(sung, K):
    """Each chop's note spread across the key (slicetune.js chopSpread): chop j takes the scale degree ord[j % 7]
    (root, third, fifth, then the others), else the next one in that order when it would sing what the chop before
    sings, each time the key's note of that degree nearest where it was sung, never more than 6 semitones from it (no
    octave jumps). None for a chop with no note (or no key)."""
    if not K:
        return [None] * len(sung)
    sc, ord_, out, prev = VC_SCALE["minor" if K["minor"] else "major"], (0, 2, 4, 1, 3, 5, 6), [], None
    for j, v in enumerate(sung):
        if v is None:
            out.append(None)
            prev = None
            continue
        v, t = float(v), None
        for i in range(7):
            pc = (K["root"] + sc[ord_[(j + i) % 7]]) % 12
            c = min((x for x in range(int(np.ceil(v - 6)), int(np.floor(v + 6)) + 1) if x % 12 == pc), key=lambda x: (abs(x - v), x))
            if t is None:
                t = c
            if c != prev:
                t = c
                break
        out.append(t)
        prev = t
    return out


def chop_sung(f0, hop, a, b, M, sr=None):
    """A chop's sung note from its material's contour (ableton.seg_notes' rule, as the page computes it): the median of
    the voiced frames over the span a..b (fractions of the material's M samples) as a MIDI note to the cent, None with
    fewer than 3."""
    sr = sr or C.SR
    A, B = _js_round(float(a) * M), _js_round(float(b) * M)
    f0 = np.asarray(f0, np.float64)
    z = f0[int(A / sr / hop):int(np.ceil(B / sr / hop))]
    z = z[z > 0]
    if len(z) < 3:
        return None
    return _js_round(float(np.median(69 + 12 * np.log2(z / 440.0))) * 100) / 100


def note_name(m):
    r = int(_js_round(m))
    return f"{NAMES[r % 12]}{r // 12 - 1}"


# ---- the material
def _clean_loops(loops):
    out = []
    for x in loops or ():
        x = x or {}
        q = None
        if x.get("bounce"):
            q = {"bounce": str(x["bounce"]), "track": x.get("track"), "bar0": x.get("bar0")}
        elif x.get("track") is not None:
            q = {"track": int(x["track"]), "bar0": float(x.get("bar0") or 0), "k": float(x.get("k") or 1),
                 "semis": float(x.get("semis") or 0)}
        if q is not None:
            try:
                if x.get("n"):
                    q["n"] = max(1, min(999, int(x["n"])))   # (its own bars: the chopper's Bars, or picked on its song, up to all of it)
            except (TypeError, ValueError):
                pass
            out.append(q)
    return out


def sung_spans(y, sr=None, quiet=VC_QUIET, gap=VC_GAP, keep=VC_KEEP, rel=VC_REL, ons=None):
    """What of a loop y (2, N), as it is (not level-matched), is kept in the material: everything but its empty
    stretches. Empty: 20 ms frames whose RMS is under max(quiet dBFS, its loud level - rel dB; the loud level its 95th
    percentile frame) for at least gap seconds, up to a syllable's onset in them (ons: onset samples; found here when
    None: from there on it is kept); keep seconds stay either side of what is sung, the loop's own silent start and end go too. -> [[a, b]]"""
    sr = sr or C.SR
    N = y.shape[1]
    F = max(1, int(0.02 * sr))
    nf = N // F
    if not nf:
        return [[0, N]] if N else []
    e = 10 * np.log10((y[:, :nf * F].astype(np.float64) ** 2).reshape(y.shape[0], nf, F).mean((0, 2)) + 1e-20)
    thr = max(quiet, float(np.percentile(e, 95)) - rel)
    loud = e >= thr
    if ons is None:
        import librosa
        m = y.mean(0)[::2].astype(np.float32)
        ons = librosa.onset.onset_detect(y=m, sr=sr // 2, hop_length=256, backtrack=False, units="samples") * 2   # (where a syllable strikes: backtracked, it would sit in the quiet before it) if len(m) > 2048 else []
    hit = np.zeros(nf, bool)
    for o in ons:   # (a syllable's onset: the sound rises after it, 6 dB or more over the 100 ms each side; a tail's end does not)
        k = int(o) // F
        if 0 <= k < nf and e[k:k + 5].max() >= thr and e[k:k + 5].max() - (e[max(0, k - 5):k].max() if k else -200.0) >= 6:   # (and reaches the sung level within 100 ms: residue's bumps do not)
            hit[k] = True
    G, Kp = int(np.ceil(gap / 0.02)), int(round(keep * sr))
    cut, i = [], 0
    while i < nf:   # (the empty stretches long enough, with no onset in them)
        if loud[i]:
            i += 1
            continue
        j = i
        while j < nf and not loud[j]:
            j += 1
        h = np.flatnonzero(hit[i:j])
        je = i + int(h[0]) if len(h) else j   # (a syllable rising out of it: kept from its onset on)
        edge = i == 0 or je == nf
        if je - i >= G or (edge and je > i):
            a0, a1 = i * F + (Kp if i else 0), (je * F if je < nf else N) - (Kp if je < nf else 0)
            if a1 > a0:
                cut.append([a0, a1])
        i = j
    spans, a = [], 0
    for c0, c1 in cut:
        if c0 > a:
            spans.append([a, c0])
        a = max(a, c1)
    if a < N:
        spans.append([a, N])
    return [sp for sp in spans if sp[1] > sp[0]]


def _vocal_bars(track, bar0, n):
    """A song's bars of its vocals stem as they are: its own tempo and pitch (a chopper's chops play at their own speed;
    the song's bars only say where), at the library's rate. -> ((2, N) float32, seconds a bar)"""
    import soundfile as sf
    from .prep import library
    m = library()[int(track)]
    bt = m["bars"]
    nb = len(bt) - 1
    bars = max(1, min(int(n), nb))
    bar0 = max(0.0, min(float(bar0 or 0), nb - bars))
    a, b = (float(np.interp(x, np.arange(len(bt)), bt)) for x in (bar0, bar0 + bars))
    src = core.DIR / f"t{int(track)}" / "vocals.flac"
    info = sf.info(str(src))
    y, sr = sf.read(str(src), start=int(a * info.samplerate), frames=max(1, int((b - a) * info.samplerate)), dtype="float32",
                    always_2d=True)
    y = np.ascontiguousarray(y.T)
    if sr != C.SR:
        from scipy.signal import resample_poly
        from math import gcd as _g
        g_ = _g(int(sr), int(C.SR))
        y = resample_poly(y, int(C.SR) // g_, int(sr) // g_, axis=1).astype(np.float32)
    return y, (b - a) / bars


def _song_start(track, bar0, n):
    """Where a song's bars bar0.. (n of them, clamped as _vocal_bars clamps them) start in it, in seconds."""
    from .prep import library
    bt = library()[int(track)]["bars"]
    nb = len(bt) - 1
    bars = max(1, min(int(n), nb))
    bar0 = max(0.0, min(float(bar0 or 0), nb - bars))
    return float(np.interp(bar0, np.arange(len(bt)), bt))


def _song_contour(q, n):
    """A song loop's vocal contour as its song was tracked once (render.contour, cached by the song) and where the loop
    starts in it -> (seconds a frame, f0, start s), or None (a bounce, a song not tracked or not in the library)."""
    if q.get("bounce") or q.get("track") is None:
        return None
    try:
        from .render import contour
        a = _song_start(q["track"], q.get("bar0") or 0, n)
        hop, f0 = contour(int(q["track"]), "vocals")
        return float(hop), np.asarray(f0, np.float64), a
    except (FileNotFoundError, KeyError, OSError, TypeError, ValueError, IndexError, RuntimeError):
        return None


def scored_chops(z, voice, sr=None):
    """A vocal's syllables and words (ableton._vsegs, none merged for a count), each at most VC_LONG s, scored: loud,
    sung (its voiced share), a syllable's length. -> [[a, b, score]] samples, in order"""
    from ..ableton import _vsegs
    sr = sr or C.SR
    segs = _vsegs(z, 10 ** 6, 0.08, voice)
    m = z.mean(0)
    hop, f0 = voice if voice is not None else (None, None)
    f0 = np.asarray(f0) if f0 is not None else None
    out = []
    for a, b in segs:
        L = (b - a) / sr
        r = 10 * np.log10(np.mean(m[a:b] ** 2) + 1e-12)
        v = float(np.mean(f0[int(a / sr / hop):max(int(a / sr / hop) + 1, int(b / sr / hop))] > 0)) if f0 is not None and len(f0) else 0.0
        out.append([int(a), int(min(b, a + int(VC_LONG * sr))), round(float(r + 10 * v - (6 if L < 0.12 or L > 0.8 else 0)), 3)])
    return out


def spread_chops(scored, M, k, notes=None):
    """k of the scored chops, spread over all M samples: the best in each of k equal stretches first (one singing a
    note none picked before sings, where one does: notes, each candidate's, or None), then the best of the rest.
    -> [[a, b]] in order"""
    if len(scored) <= k:
        return [[a, b] for a, b, _ in scored]
    pick, sung = set(), set()
    for i in range(k):
        lo, hi = i * M / k, (i + 1) * M / k
        inb = sorted((j for j, g in enumerate(scored) if lo <= g[0] < hi), key=lambda j: -scored[j][2])
        if inb:
            nn = lambda j: None if not notes or notes[j] is None else int(round(notes[j]))
            j = next((j for j in inb if nn(j) is not None and nn(j) not in sung), inb[0])
            pick.add(j)
            if nn(j) is not None:
                sung.add(nn(j))
    for j in sorted(range(len(scored)), key=lambda j: -scored[j][2]):
        if len(pick) >= k:
            break
        pick.add(j)
    return [scored[j][:2] for j in sorted(pick)]


def _loop_audio(q, n, bpm, key, groove):
    """A chopper's vocal loop: a song's bars as they are (_vocal_bars: its own tempo), or a bounced loop at the tempo;
    stereo float32. -> (y, seconds a bar), (None, None) when it cannot be."""
    import soundfile as sf
    try:
        if q.get("bounce"):
            f = LP.bounce_render(q["bounce"], float(bpm), key)
            y, _ = sf.read(str(f), dtype="float32", always_2d=True)
            y, bar = np.ascontiguousarray(y.T), 240.0 / float(bpm)
        else:
            y, bar = _vocal_bars(q["track"], q.get("bar0") or 0, n)
    except (FileNotFoundError, KeyError, OSError, TypeError, ValueError, IndexError, RuntimeError):
        return None, None
    if y.shape[0] == 1:
        y = np.repeat(y, 2, 0)
    y = y[:2]
    return (y, bar) if y.shape[1] else (None, None)


def _rel(f):
    try:
        return f.relative_to(C.LIB_ROOT).as_posix()
    except ValueError:
        return str(f)


def material(loops, n, res, bpm, key=None, groove=None, tenv=100, clean=None):
    """A chopper's material: each loop rendered as a vocals layer (loops.render, or bounce_render for a bounced one),
    level-matched (skip_gain), its Transients shaped (tenv < 100), its true silences cut out (sung_spans: under -50 dBFS
    for more than 0.2 s, 30 ms kept either side) and the rest, in bits, each faded 5 ms in and out and joined end to end
    with every other loop's into one stereo float32 file. Its contour (retune.fast_track) and the chops proposed on it
    at its syllables and words (ableton._vsegs, at most 16 and at most the cycle's steps) with their sung notes.
    Cached (core.CACHE vc-<hash>.wav and .json). -> {file, url (relative to the library when it is in it), dur, sr,
    bits [[loop, c0, c1, src a s, src b s, dst a s, dst b s]], chops [[a, b]] (fractions of the material), notes, hop,
    f0, sig}. Nothing sounding: ValueError."""
    import soundfile as sf
    n, res = max(1, int(n or 1)), max(1, int(res or 16))
    cyc, tv, L = n * res, clean_tenv(tenv), _clean_loops(loops)
    g = groove if isinstance(groove, (list, tuple)) else None
    bb = any(q.get("bounce") for q in L)   # (a song's bars are as they are: only a bounced loop follows the tempo and key)
    L = [{k: v for k, v in q.items() if k not in ("semis", "k")} if not q.get("bounce") else q for q in L]
    L = vclean_loops(L, clean)   # (a song's loop marked when it plays its clean vocals: vclean.py; clean, the slot's, on unless False)
    h = hashlib.sha1(json.dumps([VC_V, L, n, res] + ([round(float(bpm), 3), str(key or "")] if bb else []) + [tv], sort_keys=True,
                                default=str).encode()).hexdigest()[:16]
    out, side = core.CACHE / f"vc-{h}.wav", core.CACHE / f"vc-{h}.json"
    if out.exists() and side.exists():
        try:
            meta = json.loads(side.read_text())
            return dict(meta, file=str(out), url=_rel(out))
        except (OSError, ValueError):
            pass
    parts, bits, pos, F, lbar, sc = [], [], 0, max(1, int(VC_JOIN * C.SR)), [], []
    for i, q in enumerate(L):
        y, bar = _loop_audio(q, int(q.get("n") or n), bpm, key, g)
        sc.append(_song_contour(q, int(q.get("n") or n)) if y is not None else None)
        lbar.append(round(bar, 5) if bar else None)   # (seconds a bar of each loop, as it is: a chop's own step)
        if y is None:
            continue
        gain = LP.skip_gain(y)
        y = (y * gain).astype(np.float32)
        if tv < 100:
            y = LP.transients_loop(y, C.SR, tv)
        N = y.shape[1]
        cell = bar * C.SR / res
        yc = vclean_audio(q, y, int(q.get("n") or n), tv)   # (its clean vocals, when marked: cut where the stem as it is is silent)
        for a, b in sung_spans((yc if yc is not y else y) / gain):   # (on its clean vocal when that is what it plays: less left between words)   # (only true silence cut out: VC_QUIET for longer than VC_GAP)
            c, c1 = int(a // cell), int(np.ceil(b / cell))
            seg = yc[:, a:b].astype(np.float32).copy()
            f = min(F, seg.shape[1] // 2)
            if f:
                seg[:, :f] *= ((np.arange(f) + 0.5) / f).astype(np.float32)
                seg[:, -f:] *= (1 - (np.arange(f) + 0.5) / f).astype(np.float32)
            bits.append([i, c, c1, round(a / C.SR, 5), round(b / C.SR, 5), round(pos / C.SR, 5), round((pos + b - a) / C.SR, 5)])
            parts.append(seg)
            pos += b - a
    if not parts:
        raise ValueError("nothing sung in these loops: deal others")
    mat = np.concatenate(parts, axis=1)
    M = mat.shape[1]
    from scipy.signal import resample_poly
    from .. import retune
    from ..ableton import _vsegs, seg_notes
    hop = 256 / (C.SR // 2)
    f0 = np.zeros(int(np.ceil(M / (hop * C.SR))) + 1, np.float64)   # (the material's contour: each loop's from its song's,
    for i in range(len(L)):                                          # tracked once and kept; else tracked here)
        bi = [b for b in bits if b[0] == i]
        if not bi:
            continue
        if sc[i] is not None:
            hh, fs, a = sc[i]
            src = lambda b, t: a + b[3] + (t - b[5])
        else:
            P0 = bi[0][5]
            z = mat[:, int(round(P0 * C.SR)):int(round(bi[-1][6] * C.SR))]
            hh, fs = retune.fast_track(resample_poly(z.mean(0), 1, 2).astype(np.float32))
            fs = np.asarray(fs, np.float64)
            src = lambda b, t: t - P0
        for b in bi:
            ks = np.arange(int(np.ceil(b[5] / hop)), min(len(f0), int(np.ceil(b[6] / hop))))
            if not len(ks) or not len(fs):
                continue
            ix = np.rint(src(b, ks * hop) / hh).astype(np.int64)
            ok = (ix >= 0) & (ix < len(fs))
            f0[ks[ok]] = fs[ix[ok]]
    voice = (hop, f0)
    import librosa
    scored, ons = [], []   # (each loop's syllables and onsets, found once a loop and kept: a song dealt again is ready)
    for i in range(len(L)):
        bi = [b for b in bits if b[0] == i]
        if not bi:
            continue
        A0, A1 = int(round(bi[0][5] * C.SR)), int(round(bi[-1][6] * C.SR))
        kf = core.CACHE / ("vcs-" + hashlib.sha1(json.dumps([VC_V, L[i], int(L[i].get("n") or n), tv, A1 - A0] + (
            [round(float(bpm), 3), str(key or ""), g] if L[i].get("bounce") else []), sort_keys=True, default=str).encode()).hexdigest()[:16] + ".json")
        try:
            got = json.loads(kf.read_text())
        except (OSError, ValueError):
            z = mat[:, A0:A1]
            f0i = f0[int(round(A0 / C.SR / hop)):]
            got = dict(scored=scored_chops(z, (hop, f0i)),
                       ons=[round(float(x), 4) for x in librosa.onset.onset_detect(y=z.mean(0)[::2], sr=C.SR // 2, hop_length=256, backtrack=True, units="time")])
            kf.parent.mkdir(parents=True, exist_ok=True)
            kf.write_text(json.dumps(got))
        scored += [[a + A0, b + A0, sc_, i] for a, b, sc_ in got["scored"]]
        ons += [x + A0 / C.SR for x in got["ons"]]
    cn = seg_notes([g[:2] for g in scored], voice)
    segs = spread_chops([g[:3] for g in scored], M, VC_PROPOSE, cn)
    lprop = [[[round(g[0] / M, 6), round(g[1] / M, 6), g[2], cn[k]] for k, g in enumerate(scored) if g[3] == i] for i in range(len(L))]   # (each loop's syllables, scored: a loop dealt anew proposes its own, as many as it had)
    notes = seg_notes(segs, voice)
    lmed = []   # (each loop's vocal note, octave-robust: a chop is read in its song's octave)
    for i in range(len(L)):
        z = [f0[k] for b in bits if b[0] == i for k in range(int(b[5] / hop), min(len(f0), int(np.ceil(b[6] / hop)))) if f0[k] > 0]
        lmed.append(song_median(69 + 12 * np.log2(np.asarray(z) / 440.0)) if z else None)
    meta = dict(dur=round(M / C.SR, 5), sr=C.SR, M=M, bits=bits, lbar=lbar, lmed=lmed, lprop=lprop, onsets=[round(float(x), 4) for x in ons],
                chops=[[round(a / M, 6), round(e / M, 6)] for a, e in segs], notes=notes, hop=hop,
                f0=[round(float(x), 1) for x in f0], sig=h)
    core.CACHE.mkdir(parents=True, exist_ok=True)
    with _cache_output(out) as tmp:
        sf.write(str(tmp), mat.T, C.SR, subtype="PCM_16" if M > 60 * C.SR else "FLOAT")   # (a whole song's: half the size)
    side.write_text(json.dumps(meta))
    return dict(meta, file=str(out), url=_rel(out))


# ---- a chopper's cycle
def _clean_chops(chops, meta):
    out = []
    for x in chops if isinstance(chops, (list, tuple)) else ():
        try:
            a, b = float(x[0]), float(x[1])
        except (TypeError, ValueError, IndexError):
            continue
        if 0 <= a < b <= 1:
            out.append([a, b])
    return out if out else [list(map(float, x)) for x in meta.get("chops") or ()]


def _clean_wauto(w):
    if not isinstance(w, (list, tuple)) or not w:
        return None
    out = []
    for x in w:
        try:
            v = float(x)
            out.append(None if x is None or isinstance(x, bool) or v != v else int(max(-7, min(7, _js_round(v)))))
        except (TypeError, ValueError):
            out.append(None)
    return out if any(v is not None for v in out) else None


def chop_cond_merge(cc, sc):
    """A step's condition over its chop's, field by field: its chance, its plays, its effects win (studio.js vcCondMerge)."""
    if not cc:
        return sc or None
    if not sc:
        return cc
    o = dict(cc)
    for k in ("w", "ab"):
        if sc.get(k) is not None:
            o[k] = sc[k]
    if sc.get("fx"):
        for k in ("fx", "fw", "fxn", "gd"):
            o.pop(k, None)
            if sc.get(k) is not None:
                o[k] = sc[k]
    return skip_cond_clean(o)


def chop_conds(p, cyc, n):
    """A chopper's conditions as its passes read them (studio.js vcConds): each lit step's own over its chop's
    (p["ccond"][j], every hit of chop j). None when none."""
    own = skip_conds(p.get("cond"), cyc)
    ac = skip_cond_clean(p.get("acond"))   # (the track's own, every hit: under a chop's, under a step's)
    cc = p.get("ccond")
    if (not isinstance(cc, list) or not any(cc)) and not ac:
        return own
    cc = cc if isinstance(cc, list) else []
    cc = [skip_cond_clean(x) for x in cc[:n]] + [None] * max(0, n - len(cc))
    seq = [j if _isint(j) else -1 for j in (list(p.get("seq") or []) + [-1] * cyc)[:cyc]]
    out = [chop_cond_merge(chop_cond_merge(ac, cc[seq[s]] if 0 <= seq[s] < n else None), own[s] if own else None) if seq[s] >= 0 else None for s in range(cyc)]
    return out if any(out) else None


def _clean_nst(v, cyc):
    """A chopper's note starts as saved (1 where a note begins, cyc of them), or None (every run of one chop a note)."""
    if not isinstance(v, (list, tuple)) or len(v) != cyc:
        return None
    out = [1 if x in (1, True) else 0 for x in v]
    return out if any(out) else None


def _wheel(p):
    try:
        v = float(p.get("wheel") or 0)
    except (TypeError, ValueError):
        return 0
    return int(max(-7, min(7, _js_round(v)))) if v == v else 0


def _clean_ctgt(v, n):
    """Each chop's note as the page resolved it (spread across the key, set by hand, or None: as sung), n of them; None
    when none has one."""
    if not isinstance(v, (list, tuple)):
        return None
    out = []
    for x in list(v)[:n] + [None] * max(0, n - len(v)):
        try:
            out.append(None if x is None or isinstance(x, bool) else int(_js_round(float(x))))
        except (TypeError, ValueError):
            out.append(None)
    return out if any(x is not None for x in out) else None


def tune_of(p):
    """A chopper's Tune (the Vocals track's p.tune {amt, spd, off}; autotune False saved before: off) -> (on, Strength
    0..1, Glide ms)"""
    T = p.get("tune") if isinstance(p.get("tune"), dict) else {}
    try:
        amt = max(0.0, min(1.0, float(T.get("amt", 1))))
    except (TypeError, ValueError):
        amt = 1.0
    try:
        spd = max(0.0, min(300.0, float(T.get("spd") or 0)))
    except (TypeError, ValueError):
        spd = 0.0
    return (p.get("autotune") is not False and not T.get("off") and amt > 0), amt, spd


def chopper_fields(p):
    """What a chopper part carries beyond a slicer's, cleaned, as a render's request keeps it (loops.skip_render hashes
    it): chops, wauto, wheel, autotune (only when off), formant (only "move"), each left out when unset."""
    out = {}
    ch = [x for x in _clean_chops(p.get("chops"), {}) if x]
    if ch:
        out["chops"] = [[round(a, 6), round(b, 6)] for a, b in ch]
    w = _clean_wauto(p.get("wauto"))
    if w:
        out["wauto"] = w
    if _wheel(p):
        out["wheel"] = _wheel(p)
    on, amt, spd = tune_of(p)
    if not on or amt != 1 or spd:
        out["tune"] = {"on": on, "amt": amt, "spd": spd}
    if p.get("trans"):
        out["trans"] = p.get("trans")
    co = _clean_ctgt(p.get("coff"), len(ch))
    if co and any(co):
        out["coff"] = co
    ls = [round(float((x or {}).get("semis") or 0)) for x in p.get("loops") or []]
    if any(ls):
        out["lsemis"] = ls   # (each loop's song pitch: what its chops sing)
    if p.get("handChops"):
        out["handChops"] = True
    cc = p.get("ccond")
    if isinstance(cc, list) and any(cc):
        out["ccond"] = [skip_cond_clean(x) for x in cc[:len(ch)]]   # (its chops' own conditions)
    if skip_cond_clean(p.get("acond")):
        out["acond"] = skip_cond_clean(p.get("acond"))   # (the track's own)
    try:
        ns = _clean_nst(p.get("nst"), max(1, int(p.get("n") or 1)) * max(1, int(p.get("res") or 16)))
    except (TypeError, ValueError):
        ns = None
    if ns:
        out["nst"] = ns
    if p.get("formant") == "keep":   # (a chopper's voice shifts with its pitch unless kept)
        out["formant"] = "keep"
    ct = _clean_ctgt(p.get("ctgt"), len(ch))
    if ct:
        out["ctgt"] = ct
    try:
        cyc = max(1, int(p.get("n") or 1)) * max(1, int(p.get("res") or 16))
    except (TypeError, ValueError):
        cyc = 16
    out.update(feel_fields(p, cyc))
    return out


def chop_feel(p, cyc):
    """Step s's velocity (Generate's accent): 100 without accents, else with one 100 + 27 a, without 100 - 60 a,
    a = accAmt / 100."""
    A, aa = feel_fields(p, cyc).get("acc"), _amt(p, "accAmt", 0, 100, 50) / 100

    def at(s):
        av = A[s] if A and s < len(A) else None
        return 100.0 if A is None or av is None else (100 + 27 * aa if av else 100 - 60 * aa)
    return at


def chop_audio(cache, mat, f0, hop, A, B, note, mode="keep"):
    """A chop's samples A..B of the material as a hit sings them (note: chop_note's): tuned (note's tgt) by
    slicetune.tune_bake on the chop read from the contour frame at or before A (so the contour lines up), the lead-in
    then skipped; else tape-style at 2^(shift/12) (linear interpolation); else as it is. Kept in cache."""
    tgt, shift, o = note.get("tgt"), float(note.get("shift") or 0), int(note.get("oct") or 0)
    key = (A, B, "t", float(tgt), mode, o) if tgt is not None else (A, B, "r", shift)
    if key in cache:
        return cache[key]
    if tgt is not None:
        hs = hop * C.SR
        fA = int(np.floor(A / hs))
        A0 = int(_js_round(fA * hs))
        seg = mat[:, A0:B]
        fz = np.asarray(f0[fA:int(np.ceil(B / hs)) + 1], np.float64)
        m = chop_register(contour_prep(fz * 2.0 ** (-o / 12) if o else fz))   # (its contour in its song's octave, as its note is: chop_fold; one register for the chop)
        z = tune_bake(seg, C.SR, m, hop, {"tgt": [float(tgt)], "glide": [0], "prev": None}, mode)[:, A - A0:]
    elif shift:
        r = 2.0 ** (shift / 12)
        seg = mat[:, A:B]
        n = int(np.floor((seg.shape[1] - 1) / r)) + 1 if seg.shape[1] else 0
        x = np.arange(n) * r
        i = np.minimum(np.floor(x).astype(np.int64), max(0, seg.shape[1] - 1))
        j = np.minimum(i + 1, max(0, seg.shape[1] - 1))
        fr = (x - i).astype(np.float32)
        z = seg[:, i] * (1 - fr) + seg[:, j] * fr
    else:
        z = mat[:, A:B]
    z = np.ascontiguousarray(z, np.float32)
    cache[key] = z
    return z


def hit_audio(z, D, f, vel=100, bend=None, steps=None, glide=0.0):
    """A hit's audio, D samples at most, as it is placed: its chop's audio z (from its start), faded in from the line and
    out over its last 4 ms; reverse: the whole chop read backwards from its end; stutter n: the first floor(D/n) of it
    n times, each 0.8 of the last, with 2 ms fades (slicetune.skip_cut's). vel: its accent's velocity (100: as it is).
    A hit sounds until its note ends (D) or its chop's audio does, whichever is first, faded over its last 5 ms only
    (nothing is cut to a step; a chop's tail is its own). bend: the wheel's semitones a step
    (bend_read, steps samples a step), none or all 0: as it is."""
    X, XS = max(2, int(_js_round(VC_X * C.SR))), max(2, int(_js_round(VC_XS * C.SR)))
    st = skip_fx_of(f, "stutter")
    if skip_fx_of(f, "reverse"):
        z = z[:, ::-1]
    if bend and any(bend) and steps:
        z = bend_read(z, D, bend, steps, glide)
    if st:
        k = st.get("n") or 4
        seg = max(1, D // k)
        out = np.zeros((z.shape[0], D), np.float32)
        for r in range(k):
            a = r * seg
            end = seg if r < k - 1 else D - r * seg
            piece = z[:, :min(end, z.shape[1])].copy()
            m = piece.shape[1]
            if not m:
                continue
            w = np.ones(m, np.float32) * 0.8 ** r
            i = np.arange(m)
            if r > 0:
                w = np.where(i < XS, w * (i + 0.5) / XS, w)
            w = np.where(i >= end - XS, w * np.maximum(0, end - i - 0.5) / XS, w)
            out[:, a:a + m] += piece * w
        m = D
        y = out
    else:
        m = min(D, z.shape[1])
        y = z[:, :m].copy()
    if not m:
        return y[:, :0]
    i = np.arange(m)
    w = np.ones(m, np.float32)
    w = np.where(i < X, w * (i + 0.5) / X, w)
    XO = X if st else max(2, int(_js_round(VC_XO * C.SR)))
    w = np.where(i >= m - XO, w * (m - i - 0.5) / XO, w)
    return (y * w * (float(vel) / 100)).astype(np.float32)


def chop_plan(p, bpm, groove=None, key=None):
    """A chopper's passes as hits: the material, and for each of P passes the hits chop_pass and chop_runs give, each
    with what it sings (chop_note). -> dict(meta, mat, chops, cyc, N (samples a cycle), P, mode, hits [{k, s0, L, j, fx,
    A, B, sung, note}]); None when it has no material."""
    import soundfile as sf
    n, res = max(1, int(p.get("n") or 1)), max(1, int(p.get("res") or 16))
    cyc = n * res
    key = key or p.get("key")
    try:
        meta = material(p.get("loops") or [], n, res, bpm, key, p.get("groove") if groove is None else groove, 100,
                        p.get("clean"))   # (a chopper has no Transients: one saved before is not read)
        mat, _ = sf.read(meta["file"], dtype="float32", always_2d=True)
    except (FileNotFoundError, KeyError, OSError, TypeError, ValueError, IndexError, RuntimeError):
        return None
    mat = np.ascontiguousarray(mat.T)[:2]
    M = mat.shape[1]
    chops = _clean_chops(p.get("chops"), {} if p.get("handChops") else meta)   # (chopped by hand: none proposed)
    f0, hop = np.asarray(meta["f0"], np.float64), float(meta["hop"])
    seq = [int(j) if _isint(j) else -1 for j in (list(p.get("seq") or ()) + [-1] * cyc)[:cyc]]
    cond, t = chop_conds(p, cyc, len(chops)), skip_track(p)   # (each step's own condition over its chop's)
    from .loops import _skip_plen
    ps = _skip_plen(p, cyc)
    pitch = pitch_clean(p.get("pitch"), ps)
    wauto, wheel = _clean_wauto(p.get("wauto")) if VC_RECORD else None, _wheel(p)
    tune, amt, spd = tune_of(p)
    try:
        trans = max(-12, min(12, int(_js_round(float(p.get("trans") or 0)))))   # (the Tune card's Transpose)
    except (TypeError, ValueError):
        trans = 0
    mode, K = "keep" if p.get("formant") == "keep" else "move", key_of(key)
    P = skip_passes(cond, t, cyc, pitch)
    if wauto and len(wauto) != cyc:   # (the wheel's take has its own length: its period in passes too)
        per = len(wauto) * cyc // gcd(len(wauto), cyc) // cyc
        P = P * per // gcd(P, per)
    sung0 = [chop_sung(f0, hop, a, b, M) for a, b in chops]
    ctgt = _clean_ctgt(p.get("ctgt"), len(chops)) or [None] * len(chops)   # (each chop's own note: the page's spread)
    coff = [max(-12, min(12, x)) if x is not None else 0 for x in (_clean_ctgt(p.get("coff"), len(chops)) or [0] * len(chops))]   # (each chop's own offset, -12..12)
    lp = p.get("loops") or []

    def semi_of(j):   # (the song pitch of the loop chop j was cut from: its bit's loop)
        t = chops[j][0] * M / C.SR + 1e-6
        b = next((b for b in meta["bits"] if b[5] - 1e-6 <= t <= b[6] + 1e-6), None)
        try:
            return max(-12, min(12, int(_js_round(float((lp[b[0]] or {}).get("semis") or 0))))) if b and b[0] < len(lp) else 0
        except (TypeError, ValueError):
            return 0
    semis = [semi_of(j) for j in range(len(chops))]

    def loop_of(j):
        t = chops[j][0] * M / C.SR + 1e-6
        b = next((b for b in meta["bits"] if b[5] - 1e-6 <= t <= b[6] + 1e-6), None)
        return b[0] if b else None
    lmed = meta.get("lmed") or []
    fo = [chop_fold(sung0[j], lmed[loop_of(j)] if loop_of(j) is not None and loop_of(j) < len(lmed) else None) for j in range(len(chops))]
    sung, octs = [x[0] for x in fo], [x[1] for x in fo]   # (each chop's note in its song's octave; what was taken off)
    ctgt = [None if c is None or sung[j] is None else c - 12 * int(_js_round((c - sung[j]) / 12)) for j, c in enumerate(ctgt)]   # (a spread note: within 6 of where it was sung)
    fe = chop_feel(p, cyc)
    nst = _clean_nst(p.get("nst"), cyc)   # (where its notes begin: the roll's notes, not its runs)
    hits = []
    for k in range(P):
        r = chop_pass({"seq": seq, "cond": cond, "count": len(chops), "fill": t["fill"], "vary": t["vary"],
                       "drift": t["drift"], "seed": t["seed"], "nst": nst}, k)
        mel = pitch_resolve_at(pitch, t["seed"], cyc, k, 0) if pitch else None
        fx = [skip_fx_without(f, "stutter") for f in r["fx"]]   # (a chopper has no stutter: one saved before plays plain)
        for s0, L, j, f in chop_runs(r["seq"], fx):
            a, b = chops[j]
            m_ = mel["tgt"][s0] if mel else None
            W = lambda i: wauto[i % len(wauto)] if wauto and wauto[i % len(wauto)] is not None else wheel
            pf = skip_fx_of(f, "pitch")
            off = trans + coff[j] + semis[j] + (pf.get("d") or 0 if pf else 0)   # (its loop's song pitch, its own offset, the Transpose, a pitch effect)
            vel, note = fe(s0), chop_note(sung[j], m_, off, K, tune)   # (its own note; the wheel bends it, a step at a time)
            if tune and K and sung[j] is not None and m_ is None:   # (its note, spread or as sung, plus the offsets, in the key)
                tg = float(chop_snap((ctgt[j] if ctgt[j] is not None else sung[j]) + off, K))
                note = {"tgt": tg, "shift": round(tg - sung[j], 2)}
            bend = [chop_bend(note["tgt"], W(k * cyc + s0 + m), K, tune) for m in range(L)]
            if note["tgt"] is not None and amt < 1:   # (Strength under 100 %: that share of the way, tape-style)
                note = {"tgt": None, "shift": round(note["shift"] * amt, 2)}
            b0 = bend[0]
            note0 = dict(note, tgt=note["tgt"] + b0 if note["tgt"] is not None else None, shift=note["shift"] + b0) if b0 else note
            gl = skip_fx_of(f, "glide")
            glided = bool(gl)
            if glided:   # (the glide effect: a staircase over the hit, each step on the key's note, from the bend at its start)
                gs = chop_glide(note["tgt"] if note["tgt"] is not None else None, gl.get("d") or -7, K, tune)
                bend = [b0] + [b0 + x for x in gs]
                f = skip_fx_without(f, "glide")
            if octs[j]:
                same, note = note0 is note, dict(note, oct=octs[j])
                note0 = note if same else dict(note0, oct=octs[j])
            hits.append(dict(k=k, s0=s0, L=L, j=j, fx=f, A=int(_js_round(a * M)), B=int(_js_round(b * M)), sung=sung[j],
                             note=note, note0=note0, bend=bend, vel=vel, gsteps=len(bend) if glided else 0))
    N = int(round(n * 4 * 60.0 / float(bpm) * C.SR))
    return dict(meta=meta, mat=mat, chops=chops, sung=sung, cyc=cyc, N=N, P=P, n=n, res=res, mode=mode, f0=f0, hop=hop, hits=hits,
                glide=spd / 1000)


def vchop_loop(p, bpm, out, groove=None, key=None):
    """A chopper's cycle as P passes in one loop (stereo float32 WAV at the library's rate): each pass's hits
    (chop_plan) placed on their steps, each its chop as it sings (chop_audio), for its run's steps at most (hit_audio).
    No material: one silent cycle. -> beats"""
    import soundfile as sf
    pl = chop_plan(p, bpm, groove, key)
    if pl is None:
        n = max(1, int(p.get("n") or 1))
        sf.write(str(out), np.zeros((int(round(n * 4 * 60.0 / float(bpm) * C.SR)), 2), np.float32), C.SR, subtype="FLOAT")
        return n * 4
    N, cyc, P = pl["N"], pl["cyc"], pl["P"]
    mix, cache = np.zeros((2, N * P), np.float32), {}
    for h in pl["hits"]:
        z = chop_audio(cache, pl["mat"], pl["f0"], pl["hop"], h["A"], h["B"], h["note"], pl["mode"])
        a0 = int(_js_round(h["s0"] * N / cyc))
        D = int(_js_round((h["s0"] + h["L"]) * N / cyc)) - a0
        y = hit_audio(z, D, h["fx"], h.get("vel", 100), h.get("bend"), D / h["gsteps"] if h.get("gsteps") else N / cyc, pl.get("glide", 0))   # (a glide's steps: evenly over the hit)
        at = h["k"] * N + a0
        mix[:, at:at + y.shape[1]] += y[:, :max(0, N * P - at)]
    sf.write(str(out), np.clip(mix, -1, 1).T, C.SR, subtype="FLOAT")
    return pl["n"] * 4 * P


# loops (before this module) renders a chopper through these (its VOCAL hooks; stems imports every module first)
LP.VOCAL.update(loop=vchop_loop, fields=chopper_fields, v=VC_V)
