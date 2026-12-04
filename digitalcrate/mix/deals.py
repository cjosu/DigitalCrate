"""What was dealt, and what became of it: the deal log, prefetched deals, outcomes of saved mixes."""
import hashlib
import json
import time

import numpy as np

from ..reco import log as RL
from . import core
from .core import _db, NOTES, _warn
from .prep import library
from .keys import _parts, _semis


# ---------------------------------------------------------------- what was dealt, and what became of it
# Every deal is recorded as an impression (reco.log): the context (the slot, tempo, key, the other parts playing), what
# else was on offer with each one's exact chance of being drawn, and the policy that drew it. The browser keeps each
# slot's impression id and reports what happened to the part (reco.log.outcome). Written on a short busy timeout and
# committed at once (a write lock held long blocks the app: grain.py); a failure is printed and the deal goes on.

POLICY = 10  # the dealing rules' version: bump when pick / oneshot / pad / top_fits draw differently (2: the switch-over,
            # policy.mashup says which scoring dealt: new / w0 / old; 3: the one-shot and pad fit from notes and chords,
            # policy.fit says which: new / old; 4: a stem part's fit half its chords, half the notes its bars play,
            # policy.fit there says which: new / chords / old; 5: its notes on a bar with little standing out as notes
            # count less, CLEAR_T; 6: a one-shot's or pad's fit likewise by how much of the sample stands out as
            # notes, SAMPLE_CLEAR_T; 7: drawn from the best 240 samples; 8: chord tones a semitone apart count CLASH;
            # 9: one-shots and pads drawn over songs, _song_draw; 10: a dealt one-shot or pad plays at the offset
            # that fits best where its hits play, deal_off)
SHOWN = 40  # candidates kept per impression (the rest: their count and their total chance)
_STASH = {}  # prefetched deals not heard yet: token -> (surface, record); written once the browser plays one


def _kname(t):
    return (NOTES[t[0]] + ("m" if t[1] == "minor" else "")) if t else None


def _item(stem, track=None, bar0=None, n=None, sample=None):
    """A part, or a library sample (a one-shot or pad), as a reco item. A stem turned one-shot is its part."""
    if sample is not None:
        sm = str(sample).split(":")
        if sm[0] == "stem" and len(sm) >= 5:
            return RL.part(sm[1], sm[2], sm[3], sm[4])
        return ("sample", str(sample))
    return RL.part(track, stem, bar0, n)


def _deal_ctx(state, slot, stem, n, target, lib=None):
    """Where a deal happened: the slot, its role, the mixer's tempo, key (set, and the one fitted to), the bars, and the
    other parts playing as [track, stem, bar0, n, k, semis]."""
    lib = library() if lib is None else lib
    others = []
    for sid, s_, p in _parts(state, lib):
        if sid == slot:
            continue
        try:
            sm = _semis(state, s_, p, lib, target)
        except Exception:
            sm = None
        others.append([int(p["track"]), s_, int(p["bar0"]), int(p.get("n") or 4), float(p.get("k") or 1), sm])
    return dict(slot=slot, role=stem, bpm=float(state.get("bpm") or 0) or None, key=state.get("key") or None,
                target=_kname(target), n=n, others=others)


def _fill(rec, ctx, pool, probs, chosen, policy):
    """rec <- context, the first SHOWN of pool (best first) each with its chance p, the rest as a count and a total,
    the chosen one (an index into pool) with its features."""
    probs = [float(v) for v in probs] if probs is not None else [None] * len(pool)
    shown = [dict(c, p=pr) for c, pr in zip(pool[:SHOWN], probs[:SHOWN])]
    rest = probs[SHOWN:]
    ctx["rest"] = dict(n=len(rest), p=None if any(v is None for v in rest) else float(sum(rest)))
    ch = pool[chosen] if chosen is not None else None
    if ch is not None:
        ctx["x"] = ch.get("x")
        ctx["p"] = probs[chosen]
    rec.update(context=ctx, shown=shown, chosen=ch["item"] if ch else None, policy=policy)


def _oscon():
    con = core.connect()
    con.execute("PRAGMA busy_timeout = 3000")  # a deal waits at most this long for the log; then goes on without it
    return con


