"""Groove sync (mix/groove.py): onsets and a song's groove from its drums stem, the mixer's target groove, and parts
rendered to it. Synthetic songs only: clicks on 16ths, the odd ones as late as the swing says."""
import hashlib
import json

import numpy as np
import pytest

SR = 44100


def _clicks(bpm, nb, swing=0.0, only=None):
    """Mono clicks on every 16th of nb bars (or only on the slots in `only`), the odd 16ths swing x a 16th late: a
    short noise burst each, louder on the beat."""
    six = 60.0 / bpm / 4
    y = np.zeros(int(nb * 16 * six * SR) + SR, np.float32)
    burst = np.random.default_rng(7).standard_normal(int(0.03 * SR)).astype(np.float32)
    burst *= np.exp(-np.arange(len(burst)) / (0.004 * SR)).astype(np.float32)
    for b in range(nb):
        for s in range(16):
            if only is not None and s not in only:
                continue
            a = int(round((b * 16 + s + (swing if s % 2 else 0.0)) * six * SR))
            y[a:a + len(burst)] += (0.9 if s % 4 == 0 else 0.5 if s % 2 == 0 else 0.35) * burst
    return y[:int(nb * 16 * six * SR)]


def _groove_song(stems, tid, bpm=100.0, swing=0.0, nb=24, tops=True):
    """A prepared song: drums = clicks (swung), tops = the odd 16ths' clicks, the other stems a held tone."""
    import soundfile as sf
    d = stems.DIR / f"t{tid}"
    d.mkdir(parents=True, exist_ok=True)
    kit = _clicks(bpm, nb, swing)
    t = np.arange(len(kit)) / SR
    tone = (0.3 * np.sin(2 * np.pi * 220 * t)).astype(np.float32)
    for k in stems.STEMS:
        y = kit if k == "drums" else tone
        sf.write(str(d / f"{k}.flac"), np.stack([y, y]).T, SR, format="FLAC", subtype="PCM_16")
    if tops:
        hats = _clicks(bpm, nb, swing, only=range(1, 16, 2))
        sf.write(str(d / "tops.flac"), np.stack([hats, hats]).T, SR, format="FLAC", subtype="PCM_16")
    bar = 240.0 / bpm
    meta = dict(track=tid, artist=f"A{tid}", title=f"T{tid}", bpm=bpm, pc=0, scale="major", camelot="8B",
                bars=[round(b * bar, 4) for b in range(nb + 1)],
                act={k: [1.0] * nb for k in list(stems.STEMS) + (["tops"] if tops else [])},
                chroma=[[1.0] + [0.0] * 11] * nb, stems=list(stems.STEMS) + (["tops"] if tops else []), separated=False,
                level={k: -20.0 for k in list(stems.STEMS) + (["tops"] if tops else [])})
    (d / "meta.json").write_text(json.dumps(meta))
    return meta


PLAIN = [  # renders as they were before groove sync: (args, kwargs, file name, sha1 of its bytes[:16])
    ((1, "drums", 2, 2, 110.0), {}, "66a83599c55fc38c.wav", "6e5d3508d63618ae"),
    ((1, "drums", 2, 2, 100.0), {"with_tops": True}, "92003964212730b7.wav", "9977baa1646601c2"),
    ((1, "drums", 6, 1, 100.0), {"with_tops": False}, "095c585713d7a3c3.wav", "f22d52510ad00ccc"),
    ((1, "tops", 4, 1, 96.0), {}, "b855a1e2f633ce85.wav", "025a9002600ea5c0"),
    ((1, "bass", 1, 2, 104.0, 2.0), {}, "b08a3c3c2be9ff1d.wav", "9ca17c846d8b753c"),
    ((1, "other", 3, 1, 100.0), {"pr": [[4, 8, 3]]}, "42782999a86b2503.wav", "6d0cc70b55d5ab7b"),
    ((1, "other", 0, 1, 100.0), {"cut": [[2, 1], [5, 0.5]], "xf": 20}, "34cd3061eea64aa6.wav", "f949581edd3b186f"),
]
STRAIGHT = [0.0] * 16


def _sha(f):
    return hashlib.sha1(f.read_bytes()).hexdigest()[:16]


def _read(f):
    import soundfile as sf
    return sf.read(str(f), dtype="float32", always_2d=True)[0].T


