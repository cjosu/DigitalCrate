"""Groove: when a song's drums hit against its grid, and the one groove every part of the mixer follows.

A song's onsets come from its drums stem (the band plays to the drummer: one map a song, for all its stems), found
as Bitwig finds them: an onset envelope at 5.8 ms (hop 256), a 30 ms gap (a flam), ghost hits kept with a low
strength, each onset backed up to its attack (where a cut never clicks). Its groove is 16 numbers, one per 16th of a
bar (slot 0 the downbeat): how late the hits on that slot come, as a share of a 16th (+ late; straight is sixteen
zeros). swing is the median of the odd slots, on the drum rack's scale (0.33 about triplet), never Live's 50-66%.

    onsets(drums, sr, bars)        [[t, strength], ...]: t seconds in the song, strength 1 = its bar's loudest
    profile(onsets, bars)          {prof, swing, conf, bars} or None (under 8 bars with hits)
    make_groove(track, drums)      both into the song's meta.json (prepare_track); groove_up() for songs before
    song_anchors(meta, bar0, ns, L, k)   where a part's 16th steps sit in the song, hit by hit (render's warp)
    target(state, lib)             the groove the mixer follows: auto, straight or a slot's song
    clean_groove(v)                a groove from a request: 16 numbers, or None
    swing_pct(g)                   swing on the 50-based scale percussion.py tags its loops with

meta.json: onsets ([] with no drums stem or no hits), groove ({prof, swing, conf, bars, lag}; None: too few hits or
no drums stem). Absent: the pass has not run.
"""
import json
import time

import numpy as np

from .. import config as C
from . import core
from .core import _cache_output, _meta_path, DRUM_ROLES

HOP = 256          # 5.8 ms at 44.1 kHz
WAIT = 0.03        # seconds between two onsets at least (a flam's gap)
DELTA = 0.03       # peak picking's threshold over the local mean (librosa's 0.07 drops ghost hits)
OFF_GRID = 0.45    # a hit further than this share of a 16th from its slot is off the grid (a roll, a triplet)
LEAST = 8          # bars with hits a groove needs
NEAR = 0.08        # conf: a slot-bar within this of the profile follows it
STEADY = 0.5       # under this conf, render follows the profile alone (no bar-by-bar wobble)
SCALE_BARS = 4     # bars: hits are picked against the loudest moment this near, not the song's loudest
SCALE_FLOOR = 0.1  # a passage quieter than this share of the song's loudest keeps the song's scale (its noise is not hits)
FAINT = 0.02       # a hit whose peak is under this share of its bar's loudest (-34 dB) is no hit: a ripple of a decay, bleed, a
#                    flux peak in near-silence. Anchored, it bent the map round nothing: Oris Jay's blips at -40 dB, 1.3 of a
#                    16th after an open hat, squeezed the hat's decay by a quarter ("one open hi hat ... is fucked up")
VERSION = 6        # of the onsets and the groove: a song whose groove is older is read again by groove_up (3: attacks at
#                    the steepest rise; slots against the song's own grid; 5: a slot to the hit nearest its place on the song's grid, the profile in it; 6: faint hits dropped, FAINT)


def _attack(mono, a, b, sr):
    """The sample where a hit starts inside [a, b): the foot of the steepest climb of its envelope (|x| averaged over
    the half ms before each sample; the climb over one ms), the climb extended back while it keeps a fifth of that
    pace (at most 5 ms), the foot where a tenth of it is climbed. The first sample over a quarter of the peak took a
    quieter sound just before the hit for its attack (a hat inside a kick's window: 15 ms early) and a soft start
    for the body (12 ms late); the steepest climb is the hit itself."""
    a, b = max(0, a), min(len(mono), b)
    if b - a < 2:
        return a
    d = np.abs(mono[a:b])
    w = max(1, int(0.0005 * sr))
    e = np.convolve(d, np.ones(w, dtype=d.dtype) / w)[:len(d)]   # (causal: nothing of a hit shows before it)
    step = max(1, int(0.001 * sr))
    if len(e) <= step:
        return a + int(np.argmax(e))
    rise = e[step:] - e[:-step]
    top = float(rise.max())
    if top <= 0:
        return a
    i = int(np.argmax(rise))
    lim = max(0, i - int(0.005 * sr))
    while i > lim and rise[i - 1] >= 0.2 * top:
        i -= 1
    base, goal = float(e[i]), float(e[min(len(e) - 1, i + step)])
    j = int(np.argmax(e[i:i + step + 1] >= base + 0.1 * (goal - base)))
    return a + i + j


