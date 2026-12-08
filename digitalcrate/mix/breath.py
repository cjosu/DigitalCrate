"""Breath, shown on the page as Spatial FX (docs/plans/spatial-fx.md; "breath" stays the name in the code and in
saved mixes): slow obscuring effects on the mashup's tracks. Each track has its own knobs, set by
hand like its reverb or delay: Hall (under a long dark hall), Distance (darker and a little quieter), Wall (a gentle
low-pass: behind a wall), Width (narrower), Vowel (soft formant peaks) and Shadow (a stretched copy under the part).
Breathing, for the whole mix, is optional: one conductor moves every track's knobs slowly between dry and where you
set them. The page has the same maths (studio.js, BREATH); the two agree to rounding, so the mixer, the play strip
and the Live set sound alike.

    config(cfg)                             the mix's breath settings, completed (an older mix's kept as it was saved)
    track(cfg, slot, role)                  a track's knobs (an older mix's mapped to knobs, unchanged in sound)
    budget(n)                               how much depth n breathing tracks share (grows, sublinearly, past 7)
    pace(cfg, knobs, bpm)                   how fast a track's curves move: free (a rate) or synced to bars
    conduct(cfg, tracks, horizon, clears, bpm)  every breathing track's curves on a 1 s grid, deterministic from the seed
    params(knobs, curves, depth)            the knobs, held or moved by the curves, as the effects' settings
    hall_ir(sr)                             Hall's dark hall, the page's BREATH.hallIR sample for sample
    shadow_render(...)                      a part stretched into a wordless wash (cached beside its render)
    automation(cfg, sections, ...)          the export's device settings and breakpoints over the run

The curves are named for the effects they move: sub (Hall and Distance, together: going far away), wall, vowel,
space (Width, and a slow wander of the balance while it breathes) and shadow.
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
ANCHORS = ("bass", "drums", "rack", "skip")
ANCHOR = 0.12        # an anchor's depth beside a voice's (a curve at 1: Submerge 7% wet at the default depth)

DT = 1.0             # s: the curves' grid
RATE = 0.02          # the most any curve moves in a second (0..1 of its full depth)
INTRO_DRY, INTRO = 8.0, 60.0          # s: dry at the start, then a slow S-curve in
CLEAR_IN, CLEAR_OUT = 45.0, 60.0      # s: down to dry before a clear point, back in after its dry stretch
# how much "deep" the breathing tracks share at any moment (1 = one track fully deep): BUDGET among up to BUDGET_N of
# them (the voices and parts, not the anchors), then growing slower than their number (to the power BUDGET_P), never
# past BUDGET_MAX. A fixed share starved a big mix: 32 tracks breathing moved each a tenth of its knobs, unheard. Grown
# sublinearly each still moves about a third to a half of its knobs, while the share of the mix that is deep at once
# falls as tracks are added (about a sixth of seven tracks, an eighth of 32): not everything goes deep, never mud.
BUDGET, BUDGET_N, BUDGET_P, BUDGET_MAX = 1.25, 7, 0.8, 5.0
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

# a track's knobs (docs/plans/spatial-fx.md): their neutral value (what a track has until you set it: the sound as it
# is), their range, and the curve that moves each while the mix breathes. hall: the share of the sound under the hall
# (equal power); dist: 1 = the 1 kHz shelf at SUB_SHELF and the level SUB_LEVEL; wall: 1 = the wall's curve at 1 (the
# cutoff reaches WALL_FLOOR from about 0.66 on; past that only a touch more body and less level); width: 1 = as it is,
# 0 = mono; vowel: 1 = the bells at VOWEL_DB; shadow: 1 = the shadow at SHADOW_GAIN.
KNOBS = ("hall", "dist", "wall", "width", "vowel", "shadow")
NEUTRAL = dict(hall=0.0, dist=0.0, wall=0.0, width=1.0, vowel=0.0, shadow=0.0)
CURVE = dict(hall="sub", dist="sub", wall="wall", width="space", vowel="vowel", shadow="shadow")
SWING = 1.0          # breathing's depth by default: from the knobs down to dry and back

# the modulation's own controls (docs/plans/spatial-fx.md, "Controlling the modulation"). Every default is the
# conductor as it always was, so a mix saved before them sounds the same; each is clamped so the movement stays slow.
# The mix's rate: the most a curve moves in a second (RATE by default), times a track's speed, never past
# RATE_MIN..RATE_MAX (8% a second at the most: a full swing in 12 s, still a glide). The whole movement (its slow
# sines and its slew) runs at rate / RATE times the default pace; the envelope (the intro, the clear points) does not.
RATE_MIN, RATE_MAX = 0.0025, 0.08
SPEED_MIN, SPEED_MAX = 0.25, 4.0     # a track's speed: times the mix's rate (or a synced cycle divided by it)
PRIO_MIN, PRIO_MAX = 0.25, 4.0       # a track's priority: times its kind's weight (ROLE_W) for the budget
DENSITY_MIN, DENSITY_MAX = 0.5, 3.0  # the mix's density: times the budget (how many tracks go deep at once)
# synced: the slow sines are a cycle of whole bars and its halves and quarters, each starting on a bar line (the
# vowel's drift and the stereo wander at twice the cycle), so the movement repeats with the bars. A cycle shorter than
# SYNC_MIN seconds is doubled until it is not (still whole bars); its slew is as a free mix's whose slowest swell
# (about SYNC_REF s at the default rate) lasts the cycle, within the same RATE_MIN..RATE_MAX.
SYNC_BARS = (8, 16, 32, 64, 128)     # the cycles offered on the page
SYNC_MAX_BARS, SYNC_MIN, SYNC_REF = 512, 30.0, 240.0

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


def _osc(r, t, lo, hi, offset=0.0, pc=(1.0, None, None), mult=1.0):
    """Three slow sines (periods lo..hi s, the slowest loudest), -1..1. offset: a phase added to the slowest.
    pc: pace() (free: the periods divided by its speed; synced: the cycle times mult, its half and its quarter, each
    starting on a bar line; the same draws either way)."""
    P = sorted((lo + (hi - lo) * r() for _ in range(3)), reverse=True)
    u = [r() for _ in range(3)]
    s, cyc, bar = pc
    amp = (1.0, 0.6, 0.4)
    if cyc:
        P = [cyc * mult, cyc * mult / 2, cyc * mult / 4]
        ph = [-2 * math.pi * math.floor(x * (p / bar)) * bar / p for x, p in zip(u, P)]
        ph[0] += offset
        return sum(a * np.sin(2 * np.pi * t / p + f) for a, p, f in zip(amp, P, ph)) / sum(amp)
    ph = [2 * math.pi * x for x in u]
    ph[0] += offset
    return sum(a * np.sin(2 * np.pi * (t * s) / p + f) for a, p, f in zip(amp, P, ph)) / sum(amp)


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
    """An older mix's effects for a track (no knobs then): its own choice, else its role's."""
    fx = own if isinstance(own, (list, tuple)) else ROLE_FX.get(role, ())
    return [f for f in FX if f in fx]


def _num(v, default, lo, hi):
    """v as a number in lo..hi; default when it is not a finite number."""
    try:
        v = float(v)
    except (TypeError, ValueError):
        return default
    return max(lo, min(hi, v)) if math.isfinite(v) else default


def config(cfg):
    """The mix's breath settings, completed: {v, on, depth, seed, clear (letters or None: the last snapshot), tracks}.
    v 2 (knobs): tracks {slot: {hall, dist, wall, width, vowel, shadow, breathe}}; on: the mix breathes (the conductor
    moves every track's knobs); depth: how far below the knobs it breathes (1: down to dry; SWING by default).
    The modulation's controls, each its default when absent: rate (the most a curve moves a second, RATE), sync
    (None: free; a cycle in bars), density (times the budget, 1); per track amount (0..1, 1), speed and prio
    (times, 1) and hold (the knobs that stay where they are set while the rest move, []).
    v 1 (a mix saved before the knobs: no "v"): on switched every track's effects on by its kind, the conductor
    moving them; depth (DEPTH by default) and tracks {slot: {fx, depth}} scaled them. track() maps it to knobs."""
    c = cfg if isinstance(cfg, dict) else {}
    v = 2 if not c or c.get("v") == 2 else 1
    try:
        seed = int(c.get("seed") or 1)
    except (TypeError, ValueError):
        seed = 1
    clear = c.get("clear")
    sync = _num(c.get("sync"), 0.0, 0.0, SYNC_MAX_BARS) if not isinstance(c.get("sync"), bool) else 0.0
    return dict(v=v, on=c.get("on") is True, depth=_num(c.get("depth"), SWING if v == 2 else DEPTH, 0.0, 1.0), seed=seed,
                clear=[x for x in clear if isinstance(x, str)] if isinstance(clear, list) else None,
                tracks=c.get("tracks") if isinstance(c.get("tracks"), dict) else {},
                rate=_num(c.get("rate"), RATE, RATE_MIN, RATE_MAX), sync=int(math.floor(sync + 0.5)) if sync >= 1 else None,
                density=_num(c.get("density"), 1.0, DENSITY_MIN, DENSITY_MAX))


def swing(cfg):
    """How far below the knobs the mix breathes: 0..1 (an older mix's depth is in its knobs: 1)."""
    c = config(cfg)
    return c["depth"] if c["v"] == 2 else 1.0


def track(cfg, sid, role):
    """A track's knobs: {hall, dist, wall, width, vowel, shadow, breathe, amount, speed, prio, hold}, neutral (or
    their defaults) unless set, each clamped to its range.
    An older mix (v 1) with breath on maps to the knobs at the depth its effects reached (the mix's depth times the
    track's, an anchor's times ANCHOR), breathing; its effects' list stays with them ("fx": the conductor shares the
    budget out as it did). Off, it had no effects: neutral."""
    c = config(cfg)
    own = c["tracks"].get(sid)
    own = own if isinstance(own, dict) else {}
    if c["v"] == 2:
        k = {n: _num(own.get(n), NEUTRAL[n], 0.0, 1.0) for n in KNOBS}
        k["breathe"] = own.get("breathe") is not False
        hold = own.get("hold")
        k.update(amount=_num(own.get("amount"), 1.0, 0.0, 1.0), speed=_num(own.get("speed"), 1.0, SPEED_MIN, SPEED_MAX),
                 prio=_num(own.get("prio"), 1.0, PRIO_MIN, PRIO_MAX),
                 hold=[n for n in KNOBS if n in hold] if isinstance(hold, list) else [])
        return k
    k = dict(NEUTRAL, breathe=True, amount=1.0, speed=1.0, prio=1.0, hold=[])
    if not c["on"]:
        return k
    fx = track_fx(role, own.get("fx"))
    q = c["depth"] * _num(own.get("depth"), 1.0, 0.0, 1.0) * (ANCHOR if role in ANCHORS else 1.0)
    if "sub" in fx:
        k["hall"], k["dist"] = SUB_WET * q, q
    if "wall" in fx:
        k["wall"] = q
    if "space" in fx:
        k["width"] = 1 - SPACE_NARROW * q
    if "vowel" in fx:
        k["vowel"] = q
    if "shadow" in fx:
        k["shadow"] = q
    k["fx"] = fx
    return k


def moving(k):
    """The curves a track's knobs ride, in FX order: those of the knobs set away from neutral."""
    if "fx" in k:
        return list(k["fx"])
    on = {CURVE[n] for n in KNOBS if abs(k[n] - NEUTRAL[n]) > 1e-9}
    return [f for f in FX if f in on]


def riding(k):
    """The curves a track's knobs ride while the mix breathes: moving()'s, less those whose every set knob is held."""
    if "fx" in k:
        return list(k["fx"])
    hold = k.get("hold") or ()
    on = {CURVE[n] for n in KNOBS if abs(k[n] - NEUTRAL[n]) > 1e-9 and n not in hold}
    return [f for f in FX if f in on]


def pace(cfg, k, bpm=None):
    """How fast a track's curves move: (speed, cycle). Free (cycle None): speed is the mix's rate times the track's
    speed, within RATE_MIN..RATE_MAX, over RATE (1: as it always was). Synced (the mix's sync bars, and a tempo): the
    cycle in seconds is the mix's bars divided by the track's speed, rounded to whole bars, doubled until it is at
    least SYNC_MIN; speed (for the slew) SYNC_REF / cycle, within the same limits. -> (speed, cycle s, bar s)"""
    c = config(cfg)
    sp = k.get("speed", 1.0)
    if c["sync"] and bpm and bpm > 0:
        bar = 240.0 / bpm
        cyc = max(1, math.floor(c["sync"] / sp + 0.5)) * bar
        while cyc < SYNC_MIN:
            cyc *= 2
        return max(RATE_MIN, min(RATE_MAX, RATE * SYNC_REF / cyc)) / RATE, cyc, bar
    return max(RATE_MIN, min(RATE_MAX, c["rate"] * sp)) / RATE, None, None


def budget(n, density=1.0):
    """How much "deep" n budgeted breathing tracks share: BUDGET up to BUDGET_N of them (as it always was), then
    BUDGET * (n / BUDGET_N) ** BUDGET_P, at most BUDGET_MAX; times the mix's density."""
    return min(BUDGET_MAX, BUDGET * max(1.0, n / BUDGET_N) ** BUDGET_P) * density


def envelope(t, clears=()):
    """Dry at the start, then in; down to dry before each clear point (seconds), dry for its stretch, back in."""
    e = _smooth((t - INTRO_DRY) / INTRO)
    for c, dry in clears:
        e = e * np.where(t < c, 1 - _smooth((t - (c - CLEAR_IN)) / CLEAR_IN),
                         np.where(t < c + dry, 0.0, _smooth((t - c - dry) / CLEAR_OUT)))
    return e


def conduct(cfg, tracks, horizon=HORIZON, clears=(), bpm=None):
    """Every breathing track's curves on the 1 s grid from 0 to horizon: how far its knobs ride now, 0 (dry) .. 1.
    cfg: config(); tracks: [(slot id, role)]; clears: [(second, dry seconds)]. A track breathes when the mix does,
    its own breathe is on and a knob is set. An anchor (ANCHORS) has no desire of its own: it follows how deep the
    whole mix is breathing, outside the budget. The budget (budget()) grows, slower than they do, with the number of
    tracks that share it, times the mix's density. A track's priority scales its kind's weight, its speed and the
    mix's rate (or sync: bpm needed, else free) its pace (pace()), its hold leaves those curves out (riding()).
    -> (t, {slot: {curve: 0..1, "vowel_pos": 0..4, "y1", "y2": -1..1}}); a slot that doesn't breathe is left out."""
    c = config(cfg)
    n = int(math.ceil(max(1.0, float(horizon)) / DT)) + 1
    t = np.arange(n) * DT
    if not c["on"]:
        return t, {}
    env = envelope(t, clears)
    seed = c["seed"]
    rows = []
    for sid, role in tracks:
        k = track(c, sid, role)
        fx = riding(k) if k["breathe"] else []
        if not fx:
            continue
        pc = pace(c, k, bpm)
        if role in ANCHORS:
            rows.append((sid, fx, None, pc))
            continue
        x = _osc(_rng(seed, sid, "desire"), t, 90, 280, 0.0, pc)
        rows.append((sid, fx, _smooth((x + 0.3) / 0.9) * (ROLE_W.get(role, 0.5) * k["prio"]), pc))
    if not rows:
        return t, {}
    budgeted = [r[2] for r in rows if r[2] is not None]
    base = budget(len(budgeted))
    total, share = sum(budgeted), base * c["density"]
    scale = share / np.maximum(share, total)
    whole = np.minimum(1.0, total * scale / base)        # how deep the mix as a whole is breathing: the anchors follow it
    out = {}
    for sid, fx, a, pc in rows:
        cur = {}
        if a is None:   # an anchor: as the whole mix breathes (slewed as an older mix's ANCHOR share was; slower, never faster)
            b = _slew(env * whole, RATE * min(1.0, pc[0]) * DT / ANCHOR)
            for f in fx:
                cur[f] = b
        else:
            level = env * a * scale
            for j, f in enumerate(fx):
                s = 0.15 + 0.85 * _smooth((_osc(_rng(seed, sid, f), t, 90, 240, 2 * math.pi * j / len(fx), pc) + 1) / 2)
                cur[f] = _slew(np.minimum(1.0, level * s), RATE * pc[0] * DT)
        cur["vowel_pos"] = 2 + 2 * _osc(_rng(seed, sid, "vowel_pos"), t, 200, 400, 0.0, pc, 2.0)
        cur["y1"] = _osc(_rng(seed, sid, "y1"), t, 70, 200, 0.0, pc, 2.0)
        cur["y2"] = _osc(_rng(seed, sid, "y2"), t, 70, 200, 0.0, pc, 2.0)
        out[sid] = cur
    return t, out


def vowel(pos):
    """Formant frequencies (Hz) at a vowel position 0..4 (u o a e i), interpolated in log frequency."""
    pos = np.clip(np.asarray(pos, float), 0, 4)
    i = np.minimum(np.floor(pos).astype(int), 3)
    f = pos - i
    V = np.log(np.array(VOWELS, float))
    return np.exp(V[i] * (1 - f)[..., None] + V[i + 1] * f[..., None])


def params(k, cur=None, depth=SWING):
    """A track's effects' settings from its knobs k (track()): held there (cur None: the vowel at "a", no wander), or
    moved by its curves (conduct(), arrays on its grid) between the knobs and (1 - depth x its amount) of them; a held
    knob (k's hold) stays at the knob (Vowel held: at "a"; Width held: no wander).
    -> sub_wet (Hall's equal-power dry/wet), shelf_db, level_db, lp_hz, body_db, f (3,) Hz, g (3,) dB, width,
    balance, shadow (gain): floats held, arrays (f, g: (n, 3)) moving."""
    hold = k.get("hold") or ()
    if cur is None:
        m, pos, y1, y2 = {f: 1.0 for f in FX}, 2.0, 1.0, 0.0
    else:
        d = depth * k.get("amount", 1.0)   # (the track's amount: how much of the mix's swing it takes)
        m = {f: 1 - d * (1 - cur[f]) if f in cur else 1.0 for f in FX}
        pos, y1, y2 = cur["vowel_pos"], cur["y1"], cur["y2"]
        if "vowel" in hold:
            pos = 2.0
        if "width" in hold:
            y1, y2 = 1.0, 0.0
    mk = {n: 1.0 if n in hold else m[CURVE[n]] for n in KNOBS}   # (a held knob: where it is set)
    dist, wq, vq = k["dist"] * mk["dist"], k["wall"] * mk["wall"], k["vowel"] * mk["vowel"]
    nq = (1 - k["width"]) / SPACE_NARROW * mk["width"]   # (how narrow, as an older mix's space curve: 1 = half width)
    return dict(sub_wet=k["hall"] * mk["hall"], shelf_db=SUB_SHELF * dist, level_db=SUB_LEVEL * dist + WALL_LEVEL * wq,
                lp_hz=np.maximum(WALL_FLOOR, WALL_TOP * (WALL_HZ / WALL_TOP) ** (wq / WALL_AT)), body_db=WALL_BODY * wq,
                f=vowel(pos), g=np.stack([np.asarray(d * vq, float) for d in VOWEL_DB], -1),
                width=np.maximum(0.0, 1 - SPACE_NARROW * nq * (0.6 + 0.4 * y1)), balance=SPACE_BAL * nq * y2,
                shadow=SHADOW_GAIN * k["shadow"] * mk["shadow"])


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


def automation(cfg, sections, starts, end, dry, bpm, labels, step=2.0, breathe=True):
    """Every track's breath over the run (the export): its devices' settings, and while the mix breathes their
    breakpoints. starts: each section's start in beats, end: the run's end (beats), dry: beats a clear point stays dry;
    breathe False: held at the knobs (no timeline: the session layout).
    -> {slot: {"fx": [curves its knobs ride], name: [(beat, value)], ...}} for every slot with a knob set, with names
    sub_wet, shelf_db, level_db, lp_hz, body_db, f1..f3, g1..g3, width, balance, shadow; every `step` seconds and at
    the end, flat stretches thinned (a held lane: its first and last point)."""
    c = config(cfg)
    tracks = run_tracks(sections)
    rows = [(sid, track(c, sid, role)) for sid, role in tracks]
    rows = [(sid, k) for sid, k in rows if moving(k)]
    if not rows:
        return {}
    horizon = end * 60 / bpm
    t, cur = conduct(c, tracks, horizon + DT, clear_points(c, starts, dry, bpm, labels), bpm) if breathe else (None, {})
    at = np.unique(np.concatenate([np.arange(0, horizon, step), [horizon]]))
    out = {}
    for sid, k in rows:
        P = params(k, cur.get(sid), swing(c))
        sample = (lambda a: np.interp(at, t, np.broadcast_to(np.asarray(a, float), t.shape))) if sid in cur \
            else (lambda v: np.full(len(at), float(v)))
        lanes = dict(sub_wet=P["sub_wet"], shelf_db=P["shelf_db"], level_db=P["level_db"], lp_hz=P["lp_hz"],
                     body_db=P["body_db"], width=P["width"], balance=P["balance"], shadow=P["shadow"])
        for j in range(3):
            lanes[f"f{j + 1}"], lanes[f"g{j + 1}"] = P["f"][..., j], P["g"][..., j]
        row = {"fx": moving(k)}
        for name, arr in lanes.items():
            v = sample(arr)
            row[name] = _thin_ev([(float(a * bpm / 60), float(b)) for a, b in zip(at, v)])
        out[sid] = row
    return out


def _thin_ev(ev, tol=1e-6):
    out = []
    for k, e in enumerate(ev):
        if 0 < k < len(ev) - 1 and abs(ev[k - 1][1] - e[1]) < tol and abs(ev[k + 1][1] - e[1]) < tol:
            continue
        out.append(e)
    return out