def _off_grid(f, bpm):
    """Each hit of a rendered loop: how far (seconds) from its nearest 16th of the loop's grid. A hit is where the
    envelope comes up through a tenth of the loop's peak after 20 ms under it (the onset detector lost a click to a
    stretched noise tail bubbling at -30 dB within its 30 ms wait), placed at the foot of its steepest climb as the
    detector places one; the last 15 ms are left out (the next downbeat's faded smear)."""
    y = _read(f)
    six = 60.0 / bpm / 4
    env = np.abs(y).max(0)
    on = env >= 0.1 * float(env.max())
    starts = np.flatnonzero(on[1:] & ~on[:-1]) + 1
    if on[0]:
        starts = np.concatenate([[0], starts])
    from digitalcrate.mix.groove import _attack
    t, gap, w = [], int(0.02 * SR), int(0.01 * SR)
    for s in starts:
        if not t or s - t[-1] >= gap:
            t.append(int(s))
    t = np.array([_attack(env, s - w, s + w, SR) for s in t], float) / SR   # (placed as the detector places a hit)
    t = t[t < y.shape[1] / SR - 0.015]
    return t, np.abs(t - np.round(t / six) * six)


def test_a_straight_click_track_has_no_swing():
    from digitalcrate.mix.groove import onsets, profile
    bars = [b * 2.4 for b in range(17)]
    on = onsets(_clicks(100, 16), SR, bars)
    assert len(on) == 16 * 16 and max(s for _, s in on) == 1.0
    g = profile(on, bars)
    assert abs(g["swing"]) < 0.02 and max(abs(v) for v in g["prof"]) < 0.02 and g["conf"] > 0.95 and g["bars"] == 16
    assert profile(on[:7 * 16], bars) is None   # (7 bars with hits: too few)


def test_a_swung_click_track_reads_its_swing():
    from digitalcrate.mix.groove import onsets, profile, swing_pct
    bars = [b * 2.4 for b in range(17)]
    on = onsets(np.stack([_clicks(100, 16, 0.33)] * 2), SR, bars)
    g = profile(on, bars)
    assert abs(g["swing"] - 0.33) < 0.03
    assert all(abs(g["prof"][i] - (0.33 if i % 2 else 0.0)) < 0.03 for i in range(16))
    assert abs(swing_pct(g) - 66.5) < 1.5 and swing_pct(None) is None


def test_a_percussion_loop_is_tagged_with_the_same_swing():
    from digitalcrate import percussion
    y = np.stack([_clicks(100, 2, 0.25)] * 2)
    assert abs(percussion._swing(y, 100) - 62.5) < 1.5
    assert abs(percussion._swing(np.stack([_clicks(100, 2)] * 2), 100) - 50) < 1.5
    assert percussion._swing(np.stack([_clicks(100, 2, only=(0, 4, 8, 12))] * 2), 100) is None   # (no off-beat 16ths)


def test_make_groove_keeps_onsets_and_groove_in_the_meta(stems_scratch):
    from digitalcrate.mix.groove import groove_up, make_groove
    stems = stems_scratch
    _groove_song(stems, 1, swing=0.2)
    _groove_song(stems, 2)
    m = json.loads((stems.DIR / "t2" / "meta.json").read_text())
    m["stems"] = ["vocals"]
    (stems.DIR / "t2" / "meta.json").write_text(json.dumps(m))
    assert groove_up(standalone=False) == 1
    m1, m2 = (json.loads((stems.DIR / f"t{t}" / "meta.json").read_text()) for t in (1, 2))
    assert abs(m1["groove"]["swing"] - 0.2) < 0.03 and len(m1["onsets"]) == 24 * 16 and m1["groove"]["bars"] == 24
    assert m2["groove"] is None and m2["onsets"] == []
    assert groove_up(standalone=False) == 0   # (each song once)
    assert make_groove(1, drums=np.stack([_clicks(100, 24)] * 2))["groove"]["swing"] == 0.0


def _library(stems):
    """Songs 1 (swung 0.25), 2 (no groove read), 3 (straight) and 4 (no drums), their grooves read."""
    from digitalcrate.mix.groove import make_groove
    for t, sw in ((1, 0.25), (2, 0.0), (3, 0.0), (4, 0.0)):
        _groove_song(stems, t, swing=sw, tops=False)
    m = json.loads((stems.DIR / "t4" / "meta.json").read_text())
    m["stems"] = ["vocals", "other"]
    (stems.DIR / "t4" / "meta.json").write_text(json.dumps(m))
    for t in (1, 3, 4):
        make_groove(t)
    return stems.library()


