"""Mashup, the stem mixer: drums, bass, vocals and "other" from different songs, on one tempo and key (docs/plans/stems.md).

    prepare(n_random)             the library pass: separate songs and keep their stems + what the mixer needs to know
    library()                     {track_id: meta}
    render(track, stem, bar0, n, bpm, semis)   -> a cached WAV of those bars, exactly n bars long at bpm
    pick(stem, state)             a part for a slot that fits what's playing (scored, drawn with some randomness)
    info(state)                   the key shift of each slot and how well the pitched parts fit together
    log(kind, state, stem)        what you did with a combination (the legacy log: stem_events)

A part is (track, stem, bar0, n, k): n mixer bars of one stem starting at the song's bar bar0 (a whole or a half bar:
12.5 is the middle of bar 12). k is how many of the
song's bars fill one mixer bar: 1 normally, 2 when the song is about twice the mixer's tempo (played "half-time": two
of its bars per bar), 0.5 when it's about half (one of its bars over two). state is what the mixer is playing:
{bpm, key, slots: {slot id: {stem, track, bar0, n, k, off}}} (off: your own semitone offset on top of the key
shift). There can be any number of slots, several of one stem; a slot without "stem" is the stem its id names.
"""
import hashlib
import re
import json
import tempfile
import time
from contextlib import contextmanager, nullcontext
from pathlib import Path

import numpy as np

from . import basscond, config as C, songkeys
from .db import connect
from .reco import log as RL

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


# ---------------------------------------------------------------- the library

def _meta_path(tid):
    return DIR / f"t{tid}" / "meta.json"


_LIB = {"at": 0, "n": -1, "lib": {}}


SILENT_DB = -30.0   # a stem this far below its song's loudest stem isn't really there (the "drums" of a horn trio)
TARGET_RMS = 0.08   # every rendered part is brought to this loudness (about -22 dBFS), like sketchpad lanes
PEAK_CEILING = 10 ** (-8 / 20)


def has_tops(track):
    return _meta_path(track).with_name("tops.flac").is_file()


def tops_prepared(track, meta=None):
    """Whether the completed metadata records a split."""
    if meta is None:
        try:
            meta = json.loads(_meta_path(track).read_text())
        except FileNotFoundError:
            return False
    return "tops" in meta.get("act", {})


def tops_ready(track, meta=None):
    return has_tops(track) and tops_prepared(track, meta)


def _bar_rms(mono, edges):
    return np.array([np.sqrt(np.mean(mono[a:b] ** 2) + 1e-12) for a, b in zip(edges[:-1], edges[1:]) if b > a])


def _activity(rms):
    return np.clip(rms / (np.quantile(rms, 0.9) + 1e-9), 0, 1).round(3).tolist()


def _measure_levels(tid, m, tops=None):
    """Measure the stems' loudest bars in dBFS and drop stems that are all but silent."""
    import soundfile as sf
    lv = {}
    for k in ROLES:
        f = tops if k == "tops" else DIR / f"t{tid}" / f"{k}.flac"
        if f is None or not f.exists():
            continue
        y, sr = sf.read(str(f), dtype="float32", always_2d=True)
        if k == "drums" and tops is not None:
            y -= sf.read(str(tops), dtype="float32", always_2d=True)[0]
        mono = y.mean(1)
        e = (np.array(m["bars"]) * sr).astype(int)
        rms = _bar_rms(mono, e)
        lv[k] = round(float(20 * np.log10(np.quantile(rms, 0.9) + 1e-9)), 1) if len(rms) else -120.0
    top = max(lv.values()) if lv else 0.0
    m["level"] = lv
    m["stems"] = [k for k in m["stems"] if lv.get(k, -120) >= top + SILENT_DB and lv.get(k, -120) > -55]


def _levels(tid, m):
    tops = _meta_path(tid).with_name("tops.flac") if tops_ready(tid, m) else None
    _measure_levels(tid, m, tops)
    with _cache_output(_meta_path(tid)) as tmp:
        tmp.write_text(json.dumps(m))
    return m


def library():
    """Every prepared song's meta, by track id (re-read after a song is added or topped up)."""
    files = sorted(DIR.glob("t*/meta.json")) if DIR.exists() else []
    versions = {}
    for f in files:
        try:
            versions[f] = f.stat().st_mtime_ns
        except FileNotFoundError:
            continue
    if len(versions) != _LIB["n"] or versions != _LIB["at"]:
        lib = {}
        for f in versions:
            try:
                m = json.loads(f.read_text())
                if "level" not in m:  # prepared before levels were kept
                    m = _levels(int(m["track"]), m)
                    versions[f] = f.stat().st_mtime_ns
                lib[int(m["track"])] = m
            except Exception:
                pass
        _LIB.update(n=len(versions), at=versions, lib=lib)
    return _LIB["lib"]


def make_tops(track, split=None, embed=None):
    """Keep cymbals as their own stem and measure Drums without them."""
    import soundfile as sf
    meta = _meta_path(track)
    m = json.loads(meta.read_text())
    if "drums" not in m["stems"]:
        return None
    if split is None:
        from .percussion import drumsep
        split = drumsep
    if embed is None:
        from . import models
        from .audio import to_mono48

        def embed(seg):
            return models.clap().embed_audio([to_mono48(seg)])[0]

    drums, sr = sf.read(str(meta.with_name("drums.flac")), dtype="float32", always_2d=True)
    pieces = split(drums.T)
    zero = np.zeros_like(drums.T)
    tops = np.clip(sum(pieces.get(k, zero) for k in TOPS_PIECES), -1, 1)
    edges = (np.asarray(m["bars"]) * sr).round().astype(int)
    if "tops" not in m["stems"]:
        m["stems"].append("tops")
    with _cache_output(meta) as tmp_meta, _cache_output(meta.with_name("tops.flac")) as tmp:
        sf.write(str(tmp), tops.T, sr, format="FLAC", subtype="PCM_16")
        stored, _ = sf.read(str(tmp), dtype="float32", always_2d=True)
        for k, mono in (("drums", (drums - stored).mean(1)), ("tops", stored.mean(1))):
            rms = _bar_rms(mono, edges)
            m["act"][k] = _activity(rms)
        b0 = int(np.argmax(np.convolve(rms, np.ones(4), "valid"))) if len(rms) >= 4 else 0
        seg = stored[edges[b0]:edges[min(len(edges) - 1, b0 + 4)]].mean(1)[:sr * 10]
        emb_file = meta.with_name("emb.npy")
        emb = np.load(emb_file)[:len(STEMS)] if emb_file.exists() else np.zeros((len(STEMS), 512), np.float16)
        top_emb = embed(seg) if len(seg) > sr and np.any(seg) else np.zeros(512)
        emb = np.vstack([emb, top_emb]).astype(np.float16)
        kit = []
        for piece in [*(pieces.get(k, zero) for k in ("kick", "snare", "toms")), stored.T]:
            mono = piece.mean(0)
            hops = np.arange(0, len(mono), 512)
            kit.append(np.sqrt(np.add.reduceat(mono ** 2, hops) / np.diff(np.r_[hops, len(mono)])))
        _measure_levels(track, m, tmp)
        for name, data in (("emb.npy", emb), ("kit.npy", np.asarray(kit, np.float16))):
            with _cache_output(meta.with_name(name)) as tmp_array:
                np.save(tmp_array, data)
        tmp_meta.write_text(json.dumps(m))
    return m


def _rough_tops(drums):
    from scipy.signal import butter, sosfiltfilt
    return {"hh": sosfiltfilt(butter(4, 6000, fs=C.SR, btype="highpass", output="sos"), drums, axis=1).astype(np.float32)}


