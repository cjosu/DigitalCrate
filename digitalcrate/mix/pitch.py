"""Pitch areas: where a one-shot or pad sits on the chords, and what an area can be moved to."""
import json

import numpy as np

from . import core
from .core import _db, PITCHED, _warn
from .prep import library
from .render import src_bars
from .keys import SAMPLE_CLEAR_LOW, SAMPLE_CLEAR_T, _SCALE, target_key, _tone_masks
from .cycles import (cycle_harmony, HOLD_FROM, _cycle_len, _cycle_lines, cycle_target, _line, Q, _sample_row, _shot_part,
                     _slot_shift)


def _fit_samples(con, state, n, rows, ch, semis, slot=None, ct=None):
    """How well each sample's notes sit on each bar of the cycle -> (F (samples, n), cents to play each at, mode).
    new (reco.live, fit): the share of the sample's standing-out notes on chord tones, less what falls outside the
    key (cycle_target), from its fine-grained notes (notes.py; its 12-note chroma, sharpened, until it is measured);
    0.5 when nothing pitched plays. A sample that sits steadily off the others' tuning comes with the cents that
    bring it in (at least 8: less can't be heard).
    old: the cosine of the sample's chroma and the bars' (cycle_harmony). ct: the cents each is played at already (a
    track's own sample, refitted: sample_fits), instead of the cents that would bring it in."""
    from ..reco import live
    mode = live.policy("fit")
    cts = np.zeros(len(rows), int)
    if mode == "old":
        H = cycle_harmony(state, n)
        F = np.full((len(rows), n), 0.5)
        if H is not None:
            for sft in np.unique(semis):
                m = semis == sft
                F[m] = np.roll(ch[m], int(sft), axis=1) @ H.T
        return F, cts, mode
    from .. import notes as NT
    got = NT.notes(con)
    W, ctx = cycle_target(state, n, skip=slot, con=con)
    P = np.maximum(ch - np.median(ch, axis=1, keepdims=True), 0)  # not measured yet: the chroma with its floor off
    P = P / (P.sum(1, keepdims=True) + 1e-9)
    clear = np.maximum(ch - np.median(ch, axis=1, keepdims=True), 0).sum(1) / (np.abs(ch).sum(1) + 1e-9)  # (as clear_chroma)
    unknown = 0
    for i, r in enumerate(rows):
        g = got.get(r["path"])
        if g is None:
            unknown += 1
            continue
        clear[i] = g[3]
        if ct is not None:
            cts[i] = int(round(float(ct[i] or 0)))
        elif g[2] >= NT.STEADY:
            d = NT.apart(g[1], ctx or 0.0)
            cts[i] = -int(round(d)) if abs(d) >= 8 else 0
        P[i] = np.roll(g[0], NT.crossed(g[1], g[2], cts[i]))  # (per sample, before the roll by its group's semis)
    if unknown:
        NT.WANTED = True  # (the server measures them in the background: serve.py)
    if W is None:
        return np.full((len(rows), n), 0.5), cts, mode
    F = np.zeros((len(rows), n))
    for sft in np.unique(semis):
        m = semis == sft
        F[m] = np.roll(P[m], int(sft), axis=1) @ W.T
    c = np.minimum(1.0, clear / SAMPLE_CLEAR_T)[:, None]  # (little standing out as notes: taken toward SAMPLE_CLEAR_LOW)
    c[[r.get("category") == "Percussion" for r in rows]] = 1.0  # (drum hits as they were: the dice leaves them out)
    return c * np.clip(F, 0.0, 1.0) + (1 - c) * SAMPLE_CLEAR_LOW, cts, mode


# ---------------------------------------------------------------- pitch areas: what an area can be moved to

_TRIADS = [(r, mi) for r in range(12) for mi in (False, True)]


