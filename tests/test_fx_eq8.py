"""EQ Eight and ordered insert contracts, independent of browser UI."""
import gzip
import xml.etree.ElementTree as ET

import numpy as np
import pytest
import soundfile as sf

from digitalcrate import als, mixfx
from digitalcrate.mix import live_export, strip


def test_eight_bands_response_and_disabled_band():
    sr, n = 44100, 44100
    t = np.arange(n) / sr
    x = np.sin(2 * np.pi * 1000 * t)[None]
    b = [dict(type="peaking", hz=1000, gain=12, q=0.8, on=True)]
    y = mixfx.channel(x, sr, 100, dict(eq8=b))
    assert np.sqrt(np.mean(y ** 2) / np.mean(x ** 2)) == pytest.approx(10 ** (12 / 20), rel=1e-6)
    b[0]["on"] = False
    assert np.max(np.abs(mixfx.channel(x, sr, 100, dict(eq8=b)) - x)) < 1e-7
    assert len(mixfx.eq8_bands(b)) == 8
    assert mixfx.eq8_bands([dict(gain=99)])[0]["gain"] == 15


def test_migrated_legacy_bands_have_identical_response():
    sr, n = 44100, 22050
    x = np.random.default_rng(4).normal(size=(2, n)) * 0.1
    gains = [3, -4, -9]
    hz = mixfx.eq_lowpass_hz(gains[2])
    b = [dict(type=k, hz=f, gain=g, q=q, on=True) for k, f, g, q in
         [("lowshelf", 200, 3, 1), ("peaking", 1000, -4, 0.8), ("highshelf", 5000, -9, 1),
          ("lowpass", hz, 0, mixfx.EQ_LP_Q_DB), ("lowpass", hz, 0, mixfx.EQ_LP_Q_DB)]]
    assert np.max(np.abs(mixfx.channel(x, sr, 100, dict(eq=gains)) - mixfx.channel(x, sr, 100, dict(eq8=b)))) < 1e-7


def test_actual_order_changes_nonlinear_harmonics():
    sr, n = 44100, 44100
    x = (0.15 * np.sin(2 * np.pi * 440 * np.arange(n) / sr))[None]
    fx = dict(eq8=[dict(type="lowpass", hz=700, gain=0, q=-3.0103)], harm=dict(kind="drive", amount=1, up=True))
    a = mixfx.channel(x, sr, 100, dict(fx, fxOrder=["harm", "eq"]))
    b = mixfx.channel(x, sr, 100, dict(fx, fxOrder=["eq", "harm"]))
    assert np.sqrt(np.mean((a - b) ** 2)) > 0.02
    assert np.isfinite(a).all() and np.isfinite(b).all()


def test_eq8_and_order_survive_payload_and_affect_strip_identity():
    p = dict(track=1, bar0=0, n=4)
    q = dict(p, eq8=[dict(type="peaking", hz=400, gain=6, q=1)], fxOrder=["rev", "eq"])
    out = live_export._export_fx(q)
    assert out["eq8"][0]["gain"] == 6
    assert out["fxOrder"][:2] == ["rev", "eq"]
    assert strip.part_sig(p) != strip.part_sig(q)
    assert strip.part_sig(q) != strip.part_sig(dict(q, fxOrder=["eq", "rev"]))


@pytest.mark.parametrize("device", ["Spatial FX", "Duck"])
def test_ordered_render_rejects_active_unsupported_devices_before_writing(tmp_path, device):
    p = dict(track=1, stem="bass", fxOrder=list(mixfx.FX_ORDER))
    sec = dict(slots={"bass": p, "drums": dict(track=2, stem="drums")}, roles={"bass": "bass", "drums": "drums"}, duck={"bass": dict(on=device == "Duck")})
    breath = dict(v=2, on=False, tracks={"bass": dict(wall=0.5 if device == "Spatial FX" else 0)})
    with pytest.raises(ValueError, match=device):
        live_export.export("unsupported", 100, "C", [sec], effects="rendered", breath=breath, to=tmp_path / "test.als", reveal=False)
    assert list(tmp_path.iterdir()) == []


