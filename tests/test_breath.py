"""Breath (docs/plans/breath.md): the conductor's curves, Submerge's hall, the shadow, and the Live export's devices."""
import numpy as np
import pytest

from digitalcrate.mix import breath as B

TRACKS = [("vocals", "vocals"), ("s2", "vox"), ("other", "other"), ("bass", "bass"), ("drums", "drums"), ("tops", "tops"),
          ("p", "pad")]


def _deep(cur, at=0.4):
    """How many tracks are deeper than `at` (any of their effects) at each second."""
    return sum((np.maximum.reduce([c[f] for f in B.FX if f in c]) > at).astype(int) for c in cur.values())


def test_curves_are_deterministic_and_seeded():
    cfg = dict(on=True, seed=3)
    t, a = B.conduct(cfg, TRACKS, 900)
    _, b = B.conduct(cfg, TRACKS, 900)
    _, c = B.conduct(dict(cfg, seed=4), TRACKS, 900)
    assert all(np.array_equal(a[s][f], b[s][f]) for s in a for f in a[s])
    assert any(not np.allclose(a[s][f], c[s][f]) for s in a for f in B.FX if f in a[s])
    # one track's curves don't depend on the order the tracks come in
    _, d = B.conduct(cfg, TRACKS[::-1], 900)
    assert all(np.allclose(a[s][f], d[s][f]) for s in a for f in a[s])


def test_curves_start_dry_move_slowly_and_stay_in_range():
    for seed in range(1, 9):
        t, cur = B.conduct(dict(on=True, seed=seed, depth=1), TRACKS, 1800)
        for s, c in cur.items():
            for f in B.FX:
                if f not in c:
                    continue
                x = c[f]
                assert x[: int(B.INTRO_DRY)].max() == 0                       # dry at the start
                assert x.min() >= 0 and x.max() <= 1
                assert np.abs(np.diff(x)).max() <= B.RATE * B.DT + 1e-12     # never faster than 2% a second


def test_few_tracks_are_deep_at_once_and_anchors_barely_move():
    for seed in range(1, 9):
        t, cur = B.conduct(dict(on=True, seed=seed, depth=1), TRACKS, 1800)
        n = _deep(cur)
        assert n.max() <= 2 and (n >= 2).mean() < 0.15                    # the budget: seldom two deep, never three
        assert (n == 0).mean() > 0.3                                       # and much of the time nothing is
        for a in ("bass", "drums"):
            assert set(cur[a]) - {"vowel_pos", "y1", "y2"} == {"sub"} and cur[a]["sub"].max() <= B.ANCHOR + 1e-9
        assert cur["vocals"]["sub"].max() > 0.3                            # the voices are the ones that go deep
        # effects on one track take turns: not all deep together
        v = cur["vocals"]
        together = np.minimum.reduce([v[f] for f in ("sub", "wall", "space", "shadow")])
        assert together.max() < 0.75 * max(v[f].max() for f in ("sub", "wall", "space", "shadow"))


def test_clear_points_and_track_choices():
    clears = [(300.0, 40.0)]
    t, cur = B.conduct(dict(on=True, seed=2, depth=1), TRACKS, 600, clears)
    for c in cur.values():
        for f in B.FX:
            if f in c:
                assert c[f][300:340].max() == 0                            # dry from the clear point through its stretch
    cfg = dict(on=True, seed=2, tracks=dict(vocals=dict(fx=["vowel"], depth=0.5), other=dict(fx=[])))
    t, cur = B.conduct(cfg, TRACKS, 600)
    assert "other" not in cur and set(cur["vocals"]) == {"vowel", "vowel_pos", "y1", "y2"}
    assert cur["vocals"]["vowel"].max() <= 0.5 * B.DEPTH + 1e-9
    assert B.config(None) == dict(on=False, depth=B.DEPTH, seed=1, clear=None, tracks={})
    # clear points of a run: the last snapshot by default, or the letters chosen
    assert B.clear_points({}, [0, 48, 96], 32, 120, ["A", "B", "C"]) == [(48.0, 16.0)]
    assert B.clear_points(dict(clear=["B"]), [0, 48, 96], 32, 120, ["A", "B", "C"]) == [(24.0, 16.0)]
    assert B.clear_points(dict(clear=[]), [0, 48], 32, 120, ["A", "B"]) == []


