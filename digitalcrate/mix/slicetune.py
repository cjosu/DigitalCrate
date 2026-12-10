"""The Step Slicer's drawn Tune on the server: a vocal layer pulled hard onto its drawn melody, as the page does it
(static/slicetune.js: the model, the resolver, the contour helpers and the engine, line for line in numpy), so the
strip and the Live set sound like the mixer.

A vocal layer's pitch data, {"seed", "steps"}: steps[s] is None (the voice as it is) or {"note", "glide", "alts"}.
note: semitones from the key's root in the octave the layer sings in (pitch_anchor); glide: 0..1 of the step's start
spent ramping from the step before's target; alts: [{"note", "glide", "w"}], other choices drawn a pass at a time
from a seeded random source (pitch_resolve). The exports play pass 0.

The resampling-plus-period-jump scheme (tune_bake) is adapted from Zita-AT1 / x42 fat1:
  x42/fat1.lv2@96b3da4:src/retuner.cc, Retuner::process (the jump decision at each fragment, a jump being a whole
  number of pitch periods at least a fragment long, the crossfade over one fragment, the unvoiced reset).
  Copyright (C) 2009-2011 Fons Adriaensen <fons@linuxaudio.org>. GNU General Public License, version 2 or (at your
  option) any later version, which allows its use in this AGPL-3.0 project.
"""
import json
import re

import numpy as np

from .. import config as C
from .groove import OFF_GRID, song_map
from .prep import library
from .render import GROOVE_TOL, contour, half_bar, src_bars

SLICE_TUNE_V = 1  # bump when the drawn Tune sounds different: the strip's slicer renders are keyed by it
TUNE_F = 128     # samples a fragment (slicetune.js F)
TUNE_MAXC = 24   # semitones: the largest correction (MAXC)
TUNE_GAP = 2     # contour frames: an unvoiced gap this short inside a note is bridged (GAP)
TUNE_XR = 64     # samples ('keep'): the crossover where a target starts or stops is 2 TUNE_XR (XR)
TUNE_SM = 16     # samples ('keep'): the marks are looked for on the voice smoothed over 2 TUNE_SM + 1 (SM)
_M32 = 0xFFFFFFFF


def _imul(a, b):
    return (a * b) & _M32


def _rng(seed):
    """mulberry32, as slicetune.js rng: a function giving the next draw in [0, 1)."""
    st = [seed & _M32]

    def draw():
        st[0] = (st[0] + 0x6D2B79F5) & _M32
        t = st[0]
        t = _imul(t ^ (t >> 15), t | 1)
        t ^= (t + _imul(t ^ (t >> 7), t | 61)) & _M32
        return ((t ^ (t >> 14)) & _M32) / 4294967296
    return draw


def _pass_seed(seed, n):
    h = (_imul((int(seed) & _M32) ^ 0x9E3779B9, 0x85EBCA6B) ^ _imul(int(n) & _M32, 0xC2B2AE35)) & _M32
    return (h ^ (h >> 16)) & _M32


def _num(v):
    if v is None or v == "" or isinstance(v, bool):
        return False
    try:
        return bool(np.isfinite(float(v)))
    except (TypeError, ValueError):
        return False


def _c01(v):
    try:
        return max(0.0, min(1.0, float(v or 0)))
    except (TypeError, ValueError):
        return 0.0


def _js_round(x):
    return float(np.floor(x + 0.5))


def _note(v):
    return _js_round(float(v) * 100) / 100 if _num(v) else None


TUNE_GMAX = 64   # steps: the longest glide (GMAX)


def _glide(v):
    try:
        return _js_round(max(0.0, min(TUNE_GMAX, float(v or 0))) * 1000) / 1000
    except (TypeError, ValueError):
        return 0.0


def _chance(v):
    return _js_round(max(0.0, min(1.0, float(v))) * 1000) / 1000 if _num(v) else 1.0


def _clean_note(o):
    if not isinstance(o, dict) or not _num(o.get("n")):
        return None
    out = {"n": _note(o["n"])}
    g, w = _glide(o.get("g")), _chance(o.get("w"))
    if g:
        out["g"] = g
    if w != 1:
        out["w"] = w
    return out


def _clean_step(st):
    out = _clean_note(st)
    if not out:
        return None
    alts = [x for x in map(_clean_note, st.get("alts") or []) if x] if isinstance(st.get("alts"), list) else []
    if alts:
        out["alts"] = alts
    return out


def pitch_clean(steps, cyc):
    """A slicer's melody as saved (cyc steps: None or {n, g, w, alts}), or None when no step has a note
    (slicetune.js clean)."""
    if not isinstance(steps, list):
        return None
    out = [_clean_step(steps[s] if s < len(steps) else None) for s in range(cyc)]
    return out if any(out) else None


def _pick(st, u):
    if not st:
        return None
    opts = [{"n": o["n"], "g": o.get("g") or 0, "w": 1.0 if o.get("w") is None else o["w"]} for o in [st] + list(st.get("alts") or [])]
    opts = [o for o in opts if o["w"] > 0]
    total = sum(o["w"] for o in opts)
    if not total:
        return None
    x = u * max(1.0, total)
    for o in opts:
        if x < o["w"]:
            return o
        x -= o["w"]
    return None


def _resolve_one(steps, seed, cyc, n, anchor, prev_last=None):
    r = _rng(_pass_seed(seed or 1, n))
    tgt, glide = [], []
    for s in range(cyc):
        c = _pick(steps[s], r())
        tgt.append(anchor + float(c["n"]) if c else None)
        glide.append(c["g"] if c else 0)
    return _slopes(tgt, glide, prev_last)


def _slopes(tgt, glide, prev_last):
    """Glides longer than a step laid out over the steps that hold their note (slicetune.js slopes)."""
    T, Gs, cyc = list(tgt), list(glide), len(tgt)
    for s in range(cyc):
        G, B = glide[s], tgt[s]
        if B is None or not G > 1:
            continue
        A = tgt[s - 1] if s else prev_last
        if A is None:
            Gs[s] = 1
            continue
        k = 1
        while k < G and s + k < cyc and tgt[s + k] == B and not glide[s + k]:
            k += 1
        L = min(G, k)
        for i in range(int(np.ceil(L))):
            T[s + i] = A + (B - A) * min(1, (i + 1) / L)
            Gs[s + i] = min(1, L - i)
    return {"tgt": [None if t is None else _js_round(t * 1000) / 1000 for t in T],
            "glide": [_js_round(g * 1000) / 1000 for g in Gs]}


