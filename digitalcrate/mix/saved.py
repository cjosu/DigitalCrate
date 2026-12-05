"""Saved combinations: save, list, load and delete a mix."""
import json

from .core import _db, DRUM_ROLES, _warn
from .prep import library
from .keys import _role
from .deals import _mixes, outcomes, saved_parts
from .dice import log
from .fits import info


# ---------------------------------------------------------------- saved combinations

class Changed(ValueError):
    """The saved mix was changed elsewhere since it was opened (save_mix's expected)."""


def save_mix(name, state, expected=None):
    """Store a combination under name (replacing one of that name). expected: the updated_at the page opened it with;
    when given and the row's is different now (saved from another window since), nothing is written: Changed.
    -> the row's new updated_at."""
    con = _mixes(_db())
    try:
        con.execute("BEGIN IMMEDIATE")
        r = con.execute("SELECT updated_at FROM stem_mixes WHERE name=?", (name,)).fetchone()
        if expected is not None and r is not None and r["updated_at"] != expected:
            raise Changed(f"{name!r} was saved elsewhere at {r['updated_at']} (opened at {expected})")
        now = con.execute("SELECT strftime('%Y-%m-%d %H:%M:%f','now')").fetchone()[0]
        if r is not None and r["updated_at"] and now <= r["updated_at"]:  # (two saves in one ms still differ)
            now = con.execute("SELECT strftime('%Y-%m-%d %H:%M:%f', ?, '+0.001 seconds')",
                              (r["updated_at"],)).fetchone()[0]
        con.execute("INSERT OR REPLACE INTO stem_mixes(name, state, updated_at) VALUES (?,?,?)",
                    (name, json.dumps(state), now))
        con.commit()
        return now
    except BaseException:
        con.rollback()
        raise
    finally:
        con.close()


def save(name, mix, state, outs=None, expected=None):
    """Save a combination, and log it as a yes: each part once per mix name (a re-save of the same parts, or of a part
    swapped out and back in, adds nothing). outs: the browser's outcome records for its slots (action saved).
    expected: see save_mix. A save never fails over its record. -> the mix's updated_at."""
    seen = saved_parts(name)
    at = save_mix(name, mix, expected)
    try:
        log("save", state, skip=set(seen))
    except Exception as e:
        _warn("save", e)
    outcomes(outs or [], mix=name, seen=seen)
    return at


def as_saved(state):
    """A saved combination opens sounding as it was saved. Each part carries the semitones it was shifted by when
    saved; if the mixer would shift it differently now (a song's keys were worked out since: songkeys), the part's own
    offset takes up the difference. So a part you had tuned by hand against a wrong key isn't corrected twice.
    Snapshots too. -> the state (changed in place)."""
    lib = library()
    for mix in [state, *(state.get("snaps") or [])]:
        slots = {i: p for i, p in (mix.get("slots") or {}).items()
                 if p and p.get("track") is not None and int(p["track"]) in lib}
        if not slots:
            continue
        try:
            now = info(dict(bpm=state.get("bpm") or 100, key=state.get("key") or None, slots=slots))["slots"]
        except Exception:
            continue
        for i, p in slots.items():
            if p.get("semis") is None or i not in now or _role(i, p) in DRUM_ROLES:
                continue
            d = int(round(float(p["semis"]) - float(now[i]["semis"])))
            if d:
                p["off"] = int(p.get("off") or 0) + d
    return state


def mixes(name=None, full=False):
    """The saved combinations, newest first: names, dates and how many tracks and snapshots each has (the menu), or with
    each one's state ready to open (full, or the one called name). Readying a state measures its parts (as_saved): too
    slow to do for all of them to list. (The counts are read by SQLite, without loading the states here.)"""
    con = _mixes(_db())
    if name is None and not full:
        return [dict(name=r["name"], updated_at=r["updated_at"], tracks=r["tracks"], snaps=r["snaps"])
                for r in con.execute(
                    "SELECT name, updated_at,"
                    " CASE WHEN json_valid(state) THEN (SELECT count(*) FROM json_each(state, '$.slots')) END AS tracks,"
                    " CASE WHEN json_valid(state) THEN coalesce(json_array_length(state, '$.snaps'), 0) END AS snaps"
                    " FROM stem_mixes ORDER BY updated_at DESC")]
    q, args = ("SELECT * FROM stem_mixes WHERE name=?", (name,)) if name is not None else \
        ("SELECT * FROM stem_mixes ORDER BY updated_at DESC", ())
    return [dict(name=r["name"], state=as_saved(json.loads(r["state"])), updated_at=r["updated_at"])
            for r in con.execute(q, args)]


def delete_mix(name):
    con = _mixes(_db())
    con.execute("DELETE FROM stem_mixes WHERE name=?", (name,))
    con.commit()
