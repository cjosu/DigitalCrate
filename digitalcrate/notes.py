"""Which notes a sample plays and how far off the tuning grid it sits, for Mashup's harmony fit.

The 12-note chroma kept with every sample smears: a voice a third of a semitone flat lands on two notes at once, and
a sample with no clear notes looks like a little of everything, which matches any harmony "well". Here the notes are
measured three times finer (36 positions an octave), which gives both things the fit needs:

    cents, clarity   how far the sample sits from the grid (-50..50 cents) and how sure that is (0 = notes all over
                     the place or sliding, about 0.2 and up = a steady pitch)
    profile          the share of its energy on each of the 12 notes, read on its own grid (so a flat sample's notes
                     are named right) and with the floor taken off (so only notes that stand out count)
    clear            how much of its energy stands out as notes at all (above that floor, over all of it): the
                     profile sums to 1 either way, so a noisy sample with a little more on some notes needs this

    fine(y, sr) -> (36,)             tuning(f) -> (cents, clarity)            profile(f) -> (12,) summing to 1 (or 0)
    clear(f) -> 0..1                 clear_chroma(ch) -> 0..1 (the 12-note chroma, before a sample is measured)
    notes(con) -> {sample path: (profile, cents, clarity, clear)}                    song_tuning(con) -> {track: (cents, clarity)}
    line(path) -> (P (T, 12), w (T,), seconds a frame): its notes frame by frame, for the pitch choices (stems)
    run()                            the pass: every one-shot and pad sample, every song prepared for Mashup

Kept in two tables of their own (sample_notes, track_tuning); line() in small files in the Mashup's render cache.
Nothing else is changed.
"""
import threading
import time
from pathlib import Path

import numpy as np

from . import config as C

SR = 22050
STEADY = 0.12   # clarity from which a tuning is believed (a piano note measures about 0.25, a sliding voice under 0.1)


def fine(y, sr=SR):
    """Energy at 36 positions an octave (three a semitone), summed over time. Position 3k is note k exactly in tune,
    3k+1 a third of a semitone sharp, 3k+2 a third flat of the next note."""
    import librosa
    y = np.asarray(y, np.float32)
    if len(y) < 2048 or not np.any(y):
        return np.zeros(36)
    c = librosa.feature.chroma_cqt(y=y, sr=sr, bins_per_octave=36, n_chroma=36, tuning=0.0, hop_length=512, n_octaves=6)
    return (c ** 2).sum(1).astype(float)


def tuning(f):
    """(cents off the grid, clarity): where within a semitone the energy sits, as a circular mean."""
    e = np.asarray(f, float).reshape(12, 3).sum(0)
    if e.sum() <= 0:
        return 0.0, 0.0
    z = (e * np.exp(2j * np.pi * np.arange(3) / 3)).sum() / e.sum()
    return float(np.angle(z) / (2 * np.pi) * 100), float(abs(z))


def _notes12(f, cents=None):
    f = np.asarray(f, float)
    if cents is None:
        cents = tuning(f)[0]
    g = np.roll(f, -int(round(cents / (100 / 3)))).reshape(12, 3)
    return g[:, 0] + 0.5 * (g[:, 1] + g[:, 2])


def profile(f, cents=None):
    """The share of energy on each of the 12 notes, on the sample's own grid, floor removed. Sums to 1 (0 if silent)."""
    pc = _notes12(f, cents)
    pc = np.maximum(pc - np.median(pc), 0)
    return pc / pc.sum() if pc.sum() > 0 else np.zeros(12)


def clear_chroma(pc):
    """How much of a 12-note energy stands out as notes: its energy above its median over all of it (0 if silent)."""
    pc = np.abs(np.asarray(pc, float))
    t = pc.sum()
    return float(np.maximum(pc - np.median(pc), 0).sum() / t) if t > 0 else 0.0


def clear(f, cents=None):
    """How much of a sample's energy stands out as notes (clear_chroma of its notes on its own grid): 0..1."""
    return clear_chroma(_notes12(f, cents))


def _tables(con):
    con.execute("CREATE TABLE IF NOT EXISTS sample_notes (path TEXT PRIMARY KEY, fine BLOB, cents REAL, clarity REAL)")
    con.execute("CREATE TABLE IF NOT EXISTS track_tuning (track INTEGER PRIMARY KEY, cents REAL, clarity REAL)")


_N = dict(n=-1, got={})
_T = dict(n=-1, got={})


def _key(con, table):
    """What a map of `table` is kept against: its rows, its newest row (a re-measure replaces a row: a new rowid), and,
    for sample_notes, the samples moved since (recat: their notes found under the new path)."""
    k = tuple(con.execute(f"SELECT (SELECT COUNT(*) FROM {table}), (SELECT MAX(rowid) FROM {table})").fetchone())
    if table == "sample_notes" and con.execute("SELECT 1 FROM sqlite_master WHERE name='moved'").fetchone():
        k += tuple(con.execute("SELECT (SELECT COUNT(*) FROM moved), (SELECT MAX(rowid) FROM moved)").fetchone())
    return k  # (tuples: a sqlite3.Row can't be added to)


