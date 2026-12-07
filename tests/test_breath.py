"""Breath, shown as Spatial FX (docs/plans/spatial-fx.md): a track's knobs, the conductor's curves that breathe them,
the budget they share, an older mix's breath mapped to knobs, Hall's dark hall, the shadow, and the Live export's
devices."""
import numpy as np
import pytest

from digitalcrate.mix import breath as B

TRACKS = [("vocals", "vocals"), ("s2", "vox"), ("other", "other"), ("bass", "bass"), ("drums", "drums"), ("tops", "tops"),
          ("p", "pad")]


# every track with every knob at its deepest, breathing
ALL = dict(v=2, on=True, seed=3, tracks={sid: dict(hall=1, dist=1, wall=1, width=0.5, vowel=1, shadow=1) for sid, _ in TRACKS})


def _deep(cur, at=0.4, skip=B.ANCHORS):
    """How many tracks (not anchors) breathe deeper than `at` (any of their curves) at each second."""
    roles = dict(TRACKS)
    return sum((np.maximum.reduce([c[f] for f in B.FX if f in c]) > at).astype(int) for s, c in cur.items() if roles[s] not in skip)


def test_curves_are_deterministic_and_seeded():
    cfg = ALL
    t, a = B.conduct(cfg, TRACKS, 900)
    _, b = B.conduct(cfg, TRACKS, 900)
    _, c = B.conduct(dict(cfg, seed=4), TRACKS, 900)
    assert all(np.array_equal(a[s][f], b[s][f]) for s in a for f in a[s])
    assert any(not np.allclose(a[s][f], c[s][f]) for s in a for f in B.FX if f in a[s])
    # one track's curves don't depend on the order the tracks come in
    _, d = B.conduct(cfg, TRACKS[::-1], 900)
    assert all(np.allclose(a[s][f], d[s][f]) for s in a for f in a[s])


def test_curves_start_dry_move_slowly_and_stay_in_range():
    roles = dict(TRACKS)
    for seed in range(1, 9):
        t, cur = B.conduct(dict(ALL, seed=seed), TRACKS, 1800)
        assert set(cur) == set(roles)
        for s, c in cur.items():
            rate = B.RATE * B.DT / (B.ANCHOR if roles[s] in B.ANCHORS else 1)   # (an anchor: as an older mix's share of it)
            for f in B.FX:
                x = c[f]
                assert x[: int(B.INTRO_DRY)].max() == 0                       # dry at the start
                assert x.min() >= 0 and x.max() <= 1
                assert np.abs(np.diff(x)).max() <= rate + 1e-12               # never faster than 2% a second


def test_few_tracks_are_deep_at_once_and_anchors_follow_the_mix():
    for seed in range(1, 9):
        t, cur = B.conduct(dict(on=True, seed=seed, depth=1), TRACKS, 1800)   # (each kind's effects, as an older mix)
        n = _deep(cur)
        assert n.max() <= 2 and (n >= 2).mean() < 0.15                    # the budget: seldom two deep, never three
        assert (n == 0).mean() > 0.3                                       # and much of the time nothing is
        for a in ("bass", "drums"):                                        # an anchor: its curves all one, the whole mix's
            assert B.track(dict(ALL), a, a)["hall"] == 1 and B.track(dict(on=True, depth=1), a, a)["hall"] == B.SUB_WET * B.ANCHOR
            t, c2 = B.conduct(dict(ALL, seed=seed), TRACKS, 1800)
            assert all(np.array_equal(c2[a]["sub"], c2[a][f]) for f in B.FX)
        assert cur["vocals"]["sub"].max() > 0.3                            # the voices are the ones that go deep
        # effects on one track take turns: not all deep together
        v = cur["vocals"]
        together = np.minimum.reduce([v[f] for f in ("sub", "wall", "space", "shadow")])
        assert together.max() < 0.75 * max(v[f].max() for f in ("sub", "wall", "space", "shadow"))


