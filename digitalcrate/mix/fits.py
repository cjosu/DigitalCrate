"""What fits where for the page: info(), pitch_options(), the stem parts' area fits and top_fits()."""
import json

import numpy as np

from .. import basscond, songkeys
from .core import _db, FEATURES, NOTES, PITCHED, _warn
from .prep import library
from .groove import target
from .render import clean_pr, _pr_at, PR_MAX, _pr_n
from .keys import (_chord_rows, CLEAR_CHORDS, fit, FIT_MIX, _notes_rows, _part_key, _parts, _role, _semis, target_key,
                   _tone_masks, tune_ct)
from .cycles import _cycle_long, cycle_target, _heard, _line, _named, Q, _sample_row, _slot_shift, stem_target
from .deals import _deal_ctx, _fill, _item, POLICY
from .dice import _candidates, scoring
from .pitch import (_area_label, _chord_label, FIT_FULL, _fit_samples, _ranked, _sample_chord, shift_fits, _spelled,
                    _TRIADS)
from .samples import oneshot, pad, VOX_CATS


def info(state):
    """Per slot: the semitones it is shifted by (key shift + your offset). And the fit of the pitched parts playing.
    A bass, vocals or other part with pitch areas: pr, each area with the chord it plays there (the one its beats hold
    most, moved as the area moves it). Per slot its song's swing (None: not read, or none); and the groove the mixer
    follows (groove.target: {prof, swing, label, from})."""
    lib = library()
    tk = target_key(state, lib=lib)
    out, parts, con = {}, [], None
    for sid, s, p in _parts(state, lib):
        m = lib[int(p["track"])]
        sm = _semis(state, s, p, lib, tk)
        out[sid] = dict(semis=sm, src_bpm=m["bpm"], key=songkeys.name(*_part_key(m, p)),
                        swing=(m.get("groove") or {}).get("swing"))
        pr = clean_pr(p.get("pr"), round(16 * _line(m, p)[0]), whole=True) if s in PITCHED and p.get("pr") else []
        if pr:
            con = con or _db()
            sh = _stem_shift(con, state, sid, p, lib, tk, _cycle_long(state, int(p.get("n") or 4), sid, lib, con)[1])
            out[sid]["pr"] = []
            for a, b, x in pr:
                seen = [c for c in _stem_chords(m, p, a, b) if c]
                top = max(dict.fromkeys(seen), key=seen.count) if seen else None
                out[sid]["pr"].append(dict(a=a, b=b, semis=x, **_area_label(top and ((top[0] + sh) % 12, top[1]), x, tk)))
        if s in PITCHED:
            parts.append((m, int(p["bar0"]), int(p["n"]), sm, float(p.get("k") or 1)))
    fits = [fit(parts[i], parts[j]) for i in range(len(parts)) for j in range(i + 1, len(parts))]
    return dict(slots=out, fit=round(float(np.mean(fits)), 3) if fits else None,
                key=(NOTES[tk[0]] + ("m" if tk[1] == "minor" else "")) if tk else None, groove=target(state, lib))


