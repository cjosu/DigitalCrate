"""Saved drum-rack beats: a Mashup rack's kit (its pads and their sound settings) and its pattern, kept under a name
to bring into any rack later.

A kit is known by a signature of its pads' samples, whatever their order, so the beats made on the same rack group
together. A kit's own name is kept on its beats (naming it renames it on every beat of that kit, and a new beat on a
named kit takes the name). Beats for a rack: its own kit's first, then the kits that share the most of its pads.
"""
import hashlib
import json
import sqlite3

from .db import connect

SOUND = ("sample", "name", "label", "kind", "db", "mute", "tune", "start", "end", "decay", "choke", "takes", "order",
         "seed")  # a pad's sound: the kit
PATTERN = ("steps", "vel", "flam", "pins")  # a pad's part of the pattern
GROOVE = ("n", "every", "swing", "human", "seed")  # the rack's part of the pattern
SOURCE = ("artist", "title")  # where the rack came from (shown on the track)


def _con(con):
    con = con if con is not None else connect()
    con.row_factory = sqlite3.Row
    return con


def kit_sig(samples):
    """A kit's signature: its pads' samples, in any order (a sample twice counts once)."""
    s = sorted({str(x) for x in samples if x})
    return hashlib.sha1("\n".join(s).encode()).hexdigest()[:16]


def clean(rack):
    """What's kept of a rack: its pads (sound and pattern, unset fields left out), its groove and its source."""
    pads = []
    for x in rack.get("pads") or []:
        if not isinstance(x, dict) or not x.get("sample"):
            continue
        pads.append({k: x[k] for k in SOUND + PATTERN if k in x and x[k] is not None})
        pads[-1].setdefault("steps", [])
    out = dict(pads=pads)
    for k in GROOVE + SOURCE:
        if rack.get(k) not in (None, ""):
            out[k] = rack[k]
    return out


def summary(state):
    """pads, hits, bars and swing of a saved rack."""
    pads = state.get("pads") or []
    return dict(pads=len(pads), hits=sum(len(x.get("steps") or []) for x in pads), bars=int(state.get("n") or 1),
                swing=float(state.get("swing") or 0))


def _row(r, full=False):
    st = json.loads(r["state"])
    d = dict(name=r["name"], kit=r["kit"], kit_name=r["kit_name"] or "", bpm=r["bpm"], created_at=r["created_at"],
             updated_at=r["updated_at"], samples=sorted({x["sample"] for x in st.get("pads") or []}), **summary(st))
    if full:
        d["state"] = st
    return d


def _get_row(con, name):
    return con.execute("SELECT * FROM rack_beats WHERE name=?", (name,)).fetchone()


def save(name, rack, bpm=None, kit_name=None, overwrite=False, con=None):
    """Save a rack as a beat. A name already saved is only replaced with overwrite (else -> {exists: True});
    kit_name names the kit on all its beats. -> the beat's summary"""
    con = _con(con)
    name = (name or "").strip()
    if not name:
        raise ValueError("a beat needs a name")
    st = clean(rack)
    if not st["pads"]:
        raise ValueError("an empty rack: nothing to save")
    old = _get_row(con, name)
    if old and not overwrite:
        return dict(exists=True, name=name)
    kit = kit_sig(x["sample"] for x in st["pads"])
    if kit_name is not None and kit_name.strip():
        kit_name = kit_name.strip()
        con.execute("UPDATE rack_beats SET kit_name=? WHERE kit=?", (kit_name, kit))
    else:
        r = con.execute("SELECT kit_name FROM rack_beats WHERE kit=? AND kit_name<>'' ORDER BY updated_at DESC LIMIT 1",
                        (kit,)).fetchone()
        kit_name = r[0] if r else ""
    con.execute("""INSERT INTO rack_beats (name, kit, kit_name, state, bpm, created_at, updated_at)
                   VALUES (?,?,?,?,?,strftime('%Y-%m-%d %H:%M:%f','now'),strftime('%Y-%m-%d %H:%M:%f','now'))
                   ON CONFLICT(name) DO UPDATE SET kit=excluded.kit, kit_name=excluded.kit_name, state=excluded.state,
                   bpm=excluded.bpm, updated_at=strftime('%Y-%m-%d %H:%M:%f','now')""",
                (name, kit, kit_name, json.dumps(st), float(bpm) if bpm else None))
    con.commit()
    return _row(_get_row(con, name))


def get(name, con=None):
    """A beat with its whole state (pads, groove, source), or None."""
    r = _get_row(_con(con), name)
    return _row(r, full=True) if r else None


def rename(old, new, con=None):
    con = _con(con)
    new = (new or "").strip()
    if not new:
        raise ValueError("a beat needs a name")
    if new == old:
        return get(old, con)
    if _get_row(con, new):
        raise ValueError(f"a beat called “{new}” is already saved")
    con.execute("UPDATE rack_beats SET name=? WHERE name=?", (new, old))
    con.commit()
    return get(new, con)


def delete(name, con=None):
    con = _con(con)
    n = con.execute("DELETE FROM rack_beats WHERE name=?", (name,)).rowcount
    con.commit()
    return n


def name_kit(kit, name, con=None):
    """Name a kit (on every beat of it). -> how many beats"""
    con = _con(con)
    n = con.execute("UPDATE rack_beats SET kit_name=? WHERE kit=?", ((name or "").strip(), kit)).rowcount
    con.commit()
    return n


def kits(con=None):
    """Every saved beat, grouped by kit: [{kit, kit_name, samples, beats: [summary, newest first]}], the kit with the
    newest beat first."""
    con = _con(con)
    groups = {}
    for r in con.execute("SELECT * FROM rack_beats ORDER BY updated_at DESC, rowid DESC"):
        b = _row(r)
        g = groups.setdefault(b["kit"], dict(kit=b["kit"], kit_name=b["kit_name"], samples=set(), beats=[]))
        g["samples"].update(b["samples"])
        g["beats"].append(b)
    for g in groups.values():
        g["samples"] = sorted(g["samples"])
    return list(groups.values())


def for_kit(samples, con=None):
    """The saved beats for a rack with these pad samples: its own kit's first (exact), then the kits that share the
    most of its pads (shared: how many of the rack's pads they use), then the rest, newest first within each."""
    have = {str(x) for x in samples or [] if x}
    sig = kit_sig(have) if have else None
    out = []
    for i, g in enumerate(kits(con)):
        g["exact"] = g["kit"] == sig
        g["shared"] = len(have & set(g["samples"]))
        out.append((not g["exact"], -g["shared"], i, g))
    return [g for *_, g in sorted(out, key=lambda t: t[:3])]