def onsets(drums, sr, bars):
    """The drums stem's hits: [[t, s]], t its attack in seconds (4 decimals), s its strength (the onset envelope at its
    peak, 1 = the loudest of its bar; 2 decimals). drums: (channels, frames) or mono."""
    import librosa
    y = np.asarray(drums, np.float32)
    mono = np.ascontiguousarray(y.mean(0) if y.ndim == 2 else y)
    if len(mono) < HOP * 4 or not np.any(mono):
        return []
    pad = HOP * 8   # (silence before the start, so a hit on the very first sample is found too)
    mono = np.concatenate([np.zeros(pad, np.float32), mono])
    env = librosa.onset.onset_strength(y=mono, sr=sr, hop_length=HOP)
    # peaks are picked against the loudest moment nearby (a running maximum over SCALE_BARS), not the song's: a quiet
    # passage's hits are found as a loud one's are; a passage under SCALE_FLOOR of the song's loudest keeps the song's
    # scale, so its noise is not read as hits
    from scipy.ndimage import maximum_filter1d
    bt_ = np.asarray(bars, float)
    bar_frames = int(round(float(np.median(np.diff(bt_))) * sr / HOP)) if len(bt_) > 1 else int(2.0 * sr / HOP)
    near = maximum_filter1d(env, size=max(1, SCALE_BARS * bar_frames), mode="nearest")
    scaled = env / np.maximum(near, SCALE_FLOOR * float(env.max()) + 1e-9)
    peaks = librosa.onset.onset_detect(onset_envelope=scaled, sr=sr, hop_length=HOP, units="frames", normalize=False,
                                       wait=max(1, int(round(WAIT * sr / HOP))), delta=DELTA)
    if not len(peaks):
        return []
    rms = librosa.feature.rms(y=mono, frame_length=2 * HOP, hop_length=HOP)[0]
    back = librosa.onset.onset_backtrack(peaks, rms)
    at = np.array([_attack(mono, int(f0) * HOP - HOP, int(f1) * HOP + HOP, sr) for f0, f1 in zip(back, peaks)])
    t = np.maximum((at - pad) / sr, 0.0)
    s = env[peaks].astype(float)
    w = max(1, int(0.001 * sr))   # (each hit's level: the peak of its 1 ms RMS envelope in the 15 ms after its attack)
    e1 = np.sqrt(np.convolve(mono.astype(np.float64) ** 2, np.ones(w) / w, "same"))
    pk = np.array([float(e1[i:i + int(0.015 * sr)].max()) if i < len(e1) else 0.0 for i in at])
    bt = np.asarray(bars, float)
    if len(bt) > 1:
        b = np.clip(np.searchsorted(bt, t, "right") - 1, 0, len(bt) - 2)
        loud = np.zeros(len(bt) - 1)
        np.maximum.at(loud, b, pk)
        keep = pk >= FAINT * loud[b]   # (faint hits are no hits: FAINT)
        t, s, b = t[keep], s[keep], b[keep]
        if not len(t):
            return []
        top = np.zeros(len(bt) - 1)
        np.maximum.at(top, b, s)
        s = s / np.maximum(top[b], 1e-9)
    else:
        keep = pk >= FAINT * float(pk.max())
        t, s = t[keep], s[keep]
        if not len(t):
            return []
        s = s / max(float(s.max()), 1e-9)
    return [[round(float(a), 4), round(float(min(1.0, x)), 2)] for a, x in zip(t, s)]


