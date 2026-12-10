"""The library pass: separate songs into stems and keep what the mixer needs to know (library(), prepare())."""
import json
import time
from pathlib import Path

import numpy as np

from .. import config as C, songkeys
from . import core
from .core import _cache_output, _meta_path, ROLES, STEMS, TOPS_PIECES
from .groove import groove_up, make_groove


# ---------------------------------------------------------------- the library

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
        f = tops if k == "tops" else core.DIR / f"t{tid}" / f"{k}.flac"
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
    files = sorted(core.DIR.glob("t*/meta.json")) if core.DIR.exists() else []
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
        from ..percussion import drumsep
        split = drumsep
    if embed is None:
        from .. import models
        from ..audio import to_mono48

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


ON_PREPARED = []  # f(track id, meta), called after a song is prepared; added by the modules after this one (render)


def prepare_track(con, row, separate=True, have=None):
    """Separate one song and keep its stems (FLAC) and meta. Returns the meta, or None if it can't be used (no steady
    4/4 found: nothing to line up).
    have: what mining already worked out for this song, so nothing is done twice: dict(tk=its tempo and key,
    bars=its bar lines, stems=its separated stems)."""
    import librosa
    import soundfile as sf
    from .. import models
    from ..analyze import SourceFeat, bars, track_tempo_key
    from ..audio import decode, to_mono48
    from ..policy import classify_track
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
    d = core.DIR / f"t{row['id']}"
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
        try:  # its onsets and groove (mix/groove.py), from the drums stem in hand
            meta = make_groove(row["id"], drums=st["drums"]) or meta
        except Exception as e:
            print(f"    groove not read: {str(e)[:100]}", flush=True)
    if separate and "other" in meta["stems"]:
        try:  # its chords and the key of each stretch (without madmom: its filed key throughout, until a later pass)
            meta = make_chords(row["id"]) or meta
        except ImportError:
            pass
    for hook in ON_PREPARED:  # later modules' work on a freshly prepared song (render: the vocals' pitch, so a Tune never waits)
        try:
            hook(row["id"], meta)
        except Exception as e:
            print(f"    {getattr(hook, '__name__', 'hook')} failed: {str(e)[:100]}", flush=True)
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
    from ..memguard import breathe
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
        from ..pads import chords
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


def prepare(n_random=40, limit=None, separate=True, tops_only=False, new_artists=False, chords_only=False, folders=None,
            groove_only=False):
    from ..memguard import breathe
    if chords_only:
        chord_up(limit)
        return
    if groove_only:
        groove_up(limit)
        return
    top_up(limit, split=None if separate else _rough_tops, standalone=tops_only)
    if tops_only:
        return
    chord_up(limit, standalone=False)
    groove_up(limit, standalone=False)
    con = core.connect()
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