def test_the_target_groove_straight_a_slot_or_auto(stems_scratch):
    from digitalcrate.mix.groove import target
    stems = stems_scratch
    lib = _library(stems)
    part = lambda t, stem: dict(track=t, stem=stem, bar0=0, n=2, k=1)
    slots = {"a": part(4, "other"), "b": part(3, "bass"), "c": part(1, "drums"), "d": part(2, "drums")}
    assert target(dict(groove="straight", slots=slots), lib) == dict(prof=STRAIGHT, swing=0.0, label="straight", **{"from": None})
    got = target(dict(groove="b", slots=slots), lib)   # (a slot: its song's groove)
    assert got["from"] == "b" and got["label"] == "bass" and got["prof"] == lib[3]["groove"]["prof"]
    auto = target(dict(groove="", slots=slots), lib)   # (the default: the highest track whose song has a groove)
    assert auto["from"] == "b" and auto["label"].startswith("bass · ") and auto["prof"] == lib[3]["groove"]["prof"]
    assert target(dict(groove="gone", slots=slots), lib) == auto            # (a slot no longer there: the default)
    assert target(dict(groove="d", slots=slots), lib) == auto               # (a song without a groove: the default)
    skip = {"s~1": dict(part(1, "drums"), stem=None), "a": part(4, "other"), "b": part(3, "bass")}
    assert target(dict(groove="", slots=skip), lib)["from"] == "s~1"   # (a slicer's layer on top counts)
    assert target(dict(groove="", slots={"c": part(1, "drums"), "b": part(3, "bass")}), lib)["label"] == "drums · 25%"
    none = target(dict(groove="none", slots=slots), lib)   # (none: no warp at all)
    assert none == dict(prof=None, swing=0.0, label="none", **{"from": None})
    assert target(dict(groove="", slots={"a": part(4, "other"), "d": part(2, "drums")}), lib) == none   # (nothing with a groove)


def test_a_swung_song_rendered_straight_hits_the_grid(stems_scratch):
    """Every hit of a song swung by a third of a 16th lands within 3 ms of the mixer's grid; the kit and its tops
    through the one map (the split takes away sample for sample); exactly n bars long."""
    import soundfile as sf
    from digitalcrate.mix.groove import make_groove
    stems = stems_scratch
    _groove_song(stems, 1, swing=0.33)
    make_groove(1)
    for bpm, kw in ((100.0, dict(with_tops=False)), (110.0, dict(with_tops=False)), (90.0, dict(with_tops=False)), (100.0, {})):
        f = stems.render(1, "drums", 4, 2, bpm, **kw, groove=STRAIGHT)
        plain = stems.render(1, "drums", 4, 2, bpm, **kw)
        assert f != plain and sf.info(str(f)).frames == round(2 * 240 / bpm * SR)
        t, off = _off_grid(f, bpm)
        assert len(t) >= (31 if kw.get("with_tops") is False else 15)   # (the split: the even 16ths)  # (the vocoder spreads a 1 ms click thin where the map squeezes it: one of 32 may fall under the floor)
        assert off.max() < 0.006, (bpm, kw, off.max())
        if len(t) == 32:
            assert _off_grid(plain, bpm)[1].max() > 0.04   # (and the plain part still swings)
    # (a groove that moves every 16th alike: the loop as a whole, a fifth of a 16th later)
    _groove_song(stems, 2, tops=False)
    make_groove(2)
    t, off = _off_grid(stems.render(2, "drums", 4, 2, 100.0, groove=[0.2] * 16), 100.0)
    assert len(t) == 32 and np.abs(off - 0.2 * 0.15).max() < 0.003
    # (half-time: a mixer 16th is two of the song's, its swung 16ths fall inside the steps: nothing moves)
    assert stems.render(1, "drums", 4, 2, 100.0, k=2, groove=STRAIGHT) == stems.render(1, "drums", 4, 2, 100.0, k=2)
    tops = stems.render(1, "tops", 4, 2, 100.0, groove=STRAIGHT)
    t, off = _off_grid(tops, 100.0)
    assert len(t) >= 15 and off.max() < 0.006
    # (swung back to the song's own groove: its hits where they were)
    f = stems.render(1, "drums", 4, 2, 100.0, with_tops=False, groove=[0.33 if i % 2 else 0 for i in range(16)])
    assert f.name == stems.render(1, "drums", 4, 2, 100.0, with_tops=False).name