def notes(con):
    """{sample path: (profile, cents, clarity, clear)} of every sample measured so far (a sample moved since it was
    measured: under its new path too)."""
    _tables(con)
    n = _key(con, "sample_notes")
    if _N["n"] != n:
        got = {}
        for path, blob, cents, clarity in con.execute("SELECT path, fine, cents, clarity FROM sample_notes"):
            f = np.frombuffer(blob, np.float32)
            got[path] = (profile(f, cents), cents, clarity, clear(f, cents))
        if len(n) > 2:
            for old, new in con.execute("SELECT old, new FROM moved"):
                if old in got and new not in got:
                    got[new] = got[old]
        _N.update(n=n, got=got)
    return _N["got"]


def song_tuning(con):
    """{track: (cents, clarity)} of the songs prepared for Mashup."""
    _tables(con)
    n = _key(con, "track_tuning")
    if _T["n"] != n:
        _T.update(n=n, got={int(t): (c, q) for t, c, q in con.execute("SELECT track, cents, clarity FROM track_tuning")})
    return _T["got"]


def apart(a, b):
    """How far tuning a is from tuning b, in cents, the short way round (-50..50): a semitone apart is in tune again."""
    return (a - b + 50) % 100 - 50


def crossed(cents, clarity, ct):
    """The semitones a sample sounds away from its named notes once retuned by ct cents: profile() names them on its own
    grid, so a retune past half a semitone (own +40, dealt +42) lands a note up. 0 when its tuning isn't believed."""
    return int(round((float(cents) + float(ct or 0)) / 100)) if clarity >= STEADY else 0


def measure(path):
    """-> (fine as float32 bytes, cents, clarity) of a library sample, or None if it can't be read."""
    import librosa
    try:
        y, _ = librosa.load(str(C.LIB_ROOT / path), sr=SR, mono=True, duration=30)
    except Exception:
        return None
    f = fine(y)
    cents, clarity = tuning(f)
    return f.astype(np.float32).tobytes(), cents, clarity