def _sample_chord(con, p, target):
    """What a one-shot or pad track's sample sounds as, where it plays now (the key, your semitones and cents, before
    any area): (root, minor, "chord") or (root, None, "note") when fewer than three notes stand out, or None.
    The chords filed with the sample (pads: the longest inside the piece you trimmed it to), else the best of the 24
    triads against its measured notes (its 12-note chroma until it is measured). A stem part turned into a one-shot:
    the chord its bars hold most, at the shift it was turned at."""
    from .. import notes as NT
    from ..songkeys import parse
    sample = str(p.get("sample") or "")
    if sample.startswith("stem:"):
        got = _shot_part(sample)
        lib = library()
        if not got or got[0] not in lib or got[1]["stem"] not in PITCHED:
            return None
        m, part, semis = lib[got[0]], got[1], got[2]
        names = (m.get("chords") or [])[int(part["bar0"]):int(part["bar0"]) + max(1, src_bars(part["n"], part["k"]))]
        counts = {}
        for c in map(parse, names):
            if c:
                counts[c] = counts.get(c, 0) + 1
        if not counts:
            return None
        (root, minor), _ = max(counts.items(), key=lambda kv: kv[1])
        sh = int(round(semis)) + int(p.get("off") or 0) + int(round(float(p.get("ct") or 0) / 100))
        return (root + sh) % 12, minor, "chord"
    cols = {c[1] for c in con.execute("PRAGMA table_info(samples)")}  # (chords: added by the pads pass)
    r = con.execute(f"SELECT chroma, {'chords' if 'chords' in cols else 'NULL'} chords, dur FROM samples WHERE path=?",
                    (sample,)).fetchone()
    if r is None:
        return None
    got = NT.notes(con).get(sample)
    sh = _slot_shift(p, target, con) + (NT.crossed(got[1], got[2], p.get("ct")) if got else 0)
    try:
        chords = json.loads(r["chords"]) if r["chords"] else []
    except (TypeError, ValueError):
        chords = []
    if chords:
        dur, tr = float(r["dur"] or 0), p.get("trim") or [0, 1]
        lo, hi = (float(tr[0]) * dur, float(tr[1]) * dur) if dur and tr[1] - tr[0] > 0.005 else (0.0, 1e9)
        best, top = None, 0.0
        for a, b, name in chords:
            c, ov = parse(name), min(float(b), hi) - max(float(a), lo)
            if c and ov > top:
                best, top = c, ov
        if best:
            return (best[0] + sh) % 12, best[1], "chord"
    if got:
        prof = got[0]
    else:
        ch = np.array(json.loads(r["chroma"]) if r["chroma"] else [0.0] * 12, float)
        prof = np.maximum(ch - np.median(ch), 0)
        prof = prof / prof.sum() if prof.sum() > 0 else prof
    if not np.any(prof):
        return None
    if np.sum(prof >= max(0.12, 0.35 * prof.max())) < 3:
        return (int(np.argmax(prof)) + sh) % 12, None, "note"
    score = lambda t: sum(prof[(t[0] + iv) % 12] for iv in ((0, 3, 7) if t[1] else (0, 4, 7)))
    root, minor = max(_TRIADS, key=score)
    return (root + sh) % 12, minor, "chord"


def _spelled(pc, target):
    from ..harmony import NAMES, _spell
    return _spell(pc % 12, target[0], target[1]) if target else NAMES[pc % 12]


def _degree(pc, minor, target):
    """The chord's place in the key: III for A flat major in F minor, ii for D minor in C; a note outside the key's
    scale gets a sharp or flat sign (#iv, bII). None without a key. minor None: a note (a number: 3, b2)."""
    if not target:
        return None
    sc, iv = _SCALE[target[1]], (pc - target[0]) % 12
    roman = ["I", "II", "III", "IV", "V", "VI", "VII"]
    flat = "b" in _spelled(pc, target)[1:]  # (the sign follows the note's name: Db is b2 in C, E is #III in C minor)
    if iv in sc:
        d, pre = sc.index(iv), ""
    elif (iv - 1) % 12 in sc and (not flat or (iv + 1) % 12 not in sc):
        d, pre = sc.index((iv - 1) % 12), "#"
    else:
        d, pre = sc.index((iv + 1) % 12), "b"
    if minor is None:
        return pre + str(d + 1)
    return pre + (roman[d].lower() if minor else roman[d])


def _chord_label(root, minor, target):
    """-> (name, degree): "Ab", "III" (ASCII: the page shows the flat sign where it can)."""
    name = _spelled(root, target) + ("m" if minor else "")
    return name, _degree(root, minor, target)


def _area_label(got, semis, target):
    if not got:
        return dict(chord=None, deg=None)
    name, deg = _chord_label(got[0] + round(semis), got[1], target)  # (an area's cents: named by the nearest semitone)
    return dict(chord=name, deg=deg)


