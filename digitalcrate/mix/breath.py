"""Breath: slow obscuring effects on the mashup's tracks, moved by one conductor for the whole mix
(docs/plans/breath.md). The page has the same conductor (studio.js, BREATH.conduct); the two agree to rounding, so
the play strip and the Live set breathe alike.

    conduct(cfg, tracks, horizon, clears)   every track's effect curves on a 1 s grid, deterministic from cfg's seed
    params(curves)                          those curves as the effects' settings (wet, dB, Hz, width, balance...)
    hall_ir(sr)                             Submerge's dark hall, the page's BREATH.hallIR sample for sample
    shadow_render(...)                      a part stretched into a wordless wash (cached beside its render)
    automation(cfg, sections, ...)          the export's breakpoints for the "as the strip plays" and arrangement layouts

The effects: sub (Submerge: a long dark hall, its distance shelf and a little level linked to it), wall (a gentle
low-pass with a little low-mid body: behind a wall), vowel (three soft formant peaks drifting between vowels; off
unless asked for), space (width and position wandering) and shadow (the stretched copy under the part).
"""
import functools
import math

import numpy as np

FX = ("sub", "wall", "vowel", "space", "shadow")
# which effects a role gets unless its track says otherwise, and how strongly it competes for the budget. The low
# anchors (bass, drums, a drum rack) only recede a little with everything else (ANCHOR: a few percent of Submerge,
# following the whole mix's breath, outside the budget): they hold the mix while the rest breathes. Vowel is never on
# by default: a resonant peak turns a voice's own vibrato into level wobble, so it is for a track you choose.
ROLE_FX = dict(vocals=("sub", "wall", "space", "shadow"), vox=("sub", "wall", "space"), other=("sub", "space"),
               pad=("sub", "space"), oneshot=("sub", "space"), tops=("sub",), bass=("sub",), drums=("sub",), rack=("sub",))
ROLE_W = dict(vocals=1.0, vox=0.85, other=0.6, pad=0.6, oneshot=0.6, tops=0.4)
ANCHORS = ("bass", "drums", "rack")
ANCHOR = 0.12        # an anchor's depth beside a voice's (a curve at 1: Submerge 7% wet at the default depth)

DT = 1.0             # s: the curves' grid
RATE = 0.02          # the most any curve moves in a second (0..1 of its full depth)
INTRO_DRY, INTRO = 8.0, 60.0          # s: dry at the start, then a slow S-curve in
CLEAR_IN, CLEAR_OUT = 45.0, 60.0      # s: down to dry before a clear point, back in after its dry stretch
BUDGET = 1.25        # how much "deep" all tracks share at any moment (1 = one track fully deep)
DEPTH = 0.8          # the mix's depth macro by default
HORIZON = 3600.0     # s: how far the mixer's curves reach (the strip's: its run)

# what full depth (a curve at 1, depth 1) does
SUB_WET, SUB_SHELF, SUB_LEVEL = 0.6, -9.0, -2.5      # equal-power dry/wet into the hall; the 1 kHz shelf, dB; level, dB
# the wall: a gentle low-pass (12 dB an octave, Q 0.6) whose cutoff falls evenly in octaves from WALL_TOP (above
# hearing: the page parks it at Nyquist) to WALL_HZ at a curve of WALL_AT, about 0.1 octave a second at the fastest,
# never below WALL_FLOOR (no mud). At the default depth a voice's deepest is about 1.5 to 2 kHz: behind a wall, not
# under a blanket. A 1 dB bell at 350 Hz keeps a little body, and 1 dB comes off the level.
WALL_TOP, WALL_HZ, WALL_AT, WALL_FLOOR, WALL_BODY, WALL_LEVEL = 30000.0, 1500.0, 0.6, 1100.0, 1.0, -1.0
WALL_Q = 0.6
BODY_HZ, BODY_Q = 350.0, 0.8
SHELF_HZ = 1000.0
VOWEL_DB, VOWEL_Q = (4.5, 3.5, 2.5), 2.0
VOWELS = ((300, 870, 2240), (570, 840, 2410), (730, 1090, 2440), (530, 1840, 2480), (270, 2290, 3010))   # u o a e i
SPACE_NARROW, SPACE_BAL = 0.5, 0.35
SHADOW_GAIN = 0.5