def test_native_eq8_and_insert_order(tmp_path):
    try:
        als.devices_ok(); als._rack_template()
    except (FileNotFoundError, OSError):
        pytest.skip("needs Live device presets")
    f = tmp_path / "loop.wav"
    sf.write(f, np.zeros((4410, 2)), 44100)
    eq = [dict(type="highpass", hz=80, gain=0, q=-3.0103, on=True),
          dict(type="peaking", hz=1000, gain=6, q=2, on=False)]
    tr = dict(label="Ordered", eq8=eq, fxOrder=["dly", "eq"], delay=dict(note="1/8", feedback=0.3, amount=0.4),
              clips=[dict(file=f, start=0, end=4, beats=4, scene=0)])
    path = als.write_mashup(tmp_path, "ordered", [tr], 100, 4)
    root = ET.parse(gzip.open(path)).getroot()
    devs = root.find("LiveSet/Tracks/AudioTrack/DeviceChain/DeviceChain/Devices")
    assert [d.tag for d in devs] == ["AudioEffectGroupDevice", "Eq8"]
    assert devs[0].find("UserName").get("Value") == "Delay insert"
    band = devs[1].find("Bands.0/ParameterA")
    assert float(band.find("Q/Manual").get("Value")) == pytest.approx(0.7071, rel=1e-4)
    assert band.find("Mode/Manual").get("Value") == "1"
    assert devs[1].find("Bands.1/ParameterA/IsOn/Manual").get("Value") == "false"


def test_saved_mix_and_snapshot_keep_eight_bands_and_order(stems_scratch):
    p = dict(sample="missing.wav", eq8=[dict(type="peaking", hz=750, gain=4, q=2, on=True)], fxOrder=["rev", "eq"])
    state = dict(bpm=100, slots={"shot": p}, snaps=[dict(slots={"shot": dict(p, fxOrder=["eq", "rev"])})])
    stems_scratch.save_mix("eight", state)
    assert stems_scratch.mixes("eight")[0]["state"] == state


def test_ordered_render_export_uses_current_bands_and_order(tmp_path, monkeypatch, stems_scratch):
    from test_units import _mash_env, _live_set
    stems, _, (a, _, _) = _mash_env(stems_scratch, tmp_path, monkeypatch)
    p = a["slots"]["other"]
    p.update(eq8=[dict(type="lowpass", hz=700, gain=0, q=-3.0103, on=True)], harm=0.7,
             fxOrder=["eq", "harm", "dly", "rev"], dly=0.2, rev=0.1)
    a["duck"] = {"other": dict(on=False)}
    dest = tmp_path / "ableton" / "Mashups" / "Ordered rendered"
    def file_of(result):
        root = _live_set(dest / result["als"])
        tr = next(t for t in root.find("Tracks") if t.tag == "AudioTrack" and t.find("Name/EffectiveName").get("Value").startswith("Other"))
        return tr.find("DeviceChain/MainSequencer/ClipSlotList").find(".//AudioClip/SampleRef/FileRef/Path").get("Value")
    dry = stems.export("Ordered rendered", 100, "C", [a], effects="dry", reveal=False)
    dry_file = file_of(dry)
    rendered = stems.export("Ordered rendered", 100, "C", [a], effects="rendered", reveal=False)
    rendered_file = file_of(rendered)
    x, sr = sf.read(dry_file, always_2d=True)
    y, _ = sf.read(rendered_file, always_2d=True)
    fx = live_export._export_fx(p)
    fx["harm"] = dict(amount=0.7, kind="drive", up=False)
    expected = mixfx.channel(x.T, sr, 100, fx, live_export.reverb_ir(sr=sr))
    assert np.max(np.abs(y.T - expected)) < 1e-6
    assert rendered_file != dry_file


def test_ordered_render_allows_duck_with_no_key_and_zero_depth(tmp_path, monkeypatch, stems_scratch):
    from test_units import _mash_env
    stems, _, (a, _, _) = _mash_env(stems_scratch, tmp_path, monkeypatch)
    a["slots"] = {"bass": a["slots"]["bass"]}
    a["slots"]["bass"]["fxOrder"] = list(mixfx.FX_ORDER)
    assert stems.export("No key", 100, "C", [a], effects="rendered", reveal=False)["effects"]["mode"] == "rendered"