# Every shift from -PR_MAX to PR_MAX is scored (pitch_options; the dice's own pitch for what it deals, deal_off): the
# notes the sample plays moment by moment (notes.line) against what the other tracks you hear sound at that quarter
# bar, where its hits put them (its steps, trim, warp or tape speed, held or ringing, its delay's echoes). A note is
# worth, against each note sounding there in proportion to how much of what sounds it is (each track's notes share
# its level), IV of the interval between them: on it or a fifth, third or sixth from it good, a 9th or 11th fair, a
# semitone or a tritone from it bad; a note outside the key OUTK more. Frames count by how much stands out as notes
# in them, a little more on the beat (METER); a note held shorter than PASS seconds (a slide, a passing note) counts
# for its share of PASS. A quarter where nothing pitched sounds says nothing. Ranked (_ranked), the track's own pitch
# stays first unless another fits clearly better (STAY), a shift down goes a little ahead of one up (DOWN: the tape
# shifts you choose are mostly down), and far shifts fall behind (FAR: an octave changes the sound, not the harmony).
# Before (to 2026-12): one triad or note stood for the whole sample, and only the shifts that moved it onto a chord of
# the key of the same kind within 5 semitones were offered, scored against each bar's notes summed: a melody squeezed
# into a triad, and most shifts never offered. Weights chosen on the pitch choices in the saved mashups
# (docs/plans/variants.md has the measures). Tried and left out: the other one-shots by the notes they sound at each
# quarter instead of all their notes over every bar with a hit (worse: 9 first choices of 20 against 11), and the
# per-chord-tone weights cycle_target uses (worse on every measure).
IV = np.array([1.0, -1.0, 0.4, 0.6, 0.6, 0.5, -0.4, 0.8, 0.4, 0.5, 0.4, -0.8])  # by semitones above (0..11)
OUTK = -0.15         # a note outside the key, on top
METER = (1.3, 1.1)   # a frame on the bar's first or third beat, on its second or fourth (else 1)
PASS = 0.1           # seconds: a note held shorter than this counts for its share of it
STAY = 0.1           # the track's own pitch (no area), ahead of an equal fit elsewhere
DOWN = 0.06          # a shift down, ahead of an equal one up (by ear: down sounds more natural)
FAR = 0.5            # taken off per octave of shift (by ear: a smaller shift wins a near tie)
FIT_FULL = 0.75      # shown as a full fit from this score up (a note on a triad's root scores about 0.77, its fifth 0.8)
DEAL_BY = 0.1        # the dice moves what it deals off its key's shift only when another fits this much better still


def _share(t):
    """A quarter bar of a line (a set of notes) -> (12,) how much of each note it sounds, summing to 1 (0 for none)."""
    v = np.zeros(12)
    if t:
        v[list(t)] = 1.0 / len(t)
    return v


def _cycle_harm(lines, n, every=1):
    """(Lq, 12): how much of each note sounds at each quarter bar of the cycle the lines make together with the
    scored track's (as _cycle_quarters): each track's notes share its level."""
    Lq = _cycle_len(lines, n, every)
    H = np.zeros((Lq, 12))
    for P, T, g in lines:
        V = np.array([_share(t) for t in T]).reshape(-1, 12)
        H += g * V[np.arange(Lq) % P]
    return H