M32 = 0xFFFFFFFF


def _fnv(s):
    h = 0x811C9DC5
    for c in s:
        h = ((h ^ ord(c)) * 0x01000193) & M32
    return h


def _rng(*keys):
    """mulberry32 seeded from an FNV-1a hash of the keys: the page's BREATH.rng, number for number."""
    a = [_fnv("|".join(str(k) for k in keys))]

    def nxt():
        a[0] = (a[0] + 0x6D2B79F5) & M32
        x = a[0]
        t = ((x ^ (x >> 15)) * (1 | x)) & M32
        t = ((t + (((t ^ (t >> 7)) * (61 | t)) & M32)) & M32) ^ t
        return ((t ^ (t >> 14)) & M32) / 4294967296
    return nxt


def _osc(r, t, lo, hi, offset=0.0):
    """Three slow sines (periods lo..hi s, the slowest loudest), -1..1. offset: a phase added to the slowest."""
    P = sorted((lo + (hi - lo) * r() for _ in range(3)), reverse=True)
    ph = [2 * math.pi * r() for _ in range(3)]
    ph[0] += offset
    amp = (1.0, 0.6, 0.4)
    return sum(a * np.sin(2 * np.pi * t / p + f) for a, p, f in zip(amp, P, ph)) / sum(amp)


def _smooth(x):
    x = np.clip(x, 0.0, 1.0)
    return x * x * (3 - 2 * x)


def _slew(x, step):
    y = np.empty_like(x)
    v = 0.0
    for i, xi in enumerate(x):
        v = min(v + step, max(v - step, float(xi)))
        y[i] = v
    return y


def track_fx(role, own=None):
    """The effects a track may use: its own choice, else its role's."""
    fx = own if isinstance(own, (list, tuple)) else ROLE_FX.get(role, ())
    return [f for f in FX if f in fx]


def config(cfg):
    """The mix's breath settings, completed: {on, depth, seed, clear (letters or None: the last snapshot), tracks}."""
    c = cfg if isinstance(cfg, dict) else {}
    try:
        depth = max(0.0, min(1.0, float(c.get("depth", DEPTH))))
    except (TypeError, ValueError):
        depth = DEPTH
    try:
        seed = int(c.get("seed") or 1)
    except (TypeError, ValueError):
        seed = 1
    clear = c.get("clear")
    return dict(on=c.get("on") is True, depth=depth, seed=seed,
                clear=[x for x in clear if isinstance(x, str)] if isinstance(clear, list) else None,
                tracks=c.get("tracks") if isinstance(c.get("tracks"), dict) else {})


def envelope(t, clears=()):
    """Dry at the start, then in; down to dry before each clear point (seconds), dry for its stretch, back in."""
    e = _smooth((t - INTRO_DRY) / INTRO)
    for c, dry in clears:
        e = e * np.where(t < c, 1 - _smooth((t - (c - CLEAR_IN)) / CLEAR_IN),
                         np.where(t < c + dry, 0.0, _smooth((t - c - dry) / CLEAR_OUT)))
    return e


def conduct(cfg, tracks, horizon=HORIZON, clears=()):
    """Every track's curves on the 1 s grid from 0 to horizon.
    cfg: config(); tracks: [(slot id, role)]; clears: [(second, dry seconds)].
    -> (t, {slot: {effect: curve 0..1, "vowel_pos": 0..4, "y1", "y2": -1..1}}); a slot with no effects is left out."""
    c = config(cfg)
    n = int(math.ceil(max(1.0, float(horizon)) / DT)) + 1
    t = np.arange(n) * DT
    env = envelope(t, clears)
    seed = c["seed"]
    rows = []
    for sid, role in tracks:
        own = c["tracks"].get(sid) or {}
        fx = track_fx(role, own.get("fx"))
        if not fx:
            continue
        if role in ANCHORS:
            rows.append((sid, role, fx, own, None))
            continue
        x = _osc(_rng(seed, sid, "desire"), t, 90, 280)
        rows.append((sid, role, fx, own, _smooth((x + 0.3) / 0.9) * ROLE_W.get(role, 0.5)))
    if not rows:
        return t, {}
    total = sum(r[4] for r in rows if r[4] is not None)
    scale = BUDGET / np.maximum(BUDGET, total)
    whole = np.minimum(1.0, total * scale / BUDGET)       # how deep the mix as a whole is breathing: the anchors follow it
    out = {}
    for sid, role, fx, own, a in rows:
        try:
            td = max(0.0, min(1.0, float(own.get("depth", 1.0))))
        except (TypeError, ValueError):
            td = 1.0
        cur = {}
        if a is None:   # an anchor: a little, as the whole mix breathes
            level = env * whole * ANCHOR
            for f in fx:
                cur[f] = _slew(level, RATE * DT) * c["depth"] * td
        else:
            level = env * a * scale
            for j, f in enumerate(fx):
                s = 0.15 + 0.85 * _smooth((_osc(_rng(seed, sid, f), t, 90, 240, 2 * math.pi * j / len(fx)) + 1) / 2)
                cur[f] = _slew(level * s, RATE * DT) * c["depth"] * td
        cur["vowel_pos"] = 2 + 2 * _osc(_rng(seed, sid, "vowel_pos"), t, 200, 400)
        cur["y1"] = _osc(_rng(seed, sid, "y1"), t, 70, 200)
        cur["y2"] = _osc(_rng(seed, sid, "y2"), t, 70, 200)
        out[sid] = cur
    return t, out


