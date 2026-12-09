"""A track's own reverb (the page's p.rvb: room, decay, pre-delay, high cut), on the server: its rules, the rendered
effects and the Live export's response files."""

import numpy as np
import pytest
import soundfile as sf

from digitalcrate import als, mixfx
from digitalcrate.mix import core, live_export, strip


def test_settings_are_kept_as_the_page_keeps_them():
    assert core.rvb_clean(None) is None and core.rvb_clean({}) is None and core.rvb_clean([1]) is None
    # (the defaults are no setting: pre 0, high cut at the reverb's own 9 kHz; out of range is held to the range)
    assert core.rvb_clean(dict(pre=0, hc=9000)) is None and core.rvb_clean(dict(hc=20000, type="cave")) is None
    assert core.rvb_clean(dict(type="hall", decay=2.25, pre=42.4, hc=2999.6)) == dict(type="hall", decay=2.3, pre=42, hc=3000)
    assert core.rvb_clean(dict(decay=99, pre=-5, hc=10)) == dict(decay=6.0, hc=1000)
    # resolved against the mixer's: unset is the mixer's; a room without a decay takes its own
    assert core.rvb_res(None, "plate", 2.5) == ("plate", 2.5, 0.0, 9000.0)
    assert core.rvb_res(None, "room", None) == ("room", 0.7, 0.0, 9000.0)
    assert core.rvb_res(dict(type="hall"), "plate", 2.5) == ("hall", 3.2, 0.0, 9000.0)
    assert core.rvb_res(dict(decay=1.1, pre=30, hc=4000), "hall", 3.2) == ("hall", 1.1, 30.0, 4000.0)


def test_the_part_signature_is_unchanged_without_settings_of_its_own():
    p = dict(stem="other", track=2, bar0=4, n=4, rev=0.3)
    base = strip.part_sig(p)
    assert strip.part_sig(dict(p, rvb={})) == base and strip.part_sig(dict(p, rvb=dict(pre=0, hc=9000))) == base
    assert strip.part_sig(dict(p, rvb=dict(type="hall"))) != base
    assert strip.part_sig(dict(p, rvb=dict(type="hall"))) != strip.part_sig(dict(p, rvb=dict(type="room")))
    assert live_export._export_fx(dict(p, rvb=dict(type="hall"))) == dict(send=0.3, rvb=dict(type="hall"))
    assert live_export._export_fx(dict(p, rvb=dict(type="hall"), revOn=False)) == {}   # (no send: nothing of its own)
    assert live_export._export_fx(p) == dict(send=0.3)


def test_pre_delay_and_high_cut_in_the_render():
    """Pre-delay: the same response, later (silence first, as the page's makeIR). High cut: the reverb darker, its
    lows as they were, the dry sound untouched."""
    sr = 44100
    a, b = live_export.reverb_ir("plate", 1.8, sr), live_export.reverb_ir("plate", 1.8, sr, extra=50)
    off = int(np.floor(50 * sr / 1000))
    assert b.shape[1] == a.shape[1] + off and not b[:, :off].any() and np.array_equal(b[:, off:], a)
    n = sr
    x = np.random.default_rng(3).normal(size=(2, n)) * 0.1
    ir = live_export.reverb_ir("plate", 1.8, sr)
    plain = mixfx.channel(x, sr, 100, dict(send=0.5), ir) - x
    dark = mixfx.channel(x, sr, 100, dict(send=0.5, rvb=dict(hc=2000)), ir) - x
    assert np.array_equal(mixfx.channel(x, sr, 100, dict(send=0.5, rvb=dict(type="hall")), ir) - x, plain)   # (hc only acts on the filter)
    band = lambda y, lo, hi: float(np.sum(np.abs(np.fft.rfft(y, axis=1)[:, int(lo * y.shape[1] / sr):int(hi * y.shape[1] / sr)]) ** 2))
    assert band(dark, 5000, 9000) < 0.05 * band(plain, 5000, 9000)
    assert band(dark, 300, 600) == pytest.approx(band(plain, 300, 600), rel=0.05)
    # the ordered chain's reverb insert has it too
    order = mixfx.fx_order(["rev"])
    o_plain = mixfx.channel(x, sr, 100, dict(send=0.5, fxOrder=order), ir)
    o_dark = mixfx.channel(x, sr, 100, dict(send=0.5, rvb=dict(hc=2000), fxOrder=order), ir)
    assert band(o_dark - x, 5000, 9000) < 0.05 * band(o_plain - x, 5000, 9000)
    # the Live file: the mixer's filters and the high cut in it
    f = mixfx.reverb_filtered(ir, sr, hc=2000)
    assert band(f, 5000, 9000) < 0.05 * band(mixfx.reverb_filtered(ir, sr), 5000, 9000)
    assert np.array_equal(mixfx.reverb_filtered(ir, sr, hc=9000), mixfx.reverb_filtered(ir, sr))


def _files(ls):
    return {t.find("Name/EffectiveName").get("Value").split(" ")[0]:
            [c.find("SampleRef/FileRef/Path").get("Value") for c in t.find("DeviceChain/MainSequencer/ClipSlotList").iter("AudioClip")]
            for t in ls.find("Tracks") if t.tag == "AudioTrack"}


