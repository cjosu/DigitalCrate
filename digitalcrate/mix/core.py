"""What every part of the stem mixer shares: the folders (DIR, CACHE), the stems and their roles, the database."""
import tempfile
from contextlib import contextmanager
from pathlib import Path

import numpy as np

from .. import config as C
from ..db import connect


DIR = C.DATA_DIR / "stems"
CACHE = DIR / "cache"
PEAK_RATE = 400
STEMS = ("drums", "bass", "vocals", "other")
ROLES = STEMS + ("tops",)
TOPS_PIECES = ("hh", "ride", "crash")
DRUM_ROLES = ("drums", "tops")
PITCHED = ("bass", "vocals", "other")
NOTES = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]
STRETCH = {"drums": (0.8, 1.25), "bass": (0.7, 1.4), "vocals": (0.75, 1.33), "other": (0.7, 1.4)}  # src bpm / bpm
STRETCH["tops"] = STRETCH["drums"]
# the score of a candidate part: w . [active, -|log stretch| (and a little for half/double time), -|semitones|,
# harmony fit, like - dislike sound, how still its own harmony is (1 = one chord)]
FEATURES = ["active", "stretch", "shift", "fit", "sound", "still"]
W0 = np.array([1.0, 4.0, 0.25, 3.0, 2.0, 1.0])
MULTS = (1, 2, 0.5)

REVERBS = {"room": dict(decay=0.7, pre=0.008, bright=0.75, er=5), "plate": dict(decay=1.8, pre=0.012, bright=0.9, er=0),
           "hall": dict(decay=3.2, pre=0.028, bright=0.6, er=8)}  # (the page's BLEND.REVERBS)

# A track's own reverb (the page's p.rvb, BLEND.rvbClean / rvbRes in studio.js, the same rules): any of type (a room),
# decay (s), pre (ms, added to the room's own pre-delay) and hc (Hz, a 12 dB an octave low-pass on the send, below the
# reverb's own 9 kHz). Unset: the mixer's type and decay, no pre-delay, no high cut; a room without a decay takes its own.
RVB = dict(decay=(0.3, 6.0), pre=(0.0, 200.0), hc=(1000.0, 9000.0))


def rvb_clean(v):
    """A part's own reverb settings as the page keeps them (only those set; out-of-range values held to the range).
    -> dict or None"""
    if not isinstance(v, dict):
        return None

    def num(x, lo_hi):
        if x is None or x == "" or isinstance(x, bool):
            return None
        try:
            x = float(x)
        except (TypeError, ValueError):
            return None
        return max(lo_hi[0], min(lo_hi[1], x)) if np.isfinite(x) else None
    o = {}
    d, hc, pre = num(v.get("decay"), RVB["decay"]), num(v.get("hc"), RVB["hc"]), num(v.get("pre"), RVB["pre"])
    if d is not None:
        o["decay"] = float(np.floor(d * 10 + 0.5)) / 10              # (as the page's Math.round)
    if hc is not None and int(np.floor(hc + 0.5)) < RVB["hc"][1]:
        o["hc"] = int(np.floor(hc + 0.5))
    if pre is not None and int(np.floor(pre + 0.5)) > 0:
        o["pre"] = int(np.floor(pre + 0.5))
    if v.get("type") in REVERBS:
        o["type"] = v["type"]
    return o or None


def rvb_res(v, kind, decay):
    """A part's reverb given the mixer's (kind, decay): (type, decay s, pre ms, hc Hz)."""
    r = rvb_clean(v) or {}
    base = kind if kind in REVERBS else "plate"
    t = r.get("type") or base
    d = r["decay"] if "decay" in r else REVERBS[r["type"]]["decay"] if "type" in r else (float(decay or 0) or REVERBS[base]["decay"])
    return t, float(d), float(r.get("pre") or 0), float(r.get("hc") or RVB["hc"][1])


def _meta_path(tid):
    return DIR / f"t{tid}" / "meta.json"


@contextmanager
def _cache_output(out):
    """Publish completed audio and picture files even when requests overlap. A new render: the cache's cap is checked
    (trim_cache)."""
    with tempfile.NamedTemporaryFile(dir=out.parent, suffix=out.suffix, delete=False) as tmp:
        path = Path(tmp.name)
    try:
        yield path
        path.replace(out)
    finally:
        path.unlink(missing_ok=True)
    if out.parent == CACHE:
        trim_cache()


def trim_cache():
    """Keep the render cache under C.RENDER_CACHE_GB (cachecap: least recently used first, in the background; a
    deleted render is made again when next asked for)."""
    from .. import cachecap
    return cachecap.soon(CACHE, C.RENDER_CACHE_GB * 2 ** 30)


def _db():
    con = connect()
    con.execute("""CREATE TABLE IF NOT EXISTS stem_events (ts REAL, kind TEXT, stem TEXT, track INTEGER, bar0 INTEGER,
                   n INTEGER, x TEXT, y INTEGER, w REAL)""")
    return con


def _fav_layers(con):
    """The favorite Mashup track parts (Layers' heart, layers.py): [(kind, part)]."""
    import json
    try:
        return [(r[0], json.loads(r[1] or "{}")) for r in con.execute("SELECT kind, part FROM mash_layers WHERE fav=1")]
    except Exception:  # (an old library without the table: no layers)
        return []


def fav_samples(con=None):
    """The samples the favorites-only dice deals one-shot, vocal-shot and pad tracks from: the samples you favorited
    in the library (its heart) and the ones kept from those tracks in Layers. -> set of paths"""
    con = con or _db()
    out = {r[0] for r in con.execute("SELECT path FROM favorites")}
    return out | {p.get("sample") for k, p in _fav_layers(con) if k == "sample" and p.get("sample")}


def fav_songs(con=None):
    """The songs the favorites-only dice deals stem tracks (and Step Slicer loops) from: every song you favorited a
    sample of in the library, or a Mashup track part of in Layers (a stem loop, a slicer's loops, a one-shot's or a
    rack pad's sample). -> set of track ids"""
    con = con or _db()
    out = {int(r[0]) for r in con.execute("SELECT DISTINCT s.track_id FROM favorites f JOIN samples s ON s.path = f.path "
                                          "WHERE s.track_id IS NOT NULL")}
    paths = set()
    for kind, p in _fav_layers(con):
        if kind == "stem" and p.get("track") is not None:
            out.add(int(p["track"]))
        elif kind == "skip":
            out |= {int(x["track"]) for x in p.get("loops") or [] if x.get("track") is not None}
        elif kind == "sample" and p.get("sample"):
            paths.add(p["sample"])
        elif kind == "rack":
            paths |= {x["sample"] for x in p.get("pads") or [] if x.get("sample")}
    for path in paths:  # (by the indexed path, one at a time: a handful)
        r = con.execute("SELECT track_id FROM samples WHERE path = ?", (path,)).fetchone()
        if r and r[0] is not None:
            out.add(int(r[0]))
    return out


def _warn(what, e):
    import sys
    print(f"stems: {what} not recorded: {type(e).__name__}: {e}", file=sys.stderr)