def vowel(pos):
    """Formant frequencies (Hz) at a vowel position 0..4 (u o a e i), interpolated in log frequency."""
    pos = np.clip(np.asarray(pos, float), 0, 4)
    i = np.minimum(np.floor(pos).astype(int), 3)
    f = pos - i
    V = np.log(np.array(VOWELS, float))
    return np.exp(V[i] * (1 - f)[..., None] + V[i + 1] * f[..., None])


def params(cur):
    """A track's curves (conduct) as its effects' settings, each an array on the same grid:
    sub_wet (equal-power dry/wet), shelf_db, level_db, lp_hz, body_db, f (n, 3) Hz, g (n, 3) dB, width, balance,
    shadow (gain)."""
    z = np.zeros_like(cur["y1"])
    q = {f: cur.get(f, z) for f in FX}
    return dict(sub_wet=SUB_WET * q["sub"], shelf_db=SUB_SHELF * q["sub"],
                level_db=SUB_LEVEL * q["sub"] + WALL_LEVEL * q["wall"],
                lp_hz=np.maximum(WALL_FLOOR, WALL_TOP * (WALL_HZ / WALL_TOP) ** (q["wall"] / WALL_AT)), body_db=WALL_BODY * q["wall"],
                f=vowel(cur["vowel_pos"]), g=np.stack([d * q["vowel"] for d in VOWEL_DB], -1),
                width=1 - SPACE_NARROW * q["space"] * (0.6 + 0.4 * cur["y1"]), balance=SPACE_BAL * q["space"] * cur["y2"],
                shadow=SHADOW_GAIN * q["shadow"])


# ---------------------------------------------------------------- Submerge's hall

HALL = dict(pre=0.030, length=6.5, onset=0.09, bands=((250, 6.0), (1000, 5.0), (3000, 3.2), (None, 1.6)), lp=5500, hp=90)


@functools.lru_cache(maxsize=4)
def _hall(sr):
    return hall_ir_(sr)


def hall_ir(sr):
    """hall_ir_, made once per rate. -> (2, n) float64 (a copy)"""
    return _hall(int(sr)).copy()