def test_the_budget_grows_with_a_big_mix():
    """Up to BUDGET_N budgeted tracks the budget is the fixed share it always was (an older mix sounds the same);
    beyond, it grows slower than the number of tracks: each still moves audibly, few are deep at once, never mud."""
    assert [B.budget(n) for n in (0, 1, 3, 7)] == [B.BUDGET] * 4
    assert B.budget(16) < 16 / 7 * B.BUDGET and B.budget(32) < B.budget(64) <= B.BUDGET_MAX
    roles = ["vocals", "other", "pad", "vox", "other", "tops", "oneshot", "other"]
    for n in (16, 32):
        tracks = [(f"t{i}", roles[i % len(roles)]) for i in range(n)] + [("bass", "bass"), ("drums", "drums")]
        for seed in (1, 2, 3):
            cfg = dict(v=2, on=True, seed=seed, tracks={s: dict(hall=0.6, wall=0.6, width=0.6) for s, _ in tracks})
            t, cur = B.conduct(cfg, tracks, 1800)
            deep = np.array([np.maximum.reduce([c[f] for f in B.FX if f in c]) for s, c in cur.items() if s[0] == "t"])
            assert np.median(deep.max(1)) > 0.3 and deep.max(1).min() > 0.12      # each heard (a fixed 1.25: about 0.1)
            assert (deep > 0.4).sum(0).max() <= n // 4                             # few deep at once
            assert deep.sum(0).max() <= B.budget(n) + 1e-9                         # the whole within its budget
            assert cur["bass"]["sub"].max() <= 1


def test_clear_points_and_which_tracks_breathe():
    clears = [(300.0, 40.0)]
    t, cur = B.conduct(dict(ALL, seed=2), TRACKS, 600, clears)
    for c in cur.values():
        for f in B.FX:
            if f in c:
                assert c[f][300:340].max() == 0                            # dry from the clear point through its stretch
    # a track breathes the knobs it has set, and not at all with nothing set or its breathe off
    cfg = dict(v=2, on=True, seed=2, tracks=dict(vocals=dict(vowel=0.5, width=0.7), other=dict(hall=0.3, breathe=False)))
    t, cur = B.conduct(cfg, TRACKS, 600)
    assert set(cur) == {"vocals"} and set(cur["vocals"]) == {"vowel", "space", "vowel_pos", "y1", "y2"}
    assert B.conduct(dict(cfg, on=False), TRACKS, 600)[1] == {}          # the mix not breathing: knobs held
    assert B.config(None) == dict(v=2, on=False, depth=B.SWING, seed=1, clear=None, tracks={}, rate=B.RATE, sync=None, density=1.0)
    # a knob that is not a number is neutral; out of range, clamped
    k = B.track(dict(v=2, tracks=dict(x=dict(hall="a lot", wall=float("nan"), width=-3, vowel=9))), "x", "other")
    assert (k["hall"], k["wall"], k["width"], k["vowel"], k["breathe"]) == (0, 0, 0, 1, True)
    # clear points of a run: the last snapshot by default, or the letters chosen
    assert B.clear_points({}, [0, 48, 96], 32, 120, ["A", "B", "C"]) == [(48.0, 16.0)]
    assert B.clear_points(dict(clear=["B"]), [0, 48, 96], 32, 120, ["A", "B", "C"]) == [(24.0, 16.0)]
    assert B.clear_points(dict(clear=[]), [0, 48], 32, 120, ["A", "B"]) == []


def test_knobs_held_and_breathing():
    """Held, the knobs are the settings (the sound as it is when none is set); breathing moves them between (1 - depth)
    of the knobs and the knobs, never past them."""
    k0 = B.track({}, "x", "vocals")
    P = B.params(k0)
    assert (P["sub_wet"], P["shelf_db"], P["level_db"], P["body_db"], P["width"], P["balance"], P["shadow"]) == (0, 0, 0, 0, 1, 0, 0)
    assert P["lp_hz"] >= 20000 and not P["g"].any()
    k = B.track(dict(v=2, tracks=dict(x=dict(hall=0.4, dist=1, wall=0.6, width=0.7, vowel=0.5, shadow=0.8))), "x", "vocals")
    P = B.params(k)
    assert abs(P["sub_wet"] - 0.4) < 1e-12 and P["shelf_db"] == B.SUB_SHELF and abs(P["lp_hz"] - B.WALL_HZ) < 1e-6
    assert abs(P["level_db"] - (B.SUB_LEVEL + 0.6 * B.WALL_LEVEL)) < 1e-12 and abs(P["width"] - 0.7) < 1e-12 and P["balance"] == 0
    assert np.allclose(P["f"], B.VOWELS[2]) and np.allclose(P["g"], [0.5 * d for d in B.VOWEL_DB]) and P["shadow"] == 0.4
    z, one = np.zeros(3), np.ones(3)
    cur = dict(sub=np.array([0, 0.5, 1.0]), wall=np.array([0, 0.5, 1.0]), vowel=z, space=one, shadow=z,
               vowel_pos=np.array([0, 2, 4.0]), y1=one, y2=z)
    for depth in (1.0, 0.5):
        M = B.params(k, cur, depth)
        assert np.allclose(M["sub_wet"], 0.4 * (1 - depth * (1 - cur["sub"])))     # from (1 - depth) of it to the knob
        assert M["lp_hz"][0] >= (20000 if depth == 1 else B.WALL_HZ) and abs(M["lp_hz"][2] - B.WALL_HZ) < 1e-6
    assert np.allclose(M["f"][1], B.VOWELS[2]) and np.allclose(M["f"][2], B.VOWELS[4])


