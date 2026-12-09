"""One-shot and pad tracks: the sample pools and dealing a sample that fits (oneshot(), pad(), sample_fits())."""
import json

import numpy as np

from .core import _db, _warn, fav_samples
from .render import clean_pr, _pr_at
from .keys import FIT_W, key_semis, parse_key, target_key
from .cycles import _sample_row, _sample_slots, _slot_shift
from .deals import _deal_ctx, _fill, POLICY, SHOWN
from .pitch import _area_label, deal_off, _fit_samples, _pad_part, _sample_chord


# ---------------------------------------------------------------- one-shots
# A one-shot slot plays a library sample (a vocal chop, a short phrase, a stab) at chosen steps of a cycle of bars,
# instead of looping a stem. The sample is shifted to the mixer's key by the browser (the conform endpoint), so here
# it only has to be chosen: by how well its notes sit on the chords of some bar, and by your taste model's score.

_OS = {"n": -1}
_GEN = [0]  # bumped by samples_changed()


def samples_changed():
    """Forget the sample pools (_oneshots, _pads): for a change to rows in place (a recategorise moves a sample and
    changes its category, the number of rows the same)."""
    _GEN[0] += 1


def _samples_key(con):
    """What the sample pools are kept against: the database, its rows (sets._stamp: count, newest, and the moves recat
    records, so a move by another process counts too) and _GEN."""
    from ..sets import _stamp
    return (con.execute("PRAGMA database_list").fetchone()[2], *_stamp(con), _GEN[0])


def _oneshots(con):
    n = _samples_key(con)
    if _OS["n"] != n:
        rows = con.execute(r"""SELECT s.id, s.path, s.category, s.subtype, s.kind, s.dur, s.key, s.scale, s.key_from,
                               s.chroma, s.track_id, t.artist, t.title FROM samples s JOIN tracks t ON t.id = s.track_id
                               WHERE s.parent_id IS NULL AND s.path NOT LIKE '\_Reference%' ESCAPE '\'
                               AND s.chroma IS NOT NULL AND (s.kind = 'oneshot'
                               OR (s.category IN ('Vocals', 'Vocal Atmospheres') AND s.dur <= 8))""").fetchall()
        ch = np.array([json.loads(r["chroma"]) for r in rows], float).reshape(len(rows), 12)
        ch /= np.linalg.norm(ch, axis=1, keepdims=True) + 1e-9
        _OS.update(n=n, rows=[dict(r) for r in rows], ch=ch)
    return _OS


def _with_song(con, O, sample, song):
    """The one-shot pool plus samples it leaves out: every sample cut from `sample`'s song (song: for "more from this
    song"), or just `sample` (one you chose yourself). -> (rows, their chromas)"""
    have = {r["path"] for r in O["rows"]}
    me = _sample_row(con, sample)
    if me is None:
        return O["rows"], O["ch"]
    where = "s.track_id = ? AND s.kind != 'loop'" if song else "s.id = ?"  # (by indexed columns, not by path)
    more = [dict(r) for r in con.execute(rf"""SELECT s.id, s.path, s.category, s.subtype, s.kind, s.dur, s.key, s.scale,
                s.key_from, s.chroma, s.track_id, t.artist, t.title FROM samples s JOIN tracks t ON t.id = s.track_id
                WHERE s.parent_id IS NULL AND s.path NOT LIKE '\_Reference%' ESCAPE '\' AND s.chroma IS NOT NULL
                AND {where}""", (me["track_id"] if song else me["id"],)) if r["path"] not in have]
    if not more:
        return O["rows"], O["ch"]
    c = np.array([json.loads(r["chroma"]) for r in more], float).reshape(len(more), 12)
    c /= np.linalg.norm(c, axis=1, keepdims=True) + 1e-9
    return O["rows"] + more, (np.vstack([O["ch"], c]) if len(O["rows"]) else c)


# Since POLICY 9 the draw is over songs, as the stem dice's: each song offers its best sample, the best DRAW_SONGS
# songs are in it, by rank (DRAW_SONG_RANK), and the songs dealt lately on any one-shot, vocal-shot or pad track sit
# out (up to a quarter of the songs on offer). Drawn over samples, 362 rolls came from 133 songs, ten of them a
# quarter of the rolls: a song's many cuts of one choir or piano sound alike (the user, 2026-11-30).
DRAW_SONGS, DRAW_SONG_RANK = 200, 60.0