def _song(track):
    """A song's tuning from a minute of the middle of its Other stem (its Bass where it has no Other)."""
    import soundfile as sf
    import librosa
    d = C.DATA_DIR / "stems" / f"t{track}"
    for stem in ("other", "bass", "vocals"):
        f = d / f"{stem}.flac"
        if not f.exists():
            continue
        try:
            with sf.SoundFile(str(f)) as s:
                n = min(len(s), 60 * s.samplerate)
                s.seek(max(0, (len(s) - n) // 2))
                y = s.read(n, dtype="float32", always_2d=True).mean(1)
                y = librosa.resample(y, orig_sr=s.samplerate, target_sr=SR)
        except Exception:
            continue
        if np.sqrt(np.mean(y ** 2)) > 1e-3:
            return tuning(fine(y))
    return None


def missing(con):
    """(sample paths, tracks) not measured yet: the one-shot and pad pools, and the songs prepared for Mashup."""
    from . import stems as SM
    _tables(con)
    have = {r[0] for r in con.execute("SELECT path FROM sample_notes")}
    pool = {r["path"] for r in SM._oneshots(con)["rows"]} | {r["path"] for r in SM._pads(con)["rows"]}
    tuned = {r[0] for r in con.execute("SELECT track FROM track_tuning")}
    return sorted(pool - have), sorted(set(SM.library()) - tuned)


def run(limit=None, quiet=False, pause=0.0):
    """Measure what is missing. Light work (about 20 samples a second, half a second a song); safe to stop any time."""
    from .db import connect
    con = connect()
    paths, tracks = missing(con)
    paths = paths[:limit] if limit else paths
    if not quiet:
        print(f"TASK notes and tuning of {len(paths)} samples, {len(tracks)} songs", flush=True)
    done = 0
    for k, p in enumerate(paths, 1):
        m = measure(p)
        if m is not None:
            con.execute("INSERT OR REPLACE INTO sample_notes (path, fine, cents, clarity) VALUES (?, ?, ?, ?)", (p, *m))
            done += 1
        if k % 20 == 0:  # (often: the Mashup's catch-up thread must not hold the write lock for long)
            con.commit()
        if k % 200 == 0 and not quiet:
            print(f"  {k}/{len(paths)} samples", flush=True)
        if pause:
            time.sleep(pause)
    con.commit()
    for t in tracks:
        m = _song(t)
        if m is not None:
            con.execute("INSERT OR REPLACE INTO track_tuning (track, cents, clarity) VALUES (?, ?, ?)", (int(t), *m))
            con.commit()
    con.close()
    if not quiet:
        print(f"TASK DONE notes: {done} samples, {len(tracks)} songs", flush=True)
    return done


# ---------------------------------------------------------------- notes over time
# What a sample plays moment by moment, for the pitch choices (stems.pitch_options): a held note on a chord change has
# to count for what it is held against, a passing note little. Measured when first asked for, kept in memory and in
# a small file next to the Mashup's renders (nothing in the database).

HOP = 512          # frames of about 23 ms
LINE_V = 1         # bump when line() measures differently (its files are keyed by it)
_LINES = {}


def frames(y, sr=SR):
    """(36, T) energy at 36 positions an octave, frame by frame (fine(), not summed and not leveled per frame: a quiet
    frame stays quiet)."""
    import warnings
    import librosa
    y = np.asarray(y, np.float32)
    if len(y) < 2048 or not np.any(y):
        return np.zeros((36, 0))
    with warnings.catch_warnings():  # (its lowest octaves on a short sample: librosa says so, and it's fine)
        warnings.simplefilter("ignore")
        c = librosa.feature.chroma_cqt(y=y, sr=sr, bins_per_octave=36, n_chroma=36, tuning=0.0, hop_length=HOP,
                                       n_octaves=6, norm=None)
    return c.astype(float)


def line_of(f, cents=None):
    """(36, T) frames -> (P (T, 12): each frame's notes on the sample's own grid, its floor off, summing to 1 (0 where
    nothing stands out), w (T,): how much stands out as notes in each frame, 1 at the most)."""
    f = np.asarray(f, float)
    if not f.size:
        return np.zeros((0, 12)), np.zeros(0)
    if cents is None:
        cents = tuning(f.sum(1))[0]
    g = np.roll(f, -int(round(cents / (100 / 3))), axis=0).reshape(12, 3, -1)
    pc = (g[:, 0] + 0.5 * (g[:, 1] + g[:, 2])).T
    above = np.maximum(pc - np.median(pc, axis=1, keepdims=True), 0)
    s = above.sum(1)
    P = above / np.maximum(s, 1e-12)[:, None]
    w = s / s.max() if s.max() > 0 else s
    return P, np.where(w >= 0.03, w, 0.0)


def line(path, cents=None, cache=None):
    """A library sample's notes over time: (P (T, 12), w (T,), seconds a frame), or None when it can't be read.
    cents: its tuning as measured (sample_notes), so the frames are named on the grid its profile is. cache: the
    folder its file is kept in (default: the Mashup's render cache)."""
    import hashlib
    key = (str(path), None if cents is None else round(float(cents), 1))
    if key in _LINES:
        return _LINES[key]
    out = None
    src = C.LIB_ROOT / path
    h = hashlib.sha1(f"{path}|{key[1]}|{LINE_V}".encode()).hexdigest()[:16]
    f = Path(cache or C.DATA_DIR / "stems" / "cache") / f"line-{h}.npz"
    try:
        if f.exists() and f.stat().st_mtime >= src.stat().st_mtime:
            z = np.load(f)
            out = (z["P"].astype(float), z["w"].astype(float), float(z["hop"]))
    except Exception:
        out = None
    if out is None:
        import librosa
        try:
            if not src.is_file():
                raise FileNotFoundError(src)
            y, _ = librosa.load(str(src), sr=SR, mono=True, duration=30)
        except Exception:
            _LINES[key] = None
            return None
        P, w = line_of(frames(y), cents)
        out = (P, w, HOP / SR)
        try:  # (through a temp file of its own: two requests measuring the same sample never meet half a file)
            import os
            import tempfile
            f.parent.mkdir(parents=True, exist_ok=True)
            fd, tmp = tempfile.mkstemp(dir=f.parent, prefix=".line-", suffix=".npz")
            try:
                with os.fdopen(fd, "wb") as fh:
                    np.savez_compressed(fh, P=P.astype(np.float16), w=w.astype(np.float16), hop=out[2])
                os.replace(tmp, f)
            except BaseException:
                Path(tmp).unlink(missing_ok=True)
                raise
        except Exception:
            pass
    if len(_LINES) > 256:
        _LINES.clear()
    _LINES[key] = out
    return out


_BUSY = threading.Lock()
WANTED = False  # set by the fit when it meets samples not measured yet


def catch_up():
    """Measure newly mined samples in the background (the server calls this when the fit meets some it doesn't know).
    Never waits; one at a time; gently, so playback isn't disturbed."""
    global WANTED
    if not WANTED or not _BUSY.acquire(blocking=False):
        return False
    WANTED = False

    def go():
        try:
            run(quiet=True, pause=0.02)
        except Exception as e:
            print("notes: catching up failed:", str(e)[:120], flush=True)
        finally:
            _BUSY.release()
    threading.Thread(target=go, daemon=True).start()
    return True
