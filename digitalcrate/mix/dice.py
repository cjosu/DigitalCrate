"""Learning what you like and dealing a part: the score, its weights, the candidates, pick() and alts()."""
import json
import time

import numpy as np

from .. import basscond
from ..reco import log as RL
from . import core
from .core import _db, DRUM_ROLES, FEATURES, MULTS, PITCHED, ROLES, STRETCH, W0, _warn, fav_songs
from .prep import library
from .render import half_bar, src_bars
from .keys import _act_all, _chroma, _fit, key_semis, part_fit, _parts, _role, _semis, still, target_key, tune_ct
from .cycles import _heard, _named, stem_target
from .deals import _deal_ctx, _fill, _item, POLICY


# ---------------------------------------------------------------- learning what you like

_EMB = {}


def _emb(tid, stem):
    f = core.DIR / f"t{tid}" / "emb.npy"
    try:
        version = f.stat().st_mtime_ns
    except FileNotFoundError:
        return np.zeros(512, np.float32)
    entry = _EMB.get(f)
    if entry is None or entry[0] != version:
        entry = _EMB[f] = (version, np.load(f).astype(np.float32))
    i = ROLES.index(stem)
    e = entry[1][i] if i < len(entry[1]) else np.zeros(512, np.float32)
    return e / (np.linalg.norm(e) + 1e-9)


def _taste(con):
    """Per stem: the centre of the sounds you liked and of those you didn't (weighted), from the events."""
    from ..reco.models.mashup import sound_centroids
    return sound_centroids(con, _emb)


def rated(con=None):
    """How many logged Mashup events there are (what the page counts as ratings)."""
    con = con or _db()
    return con.execute("SELECT COUNT(*) FROM stem_events WHERE x IS NOT NULL").fetchone()[0]


def weights(con=None):
    """(weights, how many ratings they're learned from). The starting guesses until there are a dozen ratings, then a
    ridge logistic regression pulled toward the guesses (so a few ratings nudge, many decide). The dice used these
    until the switch-over; they are no better than chance out of sample (reco eval --task mashup_part: mashup.learned)
    and deal now only with the switch at mashup: old."""
    con = con or _db()
    rows = con.execute("SELECT x, y, w FROM stem_events WHERE x IS NOT NULL").fetchall()
    if len(rows) < 12:
        return W0.copy(), len(rows)
    X = np.array([(json.loads(r["x"]) + [0.0] * len(W0))[:len(W0)] for r in rows], float)  # older rows: fewer features
    y = np.array([r["y"] for r in rows], float)
    sw = np.array([r["w"] for r in rows], float)
    w, b, lam = W0.copy(), 0.0, 2.0
    for _ in range(400):
        p = 1 / (1 + np.exp(-(X @ w + b)))
        g = X.T @ (sw * (p - y)) / sw.sum() + lam * (w - W0) / len(rows)
        w -= 0.5 * g
        b -= 0.5 * float((sw * (p - y)).sum() / sw.sum())
    return np.maximum(w, 0), len(rows)  # every feature is "more is better": a negative weight would be noise


_SCORING = {}


def _sig(con, *tables):
    out = []
    for t in tables:
        try:
            out.append(tuple(con.execute(f"SELECT COUNT(*), MAX(rowid) FROM {t}").fetchone()))
        except Exception:
            out.append(None)
    return tuple(out)


def _rejections(con):
    """The parts you turned down (reco.rejected), re-read when the logs grow (or after ten minutes: they fade)."""
    from ..reco.rejected import Rejections
    key = _sig(con, "stem_events", "reco_outcomes")
    got = _SCORING.get("rej")
    if not got or got[0] != key or time.time() - got[1].now > 600:
        got = _SCORING["rej"] = (key, Rejections.load(con))
    return got[1]


def _loso(con):
    """'sound' (like - dislike centres) with each song's own events left out: (track, stem) -> value."""
    from ..reco.models.mashup import loso_sound
    key = _sig(con, "stem_events")
    got = _SCORING.get("loso")
    if not got or got[0] != key:
        got = _SCORING["loso"] = (key, loso_sound(con, lambda t, s: _emb(int(t), s)))
    return got[1]