def _quarter_target(state, n, skip=None, lib=None, con=None, every=1):
    """What each note is worth at each quarter bar of the scored track's loop (n bars, every `every`th time round:
    n * every bars), from what the other tracks you hear sound there, averaged over the turns of the cycle they all
    make: ((Q * n * every, 12), (Q * n * every,) the share of turns anything pitched sounds) or (None, None)."""
    lines, _, target = _cycle_lines(state, skip, lib, con)
    if not lines:
        return None, None
    per = Q * max(1, int(n)) * max(1, int(every or 1))
    H = _cycle_harm(lines, n, every)
    tot = H.sum(1)
    on = np.where(tot > 0)[0]
    if not len(on):
        return None, None
    V = (H[on] / tot[on, None]) @ np.array([[IV[(x - t) % 12] for x in range(12)] for t in range(12)])
    if target:
        V[:, [i for i in range(12) if (i - target[0]) % 12 not in _SCALE[target[1]]]] += OUTK
    W, have = np.zeros((per, 12)), np.zeros(per)
    np.add.at(W, on % per, V)
    np.add.at(have, on % per, 1)
    W /= np.maximum(have, 1)[:, None]
    return W, have / (len(H) // per)


def _shot_line(con, p, target, bpm):
    """A one-shot or pad track's sample as its hits play it over one turn of its loop: (P (F, 12) the notes of each
    frame where they sound without any area, w (F,) their weight, pos (F,) where each frame sounds in 16th steps of
    the turn (n * every bars)), its delay's echoes after it, each quieter by the feedback; or None. A stem part turned
    into a one-shot: its bars' tones, a beat a frame."""
    from .. import notes as NT
    n, every = max(1, int(p.get("n") or 1)), max(1, int(p.get("every") or 1))
    L, step = 16 * n * every, 15.0 / float(bpm or 100)
    steps = sorted(int(x) for x in (p["steps"] if p.get("steps") is not None else [0]) if int(x) < 16 * n)
    if not steps:
        return None
    sample = str(p.get("sample") or "")
    if sample.startswith("stem:"):
        got, lib = _shot_part(sample), library()
        if not got or got[0] not in lib or got[1]["stem"] not in PITCHED:
            return None
        m, part = lib[got[0]], got[1]
        ln, at = _line(m, part)
        M = _tone_masks(m)
        sh = int(round(got[2])) + int(p.get("off") or 0) + int(round(float(p.get("ct") or 0) / 100))
        T = max(1, int(round(Q * ln)))
        P, w = np.zeros((T, 12)), np.zeros(T)
        for q in range(T):
            bar = at((q + 0.5) / Q)
            if bar is not None and bar < len(M) and M[bar].any():
                P[q] = np.roll(np.asarray(M[bar], float) / M[bar].sum(), sh)
                w[q] = 1.0
        hop, rate = 60.0 / float(bpm or 100), 1.0  # (a frame: a beat of the mixer)
    else:
        r = _sample_row(con, sample)
        if r is None:
            return None
        got = NT.notes(con).get(sample)
        sh = _slot_shift(p, target, con) + (NT.crossed(got[1], got[2], p.get("ct")) if got else 0)
        ln_ = NT.line(sample, got[1] if got else None, core.CACHE)
        if ln_ is None or not len(ln_[1]) or not ln_[1].any():  # (unreadable: its notes summed, for as long as it lasts)
            prof = got[0] if got else np.maximum(np.array(json.loads(r["chroma"]) if r["chroma"] else [0.0] * 12, float), 0)
            if not np.any(prof):
                return None
            T = max(1, int(float(r.get("dur") or 1) / (NT.HOP / NT.SR)))
            ln_ = (np.tile(prof / prof.sum(), (T, 1)), np.ones(T), NT.HOP / NT.SR)
        P, w, hop = ln_
        P = np.roll(P, sh, axis=1)
        tr = p.get("trim") or [0, 1]
        if tr[1] - tr[0] > 0.005:
            i0 = int(float(tr[0]) * len(w))
            i1 = max(i0 + 1, int(float(tr[1]) * len(w)))
            P, w = P[i0:i1], w[i0:i1]
        rate = 2 ** ((_slot_shift(p, target, con) + float(p.get("ct") or 0) / 100) / 12)  # tape-style
        if p.get("warp"):  # (stretched to its beats, its pitch kept)
            rate = len(w) * hop / (float(p["warp"]) * 4 * step)
    if p.get("back"):
        P, w = P[::-1], w[::-1]
    # a note held shorter than PASS (as it plays) counts for its share of PASS
    dom, lead = P.argmax(1), P.max(1) > 0.5
    k = np.ones(len(w))
    i = 0
    while i < len(w):
        j = i + 1
        while j < len(w) and dom[j] == dom[i] and lead[j] == lead[i]:
            j += 1
        if lead[i] and PASS > 0:
            k[i:j] = min(1.0, (j - i) * hop / rate / PASS)
        i = j
    w = w * k
    per = hop / rate / step  # 16th steps a frame
    gate = {int(g): float(v) for g, v in (p.get("gate") or {}).items()}
    idx, pos = [], []
    for st in steps:
        if p.get("hold"):
            later = [x for x in steps if x > st]
            gap = (later[0] if later else 16 * n if every > 1 else steps[0] + 16 * n) - st
            f, m = np.arange(max(1, int(gap / per))), max(1, len(w))
            a0 = int(HOLD_FROM * m)  # (held through, round its loop: about the later two thirds of the piece again)
            f = np.where(f < m, f, a0 + (f - a0) % max(1, m - a0))
        else:
            f = np.arange(max(1, int(len(w) * gate.get(st, 1.0))))
        idx.append(f)
        pos.append((st + np.arange(len(f)) * per) % L)
    idx, pos = np.concatenate(idx), np.concatenate(pos)
    P, w = P[idx], w[idx]
    dly = float(p.get("dly") or 0) if p.get("dlyOn") is not False else 0.0
    if dly > 0:  # (its delay's echoes sound too, each quieter by the feedback)
        gap, fb = 16 * {"1/4": 1 / 4, "1/8": 1 / 8, "3/16": 3 / 16, "1/16": 1 / 16}.get(p.get("dt") or "1/8", 1 / 8), \
            min(0.95, float(p.get("fb") if p.get("fb") is not None else 0.35))
        e = [(k, dly * fb ** (k - 1)) for k in range(1, 9) if dly * fb ** (k - 1) >= 0.05]
        P = np.concatenate([P] + [P for _ in e])
        w = np.concatenate([w] + [w * g for _, g in e])
        pos = np.concatenate([pos] + [(pos + k * gap) % L for k, _ in e])
    return P, w, pos


def shift_fits(state, slot, cand, a=None, b=None, con=None, p=None):
    """How well a one-shot or pad track's sample fits the other tracks at each of cand semitones beyond where it plays
    now, over the steps [a, b) of a pass (all of it without): {semis: fit}, scored as TONE says, or None when nothing
    pitched sounds where it plays (or it plays nothing). p: the track as it would be (default: as in the state)."""
    con = con or _db()
    p = p if p is not None else (state.get("slots") or {}).get(slot) or {}
    n, every = max(1, int(p.get("n") or 1)), max(1, int(p.get("every") or 1))
    target = target_key(state)
    W, have = _quarter_target(state, n, skip=slot, con=con, every=every)
    if W is None:
        return None
    got = _shot_line(con, p, target, state.get("bpm") or 100)
    if got is None:
        return None
    P, w, pos = got
    if a is not None:
        k = pos % (16 * n)
        keep = (k >= a) & (k < b)
        P, w, pos = P[keep], w[keep], pos[keep]
    q = (pos // 4).astype(int) % len(W)
    sixteenth = np.floor(pos).astype(int) % 16
    w = w * np.where(sixteenth % 8 == 0, METER[0], np.where(sixteenth % 4 == 0, METER[1], 1.0)) * have[q]
    if not w.sum():
        return None
    B = W[q]
    by = np.array([(P * np.roll(B, -d, axis=1)).sum(1) @ w for d in range(12)]) / w.sum()
    return {int(d): float(by[d % 12]) for d in cand}


def _ranked(fits, cand):
    """{semis: fit} -> {semis: what it is ranked by}: the fit, the track's own pitch a little ahead (STAY), far shifts
    a little behind (FAR)."""
    return {d: fits[d] - FAR * abs(d) / 12 + (STAY if d == 0 else DOWN if d < 0 else 0.0) for d in cand
            if fits.get(d) is not None}


def deal_off(state, slot, part, span=7):
    """The offset a dealt one-shot or pad sample plays at: 0 (its key's shift) unless another shift within `span`
    fits the other tracks clearly better (DEAL_BY), moment by moment as pitch_options scores it: a filed key can be
    wrong, and a melody can sit better a fourth away. -> (off, {semis: fit} or None)."""
    try:
        cand = list(range(-span, span + 1))
        fits = shift_fits(state, slot, cand, p=dict(part, off=0, pr=None))
    except Exception as e:
        _warn("deal pitch", e)
        return 0, None
    if not fits:
        return 0, None
    r = _ranked(fits, cand)
    best = max(r, key=lambda d: (r[d], -abs(d)))
    return (best if r[best] >= r.get(0, -9) + DEAL_BY else 0), fits


def _pad_part(rows, k, n, semis, F, z, holds, cts=None):
    r = rows[k]
    return dict(stem="pad", sample=r["path"], sid=r["id"], artist=r["artist"] or "", title=r["title"] or "",
                sub=r["subtype"], cat=r["category"], dur=round(float(r["dur"]), 2), n=n, steps=[0], every=1, off=0,
                hold=True, fin=40, fout=350, semis=int(semis[k]), ct=int(cts[k]) if cts is not None else 0,
                key=(r["key"] + ("m" if r["scale"] == "minor" else "")) if r["key_from"] != "none" else None,
                fit=[round(float(v), 3) for v in F[k]],
                why=dict(fit=round(float(F[k].mean()), 3), taste=round(float(z[k]), 2), holds=bool(holds[k])))
