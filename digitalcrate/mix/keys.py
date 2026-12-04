"""Keys and harmony fit: a part's key shift, its chroma per bar, and how well parts' chords and notes fit."""
import numpy as np

from .. import songkeys
from .core import DRUM_ROLES, NOTES
from .prep import library
from .render import clean_cut, src_bars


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


def target_key(state, skip=None, lib=None):
    """The mixer's key: the one you set, else the key of the first pitched slot playing (other, bass, vocals): its
    song's key, not counting the slot's own semitones (those move that slot against the key, they don't move the key:
    counting them shifted the slot twice and dragged every other slot along). lib: library(), when at hand."""
    k = parse_key(state.get("key"))
    if k:
        return k
    lib = library() if lib is None else lib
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


def _tone_masks(m):
    """(bars, 12) of 0/1: each bar's chord tones (its three strongest notes where no chord is known). Made once."""
    from ..songkeys import parse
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
    from .. import notes as NT
    t = NT.song_tuning(con).get(int(track))
    if cents is None or t is None or t[1] < NT.STEADY:
        return 0
    d = t[0] + own - cents
    return -int(round(d)) if abs(d) >= 8 else 0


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
