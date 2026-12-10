"""One-shot loops, drum racks and step slicers rendered to audio: shot_source, oneshot_warp, oneshot_loop, rack_*, skip_*."""
import hashlib
import json
from pathlib import Path

import numpy as np

from .. import config as C
from . import core
from .core import _cache_output
from .render import clean_pr, clean_tenv, half_bar, parse_cut, parse_tune, _pr_at, render, transients_loop
from .slicetune import SLICE_TUNE_V, pitch_clean, rack_pass, skip_conds, skip_cut, skip_feel_on, skip_feel_runs, skip_passes, skip_repeats, skip_track, skip_tuned, skip_vary


def _loop_points(path):
    """A sample's (dur, loop_start, loop_end, loop_xf) from the library, or None."""
    try:
        con = core.connect()
        try:
            r = con.execute("SELECT dur, loop_start, loop_end, loop_xf FROM samples WHERE path=?", (path,)).fetchone()
        finally:
            con.close()
        return (r["dur"], r["loop_start"], r["loop_end"], r["loop_xf"]) if r else None
    except Exception:
        return None


def _sustain(y, frames, lp):
    """A hit held for `frames`: the piece, going round its loop until then. lp: (start, end, crossfade) in frames of y
    (held_loop), the crossfade baked in as the page bakes it, so the first time through has it too; and, as the page
    loops it, the piece jumps back at the loop's end even when the hold is shorter than the piece. Without a loop (a
    piece too short to loop): the piece, then silence."""
    from ..loopfind import bake_at
    if not lp:
        return y[:, :frames] if y.shape[1] >= frames else np.pad(y, ((0, 0), (0, frames - y.shape[1])))
    a, b, F = lp
    yb = bake_at(y, a, b, F)
    out = [yb[:, :b]] + [yb[:, a:b]] * max(0, -(-(frames - b) // (b - a)))
    return np.concatenate(out, axis=1)[:, :frames]


def held_loop(y, sample, full=None, i0=0, k=1.0):
    """Where a held hit of the piece y goes round: (start, end, crossfade) in frames of y. The library's seamless loop
    when it lies inside the piece (full: the frames of the whole sample, shifted to the key, before the trim at i0;
    k: how much your pitch offset stretched the piece; None for a warped or reversed piece: their own loop is made),
    else one made from the piece (loopfind.seam_loop), as the page chooses (studio.js holdLoop). None: too short."""
    from ..loopfind import seam_loop
    pts = _loop_points(sample) if full else None
    if pts and pts[0] and pts[1] is not None and pts[2] is not None:
        s = full / (float(pts[0]) * C.SR)  # (the sample was re-pitched to the key: its loop points move with it)
        a, b = (pts[1] * C.SR * s - i0) * k, (min(full, pts[2] * C.SR * s) - i0) * k
        if a >= 0 and b <= y.shape[1] and b - a >= 0.05 * C.SR:
            return int(round(a)), int(round(b)), int(round(float(pts[3] or 0) * C.SR * s * k))
    lp = seam_loop(y, C.SR)
    return (int(round(lp["start"] * C.SR)), int(round(lp["end"] * C.SR)), int(round(lp["xf"] * C.SR))) if lp else None


def shot_source(sample, key, bpm):
    """The audio a one-shot slot plays: a library sample shifted to the key, or, for a stem part turned into a one-shot
    ("stem:<track>:<stem>:<bar0>:<n>:<k>:<semis>:<cond>:<legacy>[:<pieces>[:<tune>]]"), that part rendered at the tempo
    (its shift and its Tune, tune_key, the ones it had when it was turned). -> path"""
    if str(sample).startswith("stem:"):
        _, track, stem, bar0, n, k, semis, cond, legacy, *more = str(sample).split(":")
        pieces, _, xf = (more[0] if more else "").partition("~")
        cut = parse_cut(pieces)
        return render(int(track), stem, half_bar(bar0), int(n), float(bpm), float(semis), float(k), legacy=legacy == "1",
                      cond=int(cond or 0), cut=cut, xf=int(xf or 0), tune=parse_tune(more[1]) if len(more) > 1 else None)
    from ..conform import render as conform
    return conform(sample, key=key or None)[0]


def oneshot_warp(path, key, trim, beats, bpm, semis=0):
    """A one-shot's piece (trim: [from, to] as fractions of the sample shifted to the key) stretched to exactly
    `beats` at bpm, its pitch kept (plus `semis`, your own offset, also without changing the length). -> cached WAV.
    Stretches beyond 2.5x or under 0.4x smear: refused."""
    import soundfile as sf
    from ..stretch import signalsmith
    src = shot_source(path, key, bpm)
    semis = round(float(semis), 2) or 0.0
    t = trim if trim and trim[1] - trim[0] > 0.005 else [0, 1]
    h = hashlib.sha1(f"{path}|{src.stat().st_mtime}|{key}|{t[0]:.5f}|{t[1]:.5f}|{beats}|{float(bpm):.2f}|{semis}".encode()).hexdigest()[:16]
    out = core.CACHE / f"os-{h}.wav"
    if out.exists():
        return out
    core.CACHE.mkdir(parents=True, exist_ok=True)
    y, sr = sf.read(str(src), dtype="float32", always_2d=True)
    y = y.T
    if y.shape[0] == 1:
        y = np.repeat(y, 2, 0)
    y = np.ascontiguousarray(y[:, int(t[0] * y.shape[1]):int(t[1] * y.shape[1])])
    N = int(round(float(beats) * 60.0 / float(bpm) * sr))
    ratio = N / max(1, y.shape[1])
    if not 0.4 <= ratio <= 2.5:
        raise ValueError(f"that would stretch it {ratio:.1f}x: trim it closer to the length, or choose another length")
    y = signalsmith(y, float(semis or 0), ratio)
    y = y[:, :N] if y.shape[1] >= N else np.pad(y, ((0, 0), (0, N - y.shape[1])))
    with _cache_output(out) as tmp:
        sf.write(str(tmp), y.T, sr, subtype="PCM_24")
    return out


def bounce_render(path, bpm, key=None, semis=0.0):
    """A bounced loop (a library sample the Step Slicer's Bounce to a layer made: kind loop, its bars and key in the
    library) conformed to the mixer like any stem loop: its bars (4 beats each) exactly at bpm, shifted to the mixer's
    key by the library's own plan (conform.plan: not a percussion bounce, which has no key) plus semis (your own offset).
    Its level is the bounce's. A file that is gone, or a sample with no bars: ValueError. -> cached WAV"""
    import soundfile as sf
    from ..conform import lookup, plan
    from ..stretch import signalsmith
    rel = str(path).lstrip("/")
    src = C.LIB_ROOT / rel
    row, shift = lookup(rel)
    if row is None or not src.is_file() or C.LIB_ROOT.resolve() not in src.resolve().parents:
        raise ValueError("that bounce is not in the library any more")
    bars = row.get("bars")
    if not bars:
        raise ValueError("that sample is not a bounced loop (it has no bars)")
    shift_to_key = plan(row, shift, key or None)[0]
    semis = round(float(semis or 0) + shift_to_key, 2) or 0.0
    h = hashlib.sha1(f"{rel}|{src.stat().st_mtime}|{bars}|{float(bpm):.3f}|{semis}".encode()).hexdigest()[:16]
    out = core.CACHE / f"bn-{h}.wav"
    if out.exists():
        return out
    core.CACHE.mkdir(parents=True, exist_ok=True)
    y, sr = sf.read(str(src), dtype="float32", always_2d=True)
    y = np.ascontiguousarray(y.T)
    if y.shape[0] == 1:
        y = np.repeat(y, 2, 0)
    y = y[:2]
    N = int(round(float(bars) * 4 * 60.0 / float(bpm) * sr))
    if semis or abs(N / max(1, y.shape[1]) - 1) > 1e-4:
        y = signalsmith(y, float(semis), N / max(1, y.shape[1]))
    y = y[:, :N] if y.shape[1] >= N else np.pad(y, ((0, 0), (0, N - y.shape[1])))
    with _cache_output(out) as tmp:
        sf.write(str(tmp), y.T, sr, subtype="PCM_24")
    return out


def _rk_rand(seed, ps, j, s, salt):
    """A number in [0, 1) fixed by the rack's seed, the pass, the pad and the step (rkRand in studio.js): humanize
    that sounds the same every time round and in the export."""
    from ..drumexport import _hash
    return _hash((int(seed) * 7919 + ps * 100003 + j * 1009 + s * 31 + salt * 7) & 0xFFFFFFFF) / 4294967296.0


def _rk_steps(x, cyc):
    return sorted({int(v) for v in x.get("steps") or [] if 0 <= int(v) < cyc})


def rack_passes(p):
    """How many times round the pattern goes before every pad's takes line up again (rkPasses in studio.js): 1
    without takes; a shuffled pad four times; at most 6."""
    from math import gcd
    cyc, P = 16 * max(1, int(p.get("n") or 1)), 1
    for x in p.get("pads") or ():
        nt, act = 1 + len(x.get("takes") or []), len(_rk_steps(x, cyc))
        if nt < 2 or not act:
            continue
        m = nt // gcd(act, nt)
        P = P * m // gcd(P, m)
        if x.get("order") == "shuffle":
            P = P * 4 // gcd(P, 4)
    P = min(P, 6)
    R = _rack_var(p)
    if R:   # (Variations: their passes too, slicetune.skip_passes; at most 24 with the takes')
        vp = skip_passes([c for x in R["pads"] for c in (x["cond"] or [])], R, cyc)
        P = min(24, P * vp // gcd(P, vp))
    return P


def _rack_var(p):
    """A rack's Variations as slicetune.rack_pass takes them (rkVar in studio.js): None when it has none (no pad step
    with a condition, no vary or drift), so a rack without them plays and hashes as before. A step's condition is its
    pad's (x["cond"][step])."""
    cyc = 16 * max(1, int(p.get("n") or 1))
    pads = [{"steps": [int(q) for q in (x or {}).get("steps") or []], "cond": skip_conds((x or {}).get("cond"), cyc),
             "ok": bool((x or {}).get("sample")) and not (x or {}).get("mute")} for x in p.get("pads") or ()]
    t = skip_track(p)
    if not (t["vary"] or t["drift"] or any(x["cond"] for x in pads)):
        return None
    return dict(t, cyc=cyc, pads=pads)


_RV = {}


def _rack_var_hits(R, k):
    """rack_pass(R, k), kept for the next calls of the same rack and pass (rack_hits asks a step at a time)."""
    key = (json.dumps(R, sort_keys=True), k)
    if key not in _RV:
        if len(_RV) > 256:
            _RV.clear()
        _RV[key] = rack_pass(R, k)
    return _RV[key]


def rack_hits(p, k, step, straight=False, groove=None):
    """The hits of a rack slot on its k-th 16th from the start (rkPlan in studio.js, which plays them):
    [(pad index, seconds from the step, strength, take (0: the pad's own sample), grace)]. Swing delays every other
    16th by a share of a step; humanize moves a hit up to 12 ms and its strength up to 15% (seeded: the same every
    time); a flam adds a soft grace hit 20 ms before; takes go round hit by hit (drumexport.take_idx).
    straight: the hits on the grid, without swing and humanize's timing (humanize's strengths and the flams kept): the
    timing a Live groove then adds (rack_groove).
    groove: the mixer's groove (16 shares of a 16th, mix/groove.py): each hit that much of a step later on its slot,
    swing and humanize on top; left to the Live groove when straight."""
    from ..drumexport import take_idx
    n, every = max(1, int(p.get("n") or 1)), max(1, int(p.get("every") or 1))
    cyc = 16 * n
    c, s = divmod(int(k), cyc)
    if c % every:
        return []
    ps = (c // every) % rack_passes(p)
    swing, human, seed = float(p.get("swing") or 0), float(p.get("human") or 0), int(p.get("seed") or 1)
    out = []
    pads, R = p.get("pads") or [], _rack_var(p)
    # with Variations, what this pass plays at s (slicetune.rack_pass): the pad, the pad placed there (-1: a drift's
    # fill), a stutter; a pad that is not the one placed plays its own sample at the placed hit's strength
    plan = [(h["j"], h["from"], h["fx"]) for h in _rack_var_hits(R, c // every)[s]] if R else [(j, j, None) for j in range(len(pads))]
    for j, src, fx in plan:
        x = pads[j]
        if x.get("mute"):
            continue
        steps = _rk_steps(x, cyc)
        if R is None and s not in steps:
            continue
        vel = {int(a): float(b) for a, b in ((pads[src] if src >= 0 else x).get("vel") or {}).items()}
        v = vel.get(s, 1.0)
        nt, w = 1 + len(x.get("takes") or []), 0
        if nt > 1 and s in steps:
            pins = [0] * cyc
            for a, b in (x.get("pins") or {}).items():
                if 0 <= int(a) < cyc:
                    pins[int(a)] = int(b)
            w = take_idx(dict(pins=pins, order=x.get("order"), seed=x.get("seed")), ps * len(steps) + steps.index(s), s, nt)
        dt = swing * step if s % 2 and not straight else 0.0
        if groove and not straight:
            dt += float(groove[s % 16]) * step
        if human:
            if not straight:
                dt += (2 * _rk_rand(seed, ps, j, s, 1) - 1) * 0.012 * human
            v = max(0.05, min(1.0, v * (1 + (2 * _rk_rand(seed, ps, j, s, 2) - 1) * 0.15 * human)))
        if src == j and s in {int(q) for q in x.get("flam") or []}:
            out.append((j, dt - 0.02, v * 0.45, w, True))
        out.append((j, dt, v, w, False))
        if fx:   # (a stutter: its repeats through the step, each 0.8 of the one before)
            for r in range(1, fx["n"]):
                out.append((j, dt + r * step / fx["n"], v * 0.8 ** r, w, False))
    return out


def hit_start(y, sr):
    """Where a drum hit really starts (padAttack in studio.js): the first sample above a quarter of the peak, backed
    up to where it rises from quiet (at most 20 ms), less a millisecond. -> seconds"""
    d = np.abs(y[0, :min(y.shape[1], sr * 3)])
    if not d.size or d.max() <= 0:
        return 0.0
    pk = float(d.max())
    a = int(np.argmax(d >= 0.25 * pk))
    b, lim = a, max(0, a - int(0.02 * sr))
    while b > lim and d[b] > 0.03 * pk:
        b -= 1
    return max(0.0, b / sr - 0.001)


def _rk_voice(x, y, take, v):
    """One hit of a pad as the page plays it (rkHit): from its start (a take from its own hit) for its length,
    tape-tuned, its decay or a 4 ms fade at a set end, at its level and the hit's strength."""
    dur = y.shape[1] / C.SR
    rate = 2 ** (float(x.get("tune") or 0) / 12)
    a = hit_start(y, C.SR) if take else min(float(x.get("start") or 0), dur)
    end = x.get("end")
    span = float(end) - float(x.get("start") or 0) if end else dur - a
    seg = y[:, int(round(a * C.SR)):int(round((a + max(0.0, min(span, dur - a))) * C.SR))]
    if rate != 1 and seg.shape[1] > 1:
        L = max(1, int(seg.shape[1] / rate))
        at = np.arange(L) * rate
        seg = np.stack([np.interp(at, np.arange(seg.shape[1]), ch) for ch in seg]).astype(np.float32)
    seg = seg * (v * 10 ** (float(x.get("db") or 0) / 20))
    t = np.arange(seg.shape[1]) / C.SR
    decay = float(x.get("decay") or 0)
    if decay:
        seg = seg[:, :int(decay * 1.5 * C.SR)] * np.where(t < 0.005, 1.0, np.exp(-(t - 0.005) / (decay / 4.6)))[None, :int(decay * 1.5 * C.SR)]
    elif end and seg.shape[1]:
        f = max(1, int(0.004 * C.SR))
        seg[:, -f:] *= np.linspace(1, 0, min(f, seg.shape[1]))[None]
    return seg.astype(np.float32)


def rack_loop(p, bpm, out, root=None, groove=None):
    """A drum rack slot's pattern as a loop, played as the page plays it (rack_hits): each pad's sample as it is
    (drums are never shifted to the key), trimmed, tuned and decayed as set, its takes in turn, at its level and each
    hit's own strength, swing, humanize and flams included, choke groups cutting each other off. The file is exactly
    as long as the pattern takes to come round (cycle x every x rack_passes). Muted pads are left out; a hit rings on
    past the end into the start. groove: the mixer's groove (rack_hits). -> beats"""
    import soundfile as sf
    n, every, P = max(1, int(p.get("n") or 1)), max(1, int(p.get("every") or 1)), rack_passes(p)
    beats = n * every * 4 * P
    N = int(round(beats * 60.0 / float(bpm) * C.SR))
    loop = np.zeros((2, N), np.float32)
    step = 60.0 / float(bpm) / 4
    base = Path(root or C.LIB_ROOT)
    root = base.resolve()
    sounds = {}

    def sound(path):
        if path in sounds:
            return sounds[path]
        f = (base / str(path)).resolve()
        y = None
        if path and root in f.parents and f.exists():
            y, sr = sf.read(str(f), dtype="float32", always_2d=True)
            y = y.T
            if y.shape[0] == 1:
                y = np.repeat(y, 2, 0)
            if sr != C.SR:
                from scipy.signal import resample_poly
                y = resample_poly(y, C.SR, sr, axis=1).astype(np.float32)
            y = np.ascontiguousarray(y[:2])
        sounds[path] = y
        return y

    pads = p.get("pads") or []
    events = []
    for k in range(16 * n * every * P):
        for j, dt, v, w, grace in rack_hits(p, k, step, groove=groove):
            x = pads[j]
            takes = x.get("takes") or []
            y = sound(takes[w - 1] if w and w - 1 < len(takes) else x.get("sample"))
            if y is not None:
                events.append([k * step + dt, len(events), j, _rk_voice(x, y, bool(w), v), grace])
    events.sort(key=lambda e: (e[0], e[1]))
    groups = {}
    for e in events:  # choke groups: a hit cuts off the one before it in its group (grace hits stay out of it)
        g = int(pads[e[2]].get("choke") or 0)
        if g and not e[4]:
            groups.setdefault(g, []).append(e)
    for G in groups.values():
        for a_, b_ in zip(G, G[1:] + G[:1]):
            cut = b_[0] - a_[0] + (N / C.SR if b_ is G[0] else 0)
            if cut <= 0 and b_ is not G[0]:
                cut = 0.0
            c0 = int(round(cut * C.SR))
            y = a_[3]
            if c0 < y.shape[1]:
                tt = np.arange(y.shape[1] - c0) / C.SR
                y[:, c0:] *= np.where(tt < 0.06, np.exp(-tt / 0.004), 0.0)[None]
    for t, _, _, y, _ in events:
        a = int(round(t * C.SR)) % N
        while y.shape[1]:  # it rings past the end: into the start of the next time round
            seg = y[:, :N - a]
            loop[:, a:a + seg.shape[1]] += seg
            y, a = y[:, seg.shape[1]:], 0
    sf.write(str(out), np.clip(loop, -1, 1).T, C.SR, subtype="PCM_24")
    return beats


RACK_KEYS = ("n", "every", "swing", "human", "seed", "pads")
RACK_VARS = ("fill", "vary", "drift", "pseed")   # (the Variations: in a render's key only when set, so a rack without them hashes as before)


def _groove_arg(groove):
    """A groove for a loop's cache key and its hits: None when there is none or it moves nothing (the key as before)."""
    from .groove import clean_groove
    g = clean_groove(groove)
    return g if g and any(g) else None


def rack_render(p, bpm, groove=None):
    """A rack slot's pattern as one loop at bpm (rack_loop), cached by what it plays: the play strip plays it, as it
    plays the other parts' rendered loops. groove: the mixer's groove (rack_hits). -> the WAV"""
    groove = _groove_arg(groove)
    q = {k: p.get(k) for k in RACK_KEYS}
    q.update({k: p[k] for k in RACK_VARS if p.get(k)})
    files = sorted({str(x.get("sample")) for x in q.get("pads") or ()} | {str(t) for x in q.get("pads") or () for t in x.get("takes") or ()})
    when = [(_rack_file(f).stat().st_mtime if _rack_file(f) else 0) for f in files]
    h = hashlib.sha1(json.dumps([q, float(bpm), files, when] + ([groove] if groove else []), sort_keys=True,
                                default=str).encode()).hexdigest()[:16]
    out = core.CACHE / f"rk-{h}.wav"
    if out.exists():
        return out
    core.CACHE.mkdir(parents=True, exist_ok=True)
    with _cache_output(out) as tmp:
        rack_loop(q, bpm, tmp, groove=groove)
    return out


SKIP_KEYS = ("from", "loops", "seq", "res", "n")
SKIP_GATE, SKIP_TARGET, SKIP_MAX_GAIN, SKIP_PEAK = 10 ** (-50 / 20), 0.07, 6.0, 0.95


def skip_gain(y):
    """The gain that levels one of a skipper's loops with the others: the loudness of what sounds (samples above
    -50 dBFS, so a sparse loop is not boosted for its gaps, as the sketchpad levels its lanes) brought to 0.07 RMS,
    at most x6, the peaks held under 0.95. The page's skLoopGain is the same, so the mixer and this render agree."""
    a = np.abs(y)
    m = a > SKIP_GATE
    rms = float(np.sqrt(np.mean(y[m].astype(np.float64) ** 2))) if m.any() else 0.05
    return float(min(SKIP_MAX_GAIN, SKIP_TARGET / max(rms, 1e-4), SKIP_PEAK / max(float(a.max()), 1e-9)))
SKIP_XF = 0.004    # (seconds: a leaving loop's or chop's fade out, over the 4 ms before the step line, so nothing it plays after
#                     the line, the next hit in its song, leaks past it)
SKIP_XIN = {"drums": 0.001, "low": 0.001, "tops": 0.001}   # (seconds: an entering loop's or chop's fade in from the line: 1 ms where the
#                     stem is hits, so an attack stays an attack; 4 ms on pitched stems, where a cut mid-wave would click)


def skip_xin(frm):
    return SKIP_XIN.get(str(frm), SKIP_XF)


def _skip_order(o, steps):
    """A layer's order (the page's l.order: at each step of the cycle, the loop's own step that plays there, or -1 for
    none; a chop may sit in several places) as a list of ints; None when missing, malformed, or the loop's own order."""
    if not isinstance(o, (list, tuple)) or len(o) != steps:
        return None
    try:
        v = [int(c) for c in o]
    except (TypeError, ValueError):
        return None
    return v if all(-1 <= c < steps for c in v) and v != list(range(steps)) else None


def _skip_runs(seq, loops, steps):
    """The cycle as runs of continuous sound: [(first step, steps, loop index, the loop's own step it starts at)], a run
    being consecutive steps on one loop whose chops follow each other in that loop (its own order, or an order's
    neighbours); a place whose chop was taken out (-1) is no run; a run over the cycle's end joins the one at its start. One run over the whole cycle is the loop itself
    (a rotation included), so it gets no seam."""
    runs = []
    for s in range(steps):
        i = seq[s] if s < len(seq) else None
        if isinstance(i, bool) or not isinstance(i, (int, np.integer)) or not 0 <= i < len(loops):
            continue
        i = int(i)
        o = loops[i].get("order")
        c = o[s] if o else s
        if c < 0:   # (the layer plays nothing here: its chop was taken out)
            continue
        last = runs[-1] if runs else None
        if last and last[2] == i and last[0] + last[1] == s and (last[3] + last[1]) % steps == c:
            runs[-1] = (last[0], last[1] + 1, i, last[3])
        else:
            runs.append((s, 1, i, c))
    if len(runs) > 1:
        f, l = runs[0], runs[-1]
        if f[0] == 0 and l[0] + l[1] == steps and l[2] == f[2] and (l[3] + l[1]) % steps == f[3]:
            runs = [(l[0], l[1] + f[1], l[2], l[3])] + runs[1:-1]
    return runs


def _skip_shape(p):
    """A skipper part's cycle: (bars, steps a bar, loops [{track, bar0, n, k, semis, order when set}], seq, the loops' stem)."""
    n = max(1, int(p.get("n") or 1))
    res = max(1, int(p.get("res") or 16))
    loops = [{k: (x or {}).get(k) for k in ("track", "bar0", "n", "k", "semis", "order")} for x in p.get("loops") or ()]
    for l, x in zip(loops, p.get("loops") or ()):   # (a bounced layer: its file in the library, in place of the song's bars)
        if (x or {}).get("bounce"):
            l["bounce"] = str(x["bounce"])
    for l in loops:   # (the order only when it is one and not the loop's own, so an older part hashes and compares the same)
        o = _skip_order(l.pop("order"), n * res)
        if o:
            l["order"] = o
    return n, res, loops, list(p.get("seq") or ()), str(p.get("from") or "drums")


PLENS = (1, 2, 4, 8, 16)   # bars: a melody's own lengths (p.plen)


def _skip_plen(p, steps):
    """The melody's length in steps: p.plen bars (1, 2, 4, 8 or 16) of p's res, else the cycle's (steps)."""
    try:
        plen = int(p.get("plen") or 0)
    except (TypeError, ValueError):
        plen = 0
    return plen * max(1, int(p.get("res") or 16)) if plen in PLENS else steps


def _skip_melody(p, steps):
    """A vocals slicer's drawn melody (slicetune): {pitch, pseed, formant, plen} as the part keeps them, cleaned; {}
    when it has none (another stem, or no step with a note), so a slicer without one hashes and plays as before. Its
    own length (plen bars, the melody running round it while the chops cycle) only when it is not the cycle's."""
    if str(p.get("from") or "drums") != "vocals":
        return {}
    ps = _skip_plen(p, steps)
    pitch = pitch_clean(p.get("pitch"), ps)
    if not pitch:
        return {}
    try:
        seed = max(1, int(p.get("pseed") or 1))
    except (TypeError, ValueError):
        seed = 1
    return {"pitch": pitch, "pseed": seed, **({"formant": "move"} if p.get("formant") == "move" else {}),
            **({"plen": ps // max(1, int(p.get("res") or 16))} if ps != steps else {})}


def _skip_vars(p, steps):
    """A slicer's Variations as the part keeps them, cleaned (slicetune.skip_conds, skip_track): {cond, fill, vary,
    drift, pseed}, each only when set; {} when none is, so a slicer without them hashes and plays as before."""
    out = {}
    from .slicetune import skip_conds_all
    cond = skip_conds_all(p, steps)   # (the track's own rule under each step's)
    if cond:
        out["cond"] = cond
    t = skip_track(p)
    out.update({k: t[k] for k in ("fill", "vary", "drift") if t[k]})
    if out and t["seed"] > 1:
        out["pseed"] = t["seed"]
    return out


SK_EMPTY_ANY = (-16, 1)   # (the page's SK_EMPTY_ANY: keep them together; vocals have their own rule, below)


def skip_empty(y, frm, cyc):
    """Which of a layer's chops are empty (silent) in its loop y (C, N) as rendered (before its level gain), cyc chops:
    the page's skEmpty (studio.js), the same arithmetic. 5 ms frames. Vocals: a chop sounds when at least a quarter of
    its frames are within 16 dB of the loop's loud level (the larger of the level 10% of its frames above -60 dBFS reach
    and 10 dB under the loudest 1%) and above -60 dBFS. Any other stem: the loop's own level from the samples above
    -50 dBFS (every 8th), and a chop sounds when at least one frame before its last 4 ms carries more than -16 dB of
    it. -> [bool] * cyc (True: empty)"""
    y = np.asarray(y, np.float64)
    if y.ndim == 1:
        y = y[None, :]
    Cn, N = y.shape
    fl = max(1, int(0.005 * C.SR))        # (220 at 44.1 kHz: the page's Math.floor)
    if frm == "vocals":
        nf = N // fl
        if not nf:
            return [True] * cyc
        p = (y[:, :nf * fl] ** 2).mean(0).reshape(nf, fl).mean(1)
        db = 10 * np.log10(p + 1e-20)
        live = np.sort(db[db > -60])
        if not len(live):
            return [True] * cyc
        q = lambda r: live[min(len(live) - 1, int(r * len(live)))]
        thr = max(max(q(0.9), q(0.99) - 10) - 16, -60)
        out = []
        for c in range(cyc):
            f0 = int(np.floor(c * N / cyc + 0.5)) // fl          # (Math.round's half up, as the page)
            f1 = min(nf, max(f0 + 1, int(np.floor((c + 1) * N / cyc + 0.5)) // fl))
            out.append(int((db[f0:f1] > thr).sum()) < 0.25 * max(1, f1 - f0))
        return out
    a = y[:, ::8]
    m = np.abs(a) > 10 ** (-50 / 20)
    if not m.any():
        return [True] * cyc
    T, D = SK_EMPTY_ANY
    thr = max(float((a[m] ** 2).mean()) * 10 ** (T / 10), 1e-6) * fl * Cn
    e2 = np.concatenate([[0.0], np.cumsum((y ** 2).sum(0))])
    tail = int(np.floor(0.004 * C.SR + 0.5))
    out = []
    for c in range(cyc):
        a0 = int(np.floor(c * N / cyc + 0.5))
        e = int(np.floor((c + 1) * N / cyc + 0.5)) - tail     # (not its last 4 ms: faded out at the line)
        i = np.arange(a0, e - fl + 1, fl)
        out.append(int(((e2[i + fl] - e2[i]) > thr).sum()) < D if len(i) else True)
    return out


def _feel_arr(v, cyc, ok):
    if isinstance(v, dict):   # (an array the page's state spread into an object: {"0": .., "1": ..})
        try:
            v = [v.get(str(s), v.get(s)) for s in range(cyc)] if all(str(k).isdigit() for k in v) else None
        except (TypeError, ValueError):
            v = None
    if not isinstance(v, (list, tuple)):
        return None
    out = []
    for x in list(v)[:cyc]:
        try:
            x = int(x) if x is not None and not isinstance(x, bool) and float(x) == int(x) else None
        except (TypeError, ValueError):
            x = None
        out.append(x if x in ok else None)
    return out if any(x is not None for x in out) else None


def _amt(p, k, lo, hi, d):
    try:
        v = float(p.get(k))
        return max(lo, min(hi, v)) if v == v else d
    except (TypeError, ValueError):
        return d


def feel_fields(p, cyc):
    """A chopper's or a slicer's feel (Generate's, the page's STEPGEN.feel) as a render keeps it: acc (accented or not, a
    value a step of the cycle, or left out) and accAmt (left out at its default, 50). A gate or an octave a part saved
    before is not read: a hit sounds as long as its note, on its chop's note."""
    out = {}
    a = _feel_arr(p.get("acc"), cyc, (0, 1))
    if a:
        out["acc"] = a
    v = _amt(p, "accAmt", 0, 100, 50)
    if v != 50:
        out["accAmt"] = v
    return out


# a Vocal Chopper's render, its fields and its clean vocals: filled in by vchop and vclean (after this module in
# MODULES) as they are imported; stems imports every module, so they are here before anything renders
VOCAL = {}


def _skip_feel(p, steps):
    """A Step Slicer's feel (Generate's: STEPGEN.feel) as a render keeps it: acc, a value a step of the cycle, and
    accAmt; {} without accents on its steps (a slicer saved before the feel plays as it did; a gate it saved is not read:
    a hit sounds as long as its note)."""
    F = {k: v for k, v in feel_fields(p, steps).items() if k in ("acc", "accAmt")}
    return F if skip_feel_on(F, steps) else {}


def _skip_feel_env(feel, P, steps, total, S, gate):
    """Each layer's feel over P passes (slicetune.skip_feel_runs on each pass's line, gate): its accent's velocity over
    each of its runs. -> {layer: gains by sample}"""
    env = {}
    for k in range(P):
        for s0, L, j, vel in skip_feel_runs(gate[k * steps:(k + 1) * steps], feel):
            e = env.setdefault(j, np.ones(total, np.float32))
            a, b = int(round((k * steps + s0) * total / S)), int(round((k * steps + s0 + L) * total / S))
            e[a:b] = vel
    return env


def _skip_varied(out, var, mel, P, seq, loops, frm, n, steps, bpm, key, groove, loop_of, gains, feel=None):
    """skip_loop with Variations (slicetune.skip_vary) or a melody that changes from pass to pass: P passes of the
    cycle as one loop, each as the mixer plays it. Each pass each layer plays its chops in that pass's order with that
    pass's effects (skip_cut), sung to that pass of the melody when there is one (skip_tuned), then gated on the steps it
    owns that pass (their fades as the page's gate). The empty chops (skip_empty) are those of each loop as rendered.
    feel (_skip_feel): each run's accent on top, as the page plays it. -> beats"""
    import soundfile as sf
    xin = skip_xin(frm)
    N = int(round(n * 4 * 60.0 / float(bpm) * C.SR))
    total, S = N * P, steps * P
    X, XI = max(2, int(round(SKIP_XF * C.SR))), max(2, int(round(xin * C.SR)))
    up = ((np.arange(XI) + 0.5) / XI).astype(np.float32)
    down = (1 - (np.arange(X) + 0.5) / X).astype(np.float32)
    t = skip_track(dict(var, pseed=(mel or {}).get("pseed") or var.get("pseed")))
    need = bool(var.get("cond") or t["vary"] or t["drift"])
    layers = []
    for i, q in enumerate(loops):
        y = loop_of(i)
        em = skip_empty(y / gains[i], frm, steps) if need and y is not None and gains.get(i) else None
        layers.append({"order": q.get("order"), "em": em})
    V = dict(t, seq=[j if isinstance(j, int) and not isinstance(j, bool) else -1 for j in (seq[:steps] + [-1] * steps)[:steps]],
             cond=var.get("cond"), layers=layers)
    gate, Z = [], {}
    for k in range(P):
        r = skip_repeats(skip_vary(V, k), V)   # (a repeat: the hit again on the step after it, where that rests)
        gate += r["seq"]
        for i in set(j for j in r["seq"] if j >= 0):
            y = loop_of(i)
            if y is None:
                continue
            order = r["orders"][i] if r["orders"][i] is not None else loops[i].get("order")
            fx = [f if r["seq"][s] == i else None for s, f in enumerate(r["fx"])]
            fx = fx if any(fx) else None
            z = None
            if mel:
                z = skip_tuned(y, loops[i], frm, steps, bpm, key, xin, mel["pitch"], mel["pseed"], mel.get("formant", "keep"),
                               groove=groove, n=k, psteps=len(mel["pitch"]), cut=(order, fx))
            if z is None:
                z = skip_cut(y, order, xin, fx) if order or fx else y
            Z.setdefault(i, {})[k] = z
    mix = np.zeros((2, total), np.float32)
    env = _skip_feel_env(feel, P, steps, total, S, gate) if feel else {}
    for i, by in Z.items():
        full = np.concatenate([by[k] if k in by else np.zeros((2, N), np.float32) for k in range(P)], axis=1)
        for s0, L in _gate_runs(gate, i, S):
            a, b = int(round(s0 * total / S)), int(round((s0 + L) * total / S))
            idx = np.arange(a, b)
            n_ = len(idx)
            if not n_ or n_ > total:
                continue
            seg = np.take(full, idx, axis=1, mode="wrap").copy()
            if L < S:
                w = np.ones(n_, np.float32)
                w[:min(XI, n_)] *= up[:min(XI, n_)]
                w[max(0, n_ - X):] *= down[max(0, X - n_):]
                seg *= w
            if i in env:
                seg *= env[i][idx % total]
            mix[:, idx % total] += seg
    sf.write(str(out), np.clip(mix, -1, 1).T, C.SR, subtype="FLOAT")
    return n * 4 * P


def _gate_runs(seq, i, steps):
    """The runs of consecutive steps loop i owns in seq: [(first step, steps)], a run over the cycle's end joined to
    the one at its start (the page's gate opens and shuts only where the owner changes)."""
    runs = []
    for s in range(steps):
        if s < len(seq) and not isinstance(seq[s], bool) and seq[s] == i:
            if runs and runs[-1][0] + runs[-1][1] == s:
                runs[-1][1] += 1
            else:
                runs.append([s, 1])
    if len(runs) > 1 and runs[0][0] == 0 and runs[-1][0] + runs[-1][1] == steps:
        runs[0] = [runs[-1][0], runs[-1][1] + runs[0][1]]
        runs.pop()
    return [tuple(r) for r in runs]


def skip_loop(p, bpm, out, groove=None, key=None):
    """A step slicer's cycle as one loop: n bars at bpm, step s of the cycle playing its loop's own samples at the same
    place (a drums part rendered whole at the tempo, n bars long), or the chop its loop's order puts there. The cycle is
    cut into runs of continuous sound (_skip_runs: consecutive steps on one loop whose chops follow each other); each
    run is placed at its steps, faded out over the 4 ms before its last line (SKIP_XF) and in from its first line
    (skip_xin: 1 ms on drums, tops and low, 4 ms on pitched stems), so nothing a chop's song plays after it, the next hit,
    leaks past the line; a run over the whole cycle is the loop itself. A rest (-1, an index with no loop, anything else)
    adds nothing. A loop that cannot be rendered is silence. Stereo float32 WAV at the library's rate. groove: the
    mixer's groove, which each loop is rendered to (render).
    A vocals slicer with a drawn melody (p's pitch, pseed, formant) has each loop played as the page plays it: its chops
    cut in, sung to the melody's pass 0 in its own register in the key (the mixer's key; else p's "key"), then gated on
    the steps it owns (slicetune.skip_tuned). A vocals part is a Vocal Chopper: its own render (vchop.vchop_loop).
    -> beats"""
    if str(p.get("from") or "drums") == "vocals":
        return VOCAL["loop"](p, bpm, out, groove=groove, key=key)
    import soundfile as sf
    n, res, loops, seq, frm = _skip_shape(p)
    beats = n * 4
    N = int(round(beats * 60.0 / float(bpm) * C.SR))
    steps = n * res
    mix = np.zeros((2, N), np.float32)
    X = max(2, int(round(SKIP_XF * C.SR)))
    XI = max(2, int(round(skip_xin(frm) * C.SR)))
    up = ((np.arange(XI) + 0.5) / XI).astype(np.float32)
    down = (1 - (np.arange(X) + 0.5) / X).astype(np.float32)
    audio, gains = {}, {}
    key = key or p.get("key")
    tv = clean_tenv(p.get("tenv"))   # (Transients: each layer's whole loop shaped before its chops are cut, as the page does)

    def loop_of(i):
        if i not in audio:
            y = None
            try:
                q = loops[i]
                if q.get("bounce"):   # (a bounced layer: the bounce, at the tempo and in the key, as it was made)
                    f = bounce_render(q["bounce"], float(bpm), key)
                else:
                    f = render(q["track"], "drums" if frm == "low" else frm, q["bar0"], n, float(bpm), float(q.get("semis") or 0),
                               q.get("k") or 1, with_tops=False if frm == "drums" else None,   # (low: the drums without their tops)
                               groove=groove)
                y, _ = sf.read(str(f), dtype="float32", always_2d=True)
                y = np.ascontiguousarray(y.T)
                if y.shape[0] == 1:
                    y = np.repeat(y, 2, 0)
                y = y[:2]
                if not y.shape[1]:
                    y = None
                else:
                    gains[i] = skip_gain(y)
                    y = (y * gains[i]).astype(np.float32)   # level-matched with the other loops
                    if tv < 100:
                        y = transients_loop(y, C.SR, tv)
            except (FileNotFoundError, KeyError, OSError, TypeError, ValueError, IndexError, RuntimeError):
                y = None
            audio[i] = y
        return audio[i]

    tuned, mel = {}, _skip_melody(p, steps)
    var = _skip_vars(p, steps)
    P = skip_passes(var.get("cond"), skip_track(var), steps, mel.get("pitch")) if var or mel else 1
    feel = _skip_feel(p, steps)
    if var or P > 1 or feel:   # (Variations, a melody that changes from pass to pass, or the feel: P passes as one loop)
        return _skip_varied(out, var, mel, P, seq, loops, frm, n, steps, bpm, key, groove, loop_of, gains, feel)
    for i, q in enumerate(loops):
        if mel and any(not isinstance(j, bool) and j == i for j in seq[:steps]) and loop_of(i) is not None:
            z = skip_tuned(loop_of(i), q, frm, steps, bpm, key, skip_xin(frm), mel["pitch"], mel["pseed"],
                           mel.get("formant", "keep"), groove=groove)
            if z is not None:
                tuned[i] = z
    for i, z in tuned.items():   # (a tuned loop plays as it plays in the mixer: cut, tuned, then gated)
        for s0, L in _gate_runs(seq, i, steps):
            a, b = int(round(s0 * N / steps)), int(round((s0 + L) * N / steps))
            idx = np.arange(a, b)
            n_ = len(idx)
            if not n_ or n_ > N:
                continue
            seg = np.take(z, idx, axis=1, mode="wrap").copy()
            if L < steps:
                w = np.ones(n_, np.float32)
                w[:min(XI, n_)] *= up[:min(XI, n_)]
                w[max(0, n_ - X):] *= down[max(0, X - n_):]
                seg *= w
            mix[:, idx % N] += seg
    for s0, L, i, c0 in _skip_runs(seq, loops, steps):
        y = loop_of(i)
        if y is None or i in tuned:
            continue
        a, b = int(round(s0 * N / steps)), int(round((s0 + L) * N / steps))
        idx = np.arange(a, b)
        n_ = len(idx)
        if not n_ or n_ > N:
            continue
        seg = np.take(y, idx - a + int(round(c0 * N / steps)), axis=1, mode="wrap").copy()
        if L < steps:   # (a run over the whole cycle is the loop itself: no seam)
            w = np.ones(n_, np.float32)
            w[:min(XI, n_)] *= up[:min(XI, n_)]
            w[max(0, n_ - X):] *= down[max(0, X - n_):]
            seg *= w
        mix[:, idx % N] += seg
    sf.write(str(out), np.clip(mix, -1, 1).T, C.SR, subtype="FLOAT")
    return beats


def skip_render(p, bpm, groove=None, key=None):
    """A step slicer slot's cycle as one loop at bpm (skip_loop), cached by what it plays: the play strip plays it, as it
    plays the other parts' rendered loops. groove: the mixer's groove (skip_loop; straight is one too). -> the WAV"""
    from .groove import clean_groove
    groove = clean_groove(groove)
    n, res, loops, seq, frm = _skip_shape(p)
    q = {"from": frm, "loops": loops, "seq": seq, "res": res, "n": n}
    mel = _skip_melody(p, n * res)
    if mel:   # (a drawn melody is sung in the key: a slicer without one hashes as before)
        q.update(mel, key=str(key or p.get("key") or ""), tv=SLICE_TUNE_V)
    elif any(l.get("bounce") for l in loops):   # (a bounced layer is conformed to the key)
        q["key"] = str(key or p.get("key") or "")
    var = _skip_vars(p, n * res)   # (Variations: a slicer without them hashes as before)
    q.update(var)
    if frm == "vocals":   # (a Vocal Chopper: its chops, its wheel, Tune, and the key every hit is tuned in)
        q.update(VOCAL["fields"](p), key=str(key or p.get("key") or ""), vc=VOCAL["v"],
                 clean=VOCAL["clean"](loops, p.get("clean")))   # (the songs it plays clean, resolved once: its name and its render agree)
    if clean_tenv(p.get("tenv")) < 100 and frm != "vocals":   # (Transients: a slicer without them hashes as before; a chopper has none)
        q["tenv"] = clean_tenv(p.get("tenv"))
    if frm != "vocals":   # (the feel: a slicer without it hashes as before)
        q.update(_skip_feel(p, n * res))
    P = skip_passes(var.get("cond"), skip_track(var), n * res, mel.get("pitch")) if var or mel else 1
    if P > 1:   # (the passes it renders as one loop)
        q["passes"] = P
    h = hashlib.sha1(json.dumps([q, float(bpm)] + ([groove] if groove is not None else []), sort_keys=True,
                                default=str).encode()).hexdigest()[:16]
    out = core.CACHE / f"sk-{h}.wav"
    if out.exists():
        return out
    core.CACHE.mkdir(parents=True, exist_ok=True)
    with _cache_output(out) as tmp:
        skip_loop(q, bpm, tmp, groove=groove, key=q.get("key"))
    return out


SHOT_KEYS = ("sample", "steps", "every", "n", "trim", "warp", "fin", "fout", "off", "ct", "back", "hold", "gate", "pr")


def shot_render(p, bpm, key):
    """A one-shot, vocal one-shot or pad slot's pattern as one loop at bpm in the key (oneshot_loop, its pitch areas
    in, as the mixer plays it), cached by what it plays: the play strip plays it, as it plays the other parts'
    rendered loops. Its level and effects are left to the player. -> the WAV"""
    q = {k: p.get(k) for k in SHOT_KEYS}
    s = str(q.get("sample") or "")
    f = None if s.startswith("stem:") else _rack_file(s)
    when = f.stat().st_mtime if f else 0
    h = hashlib.sha1(json.dumps([q, float(bpm), key or None, when], sort_keys=True, default=str).encode()).hexdigest()[:16]
    out = core.CACHE / f"sl-{h}.wav"
    if out.exists():
        return out
    core.CACHE.mkdir(parents=True, exist_ok=True)
    with _cache_output(out) as tmp:
        oneshot_loop(q, bpm, key or None, tmp)
    return out


def rack_notes(p, bpm, note_of, straight=False, groove=None):
    """A rack slot's pattern as MIDI notes for a Drum Rack, once round (cycle x every x rack_passes beats, as long as
    rack_loop's file): every hit of rack_hits at its exact time (swing, humanize and a flam's grace hit as timing; one
    before the start comes round from the end), its strength as the velocity the Drum Sampler plays it at
    (als.drum_velocity), on the note note_of(pad index, take) gives (None: left out). Muted pads are in it too (the
    caller decides). Notes last 0.9 of a 16th, a grace hit 15 ms, and every note ends before the next one on its key
    (once round, the first comes after the last): in Calibration 3 a swung 16th that overlapped the next 16th's note
    on the same key silenced it (swing 30 and 60% baked: only the odd 16ths and each loop's first note played).
    straight: on the grid, the swing and humanize's timing left to a groove (rack_groove); a grace hit stays 20 ms
    before its hit. groove: the mixer's groove in the notes' timing (rack_hits), or in the Live groove when straight.
    -> ([(beat, pitch, length in beats, velocity, pad index)], beats)"""
    from ..als import drum_velocity
    n, every, P = max(1, int(p.get("n") or 1)), max(1, int(p.get("every") or 1)), rack_passes(p)
    beats = n * every * 4 * P
    step, bps = 60.0 / float(bpm) / 4, float(bpm) / 60.0
    q = dict(p, pads=[dict(x, mute=False) for x in p.get("pads") or ()])
    out = []
    for k in range(16 * n * every * P):
        for j, dt, v, w, grace in rack_hits(q, k, step, straight, groove=groove):
            pitch = note_of(j, w)
            if pitch is None:
                continue
            t = (k / 4 + dt * bps) % beats
            out.append([t, int(pitch), 0.015 * bps if grace else 0.225, drum_velocity(v), j])
    out.sort()
    by_key = {}
    for e in out:
        by_key.setdefault(e[1], []).append(e)
    gap = 0.005 * bps   # (5 ms between a note's end and the next on its key)
    for es in by_key.values():
        for a, b in zip(es, es[1:] + es[:1]):
            room = (b[0] - a[0]) % beats or beats
            a[2] = min(a[2], max(0.001, room - gap))
    return [tuple(e) for e in out], beats


def rack_groove(p, bpm, groove=None):
    """The Live groove that plays a rack slot's swing and humanize over its notes on the grid (rack_notes straight):
    a 16ths groove whose reference bar puts every other 16th as late as the mixer's swing does, at Timing 100%, and
    humanize as its Random at this tempo (als.groove_random: Live's Random is a share of the grid, the mixer's
    humanize in ms; measured in Calibrations 3 and 4). None for a rack with neither. A swing past
    what a groove can carry (als.groove_fits) still gets one here: the export checks it and bakes that rack instead.
    groove: the mixer's groove (16 shares of a 16th): in the groove's reference bar too (als.groove_times), so the
    notes on the grid play where the mixer plays them. -> als.groove's {name, swing, timing, random, prof} or None"""
    from ..als import groove_random
    swing, human = max(0.0, float(p.get("swing") or 0)), max(0.0, float(p.get("human") or 0))
    groove = _groove_arg(groove)
    if not swing and not human and not groove:
        return None
    name = f"DigitalCrate swing {round(swing * 100)}%" + (f" humanize {round(human * 100)}%" if human else "")
    if groove:
        name += f" on groove {round(float(np.median(groove[1::2])) * 100)}%"
    return dict(name=name, swing=swing, timing=100.0, random=groove_random(human, bpm), **({"prof": groove} if groove else {}))


def _rack_file(path, root=None):
    """A rack pad's sample in the library (None when the path is not a library file there)."""
    root = Path(root or C.LIB_ROOT).resolve()
    f = (root / str(path)).resolve() if path else None
    return f if f is not None and root in f.parents and f.exists() else None


def rack_pad_cell(x, f, take=False):
    """How the Drum Sampler is set to play a pad as the page plays it (rkHit): from its start (a take from its own hit)
    for its length (start and length as shares of the whole sample), tape-tuned, and its decay (held 5 ms, then the
    decay) or, with an end set, held until the end less 4 ms and faded over 4 ms, as the page fades it. Live's Decay
    is the page's x als.DRUM_DECAY_RATIO (Calibration 4: the Drum Sampler falls 2.1 times as fast for the same
    setting), so the two fall alike; the 4 ms fade too (Live's then reaches -40 dB at the page's end).
    -> drum_cell's {start, length, transpose, hold, decay}"""
    import soundfile as sf
    from ..als import DRUM_DECAY_RATIO
    info = sf.info(str(f))
    dur = info.frames / info.samplerate
    tune = float(x.get("tune") or 0)
    rate = 2 ** (tune / 12)
    if take:
        y, sr = sf.read(str(f), dtype="float32", always_2d=True)
        a = hit_start(y.T, sr)
    else:
        a = min(float(x.get("start") or 0), dur)
    end = x.get("end")
    span = max(0.0, min(float(end) - float(x.get("start") or 0) if end else dur - a, dur - a))
    decay = float(x.get("decay") or 0)
    if decay:
        hold, dec = 0.005, decay * DRUM_DECAY_RATIO
    elif end:
        hold, dec = max(0.001, span / rate - 0.004), 0.004 * DRUM_DECAY_RATIO
    else:
        hold, dec = span / rate + 0.05, 0.25
    return dict(start=a / dur if dur else 0.0, length=span / dur if dur else 1.0, transpose=tune, hold=hold, decay=dec)


def oneshot_loop(p, bpm, key, out, areas=True):
    """A one-shot slot's pattern as a loop: its sample (shifted to the key, trimmed, at your pitch offset) at each of
    its steps, in a file exactly as long as the pattern takes to come round (cycle x every). -> beats
    areas: pitch areas rendered in, as the mixer plays them: a hit starts at its step's shift and, held or just
    ringing, changes pitch at each area edge while it sounds, carrying on from where it was. An area changes the pitch
    and not the timing (a held hit: tape-style, on its loop)."""
    import soundfile as sf
    from ..stretch import repitch
    warped = bool(p.get("warp"))
    semis = float(p.get("off") or 0) + float(p.get("ct") or 0) / 100
    src = oneshot_warp(p["sample"], key, p.get("trim"), p["warp"], bpm, semis) if warped \
        else shot_source(p["sample"], key, bpm)
    y, sr = sf.read(str(src), dtype="float32", always_2d=True)
    y = y.T
    if y.shape[0] == 1:
        y = np.repeat(y, 2, 0)
    if sr != C.SR:
        from scipy.signal import resample_poly
        y = resample_poly(y, C.SR, sr, axis=1).astype(np.float32)
    full, i0, k_ = y.shape[1], 0, 1.0  # (where the library's loop points land in the piece: held_loop)
    if not warped:
        t = p.get("trim") or [0, 1]
        if t[1] - t[0] > 0.005:
            i0 = int(t[0] * full)
            y = y[:, i0:int(t[1] * full)]
        if semis:
            n0 = y.shape[1]
            y = repitch(y, semis)  # as the mixer plays it: pitch and length together
            k_ = y.shape[1] / max(1, n0)
    if p.get("back"):
        y = y[:, ::-1]  # played backwards

    def hit(frac, src=None):
        """The piece as one hit plays: its first `frac` (a step can play half or a quarter), with your fades."""
        src = y if src is None else src
        h = src[:, :max(1, int(src.shape[1] * frac))].copy()
        for ms, tail in ((p.get("fin") or 3, False), (p.get("fout") or 3, True)):  # 3 ms at least: no clicks
            f = min(int(max(3.0, float(ms)) / 1000 * C.SR), h.shape[1] // 2)
            if f:
                ramp = np.linspace(0, 1, f, dtype=np.float32)
                if tail:
                    h[:, -f:] *= ramp[::-1]
                else:
                    h[:, :f] *= ramp
        return h

    gate = {int(k): float(v) for k, v in (p.get("gate") or {}).items()}
    n, every = int(p.get("n") or 1), int(p.get("every") or 1)
    pr = clean_pr(p.get("pr"), 16 * n) if areas else []
    shifted = {0: y}

    def at(r):
        """The piece an area's shift r plays."""
        if r not in shifted:
            if warped:
                w, _ = sf.read(str(oneshot_warp(p["sample"], key, p.get("trim"), p["warp"], bpm, semis + r)), dtype="float32", always_2d=True)
                w = w.T if w.shape[1] == 2 else np.repeat(w.T, 2, 0)
                shifted[r] = w[:, ::-1] if p.get("back") else w
            else:  # the piece shifted, as long as before (an area changes the pitch, not the timing)
                from ..stretch import signalsmith
                w = signalsmith(np.ascontiguousarray(y), float(r), 1.0)
                shifted[r] = w[:, :y.shape[1]] if w.shape[1] >= y.shape[1] else np.pad(w, ((0, 0), (0, y.shape[1] - w.shape[1])))
        return shifted[r]
    beats = n * every * 4
    N = int(round(beats * 60.0 / float(bpm) * C.SR))
    loop = np.zeros((2, N), np.float32)
    step = 60.0 / float(bpm) / 4 * C.SR
    # (as the mixer: a stale step past the cycle plays nothing)
    steps_ = sorted(v for v in (int(v) for v in p.get("steps") or []) if 0 <= v < 16 * n)
    lp_ = []

    def pts():
        """Where a held hit goes round (held_loop), found once (a held hit at every step asks): the library's
        seamless loop, unless the piece is warped or reversed or trimmed off it, else one made from the piece."""
        if not lp_:
            own = warped or p.get("back")
            lp_.append(held_loop(y, p["sample"], None if own else full, i0, k_))
        return lp_[0]
    sub = 4 if any(a_ != int(a_) or b_ != int(b_) for a_, b_, _ in pr) else 1  # (an area on quarter steps: looked for that finely)
    u = step / sub

    def ring(st, frac):
        """A hit that isn't held, as it rings: it starts at its step's shift and changes pitch wherever an area begins
        or ends while it sounds, going on from where the sample had got to (as the mixer plays it)."""
        r0 = _pr_at(pr, st % (16 * n))
        if not pr:
            return hit(frac)
        total = max(1, int(y.shape[1] * frac))  # (the piece is as long at any shift)
        runs, used, j = [], 0.0, 0
        while used < total and j < 16 * n * every * 2 * sub:
            r = _pr_at(pr, (st + j / sub) % (16 * n))
            if runs and runs[-1][1] == r:
                runs[-1][0] += 1
            else:
                runs.append([1, r])
            used += u
            j += 1
        if len(runs) < 2:
            return hit(frac, at(r0))
        xf_, pos, parts = int(0.012 * C.SR), 0.0, []
        for i, (c, r) in enumerate(runs):
            take = c * u
            lim = total if i == len(runs) - 1 else min(total, int(pos + take) + xf_)
            src = at(r)
            piece = src[:, int(pos):lim]
            if not piece.shape[1]:
                break
            piece = piece.copy()
            if i < len(runs) - 1:
                want = int(round(c * u)) + xf_
                piece = piece[:, :want] if piece.shape[1] >= want else np.pad(piece, ((0, 0), (0, want - piece.shape[1])))
            parts.append(piece)
            pos += take
        out = np.zeros((2, sum(q.shape[1] for q in parts)), np.float32)
        ramp = np.sin(np.linspace(0, np.pi / 2, xf_, dtype=np.float32))
        o = 0
        for i, piece in enumerate(parts):
            piece = piece.copy()
            f = min(xf_, piece.shape[1])
            if i:
                piece[:, :f] *= ramp[:f]
            if i < len(parts) - 1:
                piece[:, -f:] *= ramp[::-1][-f:]
            out[:, o:o + piece.shape[1]] += piece
            o += piece.shape[1] - (xf_ if i < len(parts) - 1 else 0)
        return hit(1.0, out[:, :max(1, o)])

    for st in steps_:
        a = int(round(st * step))
        if p.get("hold"):  # held until the next hit (or once round, with one hit), going round its loop
            later = [s2 for s2 in steps_ if s2 > st]
            g = (later[0] if later else n * 16 if every > 1 else steps_[0] + n * 16) - st  # (a track that rests every other time round: to the end of its turn)
            gap = g * step
            runs = []  # [steps (quarter steps where an area is that fine), shift]: the hold, split where the pitch changes
            for j in range(int(g * sub)):
                r = _pr_at(pr, (st + j / sub) % (16 * n))
                if runs and runs[-1][1] == r:
                    runs[-1][0] += 1
                else:
                    runs.append([1, r])
            if len(runs) < 2:  # (in an area: tape-style, round its loop, as the mixer plays a held hit)
                r = runs[0][1] if runs else 0
                y1 = _sustain(y, int(gap * 2 ** (r / 12)) + 64, pts())
                if r:
                    y1 = repitch(y1, r)
                y1 = y1[:, :int(gap)] if y1.shape[1] >= int(gap) else np.pad(y1, ((0, 0), (0, int(gap) - y1.shape[1])))
                y1 = hit(1.0, y1)
            else:
                held = _sustain(y, int(sum(c * u * 2 ** (r / 12) for c, r in runs)) + 64, pts())
                xf_, pos, parts = int(0.012 * C.SR), 0.0, []
                for c, r in runs:
                    take = c * u * 2 ** (r / 12)
                    piece = held[:, int(pos):int(pos + take) + int(xf_ * 2 ** (r / 12))]
                    piece = repitch(piece, r) if r else piece.copy()
                    want = int(round(c * u)) + xf_
                    piece = piece[:, :want] if piece.shape[1] >= want else np.pad(piece, ((0, 0), (0, want - piece.shape[1])))
                    parts.append(piece)
                    pos += take
                y1 = np.zeros((2, int(gap) + xf_), np.float32)
                ramp = np.sin(np.linspace(0, np.pi / 2, xf_, dtype=np.float32))
                o = 0
                for i, piece in enumerate(parts):
                    piece = piece.copy()
                    if i:
                        piece[:, :xf_] *= ramp
                    piece[:, -xf_:] *= ramp[::-1]
                    m_ = min(piece.shape[1], y1.shape[1] - o)
                    y1[:, o:o + m_] += piece[:, :m_]
                    o += piece.shape[1] - xf_
                y1 = hit(1.0, y1[:, :int(gap)])
        else:
            y1 = ring(int(st), gate.get(int(st), 1.0))
        seg = y1[:, :max(0, N - a)]
        loop[:, a:a + seg.shape[1]] += seg
        if y1.shape[1] > N - a:  # it rings past the end: into the start of the next time round
            tail = y1[:, N - a:N - a + N]
            loop[:, :tail.shape[1]] += tail
    sf.write(str(out), np.clip(loop, -1, 1).T, C.SR, subtype="PCM_24")
    return beats