def _song_draw(rng, cand, score, rows, avoid):
    """The dice over songs: cand (sample indices) by score, each song's best sample, the best DRAW_SONGS songs drawn
    by rank; songs of the samples in avoid sit out (the latest, up to a quarter of the songs on offer; all of them
    back if nothing else is left). -> (pool: each song's best sample, best first, then every other candidate;
    chances for the pool; the drawn sample)"""
    order = cand[np.argsort(-score[cand], kind="stable")]
    song = lambda i: ("p", rows[i]["path"]) if rows[i].get("track_id") is None else rows[i]["track_id"]
    firsts, seen = [], set()
    for i in order:
        t = song(int(i))
        if t not in seen:
            seen.add(t)
            firsts.append(int(i))
    by_path = {r["path"]: song(j) for j, r in enumerate(rows)}
    out = []
    for a in reversed(list(avoid)):  # (newest last in the page's list)
        t = by_path.get(a)
        if t is not None and t not in out:
            out.append(t)
    out = set(out[:max(1, len(firsts) // 4)])
    pool = [i for i in firsts if song(i) not in out] or firsts
    top = pool[:DRAW_SONGS]
    p = np.exp(-np.arange(len(top)) / DRAW_SONG_RANK)
    p /= p.sum()
    k = int(rng.choice(top, p=p))
    inpool = set(top)
    rest = [int(i) for i in order if int(i) not in inpool]
    return top + rest, list(p) + [0.0] * len(rest), k


def _fit_where_played(F, cur, n, bar, long):
    """One fit a sample from its fit to each bar (F: samples x n). A track that has hits placed keeps them when its
    sample changes, so a sample is judged where those hits would sound: each hit's bars, by how long the sample (long:
    seconds at the pitch it plays at, per sample) sounds in each. A track without hits yet: its best bar (the first
    hit goes there). Without this, a 16-bar cycle gave almost any single note a bar it fits, and so 100%."""
    hits = sorted({int(x) for x in (cur or {}).get("steps") or [] if 0 <= int(x) < 16 * n}) if (cur or {}).get("sample") else []
    if not hits:
        return F.max(1)
    L = np.minimum(np.maximum(np.asarray(long, float) / bar, 1 / 16), n)[:, None]  # (in bars; a 16th at least)
    j = np.arange(n)[None, :]
    cover = np.zeros(F.shape)
    for h in hits:
        a = h / 16.0
        for a0 in (a, a - n):  # (and what rings past the end of the cycle, at its start)
            cover += np.clip(np.minimum(a0 + L, j + 1) - np.maximum(a0, j), 0, 1)
    return (F * cover).sum(1) / (cover.sum(1) + 1e-9)


def _sample_semis(rows, target, perc=True):
    """Each sample's shift to the target key (0 with no key, or for a sample without one; perc False: drum hits too)."""
    semis = np.zeros(len(rows), int)
    if target:
        for i, r in enumerate(rows):
            pk = parse_key(r["key"])  # (the library files Eb, Ab, Bb flat: NOTES alone left them unshifted)
            if r["key_from"] != "none" and pk and (perc or r["category"] != "Percussion"):
                semis[i] = key_semis(dict(pc=pk[0], scale=r["scale"] or "major"), target)
    return semis


def _taste_z(con, rows):
    """-> (your taste scores as z-scores, capped at 2 either way, the paths you disliked last). The scores as last
    fitted: a click never waits for a refit (that takes seconds)."""
    try:
        from ..taste import cached_scores
        sc = cached_scores() or {}
        bad = {r[0] for r in con.execute("SELECT path FROM events WHERE type='dislike' GROUP BY path "
                                         "HAVING MAX(ts) = MAX(CASE WHEN value = 1 THEN ts END)")}
    except Exception:
        sc, bad = {}, set()
    t = np.array([sc.get(r["path"], np.nan) for r in rows], float)
    z = (t - np.nanmean(t)) / (np.nanstd(t) + 1e-9) if np.isfinite(t).any() else np.zeros(len(rows))
    # (your favorites score far above the rest: capped, or they'd be all you get)
    return np.clip(np.nan_to_num(z), -2, 2), bad


def oneshot(state, n=1, avoid=(), rng=None, path=None, top=0, rec=None, slot=None, song=None, only=None, fav=False):
    """A library sample for a one-shot slot with a cycle of n bars: drawn from the best by fit + taste (or `path`:
    the one you chose). Comes with the bar it fits best (its first hit goes there) and its fit to every bar.
    The fit is taken where the slot's own hits are when it has some (_fit_where_played), else at the best bar.
    rec: a dict to fill with what was on offer (deal()). song (with top): a sample's path: list the other samples cut
    from its song instead, best fit first. only: the categories the dice may deal (a vocal one-shot track: VOX_CATS).
    fav: the dice deals your favorite samples only (fav_samples()); None when none of them fits."""
    rng = rng or np.random.default_rng()
    con = _db()
    O = _oneshots(con)
    rows, ch = O["rows"], O["ch"]
    if song or (path is not None and not any(r["path"] == path for r in rows)):
        rows, ch = _with_song(con, O, song or path, bool(song))
    if not rows:
        return None
    n = max(1, int(n or 1))
    bar = 240.0 / float(state.get("bpm") or 100)
    target = target_key(state)
    semis = _sample_semis(rows, target, perc=False)
    F, cts, fmode = _fit_samples(con, state, n, rows, ch, semis, slot)
    z, bad = _taste_z(con, rows)
    best = F.argmax(1)
    fitv = _fit_where_played(F, (state.get("slots") or {}).get(slot), n, bar,
                             np.array([r["dur"] for r in rows], float) * 2.0 ** (-semis / 12.0))
    score = FIT_W[fmode] * fitv + 0.35 * z
    if path is not None:
        idx = [i for i, r in enumerate(rows) if r["path"] == path]
        if not idx:
            return None
        k = idx[0]
    else:
        # the dice goes by harmony, so it leaves single drum hits out (you can still choose one yourself)
        # (shifting to the key is tape-style, so it changes the length: down a tritone is 41% longer)
        long = np.array([r["dur"] for r in rows]) * 2.0 ** (-semis / 12.0)
        favs = fav_samples(con) if fav else None
        ok = np.array([long[i] <= 2 * bar + 0.05 and r["path"] not in bad
                       and r["category"] != "Percussion" and r["kind"] != "loop"
                       and (only is None or r["category"] in only) and (favs is None or r["path"] in favs)
                       for i, r in enumerate(rows)])  # a loop isn't a hit
        ok = _not_lately(ok, rows, avoid, fav)
        if not ok.any():
            return None
        cand = np.where(ok)[0]
        if not top:
            pool, probs, k = _song_draw(rng, cand, score, rows, avoid)
    if rec is not None and not top:
        if path is not None:
            _sample_rec(rec, "oneshot", state, slot, n, target, rows, [k], [1.0], 0, score, fitv, z, semis,
                        dict(model="stems.oneshot", version=POLICY, score=f"{FIT_W[fmode]:g} fit + 0.35 taste", fit=fmode, draw=None))
        else:
            _sample_rec(rec, "oneshot", state, slot, n, target, rows, pool, probs, pool.index(k), score, fitv, z, semis,
                        dict(model="stems.oneshot", version=POLICY, score=f"{FIT_W[fmode]:g} fit + 0.35 taste", fit=fmode,
                             draw=dict(songs=DRAW_SONGS, rank_temp=DRAW_SONG_RANK)),
                        dict(avoid=len(avoid), excluded=int(len(rows) - len(cand)), **({"fav": True} if fav else {})))
    def part(k):
        r = rows[k]
        return dict(stem="oneshot", sample=r["path"], sid=r["id"], artist=r["artist"] or "", title=r["title"] or "",
                    sub=r["subtype"], cat=r["category"], dur=round(float(r["dur"]), 2), n=n, steps=[int(best[k]) * 16], every=1,
                    off=0, semis=int(semis[k]), ct=int(cts[k]),
                    key=(r["key"] + ("m" if r["scale"] == "minor" else "")) if r["key_from"] != "none" else None,
                    fit=[round(float(v), 3) for v in F[k]],
                    why=dict(fit=round(float(fitv[k]), 3), taste=round(float(z[k]), 2)))
    if top and song:  # the rest of that sample's song, whatever its length (you asked for the song)
        tid = next((r["track_id"] for r in rows if r["path"] == song), None)
        cand = np.array([i for i, r in enumerate(rows) if tid is not None and r["track_id"] == tid and r["path"] != song], int)
    if top:  # the best fits, in order (top_fits)
        return [part(int(i)) for i in cand[np.lexsort((-z[cand], -np.round(fitv[cand], 2)))[:top]]]  # (equal fits: your taste first)
    return part(k) if path is not None else _dealt_off(state, slot, part(k))


# ---------------------------------------------------------------- pad tracks
# A pad track holds a library pad (a held chord, strings, a vocal bed) under the cycle: the same machinery as a one-shot
# slot, with "hold" on: a hit sustains until the next one, on the sample's seamless loop where it has one, else
# on a crossfaded loop of the piece (loopfind.seam_loop).

VOX_CATS = ("Vocals", "Vocal Atmospheres")  # what a vocal one-shot track is dealt
PAD_CATS = ("Pads & Atmospheres", "Strings & Orchestral", "Vocal Atmospheres")
_PADS = dict(n=-1, rows=[], ch=None)


def _pads(con):
    n = _samples_key(con)
    if _PADS["n"] != n:
        cols = {r[1] for r in con.execute("PRAGMA table_info(samples)")}
        loop = "s.loop_q" if "loop_q" in cols else "NULL"
        rows = con.execute(rf"""SELECT s.id, s.path, s.category, s.subtype, s.kind, s.dur, s.key, s.scale, s.key_from,
                                s.chroma, s.track_id, {loop} loop_q, t.artist, t.title FROM samples s JOIN tracks t ON t.id = s.track_id
                                WHERE s.parent_id IS NULL AND s.path NOT LIKE '\_Reference%' ESCAPE '\'
                                AND s.chroma IS NOT NULL AND s.dur >= 1.5
                                AND s.category IN ({','.join('?' * len(PAD_CATS))})""", PAD_CATS).fetchall()
        ch = np.array([json.loads(r["chroma"]) for r in rows], float).reshape(len(rows), 12)
        ch /= np.linalg.norm(ch, axis=1, keepdims=True) + 1e-9
        _PADS.update(n=n, rows=[dict(r) for r in rows], ch=ch)
    return _PADS


def pad(state, n=4, avoid=(), rng=None, path=None, top=0, rec=None, slot=None, fav=False):
    """A library pad for a pad track with a cycle of n bars: drawn from the best by how well its notes sit on the
    harmony of every bar of the cycle (it sounds through all of them), your taste, and whether it can be held
    seamlessly. Or `path`: the one you chose. It starts as one held hit at the top of the cycle. fav: your favorite
    samples only (fav_samples()); None when none of them is a pad."""
    rng = rng or np.random.default_rng()
    con = _db()
    P = _pads(con)
    rows, ch = P["rows"], P["ch"]
    if not rows:
        return None
    n = max(1, int(n or 4))
    target = target_key(state)
    semis = _sample_semis(rows, target)
    F, cts, fmode = _fit_samples(con, state, n, rows, ch, semis, slot)
    z, bad = _taste_z(con, rows)
    holds = np.array([r["loop_q"] is not None for r in rows], float)
    own = np.array([r["category"] == "Pads & Atmospheres" for r in rows], float)  # (strings outnumber pads 3 to 1)
    score = FIT_W[fmode] * F.mean(1) + 0.35 * z + 0.3 * holds + 0.15 * own - 0.15 * np.abs(semis) / 6
    if path is not None:
        idx = [i for i, r in enumerate(rows) if r["path"] == path]
        if not idx:
            return None
        k = idx[0]
    else:
        favs = fav_samples(con) if fav else None
        ok = _not_lately(np.array([r["path"] not in bad and (favs is None or r["path"] in favs) for r in rows], bool),
                         rows, avoid, fav)
        if not ok.any():
            return None
        cand = np.where(ok)[0]
        if top:  # the best fits, in order (top_fits)
            return [_pad_part(rows, int(i), n, semis, F, z, holds, cts) for i in cand[np.argsort(-F.mean(1)[cand])[:top]]]
        pool, probs, k = _song_draw(rng, cand, score, rows, avoid)
    if rec is not None:
        pol = dict(model="stems.pad", version=POLICY, fit=fmode,
                   score=f"{FIT_W[fmode]:g} fit + 0.35 taste + 0.3 holds + 0.15 pad - 0.15 |semis|/6")
        if path is not None:
            _sample_rec(rec, "pad", state, slot, n, target, rows, [k], [1.0], 0, score, F.mean(1), z, semis,
                        dict(pol, draw=None))
        else:
            _sample_rec(rec, "pad", state, slot, n, target, rows, pool, probs, pool.index(k), score, F.mean(1),
                        z, semis, dict(pol, draw=dict(songs=DRAW_SONGS, rank_temp=DRAW_SONG_RANK)),
                        dict(avoid=len(avoid), excluded=int(len(rows) - len(cand)), **({"fav": True} if fav else {})))
    out = _pad_part(rows, k, n, semis, F, z, holds, cts)
    return out if path is not None else _dealt_off(state, slot, out)


def _not_lately(ok, rows, avoid, fav):
    """ok without the samples dealt lately (avoid). Favorites only, a handful: when that leaves none, they come back
    (a few rolls would otherwise use them all up)."""
    aset = set(avoid)
    out = ok & np.array([r["path"] not in aset for r in rows], bool)
    return ok if fav and not out.any() else out


def _dealt_off(state, slot, part):
    """A sample the dice dealt, at the offset that fits best where its hits will play (deal_off: the track's hits
    when it has some, as the page keeps them): its off, and why.off when it moved."""
    cur = ((state.get("slots") or {}).get(slot) or {}) if slot else {}
    p = dict(part)
    if cur.get("sample") and cur.get("steps"):
        p.update(steps=list(cur["steps"]), every=cur.get("every") or 1)
    off, _ = deal_off(state, slot, p)
    if off:
        part["off"] = off
        part.setdefault("why", {})["off"] = off
    return part


def _sample_rec(rec, role, state, slot, n, target, rows, pool, probs, chosen, score, fit, z, semis, policy, extra=None):
    """rec <- a one-shot or pad deal: the samples in pool (best first) with their chances."""
    try:
        ctx = _deal_ctx(state, slot or role, role, n, target)
        ctx.update(extra or {}, sample=rows[pool[chosen]]["path"] if policy.get("draw") is None else None)
        P = [dict(item=("sample", rows[i]["path"]), score=round(float(score[i]), 5), semis=int(semis[i]),
                  x=dict(fit=round(float(fit[i]), 4), taste=round(float(z[i]), 3))) if j < SHOWN or j == chosen else None
             for j, i in enumerate(pool)]  # (only the shown ones and the chosen are built: the rest count, with their chance)
        _fill(rec, ctx, P, probs, chosen, policy)
    except Exception as e:
        _warn(f"{role} record", e)
        rec.clear()


def sample_fits(state):
    """Every one-shot and pad track's fit to each bar of its cycle as things are now, and the semitones its sample is
    shifted by to the key now (conform's shift, before the track's own offset): what it plays, for the browser to show
    after a key change, a mute or a new part elsewhere. Read only: nothing is dealt or logged. -> {slot id: dict}"""
    con, target, out = _db(), target_key(state), {}
    for sid, p in _sample_slots(state):
        r = _sample_row(con, p["sample"])
        if r is None:
            continue
        ch = np.array(json.loads(r["chroma"]) if r["chroma"] else [0.0] * 12, float).reshape(1, 12)
        ch /= np.linalg.norm(ch) + 1e-9
        off = int(p.get("off") or 0)
        sh = _slot_shift(p, target, con)  # (with its offset: the notes where they sound)
        n = max(1, int(p.get("n") or 1))
        pr = clean_pr(p.get("pr"), 16 * n)
        rs = sorted({0} | {x[2] for x in pr})  # (an area at another pitch: fitted there; its cents as a retune)
        F, _, _ = _fit_samples(con, state, n, [dict(r)] * len(rs), np.repeat(ch, len(rs), 0),
                               np.array([sh + round(x) for x in rs]), sid,
                               ct=[float(p.get("ct") or 0) + 100 * (x - round(x)) for x in rs])
        fit = []
        for j in range(n):  # (a bar: at the pitch most of it plays at)
            cover = [sum(_pr_at(pr, j * 16 + t / 4) == x for t in range(64)) for x in rs]  # (by quarter steps: an area can be that fine)
            fit.append(round(float(F[int(np.argmax(cover)), j]), 3))
        out[sid] = dict(n=n, fit=fit, semis=sh - off)
        if pr:
            got = _sample_chord(con, p, target)
            out[sid]["pr"] = [dict(a=a, b=b, semis=x, **_area_label(got, x, target)) for a, b, x in pr]
    return out
