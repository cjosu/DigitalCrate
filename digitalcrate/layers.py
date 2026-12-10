"""The layer library: Mashup track parts you favorited (a stem's loop, a one-shot, vocal shot or pad with its steps, a
drum rack's kit and pattern), kept with their settings to put into any mashup later, with free-text tags.

A layer is known by its key (what it plays: the song's bars, the sample, the rack's pads and steps), so favoriting the
same part again updates it rather than adding another. Unfavoriting keeps the row (fav 0) with its name and tags, so a
second favorite brings them back; remove deletes it.
"""
import json
import sqlite3

from .db import connect

ROLES = ("drums", "tops", "bass", "vocals", "other", "oneshot", "vox", "pad", "rack", "skip")
KINDS = ("stem", "sample", "rack", "skip")
RUNTIME = ("buf", "imp", "fit", "since", "err", "solo", "lock", "rated", "alt", "why", "wbuf", "hup")  # (never kept)


def _con(con):
    con = con if con is not None else connect()
    con.row_factory = sqlite3.Row
    return con


def kind_of(role):
    return "rack" if role == "rack" else "skip" if role == "skip" else "sample" if role in ("oneshot", "vox", "pad") else "stem"


def clean_part(part):
    """What's kept of a part: no runtime state (fields starting with _ and the ones in RUNTIME), no unset fields."""
    return {k: v for k, v in (part or {}).items() if not k.startswith("_") and k not in RUNTIME and v is not None}


def _norm(x):
    """Numbers as the page writes them (4, not 4.0)."""
    if isinstance(x, float) and x.is_integer():
        return int(x)
    return [_norm(v) for v in x] if isinstance(x, (list, tuple)) else x


def layer_key(role, part):
    """What a layer plays, whatever its settings: the song's bars, the sample, or the rack's pads and their steps.
    The page makes the same key (lyKey in studio.js), to show which tracks hold a favorite."""
    p, kind = part or {}, kind_of(role)
    if kind == "stem" and p.get("bounce"):   # (a bounced file is what it plays, whatever song it began in)
        ident = ["bounce", p["bounce"]]
    elif kind == "stem":
        ident = [p.get("track"), p.get("bar0"), p.get("n"), p.get("k") or 1, p.get("cut") or 0, p.get("xf") or 0,
                 p.get("pr") or 0] + (["back"] if p.get("back") else [])  # (backwards: another layer)
    elif kind == "sample":
        ident = [p.get("sample")]
    elif kind == "skip":
        ident = [p.get("from") or "drums"] + [[x.get("track"), x.get("bar0"), x.get("n"), x.get("k") or 1] + ([x["order"]] if x.get("order") else []) + (["bounce", x["bounce"]] if x.get("bounce") else [])
                                            for x in p.get("loops") or []] + [p.get("seq") or [], p.get("res")]
    else:
        ident = [[x.get("sample"), sorted(x.get("steps") or [])] for x in p.get("pads") or []]
    return f"{kind}:{role}:" + json.dumps(_norm(ident), separators=(",", ":"), ensure_ascii=False)


def clean_tags(tags):
    """Tags: lowercase, trimmed, inner spaces single, no duplicates, in the order given (a string splits at commas)."""
    if isinstance(tags, str):
        tags = tags.split(",")
    out = []
    for t in tags or []:
        t = " ".join(str(t).lower().split())
        if t and t not in out:
            out.append(t[:40])
    return out


def _row(r):
    return dict(id=r["id"], role=r["role"], kind=r["kind"], name=r["name"] or "", key=r["key"], part=json.loads(r["part"]),
                bpm=r["bpm"], song_key=r["song_key"] or "", source=r["source"] or "", tags=json.loads(r["tags"] or "[]"),
                fav=bool(r["fav"]), created_at=r["created_at"], updated_at=r["updated_at"])


def get(layer_id, con=None):
    r = _con(con).execute("SELECT * FROM mash_layers WHERE id=?", (int(layer_id),)).fetchone()
    return _row(r) if r else None


def save(role, part, name="", source="", bpm=None, song_key="", tags=None, key=None, con=None):
    """Favorite a layer. The same layer again (its key) is updated: its part, tempo and key are the new ones, it is a
    favorite again, its name and tags stay (tags given are added). -> the layer"""
    con = _con(con)
    if role not in ROLES:
        raise ValueError(f"no such track role: {role}")
    part = clean_part(part)
    kind = kind_of(role)
    if kind == "stem" and part.get("track") is None or kind == "sample" and not part.get("sample") \
            or kind == "rack" and not part.get("pads") or kind == "skip" and not part.get("loops"):
        raise ValueError("an empty track: nothing to keep")
    key = str(key or layer_key(role, part))
    old = con.execute("SELECT * FROM mash_layers WHERE key=?", (key,)).fetchone()
    now = "strftime('%Y-%m-%d %H:%M:%f','now')"
    if old:
        t = clean_tags(json.loads(old["tags"] or "[]") + clean_tags(tags))
        con.execute(f"""UPDATE mash_layers SET part=?, bpm=?, song_key=?, source=?, tags=?, fav=1, name=?,
                        updated_at={now} WHERE id=?""",
                    (json.dumps(part), float(bpm) if bpm else old["bpm"], song_key or old["song_key"],
                     source or old["source"], json.dumps(t), old["name"] or (name or "").strip(), old["id"]))
        lid = old["id"]
    else:
        lid = con.execute(f"""INSERT INTO mash_layers (created_at, updated_at, role, kind, name, key, part, bpm, song_key,
                              source, tags, fav) VALUES ({now},{now},?,?,?,?,?,?,?,?,?,1)""",
                          (role, kind, (name or "").strip(), key, json.dumps(part), float(bpm) if bpm else None,
                           song_key or "", source or "", json.dumps(clean_tags(tags)))).lastrowid
    con.commit()
    return get(lid, con)