def scoring(con=None):
    """How the dice scores a part, by the switch (reco.live, mashup: new | w0 | old) -> dict(w, taste, plus, policy).
    A part's score is w . x, x as features() computes it with `taste` (the 'sound' feature's centres, or a function
    (track, stem) -> sound), + the taste term - the penalty, plus(stem, track, bar0, n) -> (taste term, penalty), where
    there is one. The taste term orders the parts but stays out of the draw's score factor (pick()), so it reorders
    the deal without narrowing it:
      new   W0 . x (sound with the song's own events left out) + the shared taste of the stem's sound and song
            (reco.models.mashup.taste_only; until it is fitted, W0 alone) - the penalty for parts you turned down
      w0    W0 . x - the same penalty
      old   the learned weights (weights()), as before the switch-over"""
    from ..reco import live
    con = con or _db()
    mode = live.policy("mashup")
    if mode == "old":
        w, n = weights(con)
        return dict(w=w, taste=_taste(con), plus=None,
                    policy=dict(mashup="old", w=[round(float(v), 4) for v in w], rated=n))
    rj = _rejections(con)
    ch = None
    if mode == "new":
        live.fitted()  # (a refit in the background when the evidence changed; never waits)
        ch = live.chooser()
    w = np.asarray(ch._w if ch is not None else W0, float)
    taste = _loso(con) if mode == "new" else _taste(con)

    def plus(stem, track, bar0, n):  # -> (the taste term, the penalty)
        return (ch.linear(stem, track)[1] if ch is not None else 0.0), rj.penalty(track, stem, bar0, n)
    pol = dict(mashup=mode, fit=live.policy("stemfit"), w=[round(float(v), 4) for v in w], rated=rated(con), rejected=len(rj),
               sound="own song left out" if mode == "new" else "all events")
    if mode == "new":
        pol["taste"] = None if ch is None else dict(model="reco.taste", g={k: v for k, v in ch.about()["taste"].items()})
    return dict(w=w, taste=taste, plus=plus, policy=pol)


def best_k(m, bpm, stem):
    """How the song's bars map onto the mixer's (k of its bars per mixer bar): the mapping needing the least stretch.
    -> (k, ratio) or None when no mapping is within what the stem stretches well."""
    lo, hi = STRETCH[stem]
    opts = [(abs(np.log(m["bpm"] / (float(bpm) * k))), k) for k in MULTS]
    d, k = min(opts)
    r = m["bpm"] / (float(bpm) * k)
    return (k, r) if lo <= r <= hi else None


def features(stem, m, bar0, n, state, lib, taste, target, k=1, slot=None, others=None, tgt=None, off=0, ct=None, con=None,
             free_tempo=False):
    """[active, -|log stretch|, -|semitones|, harmony fit, like - dislike sound, still] of a candidate part here.
    tgt: stem_target() for this slot and length (worked out here when not given). off, ct: the semitones and cents a
    part already in the slot is played at (its takes, what is logged of it): shifted and fitted where it sounds; a
    fresh candidate has neither (it comes tuned to the others: tune_ct). A slot played backwards (its back, kept
    across deals) scores each part as it will sound there: its bars last first."""
    ns = src_bars(n, k)
    back = slot is not None and bool(((state.get("slots") or {}).get(slot) or {}).get("back"))
    act = float(_act_all(m, stem)[bar0:bar0 + ns].mean())
    ratio = m["bpm"] / (float(state.get("bpm") or m["bpm"]) * k)
    semis = 0 if stem in DRUM_ROLES else key_semis(m, target, bar0, ns)
    fits, off = [], int(off or 0)
    if stem in PITCHED and tgt is None:
        tgt = stem_target(state, n, slot, lib, con)
    heard_ = semis + off  # (where its named notes sound: a retune the short way past the others' grid moves them)
    if stem in PITCHED and ct is not None:
        from .. import notes as NT
        heard_ += _named(NT.song_tuning(con or _db()).get(int(m["track"])), ct, tgt[2] if tgt[0] == "new" else None)
    if stem in PITCHED and tgt[0] == "new":
        fits = [part_fit(m, bar0, n, heard_, k, tgt, back)] if tgt[1] is not None else []
    elif stem in PITCHED and others is not None:  # (the other pitched parts' chromas, worked out once by the caller)
        mine = _chroma(m, bar0, n, heard_, k)
        fits = [_fit(mine[::-1] if back else mine, c) for c in others]
    elif stem in PITCHED:
        ear = _heard(state)
        for sid, s, p in _parts(state, lib):
            if sid != slot and s in PITCHED and sid in ear:
                o = lib[int(p["track"])]
                mine = _chroma(m, bar0, n, heard_, k)
                theirs = _chroma(o, int(p["bar0"]), int(p["n"]), _semis(state, s, p, lib, target), float(p.get("k") or 1))
                fits.append(_fit(mine[::-1] if back else mine, theirs[::-1] if p.get("back") else theirs))
    if callable(taste):  # (track, stem) -> sound (scoring(): the song's own events left out)
        snd = float(taste(m["track"], stem))
    else:
        like, dis = taste.get(stem, (None, None))[::-1] if stem in taste else (None, None)
        e = _emb(m["track"], stem)
        snd = (float(e @ like) if like is not None else 0.0) - (float(e @ dis) if dis is not None else 0.0)
    st = still(m, bar0, n, k) if stem in ("bass", "other") else 0.5  # a moving vocal line is fine; drums have none
    x = [act, 0.0 if free_tempo else -abs(float(np.log(ratio))) - (0.05 if k != 1 else 0.0), -abs(semis + off),   # (free_tempo: a Vocal Chopper's, its tempo no matter)
         float(np.mean(fits)) if fits else 0.5, snd, st]
    return x, semis, ratio