def _slots(ons, bars, lag=0.0, prof=None, by="near"):
    """{(bar, slot): (deviation, strength)}: each onset on the nearest 16th of the song's own grid (the bar lines,
    linear inside a bar, plus lag: how far the song's beats sit from them, plus the groove's profile for each slot
    when one is given: a swung song's odd 16ths sit late, so a hit 0.55 after slot 15 is slot 15's, not the next
    downbeat's), kept within OFF_GRID of its place on that grid; the deviation is from the bar lines. Two hits on
    one slot: by "near", the one nearest its place on the grid owns it (the warp's anchors: a swung pickup 0.45 of
    a 16th before a downbeat, louder by flux than the downbeat's own kick, owned the downbeat's slot by strength,
    was dragged onto it, and the downbeat's kick rode 60 ms late: a bar heard starting late); by "strength", the
    stronger (the profile's first read, before the grid's places are known: there the loud swung 16th says where
    the slot sits, not a ghost a third of a 16th before it). Without the lag a song 0.17 late put a 32nd (0.5 + 0.17
    from its slot) on the next 16th and the warp dragged it there, 50 ms."""
    bt = np.asarray(bars, float)
    nb = len(bt) - 1
    out = {}
    if nb < 1 or not ons:
        return out
    t = np.array([o[0] for o in ons], float)
    pos = np.interp(t, bt, np.arange(nb + 1)) * 16
    pos[t < bt[0]] = np.nan   # (before the first bar line, or after the last: no grid there)
    pos[t > bt[-1]] = np.nan
    place = [lag + (float(prof[i]) if prof else 0.0) for i in range(16)]   # where each slot sits on the song's grid
    for x, (_, s) in zip(pos, ons):
        if not np.isfinite(x):
            continue
        q = int(round(x - lag))
        q = min((q - 1, q, q + 1), key=lambda c: abs(x - c - place[c % 16]))
        bar, slot = divmod(q, 16)
        far = abs(x - q - place[slot])
        if far > OFF_GRID or not 0 <= bar < nb:
            continue
        if (bar, slot) not in out or (far < out[bar, slot][2] if by == "near" else s > out[bar, slot][1]):
            out[bar, slot] = (float(x - q), float(s), far)
    return {k: (d, s) for k, (d, s, _) in out.items()}


def profile(ons, bars, least=LEAST):
    """A song's groove from its onsets: prof (per slot the median deviation over the bars that hit it, 3 bars at least,
    else 0, measured from the song's own beat: lag taken off), swing (the median of the odd slots' profile), conf (the
    share of slot-bars within NEAR of the profile), bars (bars with any hit), lag (how far the hits on the beats, slots
    0, 4, 8 and 12, sit from the bar lines: their median; the bar lines are Beat This's, on a 20 ms grid, and on the
    first three songs measured they lagged the drums' attacks by 0.1 of a 16th, 13-17 ms). None under `least` bars
    with hits (a short loop: percussion's tag asks for fewer)."""
    hits = _slots(ons, bars)
    nbars = len({b for b, _ in hits})
    if nbars < least or not hits:
        return None
    need = min(3, least)
    beat = [d for (b, s), (d, _) in hits.items() if s % 4 == 0] or [d for (b, s), (d, _) in hits.items() if s % 2 == 0]
    lag = float(np.median(beat)) if beat else 0.0
    prof = None
    for by in ("strength", "near"):   # (the slots read again against the song's own grid: the lag known, then the
        hits = _slots(ons, bars, lag, prof, by)   # profile's places too, each slot's nearest hit its own)
        per = [[d - lag for (b, s), (d, _) in hits.items() if s == i] for i in range(16)]
        prof = [float(np.median(p)) if len(p) >= need else 0.0 for p in per]
    odd = [prof[i] for i in range(1, 16, 2) if len(per[i]) >= need]
    swing = float(np.median(odd)) if odd else 0.0
    conf = float(np.mean([abs(d - lag - prof[s]) <= NEAR for (b, s), (d, _) in hits.items()]))
    return dict(prof=[round(v, 3) + 0.0 for v in prof], swing=round(swing, 3), conf=round(conf, 3), bars=nbars,
                lag=round(lag, 3), v=VERSION)