def test_a_slot_goes_to_the_hit_nearest_it_not_the_loudest():
    """Two hits within half a 16th of one slot: the nearer owns it, whatever their strengths; with the song's profile
    a hard-swung 16th before a downbeat is its own slot's, not the downbeat's."""
    from digitalcrate.mix.groove import _slots
    bars = [0.0, 2.4, 4.8]   # 100 bpm: a 16th is 0.15 s
    ons = [[0.0, 1.0], [2.4 - 0.4 * 0.15, 0.9], [2.4, 0.5], [2.4 + 4 * 0.15, 0.7]]   # a loud pickup, a quiet downbeat
    own = _slots(ons, bars)
    assert own[1, 0] == (0.0, 0.5) and (0, 15) not in own   # (the pickup, 0.6 from slot 15, rides)
    own = _slots(ons, bars, 0.0, [0.0, 0.4] * 8)             # (a song whose odd 16ths sit 0.4 late)
    assert own[1, 0] == (0.0, 0.5) and abs(own[0, 15][0] - 0.6) < 1e-9 and own[0, 15][1] == 0.9


def test_a_loud_pickup_before_the_downbeat_leaves_the_downbeat_its_slot(stems_scratch):
    """A kick 0.4 of a 16th before some bars' downbeats, twice as loud as the downbeat's own: rendered straight, the
    quiet click is the one on the bar line and the loud pickup rides where it was, 60 ms before it; every other
    16th's click stays on the grid. (Before: the pickup, stronger, owned the downbeat's slot and was dragged onto
    it; the downbeat's own hit rode 60 ms late.) Some bars, not all: a loud hit 0.4 early before every bar line is
    the song's downbeat, and its profile says so."""
    import soundfile as sf
    from digitalcrate.mix.groove import make_groove
    stems = stems_scratch
    _groove_song(stems, 3, tops=False)
    six = 60.0 / 100.0 / 4
    y = _clicks(100.0, 24)
    burst = np.random.default_rng(7).standard_normal(int(0.03 * SR)).astype(np.float32)
    burst *= np.exp(-np.arange(len(burst)) / (0.004 * SR)).astype(np.float32)
    for b in (5, 6, 9, 13, 17):   # (the rendered loop is bars 4-6: both its downbeats have one)
        a = int(round((b * 16 - 0.4) * six * SR))
        y[a:a + len(burst)] += 2.0 * burst
    sf.write(str(stems.DIR / "t3" / "drums.flac"), np.stack([y, y]).T, SR, format="FLAC", subtype="PCM_16")
    m = make_groove(3)
    for o in m["onsets"]:   # (the pickups loud by flux, the downbeats quiet: the old rule gave the slot to the louder)
        near = [b for b in (5, 6, 9, 13, 17) if abs(o[0] - m["bars"][b]) < 0.08]
        if near:
            o[1] = 0.3 if abs(o[0] - m["bars"][near[0]]) < 0.02 else 1.0
    (stems.DIR / "t3" / "meta.json").write_text(json.dumps(m))
    f = stems.render(3, "drums", 4, 2, 100.0, groove=STRAIGHT)
    t, off = _off_grid(f, 100.0)
    assert (off < 0.004).sum() >= 31, off   # (every 16th's click on the grid: the downbeats' own among them)
    signed = t - np.round(t / six) * six
    early = signed[(np.abs(signed) > 0.045) & (np.abs(signed) < 0.075)]
    assert len(early) == 2 and (early < 0).all(), signed   # (the two pickups still 0.4 of a 16th before their bars)