def deal(rec, surface, via=None, pre=False, extra=None):
    """Write a deal's record as an impression -> its id (None if it couldn't be written). pre: a prefetched deal, not
    heard yet: kept here until the browser plays it (dealt()) -> a token for that."""
    if not rec:
        return None
    rec["context"].update(via=via, **(extra or {}))
    if pre:
        import secrets
        tok = secrets.token_hex(6)
        _STASH[tok] = (surface, rec, time.time())
        while len(_STASH) > 64:
            _STASH.pop(next(iter(_STASH)))
        return tok
    try:
        plain = lambda v: v.item() if isinstance(v, np.generic) else v.tolist() if isinstance(v, np.ndarray) else str(v)
        rec = json.loads(json.dumps(rec, default=plain))  # (numpy numbers as plain ones)
        con = _oscon()
        try:
            return RL.impression(con, surface, rec["context"], rec["shown"], rec["chosen"], rec["policy"])
        finally:
            con.close()
    except Exception as e:
        _warn("impression", e)
        return None


def dealt(token, via=None):
    """A prefetched deal was played: write its impression now -> its id (None if the server has forgotten it)."""
    got = _STASH.pop(token, None)
    if not got:
        return None
    surface, rec, made = got
    return deal(rec, surface, via, extra=dict(prefetched=round(time.time() - made, 1)))


def listed(list_imp, rank):
    """A pick from a best-fits list: that list's impression gets its chosen item (the one at that rank)."""
    try:
        con = _oscon()
        try:
            r = con.execute("SELECT shown FROM reco_impressions WHERE id=?", (int(list_imp),)).fetchone()
            if r:
                RL.chose(con, int(list_imp), json.loads(r[0])[int(rank)]["item"])
        finally:
            con.close()
    except Exception as e:
        _warn("list pick", e)


def _mix_tag(name):
    return hashlib.sha1(str(name).encode()).hexdigest()[:12]  # the name itself stays out of the log


def _out_item(o):
    q = o.get("part") or {}
    if q.get("sample"):
        return _item(None, sample=q["sample"])
    if q.get("track") is None or q.get("bar0") is None:
        return None
    return _item(q.get("stem") or o.get("role"), q["track"], q["bar0"], q.get("n") or 4)


def saved_parts(name):
    """The parts a mix of this name was already saved with: those in its stored state, and every part logged as saved
    under it (so a part swapped out and back in between two saves isn't a new yes either)."""
    seen = set()
    try:
        con = _mixes(_db())
        r = con.execute("SELECT state FROM stem_mixes WHERE name=?", (name,)).fetchone()
        if r:
            seen |= {it for _, it, _ in RL.mix_parts(dict(slots=(json.loads(r["state"]) or {}).get("slots") or {}))}
            for _, p in ((json.loads(r["state"]) or {}).get("slots") or {}).items():
                if isinstance(p, dict) and p.get("sample"):
                    seen.add(_item(None, sample=p["sample"]))
        if RL._has(con, "reco_outcomes"):
            for (it,) in con.execute("SELECT item FROM reco_outcomes WHERE action='saved' AND json_extract(context, "
                                     "'$.mix')=?", (_mix_tag(name),)):
                seen.add(tuple(json.loads(it)))
    except Exception as e:
        _warn("saved parts", e)
    return seen


def outcomes(outs, mix=None, seen=None):
    """What became of dealt parts, from the browser: [dict(imp, slot, role, part, action, secs, value, by)].
    mix: the name saved under (action saved: a part already saved under it is skipped, as is a second slot playing the
    same part). -> how many were written."""
    if not outs:
        return 0
    seen = set() if seen is None else set(seen)
    try:
        con = _oscon()
        try:
            n, now = 0, time.time()
            for o in outs[:200]:
                it = _out_item(o)
                act = str(o.get("action") or "")[:20]
                if it is None or not act:
                    continue
                ctx = {k: o[k] for k in ("slot", "role", "secs", "by") if o.get(k) is not None}
                if (o.get("part") or {}).get("k") not in (None, 1):
                    ctx["k"] = o["part"]["k"]
                if mix is not None:
                    if it in seen:
                        continue
                    seen.add(it)
                    ctx["mix"] = _mix_tag(mix)
                v = o.get("value")
                RL.outcome(con, o.get("imp"), "mashup", it, act, None if v is None else float(v), ctx, now, commit=False)
                n += 1
            con.commit()
            return n
        finally:
            con.close()
    except Exception as e:
        _warn("outcomes", e)
        return 0


def _mixes(con):
    con.execute("CREATE TABLE IF NOT EXISTS stem_mixes (name TEXT PRIMARY KEY, state TEXT, "
                "updated_at TEXT DEFAULT CURRENT_TIMESTAMP)")
    return con