def test_modulation_controls_default_to_as_it_always_was():
    """Every modulation control at its default (written out or absent) is the conductor as it was, number for number;
    out of range or not a number, each is clamped or its default."""
    same = dict(ALL, rate=B.RATE, density=1, tracks={s: dict(k, amount=1, speed=1, prio=1, hold=[]) for s, k in ALL["tracks"].items()})
    t, a = B.conduct(ALL, TRACKS, 900, [(400.0, 30.0)], 120)
    _, b = B.conduct(same, TRACKS, 900, [(400.0, 30.0)], 120)
    assert all(np.array_equal(a[s][f], b[s][f]) for s in a for f in a[s])
    c = B.config(dict(v=2, rate=9, sync=-3, density="x"))
    assert (c["rate"], c["sync"], c["density"]) == (B.RATE_MAX, None, 1.0)
    assert B.config(dict(v=2, sync=True))["sync"] is None and B.config(dict(v=2, sync=31.6))["sync"] == 32
    k = B.track(dict(v=2, tracks=dict(x=dict(amount=3, speed=0, prio=99, hold=["wall", "nope", "hall"]))), "x", "other")
    assert (k["amount"], k["speed"], k["prio"], k["hold"]) == (1, B.SPEED_MIN, B.PRIO_MAX, ["hall", "wall"])


def _rate(x):
    return np.abs(np.diff(x)).max() / B.DT


def test_speed_free_and_its_limits():
    """The mix's rate sets the most a curve moves a second, times a track's speed, never past RATE_MAX; the slow sines
    run as much faster (a faster mix moves more in the same time)."""
    base = dict(ALL, seed=4)
    _, slow = B.conduct(base, TRACKS, 1200)
    _, fast = B.conduct(dict(base, rate=0.04), TRACKS, 1200)
    for s in fast:
        for f in B.FX:
            if f in fast[s] and s not in ("bass", "drums"):
                assert _rate(fast[s][f]) <= 0.04 + 1e-12
    tv = lambda cur: sum(np.abs(np.diff(cur[s][f])).sum() for s in cur for f in B.FX if f in cur[s])
    assert tv(fast) > 1.3 * tv(slow)
    # a track's speed multiplies the mix's rate, within RATE_MIN..RATE_MAX
    cfg = dict(base, rate=0.08, tracks=dict(base["tracks"], vocals=dict(base["tracks"]["vocals"], speed=4)))
    assert B.pace(cfg, B.track(cfg, "vocals", "vocals")) == (B.RATE_MAX / B.RATE, None, None)
    _, cur = B.conduct(cfg, TRACKS, 1200)
    assert max(_rate(cur["vocals"][f]) for f in B.FX) <= B.RATE_MAX + 1e-12
    assert _rate(cur["bass"]["sub"]) <= B.RATE / B.ANCHOR + 1e-12               # (an anchor: never faster than it was)
    for f in ("y1", "y2", "vowel_pos"):                                     # (the wander, unslewed: still slow)
        assert _rate(cur["vocals"][f]) < (4 if f == "vowel_pos" else 2) * 2 * np.pi / (70 / 4)
    cfg = dict(base, rate=B.RATE_MIN, tracks=dict(base["tracks"], vocals=dict(base["tracks"]["vocals"], speed=0.25)))
    assert B.pace(cfg, B.track(cfg, "vocals", "vocals"))[0] == B.RATE_MIN / B.RATE