def pitch_options(state, slot, a, b):
    """What the area [a, b) (16th steps of one pass) of a one-shot, vocal one-shot or pad track can be moved to: every
    shift from -PR_MAX to PR_MAX semitones, each with how well it would fit the other tracks where the area sounds
    (shift_fits: the sample's notes moment by moment against what sounds then; the bars' notes summed when nothing
    pitched sounds there), ranked by that fit with far shifts a little behind (_ranked), best first; each named by
    the chord or note the sample plays moved there (_sample_chord: a label only). -> {chord, kind, key, now, options:
    [{semis, chord, deg, fit}], bars, range}. Read only.
    A bass, vocals or other track: [a, b) are 16th steps of its loop as it plays (a splice's pieces one after the
    other); the chord is the one its beats in the area hold most (chords: all of them, in order, when it changes: they
    move together), and the fit is the stem fit the dice and the best-fits list use, over those beats."""
    con, target = _db(), target_key(state)
    p = (state.get("slots") or {}).get(slot) or {}
    lib = library() if p.get("track") is not None else {}
    stem = p.get("track") is not None and int(p["track"]) in lib and _role(slot, p) in PITCHED
    if stem:
        m = lib[int(p["track"])]
        L = max(1, int(round(16 * _line(m, p)[0])))
    else:
        n = max(1, int(p.get("n") or 1))
        L = 16 * n
    if stem:
        a, b = max(0, min(int(a), L - 1)), max(1, min(int(b), L))
        if b <= a:
            a, b = b - 1, a + 1
    else:  # (a one-shot or pad track: to a quarter of a step)
        a, b = sorted((max(0, min(_pr_n(a), L)), max(0, min(_pr_n(b), L))))
        if b <= a:
            a, b = (a, _pr_n(a + 0.25)) if a < L else (_pr_n(L - 0.25), L)
    pr = clean_pr(p.get("pr"), L, whole=stem)
    cover = {}
    for k in range(int(round(a * 4)), int(round(b * 4))):
        x = _pr_at(pr, k / 4)
        cover[x] = cover.get(x, 0) + 1
    now = max(cover.items(), key=lambda kv: kv[1])[0]
    if stem:
        tgt = stem_target(state, max(1, int(p.get("n") or 4)), slot, lib, con)
        sh = _stem_shift(con, state, slot, p, lib, target, tgt[2] if tgt[0] == "new" else None)
        seen = [c for c in _stem_chords(m, p, a, b) if c]
        names = list(dict.fromkeys(seen))
        top = max(names, key=seen.count) if names else None
        got = ((top[0] + sh) % 12, top[1], "chord") if top else None  # (where it plays without the area)
    else:
        got = _sample_chord(con, p, target) if p.get("sample") else None
    cand, shifted = list(range(-PR_MAX, PR_MAX + 1)), False
    if stem:
        bars = sorted(range(a // 16, (b - 1) // 16 + 1))
        fits = dict(zip(cand, _stem_area_fits(m, p, a, b, sh, cand, tgt)))
    else:
        steps = [int(x) for x in (p.get("steps") if p.get("steps") is not None else [0]) if int(x) < L]
        over = sorted(range(int(a // 16), int(-(-b // 16))))  # (the bars the area lies in)
        if p.get("hold"):
            bars = over
        else:
            bars = sorted({x // 16 for x in steps if a <= x < b}) or over
        fits = shift_fits(state, slot, cand, a, b, con) if p.get("sample") else None
        shifted = fits is not None
        if fits is None:  # (nothing pitched sounds where it plays: the bars' notes summed, as before)
            fits = dict(zip(cand, _area_fits(con, state, slot, p, n, cand, bars, target)))
    rank = _ranked(fits, cand)
    full = FIT_FULL if shifted else 1.0  # (the stem fit and the bars' summed fit are 0..1 already)
    # (ranked with the near shifts and the track's own pitch a little ahead, but shown as the fit itself: an octave up
    # fits as well as where it is)
    opts = [dict(semis=d, fit=round(min(1.0, max(0.0, fits[d] / full)), 3) if d in rank else None,
                 **_area_label(got, d, target)) for d in cand]
    opts.sort(key=lambda o: (-rank.get(o["semis"], 0.5), abs(o["semis"]), o["semis"] > 0))
    here = _area_label(got, now, target)
    out = dict(chord=here["chord"], deg=here["deg"], kind=got[2] if got else None,
               key=(_spelled(target[0], target) + ("m" if target[1] == "minor" else "")) if target else None,
               now=now, a=a, b=b, bars=[j + 1 for j in bars], options=opts, range=PR_MAX)
    if stem and len(names) > 1:
        out["chords"] = [_chord_label((r + sh + round(now)) % 12, mi, target)[0] for r, mi in names]
    return out


def _stem_chords(m, p, a, b):
    """The chord of each beat of the steps [a, b) of a stem part's loop as it plays (_line), as the song names it (its
    tone masks' triad where it names none), not shifted: [(root, minor) or None, ...]."""
    from ..songkeys import parse
    _, at = _line(m, p)
    names, M = m.get("chords") or [], _tone_masks(m)
    out = []
    for q in range(a // 4, (b + 3) // 4):
        bar, c = at((q + 0.5) / Q), None
        if bar is not None and bar < len(M):
            c = parse(names[bar]) if bar < len(names) else None
            if c is None and M[bar].sum() == 3:
                c = next(((r, mi) for r, mi in _TRIADS if all(M[bar][(r + iv) % 12] for iv in ((0, 3, 7) if mi else (0, 4, 7)))), None)
        out.append(c)
    return out


def _stem_shift(con, state, sid, p, lib, target, cents):
    """The semitones a stem part's named notes sound at: the key, your semitones, and cents that cross the others'
    grid (cents: the tuning the other parts share, as stem_target reads it)."""
    from .. import notes as NT
    return _semis(state, _role(sid, p), p, lib, target) + _named(NT.song_tuning(con).get(int(p["track"])),
                                                               float(p.get("ct") or 0), cents)


def _stem_area_fits(m, p, a, b, sh, cand, tgt):
    """The stem fit (part_fit: its chords, and with stemfit new the notes it plays, FIT_MIX of the way) of the beats of
    [a, b) moved by each of cand semitones beyond sh. None each without a target (nothing pitched heard, stemfit old)."""
    if tgt[0] != "new" or tgt[1] is None:
        return [None] * len(cand)
    ln, at = _line(m, p)
    A, W, nM = tgt[1], tgt[3], len(_tone_masks(m))
    P = max(1, int(round(Q * ln)))  # (backwards: beat q of the loop sounds as beat P - 1 - q, against what plays then)
    qs = [(at((q + 0.5) / Q), ((P - 1 - q if p.get("back") else q) // Q) % len(A)) for q in range(a // 4, (b + 3) // 4)]
    qs = [(i, j) for i, j in qs if i is not None and i < nM]
    if not qs:
        return [None] * len(cand)
    idx, rows = np.array([i for i, _ in qs]), np.array([j for _, j in qs])
    out = []
    for d in cand:
        f = _chord_rows(m, idx, sh + d, A[rows], sure=W is not None and CLEAR_CHORDS)
        g = _notes_rows(m, idx, sh + d, W[rows]) if W is not None else None
        out.append(f if g is None else float((1 - FIT_MIX) * f + FIT_MIX * g))
    return out


def _area_fits(con, state, slot, p, n, cand, bars, target):
    """The fit over these bars of the track's sample moved by each of cand semitones (as sample_fits fits it)."""
    sample = str(p.get("sample") or "")
    if sample.startswith("stem:"):
        got = _sample_chord(con, p, target)
        W, _ = cycle_target(state, n, skip=slot, con=con)
        if got is None or W is None:
            return [None if got is None else 0.5] * len(cand)
        tones = (0, 3, 7) if got[1] else (0, 4, 7)
        return [float(np.mean([np.clip(sum(W[j, (got[0] + d + iv) % 12] for iv in tones) / 3, 0, 1) for j in bars]))
                for d in cand]
    r = _sample_row(con, sample)
    if r is None:
        return [None] * len(cand)
    ch = np.array(json.loads(r["chroma"]) if r["chroma"] else [0.0] * 12, float).reshape(1, 12)
    ch /= np.linalg.norm(ch) + 1e-9
    sh = _slot_shift(p, target, con)
    F, _, _ = _fit_samples(con, state, n, [dict(r)] * len(cand), np.repeat(ch, len(cand), 0),
                           np.array([sh + d for d in cand]), slot, ct=[p.get("ct") or 0] * len(cand))
    return [float(F[i, bars].mean()) for i in range(len(cand))]


def top_fits(role, state, slot=None, n=None, top=12, rec=None, song=None):
    """The parts that fit the harmony playing best, in order (not a draw): for a stem track, each song's best-fitting
    bars; for a one-shot or pad track, library samples. Drums and Tops have no harmony: theirs are ranked by the
    overall score. -> [part with "fitp": 0..1]. rec: a dict to fill with the list as shown (a ranking: no chances)."""
    top = max(1, min(40, int(top or 12)))
    if role in ("oneshot", "vox", "pad"):
        cur = (state.get("slots") or {}).get(slot) or {}
        fn = pad if role == "pad" else oneshot
        nn = int(n or cur.get("n") or (4 if role == "pad" else 1))
        out = (oneshot(state, nn, top=top, song=song, slot=slot) if song and role in ("oneshot", "vox")
               else oneshot(state, nn, top=top, slot=slot, only=VOX_CATS) if role == "vox"
               else fn(state, nn, top=top, slot=slot)) or []
        for p in out:
            p["fitp"] = p["why"]["fit"]
        if rec is not None:
            try:
                _fill(rec, _deal_ctx(state, slot or role, role, nn, target_key(state)),
                      [dict(item=("sample", p["sample"]), score=p["fitp"], x=p["why"]) for p in out], None, None,
                      dict(model="stems.top_fits", version=POLICY, sort="fit"))
            except Exception as e:
                _warn("best list record", e)
                rec.clear()
        return out
    slot = slot or role
    lib, con = library(), _db()
    sco = scoring(con)
    w = sco["w"]
    cur = (state.get("slots") or {}).get(slot) or {}
    n = int(n or cur.get("n") or 4)
    target = target_key(state, skip=slot, lib=lib)
    playing = {int(p["track"]) for sid, _, p in _parts(state, lib) if sid != slot}
    tgt = stem_target(state, n, slot, lib, con) if role in PITCHED else None  # (worked out once)
    cands = _candidates(role, state, lib, sco["taste"], target, w, n, playing, slot=slot, plus=sco["plus"], con=con,
                        tgt=tgt)
    ear = _heard(state)
    pitched = role in PITCHED and (any(sid != slot and s_ in PITCHED and sid in ear for sid, s_, _ in _parts(state, lib))
                                   or tgt[0] == "new" and tgt[1] is not None)
    cands.sort(key=lambda c: -(c[4][3] if pitched else c[0]))
    seen, out = set(), []
    tgt = tgt or ("old",)
    for sc, tid, b, semis, x, k, _ in cands:
        if tid in seen:
            continue
        seen.add(tid)
        m = lib[tid]
        part = dict(stem=role, track=tid, bar0=b, n=n, k=k, off=0, artist=m["artist"], title=m["title"], semis=semis,
                    bars=len(m["bars"]) - 1, why=dict(zip(FEATURES, [round(float(v), 3) for v in x])), score=round(sc, 3),
                    fitp=round(float(x[3]), 3) if pitched else None,
                    ct=tune_ct(con, tid, tgt[2]) if tgt[0] == "new" else 0)
        if role == "bass":
            part["cond"] = basscond.VERSION
        out.append(part)
        if len(out) >= top:
            break
    if rec is not None:
        try:
            _fill(rec, _deal_ctx(state, slot, role, n, target, lib),
                  [dict(item=_item(role, q["track"], q["bar0"], n), score=q["score"], k=q["k"], fitp=q["fitp"],
                        x=[q["why"][f] for f in FEATURES]) for q in out], None, None,
                  dict(sco["policy"], model="stems.top_fits", version=POLICY, sort="fit" if pitched else "score"))
        except Exception as e:
            _warn("best list record", e)
            rec.clear()
    return out