def swing_pct(g):
    """A groove's swing on the 50-based scale (50 straight, about 66 triplet) percussion.py names its loops by, held to
    45-75 as it always was; None without a groove."""
    if not g:
        return None
    return float(np.clip(50 * (1 + float(g["swing"])), 45, 75))


def make_groove(track, drums=None):
    """A prepared song's onsets and groove, kept in its meta. drums: its drums stem (channels, frames) at the library's
    rate when the caller has it, else read from drums.flac. -> the meta"""
    import soundfile as sf
    meta = _meta_path(track)
    m = json.loads(meta.read_text())
    f = meta.with_name("drums.flac")
    ons, g = [], None
    if "drums" in m["stems"] and (drums is not None or f.is_file()):
        sr = C.SR
        if drums is None:
            y, sr = sf.read(str(f), dtype="float32", always_2d=True)
            drums = y.T
        ons = onsets(drums, sr, m["bars"])
        g = profile(ons, m["bars"])
    m = json.loads(meta.read_text())  # (as it is now: reading the audio took a moment)
    m["onsets"], m["groove"] = ons, g
    with _cache_output(meta) as tmp:
        tmp.write_text(json.dumps(m))
    return m


def groove_up(limit=None, *, standalone=True):
    """Onsets and grooves for the songs prepared before they were kept, and for those an older pass read (a second or
    two a song)."""
    from ..memguard import breathe
    songs = []  # (the prepared songs' metas as they are on disk: prep, which keeps library(), comes after this module)
    for f in sorted(core.DIR.glob("t*/meta.json")) if core.DIR.exists() else ():
        try:
            m = json.loads(f.read_text())
        except (OSError, ValueError):
            continue
        if "groove" not in m or ((m.get("groove") or {}).get("v") or 1) < VERSION:  # (never read, or read by an older pass)
            songs.append((int(m["track"]), m))
    songs = songs[:limit]
    if not songs:
        return 0
    print(f"TASK reading the groove of {len(songs)} prepared songs", flush=True)
    made = 0
    for k, (tid, m) in enumerate(songs, 1):
        breathe()
        start = time.monotonic()
        try:
            g = make_groove(tid)["groove"]
            made += g is not None
            what = f"swing {round(g['swing'] * 100)}%, conf {g['conf']:.2f}, {g['bars']} bars" if g else "no groove"
            print(f"    {m['artist']} - {m['title']}: {what} ({time.monotonic() - start:.1f} s)", flush=True)
        except Exception as e:
            print(f"    {m['artist']} - {m['title']}: {str(e)[:100]}", flush=True)
        if k % 10 == 0 or k == len(songs):
            print(f"groove: {k}/{len(songs)} [{made} with a groove]", flush=True)
    print(f"{'TASK DONE ' if standalone else ''}grooves read for {made} songs", flush=True)
    return made