def test_speed_synced_to_bars():
    """Synced, the slow sines are a cycle of whole bars (its half and quarter), each starting on a bar line, so after
    the intro the movement repeats every cycle (the vowel's drift and the stereo wander every two); a track's speed
    divides the cycle (whole bars); a cycle under SYNC_MIN seconds is doubled until it is not."""
    k1 = dict(speed=1.0)
    assert B.pace(dict(v=2, sync=32), k1, 120) == (B.SYNC_REF / 64 if B.SYNC_REF / 64 <= 4 else 4, 64.0, 2.0)
    assert B.pace(dict(v=2, sync=8), k1, 120)[1] == 32.0                    # 8 bars, 16 s: doubled to 16 bars
    assert B.pace(dict(v=2, sync=32), dict(speed=3), 120)[1] == 22.0 * 2    # 32 / 3: 11 bars, 22 s: doubled
    assert B.pace(dict(v=2, sync=32), k1, None) == (1.0, None, None)        # (no tempo: free)
    assert B.pace(dict(v=2, sync=128), dict(speed=0.25), 60)[0] == B.RATE_MIN / B.RATE
    cfg = dict(ALL, seed=6, sync=32)
    t, cur = B.conduct(cfg, TRACKS, 1200, (), 120)
    for s, c in cur.items():
        for f in B.FX:
            if f in c:
                x = c[f]
                assert _rate(x) <= (B.RATE / B.ANCHOR if s in ("bass", "drums") else B.RATE_MAX) + 1e-12 and x[: int(B.INTRO_DRY)].max() == 0
                assert np.abs(x[600:900] - x[600 + 64:900 + 64]).max() < 1e-6, (s, f)   # every 64 s (32 bars)
        for f in ("vowel_pos", "y1", "y2"):
            assert np.abs(c[f][:900] - c[f][128:1028]).max() < 1e-9
    # each swell starts on a bar line: an oscillator's sines all cross zero rising on bar lines, so shifted by any
    # whole number of its quarter cycles (whole bars here) the movement is the same shape, never a fraction of a bar off
    tt = np.arange(0, 256.0, 0.5)
    x = B._osc(B._rng(1, "x"), tt, 90, 280, 0.0, (1.0, 64.0, 2.0))
    assert np.abs(x[:256] - x[128:384]).max() < 1e-9                         # (64 s: the cycle)
    _, other = B.conduct(dict(cfg, seed=7), TRACKS, 1200, (), 120)
    assert not np.allclose(other["vocals"]["sub"], cur["vocals"]["sub"])   # (still the seed's weather)


def test_amount_per_track():
    """A track's amount: how much of the mix's swing it takes. 0: held at its knobs while the rest move; half: never
    below half the depth's way down."""
    tr = dict(vocals=dict(hall=0.6, wall=0.6, amount=0), other=dict(hall=0.5, amount=0.5), p=dict(hall=0.4))
    cfg = dict(v=2, on=True, seed=2, depth=1, tracks=tr)
    t, cur = B.conduct(cfg, TRACKS, 1200)
    sw = B.swing(cfg)
    P = B.params(B.track(cfg, "vocals", "vocals"), cur["vocals"], sw)
    assert np.allclose(P["sub_wet"], 0.6) and np.allclose(P["lp_hz"], P["lp_hz"][0])
    P = B.params(B.track(cfg, "other", "other"), cur["other"], sw)
    assert P["sub_wet"].min() >= 0.25 - 1e-12 and P["sub_wet"].max() > 0.26
    P = B.params(B.track(cfg, "p", "pad"), cur["p"], sw)
    assert P["sub_wet"].min() < 0.05


def test_which_knobs_move():
    """A held knob stays where it is set while the track's others move; Hall and Distance ride one curve, but each can
    be held on its own; every set knob held, the track does not breathe; Vowel held sits at "a", Width held does not
    wander."""
    tr = dict(vocals=dict(hall=0.6, dist=0.8, vowel=0.5, width=0.6, hold=["hall", "vowel", "width"]),
              other=dict(wall=0.5, hold=["wall"]))
    cfg = dict(v=2, on=True, seed=3, tracks=tr)
    t, cur = B.conduct(cfg, TRACKS, 900)
    assert set(cur) == {"vocals"} and set(cur["vocals"]) == {"sub", "vowel_pos", "y1", "y2"}
    P = B.params(B.track(cfg, "vocals", "vocals"), cur["vocals"], 1.0)
    assert np.allclose(P["sub_wet"], 0.6) and P["shelf_db"].min() < -5 and P["shelf_db"].max() > -1
    assert np.allclose(P["f"], B.VOWELS[2]) and np.allclose(P["width"], 0.6) and np.allclose(P["balance"], 0)
    assert np.allclose(B.params(B.track(cfg, "other", "other"), None)["lp_hz"], B.params(B.track(cfg, "other", "other"), cur.get("other"))["lp_hz"])
    assert B.riding(B.track(cfg, "vocals", "vocals")) == ["sub"] and B.moving(B.track(cfg, "vocals", "vocals")) == ["sub", "vowel", "space"]