def test_rendered_export_bakes_each_tracks_own_reverb(tmp_path, monkeypatch, stems_scratch):
    from test_units import _mash_env, _live_set
    stems, _, (A, B, C) = _mash_env(stems_scratch, tmp_path, monkeypatch)
    dest = tmp_path / "ableton" / "Mashups" / "Unit rvb"
    A["slots"]["other"].update(rev=0.4)
    A["slots"]["drums"].update(rev=0.3)
    before = stems.export("Unit rvb", 100, "C", [A], reveal=False, effects="rendered", reverb=dict(type="plate", decay=1.8))
    fb = _files(_live_set(dest / before["als"]))
    A["slots"]["other"]["rvb"] = dict(type="hall", decay=2.0, pre=40, hc=3000)
    A["slots"]["drums"]["rvb"] = dict(pre=0, hc=9000)                       # (the defaults: no setting of its own)
    r = stems.export("Unit rvb", 100, "C", [A], reveal=False, effects="rendered", reverb=dict(type="plate", decay=1.8))
    fr = _files(_live_set(dest / r["als"]))
    assert fr["Drums"] == fb["Drums"] and fr["Other"] != fb["Other"]
    dry = _files(_live_set(dest / stems.export("Unit rvb", 100, "C", [A], reveal=False, effects="dry")["als"]))
    x, sr = sf.read(dry["Other"][0], dtype="float32", always_2d=True)
    y, _ = sf.read(fr["Other"][0], dtype="float32", always_2d=True)
    want = mixfx.channel(x.T, sr, 100, dict(send=0.4, rvb=dict(hc=3000)), live_export.reverb_ir("hall", 2.0, sr, extra=40))
    assert np.abs(y.T - want).max() < 1e-6


def test_live_export_plays_each_settings_own_response(tmp_path, monkeypatch, stems_scratch):
    """Live devices: a track with its own reverb plays a response file of its own in its Hybrid Reverb (its room,
    decay and pre-delay as the mixer makes them, its high cut filtered in), its Dry/Wet and make-up from that file's
    level as for the mixer's; a track without plays the mixer's file, as before; tracks with the same share one; the
    effects note says what is in the files."""
    from test_units import _mash_env, _live_set
    stems, _, (A, B, C) = _mash_env(stems_scratch, tmp_path, monkeypatch)
    try:
        als.devices_ok()
    except FileNotFoundError:
        pytest.skip("needs Live's default device presets")
    dest = tmp_path / "ableton" / "Mashups" / "Unit rvb live"
    A["slots"]["drums"].update(rev=0.3)
    A["slots"]["tops"].update(rev=0.2, rvb=dict(type="room", pre=30, hc=2500))
    A["slots"]["other"].update(rev=0.4, rvb=dict(type="room", pre=30, hc=2500))
    plain = stems.export("Unit rvb live", 100, "C", [dict(A, slots=dict(A["slots"], tops=dict(A["slots"]["tops"], rvb=None),
                                                                           other=dict(A["slots"]["other"], rvb=None)))],
                         reveal=False, reverb=dict(type="hall", decay=2.0))
    assert "note" not in plain["effects"] and len(list((dest / "Parts").glob("Reverb*.wav"))) == 1
    for f in (dest / "Parts").glob("Reverb*.wav"):
        f.unlink()
    r = stems.export("Unit rvb live", 100, "C", [A], reveal=False, reverb=dict(type="hall", decay=2.0))
    assert "own reverb" in r["effects"]["note"] and "not been checked against Live" in r["effects"]["note"]
    ls = _live_set(dest / r["als"])
    tr = {t.find("Name/EffectiveName").get("Value").split(" ")[0]: t for t in ls.find("Tracks") if t.tag == "AudioTrack"}
    hy = lambda k: next(d for d in tr[k].iter("Hybrid"))
    path = lambda k: hy(k).find("ImpulseResponseHandler/SampleSlot/Value/SampleRef/FileRef/Path").get("Value")
    man = lambda d, k: d.find(k + "/Manual").get("Value")
    assert path("Tops") == path("Other") != path("Drums")
    assert len(list((dest / "Parts").glob("Reverb*.wav"))) == 2
    y, sr = sf.read(path("Other"), dtype="float32")
    own = mixfx.reverb_filtered(live_export.reverb_ir("room", 0.7, 44100, extra=30), 44100, hc=2500)
    assert np.array_equal(y.T, own)
    y, _ = sf.read(path("Drums"), dtype="float32")
    assert np.array_equal(y.T, mixfx.reverb_filtered(live_export.reverb_ir("hall", 2.0), 44100))
    assert float(man(hy("Tops"), "PreDelay_Time")) == 0 and man(hy("Tops"), "Eq_On") == "false"   # (all of it in the file)
    lv = als.ir_level(own)
    assert abs(float(man(hy("Tops"), "DryWet")) - als.reverb_wet(0.9 * 0.2, lv)[0]) < 1e-5
    clip = next(tr["Tops"].iter("AudioClip"))
    assert abs(float(clip.find("SampleVolume").get("Value")) - 1 / als.reverb_wet(0.9 * 0.2, lv)[1]) < 1e-3