def layers(con=None, all_=False):
    """The favorite layers (all_: unfavorited ones too), by role in the mixer's order, the newest first within each."""
    con = _con(con)
    rows = [_row(r) for r in con.execute("SELECT * FROM mash_layers" + ("" if all_ else " WHERE fav=1")
                                         + " ORDER BY updated_at DESC, id DESC")]
    return sorted(rows, key=lambda x: ROLES.index(x["role"]) if x["role"] in ROLES else len(ROLES))


def all_tags(con=None):
    """Every tag on a favorite layer, the most used first: [(tag, count)]."""
    n = {}
    for x in layers(con):
        for t in x["tags"]:
            n[t] = n.get(t, 0) + 1
    return sorted(n.items(), key=lambda kv: (-kv[1], kv[0]))


def set_tags(layer_id, tags, con=None):
    con = _con(con)
    con.execute("UPDATE mash_layers SET tags=? WHERE id=?", (json.dumps(clean_tags(tags)), int(layer_id)))
    con.commit()
    return get(layer_id, con)


def rename(layer_id, name, con=None):
    con = _con(con)
    con.execute("UPDATE mash_layers SET name=? WHERE id=?", ((name or "").strip(), int(layer_id)))
    con.commit()
    return get(layer_id, con)


def unfav(layer_id=None, key=None, con=None):
    """No longer a favorite (kept with its name and tags for a favorite again). -> how many"""
    con = _con(con)
    n = con.execute("UPDATE mash_layers SET fav=0 WHERE " + ("id=?" if layer_id is not None else "key=?"),
                    (int(layer_id) if layer_id is not None else str(key),)).rowcount
    con.commit()
    return n


def remove(layer_id, con=None):
    con = _con(con)
    n = con.execute("DELETE FROM mash_layers WHERE id=?", (int(layer_id),)).rowcount
    con.commit()
    return n


# a new Step Slicer's start, per stem ("Save as default for <stem> slicers"): settings only, never audio or steps
SKIP_DEFAULT_KEYS = ("count", "n", "res", "run", "density", "db", "fx", "var")


KIND_SOURCE_KEYS = ("plen", "n", "track", "sample", "bar0", "k", "off", "ct", "cut", "xf", "loops", "seq", "chops", "vsig", "nst", "coff",
                    "ccond", "cond", "pads", "pitch", "pseed", "wauto", "artist", "title", "why", "bars", "imp", "handChops",
                    "trim", "steps", "pr", "semis", "bounce", "order", "kit", "hk", "hup", "rseed", "cnotes", "ctgt", "acc",
                    "stem", "from", "lock", "mute", "solo", "since", "every")


def kind_defaults(con=None):
    """-> {kind: settings} for every kind of track with a saved start (a new track of that kind starts from it)"""
    con = _con(con)
    out = {}
    for r in con.execute("SELECT key, data FROM mash_defaults WHERE key LIKE 'kind:%'"):
        try:
            out[r["key"][5:]] = json.loads(r["data"])
        except ValueError:
            pass
    return out


def save_kind_default(kind, data, con=None):
    """Replace a kind's saved start with the settings given (a track's own: never its sources, chops or notes); data
    None: it goes (back to the built-in start). -> the settings kept"""
    kind = str(kind or "").strip()
    if not kind:
        raise ValueError("a kind of track")
    con = _con(con)
    if data is None:
        con.execute("DELETE FROM mash_defaults WHERE key = ?", ("kind:" + kind,))
        con.commit()
        return None
    if not isinstance(data, dict):
        raise ValueError("its settings")
    keep = {k: v for k, v in data.items() if k not in KIND_SOURCE_KEYS and not str(k).startswith("_") and v is not None}
    con.execute("INSERT INTO mash_defaults (key, data, updated_at) VALUES (?,?,datetime('now')) "
                "ON CONFLICT(key) DO UPDATE SET data=excluded.data, updated_at=excluded.updated_at",
                ("kind:" + kind, json.dumps(keep)))
    con.commit()
    return keep


def skip_defaults(con=None):
    """-> {stem: settings} for every stem that has a saved default"""
    con = _con(con)
    out = {}
    for r in con.execute("SELECT key, data FROM mash_defaults WHERE key LIKE 'skip:%'"):
        try:
            out[r["key"][5:]] = json.loads(r["data"])
        except ValueError:
            pass
    return out


def save_skip_default(stem, data, con=None):
    """Replace the stem's default with the settings given (only the known keys). -> the settings kept"""
    stem = str(stem or "").strip()
    if not stem or not isinstance(data, dict):
        raise ValueError("a stem and its settings")
    keep = {k: data[k] for k in SKIP_DEFAULT_KEYS if data.get(k) is not None}
    con = _con(con)
    con.execute("INSERT INTO mash_defaults (key, data, updated_at) VALUES (?,?,datetime('now')) "
                "ON CONFLICT(key) DO UPDATE SET data=excluded.data, updated_at=excluded.updated_at",
                ("skip:" + stem, json.dumps(keep)))
    con.commit()
    return keep