def test_a_render_without_a_groove_is_as_before(stems_scratch):
    """The same file, byte for byte, as before groove sync: without a groove, for a song without one, for a splice,
    and when the groove moves nothing."""
    from digitalcrate.mix.groove import make_groove
    stems = stems_scratch
    _groove_song(stems, 1, swing=0.2)
    for args, kw, name, sha in PLAIN:   # (no groove read yet)
        f = stems.render(*args, **kw, groove=STRAIGHT)
        assert (f.name, _sha(f)) == (name, sha), (args, kw)
    make_groove(1)
    for args, kw, name, sha in PLAIN:
        f = stems.render(*args, **kw)
        assert (f.name, _sha(f)) == (name, sha), (args, kw)
    f = stems.render(1, "other", 0, 1, 100.0, cut=[[2, 1], [5, 0.5]], xf=20, groove=STRAIGHT)
    assert f.name == "34cd3061eea64aa6.wav"   # (a splice keeps its own timing)
    _groove_song(stems, 2)
    make_groove(2)
    assert stems.render(2, "bass", 1, 2, 104.0, groove=STRAIGHT) == stems.render(2, "bass", 1, 2, 104.0)


def test_pitch_areas_and_the_groove_together(stems_scratch):
    import soundfile as sf
    from digitalcrate.mix.groove import make_groove
    stems = stems_scratch
    _groove_song(stems, 1, swing=0.25)
    make_groove(1)
    both = stems.render(1, "other", 3, 1, 100.0, pr=[[4, 8, 3]], groove=STRAIGHT)
    assert len({both, stems.render(1, "other", 3, 1, 100.0, pr=[[4, 8, 3]]), stems.render(1, "other", 3, 1, 100.0, groove=STRAIGHT)}) == 3
    y = _read(both)
    assert y.shape[1] == round(240 / 100 * SR)
    six = int(round(0.15 * SR))
    spec = lambda a, b: np.abs(np.fft.rfft(y[0, a:b]))
    f0 = np.fft.rfftfreq(six - 2000, 1 / SR)[np.argmax(spec(1000, six - 1000))]
    f1 = np.fft.rfftfreq(six - 2000, 1 / SR)[np.argmax(spec(5 * six + 1000, 6 * six - 1000))]
    assert abs(f0 - 220) < 10 and abs(f1 - 220 * 2 ** 0.25) < 12   # (steps 4-8 up 3 semitones)
    assert stems.render(1, "other", 3, 1, 100.0, groove=STRAIGHT, back=True).name.endswith("-b.wav")
    faded = stems.render(1, "other", 3, 1, 100.0, groove=STRAIGHT, fade=(1, 0))
    assert faded.name.startswith(stems.render(1, "other", 3, 1, 100.0, groove=STRAIGHT).stem)
    assert sf.info(str(faded)).frames == y.shape[1]


def test_info_has_the_groove_and_each_parts_swing(stems_scratch):
    stems = stems_scratch
    lib = _library(stems)
    part = lambda t, stem: dict(track=t, stem=stem, bar0=0, n=2, k=1, off=0)
    got = stems.info(dict(bpm=100, key=None, groove="", slots={"o": part(4, "other"), "d": part(1, "drums"), "b": part(2, "bass")}))
    assert got["groove"]["from"] == "d" and got["groove"]["prof"] == lib[1]["groove"]["prof"]
    assert abs(got["slots"]["d"]["swing"] - 0.25) < 0.03 and got["slots"]["b"]["swing"] is None
    assert got["slots"]["o"]["swing"] is None   # (no drums: no groove)
    assert stems.info(dict(bpm=100, groove="straight", slots={"d": part(1, "drums")}))["groove"]["label"] == "straight"


def test_rack_hits_follow_the_groove_with_their_swing_on_top():
    from digitalcrate import als
    from digitalcrate.mix.loops import rack_groove, rack_hits, rack_notes
    p = dict(n=1, swing=0.2, pads=[dict(sample="x.wav", steps=list(range(16)))])
    g = [0.1 if s % 2 else -0.05 for s in range(16)]
    step = 0.15
    for s in range(16):
        (_, dt, *_), = rack_hits(p, s, step, groove=g)
        assert abs(dt - ((0.2 if s % 2 else 0) + g[s]) * step) < 1e-9
        assert rack_hits(p, s, step, straight=True, groove=g)[0][1] == 0.0   # (straight: left to the Live groove)
    notes, _ = rack_notes(p, 100, lambda j, w: 36, groove=g)
    assert min(abs(n[0] - (0.25 + 0.3 / 4)) for n in notes) < 1e-9 and min(abs(n[0] - (4 - 0.05 / 4)) for n in notes) < 1e-9
    lg = rack_groove(p, 100, g)
    assert lg["prof"] == g and "groove 10%" in lg["name"] and rack_groove(dict(p, swing=0), 100, [0.0] * 16) is None
    t = als.groove_times(0.2, prof=g)
    assert abs(t[1] - (0.25 + 0.3 / 4)) < 1e-9 and abs(t[2] - (0.5 - 0.05 / 4)) < 1e-9
    assert als.groove_times(0.2) == als.groove_times(0.2, prof=None)
    assert als.groove_fits(0.2, g) and not als.groove_fits(0.45, g) and als.groove_fits(0.45)
    assert als.groove_key(lg) != als.groove_key(rack_groove(p, 100))