def _candidates(stem, state, lib, taste, target, w, n, skip, only=None, any_tempo=False, slot=None, per=4, plus=None,
                off=0, ct=None, con=None, tgt=None, free_tempo=False):
    """Scored candidate parts: per song its four most active stretches (on 4-bar phrases), each also tried starting
    1-3 bars later when there's harmony to fit (the chords may line up better a bar or two on). plus(stem, track,
    bar0, n) -> (taste term, penalty), added to each part's score (scoring()).
    off, ct: the slot's own (its takes: alts). tgt: stem_target() for the slot, when already worked out.
    -> [(score, track, bar0, semis, x, k, score without the taste term)]"""
    ear = _heard(state)
    ctx = stem in PITCHED and any(sid != slot and s_ in PITCHED and sid in ear for sid, s_, _ in _parts(state, lib))
    cands = []
    if tgt is None and stem in PITCHED:
        tgt = stem_target(state, n, slot, lib, con)
    if tgt and tgt[0] == "new":  # the other one-shot and pad tracks are harmony to fit as well
        ctx = tgt[1] is not None
    others = [_chroma(lib[int(p["track"])], int(p["bar0"]), int(p["n"]), _semis(state, s, p, lib, target),
                      float(p.get("k") or 1))[::-1 if p.get("back") else 1]  # (played backwards: last bar first)
              for sid, s, p in _parts(state, lib)
              if sid != slot and s in PITCHED and sid in ear] if stem in PITCHED else None
    if callable(taste):  # one value a song and stem: asked once, not once a candidate
        ask, heard = taste, {}

        def taste(track, stem_):
            if (track, stem_) not in heard:
                heard[track, stem_] = ask(track, stem_)
            return heard[track, stem_]
    for tid, m in lib.items():
        if stem not in m["stems"] or tid in skip or (only is not None and tid != only):
            continue
        kr = (1, None) if free_tempo else best_k(m, state.get("bpm") or m["bpm"], stem)   # (a Vocal Chopper: its own bars, any tempo)
        if kr is None:
            if not any_tempo:
                continue
            kr = min(((abs(np.log(m["bpm"] / (float(state["bpm"]) * k))), k) for k in MULTS))[1], None
        k = kr[0]
        ns, nb = src_bars(n, k), len(m["bars"]) - 1
        if ns > nb:
            continue
        step = 4 if ns >= 4 else ns
        starts = np.arange(0, nb - ns + 1, step)
        A = _act_all(m, stem)
        if len(A) >= nb:  # every window's mean activity at once
            wins = list(zip(A[starts[:, None] + np.arange(ns)].mean(1).tolist(), starts.tolist()))
        else:
            wins = [(float(np.mean(m["act"][stem][b:b + ns])), b) for b in range(0, nb - ns + 1, step)]
        for a, b in sorted(wins, reverse=True)[:per]:
            if a < 0.45 and only is None:
                continue
            best = None
            for sh in (range(0, min(4, step)) if ctx else (0,)):
                if b + sh + ns > nb:
                    break
                x, semis, _ = features(stem, m, b + sh, n, state, lib, taste, target, k, slot, others, tgt, off, ct, con,
                                       free_tempo)
                sc = float(w @ np.array(x)) - 0.02 * sh  # the phrase start, unless a later bar clearly fits better
                t_ = 0.0
                if plus is not None:
                    t_, pen = plus(stem, tid, b + sh, n)
                    sc += t_ - pen
                if best is None or sc > best[0]:
                    best = (sc, tid, b + sh, semis, x, k, sc - t_)  # (the last: the score without the taste term)
            if best and not (stem == "vocals" and abs(best[3]) > 4 and only is None):
                cands.append(best)
    return cands


