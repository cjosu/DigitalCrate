"""What plays in each bar of the mixer's cycle: the slots' lines, the cycle's chords (cycle_target, stem_target)."""
import numpy as np

from .core import _db, PITCHED
from .prep import library
from .render import clean_cut, clean_pr, half_bar, parse_cut, _pr_at, src_bars
from .keys import (AVOID, CHORD, _chroma, CLASH, key_semis, LOOSE, OUT, parse_key, _parts, SCALE, _SCALE, _semis,
                   target_key, _tone_masks)

HOLD_FROM = 0.3  # a held hit goes round about the later part of its piece from here on (loopfind.seam_loop's loop start)


def stem_target(state, n, slot=None, lib=None, con=None):
    """How a stem part's fit is scored here (reco.live, stemfit) -> ("old",) or ("new", A, cents, W): A (n, 12) is what
    each note of a bar's chord is worth against what the other tracks play (a third for one of their chord tones, minus
    a third outside the key: cycle_target, over the cycle the tracks you hear make together, averaged onto these n
    bars), None with nothing pitched heard; cents their shared tuning (or None); W (n, 12) the worths a one-shot's
    notes are scored with (CHORD, SCALE, AVOID, OUT), for the notes the part's bars play (stemfit new; None with
    stemfit chords, the chord names alone, or nothing heard)."""
    from ..reco import live
    mode = live.policy("stemfit")
    if mode == "old":
        return ("old",)
    W, cents = _cycle_long(state, n, skip=slot, lib=lib, con=con)
    if W is None:
        return ("new", None, cents, None)
    n = max(1, int(n))
    return ("new", _fold((((W == CHORD) | (W == CLASH)) * 1.0 - (W == OUT) * 1.0) / 3.0, n), cents,
            _fold(W, n) if mode == "new" else None)


def _sample_row(con, path):
    """A sample's row by its path (id, path, key, scale, key_from, category, chroma, track_id, dur) or None (by the
    samples_path index: always as the table is now)."""
    cur = con.execute("SELECT id, path, key, scale, key_from, category, chroma, track_id, dur FROM samples WHERE path=?",
                      (path,))
    r = cur.fetchone()
    return None if r is None else dict(zip([d[0] for d in cur.description], r))


def cycle_harmony(state, n, lib=None):
    """The harmony the pitched slots make in each bar of an n-bar cycle: (n, 12) unit chromas, or None with none."""
    lib = library() if lib is None else lib
    target, ear = target_key(state), _heard(state)
    H = np.zeros((n, 12))
    for sid, stem, p in _parts(state, lib):
        if stem in PITCHED and sid in ear:
            c = _chroma(lib[int(p["track"])], int(p["bar0"]), int(p["n"]), _semis(state, stem, p, lib, target),
                        float(p.get("k") or 1))
            if len(c):
                H += c[np.arange(n) % len(c)]
    if not H.any():
        return None
    return H / (np.linalg.norm(H, axis=1, keepdims=True) + 1e-9)


def _sample_slots(state, skip=None):
    """[(slot id, part)] of the one-shot and pad tracks that hold a sample."""
    return [(sid, p) for sid, p in (state.get("slots") or {}).items()
            if p and p.get("sample") and not str(p["sample"]).startswith("stem:") and sid != skip]


def _slot_shift(p, target, con):
    """The semitones a one-shot or pad slot sounds at, as playback shifts it: its sample's filed key to the mixer's key
    now, plus its offset (its stored semis is the shift when it was dealt: stale once the key moved). The sample is
    looked up where the slot doesn't say; its stored semis where the key can't be known."""
    off = int(p.get("off") or 0)
    if "key" in p and "cat" in p:
        key, cat = p["key"], p["cat"]
    else:
        r = _sample_row(con, p["sample"])
        if r is None:
            return int(p.get("semis") or 0) + off
        key = (r["key"] + ("m" if r["scale"] == "minor" else "")) if r["key_from"] != "none" and r["key"] else None
        cat = r["category"]
    if not key or cat == "Percussion" or not target:
        return off
    k = parse_key(key)
    if k is None:
        return int(p.get("semis") or 0) + off
    return key_semis(dict(pc=k[0], scale=k[1]), target) + off


def _heard(state):
    """The slot ids you hear: not muted, and soloed when any slot is (the browser's rule: apply, BL.audible). Only these
    count as harmony for the others."""
    slots = state.get("slots") or {}
    solo = any(p and p.get("solo") for p in slots.values())
    return {sid for sid, p in slots.items() if p and not p.get("mute") and (not solo or p.get("solo"))}