def pitch_resolve(steps, seed, cyc, n, anchor, prev_steps=None):
    """Pass n's targets (slicetune.js resolve): {tgt: a MIDI note a step or None, glide, prev: where the step before
    the first aimed when the first glides}; None when no step has a target this pass or there is no anchor.
    prev_steps: the pass before's steps when they are not these (a melody of its own length: pitch_resolve_at)."""
    steps = pitch_clean(steps, cyc)
    if not steps or anchor is None:
        return None
    out = _resolve_one(steps, seed, cyc, n, anchor)
    if all(t is None for t in out["tgt"]):
        return None
    if out["tgt"][0] is None or not out["glide"][0] > 0:
        out["prev"] = None
        return out
    before = (pitch_clean(prev_steps, cyc) or [None] * cyc) if prev_steps is not None else steps
    last = _resolve_one(before, seed, cyc, n - 1, anchor)["tgt"][cyc - 1]
    again = _resolve_one(steps, seed, cyc, n, anchor, last)
    again["prev"] = last
    return again


def _midi(hz):
    hz = np.asarray(hz, np.float64)
    with np.errstate(divide="ignore", invalid="ignore"):
        return np.where(hz > 0, 69 + 12 * np.log2(np.where(hz > 0, hz, 1.0) / 440), np.nan)


