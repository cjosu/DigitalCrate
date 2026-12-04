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


def _warn(what, e):
    import sys
    print(f"stems: {what} not recorded: {type(e).__name__}: {e}", file=sys.stderr)