Q = 4          # points a bar at which a track's harmony is read (the middle of each beat: half bars of a splice show)
CYCLE_CAP = 32  # bars: tracks whose loops line up only after longer than this are read over this many


def _line(m, p):
    """A part as it plays: (its loop's length in mixer bars, at(t) -> the song's bar t mixer bars in, None in a rest).
    A splice's pieces one after the other (backwards ones read backwards, stretched ones slower), as render plays them;
    else n * k of the song's bars from bar0 over n mixer bars."""
    nb = len(m["bars"]) - 1
    k = float(p.get("k") or 1)
    cut = clean_cut(p.get("cut"), nb) if p.get("cut") else ()
    if cut:
        segs, t0 = [], 0.0
        for b, ln, rv, st, reps in cut:
            d = ln * (1 if b is None else st) / k
            for _ in range(reps):
                segs.append((t0, d, b, ln, rv))
                t0 += d

        def at(t):
            for a, d, b, ln, rv in segs:
                if t < a + d:
                    if b is None:
                        return None
                    f = min(max((t - a) / d, 0.0), 1.0)
                    return min(int(b + ln * (1 - f if rv else f) - (1e-9 if rv else 0)), nb - 1)
            return None
        return t0, at
    n = max(1, int(p.get("n") or 4))
    ns = min(src_bars(n, k), nb)
    b0 = max(0, min(half_bar(p.get("bar0") or 0), nb - ns))
    return float(n), lambda t: min(int(b0 + t * ns / n), nb - 1)


def _shot_part(sample):
    """The part a stem one-shot plays ("stem:<track>:<stem>:<bar0>:<n>:<k>:<semis>:...[:<cut>~<xf>]") -> (track, part,
    semis it was rendered at), or None."""
    try:
        _, track, stem, bar0, n, k, semis, *rest = str(sample).split(":")
        more = rest[2] if len(rest) > 2 else ""
        part = dict(stem=stem, bar0=half_bar(bar0), n=int(n), k=float(k), cut=parse_cut(more.partition("~")[0]))
        return int(track), part, float(semis)
    except (ValueError, IndexError):
        return None


def _named(tq, cents, T):
    """The semitones a song's named notes sound away from where they're named, against the others' tuning T, once moved
    by `cents` beyond the whole semitones: a song at -45 raised 90 to the others' +45 sounds on its named notes (0); one
    at -45 lowered 10 to their +45 the short way sounds a semitone down (-1). Without a believed tuning, the cents round."""
    from .. import notes as NT
    if tq is None or tq[1] < NT.STEADY:
        return int(round(float(cents) / 100))
    return int(round((tq[0] + float(cents) - float(T or 0.0)) / 100))