def song_map(meta, bar0, ns, L, k=1):
    """song_anchors and, for each step, whether its anchor is one of the song's own hits (an onset on that slot in that
    bar): the points the warp's map follows exactly; the steps between ride.
    -> (anchors, hits) or None (no groove)"""
    g = meta.get("groove")
    if not g:
        return None
    bt = np.asarray(meta["bars"], float)
    nb = len(bt) - 1
    prof = g["prof"]
    lag = g.get("lag", 0.0)
    # every hit of the bar is an anchor, whatever its strength and the groove's confidence (hits are measured, not
    # inferred; a hat a tenth of the kick's strength that rides keeps the song's lag, 20 ms late beside a kick on the
    # grid); the confidence only decides whether a slot with no hit of its own follows the profile
    lo, hi = int(np.floor(bar0)) - 1, int(np.ceil(bar0 + ns)) + 1
    near = [o for o in meta.get("onsets") or () if bt[max(0, lo)] - 1 <= o[0] <= bt[min(nb, hi)] + 1]
    steady = g.get("conf", 0) >= STEADY
    own = _slots(near, bt, lag, prof if steady else None)
    grid = lambda pos: float(np.interp(pos, np.arange(nb + 1), bt))
    out, hits = [], []
    for j in range(L):
        pos = bar0 + j * ns / L
        q = int(round((pos - np.floor(pos)) * 16)) + int(np.floor(pos)) * 16
        bar, slot = divmod(q, 16)
        b = min(max(bar, 0), nb - 1)
        six = (bt[b + 1] - bt[b]) / 16
        hit = (bar, slot) in own
        dev = own[bar, slot][0] if hit else (prof[slot] if steady else 0.0) + lag
        out.append(grid(pos) + dev * six)
        hits.append(hit)
    # the loop point is the loop's own start one loop on, not the next bar's downbeat: the plain loop wraps, so what
    # follows its end is its start (the next bar's downbeat, 30 ms off from this one's, put this one's attack 30 ms
    # before the loop's end and cut it off at the start)
    out.append(out[0] + grid(bar0 + ns) - grid(bar0))
    hits.append(hits[0])
    return out, hits


def song_anchors(meta, bar0, ns, L, k=1):
    """Where a part's 16th steps sit in its song, in seconds: for output step j = 0..L (the last one the loop point),
    the song's grid at bar bar0 + j * ns / L (linear between bar lines; k: the song's bars a mixer bar, already in ns)
    plus the deviation of the nearest 16th slot in that bar: the bar's own hit there when one sits there, else the
    profile's and its lag (the lag alone when the groove is unsteady), times that bar's 16th; the last step the loop's
    own start, one loop on. So a part rendered straight has its hits on the mixer's grid, wherever the song's bar lines
    sat. None: no groove."""
    m = song_map(meta, bar0, ns, L, k)
    return m[0] if m else None


STRAIGHT = [0.0] * 16


def clean_groove(v):
    """A groove as a request sends it: 16 numbers (each held within OFF_GRID), else None (none sent, or not one)."""
    if not isinstance(v, (list, tuple)) or len(v) != 16:
        return None
    try:
        return [round(max(-OFF_GRID, min(OFF_GRID, float(x))), 3) for x in v]
    except (TypeError, ValueError):
        return None


def _drumlike(sid, stem):
    return stem in DRUM_ROLES or stem == "low" or "~" in str(sid)


def target(state, lib):
    """The master groove (state["groove"]): "none" (no warp: every part keeps its song's feel; prof None); "straight"
    (every hit on the grid); a slot id (its song's groove; a slot no longer filled, or whose song has none, counts as
    the default); "" the default: the highest track, the first slot in the mixer's order whose song has a groove (a
    slicer's layers, id~i, count), else none. lib: library(). -> {prof, swing, label, from: the slot id or None}"""
    want = str((state or {}).get("groove") or "")
    flat = dict(prof=list(STRAIGHT), swing=0.0, label="straight", **{"from": None})
    none = dict(prof=None, swing=0.0, label="none", **{"from": None})
    if want == "straight":
        return flat
    if want == "none":
        return none
    slots = (state or {}).get("slots") or {}

    def groove_of(p):
        if not p or p.get("track") is None:
            return None
        try:
            return (lib.get(int(p["track"])) or {}).get("groove")
        except (TypeError, ValueError):
            return None

    def stem_of(sid, p):
        return (p or {}).get("stem") or sid

    if want and groove_of(slots.get(want)):
        g = groove_of(slots[want])
        return dict(prof=list(g["prof"]), swing=g["swing"], label=stem_of(want, slots[want]), **{"from": want})
    pick = next(((sid, p) for sid, p in slots.items() if groove_of(p)), None)   # (the highest track with a groove)
    if not pick:
        return none
    sid, p = pick
    g = groove_of(p)
    stem = stem_of(sid, p)
    return dict(prof=list(g["prof"]), swing=g["swing"], label=f"{stem} · {round(g['swing'] * 100)}%", **{"from": sid})