def test_params_map_the_curves_gently():
    z = np.zeros(3)
    P = B.params(dict(sub=np.array([0, 0.5, 1.0]), wall=np.array([0, 0.55, 1.0]), vowel=z, space=z, shadow=z,
                      vowel_pos=np.array([0, 2, 4.0]), y1=z, y2=z))
    assert P["sub_wet"][0] == 0 and P["shelf_db"][0] == 0 and P["level_db"][0] == 0
    assert P["lp_hz"][0] >= 20000 and 1500 < P["lp_hz"][1] < 2300 and P["lp_hz"][2] == B.WALL_FLOOR   # behind a wall, never mud
    assert np.allclose(P["f"][1], B.VOWELS[2]) and np.allclose(P["f"][2], B.VOWELS[4])
    assert P["width"][0] == 1 and P["balance"][0] == 0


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
    P = B.params(cur["vocals"])
    for beat, v in a["vocals"]["sub_wet"]:
        assert abs(v - np.interp(beat * 60 / bpm, t, P["sub_wet"])) < 1e-9
    assert a["vocals"]["sub_wet"][0] == (0.0, 0.0) and a["vocals"]["sub_wet"][-1][0] == end
    sw = dict(a["vocals"]["sub_wet"])
    assert all(v == 0 for b_, v in sw.items() if 96 <= b_ <= 112)          # the last snapshot clear (the default)
    assert B.automation(dict(on=False), sections, starts, end, dry, bpm, list("ABC")) == {}


def test_page_and_server_share_one_recipe():
    """The numbers the page's copy must reproduce (tests/test_ui.py checks the page against these)."""
    r = B._rng(1, "vocals", "desire")
    first = [r() for _ in range(3)]
    assert all(0 <= x < 1 for x in first) and len(set(first)) == 3
    assert B._fnv("a") == 0xE40C292C                                         # FNV-1a's published value


def test_mashup_export_breathes_in_the_strip_layout(tmp_path, monkeypatch, stems_scratch):
    """layout "strip" with breath on: the breathing tracks get a Breath EQ, Submerge and a Breath Utility after the
    Blend, their parameters automated from the curves; a track with a shadow gets a Shadow track beside it; the
    session layout says why it has none."""
    from test_units import _mash_env, _live_set
    stems, part, (A, B_, C) = _mash_env(stems_scratch, tmp_path, monkeypatch)
    br = dict(on=True, seed=2, depth=1, tracks=dict(other=dict(fx=["sub", "wall", "vowel", "space", "shadow"])))
    dest = tmp_path / "ableton" / "Mashups" / "Unit breath"
    r = stems.export("Unit breath", 100, "C", [A, B_, C], reveal=False, layout="strip", hold=16, trans=[], breath=br)
    assert r["breath"]["tracks"] >= 3 and r["breath"]["shadows"] == 1
    ls = _live_set(dest / r["als"])
    tr = {t.find("Name/EffectiveName").get("Value"): t for t in ls.find("Tracks") if t.tag == "AudioTrack"}
    other = next(t for n, t in tr.items() if n.startswith("Other"))
    shadow = next(t for n, t in tr.items() if n.startswith("Shadow"))
    user = lambda t: [d.find("UserName").get("Value") if d.find("UserName") is not None else "" for d in t.find("DeviceChain/DeviceChain/Devices")]
    u = user(other)
    assert u.index("Blend") < u.index("Breath EQ") < u.index("Submerge") < u.index("Breath")
    assert user(shadow)[0] == "Shadow" and "Submerge" in user(shadow)
    env = {e.find("EnvelopeTarget/PointeeId").get("Value"): [(float(x.get("Time")), float(x.get("Value"))) for x in e.iter("FloatEvent")]
           for e in other.find("AutomationEnvelopes/Envelopes")}
    dev = {n: d for n, d in zip(u, other.find("DeviceChain/DeviceChain/Devices"))}
    wet = env[dev["Submerge"].find("DryWet/AutomationTarget").get("Id")]
    assert wet[0][0] < 0 and wet[1] == (0.0, 0.0) and max(v for _, v in wet) > 0.05
    eq = dev["Breath EQ"]
    modes = [eq.find(f"Bands.{j}/ParameterA/Mode/Manual").get("Value") for j in range(6)]
    assert modes == ["3", "3", "3", "3", "6", "5"]                          # three vowel bells, the body, the wall, the shelf
    lp = env[eq.find("Bands.4/ParameterA/Freq/AutomationTarget").get("Id")]
    assert max(v for _, v in lp) <= 22000 and min(v for _, v in lp) >= B.WALL_FLOOR - 1e-6
    for k in ("StereoWidth", "Balance", "Gain"):
        assert dev["Breath"].find(f"{k}/AutomationTarget").get("Id") in env
    assert any(c.find("Name").get("Value") == "shadow" for c in shadow.iter("AudioClip"))
    targets = [e.get("Id") for e in ls.iter() if e.tag.endswith("AutomationTarget") and e.get("Id")]
    assert len(targets) == len(set(targets))
    r = stems.export("Unit breath", 100, "C", [A, B_, C], reveal=False, layout="session", breath=br)
    assert "scenes" in r["breath"]["note"]