def test_density_and_priority():
    """Density scales the budget: fewer tracks deep at once below 1, more above; a track's priority scales its kind's
    weight: favored it goes deeper more often, held back less."""
    def deep_at_once(cfg):
        n = []
        for seed in range(1, 6):
            t, cur = B.conduct(dict(cfg, seed=seed), TRACKS, 1800)
            n.append(_deep(cur, 0.3))
        return np.concatenate(n)
    few, norm, many = (deep_at_once(dict(ALL, density=d)) for d in (0.5, 1, 3))
    assert (few >= 2).mean() < (norm >= 2).mean() < (many >= 2).mean() and many.max() >= 3
    for seed in range(1, 4):
        t, cur = B.conduct(dict(ALL, seed=seed, density=0.5), TRACKS, 1800)
        tot = sum(np.maximum.reduce([c[f] for f in B.FX if f in c]) for s, c in cur.items() if dict(TRACKS)[s] not in B.ANCHORS)
        assert tot.max() <= 0.5 * B.budget(5) * 1.0 + 1e-9
    assert B.budget(16, 2) == 2 * B.budget(16)
    mean = lambda cfg, s: np.mean([B.conduct(dict(cfg, seed=x), TRACKS, 1800)[1][s]["sub"].mean() for x in range(1, 6)])
    up = dict(ALL, tracks=dict(ALL["tracks"], other=dict(ALL["tracks"]["other"], prio=4)))
    down = dict(ALL, tracks=dict(ALL["tracks"], vocals=dict(ALL["tracks"]["vocals"], prio=0.25)))
    assert mean(up, "other") > 1.5 * mean(ALL, "other") and mean(down, "vocals") < 0.6 * mean(ALL, "vocals")
    t, cur = B.conduct(up, TRACKS, 1800)
    assert all(c[f].max() <= 1 for c in cur.values() for f in B.FX if f in c)


def test_automation_carries_the_modulation_controls():
    """The Live export's breakpoints follow the conductor with every control set away from its default (sync at the
    export's tempo)."""
    sections = [dict(label=L, order=["vocals", "other", "bass"], slots=dict(vocals=dict(stem="vocals"), other=dict(stem="other"),
                bass=dict(stem="bass"))) for L in "ABC"]
    starts, end, dry, bpm = [0, 128, 256], 384, 32, 120
    for clock in (dict(rate=0.05), dict(sync=16)):
        cfg = dict(v=2, on=True, seed=5, density=0.7, **clock, tracks=dict(
            vocals=dict(hall=0.5, dist=0.6, wall=0.5, amount=0.6, speed=2, prio=1.5, hold=["dist"]),
            other=dict(hall=0.4, width=0.5, speed=0.5, prio=0.5), bass=dict(hall=0.3, amount=0.5, speed=3)))
        a = B.automation(cfg, sections, starts, end, dry, bpm, list("ABC"))
        t, cur = B.conduct(cfg, [("vocals", "vocals"), ("other", "other"), ("bass", "bass")], end * 60 / bpm + B.DT,
                           B.clear_points(cfg, starts, dry, bpm, list("ABC")), bpm)
        for sid in ("vocals", "other", "bass"):
            P = B.params(B.track(cfg, sid, sid), cur[sid], B.swing(cfg))
            for lane in ("sub_wet", "shelf_db", "width"):
                for beat, v in a[sid][lane]:
                    want = np.interp(beat * 60 / bpm, t, np.broadcast_to(P[lane], t.shape))
                    assert abs(v - want) < 1e-9, (clock, sid, lane)
        assert a["vocals"]["fx"] == ["sub", "wall"] and len(set(v for _, v in a["vocals"]["shelf_db"])) == 1   # (Distance held)
        held = [v for b_, v in a["vocals"]["sub_wet"] if b_ < 96 and b_ > 40]   # (before the clear: the amount's floor)
        assert min(held) >= 0.5 * (1 - 0.6) - 1e-9