def hall_ir_(sr):
    """The dark hall: noise in four bands, each with its own decay, a soft 90 ms onset (no first reflection: it
    smears consonants instead of echoing them), 30 ms pre-delay, low-passed at 5.5 kHz and high-passed at 90 Hz
    (twice each, one pole), left and right different noise, the last 0.5 s faded, at unit energy per side.
    The page's BREATH.hallIR, the same arithmetic. -> (2, n) float64"""
    sr = int(sr)
    pre, n = int(HALL["pre"] * sr), int(math.ceil((HALL["pre"] + HALL["length"]) * sr))
    k = {f: math.exp(-2 * math.pi * f / sr) for f, _ in HALL["bands"] if f}
    klp, khp = math.exp(-2 * math.pi * HALL["lp"] / sr), math.exp(-2 * math.pi * HALL["hp"] / sr)
    out = np.zeros((2, n))
    m = n - pre
    tt = np.arange(m) / sr
    from scipy.signal import lfilter
    for ch in range(2):
        seed = (7654321 + 99991 * ch) & M32
        # the LCG of the page (the same numbers): 4 uniforms summed per sample
        u = np.empty(4 * m)
        s = seed
        for i in range(4 * m):
            s = (s * 1664525 + 1013904223) & M32
            u[i] = s / 4294967296
        x = (u.reshape(m, 4).sum(1) - 2) * 1.2
        lp = {f: lfilter([1 - kk], [1, -kk], x) for f, kk in k.items()}
        decay = lambda rt: 10 ** (-3 * tt / rt)
        (f1, r1), (f2, r2), (f3, r3), (_, r4) = HALL["bands"]
        y = lp[f1] * decay(r1) + (lp[f2] - lp[f1]) * decay(r2) + (lp[f3] - lp[f2]) * decay(r3) + (x - lp[f3]) * decay(r4)
        y *= 1 - np.exp(-tt / HALL["onset"])
        for _ in range(2):
            y = lfilter([1 - klp], [1, -klp], y)
        for _ in range(2):
            y = y - lfilter([1 - khp], [1, -khp], y)
        f = int(0.5 * sr)
        y[-f:] *= np.cos(np.linspace(0, np.pi / 2, f))
        out[ch, pre:] = y
    return out / np.sqrt((out ** 2).sum(1).mean())


# ---------------------------------------------------------------- the stretched shadow

SHADOW_LEN = 90.0               # s: about how long the wash is before it comes round
SHADOW_MIN, SHADOW_MAX = 8, 50  # times the part's length
SHADOW_V = 1                    # (in the cached file's name: a change to the recipe is a new file)


def shadow_factor(dur):
    return int(max(SHADOW_MIN, min(SHADOW_MAX, round(SHADOW_LEN / max(dur, 1e-3)))))