def prepare_track(con, row, separate=True, have=None):
    """Separate one song and keep its stems (FLAC) and meta. Returns the meta, or None if it can't be used (no steady
    4/4 found: nothing to line up).
    have: what mining already worked out for this song, so nothing is done twice: dict(tk=its tempo and key,
    bars=its bar lines, stems=its separated stems)."""
    import librosa
    import soundfile as sf
    from . import models
    from .analyze import SourceFeat, bars, track_tempo_key
    from .audio import decode, to_mono48
    from .policy import classify_track
    if have:
        tk, bt = have["tk"], have["bars"]
    else:
        y = decode(row["path"])
        tk = track_tempo_key(y)
        bt, _ = bars(tk, y, SourceFeat(y))
    bt = np.asarray(bt, float)
    if not tk["tempo_ok"] or len(bt) < 17:
        return None
    if have:
        st = have["stems"]
    elif separate:
        st = models.separate(y)
    else:  # tests: no separator, rough stand-ins from the mix
        h, p = librosa.effects.hpss(y.mean(0))
        st = dict(drums=np.stack([p, p]), bass=np.stack([h, h]) * 0.5, vocals=np.stack([h, h]) * 0.5, other=np.stack([h, h]))
    d = DIR / f"t{row['id']}"
    d.mkdir(parents=True, exist_ok=True)
    nb = len(bt) - 1
    edges = (bt * C.SR).astype(int)
    act, emb = {}, {}
    cl = models.clap()
    for k in STEMS:
        s = np.clip(st[k], -1, 1).astype(np.float32)
        sf.write(str(d / f"{k}.flac"), s.T, C.SR, format="FLAC", subtype="PCM_16")
        m = s.mean(0)
        rms = np.array([np.sqrt(np.mean(m[edges[b]:edges[b + 1]] ** 2) + 1e-12) for b in range(nb)])
        ref = np.quantile(rms, 0.9) + 1e-9
        act[k] = np.clip(rms / ref, 0, 1).round(3).tolist()
        b0 = int(np.argmax(np.convolve(rms, np.ones(4), "valid"))) if nb >= 4 else 0  # its busiest 4 bars
        seg = m[edges[b0]:edges[min(nb, b0 + 4)]][:C.SR * 10]
        emb[k] = cl.embed_audio([to_mono48(seg)])[0].astype(np.float16) if len(seg) > C.SR else None
    harm = (st["bass"] + st["vocals"] + st["other"]).mean(0)
    hop = 2048
    cq = librosa.feature.chroma_cqt(y=harm, sr=C.SR, hop_length=hop)
    chroma = []
    for b in range(nb):
        seg = cq[:, edges[b] // hop:max(edges[b] // hop + 1, edges[b + 1] // hop)].mean(1)
        chroma.append((seg / (np.linalg.norm(seg) + 1e-9)).round(3).tolist())
    np.save(d / "emb.npy", np.stack([emb[k] if emb[k] is not None else np.zeros(512, np.float16) for k in STEMS]))
    policy = row["policy"] or classify_track(row["artist"], row["genre"], row["path"])
    meta = dict(track=row["id"], artist=row["artist"] or "", title=row["title"] or "", bpm=round(float(tk["bpm"]), 2),
                pc=int(tk["pc"]), scale=tk["scale"], camelot=tk["camelot"], bars=bt.round(4).tolist(), act=act,
                chroma=chroma, stems=["vocals"] if policy == "vocals_only" else list(STEMS), separated=bool(separate))
    meta = _levels(row["id"], meta)
    if "drums" in meta["stems"]:
        meta = make_tops(row["id"], split=None if separate else _rough_tops,
                         embed=lambda seg: cl.embed_audio([to_mono48(seg)])[0]) or meta
    if separate and "other" in meta["stems"]:
        try:  # its chords and the key of each stretch (without madmom: its filed key throughout, until a later pass)
            meta = make_chords(row["id"]) or meta
        except ImportError:
            pass
    return meta


def choose(con, n_random=40):
    """Songs to prepare: the sources of your favorites first, then random mined songs. Never reference-only artists."""
    have = set(library())
    ok = "status='done' AND COALESCE(policy,'source') != 'reference' AND tempo_ok=1"
    fav = [r[0] for r in con.execute(f"""SELECT DISTINCT s.track_id FROM favorites f JOIN samples s ON s.path = f.path
                                        JOIN tracks t ON t.id = s.track_id WHERE {ok.replace('status', 't.status')}""")]
    rnd = [r[0] for r in con.execute(f"SELECT id FROM tracks WHERE {ok} AND id IN (SELECT track_id FROM samples) "
                                     "ORDER BY random() LIMIT ?", (n_random * 3,))]
    out = [t for t in fav if t not in have]
    out += [t for t in rnd if t not in have and t not in set(out)][:n_random]
    return out


def choose_new_artists(con, n):
    """n songs by artists Mashup has nothing from yet, one song an artist: the artists you have favorites from first
    (most favorites first, their most-favorited song), then artists at random. Never reference-only artists."""
    norm = lambda a: (a or "").strip().lower()
    have_t = set(library())
    have_a = {norm(m.get("artist")) for m in library().values()}
    ok = "t.status='done' AND COALESCE(t.policy,'source') != 'reference' AND t.tempo_ok=1"
    favs = dict(con.execute("""SELECT s.track_id, COUNT(*) FROM favorites f JOIN samples s ON s.path = f.path
                               GROUP BY s.track_id""").fetchall())
    by = {}
    for r in con.execute(f"SELECT t.id, t.artist FROM tracks t WHERE {ok} AND t.id IN (SELECT track_id FROM samples)"):
        a = norm(r["artist"])
        if a and a not in have_a and r["id"] not in have_t:
            by.setdefault(a, []).append(r["id"])
    rng = np.random.default_rng()
    picks = []
    for a, ids in by.items():
        ids = sorted(ids, key=lambda t: (-favs.get(t, 0), rng.random()))
        picks.append((sum(favs.get(t, 0) for t in ids), rng.random(), ids[0]))
    picks.sort(key=lambda p: (-p[0], p[1]))
    return [p[2] for p in picks[:n]]


def choose_folders(con, folders):
    """Every mined song under these folders (or these files) that Mashup doesn't have yet, in path order. Never
    reference-only artists."""
    have = set(library())
    roots = [Path(f).expanduser().resolve() for f in folders if str(f).strip()]
    ok = "status='done' AND COALESCE(policy,'source') != 'reference' AND tempo_ok=1"
    rows = con.execute(f"SELECT id, path FROM tracks WHERE {ok} AND id IN (SELECT track_id FROM samples) "
                       "ORDER BY path").fetchall()
    under = lambda p: any(p == r or r in p.parents for r in roots)
    return [r["id"] for r in rows if r["id"] not in have and under(Path(r["path"]).resolve())]


def top_up(limit=None, split=None, embed=None, *, standalone=True):
    from .memguard import breathe
    songs = [(tid, m) for tid, m in library().items() if "drums" in m["stems"] and not tops_ready(tid, m)][:limit]
    print(f"TASK making Tops for {len(songs)} songs prepared before", flush=True)
    made = 0
    for k, (tid, m) in enumerate(songs, 1):
        breathe()
        start = time.monotonic()
        try:
            made += make_tops(tid, split, embed) is not None
        except Exception as e:
            print(f"    {m['artist']} - {m['title']}: {e}", flush=True)
        print(f"tops: {k}/{len(songs)} [{made} ready]", flush=True)
        if k == 1:
            secs = time.monotonic() - start
            hours, mins = divmod(round(secs * (len(songs) - 1) / 60), 60)
            eta = f"{hours} h {mins} min" if hours else f"{mins} min"
            print(f"    {secs:.0f} s for this song: about {eta} for the other {len(songs) - 1}", flush=True)
    prefix = "TASK DONE " if standalone else ""
    print(f"{prefix}Tops made for {made} songs", flush=True)
    return made


HARMONY = ("other", "bass")  # the stems whose chords are read


def make_chords(track, chords=None):
    """A prepared song's chord in every bar, and the key of each stretch of it (songkeys), kept in its meta.
    chords: (mono, sr) -> [(start, end, name)]; the recognizer used for pads when left out. -> the meta, or None if
    the song has no Other stem to read chords from."""
    import soundfile as sf
    meta = _meta_path(track)
    m = json.loads(meta.read_text())
    if "other" not in m["stems"]:
        return None
    if chords is None:
        from .pads import chords
    y, sr = None, C.SR
    for k in HARMONY:
        f = meta.with_name(f"{k}.flac")
        if k in m["stems"] and f.is_file():
            a, sr = sf.read(str(f), dtype="float32", always_2d=True)
            a = a.mean(1)
            y = a if y is None else y[:min(len(y), len(a))] + a[:min(len(y), len(a))]
    if y is None:
        return None
    per = songkeys.bar_chords(chords(y, sr), m["bars"])
    m = json.loads(meta.read_text())  # as it is now: reading the audio took a moment
    m["chords"] = per
    m["keys"] = songkeys.local_keys(per, (m["pc"], m["scale"]), m.get("chroma"))
    with _cache_output(meta) as tmp:
        tmp.write_text(json.dumps(m))
    return m


def rekey(track):
    """Work out a song's keys again from the chords already read (after the rules in songkeys changed)."""
    meta = _meta_path(track)
    m = json.loads(meta.read_text())
    if "chords" not in m:
        return None
    m["keys"] = songkeys.local_keys(m["chords"], (m["pc"], m["scale"]), m.get("chroma"))
    with _cache_output(meta) as tmp:
        tmp.write_text(json.dumps(m))
    return m


def chord_up(limit=None, chords=None, *, standalone=True):
    """Chords and keys for the songs prepared before they were kept (about a second a song)."""
    songs = [(tid, m) for tid, m in library().items() if "other" in m["stems"] and "chords" not in m][:limit]
    if not songs:
        return 0
    if chords is None:
        try:
            import madmom  # noqa: F401
        except Exception:
            print("    chords need madmom (see the README): parts keep their song's filed key until then", flush=True)
            return 0
    print(f"TASK reading the chords of {len(songs)} prepared songs", flush=True)
    made = changed = 0
    for k, (tid, m) in enumerate(songs, 1):
        try:
            got = make_chords(tid, chords)
            made += got is not None
            ks = (got or {}).get("keys") or []
            if len(ks) > 1 or (ks and songkeys._major_of(ks[0][1], ks[0][2]) != songkeys._major_of(m["pc"], m["scale"])):
                changed += 1
                print(f"    {m['artist']} - {m['title']} (filed {songkeys.name(m['pc'], m['scale'])}): " + ", ".join(
                    f"bar {s + 1} {songkeys.name(pc, sc)}" for s, pc, sc in ks[:8]), flush=True)
        except Exception as e:
            print(f"    {m['artist']} - {m['title']}: {str(e)[:100]}", flush=True)
        if k % 10 == 0 or k == len(songs):
            print(f"chords: {k}/{len(songs)} [{changed} not in their filed key throughout]", flush=True)
    print(f"{'TASK DONE ' if standalone else ''}chords read for {made} songs ({changed} not in their filed key throughout)", flush=True)
    return made


def prepare(n_random=40, limit=None, separate=True, tops_only=False, new_artists=False, chords_only=False, folders=None):
    from .memguard import breathe
    if chords_only:
        chord_up(limit)
        return
    top_up(limit, split=None if separate else _rough_tops, standalone=tops_only)
    if tops_only:
        return
    chord_up(limit, standalone=False)
    con = connect()
    if folders:
        ids = choose_folders(con, folders)
    else:
        ids = choose_new_artists(con, n_random) if new_artists else choose(con, n_random)
    ids = ids[:limit] if limit else ids
    print(f"TASK preparing stems of {len(ids)} songs for Mashup", flush=True)
    done = 0
    for k, tid in enumerate(ids, 1):
        breathe()
        row = con.execute("SELECT * FROM tracks WHERE id=?", (tid,)).fetchone()
        try:
            m = prepare_track(con, row, separate)
            done += m is not None
            if m is None:
                print(f"    {row['artist']} - {row['title']}: no steady 4/4, skipped", flush=True)
        except Exception as e:
            print(f"    {row['artist']} - {row['title']}: {str(e)[:100]}", flush=True)
        print(f"stems: {k}/{len(ids)} [{done} ready]", flush=True)
    print(f"TASK DONE {done} songs added to Mashup ({len(library())} in all)", flush=True)


# ---------------------------------------------------------------- rendering a part

def src_bars(n, k):
    """How many of the song's bars a part of n mixer bars takes."""
    return max(1, int(n * k + 0.5))


def half_bar(x):
    """A part's first bar to the nearest quarter bar (the track's snap: 1, 1/2 or 1/4 bar); an int when whole, so a whole
    bar's cache keys and file names are as they were."""
    v = round(float(x) * 4) / 4
    return int(v) if v.is_integer() else v


def clean_fades(fade, beats):
    """A stem track's fade in and fade out, (in, out) in beats of its loop as it plays: neither below 0, the two
    together no longer than the loop. (0, 0) for none."""
    fi, fo = (list(fade or ()) + [0, 0])[:2]
    fi = max(0.0, min(float(fi or 0), beats))
    fo = max(0.0, min(float(fo or 0), beats - fi))
    return round(fi, 4), round(fo, 4)


def fade_loop(y, fi, fo, beat):
    """y (channels, frames), a loop, faded in over its first fi beats and out over its last fo (beat: frames a beat),
    each a straight line in level as the mixer plays it (TRACKS.faded) and the Live set's Utility draws it."""
    y = y.copy()
    a, b = int(round(fi * beat)), int(round(fo * beat))
    if a:
        y[:, :a] *= np.arange(a, dtype=np.float32) / a
    if b:
        y[:, -b:] *= np.arange(b, 0, -1, dtype=np.float32)[None, :] / b
    return y


@contextmanager
def _cache_output(out):
    """Publish completed audio and picture files even when requests overlap."""
    with tempfile.NamedTemporaryFile(dir=out.parent, suffix=out.suffix, delete=False) as tmp:
        path = Path(tmp.name)
    try:
        yield path
        path.replace(out)
    finally:
        path.unlink(missing_ok=True)


def tame(ref: np.ndarray) -> np.ndarray:
    """Hold the kit's peaks to PEAK_CEILING with a short, loop-aware gain curve."""
    from scipy.ndimage import maximum_filter1d, minimum_filter1d, uniform_filter1d

    w = int(0.004 * C.SR) | 1
    env = maximum_filter1d(np.abs(ref).max(0), w, mode="wrap")
    gain = np.minimum(1.0, PEAK_CEILING / np.maximum(env, 1e-9))
    return uniform_filter1d(minimum_filter1d(gain, w, mode="wrap"), w, mode="wrap").astype(np.float32)


STRETCHES = (0.5, 1.0, 2.0)  # a piece at twice the speed, as it is, or at half the speed (twice as long)


def clean_cut(cut, nb):
    """A splice as ((first bar, bars, backwards, stretch, repeats), ...); () if there is none. Bars are in half bars
    and inside the song. A piece comes in as [first bar, bars, backwards?, stretch?, repeats?]:
      first bar None: a rest (silence for that many bars);
      stretch: 0.5, 1 or 2: it takes that many times its length to play (its pitch kept);
      repeats: it plays that many times over before the next piece."""
    out = []
    for piece in cut or ():
        piece = list(piece) + [0, 1, 1][max(0, len(piece) - 2):]
        ln = max(0.5, round(float(piece[1]) * 2) / 2)
        st = min(STRETCHES, key=lambda v: abs(v - float(piece[3] or 1)))
        reps = max(1, min(16, int(piece[4] or 1)))
        if piece[0] is None:
            out.append((None, min(ln, 16.0), False, 1.0, reps))
            continue
        b = max(0.0, min(round(float(piece[0]) * 2) / 2, nb - 0.5))
        ln = min(ln, nb - b)
        if ln >= 0.5:
            out.append((b, ln, bool(piece[2]), st, reps))
    return tuple(out)


def cut_key(cut):
    """'2+1,10+0.5r,_+1,4+1s2x3': the pieces as text (r backwards, s stretch, x repeats, _ a rest)."""
    return ",".join(("_" if b is None else f"{b:g}") + f"+{ln:g}" + ("r" if rv else "") + (f"s{st:g}" if st != 1 else "")
                    + (f"x{reps}" if reps > 1 else "") for b, ln, rv, st, reps in cut)


def parse_cut(text):
    out = []
    for piece in (text or "").split(","):
        m = re.fullmatch(r"(_|[\d.]+)\+([\d.]+)(r?)(?:s([\d.]+))?(?:x(\d+))?", piece)
        if m:
            out.append([None if m[1] == "_" else float(m[1]), float(m[2]), bool(m[3]), float(m[4] or 1), int(m[5] or 1)])
    return out or None


def cut_bars(cut):
    """How many of the song's bars a splice takes to play."""
    return sum(ln * st * reps for _, ln, _, st, reps in cut)


# "Clean" on an Other or Vocals track: a separated stem keeps a little of the drums (quiet hits behind the part). A
# second separation pass finds almost none of it; splitting the stem's spectrogram into what holds (horizontal: notes)
# and what strikes (vertical: hits) by median filters, and keeping what holds, does: measured on three 8-bar parts of
# one song, how far the part's onsets follow the drums stem's fell from 0.50-0.61 to 0.09-0.13 (strength 1) for
# 0.4-0.5 dB of level, and to about 0 for 1 dB (strength 2). It can soften the part's own attacks: a switch, off unless
# you turn it on.
CLEANABLE = ("other", "vocals")
CLEAN_MARGIN = {1: 1.0, 2: 2.0}  # cond -> the margin by which a bin must be more held than struck to be kept whole
CLEAN_V = 1


def _declick(y, margin):
    """y (2, n) with its percussive part taken out (librosa's harmonic-percussive split, soft masks). Same length."""
    import librosa
    out = np.zeros_like(y)
    for c in range(y.shape[0]):
        S = librosa.stft(np.ascontiguousarray(y[c]), n_fft=2048, hop_length=512)
        H, _ = librosa.decompose.hpss(S, margin=float(margin), kernel_size=(31, 31))
        out[c] = librosa.istft(H, hop_length=512, length=y.shape[1])
    return out.astype(np.float32)


def render(track, stem, bar0, n, bpm, semis=0.0, k=1, *, legacy=False, with_tops=None, cond=0, cut=None, xf=0, pr=None,
           fade=None, back=False):
    """n mixer bars of a stem from the song's bar bar0 (n * k of its bars), as a WAV exactly n bars long at bpm,
    shifted by semis. bar0 can be a half bar (12.5: from the middle of bar 12). Legacy saves retain the source span
    they played before track editing. -> path

    fade: (in, out) beats (clean_fades): the loop faded in at its start and out at its end, as the mixer plays a track
    with fades (the mixer fades its own copy; this is for the Live set's rendered parts). None or (0, 0): as before.
    back: the whole loop backwards, the exact mirror of the loop as it plays (a splice's pieces, each as it plays, and
    its pitch areas, which stay with the audio they shift), then faded: fade in at the start of what you hear. Its own
    file beside the plain one ("-b"); False: as before.

    cut: a splice, [[first bar, bars], ...] of the song (half bars allowed): those pieces one after the other instead
    of the one stretch from bar0; as long as they add up to at the tempo (their bars / k mixer bars).
    xf: milliseconds of crossfade at every join of a splice (and where the loop comes round): each piece runs on for
    that long into the song after its end, fading out under the next piece as it fades in. 0: a clean cut.
    pr: pitch areas, [[a, b, semis], ...] in 16th steps of the loop as it plays (clean_pr): those steps shifted that
    much more (fit_regions). Drums and tops have none. Without areas the render is exactly as before.
    cond: a bass: its conditioning (basscond.VERSION, "Even"). Other and vocals: "Clean", 1 or 2 (CLEAN_MARGIN): drum
    hits that leaked into the stem taken out of the cut before it is stretched (_declick). Drums and tops: ignored."""
    import soundfile as sf
    from .stretch import signalsmith
    if fade and any(fade):
        plain = render(track, stem, bar0, n, bpm, semis, k, legacy=legacy, with_tops=with_tops, cond=cond, cut=cut, xf=xf, pr=pr,
                       back=back)
        beat = 60.0 / float(bpm) * C.SR
        fi, fo = clean_fades(fade, sf.info(str(plain)).frames / beat)
        if not (fi or fo):
            return plain
        out = plain.with_name(f"{plain.stem}-f{fi:g}-{fo:g}.wav")
        if not out.exists():
            y = sf.read(str(plain), dtype="float32", always_2d=True)[0].T
            with _cache_output(out) as tmp:
                sf.write(str(tmp), fade_loop(y, fi, fo, beat).T, C.SR, subtype="PCM_16")
        return out
    if back:  # (read and written as 16-bit: the mirror sample for sample)
        plain = render(track, stem, bar0, n, bpm, semis, k, legacy=legacy, with_tops=with_tops, cond=cond, cut=cut, xf=xf, pr=pr)
        out = plain.with_name(f"{plain.stem}-b.wav")
        if not out.exists():
            y = sf.read(str(plain), dtype="int16", always_2d=True)[0]
            with _cache_output(out) as tmp:
                sf.write(str(tmp), np.ascontiguousarray(y[::-1]), C.SR, subtype="PCM_16")
        return out
    track, requested = int(track), half_bar(bar0)
    cond = int(cond or 0) if stem == "bass" or stem in CLEANABLE else 0
    if stem == "bass" and cond not in (0, basscond.VERSION):
        raise ValueError(f"unknown bass conditioning version {cond}")
    if stem in CLEANABLE and cond not in (0, *CLEAN_MARGIN):
        raise ValueError(f"unknown clean strength {cond}")
    clean = CLEAN_MARGIN.get(cond) if stem in CLEANABLE else None  # (bass: cond is its conditioning; other, vocals: Clean)
    m = library()[track]
    split = stem in DRUM_ROLES and (tops_prepared(track, m) if with_tops is None else with_tops)
    if stem == "tops" and not split:
        raise KeyError((track, stem))
    semis = round(float(semis), 2) or 0.0
    bt = m["bars"]
    n, k = max(1, int(n)), float(k or 1)
    nb = len(bt) - 1
    old_ns = min(max(1, round(n * k)), max(1, nb - 1))
    ns = old_ns if legacy else min(src_bars(n, k), nb)
    bar0 = max(0, min(requested, nb - ns))
    cut = clean_cut(cut, nb)
    xf = max(0, min(1000, int(round(float(xf or 0))))) if cut else 0
    if cut:
        legacy = False
    L = int(round(16 * (cut_bars(cut) / k if cut else n)))  # the loop's 16th steps, as it plays
    pr = [] if stem in DRUM_ROLES else clean_pr(pr, L, whole=True)  # (a stem's areas: whole steps)

    def cached(start, pitch, version):
        key = f"{track}|{stem}|{start}|{n}|{k}|{float(bpm):.2f}|{pitch}|{version}"
        if cut:  # the pieces say it all (not the stretch they replace)
            key = f"{track}|{stem}|cut|{k}|{float(bpm):.2f}|{pitch}|{version}"
        if cond:
            key += f"|c{cond}"
        if cut:
            key += "|x" + cut_key(cut) + (f"~{xf}" if xf else "")
        if pr:
            key += "|p" + pr_key(pr)
        return CACHE / f"{hashlib.sha1(key.encode()).hexdigest()[:16]}.wav"

    old_geometry = legacy and ns != min(src_bars(n, k), nb)
    suffix = "-legacy" if old_geometry else ""
    drum = stem in DRUM_ROLES
    version = "v7" if split else "v6" if drum else "v4"
    out = cached(bar0, f"{semis:.2f}", version + suffix)
    if out.exists():
        return out
    source = DIR / f"t{track}" / f"{stem}.flac"
    sources = (source.with_name("drums.flac"), source.with_name("tops.flac")) if split else (source,)
    # A prepared stem may have vanished while its previously rendered loop is still playable.
    if drum and not all(path.is_file() for path in sources):
        old = cached(bar0, f"{semis:.2f}", ("v5" if split else "v4") + suffix)
        if old.is_file():
            return old
    if not (split or cond or cut or pr) and (legacy or (ns == old_ns and not source.exists())) and semis.is_integer() and (stem != "drums" or semis == 0):
        old = cached(bar0, int(semis), "v3")
        if old.is_file():
            return old
    CACHE.mkdir(parents=True, exist_ok=True)
    at = lambda x: int(np.interp(x, np.arange(len(bt)), bt) * C.SR)  # a half bar: halfway between its bar lines
    a, b = at(bar0), at(bar0 + ns)  # (a whole bar: its bar line, as before)
    N = int(round((cut_bars(cut) / k if cut else n) * 240.0 / float(bpm) * C.SR))
    mean_bar = float(np.median(np.diff(bt))) * C.SR  # (a rest is this long a bar)

    def read(path):
        if not cut:
            return sf.read(str(path), start=a, frames=b - a, dtype="float32", always_2d=True)[0].T
        X = min(int(xf / 1000 * C.SR), int(min(ln * st for _, ln, _, st, _ in cut) * mean_bar) // 2) if xf else 0
        events = []  # (audio: its body and X more frames to fade out over, body frames), in play order
        for b0, ln, rv, st, reps in cut:
            if b0 is None:  # a rest
                L = int(round(ln * mean_bar))
                events += [(np.zeros((2, L + X), np.float32), L)] * reps
                continue
            L, more = at(b0 + ln) - at(b0), int(np.ceil(X / st))
            if rv:  # backwards: it runs on into what came before it in the song
                lead = min(more, at(b0))
                y = sf.read(str(path), start=at(b0) - lead, frames=L + lead, dtype="float32", always_2d=True)[0].T[:, ::-1]
            else:
                y = sf.read(str(path), start=at(b0), frames=L + more, dtype="float32", always_2d=True)[0].T
            y = np.ascontiguousarray(y)
            if st != 1:  # twice as long, or half: its pitch kept
                y = signalsmith(y, 0.0, st)
                L = int(round(L * st))
            y = np.pad(y[:, :L + X], ((0, 0), (0, max(0, L + X - y.shape[1]))))
            events += [(y, L)] * reps
        total = sum(L for _, L in events)
        if not X:
            out = []
            for y, L in events:
                y = y[:, :L].copy()
                f = min(int(0.002 * C.SR), L // 2)  # 2 ms in and out of every piece: a join never clicks
                if f:
                    ramp = np.linspace(0, 1, f, dtype=np.float32)
                    y[:, :f] *= ramp
                    y[:, -f:] *= ramp[::-1]
                out.append(y)
            return np.concatenate(out, axis=1)
        # crossfaded: every piece fades in over X and runs X past its end (the song's own next moments) fading out,
        # under the piece that follows; the last one's tail lands on the start, where the loop comes round
        t = np.linspace(0, np.pi / 2, X, dtype=np.float32)
        fin, fout = np.sin(t), np.cos(t)  # equal power
        out, o = np.zeros((2, total), np.float32), 0
        for y, L in events:
            y = y.copy()
            y[:, :X] *= fin
            y[:, L:] *= fout
            np.add.at(out, (slice(None), (o + np.arange(L + X)) % total), y)
            o += L
        return out

    def fit_length(y, sm=semis):
        ratio = N / max(1, y.shape[1])
        if sm or abs(ratio - 1) > 1e-3:
            y = signalsmith(y, sm, ratio)
        return np.pad(y[:, :N], ((0, 0), (0, max(0, N - y.shape[1]))))

    def fit_regions(y):
        """fit_length with the pitch areas: each run of steps at one shift stretched on its own, from about 150 ms of
        the loop before it to 150 ms after (read round the loop point, so its edges render as its middle does), cut to
        its span and running 30 ms on into the next run, which fades in over it (equal power, as a splice's joins).
        A run across the loop point is one run; the last run's tail lands on the start. Exactly N frames."""
        runs = []  # [first step, end step, shift]
        for s in range(L):
            r = _pr_at(pr, s)
            if runs and runs[-1][2] == r:
                runs[-1][1] = s + 1
            else:
                runs.append([s, s + 1, r])
        if len(runs) > 1 and runs[0][2] == runs[-1][2]:
            runs[0][0] = runs.pop()[0] - L
        if len(runs) == 1:  # (one shift all through: the loop as a whole)
            return fit_length(y, semis + runs[0][2])
        S = y.shape[1]
        ratio, o = N / max(1, S), lambda s: int(round(s * N / L))
        X = min(int(0.03 * C.SR), min(o(b) - o(a) for a, b, _ in runs) // 2)
        ctx = int(0.15 * C.SR)
        t = np.linspace(0, np.pi / 2, X, dtype=np.float32)
        fin, fout = np.sin(t), np.cos(t)
        out = np.zeros((y.shape[0], N), np.float32)
        for a, b, r in runs:
            oa, ob = o(a), o(b)
            M, s0 = ob - oa + X, oa / ratio
            sa = int(np.floor(s0)) - ctx
            seg = np.take(y, np.arange(sa, int(np.ceil((ob + X) / ratio)) + ctx), axis=1, mode="wrap")
            z = signalsmith(seg, semis + r, ratio)
            at = int(round((s0 - sa) * ratio))
            z = z[:, at:at + M]
            z = np.pad(z, ((0, 0), (0, M - z.shape[1])))
            z[:, :X] *= fin
            z[:, M - X:] *= fout
            out[:, (oa + np.arange(M)) % N] += z
        return out

    def read_clean(path):
        """read(), with what leaked in from the drums taken out (kept by its place in the song: a loop moved back to
        it, or at another tempo or pitch, doesn't work it out again)."""
        if cut:
            return _declick(read(path), clean)
        keep = CACHE / ("cl-" + hashlib.sha1(f"{track}|{stem}|{a}|{b}|{clean}|{CLEAN_V}".encode()).hexdigest()[:16] + ".flac")
        if keep.exists():
            return sf.read(str(keep), dtype="float32", always_2d=True)[0].T
        y = _declick(read(path), clean)
        with _cache_output(keep) as tmp:
            sf.write(str(tmp), y.T, C.SR, format="FLAC", subtype="PCM_24")
        return y

    if split:
        kit, tops = map(read, sources)
        ref = fit_length(kit)
        y = fit_length(kit - tops if stem == "drums" else tops)
    else:
        y = ref = (fit_regions if pr else fit_length)((read_clean if clean else read)(source))
    if cond and stem == "bass":
        y = basscond.condition(y, C.SR)
        # Use the largest PCM-16 sample inside the ceiling on either side of zero.
        limit = np.floor(basscond.P["ceil"] * 32768) / 32768
        np.clip(y, -limit, limit, out=y)
    else:
        rms, peak = float(np.sqrt(np.mean(ref ** 2) + 1e-12)), float(np.abs(ref).max() + 1e-9)
        level = min(TARGET_RMS / rms, 0.9 / peak, 60.0)
        y = y * level
        if drum:
            y *= tame(ref * level)
    f = int(0.002 * C.SR)  # 2 ms in and out: the loop point never clicks
    ramp = np.linspace(0, 1, f, dtype=np.float32)
    y[:, :f] *= ramp
    y[:, -f:] *= ramp[::-1]
    with _cache_output(out) as tmp:
        sf.write(str(tmp), y.T, C.SR, subtype="PCM_16")
    return out


def peaks(track, stem):
    """The whole stem's waveform, one normalized peak byte per 1/400 second."""
    import soundfile as sf

    track = int(track)
    m = library()[track]
    if stem not in ROLES:
        raise KeyError(stem)
    source = DIR / f"t{track}" / f"{stem}.flac"
    split = stem == "drums" and tops_ready(track, m)
    if stem == "tops" and not tops_ready(track, m):
        raise KeyError((track, stem))
    tops = source.with_name("tops.flac")
    out = source.with_name("drums-notops.pk") if split else source.with_suffix(".pk")
    modified = max(source.stat().st_mtime_ns, tops.stat().st_mtime_ns) if split else source.stat().st_mtime_ns
    with sf.SoundFile(source) as audio, (sf.SoundFile(tops) if split else nullcontext()) as hats:
        sr = audio.samplerate
        dur = audio.frames / sr
        n = (audio.frames * PEAK_RATE + sr - 1) // sr
        try:
            cached = out.stat()
        except FileNotFoundError:
            cached = None
        if not cached or cached.st_size != n or cached.st_mtime_ns < modified:
            peak = np.empty(n, dtype=np.float32)
            starts = np.arange(PEAK_RATE) * sr // PEAK_RATE
            for i, block in enumerate(audio.blocks(blocksize=sr, dtype="float32", always_2d=True)):
                if hats is not None:
                    block -= hats.read(len(block), dtype="float32", always_2d=True)
                values = np.maximum.reduceat(np.abs(block.mean(axis=1)), starts[starts < len(block)])
                offset = i * PEAK_RATE
                peak[offset:offset + len(values)] = values
            scale = (np.percentile(peak, 99.9) or peak.max()) if n else 0
            raw = (np.clip(peak / scale, 0, 1) * 255).astype(np.uint8) if scale else np.zeros(n, dtype=np.uint8)
            with _cache_output(out) as tmp:
                tmp.write_bytes(raw.tobytes())
    return dict(path=out, rate=PEAK_RATE, n=n, dur=dur, bars=m["bars"])


def sub_share(path):
    """The share of a rendered part's energy below 100 Hz: near 1 for a pure sub-bass, which small speakers can't
    play (it looks loud and sounds silent on a laptop)."""
    import soundfile as sf
    y, sr = sf.read(str(path), dtype="float32", always_2d=True)
    m = y.mean(1)
    S = np.abs(np.fft.rfft(m)) ** 2
    f = np.fft.rfftfreq(len(m), 1 / sr)
    return round(float(S[f < 100].sum() / (S.sum() + 1e-12)), 3)


# ---------------------------------------------------------------- harmony

def parse_key(key):
    """'Fm' / 'F#' / 'A#m' -> (pitch class, 'minor' | 'major'), or None."""
    if not key:
        return None
    k = key.strip()
    minor = k.endswith("m")
    name = k[:-1] if minor else k
    flats = {"Db": "C#", "Eb": "D#", "Gb": "F#", "Ab": "G#", "Bb": "A#"}
    name = flats.get(name, name)
    return (NOTES.index(name), "minor" if minor else "major") if name in NOTES else None


def key_semis(m, target, bar0=None, ns=None, key=None):
    """The smallest shift that brings a song's key to target (pc, scale); relative major / minor count as the same.
    bar0, ns: the song's bars in question: their own key where the song changes key (songkeys), else its filed key.
    key: (pc, scale) of those bars, when already known (a splice's pieces: _part_key)."""
    if not target:
        return 0
    pc, scale = key or songkeys.key_at(m, bar0, ns)
    tpc, tsc = target
    if scale != tsc:
        tpc = (tpc + 9) % 12 if scale == "minor" else (tpc + 3) % 12
    return ((tpc - pc + 6) % 12) - 6


def _part_key(m, p):
    """The key of the bars a part plays: its loop, or a splice's pieces (the key they spend most time in; render plays
    the pieces, not the run from bar0)."""
    cut = clean_cut(p.get("cut"), len(m["bars"]) - 1) if p.get("cut") else ()
    keys = m.get("keys")
    if cut and keys:
        nb, best, top = len(m["bars"]) - 1, None, 0
        for i, (s, pc, scale) in enumerate(keys):
            e = keys[i + 1][0] if i + 1 < len(keys) else nb
            ov = sum(max(0.0, min(b + ln, e) - max(b, s)) * st * reps for b, ln, _, st, reps in cut if b is not None)
            if ov > top:
                best, top = (pc, scale), ov
        return best or (m["pc"] % 12, m["scale"])
    return songkeys.key_at(m, p.get("bar0"), src_bars(int(p.get("n") or 4), float(p.get("k") or 1)))


def _role(sid, p):
    """The stem a slot plays (older states keyed slots by stem and had no "stem")."""
    return (p or {}).get("stem") or sid


def _parts(state, lib=None):
    """[(slot id, stem, part)] of the slots that hold a prepared song's part."""
    lib = library() if lib is None else lib
    return [(sid, _role(sid, p), p) for sid, p in (state.get("slots") or {}).items()
            if p and p.get("track") is not None and int(p["track"]) in lib]


def target_key(state, skip=None):
    """The mixer's key: the one you set, else the key of the first pitched slot playing (other, bass, vocals): its
    song's key, not counting the slot's own semitones (those move that slot against the key, they don't move the key:
    counting them shifted the slot twice and dragged every other slot along)."""
    k = parse_key(state.get("key"))
    if k:
        return k
    lib = library()
    parts = _parts(state, lib)
    for want in ("other", "bass", "vocals"):  # skip: a slot id that is being replaced
        for sid, stem, p in parts:
            if stem == want and sid != skip:
                m = lib[int(p["track"])]
                return _part_key(m, p)
    return None


def _chroma(m, bar0, n, semis, k=1):
    """The part's harmony per mixer bar: the song's per-bar chromas, paired up (k = 2) or repeated (k = 0.5)."""
    c = _chroma_all(m)[bar0:bar0 + src_bars(n, k)]
    if not len(c):
        return c.copy()
    if k == 2:
        c = np.array([c[i:i + 2].mean(0) for i in range(0, len(c), 2)])
        c /= np.linalg.norm(c, axis=1, keepdims=True) + 1e-9
    elif k == 0.5:
        c = np.repeat(c, 2, axis=0)[:n]
    return np.roll(c, semis, axis=1)


_CHROMA = {}


def _act_all(m, stem):
    """A stem's per-bar activity as an array, made once (as _chroma_all)."""
    src = m["act"][stem]
    got = _CHROMA.get((m.get("track"), stem))
    if got is None or got[0] is not src:
        got = _CHROMA[m.get("track"), stem] = (src, np.array(src, float))
    return got[1]


def _chroma_all(m):
    """A song's per-bar chromas as one array, made once (the dice reads a few bars of it thousands of times a roll).
    Kept with the list it was made from, so a song prepared again is read again."""
    src = m["chroma"]
    got = _CHROMA.get(m.get("track"))
    if got is None or got[0] is not src:
        a = np.array(src, float)
        got = _CHROMA[m.get("track")] = (src, a if a.ndim == 2 else a.reshape(0, 12))
    return got[1]


def still(m, bar0, n, k=1):
    """How still the part's own harmony is: each bar's chroma against the part's mean (1 = one chord throughout)."""
    c = _chroma(m, bar0, n, 0, k)
    if len(c) < 2:
        return 1.0
    mean = c.mean(0)
    mean /= np.linalg.norm(mean) + 1e-9
    return float(np.mean(c @ mean))


def fit(a, b):
    """How well two parts' harmony agrees, 0..1: the mean cosine of their per-bar chromas after transposition, each
    looped to a common length. a, b: (meta, bar0, n, semis[, k])."""
    return _fit(_chroma(*a), _chroma(*b))


def _fit(ca, cb):
    """fit() of two parts' chromas."""
    if not len(ca) or not len(cb):
        return 0.0
    L = int(np.lcm(len(ca), len(cb)))
    L = min(L, 16)
    ia, ib = np.arange(L) % len(ca), np.arange(L) % len(cb)
    return float(np.mean(np.sum(ca[ia] * cb[ib], axis=1)))


def _semis(state, stem, part, lib, target=None):
    off = int(part.get("off") or 0)
    if stem in DRUM_ROLES:
        return off
    m = lib[int(part["track"])]
    return key_semis(m, target or target_key(state), key=_part_key(m, part)) + off


def info(state):
    """Per slot: the semitones it is shifted by (key shift + your offset). And the fit of the pitched parts playing.
    A bass, vocals or other part with pitch areas: pr, each area with the chord it plays there (the one its beats hold
    most, moved as the area moves it)."""
    lib, tk = library(), target_key(state)
    out, parts = {}, []
    for sid, s, p in _parts(state, lib):
        m = lib[int(p["track"])]
        sm = _semis(state, s, p, lib, tk)
        out[sid] = dict(semis=sm, src_bpm=m["bpm"], key=songkeys.name(*_part_key(m, p)))
        pr = clean_pr(p.get("pr"), round(16 * _line(m, p)[0]), whole=True) if s in PITCHED and p.get("pr") else []
        if pr:
            con = _db()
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
                key=(NOTES[tk[0]] + ("m" if tk[1] == "minor" else "")) if tk else None)


# ---------------------------------------------------------------- learning what you like

def _db():
    con = connect()
    con.execute("""CREATE TABLE IF NOT EXISTS stem_events (ts REAL, kind TEXT, stem TEXT, track INTEGER, bar0 INTEGER,
                   n INTEGER, x TEXT, y INTEGER, w REAL)""")
    return con


_EMB = {}


def _emb(tid, stem):
    f = DIR / f"t{tid}" / "emb.npy"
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
    acc = {}
    for r in con.execute("SELECT stem, track, y, w FROM stem_events"):
        try:
            e = _emb(r["track"], r["stem"])
        except Exception:
            continue
        d = acc.setdefault(r["stem"], [np.zeros(512), np.zeros(512)])
        d[1 if r["y"] else 0] += r["w"] * e
    return {s: tuple(v / (np.linalg.norm(v) + 1e-9) if np.linalg.norm(v) else None for v in d) for s, d in acc.items()}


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
    from .reco.rejected import Rejections
    key = _sig(con, "stem_events", "reco_outcomes")
    got = _SCORING.get("rej")
    if not got or got[0] != key or time.time() - got[1].now > 600:
        got = _SCORING["rej"] = (key, Rejections.load(con))
    return got[1]


def _loso(con):
    """'sound' (like - dislike centres) with each song's own events left out: (track, stem) -> value."""
    from .reco.models.mashup import loso_sound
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
    from .reco import live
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


def _tone_masks(m):
    """(bars, 12) of 0/1: each bar's chord tones (its three strongest notes where no chord is known). Made once."""
    from .songkeys import parse
    src = m["chroma"]
    got = _CHROMA.get((m.get("track"), "tones"))
    if got is None or got[0] is not src:
        C_, chords = _chroma_all(m), m.get("chords") or []
        M = np.zeros((len(C_), 12))
        for b in range(len(C_)):
            c = parse(chords[b]) if b < len(chords) else None
            if c:
                M[b, [(c[0] + iv) % 12 for iv in ((0, 3, 7) if c[1] else (0, 4, 7))]] = 1
            elif C_[b].any():
                M[b, np.argsort(-C_[b])[:3]] = 1
        got = _CHROMA[m.get("track"), "tones"] = (src, M)
    return got[1]


def stem_target(state, n, slot=None, lib=None, con=None):
    """How a stem part's fit is scored here (reco.live, stemfit) -> ("old",) or ("new", A, cents, W): A (n, 12) is what
    each note of a bar's chord is worth against what the other tracks play (a third for one of their chord tones, minus
    a third outside the key: cycle_target, over the cycle the tracks you hear make together, averaged onto these n
    bars), None with nothing pitched heard; cents their shared tuning (or None); W (n, 12) the worths a one-shot's
    notes are scored with (CHORD, SCALE, AVOID, OUT), for the notes the part's bars play (stemfit new; None with
    stemfit chords, the chord names alone, or nothing heard)."""
    from .reco import live
    mode = live.policy("stemfit")
    if mode == "old":
        return ("old",)
    W, cents = _cycle_long(state, n, skip=slot, lib=lib, con=con)
    if W is None:
        return ("new", None, cents, None)
    n = max(1, int(n))
    return ("new", _fold((((W == CHORD) | (W == CLASH)) * 1.0 - (W == OUT) * 1.0) / 3.0, n), cents,
            _fold(W, n) if mode == "new" else None)


def _bars_at(bar0, n, k, L):
    """The song's bars under the scored track's L bars (n bars of the mixer, k of the song's per mixer bar)."""
    return bar0 + ((np.arange(L) % max(1, n)) * k).astype(int)


def _heard_bars(bar0, n, k, L, back=False):
    """_bars_at as you hear them: backwards (a stem track's reverse), each pass of the n bars last bar first."""
    if not back:
        return _bars_at(bar0, n, k, L)
    n = max(1, n)
    return bar0 + (((n - 1 - np.arange(L) % n) * k)).astype(int)


def chord_fit(m, bar0, n, semis, k, A, sure=False, back=False):
    """How well a part's chords sit on the other tracks', bar by bar: 1 = every chord tone is one of theirs, 0.5 =
    none is but all are in the key, 0 = all outside the key. On 21 saved parts this ranked the saved part above a
    random candidate 74% of the time [67, 81]; the cosine of the bars' chromas it replaces, 54% [44, 65]. Alone (stemfit
    chords) it ties every part of one chord that lands on the others' at 1.0, whatever notes it plays: part_fit.
    back: the part played backwards (Shape): its bars last first against the rows."""
    M = _tone_masks(m)
    idx = _heard_bars(bar0, n, k, len(A), back)
    ok = idx < len(M)
    if not ok.any():
        return 0.5
    return _chord_rows(m, idx[ok], semis, A[ok] if back else A[:int(ok.sum())], sure)


def _chord_rows(m, idx, semis, A, sure=False):
    """chord_fit of the song's bars idx against the rows A (one each)."""
    v = np.sum(np.roll(_tone_masks(m)[idx], int(semis), axis=1) * A, axis=1)
    if sure:  # (a chord named on a bar with little standing out as notes: weak evidence, taken toward 0.5)
        v = v * _sure(m, idx)
    return float(0.5 + 0.5 * np.mean(v))


def _shares(m):
    """(bars, 12): the share of each bar's harmony (the song's chroma, bass + vocals + other) on each note, its floor
    (the bar's median) taken off, as a one-shot's chroma is before it is measured. A silent bar: all 0. Made once."""
    return _notes_on_file(m)[0]


def _clarity(m):
    """(bars,): how much of each bar stands out as notes: its chroma's energy above the bar's median over all of it
    (in the library a clear part's bars about 0.4-0.7, a noisy or chaotic one's 0.2-0.3; silent: 0). Made once."""
    return _notes_on_file(m)[1]


def _notes_on_file(m):
    src = m["chroma"]
    got = _CHROMA.get((m.get("track"), "shares"))
    if got is None or got[0] is not src:
        C_ = _chroma_all(m)
        P = np.maximum(C_ - np.median(C_, axis=1, keepdims=True), 0) if len(C_) else C_.copy()
        q = P.sum(1) / (np.abs(C_).sum(1) + 1e-9)
        P = P / (P.sum(1, keepdims=True) + 1e-9)
        got = _CHROMA[m.get("track"), "shares"] = (src, P, q)
    return got[1], got[2]


def _sure(m, idx):
    """How far each of these bars' notes can be believed: its clarity over CLEAR_T, at most 1."""
    return np.minimum(1.0, _clarity(m)[idx] / CLEAR_T)


def notes_fit(m, bar0, n, semis, k, W, back=False):
    """How well the notes a part's bars play sit on the other tracks', read as a one-shot's are: each bar's shares
    times what each note is worth there (W: 1 chord tone, 0.25 in the key, 0 a semitone above a chord tone, -1
    outside the key), cut to 0..1, and taken down toward CLEAR_LOW where little of the bar stands out as notes (a
    noisy bar with a little on the right notes would otherwise score as a clear chord: _sure); the mean over the
    bars that sound. None when none does."""
    idx = _heard_bars(bar0, n, k, len(W), back)
    ok = idx < len(_shares(m))
    return _notes_rows(m, idx[ok], semis, W[ok])


def _notes_rows(m, idx, semis, W):
    """notes_fit of the song's bars idx against the rows W (one each)."""
    S = np.roll(_shares(m)[idx], int(semis), axis=1)
    on = S.sum(1) > 0.5
    if not on.any():
        return None
    v, c = np.clip(np.sum(S[on] * W[on], axis=1), 0.0, 1.0), _sure(m, idx[on])
    return float(np.mean(c * v + (1 - c) * CLEAR_LOW))


def part_fit(m, bar0, n, semis, k, tgt, back=False):
    """A stem part's harmony fit against stem_target()'s tgt: its chords (chord_fit), and with stemfit new also the
    notes its bars play (notes_fit), FIT_MIX of the way: two parts with the same chords no longer tie, and one whose
    chord names fit while its notes don't scores lower."""
    new = len(tgt) > 3 and tgt[3] is not None
    f = chord_fit(m, bar0, n, semis, k, tgt[1], sure=new and CLEAR_CHORDS, back=back)
    g = notes_fit(m, bar0, n, semis, k, tgt[3], back=back) if new else None
    return f if g is None else float((1 - FIT_MIX) * f + FIT_MIX * g)


def tune_ct(con, track, cents, own=0.0):
    """The cents that bring a song to the tuning the other tracks share (0 when either isn't known steadily, or they
    are within 8 cents: that can't be heard). On the saved mixes, saved parts sat closer in tuning to their mashup than
    random candidates did (74% [65, 83]). The long way round when that is the way that keeps its named notes on the
    others' (-45 to their +45: +90, not -10, which plays its C as their B), so it sounds where it is scored: up to a
    semitone either way."""
    from . import notes as NT
    t = NT.song_tuning(con).get(int(track))
    if cents is None or t is None or t[1] < NT.STEADY:
        return 0
    d = t[0] + own - cents
    return -int(round(d)) if abs(d) >= 8 else 0


def features(stem, m, bar0, n, state, lib, taste, target, k=1, slot=None, others=None, tgt=None, off=0, ct=None, con=None):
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
        from . import notes as NT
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
    x = [act, -abs(float(np.log(ratio))) - (0.05 if k != 1 else 0.0), -abs(semis + off),
         float(np.mean(fits)) if fits else 0.5, snd, st]
    return x, semis, ratio


def _candidates(stem, state, lib, taste, target, w, n, skip, only=None, any_tempo=False, slot=None, per=4, plus=None,
                off=0, ct=None, con=None):
    """Scored candidate parts: per song its four most active stretches (on 4-bar phrases), each also tried starting
    1-3 bars later when there's harmony to fit (the chords may line up better a bar or two on). plus(stem, track,
    bar0, n) -> (taste term, penalty), added to each part's score (scoring()).
    off, ct: the slot's own (its takes: alts). -> [(score, track, bar0, semis, x, k, score without the taste term)]"""
    ear = _heard(state)
    ctx = stem in PITCHED and any(sid != slot and s_ in PITCHED and sid in ear for sid, s_, _ in _parts(state, lib))
    cands = []
    tgt = stem_target(state, n, slot, lib, con) if stem in PITCHED else None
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
        kr = best_k(m, state.get("bpm") or m["bpm"], stem)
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
                x, semis, _ = features(stem, m, b + sh, n, state, lib, taste, target, k, slot, others, tgt, off, ct, con)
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


def pick(stem, state, avoid=(), n=None, rng=None, track=None, slot=None, rec=None):
    """A part of this stem for a slot (slot: its id; the stem's name when left out): scored against what the other
    slots play, drawn from the best with some randomness. track: from this song (you chose it): its best-fitting
    bars, whatever its tempo.

    Exploring: the draw is over songs, not parts (each song's best part), from the best-scoring quarter of them, with a
    chance that falls off by rank more than by score (by score alone, five songs took two thirds of the deals out of 180). The
    songs this slot dealt lately (avoid, up to a quarter of what's on offer) sit out, so a run of deals moves through
    the library before any song comes back.

    rec: a dict to fill with what was on offer (for deal()): the context, each song's best part with its score and
    its exact chance of being drawn, the policy."""
    slot = slot or stem
    rng = rng or np.random.default_rng()
    lib, con = library(), _db()
    sco = scoring(con)
    w, taste, plus, n_rated = sco["w"], sco["taste"], sco["plus"], sco["policy"]["rated"]
    cur = (state.get("slots") or {}).get(slot) or {}
    n = int(n or cur.get("n") or 4)
    target = target_key(state, skip=slot)
    if track is not None:
        cands = _candidates(stem, state, lib, taste, target, w, n, set(), only=int(track), any_tempo=True, slot=slot,
                            plus=plus)
    else:
        # a part from a song that's already playing in another slot wouldn't be recombining: only if nothing else fits
        playing = {int(p["track"]) for sid, _, p in _parts(state, lib) if sid != slot}
        offer = sum(stem in m["stems"] for m in lib.values())
        avoid = [int(t) for t in avoid if t is not None][-max(2, offer // 4):]
        cands = _candidates(stem, state, lib, taste, target, w, n, set(avoid) | playing | {cur.get("track")}, slot=slot,
                            plus=plus)
        relaxed = not cands
        if relaxed:
            cands = _candidates(stem, state, lib, taste, target, w, n, {cur.get("track")}, slot=slot, plus=plus)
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
                       parts=len(cands), rank=k_)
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
        tgt = stem_target(state, n, slot, lib, con)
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
            # notes, SAMPLE_CLEAR_T; 7: drawn from the best DRAW_OVER; 8: chord tones a semitone apart count CLASH;
            # 9: one-shots and pads drawn over songs, _song_draw; 10: a dealt one-shot or pad plays at the offset
            # that fits best where its hits play, deal_off)
SHOWN = 40  # candidates kept per impression (the rest: their count and their total chance)
_STASH = {}  # prefetched deals not heard yet: token -> (surface, record); written once the browser plays one


def _warn(what, e):
    import sys
    print(f"stems: {what} not recorded: {type(e).__name__}: {e}", file=sys.stderr)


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
    con = connect()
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


# ---------------------------------------------------------------- one-shots
# A one-shot slot plays a library sample (a vocal chop, a short phrase, a stab) at chosen steps of a cycle of bars,
# instead of looping a stem. The sample is shifted to the mixer's key by the browser (the conform endpoint), so here
# it only has to be chosen: by how well its notes sit on the chords of some bar, and by your taste model's score.

_OS = {"n": -1}


_BYPATH = dict(key=None, rows={})


def _sample_row(con, path):
    """A sample's row by its path (id, path, key, scale, key_from, category, chroma, track_id) or None, from a map of
    the whole table kept in memory: the table has no index on path, so each lookup by path reads all of it (30 ms
    with 30,000 samples; a mashup with a dozen one-shot tracks asked dozens of times a change). Reloaded when the
    number of samples changes."""
    db = con.execute("PRAGMA database_list").fetchone()[2]
    key = (db, con.execute("SELECT COUNT(*) FROM samples").fetchone()[0])
    if _BYPATH["key"] != key:
        cur = con.execute("SELECT id, path, key, scale, key_from, category, chroma, track_id, dur FROM samples")
        cols = [d[0] for d in cur.description]
        _BYPATH.update(key=key, rows={r[1]: dict(zip(cols, r)) for r in cur})
    return _BYPATH["rows"].get(path)


def _oneshots(con):
    n = con.execute("SELECT COUNT(*) FROM samples").fetchone()[0]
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


def cycle_harmony(state, n, lib=None):
    """The harmony the pitched slots make in each bar of an n-bar cycle: (n, 12) unit chromas, or None with none."""
    lib = library() if lib is None else lib
    target, ear = target_key(state), _heard(state)
    H = np.zeros((n, 12))
    for sid, stem, p in _parts(state, lib):
        if stem in PITCHED and sid in ear:
            c = _chroma(lib[int(p["track"])], int(p["bar0"]), int(p["n"]), _semis(state, stem, p, lib, target),
                        float(p.get("k") or 1))
            if len(c):
                H += c[np.arange(n) % len(c)]
    if not H.any():
        return None
    return H / (np.linalg.norm(H, axis=1, keepdims=True) + 1e-9)


_SCALE = dict(major=(0, 2, 4, 5, 7, 9, 11), minor=(0, 2, 3, 5, 7, 8, 10))
CHORD, SCALE, AVOID, OUT, LOOSE = 1.0, 0.25, 0.0, -1.0, -0.3  # what a note is worth against a bar (cycle_target)
# a chord tone a semitone from another chord tone of the bar (two tracks' chords that disagree: a D chord over an F#m
# bass makes C# and D both chord tones) rubs against it: worth CLASH. Counted in full, a sample on D and C# scored as
# well as one on the F# and A both chords share, and a 4-note union tied dozens of samples at 95-100%.
CLASH = 0.5
# a stem part's notes on a bar with little standing out as notes (clarity under CLEAR_T) are taken toward CLEAR_LOW
# (notes_fit, _sure); its chord name on such a bar is taken at its word unless CLEAR_CHORDS (that measured worse):
# docs/plans/stems.md
CLEAR_T, CLEAR_LOW, CLEAR_CHORDS = 0.4, 0.25, False
# a one-shot's or pad's fit likewise, by how much of the sample stands out as notes (notes.clear): its profile sums to 1
# whatever the floor, so a mostly noisy sample with a little on the right notes scored as a clear chord
SAMPLE_CLEAR_T, SAMPLE_CLEAR_LOW = 0.4, 0.25
FIT_MIX = 0.5  # a stem part's fit: how much of it is the notes its bars play (part_fit), the rest its chord names
FIT_W = dict(old=4.0, new=2.5)  # the fit's weight in the dice's score (the new fit spreads wider than the old)


def _sample_slots(state, skip=None):
    """[(slot id, part)] of the one-shot and pad tracks that hold a sample."""
    return [(sid, p) for sid, p in (state.get("slots") or {}).items()
            if p and p.get("sample") and not str(p["sample"]).startswith("stem:") and sid != skip]


# ---------------------------------------------------------------- pitch areas
# A one-shot, vocal one-shot or pad track can have areas of its cycle played at another pitch: "pr", a list of
# [a, b, semis] with a, b in 16th steps of one pass of the track's loop (16 * n) and semis added on top of the shift it
# plays at anyway (the key, your semitones and cents): to a cent (2.25: up 2 st 25 ct). pitch_options lists every
# shift an area can go to, best fit first.

PR_MAX = 12  # semitones an area can move, either way


def _pr_s(v):
    """An area's shift, to a cent: a whole number where it is one (so whole-semitone areas read, write and key the
    render cache as they always did)."""
    v = round(float(v), 2)
    return int(v) if v == int(v) else v


def _pr_n(v):
    """A place in 16th steps, to a quarter of a step: a whole number where it is one (so whole-step areas read and
    write as they always did)."""
    v = round(float(v) * 4) / 4
    return int(v) if v == int(v) else v


def clean_pr(pr, L, whole=False):
    """Areas as they play: [[a, b, semis], ...] inside 0..L, sorted, not overlapping (a later area wins where it
    overlaps an earlier one), equal neighbours merged, 0 dropped; [] for none.
    a and b are 16th steps, to a quarter of a step on a one-shot or pad track (whole numbers stay whole numbers).
    whole: a stem track's areas, on whole steps only (its loop is re-rendered beat by beat): fractions are cut off."""
    L = max(0, int(L))
    rows = []
    for x in pr or ():
        try:
            a, b, sm = float(x[0]), float(x[1]), _pr_s(x[2])
            a, b = (int(a), int(b)) if whole else (_pr_n(a), _pr_n(b))
        except (TypeError, ValueError, IndexError, OverflowError):
            continue
        rows.append((a, b, max(-PR_MAX, min(PR_MAX, sm))))
    q = 4 if any(a != int(a) or b != int(b) for a, b, _ in rows) else 1
    at = [0] * (L * q)
    for a, b, sm in rows:
        for i in range(max(0, int(round(a * q))), min(L * q, int(round(b * q)))):
            at[i] = sm
    out = []
    for i, sm in enumerate(at):
        if out and out[-1][1] == i and out[-1][2] == sm:
            out[-1][1] = i + 1
        elif sm:
            out.append([i, i + 1, sm])
    return out if q == 1 else [[_pr_n(a / q), _pr_n(b / q), sm] for a, b, sm in out]


def pr_key(pr):
    """'0-16+3,32-48-2': the areas as text (parse_pr reads it back); a quarter step as '8.5-9.25+12', cents as '0-16+2.25'."""
    return ",".join(f"{_pr_n(a)}-{_pr_n(b)}{_pr_s(sm):+}" for a, b, sm in pr or ())


def parse_pr(text):
    out = []
    for t in str(text or "").split(","):
        m = re.fullmatch(r"(\d+(?:\.\d+)?)-(\d+(?:\.\d+)?)([+-]\d+(?:\.\d+)?)", t.strip())
        if m:
            out.append([_pr_n(m[1]), _pr_n(m[2]), _pr_s(m[3])])
    return out


def _pr_at(pr, step):
    """The semitones the area holding this 16th step adds (0 outside every area), to a cent (_pr_s)."""
    for a, b, sm in pr or ():
        if a <= step < b:
            return _pr_s(sm)
    return 0


def _slot_shift(p, target, con):
    """The semitones a one-shot or pad slot sounds at, as playback shifts it: its sample's filed key to the mixer's key
    now, plus its offset (its stored semis is the shift when it was dealt: stale once the key moved). The sample is
    looked up where the slot doesn't say; its stored semis where the key can't be known."""
    off = int(p.get("off") or 0)
    if "key" in p and "cat" in p:
        key, cat = p["key"], p["cat"]
    else:
        r = _sample_row(con, p["sample"])
        if r is None:
            return int(p.get("semis") or 0) + off
        key = (r["key"] + ("m" if r["scale"] == "minor" else "")) if r["key_from"] != "none" and r["key"] else None
        cat = r["category"]
    if not key or cat == "Percussion" or not target:
        return off
    k = parse_key(key)
    if k is None:
        return int(p.get("semis") or 0) + off
    return key_semis(dict(pc=k[0], scale=k[1]), target) + off


def _heard(state):
    """The slot ids you hear: not muted, and soloed when any slot is (the browser's rule: apply, BL.audible). Only these
    count as harmony for the others."""
    slots = state.get("slots") or {}
    solo = any(p and p.get("solo") for p in slots.values())
    return {sid for sid, p in slots.items() if p and not p.get("mute") and (not solo or p.get("solo"))}


Q = 4          # points a bar at which a track's harmony is read (the middle of each beat: half bars of a splice show)
CYCLE_CAP = 32  # bars: tracks whose loops line up only after longer than this are read over this many


def _line(m, p):
    """A part as it plays: (its loop's length in mixer bars, at(t) -> the song's bar t mixer bars in, None in a rest).
    A splice's pieces one after the other (backwards ones read backwards, stretched ones slower), as render plays them;
    else n * k of the song's bars from bar0 over n mixer bars."""
    nb = len(m["bars"]) - 1
    k = float(p.get("k") or 1)
    cut = clean_cut(p.get("cut"), nb) if p.get("cut") else ()
    if cut:
        segs, t0 = [], 0.0
        for b, ln, rv, st, reps in cut:
            d = ln * (1 if b is None else st) / k
            for _ in range(reps):
                segs.append((t0, d, b, ln, rv))
                t0 += d

        def at(t):
            for a, d, b, ln, rv in segs:
                if t < a + d:
                    if b is None:
                        return None
                    f = min(max((t - a) / d, 0.0), 1.0)
                    return min(int(b + ln * (1 - f if rv else f) - (1e-9 if rv else 0)), nb - 1)
            return None
        return t0, at
    n = max(1, int(p.get("n") or 4))
    ns = min(src_bars(n, k), nb)
    b0 = max(0, min(half_bar(p.get("bar0") or 0), nb - ns))
    return float(n), lambda t: min(int(b0 + t * ns / n), nb - 1)


def _shot_part(sample):
    """The part a stem one-shot plays ("stem:<track>:<stem>:<bar0>:<n>:<k>:<semis>:...[:<cut>~<xf>]") -> (track, part,
    semis it was rendered at), or None."""
    try:
        _, track, stem, bar0, n, k, semis, *rest = str(sample).split(":")
        more = rest[2] if len(rest) > 2 else ""
        part = dict(stem=stem, bar0=half_bar(bar0), n=int(n), k=float(k), cut=parse_cut(more.partition("~")[0]))
        return int(track), part, float(semis)
    except (ValueError, IndexError):
        return None


def _named(tq, cents, T):
    """The semitones a song's named notes sound away from where they're named, against the others' tuning T, once moved
    by `cents` beyond the whole semitones: a song at -45 raised 90 to the others' +45 sounds on its named notes (0); one
    at -45 lowered 10 to their +45 the short way sounds a semitone down (-1). Without a believed tuning, the cents round."""
    from . import notes as NT
    if tq is None or tq[1] < NT.STEADY:
        return int(round(float(cents) / 100))
    return int(round((tq[0] + float(cents) - float(T or 0.0)) / 100))


def _cycle_lines(state, skip=None, lib=None, con=None):
    """The tracks you hear (but skip), each as it plays round its own loop: ([(its period in quarter bars, the tones
    at each quarter of it, its level)], the tuning the stem parts share or None, the mixer's key)."""
    from . import notes as NT
    lib = library() if lib is None else lib
    con = con or _db()
    target = target_key(state, skip=skip)
    ear = _heard(state)
    known = NT.song_tuning(con)
    lines = []   # (its period in quarter bars, the tones at each quarter of it)
    parts, tune = [], []
    for sid, stem, p in _parts(state, lib):
        if stem not in PITCHED or sid == skip or sid not in ear:
            continue
        tq = known.get(int(p["track"]))
        parts.append((lib[int(p["track"])], p, _semis(state, stem, p, lib, target), tq, float(p.get("ct") or 0)))
        if tq is not None and tq[1] >= NT.STEADY:
            tune.append(tq[0] + float(p.get("ct") or 0))
    shots = []   # stem parts turned into one-shots: heard where their hits fall, at the shift stored with them
    for sid, p in (state.get("slots") or {}).items():
        if p and str(p.get("sample") or "").startswith("stem:") and sid != skip and sid in ear:
            got = _shot_part(p["sample"])
            if got and got[0] in lib and got[1]["stem"] in PITCHED:
                tq = known.get(got[0])
                c = 100 * (got[2] + int(p.get("off") or 0)) + float(p.get("ct") or 0)  # all it is moved by, in cents
                shots.append((lib[got[0]], got[1], c, tq, p))
                if tq is not None and tq[1] >= NT.STEADY:
                    tune.append(tq[0] + c)
    cents = None
    if tune:  # the circular mean: +45 and -45 cents are 10 apart, not 90
        z = np.exp(2j * np.pi * np.array(tune) / 100).mean()
        cents = float(np.angle(z) / (2 * np.pi) * 100)
    for m, p, semis, tq, ct in parts:
        ln, at = _line(m, p)
        M, P = _tone_masks(m), max(1, int(round(Q * ln)))
        # (a retune the short way past the others' grid lands a semitone off; an area's cents count as a retune does)
        sh = lambda r: semis + round(r) + _named(tq, ct + 100 * (r - round(r)), cents)
        pr = clean_pr(p.get("pr"), round(16 * ln), whole=True) if p.get("pr") else ()
        tones = []
        for q in range(P):  # (in a pitch area: moved as the render moves it, by the step in the middle of the beat)
            b, r = at((q + 0.5) / Q), _pr_at(pr, q * 4 + 2)
            tones.append(set() if b is None or b >= len(M) else {(int(i) + sh(r)) % 12 for i in np.where(M[b])[0]})
        if p.get("back"):  # (played backwards: the same beats, last first)
            tones.reverse()
        lines.append((P, tones, _gain(p)))
    for m, part, c, tq, p in shots:
        ln, at = _line(m, part)
        M, sh = _tone_masks(m), lambda r: round(r) + _named(tq, c + 100 * (r - round(r)), cents)  # (an area's cents: as a retune)
        pn, ev = max(1, int(p.get("n") or 1)), max(1, int(p.get("every") or 1))
        P = Q * pn * ev
        tones = [set() for _ in range(P)]
        tr = p.get("trim") or [0, 1]
        a, b = (float(tr[0]), float(tr[1])) if tr[1] - tr[0] > 0.005 else (0.0, 1.0)  # (the piece you trimmed it to)
        steps = sorted(int(s) for s in (p.get("steps") or []) if int(s) < 16 * pn)
        pr = clean_pr(p.get("pr"), 16 * pn)
        for s in steps:
            r = _pr_at(pr, s)  # (a hit plays at the pitch of the area it starts in, tape-style)
            rate = 2 ** ((int(p.get("off") or 0) + float(p.get("ct") or 0) / 100 + r) / 12)  # (played faster when raised)
            end = dur = max(1, int(round(Q * (b - a) * ln / rate)))
            if p.get("hold"):  # held: cut at the next hit
                nxt = [x for x in steps if x > s]
                end = min(dur, (((nxt[0] if nxt else steps[0] + 16 * pn * ev) - s) * Q) // 16 or 1)
            for d in range(end):
                bar = at(a * ln + (d + 0.5) / Q * rate)
                if bar is not None and bar < len(M):
                    tones[(s * Q // 16 + d) % P] |= {(int(i) + sh(r)) % 12 for i in np.where(M[bar])[0]}
        lines.append((P, tones, _gain(p)))
    got = NT.notes(con)
    for sid, p in _sample_slots(state, skip):
        if p["sample"] not in got or sid not in ear:
            continue
        g = got[p["sample"]]  # (on the notes it sounds: the key now, and a retune that crosses half a semitone)
        prof = np.roll(g[0], _slot_shift(p, target, con) + NT.crossed(g[1], g[2], p.get("ct")))
        loud = {int(i) for i in np.where(prof >= max(0.2, 0.5 * prof.max()))[0]} if prof.any() else set()
        pn, ev = max(1, int(p.get("n") or 1)), max(1, int(p.get("every") or 1))
        steps = [int(st) for st in (p["steps"] if p.get("steps") is not None else [0]) if int(st) < 16 * pn]
        if not steps:  # (no hits: it plays nothing)
            continue
        hit = set(range(pn * ev)) if p.get("hold") else {st // 16 for st in steps}
        pr = clean_pr(p.get("pr"), 16 * pn)
        if not pr:
            lines.append((Q * pn * ev, [loud if q // Q in hit else set() for q in range(Q * pn * ev)], _gain(p)))
            continue
        ct0 = float(p.get("ct") or 0)  # (an area's cents: named as a retune is, past half a semitone)
        by = lambda r: round(r) + NT.crossed(g[1], g[2], ct0 + 100 * (r - round(r))) - NT.crossed(g[1], g[2], ct0)
        moved = lambda r: {(i + by(r)) % 12 for i in loud}
        if p.get("hold"):  # (held through: each quarter at the area it sounds in, as playback re-pitches it there)
            T = [moved(_pr_at(pr, (q * 4 + 2) % (16 * pn))) for q in range(Q * pn * ev)]
        else:  # (a bar with hits: each hit at the area it starts in)
            per = {}
            for st in steps:
                per.setdefault(st // 16, set()).update(moved(_pr_at(pr, st)))
            T = [per.get(q // Q, set()) for q in range(Q * pn * ev)]
        lines.append((Q * pn * ev, T, _gain(p)))
    return lines, cents, target


def _cycle_quarters(lines, n, every=1):
    """The tones sounding at each quarter bar of the cycle the lines make together with the scored track's (n bars,
    played every `every`th time): at most CYCLE_CAP bars. -> [set] of Q * L quarters, L a multiple of n * every."""
    n, every = max(1, int(n)), max(1, int(every or 1))
    Lq = Q * n * every
    for P, *_ in lines:
        Lq = int(np.lcm(Lq, P))
        if Lq > Q * CYCLE_CAP:  # (a long cycle: read over the most whole turns of the scored track that fit the cap)
            Lq = Q * n * every * max(1, CYCLE_CAP // (n * every))
            break
    tones = [set() for _ in range(Lq)]
    for P, T, _ in lines:
        for g in range(Lq):
            tones[g] |= T[g % P]
    return tones


def _gain(p):
    """A track's level as the mixer plays it (its dB), for how much it counts in the harmony others are scored on."""
    try:
        return float(10 ** (min(12.0, float(p.get("db") or 0)) / 20))
    except (TypeError, ValueError):
        return 1.0


def _cycle_long(state, n, skip=None, lib=None, con=None, every=1):
    """What each note is worth in each bar of the cycle the tracks you hear make together: their loops of their own
    lengths (a stem part's bars or a splice's pieces, a one-shot's cycle and how often it comes, a pad held through),
    over the least common length that the scored track's cycle (n bars, played every `every`th time) also fits,
    at most CYCLE_CAP bars. -> ((L, 12) weights, L a multiple of n, or None; the tuning the stem parts share or None)."""
    lines, cents, target = _cycle_lines(state, skip, lib, con)
    quarters = _cycle_quarters(lines, n, every)
    tones = [set().union(*quarters[j:j + Q]) for j in range(0, len(quarters), Q)]
    if not any(tones):
        return None, None
    scale = {(target[0] + iv) % 12 for iv in _SCALE[target[1]]} if target else None
    W = np.zeros((len(tones), 12))
    for j, T in enumerate(tones):
        for i in range(12):
            if i in T:
                W[j, i] = CLASH if (i - 1) % 12 in T or (i + 1) % 12 in T else CHORD
            elif scale is None:
                W[j, i] = LOOSE
            elif i not in scale:
                W[j, i] = OUT
            else:
                W[j, i] = AVOID if (i - 1) % 12 in T else SCALE
    return W, cents


def _fold(X, n, every=1):
    """Long-cycle rows -> the scored track's n bars: each the mean of the long bars it sounds on (a note counts fully
    only if it is a chord tone every time it plays; with `every`, the turns it sits out don't count)."""
    every = max(1, int(every or 1))
    rows = [j for j in range(len(X)) if (j // n) % every == 0]
    return X[rows].reshape(-1, n, X.shape[1]).mean(0)


def _every(state, slot):
    p = ((state.get("slots") or {}).get(slot) or {}) if slot else {}
    return max(1, int(p.get("every") or 1)) if p.get("sample") else 1


def cycle_target(state, n, skip=None, lib=None, con=None, every=None):
    """What each note is worth in each bar of an n-bar cycle, from what the other tracks you hear play: (n, 12) weights,
    or None when nothing pitched is heard. A chord tone of the bar is worth 1 (the chords of the stem parts' own bars,
    shifted as the parts are; and the notes that stand out in the other one-shot and pad tracks), another note of the
    mixer's key a little, a note of the key a semitone above a chord tone nothing (it rubs), a note outside the key
    counts against; a chord tone a semitone from another (two tracks' chords that disagree) counts CLASH. Tracks of
    other lengths are read over the cycle they make together and averaged onto these n bars (_cycle_long). skip: the
    track being chosen for (its `every` is read from the state unless given).
    Also -> the tuning the pitched parts share, in cents off the grid (None when their songs' tuning isn't known)."""
    every = _every(state, skip) if every is None else every
    W, cents = _cycle_long(state, n, skip, lib, con, every)
    return (None if W is None else _fold(W, max(1, int(n)), every)), cents


def _fit_samples(con, state, n, rows, ch, semis, slot=None, ct=None):
    """How well each sample's notes sit on each bar of the cycle -> (F (samples, n), cents to play each at, mode).
    new (reco.live, fit): the share of the sample's standing-out notes on chord tones, less what falls outside the
    key (cycle_target), from its fine-grained notes (notes.py; its 12-note chroma, sharpened, until it is measured);
    0.5 when nothing pitched plays. A sample that sits steadily off the others' tuning comes with the cents that
    bring it in (at least 8: less can't be heard).
    old: the cosine of the sample's chroma and the bars' (cycle_harmony). ct: the cents each is played at already (a
    track's own sample, refitted: sample_fits), instead of the cents that would bring it in."""
    from .reco import live
    mode = live.policy("fit")
    cts = np.zeros(len(rows), int)
    if mode == "old":
        H = cycle_harmony(state, n)
        F = np.full((len(rows), n), 0.5)
        if H is not None:
            for sft in np.unique(semis):
                m = semis == sft
                F[m] = np.roll(ch[m], int(sft), axis=1) @ H.T
        return F, cts, mode
    from . import notes as NT
    got = NT.notes(con)
    W, ctx = cycle_target(state, n, skip=slot, con=con)
    P = np.maximum(ch - np.median(ch, axis=1, keepdims=True), 0)  # not measured yet: the chroma with its floor off
    P = P / (P.sum(1, keepdims=True) + 1e-9)
    clear = np.maximum(ch - np.median(ch, axis=1, keepdims=True), 0).sum(1) / (np.abs(ch).sum(1) + 1e-9)  # (as clear_chroma)
    unknown = 0
    for i, r in enumerate(rows):
        g = got.get(r["path"])
        if g is None:
            unknown += 1
            continue
        clear[i] = g[3]
        if ct is not None:
            cts[i] = int(round(float(ct[i] or 0)))
        elif g[2] >= NT.STEADY:
            d = NT.apart(g[1], ctx or 0.0)
            cts[i] = -int(round(d)) if abs(d) >= 8 else 0
        P[i] = np.roll(g[0], NT.crossed(g[1], g[2], cts[i]))  # (per sample, before the roll by its group's semis)
    if unknown:
        NT.WANTED = True  # (the server measures them in the background: serve.py)
    if W is None:
        return np.full((len(rows), n), 0.5), cts, mode
    F = np.zeros((len(rows), n))
    for sft in np.unique(semis):
        m = semis == sft
        F[m] = np.roll(P[m], int(sft), axis=1) @ W.T
    c = np.minimum(1.0, clear / SAMPLE_CLEAR_T)[:, None]  # (little standing out as notes: taken toward SAMPLE_CLEAR_LOW)
    c[[r.get("category") == "Percussion" for r in rows]] = 1.0  # (drum hits as they were: the dice leaves them out)
    return c * np.clip(F, 0.0, 1.0) + (1 - c) * SAMPLE_CLEAR_LOW, cts, mode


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


# The dice for one-shot, vocal-shot and pad tracks draw by rank from the best DRAW_OVER by fit and taste (half the
# draws come from about the best 50). It was the best 40 (one-shots) and 60 with most draws from the best 20 (pads):
# the same few samples kept coming back (the user, 2026-11-29). (POLICY 7.)
DRAW_OVER, DRAW_RANK = 240, 70.0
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


def oneshot(state, n=1, avoid=(), rng=None, path=None, top=0, rec=None, slot=None, song=None, only=None):
    """A library sample for a one-shot slot with a cycle of n bars: drawn from the best by fit + taste (or `path`:
    the one you chose). Comes with the bar it fits best (its first hit goes there) and its fit to every bar.
    The fit is taken where the slot's own hits are when it has some (_fit_where_played), else at the best bar.
    rec: a dict to fill with what was on offer (deal()). song (with top): a sample's path: list the other samples cut
    from its song instead, best fit first. only: the categories the dice may deal (a vocal one-shot track: VOX_CATS)."""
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
    semis = np.zeros(len(rows), int)
    if target:
        for i, r in enumerate(rows):
            pk = parse_key(r["key"])  # (the library files Eb, Ab, Bb flat: NOTES alone left them unshifted)
            if r["key_from"] != "none" and pk and r["category"] != "Percussion":
                semis[i] = key_semis(dict(pc=pk[0], scale=r["scale"] or "major"), target)
    F, cts, fmode = _fit_samples(con, state, n, rows, ch, semis, slot)
    try:  # the taste scores as last fitted: a click never waits for a refit (that takes seconds)
        from .taste import cached_scores
        sc = cached_scores() or {}
        bad = {r[0] for r in con.execute("SELECT path FROM events WHERE type='dislike' GROUP BY path "
                                         "HAVING MAX(ts) = MAX(CASE WHEN value = 1 THEN ts END)")}
    except Exception:
        sc, bad = {}, set()
    t = np.array([sc.get(r["path"], np.nan) for r in rows], float)
    z = (t - np.nanmean(t)) / (np.nanstd(t) + 1e-9) if np.isfinite(t).any() else np.zeros(len(rows))
    z = np.clip(np.nan_to_num(z), -2, 2)  # your favorites score far above the rest: capped, or they'd be all you get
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
        aset = set(avoid)
        ok = np.array([long[i] <= 2 * bar + 0.05 and r["path"] not in bad and r["path"] not in aset
                       and r["category"] != "Percussion" and r["kind"] != "loop"
                       and (only is None or r["category"] in only) for i, r in enumerate(rows)])  # a loop isn't a hit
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
                        dict(avoid=len(avoid), excluded=int(len(rows) - len(cand))))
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
# slot, with "hold" on: a hit sustains until the next one, on the sample's seamless loop where it has one.

VOX_CATS = ("Vocals", "Vocal Atmospheres")  # what a vocal one-shot track is dealt
PAD_CATS = ("Pads & Atmospheres", "Strings & Orchestral", "Vocal Atmospheres")
_PADS = dict(n=-1, rows=[], ch=None)


def _pads(con):
    n = con.execute("SELECT COUNT(*) FROM samples").fetchone()[0]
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


def pad(state, n=4, avoid=(), rng=None, path=None, top=0, rec=None, slot=None):
    """A library pad for a pad track with a cycle of n bars: drawn from the best by how well its notes sit on the
    harmony of every bar of the cycle (it sounds through all of them), your taste, and whether it can be held
    seamlessly. Or `path`: the one you chose. It starts as one held hit at the top of the cycle."""
    rng = rng or np.random.default_rng()
    con = _db()
    P = _pads(con)
    rows, ch = P["rows"], P["ch"]
    if not rows:
        return None
    n = max(1, int(n or 4))
    target = target_key(state)
    semis = np.zeros(len(rows), int)
    if target:
        for i, r in enumerate(rows):
            pk = parse_key(r["key"])  # (Eb, Ab, Bb are filed flat)
            if r["key_from"] != "none" and pk:
                semis[i] = key_semis(dict(pc=pk[0], scale=r["scale"] or "major"), target)
    F, cts, fmode = _fit_samples(con, state, n, rows, ch, semis, slot)
    try:
        from .taste import cached_scores
        sc = cached_scores() or {}
        bad = {r[0] for r in con.execute("SELECT path FROM events WHERE type='dislike' GROUP BY path "
                                         "HAVING MAX(ts) = MAX(CASE WHEN value = 1 THEN ts END)")}
    except Exception:
        sc, bad = {}, set()
    t = np.array([sc.get(r["path"], np.nan) for r in rows], float)
    z = (t - np.nanmean(t)) / (np.nanstd(t) + 1e-9) if np.isfinite(t).any() else np.zeros(len(rows))
    z = np.clip(np.nan_to_num(z), -2, 2)
    holds = np.array([r["loop_q"] is not None for r in rows], float)
    own = np.array([r["category"] == "Pads & Atmospheres" for r in rows], float)  # (strings outnumber pads 3 to 1)
    score = FIT_W[fmode] * F.mean(1) + 0.35 * z + 0.3 * holds + 0.15 * own - 0.15 * np.abs(semis) / 6
    if path is not None:
        idx = [i for i, r in enumerate(rows) if r["path"] == path]
        if not idx:
            return None
        k = idx[0]
    else:
        aset = set(avoid)
        ok = np.array([r["path"] not in bad and r["path"] not in aset for r in rows])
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
                        dict(avoid=len(avoid), excluded=int(len(rows) - len(cand))))
    out = _pad_part(rows, k, n, semis, F, z, holds, cts)
    return out if path is not None else _dealt_off(state, slot, out)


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


# ---------------------------------------------------------------- pitch areas: what an area can be moved to

_TRIADS = [(r, mi) for r in range(12) for mi in (False, True)]


def _sample_chord(con, p, target):
    """What a one-shot or pad track's sample sounds as, where it plays now (the key, your semitones and cents, before
    any area): (root, minor, "chord") or (root, None, "note") when fewer than three notes stand out, or None.
    The chords filed with the sample (pads: the longest inside the piece you trimmed it to), else the best of the 24
    triads against its measured notes (its 12-note chroma until it is measured). A stem part turned into a one-shot:
    the chord its bars hold most, at the shift it was turned at."""
    from . import notes as NT
    from .songkeys import parse
    sample = str(p.get("sample") or "")
    if sample.startswith("stem:"):
        got = _shot_part(sample)
        lib = library()
        if not got or got[0] not in lib or got[1]["stem"] not in PITCHED:
            return None
        m, part, semis = lib[got[0]], got[1], got[2]
        names = (m.get("chords") or [])[int(part["bar0"]):int(part["bar0"]) + max(1, src_bars(part["n"], part["k"]))]
        counts = {}
        for c in map(parse, names):
            if c:
                counts[c] = counts.get(c, 0) + 1
        if not counts:
            return None
        (root, minor), _ = max(counts.items(), key=lambda kv: kv[1])
        sh = int(round(semis)) + int(p.get("off") or 0) + int(round(float(p.get("ct") or 0) / 100))
        return (root + sh) % 12, minor, "chord"
    cols = {c[1] for c in con.execute("PRAGMA table_info(samples)")}  # (chords: added by the pads pass)
    r = con.execute(f"SELECT chroma, {'chords' if 'chords' in cols else 'NULL'} chords, dur FROM samples WHERE path=?",
                    (sample,)).fetchone()
    if r is None:
        return None
    got = NT.notes(con).get(sample)
    sh = _slot_shift(p, target, con) + (NT.crossed(got[1], got[2], p.get("ct")) if got else 0)
    try:
        chords = json.loads(r["chords"]) if r["chords"] else []
    except (TypeError, ValueError):
        chords = []
    if chords:
        dur, tr = float(r["dur"] or 0), p.get("trim") or [0, 1]
        lo, hi = (float(tr[0]) * dur, float(tr[1]) * dur) if dur and tr[1] - tr[0] > 0.005 else (0.0, 1e9)
        best, top = None, 0.0
        for a, b, name in chords:
            c, ov = parse(name), min(float(b), hi) - max(float(a), lo)
            if c and ov > top:
                best, top = c, ov
        if best:
            return (best[0] + sh) % 12, best[1], "chord"
    if got:
        prof = got[0]
    else:
        ch = np.array(json.loads(r["chroma"]) if r["chroma"] else [0.0] * 12, float)
        prof = np.maximum(ch - np.median(ch), 0)
        prof = prof / prof.sum() if prof.sum() > 0 else prof
    if not np.any(prof):
        return None
    if np.sum(prof >= max(0.12, 0.35 * prof.max())) < 3:
        return (int(np.argmax(prof)) + sh) % 12, None, "note"
    score = lambda t: sum(prof[(t[0] + iv) % 12] for iv in ((0, 3, 7) if t[1] else (0, 4, 7)))
    root, minor = max(_TRIADS, key=score)
    return (root + sh) % 12, minor, "chord"


def _spelled(pc, target):
    from .harmony import NAMES, _spell
    return _spell(pc % 12, target[0], target[1]) if target else NAMES[pc % 12]


def _degree(pc, minor, target):
    """The chord's place in the key: III for A flat major in F minor, ii for D minor in C; a note outside the key's
    scale gets a sharp or flat sign (#iv, bII). None without a key. minor None: a note (a number: 3, b2)."""
    if not target:
        return None
    sc, iv = _SCALE[target[1]], (pc - target[0]) % 12
    roman = ["I", "II", "III", "IV", "V", "VI", "VII"]
    flat = "b" in _spelled(pc, target)[1:]  # (the sign follows the note's name: Db is b2 in C, E is #III in C minor)
    if iv in sc:
        d, pre = sc.index(iv), ""
    elif (iv - 1) % 12 in sc and (not flat or (iv + 1) % 12 not in sc):
        d, pre = sc.index((iv - 1) % 12), "#"
    else:
        d, pre = sc.index((iv + 1) % 12), "b"
    if minor is None:
        return pre + str(d + 1)
    return pre + (roman[d].lower() if minor else roman[d])


def _chord_label(root, minor, target):
    """-> (name, degree): "Ab", "III" (ASCII: the page shows the flat sign where it can)."""
    name = _spelled(root, target) + ("m" if minor else "")
    return name, _degree(root, minor, target)


def _area_label(got, semis, target):
    if not got:
        return dict(chord=None, deg=None)
    name, deg = _chord_label(got[0] + round(semis), got[1], target)  # (an area's cents: named by the nearest semitone)
    return dict(chord=name, deg=deg)


# Every shift from -PR_MAX to PR_MAX is scored (pitch_options; the dice's own pitch for what it deals, deal_off): the
# notes the sample plays moment by moment (notes.line) against what the other tracks you hear sound at that quarter
# bar, where its hits put them (its steps, trim, warp or tape speed, held or ringing, its delay's echoes). A note is
# worth, against each note sounding there in proportion to how much of what sounds it is (each track's notes share
# its level), IV of the interval between them: on it or a fifth, third or sixth from it good, a 9th or 11th fair, a
# semitone or a tritone from it bad; a note outside the key OUTK more. Frames count by how much stands out as notes
# in them, a little more on the beat (METER); a note held shorter than PASS seconds (a slide, a passing note) counts
# for its share of PASS. A quarter where nothing pitched sounds says nothing. Ranked (_ranked), the track's own pitch
# stays first unless another fits clearly better (STAY), a shift down goes a little ahead of one up (DOWN: the tape
# shifts you choose are mostly down), and far shifts fall behind (FAR: an octave changes the sound, not the harmony).
# Before (to 2026-12): one triad or note stood for the whole sample, and only the shifts that moved it onto a chord of
# the key of the same kind within 5 semitones were offered, scored against each bar's notes summed: a melody squeezed
# into a triad, and most shifts never offered. Weights chosen on the pitch choices in the saved mashups
# (docs/plans/variants.md has the measures). Tried and left out: the other one-shots by the notes they sound at each
# quarter instead of all their notes over every bar with a hit (worse: 9 first choices of 20 against 11), and the
# per-chord-tone weights cycle_target uses (worse on every measure).
IV = np.array([1.0, -1.0, 0.4, 0.6, 0.6, 0.5, -0.4, 0.8, 0.4, 0.5, 0.4, -0.8])  # by semitones above (0..11)
OUTK = -0.15         # a note outside the key, on top
METER = (1.3, 1.1)   # a frame on the bar's first or third beat, on its second or fourth (else 1)
PASS = 0.1           # seconds: a note held shorter than this counts for its share of it
STAY = 0.1           # the track's own pitch (no area), ahead of an equal fit elsewhere
DOWN = 0.03          # a shift down, ahead of an equal one up
FAR = 0.3            # taken off per octave of shift
FIT_FULL = 0.75      # shown as a full fit from this score up (a note on a triad's root scores about 0.77, its fifth 0.8)
DEAL_BY = 0.1        # the dice moves what it deals off its key's shift only when another fits this much better still


def _share(t):
    """A quarter bar of a line (a set of notes) -> (12,) how much of each note it sounds, summing to 1 (0 for none)."""
    v = np.zeros(12)
    if t:
        v[list(t)] = 1.0 / len(t)
    return v


def _cycle_harm(lines, n, every=1):
    """(Lq, 12): how much of each note sounds at each quarter bar of the cycle the lines make together with the
    scored track's (as _cycle_quarters): each track's notes share its level."""
    n, every = max(1, int(n)), max(1, int(every or 1))
    Lq = Q * n * every
    for P, *_ in lines:
        Lq = int(np.lcm(Lq, P))
        if Lq > Q * CYCLE_CAP:
            Lq = Q * n * every * max(1, CYCLE_CAP // (n * every))
            break
    H = np.zeros((Lq, 12))
    for P, T, g in lines:
        V = np.array([_share(t) for t in T]).reshape(-1, 12)
        H += g * V[np.arange(Lq) % P]
    return H


def _quarter_target(state, n, skip=None, lib=None, con=None, every=1):
    """What each note is worth at each quarter bar of the scored track's loop (n bars, every `every`th time round:
    n * every bars), from what the other tracks you hear sound there, averaged over the turns of the cycle they all
    make: ((Q * n * every, 12), (Q * n * every,) the share of turns anything pitched sounds) or (None, None)."""
    lines, _, target = _cycle_lines(state, skip, lib, con)
    if not lines:
        return None, None
    per = Q * max(1, int(n)) * max(1, int(every or 1))
    H = _cycle_harm(lines, n, every)
    tot = H.sum(1)
    on = np.where(tot > 0)[0]
    if not len(on):
        return None, None
    V = (H[on] / tot[on, None]) @ np.array([[IV[(x - t) % 12] for x in range(12)] for t in range(12)])
    if target:
        V[:, [i for i in range(12) if (i - target[0]) % 12 not in _SCALE[target[1]]]] += OUTK
    W, have = np.zeros((per, 12)), np.zeros(per)
    np.add.at(W, on % per, V)
    np.add.at(have, on % per, 1)
    W /= np.maximum(have, 1)[:, None]
    return W, have / (len(H) // per)


def _shot_line(con, p, target, bpm):
    """A one-shot or pad track's sample as its hits play it over one turn of its loop: (P (F, 12) the notes of each
    frame where they sound without any area, w (F,) their weight, pos (F,) where each frame sounds in 16th steps of
    the turn (n * every bars)), its delay's echoes after it, each quieter by the feedback; or None. A stem part turned
    into a one-shot: its bars' tones, a beat a frame."""
    from . import notes as NT
    n, every = max(1, int(p.get("n") or 1)), max(1, int(p.get("every") or 1))
    L, step = 16 * n * every, 15.0 / float(bpm or 100)
    steps = sorted(int(x) for x in (p["steps"] if p.get("steps") is not None else [0]) if int(x) < 16 * n)
    if not steps:
        return None
    sample = str(p.get("sample") or "")
    if sample.startswith("stem:"):
        got, lib = _shot_part(sample), library()
        if not got or got[0] not in lib or got[1]["stem"] not in PITCHED:
            return None
        m, part = lib[got[0]], got[1]
        ln, at = _line(m, part)
        M = _tone_masks(m)
        sh = int(round(got[2])) + int(p.get("off") or 0) + int(round(float(p.get("ct") or 0) / 100))
        T = max(1, int(round(Q * ln)))
        P, w = np.zeros((T, 12)), np.zeros(T)
        for q in range(T):
            bar = at((q + 0.5) / Q)
            if bar is not None and bar < len(M) and M[bar].any():
                P[q] = np.roll(np.asarray(M[bar], float) / M[bar].sum(), sh)
                w[q] = 1.0
        hop, rate = 60.0 / float(bpm or 100), 1.0  # (a frame: a beat of the mixer)
    else:
        r = _sample_row(con, sample)
        if r is None:
            return None
        got = NT.notes(con).get(sample)
        sh = _slot_shift(p, target, con) + (NT.crossed(got[1], got[2], p.get("ct")) if got else 0)
        ln_ = NT.line(sample, got[1] if got else None, CACHE)
        if ln_ is None or not len(ln_[1]) or not ln_[1].any():  # (unreadable: its notes summed, for as long as it lasts)
            prof = got[0] if got else np.maximum(np.array(json.loads(r["chroma"]) if r["chroma"] else [0.0] * 12, float), 0)
            if not np.any(prof):
                return None
            T = max(1, int(float(r.get("dur") or 1) / (NT.HOP / NT.SR)))
            ln_ = (np.tile(prof / prof.sum(), (T, 1)), np.ones(T), NT.HOP / NT.SR)
        P, w, hop = ln_
        P = np.roll(P, sh, axis=1)
        tr = p.get("trim") or [0, 1]
        if tr[1] - tr[0] > 0.005:
            i0 = int(float(tr[0]) * len(w))
            i1 = max(i0 + 1, int(float(tr[1]) * len(w)))
            P, w = P[i0:i1], w[i0:i1]
        rate = 2 ** ((_slot_shift(p, target, con) + float(p.get("ct") or 0) / 100) / 12)  # tape-style
        if p.get("warp"):  # (stretched to its beats, its pitch kept)
            rate = len(w) * hop / (float(p["warp"]) * 4 * step)
    if p.get("back"):
        P, w = P[::-1], w[::-1]
    # a note held shorter than PASS (as it plays) counts for its share of PASS
    dom, lead = P.argmax(1), P.max(1) > 0.5
    k = np.ones(len(w))
    i = 0
    while i < len(w):
        j = i + 1
        while j < len(w) and dom[j] == dom[i] and lead[j] == lead[i]:
            j += 1
        if lead[i] and PASS > 0:
            k[i:j] = min(1.0, (j - i) * hop / rate / PASS)
        i = j
    w = w * k
    per = hop / rate / step  # 16th steps a frame
    gate = {int(g): float(v) for g, v in (p.get("gate") or {}).items()}
    idx, pos = [], []
    for st in steps:
        if p.get("hold") and not p.get("warp") and not p.get("back"):
            later = [x for x in steps if x > st]
            gap = (later[0] if later else 16 * n if every > 1 else steps[0] + 16 * n) - st
            f = np.arange(max(1, int(gap / per))) % max(1, len(w))  # (held through, round its loop: the piece again)
        else:
            f = np.arange(max(1, int(len(w) * gate.get(st, 1.0))))
        idx.append(f)
        pos.append((st + np.arange(len(f)) * per) % L)
    idx, pos = np.concatenate(idx), np.concatenate(pos)
    P, w = P[idx], w[idx]
    dly = float(p.get("dly") or 0) if p.get("dlyOn") is not False else 0.0
    if dly > 0:  # (its delay's echoes sound too, each quieter by the feedback)
        gap, fb = 16 * {"1/4": 1 / 4, "1/8": 1 / 8, "3/16": 3 / 16, "1/16": 1 / 16}.get(p.get("dt") or "1/8", 1 / 8), \
            min(0.95, float(p.get("fb") if p.get("fb") is not None else 0.35))
        e = [(k, dly * fb ** (k - 1)) for k in range(1, 9) if dly * fb ** (k - 1) >= 0.05]
        P = np.concatenate([P] + [P for _ in e])
        w = np.concatenate([w] + [w * g for _, g in e])
        pos = np.concatenate([pos] + [(pos + k * gap) % L for k, _ in e])
    return P, w, pos


def shift_fits(state, slot, cand, a=None, b=None, con=None, p=None):
    """How well a one-shot or pad track's sample fits the other tracks at each of cand semitones beyond where it plays
    now, over the steps [a, b) of a pass (all of it without): {semis: fit}, scored as TONE says, or None when nothing
    pitched sounds where it plays (or it plays nothing). p: the track as it would be (default: as in the state)."""
    con = con or _db()
    p = p if p is not None else (state.get("slots") or {}).get(slot) or {}
    n, every = max(1, int(p.get("n") or 1)), max(1, int(p.get("every") or 1))
    target = target_key(state)
    W, have = _quarter_target(state, n, skip=slot, con=con, every=every)
    if W is None:
        return None
    got = _shot_line(con, p, target, state.get("bpm") or 100)
    if got is None:
        return None
    P, w, pos = got
    if a is not None:
        k = pos % (16 * n)
        keep = (k >= a) & (k < b)
        P, w, pos = P[keep], w[keep], pos[keep]
    q = (pos // 4).astype(int) % len(W)
    sixteenth = np.floor(pos).astype(int) % 16
    w = w * np.where(sixteenth % 8 == 0, METER[0], np.where(sixteenth % 4 == 0, METER[1], 1.0)) * have[q]
    if not w.sum():
        return None
    B = W[q]
    by = np.array([(P * np.roll(B, -d, axis=1)).sum(1) @ w for d in range(12)]) / w.sum()
    return {int(d): float(by[d % 12]) for d in cand}


def _ranked(fits, cand):
    """{semis: fit} -> {semis: what it is ranked by}: the fit, the track's own pitch a little ahead (STAY), far shifts
    a little behind (FAR)."""
    return {d: fits[d] - FAR * abs(d) / 12 + (STAY if d == 0 else DOWN if d < 0 else 0.0) for d in cand
            if fits.get(d) is not None}


def deal_off(state, slot, part, span=7):
    """The offset a dealt one-shot or pad sample plays at: 0 (its key's shift) unless another shift within `span`
    fits the other tracks clearly better (DEAL_BY), moment by moment as pitch_options scores it: a filed key can be
    wrong, and a melody can sit better a fourth away. -> (off, {semis: fit} or None)."""
    try:
        cand = list(range(-span, span + 1))
        fits = shift_fits(state, slot, cand, p=dict(part, off=0, pr=None))
    except Exception as e:
        _warn("deal pitch", e)
        return 0, None
    if not fits:
        return 0, None
    r = _ranked(fits, cand)
    best = max(r, key=lambda d: (r[d], -abs(d)))
    return (best if r[best] >= r.get(0, -9) + DEAL_BY else 0), fits


def pitch_options(state, slot, a, b, span=5):
    """What the area [a, b) (16th steps of one pass) of a one-shot, vocal one-shot or pad track can be moved to: every
    shift from -PR_MAX to PR_MAX semitones, each with how well it would fit the other tracks where the area sounds
    (shift_fits: the sample's notes moment by moment against what sounds then; the bars' notes summed when nothing
    pitched sounds there), ranked by that fit with far shifts a little behind (_ranked), best first; each named by
    the chord or note the sample plays moved there (_sample_chord: a label only). -> {chord, kind, key, now, options:
    [{semis, chord, deg, fit}], bars, range}. Read only. span: no longer used (every shift is listed).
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
    opts = [dict(semis=d, fit=round(min(1.0, max(0.0, rank[d] / full)), 3) if d in rank else None,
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
    from .songkeys import parse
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
    from . import notes as NT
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


def _pad_part(rows, k, n, semis, F, z, holds, cts=None):
    r = rows[k]
    return dict(stem="pad", sample=r["path"], sid=r["id"], artist=r["artist"] or "", title=r["title"] or "",
                sub=r["subtype"], cat=r["category"], dur=round(float(r["dur"]), 2), n=n, steps=[0], every=1, off=0,
                hold=True, fin=40, fout=350, semis=int(semis[k]), ct=int(cts[k]) if cts is not None else 0,
                key=(r["key"] + ("m" if r["scale"] == "minor" else "")) if r["key_from"] != "none" else None,
                fit=[round(float(v), 3) for v in F[k]],
                why=dict(fit=round(float(F[k].mean()), 3), taste=round(float(z[k]), 2), holds=bool(holds[k])))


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
    target = target_key(state, skip=slot)
    playing = {int(p["track"]) for sid, _, p in _parts(state, lib) if sid != slot}
    cands = _candidates(role, state, lib, sco["taste"], target, w, n, playing, slot=slot, plus=sco["plus"])
    ear = _heard(state)
    pitched = role in PITCHED and (any(sid != slot and s_ in PITCHED and sid in ear for sid, s_, _ in _parts(state, lib))
                                   or (tgt_ := stem_target(state, n, slot, lib, con))[0] == "new" and tgt_[1] is not None)
    cands.sort(key=lambda c: -(c[4][3] if pitched else c[0]))
    seen, out = set(), []
    tgt = stem_target(state, n, slot, lib, con) if role in PITCHED else ("old",)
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


def _sustain(y, frames, path):
    """A hit held for `frames`: the sample, going round its seamless loop (where the library found one) until then."""
    if y.shape[1] >= frames:
        return y[:, :frames]
    try:
        r = connect().execute("SELECT dur, loop_start, loop_end FROM samples WHERE path=?", (path,)).fetchone()
        a, b = r["loop_start"], r["loop_end"]
        k = y.shape[1] / (float(r["dur"]) * C.SR)  # the sample was re-pitched to the key: its loop points move with it
        a, b = int(a * C.SR * k), min(y.shape[1], int(b * C.SR * k))
        if b - a < 2000:
            raise ValueError
    except Exception:
        return np.pad(y, ((0, 0), (0, frames - y.shape[1])))
    x = min(int(0.05 * C.SR), (b - a) // 4)  # each time round, 50 ms of crossfade
    ramp = np.linspace(0, 1, x, dtype=np.float32)
    out, have = [y[:, :b].copy()], b
    while have < frames:
        prev = out[-1]
        prev[:, -x:] = prev[:, -x:] * ramp[::-1] + y[:, a:a + x] * ramp
        out.append(y[:, a + x:b].copy())
        have += b - a - x
    return np.concatenate(out, axis=1)[:, :frames]


# ---------------------------------------------------------------- to Ableton Live (docs/plans/mashup-ableton.md)

ROLE_CAT = dict(pad="Pads & Atmospheres", drums="Percussion", tops="Percussion", rack="Percussion", bass="Bass & Sub", vocals="Vocals", other="Chords & Keys", oneshot="Vocal Atmospheres")


def shot_source(sample, key, bpm):
    """The audio a one-shot slot plays: a library sample shifted to the key, or, for a stem part turned into a one-shot
    ("stem:<track>:<stem>:<bar0>:<n>:<k>:<semis>:<cond>:<legacy>"), that part rendered at the tempo (its shift is the
    one it had when it was turned). -> path"""
    if str(sample).startswith("stem:"):
        _, track, stem, bar0, n, k, semis, cond, legacy, *more = str(sample).split(":")
        pieces, _, xf = (more[0] if more else "").partition("~")
        cut = parse_cut(pieces)
        return render(int(track), stem, half_bar(bar0), int(n), float(bpm), float(semis), float(k), legacy=legacy == "1",
                      cond=int(cond or 0), cut=cut, xf=int(xf or 0))
    from .conform import render as conform
    return conform(sample, key=key or None)[0]


def oneshot_warp(path, key, trim, beats, bpm, semis=0):
    """A one-shot's piece (trim: [from, to] as fractions of the sample shifted to the key) stretched to exactly
    `beats` at bpm, its pitch kept (plus `semis`, your own offset, also without changing the length). -> cached WAV.
    Stretches beyond 2.5x or under 0.4x smear: refused."""
    import soundfile as sf
    from .stretch import signalsmith
    src = shot_source(path, key, bpm)
    semis = round(float(semis), 2) or 0.0
    t = trim if trim and trim[1] - trim[0] > 0.005 else [0, 1]
    h = hashlib.sha1(f"{path}|{src.stat().st_mtime}|{key}|{t[0]:.5f}|{t[1]:.5f}|{beats}|{float(bpm):.2f}|{semis}".encode()).hexdigest()[:16]
    out = CACHE / f"os-{h}.wav"
    if out.exists():
        return out
    CACHE.mkdir(parents=True, exist_ok=True)
    y, sr = sf.read(str(src), dtype="float32", always_2d=True)
    y = y.T
    if y.shape[0] == 1:
        y = np.repeat(y, 2, 0)
    y = np.ascontiguousarray(y[:, int(t[0] * y.shape[1]):int(t[1] * y.shape[1])])
    N = int(round(float(beats) * 60.0 / float(bpm) * sr))
    ratio = N / max(1, y.shape[1])
    if not 0.4 <= ratio <= 2.5:
        raise ValueError(f"that would stretch it {ratio:.1f}x: trim it closer to the length, or choose another length")
    y = signalsmith(y, float(semis or 0), ratio)
    y = y[:, :N] if y.shape[1] >= N else np.pad(y, ((0, 0), (0, N - y.shape[1])))
    with _cache_output(out) as tmp:
        sf.write(str(tmp), y.T, sr, subtype="PCM_24")
    return out


def _rk_rand(seed, ps, j, s, salt):
    """A number in [0, 1) fixed by the rack's seed, the pass, the pad and the step (rkRand in studio.js): humanize
    that sounds the same every time round and in the export."""
    from .drumexport import _hash
    return _hash((int(seed) * 7919 + ps * 100003 + j * 1009 + s * 31 + salt * 7) & 0xFFFFFFFF) / 4294967296.0


def _rk_steps(x, cyc):
    return sorted({int(v) for v in x.get("steps") or [] if 0 <= int(v) < cyc})


def rack_passes(p):
    """How many times round the pattern goes before every pad's takes line up again (rkPasses in studio.js): 1
    without takes; a shuffled pad four times; at most 6."""
    from math import gcd
    cyc, P = 16 * max(1, int(p.get("n") or 1)), 1
    for x in p.get("pads") or ():
        nt, act = 1 + len(x.get("takes") or []), len(_rk_steps(x, cyc))
        if nt < 2 or not act:
            continue
        m = nt // gcd(act, nt)
        P = P * m // gcd(P, m)
        if x.get("order") == "shuffle":
            P = P * 4 // gcd(P, 4)
    return min(P, 6)


def rack_hits(p, k, step, straight=False):
    """The hits of a rack slot on its k-th 16th from the start (rkPlan in studio.js, which plays them):
    [(pad index, seconds from the step, strength, take (0: the pad's own sample), grace)]. Swing delays every other
    16th by a share of a step; humanize moves a hit up to 12 ms and its strength up to 15% (seeded: the same every
    time); a flam adds a soft grace hit 20 ms before; takes go round hit by hit (drumexport.take_idx).
    straight: the hits on the grid, without swing and humanize's timing (humanize's strengths and the flams kept): the
    timing a Live groove then adds (rack_groove)."""
    from .drumexport import take_idx
    n, every = max(1, int(p.get("n") or 1)), max(1, int(p.get("every") or 1))
    cyc = 16 * n
    c, s = divmod(int(k), cyc)
    if c % every:
        return []
    ps = (c // every) % rack_passes(p)
    swing, human, seed = float(p.get("swing") or 0), float(p.get("human") or 0), int(p.get("seed") or 1)
    out = []
    for j, x in enumerate(p.get("pads") or ()):
        if x.get("mute"):
            continue
        steps = _rk_steps(x, cyc)
        if s not in steps:
            continue
        vel = {int(a): float(b) for a, b in (x.get("vel") or {}).items()}
        v = vel.get(s, 1.0)
        nt, w = 1 + len(x.get("takes") or []), 0
        if nt > 1:
            pins = [0] * cyc
            for a, b in (x.get("pins") or {}).items():
                if 0 <= int(a) < cyc:
                    pins[int(a)] = int(b)
            w = take_idx(dict(pins=pins, order=x.get("order"), seed=x.get("seed")), ps * len(steps) + steps.index(s), s, nt)
        dt = swing * step if s % 2 and not straight else 0.0
        if human:
            if not straight:
                dt += (2 * _rk_rand(seed, ps, j, s, 1) - 1) * 0.012 * human
            v = max(0.05, min(1.0, v * (1 + (2 * _rk_rand(seed, ps, j, s, 2) - 1) * 0.15 * human)))
        if s in {int(q) for q in x.get("flam") or []}:
            out.append((j, dt - 0.02, v * 0.45, w, True))
        out.append((j, dt, v, w, False))
    return out


def hit_start(y, sr):
    """Where a drum hit really starts (padAttack in studio.js): the first sample above a quarter of the peak, backed
    up to where it rises from quiet (at most 20 ms), less a millisecond. -> seconds"""
    d = np.abs(y[0, :min(y.shape[1], sr * 3)])
    if not d.size or d.max() <= 0:
        return 0.0
    pk = float(d.max())
    a = int(np.argmax(d >= 0.25 * pk))
    b, lim = a, max(0, a - int(0.02 * sr))
    while b > lim and d[b] > 0.03 * pk:
        b -= 1
    return max(0.0, b / sr - 0.001)


def _rk_voice(x, y, take, v):
    """One hit of a pad as the page plays it (rkHit): from its start (a take from its own hit) for its length,
    tape-tuned, its decay or a 4 ms fade at a set end, at its level and the hit's strength."""
    dur = y.shape[1] / C.SR
    rate = 2 ** (float(x.get("tune") or 0) / 12)
    a = hit_start(y, C.SR) if take else min(float(x.get("start") or 0), dur)
    end = x.get("end")
    span = float(end) - float(x.get("start") or 0) if end else dur - a
    seg = y[:, int(round(a * C.SR)):int(round((a + max(0.0, min(span, dur - a))) * C.SR))]
    if rate != 1 and seg.shape[1] > 1:
        L = max(1, int(seg.shape[1] / rate))
        at = np.arange(L) * rate
        seg = np.stack([np.interp(at, np.arange(seg.shape[1]), ch) for ch in seg]).astype(np.float32)
    seg = seg * (v * 10 ** (float(x.get("db") or 0) / 20))
    t = np.arange(seg.shape[1]) / C.SR
    decay = float(x.get("decay") or 0)
    if decay:
        seg = seg[:, :int(decay * 1.5 * C.SR)] * np.where(t < 0.005, 1.0, np.exp(-(t - 0.005) / (decay / 4.6)))[None, :int(decay * 1.5 * C.SR)]
    elif end and seg.shape[1]:
        f = max(1, int(0.004 * C.SR))
        seg[:, -f:] *= np.linspace(1, 0, min(f, seg.shape[1]))[None]
    return seg.astype(np.float32)


def rack_loop(p, bpm, out, root=None):
    """A drum rack slot's pattern as a loop, played as the page plays it (rack_hits): each pad's sample as it is
    (drums are never shifted to the key), trimmed, tuned and decayed as set, its takes in turn, at its level and each
    hit's own strength, swing, humanize and flams included, choke groups cutting each other off. The file is exactly
    as long as the pattern takes to come round (cycle x every x rack_passes). Muted pads are left out; a hit rings on
    past the end into the start. -> beats"""
    import soundfile as sf
    n, every, P = max(1, int(p.get("n") or 1)), max(1, int(p.get("every") or 1)), rack_passes(p)
    beats = n * every * 4 * P
    N = int(round(beats * 60.0 / float(bpm) * C.SR))
    loop = np.zeros((2, N), np.float32)
    step = 60.0 / float(bpm) / 4
    base = Path(root or C.LIB_ROOT)
    root = base.resolve()
    sounds = {}

    def sound(path):
        if path in sounds:
            return sounds[path]
        f = (base / str(path)).resolve()
        y = None
        if path and root in f.parents and f.exists():
            y, sr = sf.read(str(f), dtype="float32", always_2d=True)
            y = y.T
            if y.shape[0] == 1:
                y = np.repeat(y, 2, 0)
            if sr != C.SR:
                from scipy.signal import resample_poly
                y = resample_poly(y, C.SR, sr, axis=1).astype(np.float32)
            y = np.ascontiguousarray(y[:2])
        sounds[path] = y
        return y

    pads = p.get("pads") or []
    events = []
    for k in range(16 * n * every * P):
        for j, dt, v, w, grace in rack_hits(p, k, step):
            x = pads[j]
            takes = x.get("takes") or []
            y = sound(takes[w - 1] if w and w - 1 < len(takes) else x.get("sample"))
            if y is not None:
                events.append([k * step + dt, len(events), j, _rk_voice(x, y, bool(w), v), grace])
    events.sort(key=lambda e: (e[0], e[1]))
    groups = {}
    for e in events:  # choke groups: a hit cuts off the one before it in its group (grace hits stay out of it)
        g = int(pads[e[2]].get("choke") or 0)
        if g and not e[4]:
            groups.setdefault(g, []).append(e)
    for G in groups.values():
        for a_, b_ in zip(G, G[1:] + G[:1]):
            cut = b_[0] - a_[0] + (N / C.SR if b_ is G[0] else 0)
            if cut <= 0 and b_ is not G[0]:
                cut = 0.0
            c0 = int(round(cut * C.SR))
            y = a_[3]
            if c0 < y.shape[1]:
                tt = np.arange(y.shape[1] - c0) / C.SR
                y[:, c0:] *= np.where(tt < 0.06, np.exp(-tt / 0.004), 0.0)[None]
    for t, _, _, y, _ in events:
        a = int(round(t * C.SR)) % N
        while y.shape[1]:  # it rings past the end: into the start of the next time round
            seg = y[:, :N - a]
            loop[:, a:a + seg.shape[1]] += seg
            y, a = y[:, seg.shape[1]:], 0
    sf.write(str(out), np.clip(loop, -1, 1).T, C.SR, subtype="PCM_24")
    return beats


RACK_KEYS = ("n", "every", "swing", "human", "seed", "pads")


def rack_render(p, bpm):
    """A rack slot's pattern as one loop at bpm (rack_loop), cached by what it plays: the play strip plays it, as it
    plays the other parts' rendered loops. -> the WAV"""
    q = {k: p.get(k) for k in RACK_KEYS}
    files = sorted({str(x.get("sample")) for x in q.get("pads") or ()} | {str(t) for x in q.get("pads") or () for t in x.get("takes") or ()})
    when = [(_rack_file(f).stat().st_mtime if _rack_file(f) else 0) for f in files]
    h = hashlib.sha1(json.dumps([q, float(bpm), files, when], sort_keys=True, default=str).encode()).hexdigest()[:16]
    out = CACHE / f"rk-{h}.wav"
    if out.exists():
        return out
    CACHE.mkdir(parents=True, exist_ok=True)
    with _cache_output(out) as tmp:
        rack_loop(q, bpm, tmp)
    return out

def rack_notes(p, bpm, note_of, straight=False):
    """A rack slot's pattern as MIDI notes for a Drum Rack, once round (cycle x every x rack_passes beats, as long as
    rack_loop's file): every hit of rack_hits at its exact time (swing, humanize and a flam's grace hit as timing; one
    before the start comes round from the end), its strength as the velocity the Drum Sampler plays it at
    (als.drum_velocity), on the note note_of(pad index, take) gives (None: left out). Muted pads are in it too (the
    caller decides). Notes last 0.9 of a 16th, a grace hit 15 ms, and every note ends before the next one on its key
    (once round, the first comes after the last): in Calibration 3 a swung 16th that overlapped the next 16th's note
    on the same key silenced it (swing 30 and 60% baked: only the odd 16ths and each loop's first note played).
    straight: on the grid, the swing and humanize's timing left to a groove (rack_groove); a grace hit stays 20 ms
    before its hit.
    -> ([(beat, pitch, length in beats, velocity, pad index)], beats)"""
    from .als import drum_velocity
    n, every, P = max(1, int(p.get("n") or 1)), max(1, int(p.get("every") or 1)), rack_passes(p)
    beats = n * every * 4 * P
    step, bps = 60.0 / float(bpm) / 4, float(bpm) / 60.0
    q = dict(p, pads=[dict(x, mute=False) for x in p.get("pads") or ()])
    out = []
    for k in range(16 * n * every * P):
        for j, dt, v, w, grace in rack_hits(q, k, step, straight):
            pitch = note_of(j, w)
            if pitch is None:
                continue
            t = (k / 4 + dt * bps) % beats
            out.append([t, int(pitch), 0.015 * bps if grace else 0.225, drum_velocity(v), j])
    out.sort()
    by_key = {}
    for e in out:
        by_key.setdefault(e[1], []).append(e)
    gap = 0.005 * bps   # (5 ms between a note's end and the next on its key)
    for es in by_key.values():
        for a, b in zip(es, es[1:] + es[:1]):
            room = (b[0] - a[0]) % beats or beats
            a[2] = min(a[2], max(0.001, room - gap))
    return [tuple(e) for e in out], beats


def rack_groove(p, bpm):
    """The Live groove that plays a rack slot's swing and humanize over its notes on the grid (rack_notes straight):
    a 16ths groove whose reference bar puts every other 16th as late as the mixer's swing does, at Timing 100%, and
    humanize as its Random at this tempo (als.groove_random: Live's Random is a share of the grid, the mixer's
    humanize in ms; measured in Calibrations 3 and 4). None for a rack with neither. A swing past
    what a groove can carry (als.groove_fits) still gets one here: the export checks it and bakes that rack instead.
    -> als.groove's {name, swing, timing, random} or None"""
    from .als import groove_random
    swing, human = max(0.0, float(p.get("swing") or 0)), max(0.0, float(p.get("human") or 0))
    if not swing and not human:
        return None
    name = f"DigitalCrate swing {round(swing * 100)}%" + (f" humanize {round(human * 100)}%" if human else "")
    return dict(name=name, swing=swing, timing=100.0, random=groove_random(human, bpm))


def _rack_file(path, root=None):
    """A rack pad's sample in the library (None when the path is not a library file there)."""
    root = Path(root or C.LIB_ROOT).resolve()
    f = (root / str(path)).resolve() if path else None
    return f if f is not None and root in f.parents and f.exists() else None


def rack_pad_cell(x, f, take=False):
    """How the Drum Sampler is set to play a pad as the page plays it (rkHit): from its start (a take from its own hit)
    for its length (start and length as shares of the whole sample), tape-tuned, and its decay (held 5 ms, then the
    decay) or, with an end set, held until the end less 4 ms and faded over 4 ms, as the page fades it. Live's Decay
    is the page's x als.DRUM_DECAY_RATIO (Calibration 4: the Drum Sampler falls 2.1 times as fast for the same
    setting), so the two fall alike; the 4 ms fade too (Live's then reaches -40 dB at the page's end).
    -> drum_cell's {start, length, transpose, hold, decay}"""
    import soundfile as sf
    from .als import DRUM_DECAY_RATIO
    info = sf.info(str(f))
    dur = info.frames / info.samplerate
    tune = float(x.get("tune") or 0)
    rate = 2 ** (tune / 12)
    if take:
        y, sr = sf.read(str(f), dtype="float32", always_2d=True)
        a = hit_start(y.T, sr)
    else:
        a = min(float(x.get("start") or 0), dur)
    end = x.get("end")
    span = max(0.0, min(float(end) - float(x.get("start") or 0) if end else dur - a, dur - a))
    decay = float(x.get("decay") or 0)
    if decay:
        hold, dec = 0.005, decay * DRUM_DECAY_RATIO
    elif end:
        hold, dec = max(0.001, span / rate - 0.004), 0.004 * DRUM_DECAY_RATIO
    else:
        hold, dec = span / rate + 0.05, 0.25
    return dict(start=a / dur if dur else 0.0, length=span / dur if dur else 1.0, transpose=tune, hold=hold, decay=dec)


def _rack_pads_midi(p, reg, parts, root=None):
    """Put a rack slot's pads into its Drum Rack (reg: the track's {pads, keys, names}, shared by every section it plays
    in: a pad set the same way in two sections is one pad), its sample and takes copied into parts. A pad's takes get
    pads of their own on the notes after it, named "<name> take 2"... -> {(pad index, take): note}"""
    import hashlib
    import shutil
    from .ableton import BASE_NOTE
    from .export import _safe
    out = {}

    def copy(path):
        src = _rack_file(path, root)
        if src is None:
            return None
        h = hashlib.sha1(str(path).encode()).hexdigest()[:6]
        g = parts / (_safe(f"Rack - {Path(str(path)).stem}")[:60] + f" {h}{src.suffix.lower()}")
        if not g.exists():
            shutil.copy2(src, g)
        return g

    for j, x in enumerate(p.get("pads") or ()):
        key = json.dumps([x.get("sample"), list(x.get("takes") or []), x.get("start") or 0, x.get("end"), x.get("tune") or 0,
                          x.get("decay") or 0, float(x.get("db") or 0), int(x.get("choke") or 0), x.get("label") or x.get("kind") or ""])
        if key not in reg["keys"]:
            f = copy(x.get("sample"))
            notes = []
            if f is not None:
                base = str(x.get("label") or x.get("kind") or Path(str(x.get("sample"))).stem).strip() or "pad"
                name, k = base, 2
                while name in reg["names"]:  # (the same name for a pad set another way in another snapshot)
                    name = f"{base} ({k})"; k += 1
                reg["names"].add(name)
                common = dict(gain=10 ** (float(x.get("db") or 0) / 20), choke=int(x.get("choke") or 0), variant=key)
                for w, (path, take) in enumerate([(x.get("sample"), False)] + [(t, True) for t in x.get("takes") or []]):
                    g = f if w == 0 else copy(path)
                    note = BASE_NOTE + len(reg["pads"])
                    if g is None or note > 127:
                        notes.append(None)
                        continue
                    reg["pads"].append(dict(common, name=name if w == 0 else f"{name} take {w + 1}", file=g, note=note,
                                            **rack_pad_cell(x, g, take)))
                    notes.append(note)
            reg["keys"][key] = notes
        for w, note in enumerate(reg["keys"][key]):
            if note is not None:
                out[j, w] = note
    return out


def oneshot_loop(p, bpm, key, out, areas=True):
    """A one-shot slot's pattern as a loop: its sample (shifted to the key, trimmed, at your pitch offset) at each of
    its steps, in a file exactly as long as the pattern takes to come round (cycle x every). -> beats
    areas: pitch areas rendered in, as the mixer plays them: a hit starts at its step's shift and, held or just
    ringing, changes pitch at each area edge while it sounds, carrying on from where it was. An area changes the pitch
    and not the timing (a held hit: tape-style, on its loop)."""
    import soundfile as sf
    from .stretch import repitch
    warped = bool(p.get("warp"))
    semis = float(p.get("off") or 0) + float(p.get("ct") or 0) / 100
    src = oneshot_warp(p["sample"], key, p.get("trim"), p["warp"], bpm, semis) if warped \
        else shot_source(p["sample"], key, bpm)
    y, sr = sf.read(str(src), dtype="float32", always_2d=True)
    y = y.T
    if y.shape[0] == 1:
        y = np.repeat(y, 2, 0)
    if sr != C.SR:
        from scipy.signal import resample_poly
        y = resample_poly(y, C.SR, sr, axis=1).astype(np.float32)
    if not warped:
        t = p.get("trim") or [0, 1]
        if t[1] - t[0] > 0.005:
            y = y[:, int(t[0] * y.shape[1]):int(t[1] * y.shape[1])]
        if semis:
            y = repitch(y, semis)  # as the mixer plays it: pitch and length together
    if p.get("back"):
        y = y[:, ::-1]  # played backwards

    def hit(frac, src=None):
        """The piece as one hit plays: its first `frac` (a step can play half or a quarter), with your fades."""
        src = y if src is None else src
        h = src[:, :max(1, int(src.shape[1] * frac))].copy()
        for ms, tail in ((p.get("fin") or 3, False), (p.get("fout") or 3, True)):  # 3 ms at least: no clicks
            f = min(int(max(3.0, float(ms)) / 1000 * C.SR), h.shape[1] // 2)
            if f:
                ramp = np.linspace(0, 1, f, dtype=np.float32)
                if tail:
                    h[:, -f:] *= ramp[::-1]
                else:
                    h[:, :f] *= ramp
        return h

    gate = {int(k): float(v) for k, v in (p.get("gate") or {}).items()}
    n, every = int(p.get("n") or 1), int(p.get("every") or 1)
    pr = clean_pr(p.get("pr"), 16 * n) if areas else []
    shifted = {0: y}

    def at(r):
        """The piece an area's shift r plays."""
        if r not in shifted:
            if warped:
                w, _ = sf.read(str(oneshot_warp(p["sample"], key, p.get("trim"), p["warp"], bpm, semis + r)), dtype="float32", always_2d=True)
                w = w.T if w.shape[1] == 2 else np.repeat(w.T, 2, 0)
                shifted[r] = w[:, ::-1] if p.get("back") else w
            else:  # the piece shifted, as long as before (an area changes the pitch, not the timing)
                from .stretch import signalsmith
                w = signalsmith(np.ascontiguousarray(y), float(r), 1.0)
                shifted[r] = w[:, :y.shape[1]] if w.shape[1] >= y.shape[1] else np.pad(w, ((0, 0), (0, y.shape[1] - w.shape[1])))
        return shifted[r]
    beats = n * every * 4
    N = int(round(beats * 60.0 / float(bpm) * C.SR))
    loop = np.zeros((2, N), np.float32)
    step = 60.0 / float(bpm) / 4 * C.SR
    steps_ = sorted(int(v) for v in p.get("steps") or [])
    sub = 4 if any(a_ != int(a_) or b_ != int(b_) for a_, b_, _ in pr) else 1  # (an area on quarter steps: looked for that finely)
    u = step / sub

    def ring(st, frac):
        """A hit that isn't held, as it rings: it starts at its step's shift and changes pitch wherever an area begins
        or ends while it sounds, going on from where the sample had got to (as the mixer plays it)."""
        r0 = _pr_at(pr, st % (16 * n))
        if not pr:
            return hit(frac)
        total = max(1, int(y.shape[1] * frac))  # (the piece is as long at any shift)
        rate = lambda r: 1.0
        runs, used, j = [], 0.0, 0
        while used < total and j < 16 * n * every * 2 * sub:
            r = _pr_at(pr, (st + j / sub) % (16 * n))
            if runs and runs[-1][1] == r:
                runs[-1][0] += 1
            else:
                runs.append([1, r])
            used += u * rate(r)
            j += 1
        if len(runs) < 2:
            return hit(frac, at(r0))
        xf_, pos, parts = int(0.012 * C.SR), 0.0, []
        for i, (c, r) in enumerate(runs):
            take = c * u * rate(r)
            lim = total if i == len(runs) - 1 else min(total, int(pos + take) + int(xf_ * rate(r)))
            src = at(r)
            piece = src[:, int(pos):lim]
            if not piece.shape[1]:
                break
            piece = piece.copy()
            if i < len(runs) - 1:
                want = int(round(c * u)) + xf_
                piece = piece[:, :want] if piece.shape[1] >= want else np.pad(piece, ((0, 0), (0, want - piece.shape[1])))
            parts.append(piece)
            pos += take
        out = np.zeros((2, sum(q.shape[1] for q in parts)), np.float32)
        ramp = np.sin(np.linspace(0, np.pi / 2, xf_, dtype=np.float32))
        o = 0
        for i, piece in enumerate(parts):
            piece = piece.copy()
            f = min(xf_, piece.shape[1])
            if i:
                piece[:, :f] *= ramp[:f]
            if i < len(parts) - 1:
                piece[:, -f:] *= ramp[::-1][-f:]
            out[:, o:o + piece.shape[1]] += piece
            o += piece.shape[1] - (xf_ if i < len(parts) - 1 else 0)
        return hit(1.0, out[:, :max(1, o)])

    for st in steps_:
        a = int(round(st * step))
        if p.get("hold") and not warped and not p.get("back"):  # held until the next hit (or once round, with one hit)
            later = [s2 for s2 in steps_ if s2 > st]
            g = (later[0] if later else n * 16 if every > 1 else steps_[0] + n * 16) - st  # (a track that rests every other time round: to the end of its turn)
            gap = g * step
            runs = []  # [steps (quarter steps where an area is that fine), shift]: the hold, split where the pitch changes
            for j in range(int(g * sub)):
                r = _pr_at(pr, (st + j / sub) % (16 * n))
                if runs and runs[-1][1] == r:
                    runs[-1][0] += 1
                else:
                    runs.append([1, r])
            if len(runs) < 2:
                r = runs[0][1] if runs else 0
                y1 = hit(1.0, _sustain(at(r), int(gap), p["sample"]))
            else:
                full = _sustain(y, int(sum(c * u * 2 ** (r / 12) for c, r in runs)) + 64, p["sample"])
                xf_, pos, parts = int(0.012 * C.SR), 0.0, []
                for c, r in runs:
                    take = c * u * 2 ** (r / 12)
                    piece = full[:, int(pos):int(pos + take) + int(xf_ * 2 ** (r / 12))]
                    piece = repitch(piece, r) if r else piece.copy()
                    want = int(round(c * u)) + xf_
                    piece = piece[:, :want] if piece.shape[1] >= want else np.pad(piece, ((0, 0), (0, want - piece.shape[1])))
                    parts.append(piece)
                    pos += take
                y1 = np.zeros((2, int(gap) + xf_), np.float32)
                ramp = np.sin(np.linspace(0, np.pi / 2, xf_, dtype=np.float32))
                o = 0
                for i, piece in enumerate(parts):
                    piece = piece.copy()
                    if i:
                        piece[:, :xf_] *= ramp
                    piece[:, -xf_:] *= ramp[::-1]
                    m_ = min(piece.shape[1], y1.shape[1] - o)
                    y1[:, o:o + m_] += piece[:, :m_]
                    o += piece.shape[1] - xf_
                y1 = hit(1.0, y1[:, :int(gap)])
        else:
            y1 = ring(int(st), gate.get(int(st), 1.0))
        seg = y1[:, :max(0, N - a)]
        loop[:, a:a + seg.shape[1]] += seg
        if y1.shape[1] > N - a:  # it rings past the end: into the start of the next time round
            tail = y1[:, N - a:N - a + N]
            loop[:, :tail.shape[1]] += tail
    sf.write(str(out), np.clip(loop, -1, 1).T, C.SR, subtype="PCM_24")
    return beats


REVERBS = {"room": dict(decay=0.7, pre=0.008, bright=0.75, er=5), "plate": dict(decay=1.8, pre=0.012, bright=0.9, er=0),
           "hall": dict(decay=3.2, pre=0.028, bright=0.6, er=8)}  # (the page's BLEND.REVERBS)
REVERB_WET = 0.9


def reverb_ir(kind="plate", decay=None, sr=None):
    """The mixer's reverb as its impulse response: the page's BLEND.makeIR, number for number (the same seeded noise,
    three bands each with its own decay, a few early echoes, scaled to the same loudness whatever its length).
    -> float32 (2, n)"""
    from scipy.signal import lfilter
    sr = int(sr or C.SR)
    kind = kind if kind in REVERBS else "plate"
    R = REVERBS[kind]
    T = max(0.2, min(8.0, float(decay or 0) or R["decay"]))
    n = int(np.ceil((T * 1.25 + R["pre"]) * sr))
    pre = int(R["pre"] * sr)
    m, er = n - pre, int(R["er"])
    draws = 2 * (4 * m + 2 * er)
    # the page's generator (seed = seed * 1664525 + 1013904223 mod 2^32, from 1234567), all its draws at once:
    # x_k = a^k x_0 + c (a^(k-1) + ... + 1), the powers and their sums wrapping in 32 bits as its seed does
    ak = np.cumprod(np.full(draws, 1664525, np.uint32), dtype=np.uint32)
    geo = np.concatenate([[1], 1 + np.cumsum(ak[:-1], dtype=np.uint32)]).astype(np.uint32)
    u = (ak * np.uint32(1234567) + np.uint32(1013904223) * geo).astype(np.uint32) / 4294967296.0
    out = np.zeros((2, n))
    t = np.arange(m) / sr
    kL, kH = np.exp(-2 * np.pi * 350 / sr), np.exp(-2 * np.pi * 3500 / sr)
    tL, tM, tH = T * 1.15, T, T * (0.35 + 0.45 * R["bright"])
    att = int(0.012 * sr)
    e = lambda b: 10 ** (-3 * t / b)  # -60 dB at each band's decay time
    k = 0
    for ch in range(2):
        x = (u[k:k + 4 * m].reshape(m, 4).sum(1) - 2) * 1.2
        k += 4 * m
        lp = lfilter([1 - kL], [1, -kL], x)
        lp2 = lfilter([1 - kH], [1, -kH], x)
        low, high, mid = lp, x - lp2, lp2 - lp
        out[ch, pre:] = (low * e(tL) * 1.6 + mid * e(tM) + high * e(tH) * R["bright"]) * np.minimum(1, np.arange(m) / att)
        for j in range(er):
            at = pre + int((0.004 + u[k] * 0.05) * sr * (1.6 if kind == "hall" else 1))
            sign = -1 if u[k + 1] < 0.5 else 1
            k += 2
            if at < n:
                out[ch, at] += sign * (0.9 - j * 0.08)
    out *= 1 / np.sqrt((out ** 2).sum() / 2 + 1e-12)
    return out.astype(np.float32)


def _export_fx(p):
    """A slot's effects as the Live set takes them: {eq, eq_on, delay, send, dry} with only what is in use.
    dry: what the Delay device leaves of the dry sound (made up in the clip's gain)."""
    out = {}
    eq = [float(g or 0) for g in (list(p.get("eq") or []) + [0, 0, 0])[:3]]
    if any(eq):
        out["eq"], out["eq_on"] = eq, p.get("eqOn") is not False
    amount = float(p.get("dly") or 0)
    if amount > 0 and p.get("dlyOn") is not False:
        fb = p.get("fb")
        out["delay"] = dict(note=p.get("dt") or "1/8", feedback=0.35 if fb is None else float(fb), amount=amount)
    rev = float(p.get("rev") or 0)
    if rev > 0 and p.get("revOn") is not False:
        out["send"] = rev
    return out


def _export_mutes(sections):
    """What the export does with mute and solo. A slot muted (or soloed away) in every section it is in: its clips
    are all written and the track's mute button (activator) is off. Muted in only some: no clip in those sections
    (in Session, an empty slot with its stop button). Solo: when the same slots are soloed in every section it
    becomes the tracks' solo button; otherwise a slot soloed away in a section counts as muted there.
    -> ({(section index, slot id) to write}, {slot ids soloed in Live}, {slot ids muted throughout})"""
    sets = [{sid for sid, p in (sec.get("slots") or {}).items() if p and p.get("solo")} for sec in sections]
    solo = sets[0] if sets and sets[0] and all(x == sets[0] for x in sets) else set()
    off, present = {}, {}
    for si, sec in enumerate(sections):
        for sid, p in (sec.get("slots") or {}).items():
            if not p:
                continue
            o = bool(p.get("mute")) or (not solo and bool(sets[si]) and sid not in sets[si])
            off[si, sid] = o
            present.setdefault(sid, []).append(o)
    off_all = {sid for sid, v in present.items() if all(v)}
    keep = {(si, sid) for (si, sid), o in off.items() if not o or sid in off_all}
    return keep, solo, off_all


def export(name, bpm, key, sections, bars=8, reveal=True, layout="session", areas="baked", effects="live", reverb=None, to=None, extras=None, glue=True, master=True, racks="midi"):
    """The mashup as a Live set: a track per slot; every part a looping clip of exactly its bars at the tempo.
    Parts and the set go to <Ableton samples>/Mashups/<name>/.

    Mute and solo carry over as _export_mutes says.
    effects: what becomes of the mixer's EQ, delay and reverb. "live" (also True) writes them as Live's devices on
    each track (als.write_mashup), set as the track has them in the first section it plays in: an approximation that
    can be changed in Live; a Live whose device presets can't be found gives a dry set instead. "rendered" writes
    them into each part's audio as the mixer computes them (mixfx.channel), the echoes and reverb that ring past the
    loop's end wrapped into its start; each section's clip has that section's own settings; no devices. "dry" (also
    False) leaves them out. reverb: the mixer's {type, decay}. Harmonics, the ducks, the master and the blends are
    never written. The result's effects: {mode, eq, delay, reverb: how many tracks, note: why a mode fell back}.
    extras: with effects "live", the rest of the mixer as devices too: some of "harmonics", "duck", "glue", "master",
    True for all, False for none; None is als.DEFAULT_EXTRAS (harmonics, glue, master: the ones a bounce of the
    calibration set showed close enough; the duck is not). harmonics: a rack on each track that has some (the part
    beside its driven or octave copy), the part's level compensation on the rack's chains; duck: a compressor on each
    bass track keyed from the drums track (a section's duck: {slot id: {on, db}} can switch it off); glue: a group
    track round the drums, tops and drum racks with a compressor, when `glue`; master: the master chain on the Main
    track, its fader at 0.9, when `master`. The result's effects["extras"] counts what was written.
    areas: "baked" renders pitch areas into the parts as the mixer plays them (the clip then plays its file as it is).
    "live" leaves them out of the audio and writes each as a step in its clip's Transposition envelope, so it can be
    changed in Live: Live's Complex Pro warping then does the shift, which sounds different from the mixer.
    A stem track's fades (fadein, fadeout: beats, clean_fades): a Utility first on its track whose Gain each clip's
    envelope moves from 0 up and back down every pass of the loop (als.fade_events), which you can change in Live; with
    effects "rendered", or a Live without Utility, rendered into the part before its effects. The result's fades: {clips,
    form: "envelope" or "rendered"}.

    layout: "session" puts each section (a snapshot, or just the mixer as it is) in a scene of its own, its parts in
    their tracks' slots, each clip looping over its own length; a track that doesn't play in a section has an empty
    slot there with its stop button, so launching the scene silences it, as recalling the snapshot does.
    "arrangement" lays the sections end to end in the Arrangement, `bars` each, with a locator each. "both" does both.

    to: where to write the set instead (a path ending in .als): the set goes there under that name, its parts in
    "<name> Parts" beside it.

    racks: what a drum rack slot becomes. "midi" (the default): a MIDI track with a Drum Rack, a pad per rack pad (and
    per take, on the notes after it) playing its sample (copied into the parts) as the page plays it, as far as Live's
    Drum Sampler can (_rack_pads_midi), and a MIDI clip per scene or section with every hit of the pattern
    (rack_notes); the make-up an audio track puts in its clips' gain goes into a Utility after the Drum Rack. A pad
    muted wherever it plays is a muted pad with its notes; muted in only some sections, its notes are left out there.
    "groove": as "midi", but the notes on the grid (rack_notes straight; a flam's grace hit stays a note) and the
    swing and humanize's timing in a groove in the set's Groove Pool (rack_groove), one per distinct setting, that
    every clip of the rack points at: changeable in Live by the groove's Timing (100%: as the mixer) and Random. A
    rack with neither gets no groove. A rack swung more than a groove can carry (als.groove_fits: Live reads a 16th
    pushed past half a 16th as the next one) has its timing in the notes, as "midi", in that section; the result's
    racks["baked"] names those racks and racks["note"] says why. "audio": the pattern rendered as a looping audio clip
    (rack_loop), the safe choice. With effects "rendered", or a Live without what the MIDI form needs, racks are audio
    and the result's racks["note"] says why; a Live without a groove to build on writes "groove" as "midi".

    sections: [{label, order: [slot ids], roles: {id: stem}, slots: {id: part with its mix settings}}]"""
    import shutil
    from .als import write_mashup
    if areas not in ("baked", "live"):
        raise ValueError(f"unknown areas {areas!r}: baked or live")
    if racks not in ("midi", "groove", "audio"):
        raise ValueError(f"unknown racks {racks!r}: midi, groove or audio")
    live = areas == "live"
    mode = {True: "live", False: "dry", None: "dry"}[effects] if isinstance(effects, (bool, type(None))) else effects
    if mode not in ("rendered", "live", "dry"):
        raise ValueError(f"unknown effects {effects!r}: rendered, live or dry")
    fx_note = None
    if mode == "live":
        from . import als as _als
        try:
            _als.devices_ok()
        except (FileNotFoundError, KeyError, OSError) as e:
            mode, fx_note = "dry", f"none: {e}"
    effects = mode == "live"
    ALL = ("harmonics", "duck", "glue", "master")
    if extras is None and effects:
        extras = _als.DEFAULT_EXTRAS
    extras = set(ALL if extras is True else () if not extras else [extras] if isinstance(extras, str) else extras) if effects else set()
    if extras - set(ALL):
        raise ValueError(f"unknown extras {sorted(extras - set(ALL))}: {', '.join(ALL)}")
    if extras:
        try:
            if "harmonics" in extras:
                _als._rack_template(); _als.device("Saturator"); _als.device("Roar")
            if "duck" in extras:
                _als.device("Multiband Dynamics")
            if "glue" in extras:
                _als._group_template()
            if extras & {"glue", "master"}:
                _als.device("Compressor")
        except (FileNotFoundError, KeyError, OSError) as e:
            extras, fx_note = set(), f"extras left out: {e}"
    has_rack = any(((sec.get("roles") or {}).get(sid) or (p or {}).get("stem")) == "rack"
                   for sec in sections for sid, p in (sec.get("slots") or {}).items() if p)
    rk_note = None
    if has_rack and racks != "audio" and mode == "rendered":
        racks, rk_note = "audio", "as audio: the effects are rendered into it"
    elif has_rack and racks != "audio":
        from . import als as _als_rk
        try:
            _als_rk.drums_ok()
        except (FileNotFoundError, KeyError, OSError) as e:
            racks, rk_note = "audio", f"as audio: {e}"
        if racks == "groove":
            try:
                _als_rk.groove_template()
            except (FileNotFoundError, KeyError, OSError) as e:
                racks, rk_note = "midi", f"timing in the notes: {e}"
    rack_reg = {}
    rk_baked = {}   # (racks="groove": the racks swung too far for a groove, their timing in the notes: {name: swing %})
    from .als import groove_fits as als_groove_fits
    roles_of = {}
    rev_kind = (reverb or {}).get("type") if (reverb or {}).get("type") in REVERBS else "plate"
    rev_decay = (reverb or {}).get("decay")
    used = dict(eq=set(), delay=set(), reverb=set())
    ir_ = []

    def baked(f, p, sid):
        """The part's file with this slot's effects rendered in (f itself when it has none in use)."""
        import hashlib
        import soundfile as sf
        from . import mixfx
        fx = _export_fx(p)
        if fx.get("eq_on") is False:
            fx.pop("eq", None)
        on = mixfx.in_use(fx)
        if not any(on.values()):
            return f
        for k_, v in on.items():
            if v:
                used[k_].add(sid)
        sig = json.dumps([fx.get("eq") if on["eq"] else None, fx.get("delay") if on["delay"] else None,
                          [fx.get("send"), rev_kind, rev_decay] if on["reverb"] else None, float(bpm)], sort_keys=True)
        g = f.with_name(f"{f.stem} fx{hashlib.sha1(sig.encode()).hexdigest()[:8]}.wav")
        if not g.exists():
            y, sr = sf.read(str(f), dtype="float32", always_2d=True)
            if on["reverb"] and not ir_:
                ir_.append(reverb_ir(rev_kind, rev_decay, sr))
            sf.write(str(g), mixfx.channel(y.T, sr, bpm, fx, ir_[0] if on["reverb"] else None).T, sr, subtype="FLOAT")
        return g
    if layout not in ("session", "arrangement", "both"):
        raise ValueError(f"unknown layout {layout!r}: session, arrangement or both")
    from .export import _safe
    lib = library()
    if to:  # a place and name you chose: the set there, its parts in "<name> Parts" beside it
        to = Path(to).expanduser()
        dest, set_name = to.parent, _safe(to.stem)
        parts = dest / f"{set_name} Parts"
    else:
        dest, set_name = C.MASHUPS_DIR / _safe(name), _safe(name)
        parts = dest / "Parts"
    parts.mkdir(parents=True, exist_ok=True)
    bars = max(1, int(bars))
    tracks, order = {}, []
    locators, n_clips, n_areas, n_fades = [], 0, 0, 0
    from .als import fade_events

    def fader_ok():
        """Whether the installed Live has the Utility a track's fades are drawn on (else they are rendered in)."""
        if "ok" not in fade_note:
            try:
                from . import als as _als_f
                _als_f.device("Utility")
                fade_note["ok"] = True
            except (FileNotFoundError, KeyError, OSError) as e:
                fade_note.update(ok=False, note=f"rendered: {e}")
        return fade_note["ok"]
    fade_note = {}
    keep, solo, off_all = _export_mutes(sections)
    for si, sec in enumerate(sections):
        start = si * bars * 4
        locators.append((start, sec.get("label") or "ABCDEFGH"[si % 8]))
        slots = sec.get("slots") or {}
        state = dict(bpm=bpm, key=key, slots={i: p for i, p in slots.items() if p and p.get("track") is not None})
        inf = info(state)["slots"]
        for sid in sec.get("order") or list(slots):
            p = slots.get(sid)
            if not p or (si, sid) not in keep:
                continue
            role = (sec.get("roles") or {}).get(sid) or p.get("stem") or sid
            clip_fades = None
            if role in ("oneshot", "vox", "pad"):
                if not p.get("sample") or not p.get("steps"):
                    continue
                f = parts / (_safe(f"{'Pad' if role == 'pad' else 'One-shot'} - {p.get('artist', '')} - {p.get('title', '')}")[:70] + f" {sid[-4:]}{si}.wav")
                beats = oneshot_loop(p, bpm, key, f, areas=not live)
                if mode == "rendered":
                    g = baked(f, p, sid)
                    if g != f:
                        f.unlink(missing_ok=True)  # (the pattern without its effects: not used by this set)
                        f = g
                pn, every = int(p.get("n") or 1), int(p.get("every") or 1)
                ar = [(a_ + 16 * pn * e, b_ + 16 * pn * e, sm) for e in range(every) for a_, b_, sm in clean_pr(p.get("pr"), 16 * pn)]
                label = f"{p.get('artist', '')} — {p.get('title', '')} (one-shot)"
            elif role == "rack" and racks != "audio":  # a drum rack: a Drum Rack of its pads, its pattern as notes
                if not any(x.get("sample") and x.get("steps") and not x.get("mute") for x in p.get("pads") or ()):
                    continue
                reg = rack_reg.setdefault(sid, dict(pads=[], keys={}, names=set(), seen={}))
                note_of = _rack_pads_midi(p, reg, parts)
                grooved = racks == "groove" and als_groove_fits(p.get("swing"))
                if racks == "groove" and not grooved:
                    rk_baked.setdefault(" — ".join(x_ for x_ in (p.get("artist"), p.get("title")) if x_) or f"drum rack {sid}",
                                       round(float(p.get("swing") or 0) * 100))
                notes, beats = rack_notes(p, bpm, lambda j, w: note_of.get((j, w)), straight=grooved)
                pads_ = p.get("pads") or []
                key_of = {j: next(q["variant"] for q in reg["pads"] if q["note"] == nt) for (j, w), nt in note_of.items() if w == 0}
                for j, v_ in key_of.items():
                    reg["seen"].setdefault(v_, []).append(bool(pads_[j].get("mute")))
                f, ar = None, []
                label = f"{p.get('artist', '')} — {p.get('title', '')} (drum rack)"
            elif role == "rack":  # a drum rack: its pattern as one loop (the pads summed, as they are)
                if not any(x.get("sample") and x.get("steps") and not x.get("mute") for x in p.get("pads") or ()):
                    continue
                f = parts / (_safe(f"Drum rack - {p.get('artist', '')} - {p.get('title', '')}")[:70] + f" {sid[-4:]}{si}.wav")
                beats = rack_loop(p, bpm, f)
                if mode == "rendered":
                    g = baked(f, p, sid)
                    if g != f:
                        f.unlink(missing_ok=True)
                        f = g
                ar = []
                label = f"{p.get('artist', '')} — {p.get('title', '')} (drum rack)"
            elif p.get("track") is not None and int(p["track"]) in lib:
                m = lib[int(p["track"])]
                k, n = float(p.get("k") or 1), int(p.get("n") or 4)
                semis = (inf.get(sid) or {}).get("semis", 0) + float(p.get("ct") or 0) / 100
                legacy = bool(p.get("legacyLoop"))
                cond = int(p.get("cond") or 0) if role == "bass" or role in CLEANABLE else 0
                cut = clean_cut(p.get("cut"), len(m["bars"]) - 1)
                beats = (cut_bars(cut) / k if cut else n) * 4
                ar = clean_pr(p.get("pr"), int(round(beats * 4)), whole=True) if role not in DRUM_ROLES else []
                # the track's fades: rendered into the part with the effects, else a Utility's envelope (editable)
                fades = clean_fades((p.get("fadein"), p.get("fadeout")), beats)
                bake = any(fades) and (mode == "rendered" or not fader_ok())
                # backwards: rendered so (Live has no reverse to switch), the fades after it as ever; the areas are
                # rendered before the mirror, or, editable, their steps mirrored to where they sound
                back = bool(p.get("back"))
                src = render(p["track"], role, p["bar0"], n, bpm, semis, k, legacy=legacy, cond=cond, cut=cut,
                             xf=p.get("xf") or 0, pr=None if live else ar, fade=fades if bake else None, back=back)
                if back and live:
                    L_ = int(round(beats * 4))
                    ar = sorted((L_ - b_, L_ - a_, sm) for a_, b_, sm in ar)
                b0 = half_bar(p["bar0"])
                variant = (" legacy" if legacy else "") + (f" {'even' if role == 'bass' else 'clean'}{cond}" if cond else "")
                if role == "bass" or cut or (ar and not live) or bake or back:
                    variant += f" {src.stem}"
                f = parts / (_safe(f"{role.capitalize()} - {m['artist']} - {m['title']}")[:64]
                                      + f" b{b0 + 1:g}-{b0 + src_bars(n, k):g} {semis:+g}st{variant}.wav")
                if not f.exists():
                    shutil.copy2(src, f)
                if mode == "rendered":
                    f = baked(f, p, sid)
                label = f"{m['artist']} — {m['title']} · " + (f"{len(cut)} pieces" if cut else f"bars {b0 + 1:g}–{b0 + src_bars(n, k):g}")
                if any(fades):
                    n_fades += 1
                    if not bake:
                        clip_fades = fade_events(*fades, beats)
            else:
                continue
            db = float(p.get("db") or 0)
            if sid not in tracks:
                order.append(sid)
                tracks[sid] = dict(label={"oneshot": "One-shot", "vox": "Vocal shot", "rack": "Drum rack"}.get(role, role.capitalize()), category=ROLE_CAT.get(role),
                                   volume=10 ** (db / 20), db=db, drums=role in DRUM_ROLES, clips=[], names=set(),
                                   mute=sid in off_all, solo=sid in solo, **(_export_fx(p) if effects else {}))
                roles_of[sid] = role
                amount = max(0.0, min(1.0, float(p.get("harm") or 0)))
                if "harmonics" in extras and amount > 0:
                    import soundfile as sf
                    from . import mixfx
                    kind = "oct" if p.get("hk") == "oct" else "drive"
                    if f is None:  # (a MIDI drum rack: the pattern as audio only to measure it, as the mixer does)
                        import tempfile
                        with tempfile.TemporaryDirectory() as td:
                            rack_loop(p, bpm, Path(td) / "rack.wav")
                            y, ysr = sf.read(str(Path(td) / "rack.wav"), dtype="float64", always_2d=True)
                    else:
                        y, ysr = sf.read(str(f), dtype="float64", always_2d=True)
                    comp = 1.0 if p.get("hup") else mixfx.harm_comp(y.T, mixfx.harm_path(y.T, ysr, kind), amount)
                    tracks[sid]["harm"] = dict(kind=kind, amount=amount, gain=float(comp))
                d = (sec.get("duck") or {}).get(sid) or {}
                if "duck" in extras and role == "bass" and d.get("on") is not False:
                    tracks[sid]["duck_db"] = max(0.0, min(12.0, float(d["db"]))) if d.get("db") is not None else 3.0
            tr = tracks[sid]
            tr["names"].add(label.split(" · ")[0])
            # (a device's Dry/Wet turns the dry down: the delay's to 1 / (1 + amount), the reverb's as als.reverb_wet says
            # (both curves measured in Live); one after the other, the two make-ups multiply)
            from .als import reverb_wet
            makeup = (1 + tr["delay"]["amount"] if tr.get("delay") else 1) * (1 / reverb_wet(REVERB_WET * tr["send"])[1] if tr.get("send") else 1)
            if tr.get("harm"):  # a shaper must get the part at its own level: the make-up goes after it, on the rack's chains
                if "made_up" not in tr["harm"]:
                    tr["harm"]["gain"] *= makeup
                    tr["harm"]["made_up"] = True
                makeup = 1
            tr["clips"].append(dict(file=f, start=start, end=start + bars * 4, beats=beats, gain=makeup * 10 ** ((db - tr["db"]) / 20),
                                    label=label, scene=si, pitch=[(a_ / 4, b_ / 4, sm) for a_, b_, sm in ar] if live else []))
            if clip_fades:
                tr["clips"][-1]["fades"] = clip_fades
                tr["fades"] = True
            if f is not None:
                # Live's own fades at an audio clip's edges off, its Fade too: every part is a loop the mixer plays as
                # it is. Calibration 4: the default fade-in cut a clip's first transient to -34.8 dB (Fade already off);
                # with the edge fades off it was kept (0 dB). No click can come of it: a stem part is rendered with 2 ms
                # in and out (render), and the one-shot, pad and rack loops wrap their tails round to the start.
                tr["clips"][-1].update(fade=False, edge_fades=False)
            if f is None and racks == "groove" and als_groove_fits(p.get("swing")):  # (its swing and humanize: a groove in the set's pool)
                tr["clips"][-1]["groove"] = rack_groove(p, bpm)
            if f is None:  # (its notes, each with its pad's kind of pad and whether that pad is muted here: settled below)
                tr["clips"][-1]["raw"] = [(t_, pt_, d_, v_, key_of.get(j_), bool(pads_[j_].get("mute"))) for t_, pt_, d_, v_, j_ in notes]
            n_areas += len(ar)
            n_clips += 1
    if not n_clips:
        raise ValueError("nothing to export: the mashup has no parts playing")
    rk_out = dict(pads=0, notes=0)
    for sid, reg in rack_reg.items():  # the Drum Racks, now that every section's pads are known
        tr = tracks[sid]
        off = {v for v, seen in reg["seen"].items() if all(seen)}   # muted wherever it plays: a muted pad with its notes
        for c in tr["clips"]:
            c["notes"] = [(t_, pt_, d_, v_) for t_, pt_, d_, v_, var, m in c.pop("raw") if not m or var in off]
            rk_out["notes"] += len(c["notes"])
        gains = [c["gain"] for c in tr["clips"]]
        same = all(abs(g - gains[0]) < 1e-6 for g in gains)
        for c in tr["clips"]:   # (the make-up and a snapshot's own level: a MIDI clip has no gain, a Utility does)
            c["level"] = None if same else c["gain"]
        tr["rack"] = dict(pads=[dict({k_: v_ for k_, v_ in q.items() if k_ != "variant"}, mute=q["variant"] in off) for q in reg["pads"]],
                          gain=None if same and abs(gains[0] - 1) < 1e-6 else gains[0])
        rk_out["pads"] += len(reg["pads"])
    out_tracks = []
    for sid in order:
        tr = tracks[sid]
        if len(tr["names"]) == 1:  # one song throughout: name the track after it
            tr["label"] = f"{tr['label']} · {next(iter(tr['names']))}"[:80]
        out_tracks.append(tr)
    scenes = [nm for _, nm in locators] if layout != "arrangement" else None
    if effects and any(t.get("send") for t in out_tracks):
        import soundfile as sf
        kind = (reverb or {}).get("type") if (reverb or {}).get("type") in REVERBS else "plate"
        ir = reverb_ir(kind, (reverb or {}).get("decay"))
        f = parts / f"Reverb {kind} {ir.shape[1] / C.SR:.2f}s.wav"
        sf.write(str(f), ir.T, C.SR, subtype="FLOAT")
        for t in out_tracks:  # (one response for every track: each reverb's level is its device's Dry/Wet, als.reverb_wet)
            if t.get("send"):
                t["reverb"] = dict(ir=f, wet=REVERB_WET * t["send"])
    groups, main, written = [], None, {}
    for t_ in out_tracks:
        (t_.get("harm") or {}).pop("made_up", None)
    if "glue" in extras and glue:
        members = [sid for sid in order if roles_of.get(sid) in ("drums", "tops", "rack") and sid in tracks]
        if members:  # a group's tracks sit together, after their group track: the tops move up beside the drums
            at = order.index(members[0])
            order[:] = [s_ for s_ in order[:at] if s_ not in members] + members + [s_ for s_ in order[at:] if s_ not in members]
            groups.append(dict(label="Drums", devices=[_als.glue_device()]))
            for sid in members:
                tracks[sid]["group"] = 0
            out_tracks = [tracks[sid] for sid in order]
            written["glue"] = len(members)
    if "duck" in extras:
        drums = next((k for k, sid in enumerate(order) if roles_of.get(sid) == "drums"), None)
        for sid in order:
            if drums is not None and tracks[sid].get("duck_db"):
                tracks[sid]["devices"] = [lambda ids, db=tracks[sid]["duck_db"], src=drums: _als.duck_device((ids[src], "Drums"), db)]
                written["duck"] = written.get("duck", 0) + 1
    if "master" in extras and master:
        main = dict(devices=_als.master_chain(), volume=_als.MASTER_LEVEL)
        written["master"] = 1
    if "harmonics" in extras:
        written["harmonics"] = sum(1 for t_ in out_tracks if t_.get("harm"))
    als = write_mashup(dest, set_name, out_tracks, float(bpm), len(sections) * bars * 4, locators, scenes=scenes,
                       arrangement=layout != "session", groups=groups, main=main)
    fx = dict(mode=mode, eq=sum(1 for t in out_tracks if t.get("eq")), delay=sum(1 for t in out_tracks if t.get("delay")),
              reverb=sum(1 for t in out_tracks if t.get("send"))) if mode == "live" else dict(mode=mode, **{k_: len(v) for k_, v in used.items()})
    if fx_note:
        fx["note"] = fx_note
    n_rk = sum(1 for sid in order if roles_of.get(sid) == "rack")
    if extras:
        fx["extras"] = dict({k_: 0 for k_ in sorted(extras)}, **written)
    if reveal:
        import subprocess
        subprocess.run(["open", "-R", str(als)])
    res = dict(dest=str(dest), als=als.name, tracks=len(out_tracks), clips=n_clips, sections=len(sections), bars=bars,
               layout=layout, scenes=len(scenes or ()), areas=n_areas, areas_as=areas, effects=fx)
    if n_fades:   # (how many clips fade, and how: a Utility's envelope you can change in Live, or in the audio)
        res["fades"] = dict(clips=n_fades, form="rendered" if mode == "rendered" or fade_note.get("ok") is False else "envelope",
                            **({"note": fade_note["note"]} if fade_note.get("note") else {}))
    if n_rk:
        if racks == "groove":
            from .als import groove_key
            rk_out["grooves"] = len({groove_key(c["groove"]) for t_ in out_tracks for c in t_["clips"] if c.get("groove")})
        if rk_baked:
            from .als import GROOVE_SWING_MAX
            rk_out["baked"] = sorted(rk_baked)
            why = (f"timing in the notes for {', '.join(f'{k} (swing {v}%)' for k, v in sorted(rk_baked.items()))}: "
                   f"a groove carries at most {round(GROOVE_SWING_MAX * 100)}% swing")
            rk_note = f"{rk_note}; {why}" if rk_note else why
        res["racks"] = dict(form=racks, tracks=n_rk, **(rk_out if racks != "audio" else {}), **({"note": rk_note} if rk_note else {}))
    return res


def export_default(name):
    """Where export() writes a mashup's set when you don't choose: <Ableton samples>/Mashups/<name>/<name>.als"""
    from .export import _safe
    return C.MASHUPS_DIR / _safe(name) / f"{_safe(name)}.als"


def reveal_song(track):
    """Show a song's own file (in your music folder) in Finder, selected. -> its path"""
    import subprocess
    r = connect().execute("SELECT path FROM tracks WHERE id=?", (int(track),)).fetchone()
    f = Path(r["path"]) if r and r["path"] else None
    if f is None or not f.exists():
        raise ValueError("that song's file isn't where it was (is the drive connected?)")
    subprocess.Popen(["open", "-R", str(f)])
    return str(f)


def export_root(folder=None):
    """The folder Mashup exports go to (each in a folder of its own inside). folder: make it this one from now on
    (written to the config file; takes effect at once). -> the folder"""
    if folder:
        from . import app
        f = Path(folder).expanduser()
        f.mkdir(parents=True, exist_ok=True)
        C.MASHUPS_DIR = app.set_path("mashups", f)
    return C.MASHUPS_DIR


def export_ask(name):
    """The Mac's save dialog for the Live set, starting at the default place and name. -> the chosen path (ending in
    .als), "" if it is the default, or None when cancelled."""
    import os
    import subprocess
    d = export_default(name)
    if os.environ.get("DIGITALCRATE_NO_DIALOG"):  # (the tests: no window to answer)
        return ""
    d.parent.mkdir(parents=True, exist_ok=True)
    try:  # the helper's own dialog: there at once
        from . import dragpad
        out = dragpad.save_panel(d.parent, d.name)
    except Exception:  # (no Swift compiler: AppleScript's, which takes a few seconds to come up)
        q = lambda t: '"' + str(t).replace("\\", "\\\\").replace('"', '\\"') + '"'
        r = subprocess.run(["osascript", "-e", "tell current application to activate", "-e",
                            f"POSIX path of (choose file name with prompt \"Save the Live set as\" default name {q(d.name)} "
                            f"default location POSIX file {q(d.parent)})"], capture_output=True, text=True)
        out = "" if r.returncode else r.stdout.strip()
    if not out:
        try:
            d.parent.rmdir()  # (cancelled: the folder made for the dialog goes again, if nothing is in it)
        except OSError:
            pass
        return None
    f = Path(out)
    f = f if f.suffix.lower() == ".als" else f.with_name(f.name + ".als")
    return "" if f == d else str(f)


# ---------------------------------------------------------------- saved combinations

def _mixes(con):
    con.execute("CREATE TABLE IF NOT EXISTS stem_mixes (name TEXT PRIMARY KEY, state TEXT, "
                "updated_at TEXT DEFAULT CURRENT_TIMESTAMP)")
    return con


def save_mix(name, state):
    con = _mixes(_db())
    con.execute("INSERT OR REPLACE INTO stem_mixes(name, state, updated_at) VALUES (?,?,datetime('now'))",
                (name, json.dumps(state)))
    con.commit()


def save(name, mix, state, outs=None):
    """Save a combination, and log it as a yes: each part once per mix name (a re-save of the same parts, or of a part
    swapped out and back in, adds nothing). outs: the browser's outcome records for its slots (action saved)."""
    seen = saved_parts(name)
    save_mix(name, mix)
    log("save", state, skip=set(seen))
    outcomes(outs or [], mix=name, seen=seen)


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
    """The saved combinations, newest first: names and dates (the menu), or with each one's state ready to open (full,
    or the one called name). Readying a state measures its parts (as_saved): too slow to do for all of them to list."""
    con = _mixes(_db())
    if name is None and not full:
        return [dict(name=r["name"], updated_at=r["updated_at"])
                for r in con.execute("SELECT name, updated_at FROM stem_mixes ORDER BY updated_at DESC")]
    q, args = ("SELECT * FROM stem_mixes WHERE name=?", (name,)) if name is not None else \
        ("SELECT * FROM stem_mixes ORDER BY updated_at DESC", ())
    return [dict(name=r["name"], state=as_saved(json.loads(r["state"])), updated_at=r["updated_at"])
            for r in con.execute(q, args)]


def delete_mix(name):
    con = _mixes(_db())
    con.execute("DELETE FROM stem_mixes WHERE name=?", (name,))
    con.commit()