def pick(stem, state, avoid=(), n=None, rng=None, track=None, slot=None, rec=None, fav=False, free_tempo=False):
    """A part of this stem for a slot (slot: its id; the stem's name when left out): scored against what the other
    slots play, drawn from the best with some randomness. track: from this song (you chose it): its best-fitting
    bars, whatever its tempo.

    Exploring: the draw is over songs, not parts (each song's best part), from the best-scoring quarter of them, with a
    chance that falls off by rank more than by score (by score alone, five songs took two thirds of the deals out of 180). The
    songs this slot dealt lately (avoid, up to a quarter of what's on offer) sit out, so a run of deals moves through
    the library before any song comes back.

    rec: a dict to fill with what was on offer (for deal()): the context, each song's best part with its score and
    its exact chance of being drawn, the policy. fav: the dice deals from your favorites' songs only (fav_songs());
    None when none of them fits (never a song from the rest of the library)."""
    slot = slot or stem
    rng = rng or np.random.default_rng()
    lib, con = library(), _db()
    sco = scoring(con)
    w, taste, plus, n_rated = sco["w"], sco["taste"], sco["plus"], sco["policy"]["rated"]
    cur = (state.get("slots") or {}).get(slot) or {}
    n = int(n or cur.get("n") or 4)
    target = target_key(state, skip=slot, lib=lib)
    tgt = stem_target(state, n, slot, lib, con) if stem in PITCHED else None  # (worked out once: every pass shares it)
    if track is not None:
        cands = _candidates(stem, state, lib, taste, target, w, n, set(), only=int(track), any_tempo=True, slot=slot,
                            plus=plus, con=con, tgt=tgt, free_tempo=free_tempo)
    else:
        # a part from a song that's already playing in another slot wouldn't be recombining: only if nothing else fits
        playing = {int(p["track"]) for sid, _, p in _parts(state, lib) if sid != slot}
        out = set(lib) - fav_songs(con) if fav else set()  # (favorites only: the rest of the library sits out)
        offer = sum(stem in m["stems"] and t not in out for t, m in lib.items())
        avoid = [int(t) for t in avoid if isinstance(t, int) or (isinstance(t, str) and t.isdigit())][-max(2, offer // 4):]  # (a slot once a one-shot track remembers sample paths: not songs)
        cands = _candidates(stem, state, lib, taste, target, w, n, set(avoid) | playing | {cur.get("track")} | out,
                            slot=slot, plus=plus, con=con, tgt=tgt, free_tempo=free_tempo)
        relaxed = not cands
        if relaxed:
            cands = _candidates(stem, state, lib, taste, target, w, n, {cur.get("track")} | out, slot=slot, plus=plus,
                                con=con, tgt=tgt, free_tempo=free_tempo)
    if not cands:
        return None
    cands.sort(key=lambda c: -c[0])
    if track is not None:
        k_ = 0
        top = cands
    else:
        seen, songs = set(), []
        for c in cands:  # each song's best part
            if c[1] not in seen:
                seen.add(c[1])
                songs.append(c)
        top = songs[:max(8, len(songs) // 4)]
        # by rank, so the draw is wide; by score too, so a clearly worse part stays rare. The score here leaves the
        # taste term out: it orders the songs, but by score it would narrow the draw to a handful (five songs took
        # three quarters of 200 rolls with it in, against half without)
        sc_ = np.array([c[6] for c in top])
        p = np.exp(-np.arange(len(top)) / max(2.0, len(top) / 2.5)) * np.exp((sc_ - sc_.max()) / 0.7)
        k_ = int(rng.choice(len(top), p=p / p.sum()))
    if rec is not None:
        try:
            if track is not None:  # you chose the song: its best part, for certain
                pool, probs = top, np.r_[1.0, np.zeros(len(top) - 1)]
                draw = None
            else:  # the draw: over the top songs; the songs below them (and the songs that sat out) had no chance
                pool, probs = songs, np.r_[p / p.sum(), np.zeros(len(songs) - len(top))]
                draw = dict(over=len(top), rank_temp=max(2.0, len(top) / 2.5), score_temp=0.7,
                            score_factor="score without the taste term (draw)")
            ctx = _deal_ctx(state, slot, stem, n, target, lib)
            ctx.update(song=None if track is None else int(track), avoid=[] if track is not None else list(avoid),
                       playing=sorted(playing) if track is None else [], relaxed=bool(track is None and relaxed),
                       parts=len(cands), rank=k_, **({"fav": True} if fav and track is None else {}))
            _fill(rec, ctx, [dict(item=_item(stem, c[1], c[2], n), score=round(float(c[0]), 5), k=c[5],
                                  draw=round(float(c[6]), 5), semis=int(c[3]), x=[round(float(v), 4) for v in c[4]])
                             for c in pool], probs, k_,
                  dict(sco["policy"], model="stems.pick", version=POLICY, draw=draw))
        except Exception as e:  # a deal never fails over its record
            _warn("pick record", e)
            rec.clear()
    sc, tid, b, semis, x, k, _ = top[k_]
    m = lib[tid]
    part = dict(stem=stem, track=tid, bar0=b, n=n, k=k, off=0, artist=m["artist"], title=m["title"], semis=semis,
                bars=len(m["bars"]) - 1, why=dict(zip(FEATURES, [round(float(v), 3) for v in x])), score=round(sc, 3),
                rated=n_rated, of=len(cands))
    if stem in PITCHED:  # tuned to the other tracks
        part["ct"] = tune_ct(con, tid, tgt[2]) if tgt[0] == "new" else 0
    if stem == "bass":
        part["cond"] = basscond.VERSION
    return part


def alts(state, slot):
    """Other stretches of the same stem in the same song as the slot's part, best-fitting first (up to 8, the part
    playing among them): for stepping through a song's takes of a part."""
    lib, con = library(), _db()
    cur = (state.get("slots") or {}).get(slot) or {}
    if cur.get("track") is None or int(cur["track"]) not in lib:
        return []
    stem, tid, n = _role(slot, cur), int(cur["track"]), int(cur.get("n") or 4)
    sco = scoring(con)
    cands = _candidates(stem, state, lib, sco["taste"], target_key(state, skip=slot), sco["w"], n, set(), only=tid,
                        any_tempo=True, slot=slot, per=8, plus=sco["plus"], off=cur.get("off"),
                        ct=float(cur.get("ct") or 0) if stem in PITCHED else None, con=con)
    cands.sort(key=lambda c: -c[0])
    m = lib[tid]
    out = [dict(stem=stem, track=tid, bar0=b, n=n, k=k, semis=semis, artist=m["artist"], title=m["title"],
                bars=len(m["bars"]) - 1, why=dict(zip(FEATURES, [round(float(v), 3) for v in x])), score=round(sc, 3))
           for sc, _, b, semis, x, k, _ in cands]
    if not any(o["bar0"] == half_bar(cur["bar0"]) for o in out):
        out.insert(0, dict(stem=stem, track=tid, bar0=half_bar(cur["bar0"]), n=n, k=float(cur.get("k") or 1), artist=m["artist"],
                           title=m["title"], bars=len(m["bars"]) - 1))
    if stem == "bass":
        for part in out:
            part["cond"] = basscond.VERSION
    return out


def log(kind, state, stem=None, skip=None):
    """What you did. like / dislike / save: the whole combination (every slot). reroll: the slot's part thrown out
    within a few seconds (weak no). remove: you took it out. kept: it played a good while, or you locked it (weak yes).
    snap: a snapshot was taken with this part in it (weak yes). skip: parts (reco.log.part items) not to log, e.g. those
    a mix of this name was already saved with (a re-save is no new yes); each part is then logged once."""
    y, wgt = {"like": (1, 1.0), "dislike": (0, 1.0), "reroll": (0, 0.4), "kept": (1, 0.4), "lock": (1, 0.6),
              "save": (1, 1.2), "remove": (0, 0.6), "snap": (1, 0.6)}[kind]
    con, lib = _db(), library()
    taste, target = _taste(con), target_key(state)
    n = 0
    for sid, s, p in _parts(state, lib):  # stem: here a slot id (or, in older calls, the stem itself)
        if stem and sid != stem:
            continue
        if skip is not None:
            it = RL.part(p["track"], s, p["bar0"], p["n"])
            if it in skip:
                continue
            skip.add(it)
        x, _, _ = features(s, lib[int(p["track"])], int(p["bar0"]), int(p["n"]), state, lib, taste, target,
                           float(p.get("k") or 1), sid, off=p.get("off"),
                           ct=float(p.get("ct") or 0) if s in PITCHED else None, con=con)
        con.execute("INSERT INTO stem_events VALUES (?,?,?,?,?,?,?,?,?)",
                    (time.time(), kind, s, int(p["track"]), int(p["bar0"]), int(p["n"]), json.dumps(x), y, wgt))
        n += 1
    con.commit()
    return n