def shadow(y, sr, factor=None, seed=1):
    """A loop stretched `factor` times into a smooth wordless wash that loops seamlessly (paulstretch, circular):
    0.74 s Hann windows (2^15 at 44.1 kHz) at 4x overlap, each frame's magnitudes kept and its phases random (the same
    for both sides, so the image holds), the input read round the loop and the output written round its own, so the
    end meets the start. Magnitudes are averaged with the neighboring frames' (no frame stands out), then the wash is
    low-passed at 6 kHz and high-passed at 100 Hz and matched to the part's loudness (RMS).
    y: (channels, n). -> (2, n * factor) float32"""
    from scipy.signal import butter, sosfiltfilt
    y = np.atleast_2d(np.asarray(y, np.float64))
    if y.shape[0] == 1:
        y = np.vstack([y, y])
    y = y[:2]
    n = y.shape[1]
    factor = factor or shadow_factor(n / sr)
    win = 1 << int(round(math.log2(0.74 * sr)))
    while win > n and win > 1024:
        win //= 2
    hop = win // 4
    N = n * factor
    frames = int(math.ceil(N / hop))
    w = 0.5 - 0.5 * np.cos(2 * np.pi * np.arange(win) / win)
    rng = np.random.default_rng(seed)
    out = np.zeros((2, N + win))
    idx = np.arange(win)
    mags = []
    for f in range(frames):   # (magnitudes first, to smooth them across frames)
        pos = int(round(f * hop / factor)) - win // 2
        seg = y[:, (pos + idx) % n] * w
        mags.append(np.abs(np.fft.rfft(seg, axis=1)))
    mags = np.array(mags)
    sm = (np.roll(mags, 1, 0) + 2 * mags + np.roll(mags, -1, 0)) / 4
    for f in range(frames):
        ph = np.exp(2j * np.pi * rng.random(win // 2 + 1))
        ph[0] = 1
        fr = np.fft.irfft(sm[f] * ph[None], n=win, axis=1) * w
        at = f * hop
        out[:, at:at + win] += fr
    o = out[:, :N].copy()
    o[:, :win] += out[:, N:N + win][:, :min(win, N)]   # (round the loop: the tail lands on the start)
    o /= 1.5                                           # (Hann squared at 4x overlap sums to 1.5)
    sos_l = butter(2, min(6000, 0.45 * sr), "lowpass", fs=sr, output="sos")
    sos_h = butter(2, 100, "highpass", fs=sr, output="sos")
    o = sosfiltfilt(sos_h, sosfiltfilt(sos_l, np.concatenate([o, o, o], 1), axis=1), axis=1)[:, N:2 * N]   # (filtered round the loop)
    r_in, r_out = np.sqrt((y ** 2).mean()), np.sqrt((o ** 2).mean())
    if r_out > 1e-9:
        o *= r_in / r_out
    peak = np.abs(o).max()
    if peak > 0.98:
        o *= 0.98 / peak
    return o.astype(np.float32)


def shadow_render(track, stem, bar0, n, bpm, semis=0.0, k=1, **kw):
    """The shadow of a part: its render (render(), the same arguments) stretched by shadow(), cached beside it.
    -> path"""
    import soundfile as sf
    from .core import _cache_output
    from .render import render
    from .. import config as C
    f = render(track, stem, bar0, n, bpm, semis, k, **kw)
    out = f.with_name(f"{f.stem}-sh{SHADOW_V}.wav")
    if not out.exists():
        y, sr = sf.read(str(f), dtype="float64", always_2d=True)
        o = shadow(y.T, sr)
        with _cache_output(out) as tmp:
            sf.write(str(tmp), o.T, sr, subtype="PCM_16")
    return out


# ---------------------------------------------------------------- the export

def run_tracks(sections):
    """Every slot that plays in any section, in order of first appearance, with its role: [(slot, role)]."""
    seen = {}
    for sec in sections:
        for sid in sec.get("order") or list(sec.get("slots") or {}):
            p = (sec.get("slots") or {}).get(sid)
            if sid not in seen and p:
                seen[sid] = (sec.get("roles") or {}).get(sid) or p.get("stem") or sid
    return list(seen.items())


def clear_points(cfg, starts, dry, bpm, labels):
    """The clear points of a run: [(second, dry seconds)]. starts: each section's start (beats); dry: beats each stays
    dry; labels: each section's letter. cfg's clear None: the last section (when there are two or more)."""
    c = config(cfg)
    want = c["clear"] if c["clear"] is not None else ([labels[-1]] if len(labels) > 1 else [])
    return [(starts[i] * 60 / bpm, dry * 60 / bpm) for i, lab in enumerate(labels) if lab in want and i > 0]


def automation(cfg, sections, starts, end, dry, bpm, labels, step=2.0):
    """The run's breath as breakpoints per slot (the export's strip and arrangement layouts).
    starts: each section's start in beats, end: the run's end (beats), dry: beats a clear point stays dry.
    -> {slot: {"fx": [effects], name: [(beat, value)], ...}} with names sub_wet, shelf_db, level_db, lp_hz, body_db,
    f1..f3, g1..g3, width, balance, shadow; every `step` seconds and at the end, flat stretches thinned."""
    c = config(cfg)
    if not c["on"]:
        return {}
    tracks = run_tracks(sections)
    horizon = end * 60 / bpm
    t, cur = conduct(c, tracks, horizon + DT, clear_points(c, starts, dry, bpm, labels))
    out = {}
    for sid, role in tracks:
        if sid not in cur:
            continue
        P = params(cur[sid])
        fx = track_fx(role, (c["tracks"].get(sid) or {}).get("fx"))
        at = np.unique(np.concatenate([np.arange(0, horizon, step), [horizon]]))
        sample = lambda arr: np.interp(at, t, arr)
        lanes = dict(sub_wet=P["sub_wet"], shelf_db=P["shelf_db"], level_db=P["level_db"], lp_hz=P["lp_hz"],
                     body_db=P["body_db"], width=P["width"], balance=P["balance"], shadow=P["shadow"])
        for j in range(3):
            lanes[f"f{j + 1}"], lanes[f"g{j + 1}"] = P["f"][:, j], P["g"][:, j]
        row = {"fx": fx}
        for name, arr in lanes.items():
            v = sample(arr)
            ev = [(float(a * bpm / 60), float(b)) for a, b in zip(at, v)]
            row[name] = _thin_ev(ev)
        out[sid] = row
    return out


def _thin_ev(ev, tol=1e-6):
    out = []
    for k, e in enumerate(ev):
        if 0 < k < len(ev) - 1 and abs(ev[k - 1][1] - e[1]) < tol and abs(ev[k + 1][1] - e[1]) < tol:
            continue
        out.append(e)
    return out