def _cycle_lines(state, skip=None, lib=None, con=None):
    """The tracks you hear (but skip), each as it plays round its own loop: ([(its period in quarter bars, the tones
    at each quarter of it, its level)], the tuning the stem parts share or None, the mixer's key)."""
    from .. import notes as NT
    lib = library() if lib is None else lib
    con = con or _db()
    target = target_key(state, skip=skip)
    ear = _heard(state)
    known = NT.song_tuning(con)
    lines = []   # (its period in quarter bars, the tones at each quarter of it)
    parts, tune = [], []
    for sid, stem, p in _parts(state, lib):
        if stem not in PITCHED or sid == skip or sid not in ear:
            continue
        tq = known.get(int(p["track"]))
        parts.append((lib[int(p["track"])], p, _semis(state, stem, p, lib, target), tq, float(p.get("ct") or 0)))
        if tq is not None and tq[1] >= NT.STEADY:
            tune.append(tq[0] + float(p.get("ct") or 0))
    shots = []   # stem parts turned into one-shots: heard where their hits fall, at the shift stored with them
    for sid, p in (state.get("slots") or {}).items():
        if p and str(p.get("sample") or "").startswith("stem:") and sid != skip and sid in ear:
            got = _shot_part(p["sample"])
            if got and got[0] in lib and got[1]["stem"] in PITCHED:
                tq = known.get(got[0])
                c = 100 * (got[2] + int(p.get("off") or 0)) + float(p.get("ct") or 0)  # all it is moved by, in cents
                shots.append((lib[got[0]], got[1], c, tq, p))
                if tq is not None and tq[1] >= NT.STEADY:
                    tune.append(tq[0] + c)
    cents = None
    if tune:  # the circular mean: +45 and -45 cents are 10 apart, not 90
        z = np.exp(2j * np.pi * np.array(tune) / 100).mean()
        cents = float(np.angle(z) / (2 * np.pi) * 100)
    for m, p, semis, tq, ct in parts:
        ln, at = _line(m, p)
        M, P = _tone_masks(m), max(1, int(round(Q * ln)))
        # (a retune the short way past the others' grid lands a semitone off; an area's cents count as a retune does)
        sh = lambda r: semis + round(r) + _named(tq, ct + 100 * (r - round(r)), cents)
        pr = clean_pr(p.get("pr"), round(16 * ln), whole=True) if p.get("pr") else ()
        tones = []
        for q in range(P):  # (in a pitch area: moved as the render moves it, by the step in the middle of the beat)
            b, r = at((q + 0.5) / Q), _pr_at(pr, q * 4 + 2)
            tones.append(set() if b is None or b >= len(M) else {(int(i) + sh(r)) % 12 for i in np.where(M[b])[0]})
        if p.get("back"):  # (played backwards: the same beats, last first)
            tones.reverse()
        lines.append((P, tones, _gain(p)))
    for m, part, c, tq, p in shots:
        ln, at = _line(m, part)
        M, sh = _tone_masks(m), lambda r: round(r) + _named(tq, c + 100 * (r - round(r)), cents)  # (an area's cents: as a retune)
        pn, ev = max(1, int(p.get("n") or 1)), max(1, int(p.get("every") or 1))
        P = Q * pn * ev
        tones = [set() for _ in range(P)]
        tr = p.get("trim") or [0, 1]
        a, b = (float(tr[0]), float(tr[1])) if tr[1] - tr[0] > 0.005 else (0.0, 1.0)  # (the piece you trimmed it to)
        steps = sorted(int(s) for s in (p.get("steps") or []) if int(s) < 16 * pn)
        pr = clean_pr(p.get("pr"), 16 * pn)
        for s in steps:
            r = _pr_at(pr, s)  # (a hit plays at the pitch of the area it starts in, tape-style)
            rate = 2 ** ((int(p.get("off") or 0) + float(p.get("ct") or 0) / 100 + r) / 12)  # (played faster when raised)
            end = dur = max(1, int(round(Q * (b - a) * ln / rate)))
            if p.get("hold"):  # held: until the next hit, going round the later part of the piece (its loop) past its end
                nxt = [x for x in steps if x > s]
                end = (((nxt[0] if nxt else steps[0] + 16 * pn * ev) - s) * Q) // 16 or 1
            d0 = int(HOLD_FROM * dur)
            for d in range(end):
                dd = d if d < dur else d0 + (d - d0) % max(1, dur - d0)
                bar = at(a * ln + (dd + 0.5) / Q * rate)
                if bar is not None and bar < len(M):
                    tones[(s * Q // 16 + d) % P] |= {(int(i) + sh(r)) % 12 for i in np.where(M[bar])[0]}
        lines.append((P, tones, _gain(p)))
    got = NT.notes(con)
    for sid, p in _sample_slots(state, skip):
        if p["sample"] not in got or sid not in ear:
            continue
        g = got[p["sample"]]  # (on the notes it sounds: the key now, and a retune that crosses half a semitone)
        prof = np.roll(g[0], _slot_shift(p, target, con) + NT.crossed(g[1], g[2], p.get("ct")))
        loud = {int(i) for i in np.where(prof >= max(0.2, 0.5 * prof.max()))[0]} if prof.any() else set()
        pn, ev = max(1, int(p.get("n") or 1)), max(1, int(p.get("every") or 1))
        steps = [int(st) for st in (p["steps"] if p.get("steps") is not None else [0]) if int(st) < 16 * pn]
        if not steps:  # (no hits: it plays nothing)
            continue
        hit = set(range(pn * ev)) if p.get("hold") else {st // 16 for st in steps}
        pr = clean_pr(p.get("pr"), 16 * pn)
        if not pr:
            lines.append((Q * pn * ev, [loud if q // Q in hit else set() for q in range(Q * pn * ev)], _gain(p)))
            continue
        ct0 = float(p.get("ct") or 0)  # (an area's cents: named as a retune is, past half a semitone)
        by = lambda r: round(r) + NT.crossed(g[1], g[2], ct0 + 100 * (r - round(r))) - NT.crossed(g[1], g[2], ct0)
        moved = lambda r: {(i + by(r)) % 12 for i in loud}
        if p.get("hold"):  # (held through: each quarter at the area it sounds in, as playback re-pitches it there)
            T = [moved(_pr_at(pr, (q * 4 + 2) % (16 * pn))) for q in range(Q * pn * ev)]
        else:  # (a bar with hits: each hit at the area it starts in)
            per = {}
            for st in steps:
                per.setdefault(st // 16, set()).update(moved(_pr_at(pr, st)))
            T = [per.get(q // Q, set()) for q in range(Q * pn * ev)]
        lines.append((Q * pn * ev, T, _gain(p)))
    return lines, cents, target


def _cycle_len(lines, n, every=1):
    """The quarters of the cycle the lines make together with the scored track's (n bars, played every `every`th
    time): at most CYCLE_CAP bars, a multiple of n * every (_cycle_quarters and _cycle_harm: the same cycle)."""
    n, every = max(1, int(n)), max(1, int(every or 1))
    Lq = Q * n * every
    for P, *_ in lines:
        Lq = int(np.lcm(Lq, P))
        if Lq > Q * CYCLE_CAP:  # (a long cycle: read over the most whole turns of the scored track that fit the cap)
            return Q * n * every * max(1, CYCLE_CAP // (n * every))
    return Lq


def _cycle_quarters(lines, n, every=1):
    """The tones sounding at each quarter bar of the cycle the lines make together with the scored track's (n bars,
    played every `every`th time): at most CYCLE_CAP bars. -> [set] of Q * L quarters, L a multiple of n * every."""
    Lq = _cycle_len(lines, n, every)
    tones = [set() for _ in range(Lq)]
    for P, T, _ in lines:
        for g in range(Lq):
            tones[g] |= T[g % P]
    return tones


def _gain(p):
    """A track's level as the mixer plays it (its dB), for how much it counts in the harmony others are scored on."""
    try:
        return float(10 ** (min(12.0, float(p.get("db") or 0)) / 20))
    except (TypeError, ValueError):
        return 1.0


def _cycle_long(state, n, skip=None, lib=None, con=None, every=1):
    """What each note is worth in each bar of the cycle the tracks you hear make together: their loops of their own
    lengths (a stem part's bars or a splice's pieces, a one-shot's cycle and how often it comes, a pad held through),
    over the least common length that the scored track's cycle (n bars, played every `every`th time) also fits,
    at most CYCLE_CAP bars. -> ((L, 12) weights, L a multiple of n, or None; the tuning the stem parts share or None)."""
    lines, cents, target = _cycle_lines(state, skip, lib, con)
    quarters = _cycle_quarters(lines, n, every)
    tones = [set().union(*quarters[j:j + Q]) for j in range(0, len(quarters), Q)]
    if not any(tones):
        return None, None
    scale = {(target[0] + iv) % 12 for iv in _SCALE[target[1]]} if target else None
    W = np.zeros((len(tones), 12))
    for j, T in enumerate(tones):
        for i in range(12):
            if i in T:
                W[j, i] = CLASH if (i - 1) % 12 in T or (i + 1) % 12 in T else CHORD
            elif scale is None:
                W[j, i] = LOOSE
            elif i not in scale:
                W[j, i] = OUT
            else:
                W[j, i] = AVOID if (i - 1) % 12 in T else SCALE
    return W, cents


def _fold(X, n, every=1):
    """Long-cycle rows -> the scored track's n bars: each the mean of the long bars it sounds on (a note counts fully
    only if it is a chord tone every time it plays; with `every`, the turns it sits out don't count)."""
    every = max(1, int(every or 1))
    rows = [j for j in range(len(X)) if (j // n) % every == 0]
    return X[rows].reshape(-1, n, X.shape[1]).mean(0)


def _every(state, slot):
    p = ((state.get("slots") or {}).get(slot) or {}) if slot else {}
    return max(1, int(p.get("every") or 1)) if p.get("sample") else 1


def cycle_target(state, n, skip=None, lib=None, con=None, every=None):
    """What each note is worth in each bar of an n-bar cycle, from what the other tracks you hear play: (n, 12) weights,
    or None when nothing pitched is heard. A chord tone of the bar is worth 1 (the chords of the stem parts' own bars,
    shifted as the parts are; and the notes that stand out in the other one-shot and pad tracks), another note of the
    mixer's key a little, a note of the key a semitone above a chord tone nothing (it rubs), a note outside the key
    counts against; a chord tone a semitone from another (two tracks' chords that disagree) counts CLASH. Tracks of
    other lengths are read over the cycle they make together and averaged onto these n bars (_cycle_long). skip: the
    track being chosen for (its `every` is read from the state unless given).
    Also -> the tuning the pitched parts share, in cents off the grid (None when their songs' tuning isn't known)."""
    every = _every(state, skip) if every is None else every
    W, cents = _cycle_long(state, n, skip, lib, con, every)
    return (None if W is None else _fold(W, max(1, int(n)), every)), cents