def pitch_anchor(hz, root):
    """The MIDI note a note of 0 is: the key's root (0..11) in the octave nearest the median of the voiced pitch."""
    if root is None:
        return None
    v = _midi(hz)
    v = v[np.isfinite(v)]
    if not len(v):
        return None
    v = np.sort(v)
    m = v[(len(v) - 1) // 2] if len(v) % 2 else (v[len(v) // 2 - 1] + v[len(v) // 2]) / 2
    return float(root + 12 * np.floor((m - root) / 12 + 0.5))


def key_root(key):
    """A key's root as a pitch class (slicetune.js rootOf), or None."""
    m = re.match(r"^\s*([A-Ga-g])([#♯b♭]?)", str(key or ""))
    if not m:
        return None
    pc = {"c": 0, "d": 2, "e": 4, "f": 5, "g": 7, "a": 9, "b": 11}[m[1].lower()]
    return (pc + {"#": 1, "♯": 1, "b": -1, "♭": -1}.get(m[2], 0)) % 12


from .render import TUNE_FOLD, contour_fold   # (the register fold lives in render, which tunes Vocals tracks with it)


def chop_register(m):
    """One register for a chop: its prepared contour (MIDI), every voiced frame folded by whole octaves to within 6
    semitones of the chop's own median, so no stretch of one syllable is tuned an octave from the rest (slicetune.js
    chopReg)."""
    out = np.asarray(m, np.float64).copy()
    v = np.isfinite(out)
    if v.any():
        med = float(np.median(out[v]))
        out[v] = out[v] - 12 * np.array([_js_round((x - med) / 12) for x in out[v]])
    return out


def contour_prep(hz):
    """Hz a frame -> MIDI a frame (NaN unvoiced), each folded into its register (contour_fold), short gaps bridged, a
    median of three (slicetune.js prep)."""
    a = contour_fold(_midi(hz))
    n = len(a)
    i = 1
    while i < n:
        if np.isnan(a[i]) and not np.isnan(a[i - 1]):
            j = i
            while j < n and np.isnan(a[j]):
                j += 1
            if j < n and j - i <= TUNE_GAP:
                for k in range(i, j):
                    a[k] = a[i - 1] + (a[j] - a[i - 1]) * (k - i + 1) / (j - i + 1)
            i = j
        i += 1
    out = a.copy()
    if n > 2:
        x, y, z = a[:-2], a[1:-1], a[2:]
        ok = np.isfinite(x) & np.isfinite(y) & np.isfinite(z)
        med = np.maximum(np.minimum(x, y), np.minimum(np.maximum(x, y), z))
        out[1:-1] = np.where(ok, med, a[1:-1])
    return out


def contour_at(m, u):
    """The pitch (MIDI) at frame positions u (slicetune.js detAt): between two voiced frames a line, else the nearer."""
    u = np.asarray(u, np.float64)
    i = np.floor(u).astype(np.int64)
    f = u - i
    L = len(m)
    a = np.where((i >= 0) & (i < L), m[np.clip(i, 0, max(0, L - 1))] if L else np.nan, np.nan)
    b = np.where((i + 1 >= 0) & (i + 1 < L), m[np.clip(i + 1, 0, max(0, L - 1))] if L else np.nan, np.nan)
    near = np.where(f < 0.5, a, b)
    out = np.where(np.isnan(a) | np.isnan(b), near, a + (b - a) * f)
    return np.where(np.isnan(near), np.nan, out)


def contour_reorder(m, hop, sr, N, order, fx=None):
    """The contour of a layer re-cut in an order, frame for frame (slicetune.js reorder); fx: a pass's effects
    (skip_vary), a reversed step read backwards, a stuttered one its first 1/n again and again."""
    if not order and not fx:
        return m
    cyc, hs = len(order or fx), hop * sr
    n = int(np.ceil(N / hs)) + 1
    out = np.full(n, np.nan)
    for i in range(n):
        x = min(N - 1, i * hs)
        s = min(cyc - 1, int(np.floor(x * cyc / N)))
        c = order[s] if order else s
        if c >= 0:
            a = _js_round(s * N / cyc)
            dx = _fx_at(fx[s] if fx else None, x - a, _js_round((s + 1) * N / cyc) - a)
            out[i] = contour_at(m, [(_js_round(c * N / cyc) + dx) / hs])[0]
    return out


def _fx_at(f, dx, n):
    """Where the dx-th sample of an n-sample step reads in its chop under an effect (slicetune.js fxAt)."""
    st, rv = skip_fx_of(f, "stutter"), bool(skip_fx_of(f, "reverse"))   # (reversed, then stuttered, as skip_cut plays them)
    at = dx
    if st:
        k = st.get("n") or 4
        seg = max(1, int(np.floor(n / k)))
        at = dx - min(k - 1, int(np.floor(dx / seg))) * seg
    return n - 1 - at if rv else at


def _ratios(N, sr, m, hop, res):
    cyc, hs = len(res["tgt"]), hop * sr
    ratio, act = np.ones(N), np.zeros(N, bool)
    for s in range(cyc):
        T = res["tgt"][s]
        if T is None:
            continue
        a, b = int(_js_round(s * N / cyc)), int(_js_round((s + 1) * N / cyc))
        g = res["glide"][s] or 0
        prev = res["tgt"][s - 1] if s else res.get("prev")
        n = np.arange(a, b)
        fv = m[max(0, int(np.floor(a / hs))):max(0, min(len(m), int(np.ceil(b / hs))))]
        fv = fv[np.isfinite(fv)]
        md = float(np.median(fv)) if len(fv) else None   # (the step's own pitch: its correction is about T - md, never an octave more)
        d = contour_at(m, n / hs)
        x = (n - a) / (b - a)
        tg, w = np.full(len(n), float(T)), np.ones(len(n))
        if g > 0:
            ramp = x < g
            if prev is not None:
                tg = np.where(ramp, prev + (T - prev) * (x / g), tg)
            else:
                w = np.where(ramp, x / g, w)
        ok = np.isfinite(d)
        c = w * (tg - np.where(ok, d, 0))
        if md is not None:   # (a frame read an octave off the step's own pitch: corrected as the step is, never an octave jump)
            e = c - w * (tg - md)
            k = np.floor(e / 12 + 0.5)
            c = np.where((np.abs(e) > 6) & (k != 0) & (np.abs(e - 12 * k) <= 3), c - 12 * k, c)
        c = np.clip(c, -TUNE_MAXC, TUNE_MAXC)
        if md is not None:
            c = np.clip(c, w * (tg - md) - 6, w * (tg - md) + 6)
        ratio[a:b] = np.where(ok, np.power(2.0, c / 12), 1.0)
        act[a:b] = ok
    return ratio, act


def _plan(N, sr, m, hop, ratio, act):
    C_ = np.zeros(N + 1)
    C_[1:] = np.cumsum(ratio)
    F = TUNE_F
    M = max(0, (N - F) // F)
    J, jump, hs = np.zeros(M), np.zeros(M), hop * sr
    off = 0.0
    for j in range(M):
        n0 = j * F
        e = C_[n0] + off - n0
        J[j] = off
        if not act[n0]:
            if abs(e) > 1e-6:
                jump[j] = -e
        else:
            d = float(contour_at(m, [n0 / hs])[0])
            P = sr / (440 * 2 ** ((d - 69) / 12))
            D = P * np.ceil(F / P)
            if e > D / 2:
                jump[j] = -D
            elif e < -D / 2:
                jump[j] = D
        off += jump[j]
    return C_, J, jump, M, off


def _cub(y, p):
    N = len(y)
    i = np.floor(p).astype(np.int64)
    f = p - i
    i %= N
    y0, y1, y2, y3 = y[(i - 1) % N], y[i], y[(i + 1) % N], y[(i + 2) % N]
    return y1 + 0.5 * f * (y2 - y0 + f * (2 * y0 - 5 * y1 + 4 * y2 - y3 + f * (3 * (y1 - y2) + y3 - y0)))


def _bake_move(y, sr, m, hop, ratio, act):
    N, F = y.shape[1], TUNE_F
    C_, J, jump, M, Jend = _plan(N, sr, m, hop, ratio, act)
    i = np.arange(F)
    xf = 0.5 - 0.5 * np.cos(np.pi * (i + 0.5) / F)
    T0 = M * F
    TL = N - T0
    xt = 0.5 - 0.5 * np.cos(np.pi * (np.arange(TL) + 0.5) / TL)
    pos = C_[:N].copy()
    pos[:T0] += np.repeat(J, F)
    pos[T0:] += Jend
    jj = np.zeros(N)
    jj[:T0] = np.repeat(jump, F)
    v = np.zeros(N)
    v[:T0] = np.tile(xf, M) * (jj[:T0] != 0)
    jm = jj != 0
    out = np.empty_like(y)
    for c in range(y.shape[0]):
        ch = y[c].astype(np.float64)
        a = _cub(ch, pos)
        o = a.copy()
        if jm.any():
            o[jm] = (1 - v[jm]) * a[jm] + v[jm] * _cub(ch, pos[jm] + jj[jm])
        o[T0:] = (1 - xt) * a[T0:] + xt * ch[T0:]
        out[c] = o.astype(np.float32)
    return out


def _hz(d):
    return 440 * 2 ** ((d - 69) / 12)


def _rnd(x):
    return int(np.floor(x + 0.5))


def _marks(x, sr, det, a, b):
    """A voiced stretch's analysis marks (slicetune.js marks): one a period, each on the waveform's highest point."""
    t = a + int(np.argmax(x[a:min(b - 1, a + _rnd(sr / _hz(det[a]))) + 1]))
    out = [t]
    while True:
        P = sr / _hz(det[t])
        pred = t + P
        if pred >= b:
            break
        lo, hi = max(t + 1, _rnd(pred - P / 4)), min(b - 1, _rnd(pred + P / 4))
        if hi < lo:
            break
        t = lo + int(np.argmax(x[lo:hi + 1]))
        out.append(t)
    return out


def _bake_keep(y, sr, m, hop, ratio, act):
    K, N = y.shape
    det = contour_at(m, np.arange(N) / (hop * sr))
    v = np.isfinite(det)
    edges = np.flatnonzero(np.diff(np.r_[0, v.astype(np.int8), 0]))
    yd = y.astype(np.float64)
    x = yd.sum(0) / K
    X = np.r_[0.0, np.cumsum(x)]
    n_ = np.arange(N)
    x = (X[np.minimum(N, n_ + TUNE_SM + 1)] - X[np.maximum(0, n_ - TUNE_SM)]) / (2 * TUNE_SM + 1)   # (marks on the voice smoothed)
    out, ws = np.zeros((K, N)), np.zeros(N)
    for a, b in zip(edges[::2], edges[1::2]):
        if not act[a:b].any():
            continue
        A = _marks(x, sr, det, a, b)
        ts, k = float(a), 0
        while ts < b:
            ti = _rnd(ts)
            if ti >= b:
                break
            while k + 1 < len(A) and abs(A[k + 1] - ts) < abs(A[k] - ts):
                k += 1
            L = max(1, _rnd(sr / _hz(det[A[k]])))
            i = np.arange(-L, L + 1)
            w = 0.5 + 0.5 * np.cos(np.pi * i / (L + 1))
            o, s_ = (ti + i) % N, (A[k] + i) % N
            out[:, o] += yd[:, s_] * w   # (a grain's places are all different: 2 L + 1 < N)
            ws[o] += w
            ts += sr / _hz(det[ti]) / ratio[ti]
    S = np.r_[0, np.cumsum(act.astype(np.int64))]
    n = np.arange(N)
    mix = (S[np.minimum(N, n + TUNE_XR + 1)] - S[np.maximum(0, n - TUNE_XR)]) / (2 * TUNE_XR + 1)
    return np.where(mix > 0, mix * out / np.maximum(1, ws) + (1 - mix) * yd, yd).astype(np.float32)


def tune_bake(y, sr, m, hop, res, mode="keep"):
    """A pass of a layer tuned (slicetune.js bake): y (channels, N), one cycle as it plays (its chops cut in); m:
    contour_prep()'d contour on its time (contour_reorder'd); hop: seconds a frame; res: pitch_resolve(); mode: 'keep'
    (pitch-synchronous overlap-add, the formants kept) or 'move' (resampling and period jumps, tape-style). Same length,
    same timing, float32."""
    y = np.asarray(y, np.float32)
    N = y.shape[1]
    if not res or N < 4 * TUNE_F:
        return y.copy()
    ratio, act = _ratios(N, sr, m, hop, res)
    return (_bake_move if mode == "move" else _bake_keep)(y, sr, m, hop, ratio, act)


def layer_contour(track, stem, bar0, n, bpm, semis=0.0, k=1, groove=None):
    """The song's contour (render.contour, tracked once) on a slicer layer's own loop: the render of (track, stem,
    bar0, n, bpm, semis, k, groove) as render() cuts it, frame t at the loop's second t * hop, shifted by semis.
    -> (hop seconds, Hz a frame rounded to 0.01, 0 unvoiced)."""
    track = int(track)
    m = library()[track]
    semis = round(float(semis), 2) or 0.0
    bt = m["bars"]
    n, k = max(1, int(n)), float(k or 1)
    nb = len(bt) - 1
    ns = min(src_bars(n, k), nb)
    bar0 = max(0, min(half_bar(bar0), nb - ns))
    L = int(round(16 * n))
    at = lambda x: int(np.interp(x, np.arange(len(bt)), bt) * C.SR)
    a, b = at(bar0), at(bar0 + ns)
    N = int(round(n * 240.0 / float(bpm) * C.SR))
    hop, f0 = contour(track, stem)
    nf = int(np.ceil(N / C.SR / hop)) + 1
    x = np.arange(nf) * hop * C.SR          # the loop's frames
    src = a + x * (b - a) / N               # the song's frame each plays
    if groove is not None:   # (render's groove warp: the song's hits moved to the groove's places, the rest between)
        tgt = [max(-OFF_GRID, min(OFF_GRID, float(v or 0))) for v in list(groove)[:16]]
        tgt += [0.0] * (16 - len(tgt))
        sm_ = song_map(m, bar0, ns, L, k)
        if sm_ is not None:
            S, H = np.asarray(sm_[0]) * C.SR, list(sm_[1])
            T = (np.arange(L + 1) + np.array([tgt[j % 16] for j in range(L + 1)])) * N / L
            if np.abs(T - (S - a) * N / max(1, b - a)).max() >= GROOVE_TOL * C.SR:
                keep = [0] + [j for j in range(1, L) if H[j]] + [L]
                Tk, Sk = T[keep], S[keep]
                src = np.interp(x, np.r_[Tk - N, Tk, Tk + N], np.r_[Sk - (b - a), Sk, Sk + (b - a)])
                src = a + np.mod(src - a, b - a)
    mm = contour_at(_midi(f0), src / C.SR / hop)
    hz = np.where(np.isfinite(mm), 440 * 2 ** ((np.nan_to_num(mm) - 69 + semis) / 12), 0.0)
    return float(hop), np.round(hz, 2)


def skip_reorder(y, order, xin):
    """A layer's loop re-cut in its order, as the page's skReorder does (its chop runs, each faded out over the 4 ms
    before its last line and in from its first line, xin seconds)."""
    cyc, N = len(order), y.shape[1]
    X, XI = max(2, int(_js_round(0.004 * C.SR))), max(2, int(_js_round(xin * C.SR)))
    runs = []
    for s in range(cyc):
        c = order[s]
        if not c >= 0:
            continue
        if runs and runs[-1][0] + runs[-1][1] == s and (runs[-1][2] + runs[-1][1]) % cyc == c:
            runs[-1][1] += 1
        else:
            runs.append([s, 1, c])
    if len(runs) > 1:
        f, l = runs[0], runs[-1]
        if f[0] == 0 and l[0] + l[1] == cyc and (l[2] + l[1]) % cyc == f[2]:
            runs.pop(0)
            l[1] += f[1]
    out = np.zeros_like(y)
    for s0, L, c0 in runs:
        a, b = int(_js_round(s0 * N / cyc)), int(_js_round((s0 + L) * N / cyc))
        n, src = b - a, int(_js_round(c0 * N / cyc))
        i = np.arange(n)
        w = np.ones(n, np.float32)
        if L < cyc:
            w = np.where(i < XI, w * (i + 0.5) / XI, w)
            w = np.where(i >= n - X, w * (n - i - 0.5) / X, w)
        out[:, (a + i) % N] += y[:, (src + i) % N] * w.astype(np.float32)
    return out


def skip_tuned(y, q, frm, steps, bpm, key, xin, pitch, seed=1, mode="keep", groove=None, n=0, psteps=None, cut=None):
    """One of a slicer's loops as the mixer plays its pass n when the slicer has a melody: y (2, N), its render; q: the
    loop {track, bar0, n, k, semis, order}; xin: its chops' fade in (loops.skip_xin); pitch, seed, mode: the slicer's
    melody (p.pitch), its seed (p.pseed) and formants ('keep' or 'move', p.formant). Its chops cut in (skip_reorder),
    then sung to the melody in its own register (tune_bake). None when it has nothing to tune (not vocals, no melody, no
    key, nothing voiced): the caller plays it as before. psteps: the melody's own length in steps (p.plen; else the
    cycle's), pass n singing its steps n*steps.. round it (pitch_resolve_at); cut: (order, fx), the pass's chops and
    effects (skip_vary) in place of the loop's own order."""
    if frm != "vocals" or not pitch or q.get("bounce"):   # (a bounced layer is audio as it was made: no song's contour to follow)
        return None
    root = key_root(key)
    if root is None:
        return None
    pitch = pitch_clean(pitch, psteps or steps)
    if not pitch:
        return None
    try:
        hop, hz = layer_contour(q["track"], "vocals", q["bar0"], q.get("n") or 1, bpm, q.get("semis") or 0,
                                q.get("k") or 1, groove=groove)
    except (FileNotFoundError, KeyError, OSError, ValueError):
        return None
    res = pitch_resolve_at(pitch, seed, steps, n, pitch_anchor(hz, root))
    if not res:
        return None
    if cut is not None:
        order, fx = cut
        z = skip_cut(y, order, xin, fx) if order or fx else y
        mr = contour_reorder(contour_prep(hz), hop, C.SR, y.shape[1], order, fx)
    else:
        order = q.get("order")
        z = skip_reorder(y, order, xin) if order else y
        mr = contour_reorder(contour_prep(hz), hop, C.SR, y.shape[1], order)
    return tune_bake(z, C.SR, mr, hop, res, "move" if mode == "move" else "keep")


# ---- the melody's own length (slicetune.js win, resolveAt): p.pitch may run longer or shorter than the cycle
def pitch_win(steps, cyc, n):
    """Pass n's steps of a melody of its own length: its steps n*cyc .. n*cyc+cyc-1, round it."""
    P = len(steps) if isinstance(steps, list) else 0
    if not P:
        return None
    if P == cyc:
        return steps
    return [steps[(n * cyc + s) % P] or None for s in range(cyc)]


def pitch_resolve_at(steps, seed, cyc, n, anchor):
    P = len(steps) if isinstance(steps, list) else 0
    if not P:
        return None
    if P == cyc:
        return pitch_resolve(steps, seed, cyc, n, anchor)
    return pitch_resolve(pitch_win(steps, cyc, n), seed, cyc, n, anchor, pitch_win(steps, cyc, n - 1))


# ---- Variations (slicetune.js: draw, cleanCond, conds, trackOf, vary, fxSig, cut, passes), line for line, so the
# strip and the Live set play the passes the mixer plays. The draw and vary: see THIRD_PARTY_NOTICES.md.
SKIP_LN = {"chance": 1, "fx": 2, "drift": 3, "rank": 4, "swap": 5, "alt": 16, "vary": 32, "pick": 48, "perm": 64, "fxk": 80}
SKIP_PLAYS = [(1, 2), (2, 2), (1, 3), (2, 3), (3, 3), (1, 4), (2, 4), (3, 4), (4, 4), (1, 8)]
SKIP_SCAN = 512


def _murmur(x):
    x &= _M32
    x ^= x >> 16
    x = _imul(x, 0x85EBCA6B)
    x ^= x >> 13
    x = _imul(x, 0xC2B2AE35)
    x ^= x >> 16
    return x & _M32


def skip_draw(seed, n, step, lane):
    """A number in [0, 1) fixed by the seed, the pass, the step and the lane (slicetune.js draw)."""
    T = int(np.floor(n))
    i = (int(lane) * 8192 + int(step) + 1) & _M32
    key = (T & _M32) ^ _imul(((T >> 32) & _M32) ^ 0x85EBCA6B, 0xC2B2AE35)
    key ^= _imul(i ^ 0x7F4A7C15, 0x9E3779B9)
    key ^= _imul((int(seed) & _M32) ^ 0x165667B1, 0x27D4EB2D)
    return _murmur(key & _M32) / 4294967296


def skip_cond_clean(c):
    """A step's condition as saved (slicetune.js cleanCond): None or {w, ab, fx, fw, fxn}."""
    if not isinstance(c, dict):
        return None
    o, w = {}, _chance(c.get("w"))
    if w != 1:
        o["w"] = w
    ab = c.get("ab")
    if ab in ("fill", "nofill"):
        o["ab"] = ab
    elif isinstance(ab, (list, tuple)) and len(ab) >= 2:
        try:
            a, b = int(_js_round(float(ab[0]))), int(_js_round(float(ab[1])))
        except (TypeError, ValueError):
            a = b = 0
        if (a, b) in SKIP_PLAYS:
            o["ab"] = [a, b]
    if c.get("sw") is not None:   # (Swap chop: on its loops sab, at chance sw, another chop plays the step)
        sw = _chance(c.get("sw"))
        if sw > 0:
            o["sw"] = sw
            sab = skip_loop_ab_clean(c.get("sab"))
            if sab is not None:
                o["sab"] = sab
    fx, seen = [], set()   # (its effects: one kept as it always was, {fx, fw, fxn, gd}; several as fx: [...])
    for e in skip_fx_list(c):
        x = skip_fx_clean(e)
        if x and skip_fx_key(x) not in seen:
            seen.add(skip_fx_key(x))
            fx.append(x)
    if len(fx) == 1 and "ab" not in fx[0]:
        o.update(fx[0])
    elif fx:
        o["fx"] = fx   # (several, or one with its own plays: a list)
    return o or None


def skip_fx_list(c):
    """A condition's effects as a list (slicetune.js fxList), one saved alone read as one."""
    if not c or not c.get("fx"):
        return []
    f = c["fx"]
    return [e for e in f if isinstance(e, dict)] if isinstance(f, list) else [{"fx": f, "fw": c.get("fw"), "fxn": c.get("fxn"), "gd": c.get("gd")}]


def skip_ab_clean(v):
    """A step's plays as saved (slicetune.js cleanAb): "fill" | "nofill" | [a, b] of SKIP_PLAYS, or None (every pass)."""
    if v in ("fill", "nofill"):
        return v
    if isinstance(v, (list, tuple)) and len(v) >= 2:
        try:
            a, b = int(_js_round(float(v[0]))), int(_js_round(float(v[1])))
        except (TypeError, ValueError):
            return None
        return [a, b] if (a, b) in SKIP_PLAYS else None
    return None


def skip_ab_on(ab, k, F=0):
    """Whether plays ab lets pass k play (slicetune.js abOn)."""
    is_fill = F > 0 and k % F == F - 1
    if ab == "fill":
        return is_fill
    if ab == "nofill":
        return not is_fill
    if isinstance(ab, list):
        return k % ab[1] == ab[0] - 1
    return True


def skip_fx_key(e):
    """An effect's row (slicetune.js fxKey): a glide up and a glide down apart."""
    return ("glideup" if (e.get("gd") or 0) > 0 else "glidedown") if e.get("fx") == "glide" else e.get("fx")


def skip_loop_ab_clean(v):
    """An effect's own passes (slicetune.js cleanLoopAb): loop a of every b, 1 <= a <= b <= 8, b >= 2; or a fill rule."""
    if v in ("fill", "nofill"):
        return v
    if isinstance(v, (list, tuple)) and len(v) >= 2:
        try:
            a, b = int(_js_round(float(v[0]))), int(_js_round(float(v[1])))
        except (TypeError, ValueError):
            return None
        return [a, b] if 2 <= b <= 8 and 1 <= a <= b else None
    return None


def skip_fx_clean(e):
    """One effect as saved (slicetune.js cleanFx)."""
    if not isinstance(e, dict) or e.get("fx") not in ("stutter", "reverse", "glide", "repeat", "pitch"):
        return None
    o, fw, ab = {"fx": e["fx"]}, _chance(e.get("fw")), skip_loop_ab_clean(e.get("ab"))
    if e["fx"] == "pitch":   # (the whole hit that many semitones away)
        try:
            g = int(_js_round(float(e.get("ps"))))
        except (TypeError, ValueError):
            g = 0
        o["ps"] = max(-12, min(12, g)) or 12
    if fw != 1:
        o["fw"] = fw
    if ab is not None:
        o["ab"] = ab   # (its own plays: it comes only on those passes)
    if e["fx"] == "stutter":
        try:
            k = float(e.get("fxn"))
        except (TypeError, ValueError):
            k = 0
        o["fxn"] = int(k) if k in (2, 3, 4) else 4
    if e["fx"] == "glide":
        try:
            g = int(_js_round(float(e.get("gd"))))
        except (TypeError, ValueError):
            g = 0
        o["gd"] = max(-12, min(12, g)) or -7
    return o


def skip_fx_of(f, kind):
    """A pass's effect of a kind on a step (one, or {"fx": "multi", "list"}), or None (slicetune.js fxOf)."""
    if not f:
        return None
    if f.get("fx") == "multi":
        return next((x for x in f["list"] if x.get("fx") == kind), None)
    return f if f.get("fx") == kind else None


def skip_fx_without(f, kind):
    if not f:
        return None
    if f.get("fx") != "multi":
        return None if f.get("fx") == kind else f
    rest = [x for x in f["list"] if x.get("fx") != kind]
    return {"fx": "multi", "list": rest} if len(rest) > 1 else (rest[0] if rest else None)


def skip_fx_with(f, g):
    if not f:
        return g
    if not g:
        return f
    return {"fx": "multi", "list": (f["list"] if f.get("fx") == "multi" else [f]) + (g["list"] if g.get("fx") == "multi" else [g])}


def skip_cond_merge(base, over):
    """A condition over another, field by field (studio.js vcCondMerge): over's chance, plays and effects win."""
    if not base:
        return over or None
    if not over:
        return base
    o = dict(base)
    for k in ("w", "ab", "sw", "sab"):
        if over.get(k) is not None:
            o[k] = over[k]
    if over.get("fx"):   # (an effect row of its own replaces the one under it; the others come through)
        b, v = skip_fx_list(base), skip_fx_list(over)
        rows = [next((x for x in v if skip_fx_key(x) == skip_fx_key(e)), e) for e in b] + [x for x in v if not any(skip_fx_key(e) == skip_fx_key(x) for e in b)]
        for k in ("fw", "fxn", "gd"):
            o.pop(k, None)
        o["fx"] = rows
    return skip_cond_clean(o)


def skip_conds_all(p, cyc):
    """A slicer's or chopper's conditions as its passes read them: the track's own (p["acond"], every hit) under each lit
    step's own; None when none."""
    own = skip_conds(p.get("cond"), cyc)
    ac = skip_cond_clean(p.get("acond"))
    if not ac:
        return own
    seq = list(p.get("seq") or []) + [-1] * cyc
    out = [skip_cond_merge(ac, own[s] if own else None) if isinstance(seq[s], int) and not isinstance(seq[s], bool) and seq[s] >= 0 else None for s in range(cyc)]
    return out if any(out) else None


def skip_conds(cond, cyc):
    """A slicer's conditions as saved (cyc steps), or None when no step has one (slicetune.js conds)."""
    if not isinstance(cond, list):
        return None
    out = [skip_cond_clean(cond[s] if s < len(cond) else None) for s in range(cyc)]
    return out if any(out) else None


def _int(v, lo, hi):
    try:
        x = int(_js_round(float(v)))
    except (TypeError, ValueError):
        x = 0
    return max(lo, min(hi, x))


def skip_track(p):
    """The track's Variations settings (slicetune.js trackOf): fill 0|2|4|8, vary -100..100, drift 0..50, seed."""
    try:
        fill = int(p.get("fill") or 0)
    except (TypeError, ValueError):
        fill = 0
    try:
        seed = max(1, int(_js_round(float(p.get("pseed") or 1))) or 1)
    except (TypeError, ValueError):
        seed = 1
    return {"fill": fill if fill in (2, 4, 8) else 0, "vary": _int(p.get("vary"), -100, 100),
            "drift": _int(p.get("drift"), 0, 50), "seed": seed}


def skip_step_pass(c, seed, k, key, fill=0):
    """One step's condition on pass k, knowing nothing of layers (slicetune.js stepPass; a drum rack's pads can use it):
    -> {plays, fx}. key: the step, or any whole number naming one (its draws are its own)."""
    if not c:
        return {"plays": True, "fx": None}
    F = fill or 0
    is_fill = F > 0 and k % F == F - 1
    ab = c.get("ab")
    if ab == "fill":
        plays = is_fill
    elif ab == "nofill":
        plays = not is_fill
    elif ab:
        plays = k % ab[1] == ab[0] - 1
    else:
        plays = True
    if plays and c.get("w") is not None and c["w"] < 1:
        plays = skip_draw(seed, k, key, SKIP_LN["chance"]) < c["w"]
    if plays and (c.get("sw") or 0) > 0 and skip_ab_on(c.get("sab"), k, F) and skip_draw(seed, k, key, SKIP_LN["swap"]) < c["sw"]:
        plays = False   # (Swap chop on its loops)
    if not plays:
        return {"plays": False, "fx": None}
    on = []   # (each effect drawn on its own lane: the first on fx, as one always was)
    for i, e in enumerate(skip_fx_list(c)):
        if skip_ab_on(e.get("ab"), k, F) and (e.get("fw") is None or skip_draw(seed, k, key, SKIP_LN["fxk"] + i if i else SKIP_LN["fx"]) < e["fw"]):
            on.append({"fx": "reverse"} if e["fx"] == "reverse" else {"fx": "glide", "d": e.get("gd") or -7} if e["fx"] == "glide"
                      else {"fx": "repeat"} if e["fx"] == "repeat" else {"fx": "pitch", "d": e.get("ps") or 12} if e["fx"] == "pitch"
                      else {"fx": "stutter", "n": e.get("fxn") or 4})
    return {"plays": True, "fx": {"fx": "multi", "list": on} if len(on) > 1 else (on[0] if on else None)}


def skip_alt_order(seed, k, s, L):
    """The order in which a step's other layers are tried where its own is silent or its chance misses, on pass k: the
    layers 0..L-1 sorted by their seeded draws (slicetune.js vary's prefs). The first that sounds there plays."""
    d = [skip_draw(seed, k, s, SKIP_LN["alt"] + x) for x in range(L)]
    return sorted(range(L), key=lambda x: (d[x], x))


def skip_vary(V, k):
    """Pass k of a slicer (slicetune.js vary): V {seq, cond, layers: [{order, em}], fill, vary, drift, seed} ->
    {seq, orders, fx}."""
    seq0 = list(V.get("seq") or [])
    layers = list(V.get("layers") or [])
    cyc, L, seed = len(seq0), len(layers), V.get("seed") or 1

    def chop_at(j, s):
        o = (layers[j] or {}).get("order")
        return o[s] if o else s

    def ok(j, s):
        l = layers[j] if 0 <= j < L else None
        if l is None:
            return False
        if l.get("em") is None:
            return True
        c = chop_at(j, s)
        return c >= 0 and not l["em"][c]

    def prefs(s, first=None):
        q = skip_alt_order(seed, k, s, L)
        return ([first] + q) if first is not None and first >= 0 else q

    def alt(j, s, pr):
        for q in pr:
            if q >= 0 and q != j and ok(q, s):
                return q
        return -1

    out = [j if isinstance(j, int) and not isinstance(j, bool) and 0 <= j < L else -1 for j in seq0]
    if V.get("drift", 0) > 0 and cyc:
        lit, rests, weak = [], [], [0.0] * cyc
        s = 0
        while s < cyc:
            e = s + 1
            while e < cyc and out[e] == out[s]:
                e += 1
            for i in range(s, e):
                r = skip_draw(seed, 0, i, SKIP_LN["rank"])
                weak[i] = (i - s + 1) / (e - s) + 0.3 * r if out[s] >= 0 else r
            s = e
        for s in range(cyc):
            if out[s] >= 0 and ok(out[s], s):
                lit.append(s)
            elif out[s] < 0:
                rests.append(s)
        h, u = len(lit), skip_draw(seed, k, 0, SKIP_LN["drift"])
        target = max(0, min(cyc, int(_js_round(h + (2 * u - 1) * V["drift"] / 100 * cyc))))
        if target < h:
            lit.sort(key=lambda a: (-weak[a], a))
            for i in range(h - target):
                out[lit[i]] = -1
        elif target > h:
            rests.sort(key=lambda a: (weak[a], a))
            room = target - h
            for s in rests:
                if room <= 0:
                    break
                q = alt(-1, s, prefs(s, out[s - 1] if s else out[cyc - 1]))
                if q >= 0:
                    out[s] = q
                    room -= 1
    fx, F = [None] * cyc, V.get("fill") or 0
    cond = V.get("cond")
    for s in range(cyc):
        j, c = out[s], cond[s] if cond else None
        if j < 0 or not c or seq0[s] != j:
            continue
        d = skip_step_pass(c, seed, k, s, F)
        if not d["plays"]:
            q = alt(j, s, prefs(s))
            if q >= 0:
                out[s] = q
            continue
        fx[s] = d["fx"]
    orders, v = [], V.get("vary") or 0
    for j, l in enumerate(layers):
        if not v or l is None:
            orders.append(None)
            continue
        em = l.get("em")
        snd = [c for c in range(cyc) if em is None or not em[c]]
        if not snd:
            orders.append(None)
            continue
        pr = (v / 100) * (v / 100)
        o = list(l["order"]) if l.get("order") else list(range(cyc))
        was = list(o)
        if v < 0:
            for s in range(cyc):
                if out[s] != j:
                    continue
                m = k
                while m >= 1 and m > k - SKIP_SCAN:
                    if skip_draw(seed, m, s, SKIP_LN["vary"] + j) < pr:
                        o[s] = snd[int(np.floor(skip_draw(seed, m, s, SKIP_LN["pick"] + j) * len(snd)))]
                        break
                    m -= 1
        else:
            d = [skip_draw(seed, k, c, SKIP_LN["perm"] + j) for c in snd]
            perm = [snd[i] for i in sorted(range(len(snd)), key=lambda i: (d[i], i))]
            i = 0
            for s in range(cyc):
                if out[s] == j and (pr >= 1 or skip_draw(seed, k, s, SKIP_LN["vary"] + j) < pr):
                    o[s] = perm[i % len(perm)]
                    i += 1
        orders.append(o if o != was else None)
    return {"seq": out, "orders": orders, "fx": fx}


def rack_pass(R, k):
    """Pass k of a drum rack (slicetune.js rackPass): R {cyc, pads: [{steps, cond, ok}], fill, vary, drift, seed} ->
    hits a step: [{j, from, fx}]. Vary and drift are skip_vary's own, the rack seen as one layer whose chops are pads."""
    cyc, pads, seed = R["cyc"], list(R.get("pads") or []), R.get("seed") or 1
    n = len(pads)
    placed = [[] for _ in range(cyc)]
    for j, x in enumerate(pads):
        if x and x.get("ok"):
            for s in x.get("steps") or []:
                if 0 <= s < cyc and j not in placed[s]:
                    placed[s].append(j)
    for a in placed:
        a.sort()
    hits = [[{"j": j, "from": j, "fx": None} for j in a] for a in placed]
    if (R.get("vary") or R.get("drift")) and n and n <= cyc:
        lead = [a[0] if a else -1 for a in placed]
        first = next((s for s in range(cyc) if lead[s] >= 0), -1)
        if first >= 0:
            for i in range(1, cyc + 1):
                s = (first + i) % cyc
                if lead[s] < 0:
                    lead[s] = lead[(s - 1) % cyc]
        order = [0 if j < 0 else j for j in lead]
        em = [not (c < n and pads[c] and pads[c].get("ok")) for c in range(cyc)]
        r = skip_vary({"seq": [0 if a else -1 for a in placed], "cond": None, "layers": [{"order": order, "em": em}],
                       "fill": 0, "vary": R.get("vary") or 0, "drift": R.get("drift") or 0, "seed": seed}, k)
        o = r["orders"][0] or order
        out = []
        for s, h in enumerate(hits):
            if r["seq"][s] < 0:
                out.append([])
            elif not h:
                out.append([{"j": o[s], "from": -1, "fx": None}])
            elif o[s] == h[0]["j"] or any(x["j"] == o[s] for x in h):
                out.append(h)
            else:
                out.append([{"j": o[s], "from": h[0]["from"], "fx": None}] + h[1:])
        hits = out
    res = []
    for s, h in enumerate(hits):
        keep = []
        for x in h:
            c = (pads[x["from"]].get("cond") or [None] * cyc)[s] if x["from"] >= 0 else None
            if c:
                d = skip_step_pass(c, seed, k, x["from"] * 1024 + s, R.get("fill") or 0)
                x["fx"] = skip_fx_of(d["fx"], "stutter")
                if not d["plays"]:
                    continue
            keep.append(x)
        res.append(keep)
    return res


def _fx_sig1(f):
    return "r" if f["fx"] == "reverse" else f"g{f['d']}" if f["fx"] == "glide" else "a" if f["fx"] == "again" else "p" if f["fx"] == "repeat" \
        else f"q{f['d']}" if f["fx"] == "pitch" else f"s{f['n']}"


def skip_fx_sig(fx):
    return ",".join(("+".join(_fx_sig1(x) for x in f["list"]) if f.get("fx") == "multi" else _fx_sig1(f)) if f else ""
                    for f in fx) if fx and any(fx) else ""


def skip_repeats(r, V=None, held=False):
    """The repeat effect laid out on a pass (slicetune.js repeats): a hit whose step drew "repeat" plays again, once, on
    the step right after its run, only where that step rests this pass: the same layer and chop, {"fx": "again"} (a
    new hit); the hit itself plain."""
    fx0, cyc = r.get("fx") or [], len(r["seq"])
    if not any(skip_fx_of(f, "repeat") for f in fx0):
        return r
    seq, fx = list(r["seq"]), list(fx0)
    orders = list(r["orders"]) if r.get("orders") is not None else None
    own = set()
    for s in range(cyc):
        if not skip_fx_of(fx0[s], "repeat"):
            continue
        fx[s] = skip_fx_without(fx0[s], "repeat")   # (its other effects stay, and go with the repeat)
        j = r["seq"][s]
        if not (isinstance(j, int) and j >= 0):
            continue
        e = s
        while held and e + 1 < cyc and r["seq"][e + 1] == j and not fx0[e + 1]:
            e += 1
        t = e + 1
        if t >= cyc or r["seq"][t] >= 0 or seq[t] >= 0:
            continue
        seq[t], fx[t] = j, skip_fx_with({"fx": "again"}, skip_fx_without(fx0[s], "repeat"))
        if orders is not None and V and V.get("layers") and j < len(V["layers"]) and V["layers"][j] is not None:
            if j not in own:
                orders[j] = list(orders[j] or V["layers"][j].get("order") or range(cyc))
                own.add(j)
            orders[j][t] = orders[j][s]
    return dict(r, seq=seq, fx=fx, **({"orders": orders} if orders is not None else {}))


def skip_cut(y, order, xin, fx=None):
    """A layer's loop cut in an order with a pass's effects (slicetune.js cut): y (C, N) one cycle -> the same shape."""
    N = y.shape[1]
    cyc = len(order or fx)
    X, XI, XS = max(2, int(_js_round(0.004 * C.SR))), max(2, int(_js_round(xin * C.SR))), max(2, int(_js_round(0.002 * C.SR)))
    runs = []
    for s in range(cyc):
        c = order[s] if order else s
        if not c >= 0:
            continue
        f = fx[s] if fx else None
        l = runs[-1] if runs else None
        if not f and l and not l[3] and l[0] + l[1] == s and (l[2] + l[1]) % cyc == c:
            l[1] += 1
        else:
            runs.append([s, 1, c, f])
    if len(runs) > 1:
        f, l = runs[0], runs[-1]
        if not f[3] and not l[3] and f[0] == 0 and l[0] + l[1] == cyc and (l[2] + l[1]) % cyc == f[2]:
            runs.pop(0)
            l[1] += f[1]
    out = np.zeros_like(y, dtype=np.float32)
    for s0, L, c0, f in runs:
        a, b = int(_js_round(s0 * N / cyc)), int(_js_round((s0 + L) * N / cyc))
        n, src = b - a, int(_js_round(c0 * N / cyc))
        i = np.arange(n)
        w = np.ones(n, np.float64)
        if L < cyc:
            w = np.where(i < XI, w * (i + 0.5) / XI, w)
            w = np.where(i >= n - X, w * (n - i - 0.5) / X, w)
        at = i
        st, rv = skip_fx_of(f, "stutter"), bool(skip_fx_of(f, "reverse"))   # (reversed, then stuttered)
        if st:
            m = st.get("n") or 4
            seg = max(1, n // m)
            r = np.minimum(m - 1, i // seg)
            ii = i - r * seg
            end = np.where(r < m - 1, seg, n - r * seg)
            w = w * 0.8 ** r
            w = np.where((r > 0) & (ii < XS), w * (ii + 0.5) / XS, w)
            w = np.where(ii >= end - XS, w * (end - ii - 0.5) / XS, w)
            at = ii
        if rv:
            at = n - 1 - at
        out[:, (a + i) % N] += (y[:, (src + at) % N] * w).astype(np.float32)
    return out


def skip_passes(cond, track, cyc, pitch=None):
    """How many passes the strip and the Live set render as one loop (slicetune.js passes)."""
    from math import gcd

    def lcm(a, b):
        return a // gcd(a, b) * b
    # (the A:B periods counted as mix/slicer_live.py passes() counts them: b of each [a, b], a from 1; slicer_live sits
    # outside the layered MODULES, so it is not imported here)
    P, rnd = 1, bool(track and (track.get("vary") or track.get("drift")))
    if track and track.get("fill"):
        P = lcm(P, track["fill"])
    for c in cond or ():
        if not c:
            continue
        if isinstance(c.get("ab"), list):
            P = lcm(P, c["ab"][1])
        if (c.get("w") is not None and c["w"] < 1) or c.get("fx") or c.get("sw"):
            rnd = True
        if isinstance(c.get("sab"), list):
            P = lcm(P, c["sab"][1])
        elif c.get("sab") and track and track.get("fill"):
            P = lcm(P, track["fill"])
        for e in skip_fx_list(c):   # (an effect's own plays)
            if isinstance(e.get("ab"), list):
                P = lcm(P, e["ab"][1])
            elif e.get("ab") and track and track.get("fill"):
                P = lcm(P, track["fill"])
    for st in pitch or ():
        if st and ((st.get("w") is not None and st["w"] < 1) or st.get("alts")):
            rnd = True
    if rnd:
        P = lcm(P, 2)
    P = min(8, P)
    ps = len(pitch) if isinstance(pitch, list) else 0
    return lcm(P, lcm(ps, cyc) // cyc) if ps and ps != cyc and cyc else P


def _feel_amt(F, k, lo, hi, d):
    try:
        v = float(F.get(k))
    except (TypeError, ValueError):
        return d
    return max(lo, min(hi, v)) if v == v else d


def skip_feel_on(F, cyc):
    """Whether a slicer has the feel (static/slicetune.js feelOn): an accent or not a step of the cycle."""
    F = F or {}
    return isinstance(F.get("acc"), (list, tuple)) and len(F["acc"]) == cyc


def skip_feel_runs(seq, F):
    """A Step Slicer's feel on a pass's line (static/slicetune.js feelRuns): its runs of one layer within the cycle, each
    as long as it is (its note's length) at its first step's accent. -> [[first step, steps, layer, velocity]]; [] without
    the feel."""
    cyc, out = len(seq), []
    F = F or {}
    if not skip_feel_on(F, cyc):
        return out
    A, a = F["acc"], _feel_amt(F, "accAmt", 0, 100, 50) / 100
    for s, j in enumerate(seq):
        if isinstance(j, bool) or not isinstance(j, int) or j < 0:
            continue
        if out and out[-1][2] == j and out[-1][0] + out[-1][1] == s:
            out[-1][1] += 1
            continue
        out.append([s, 1, j, ((100 + 27 * a) if A[s] else (100 - 60 * a)) / 100])
    return out