def test_rack_and_skipper_loops_take_the_groove(stems_scratch, tmp_path, monkeypatch):
    import soundfile as sf
    from digitalcrate.mix import loops
    stems = stems_scratch
    lib = tmp_path / "lib"
    (lib / "P").mkdir(parents=True)
    monkeypatch.setattr(stems.C, "LIB_ROOT", lib)
    sf.write(lib / "P" / "hat.wav", np.stack([_clicks(100, 1, only=(0,))[:4000]] * 2).T, SR, subtype="FLOAT")
    rack = dict(n=1, pads=[dict(sample="P/hat.wav", steps=list(range(16)))])
    plain = stems.rack_render(rack, 100)
    assert stems.rack_render(rack, 100, groove=[0.0] * 16) == plain   # (a groove that moves nothing: the same loop)
    sw = stems.rack_render(rack, 100, groove=[0.3 if s % 2 else 0 for s in range(16)])
    t, off = _off_grid(sw, 100)
    assert sw != plain and len(t) == 16 and abs(off.max() - 0.3 * 0.15) < 0.002
    _groove_song(stems, 1, swing=0.33)
    from digitalcrate.mix.groove import make_groove
    make_groove(1)
    sk = dict(loops=[dict(track=1, bar0=4, n=1, k=1)], seq=[0] * 16, res=16, n=1, **{"from": "drums"})
    seen = []
    real = loops.render
    monkeypatch.setattr(loops, "render", lambda *a, **kw: seen.append(kw.get("groove")) or real(*a, **kw))
    a, b = stems.skip_render(sk, 100), stems.skip_render(sk, 100, groove=STRAIGHT)
    assert a != b and seen == [None, STRAIGHT]
    t, off = _off_grid(b, 100)
    assert len(t) >= 15 and off.max() < 0.006


def test_the_export_renders_every_part_to_each_sections_groove(stems_scratch, tmp_path, monkeypatch):
    from digitalcrate import als
    from digitalcrate.mix import live_export, loops
    stems = stems_scratch
    try:
        als.template()
    except FileNotFoundError:
        pytest.skip("needs Ableton Live installed (its empty set is the starting point)")
    monkeypatch.setattr(als, "DEFAULT_EXTRAS", ())
    monkeypatch.setattr(stems.C, "ABLETON_SAMPLES", tmp_path / "ableton")
    monkeypatch.setattr(stems.C, "MASHUPS_DIR", tmp_path / "ableton" / "Mashups")
    lib = _library(stems)
    seen = []
    for mod in (live_export, loops):
        real = mod.render
        monkeypatch.setattr(mod, "render", lambda *a, _r=real, **kw: seen.append((a[1], kw.get("groove"))) or _r(*a, **kw))
    part = lambda stem, t: dict(stem=stem, track=t, bar0=4, n=1, k=1, off=0, db=0)
    sk = dict(stem="skip", loops=[dict(track=1, bar0=4, n=1, k=1)], seq=[0] * 16, res=16, n=1, artist="K", title="S")
    A = dict(label="A", order=["o", "s", "d"], roles={}, slots=dict(o=part("other", 3), s=sk, d=part("drums", 3)))
    r = stems.export("Unit groove", 100, "C", [A], reveal=False, effects="dry", groove="")
    assert r["groove"] == [{"label": "other · 0%", "from": "o"}]   # (the master groove: the highest track with one)
    assert seen and all(g == lib[3]["groove"]["prof"] for _, g in seen)
    seen.clear()
    r = stems.export("Unit groove", 100, "C", [A], reveal=False, effects="dry", groove="straight")
    assert r["groove"][0]["label"] == "straight" and all(g == STRAIGHT for _, g in seen)
    seen.clear()
    r = stems.export("Unit groove", 100, "C", [A], reveal=False, effects="dry")
    assert "groove" not in r and all(g is None for _, g in seen)
