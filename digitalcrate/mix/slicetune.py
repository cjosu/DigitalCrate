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


def pitch_resolve(steps, seed, cyc, n, anchor):
    """Pass n's targets (slicetune.js resolve): {tgt: a MIDI note a step or None, glide, prev: where the step before
    the first aimed when the first glides}; None when no step has a target this pass or there is no anchor."""
    steps = pitch_clean(steps, cyc)
    if not steps or anchor is None:
        return None
    out = _resolve_one(steps, seed, cyc, n, anchor)
    if all(t is None for t in out["tgt"]):
        return None
    if out["tgt"][0] is None or not out["glide"][0] > 0:
        out["prev"] = None
        return out
    last = _resolve_one(steps, seed, cyc, n - 1, anchor)["tgt"][cyc - 1]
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


def contour_prep(hz):
    """Hz a frame -> MIDI a frame (NaN unvoiced), short gaps bridged, a median of three (slicetune.js prep)."""
    a = _midi(hz)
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


def contour_reorder(m, hop, sr, N, order):
    """The contour of a layer re-cut in an order, frame for frame (slicetune.js reorder)."""
    if not order:
        return m
    cyc, hs = len(order), hop * sr
    n = int(np.ceil(N / hs)) + 1
    out = np.full(n, np.nan)
    for i in range(n):
        x = min(N - 1, i * hs)
        s = min(cyc - 1, int(np.floor(x * cyc / N)))
        c = order[s]
        if c >= 0:
            out[i] = contour_at(m, [(_js_round(c * N / cyc) + x - _js_round(s * N / cyc)) / hs])[0]
    return out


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
        c = np.clip(w * (tg - np.where(ok, d, 0)), -TUNE_MAXC, TUNE_MAXC)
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


def skip_tuned(y, q, frm, steps, bpm, key, xin, pitch, seed=1, mode="keep", groove=None, n=0):
    """One of a slicer's loops as the mixer plays its pass n when the slicer has a melody: y (2, N), its render; q: the
    loop {track, bar0, n, k, semis, order}; xin: its chops' fade in (loops.skip_xin); pitch, seed, mode: the slicer's
    melody (p.pitch), its seed (p.pseed) and formants ('keep' or 'move', p.formant). Its chops cut in (skip_reorder),
    then sung to the melody in its own register (tune_bake). None when it has nothing to tune (not vocals, no melody, no
    key, nothing voiced): the caller plays it as before."""
    if frm != "vocals" or not pitch:
        return None
    root = key_root(key)
    if root is None:
        return None
    pitch = pitch_clean(pitch, steps)
    if not pitch:
        return None
    try:
        hop, hz = layer_contour(q["track"], "vocals", q["bar0"], q.get("n") or 1, bpm, q.get("semis") or 0,
                                q.get("k") or 1, groove=groove)
    except (FileNotFoundError, KeyError, OSError, ValueError):
        return None
    res = pitch_resolve(pitch, seed, steps, n, pitch_anchor(hz, root))
    if not res:
        return None
    order = q.get("order")
    z = skip_reorder(y, order, xin) if order else y
    mr = contour_reorder(contour_prep(hz), hop, C.SR, y.shape[1], order)
    return tune_bake(z, C.SR, mr, hop, res, "move" if mode == "move" else "keep")