def test_hall_is_dark_long_and_soft():
    sr = 16000
    ir = B.hall_ir(sr)
    assert ir.shape[0] == 2 and abs((ir ** 2).sum(1).mean() - 1) < 1e-9
    assert np.abs(ir[:, : int(0.029 * sr)]).max() == 0                     # the pre-delay
    on = np.abs(ir[0, int(0.03 * sr): int(0.04 * sr)]).mean() / np.abs(ir[0, int(0.15 * sr): int(0.25 * sr)]).mean()
    assert on < 0.5                                                         # the soft onset: no first reflection
    spec = np.abs(np.fft.rfft(ir[0])) ** 2
    f = np.fft.rfftfreq(ir.shape[1], 1 / sr)
    assert spec[(f > 3000)].mean() < 0.35 * spec[(f > 100) & (f < 1000)].mean()   # dark
    late = (ir[:, int(3 * sr): int(4 * sr)] ** 2).sum()
    assert late > 1e-4                                                      # long
    assert not np.allclose(ir[0], ir[1])


def test_shadow_is_a_seamless_smooth_wash():
    sr = 8000
    t = np.arange(int(2.0 * sr)) / sr
    words = np.sin(2 * np.pi * 220 * t) * (np.sin(2 * np.pi * 3 * t) > 0)   # a part chopped on and off 3 times a second
    o = B.shadow(np.stack([words, words]) * 0.3, sr, factor=8)
    assert o.shape == (2, 8 * len(t))
    assert abs(np.sqrt((o ** 2).mean()) - np.sqrt(((words * 0.3) ** 2).mean())) < 1e-3    # its loudness
    step = np.abs(np.diff(o[0])).max()
    seam = abs(float(o[0, 0] - o[0, -1]))
    assert seam < 3 * np.abs(np.diff(o[0])).mean() + step / 2              # the end meets the start
    env = np.array([np.sqrt((o[0, k:k + sr // 20] ** 2).mean()) for k in range(0, o.shape[1] - sr // 20, sr // 20)])
    raw = np.array([np.sqrt((words[k:k + sr // 20] ** 2).mean()) for k in range(0, len(words) - sr // 20, sr // 20)])
    assert env.std() / env.mean() < 0.6 * raw.std() / raw.mean()           # the chops smeared away
    assert B.shadow_factor(9.6) == 9 and B.shadow_factor(0.5) == B.SHADOW_MAX and B.shadow_factor(60) == B.SHADOW_MIN


def test_automation_lanes_follow_the_curves():
    sections = [dict(label=L, order=["vocals", "bass"], slots=dict(vocals=dict(stem="vocals"), bass=dict(stem="bass")))
                for L in "ABC"]
    starts, end, dry, bpm = [0, 48, 96], 112, 16, 120
    cfg = dict(on=True, seed=5)
    a = B.automation(cfg, sections, starts, end, dry, bpm, list("ABC"))
    assert set(a) == {"vocals", "bass"} and a["bass"]["fx"] == ["sub"]
    t, cur = B.conduct(cfg, [("vocals", "vocals"), ("bass", "bass")], end * 60 / bpm + B.DT, [(48.0, 8.0)])
    P = B.params(B.track(cfg, "vocals", "vocals"), cur["vocals"], B.swing(cfg))
    for beat, v in a["vocals"]["sub_wet"]:
        assert abs(v - np.interp(beat * 60 / bpm, t, P["sub_wet"])) < 1e-9
    assert a["vocals"]["sub_wet"][0] == (0.0, 0.0) and a["vocals"]["sub_wet"][-1][0] == end
    sw = dict(a["vocals"]["sub_wet"])
    assert all(v == 0 for b_, v in sw.items() if 96 <= b_ <= 112)          # the last snapshot clear (the default)
    assert B.automation(dict(on=False), sections, starts, end, dry, bpm, list("ABC")) == {}   # (an older mix, off: nothing)
    # knobs set, the mix not breathing (or a track's breathe off): held, a lane its first and last point
    knobs = dict(v=2, on=False, tracks=dict(vocals=dict(hall=0.3, wall=0.6), bass=dict(width=0.8)))
    a = B.automation(knobs, sections, starts, end, dry, bpm, list("ABC"))
    assert set(a) == {"vocals", "bass"} and a["vocals"]["fx"] == ["sub", "wall"] and a["bass"]["fx"] == ["space"]
    assert a["vocals"]["sub_wet"] == [(0.0, 0.3), (end, 0.3)] and abs(a["vocals"]["lp_hz"][0][1] - B.WALL_HZ) < 1e-6
    assert a["bass"]["width"] == [(0.0, 0.8), (end, 0.8)] and a["bass"]["shelf_db"] == [(0.0, 0.0), (end, 0.0)]
    knobs["on"] = True
    knobs["tracks"]["bass"]["breathe"] = False
    a = B.automation(knobs, sections, starts, end, dry, bpm, list("ABC"))
    assert len(a["vocals"]["sub_wet"]) > 10 and max(v for _, v in a["vocals"]["sub_wet"]) <= 0.3 + 1e-12
    assert a["bass"]["width"] == [(0.0, 0.8), (end, 0.8)]


def test_an_older_mix_sounds_as_it_did():
    """A mix saved before the knobs (breath: {on, depth, seed, tracks: {fx, depth}}) maps to knobs at the depth each
    effect reached, breathing: the settings over time are the older conductor's, number for number (these values
    were computed by it)."""
    cfg = dict(on=True, seed=3, tracks=dict(other=dict(fx=["sub", "vowel"], depth=0.7)))
    assert B.config(cfg)["v"] == 1 and B.swing(cfg) == 1.0
    k = B.track(cfg, "vocals", "vocals")
    assert k["fx"] == ["sub", "wall", "space", "shadow"] and abs(k["hall"] - 0.6 * 0.8) < 1e-12 and abs(k["width"] - 0.6) < 1e-12
    assert abs(B.track(cfg, "other", "other")["vowel"] - 0.8 * 0.7) < 1e-12
    assert abs(B.track(cfg, "bass", "bass")["dist"] - 0.8 * B.ANCHOR) < 1e-12
    t, cur = B.conduct(cfg, TRACKS, 600)
    P = B.params(B.track(cfg, "bass", "bass"), cur["bass"], B.swing(cfg))
    for i, want in ((150, (0.056195877, -0.842938153, -0.234149487)), (400, (0.032684127, -0.490261907, -0.136183863))):
        assert np.allclose([P["sub_wet"][i], P["shelf_db"][i], P["level_db"][i]], want, atol=2e-9)
    P = B.params(B.track(cfg, "vocals", "vocals"), cur["vocals"], 1.0)
    assert np.allclose([P[n][272] for n in ("sub_wet", "lp_hz", "width", "balance", "shadow")],
                       (0.266573874, 18498.278488572, 0.94276999, 0.037820519, 0.206858112), rtol=1e-8, atol=2e-9)
    P = B.params(B.track(cfg, "other", "other"), cur["other"], 1.0)
    assert np.allclose(P["g"][251], (1.070974447, 0.832980125, 0.594985804), atol=2e-9) and abs(P["sub_wet"][251] - 0.151479024) < 2e-9
    # off, an older mix had no effects: it has none now
    assert B.moving(B.track(dict(on=False, seed=3), "vocals", "vocals")) == []


def test_page_and_server_share_one_recipe():
    """The numbers the page's copy must reproduce (tests/test_ui.py checks the page against these)."""
    r = B._rng(1, "vocals", "desire")
    first = [r() for _ in range(3)]
    assert all(0 <= x < 1 for x in first) and len(set(first)) == 3
    assert B._fnv("a") == 0xE40C292C                                         # FNV-1a's published value


def test_mashup_export_breathes_in_the_strip_layout(tmp_path, monkeypatch, stems_scratch):
    """layout "strip" with breath on: the breathing tracks get a Spatial FX EQ, Submerge and a Spatial FX Utility after the
    Blend, their parameters automated from the curves; a track with a shadow gets a Shadow track beside it; the
    session layout says why it has none."""
    from test_units import _mash_env, _live_set
    stems, part, (A, B_, C) = _mash_env(stems_scratch, tmp_path, monkeypatch)
    br = dict(v=2, on=True, seed=2, tracks={s: dict(hall=0.6, dist=1) for s in ("drums", "bass", "vocals", "tops")})
    br["tracks"]["other"] = dict(hall=0.6, dist=1, wall=1, vowel=1, width=0.5, shadow=1)
    dest = tmp_path / "ableton" / "Mashups" / "Unit breath"
    r = stems.export("Unit breath", 100, "C", [A, B_, C], reveal=False, layout="strip", hold=16, trans=[], breath=br)
    assert r["breath"]["tracks"] >= 3 and r["breath"]["shadows"] == 1
    ls = _live_set(dest / r["als"])
    tr = {t.find("Name/EffectiveName").get("Value"): t for t in ls.find("Tracks") if t.tag == "AudioTrack"}
    other = next(t for n, t in tr.items() if n.startswith("Other"))
    shadow = next(t for n, t in tr.items() if n.startswith("Shadow"))
    user = lambda t: [d.find("UserName").get("Value") if d.find("UserName") is not None else "" for d in t.find("DeviceChain/DeviceChain/Devices")]
    u = user(other)
    assert u.index("Blend") < u.index("Spatial FX EQ") < u.index("Submerge") < u.index("Spatial FX")
    assert user(shadow)[0] == "Shadow" and "Submerge" in user(shadow)
    env = {e.find("EnvelopeTarget/PointeeId").get("Value"): [(float(x.get("Time")), float(x.get("Value"))) for x in e.iter("FloatEvent")]
           for e in other.find("AutomationEnvelopes/Envelopes")}
    dev = {n: d for n, d in zip(u, other.find("DeviceChain/DeviceChain/Devices"))}
    wet = env[dev["Submerge"].find("DryWet/AutomationTarget").get("Id")]
    assert wet[0][0] < 0 and wet[1] == (0.0, 0.0) and max(v for _, v in wet) > 0.05
    eq = dev["Spatial FX EQ"]
    modes = [eq.find(f"Bands.{j}/ParameterA/Mode/Manual").get("Value") for j in range(6)]
    assert modes == ["3", "3", "3", "3", "6", "5"]                          # three vowel bells, the body, the wall, the shelf
    lp = env[eq.find("Bands.4/ParameterA/Freq/AutomationTarget").get("Id")]
    assert max(v for _, v in lp) <= 22000 and min(v for _, v in lp) >= B.WALL_FLOOR - 1e-6
    for k in ("StereoWidth", "Balance", "Gain"):
        assert dev["Spatial FX"].find(f"{k}/AutomationTarget").get("Id") in env
    assert any(c.find("Name").get("Value") == "shadow" for c in shadow.iter("AudioClip"))
    targets = [e.get("Id") for e in ls.iter() if e.tag.endswith("AutomationTarget") and e.get("Id")]
    assert len(targets) == len(set(targets))
    r = stems.export("Unit breath", 100, "C", [A, B_, C], reveal=False, layout="session", breath=br)
    assert "scenes" in r["breath"]["note"] and r["breath"]["tracks"] == 0


def test_mashup_export_holds_the_knobs(tmp_path, monkeypatch, stems_scratch):
    """Knobs set and the mix not breathing: the devices are set where the knobs are, nothing automated; in scenes too."""
    from test_units import _mash_env, _live_set
    stems, part, (A, B_, C) = _mash_env(stems_scratch, tmp_path, monkeypatch)
    br = dict(v=2, on=False, tracks=dict(other=dict(hall=0.3, wall=0.6, width=0.8)))
    for layout in ("session", "strip"):
        dest = tmp_path / "ableton" / "Mashups" / f"Unit held {layout}"
        r = stems.export(f"Unit held {layout}", 100, "C", [A, B_, C], reveal=False, layout=layout, hold=16, trans=[], breath=br)
        assert r["breath"]["tracks"] == 1 and r["breath"]["shadows"] == 0 and "note" not in r["breath"]
        ls = _live_set(dest / r["als"])
        other = next(t for t in ls.find("Tracks") if t.tag == "AudioTrack" and t.find("Name/EffectiveName").get("Value").startswith("Other"))
        devs = other.find("DeviceChain/DeviceChain/Devices")
        names = [d.find("UserName").get("Value") if d.find("UserName") is not None else "" for d in devs]
        assert "Spatial FX EQ" in names and "Submerge" in names and "Spatial FX" in names
        dev = dict(zip(names, devs))
        assert float(dev["Submerge"].find("DryWet/Manual").get("Value")) > 0.05
        assert abs(float(dev["Spatial FX"].find("StereoWidth/Manual").get("Value")) - 0.8) < 1e-6
        assert abs(float(dev["Spatial FX EQ"].find("Bands.1/ParameterA/Freq/Manual").get("Value")) - 1500) < 1
        ids = {d.find(f"{k}/AutomationTarget").get("Id") for d, k in ((dev["Submerge"], "DryWet"), (dev["Spatial FX"], "StereoWidth"), (dev["Spatial FX"], "Gain"))}
        env = {e.find("EnvelopeTarget/PointeeId").get("Value") for e in other.find("AutomationEnvelopes/Envelopes")}
        assert not ids & env                                                 # held: no breath automation
