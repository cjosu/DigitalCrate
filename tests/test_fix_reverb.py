"""The Live export's reverb against the mixer's: Hybrid Reverb's EQ section is a Butterworth (Calibration 1, EQ on
against EQ off), not the page's biquads, which left the reverb 1.8 to 2 dB short (Calibration 5). The export now
puts the mixer's filters in the response file and switches Hybrid's EQ off; and as Hybrid plays every file at the
same energy (Calibration 6: the filtered file +1.71 dB), the device's level takes the file's level (ir_level) out."""
import numpy as np
import pytest
from scipy.signal import butter, freqz

from digitalcrate import als, livecal, mixfx, stems

SR = 44100


def _live_ok():
    try:
        als.devices_ok()
        return True
    except (FileNotFoundError, OSError):
        return False


needs_live = pytest.mark.skipif(not _live_ok(), reason="needs Live's device presets")


def _spec(x, n):
    return np.fft.rfft(np.asarray(x, np.float64), n)


def test_the_filtered_file_is_the_mixers_reverb_bus():
    ir = stems.reverb_ir("plate", None, SR).astype(np.float64)
    h = mixfx.reverb_filtered(ir, SR).astype(np.float64)
    assert h.shape == (2, ir.shape[1] + 2048)
    n = 1 << 18
    z1 = np.exp(-2j * np.pi * np.arange(n // 2 + 1) / n)
    want = _spec(ir[0], n) * mixfx._resp(mixfx.biquad("highpass", SR, 180), z1) * mixfx._resp(mixfx.biquad("lowpass", SR, 9000), z1)
    assert np.max(np.abs(_spec(h[0], n) - want)) < 1e-4 * np.max(np.abs(want))
    # the mixer's whole reverb (send x 0.9 x filters x response) is the filtered file at send x 0.9
    m = 4 * SR
    _, wet = mixfx.responses(m, SR, 120.0, dict(send=1.0), ir)
    w = np.zeros(m); np.add.at(w, np.arange(h.shape[1]) % m, h[0])
    assert np.max(np.abs(wet[0] - mixfx.REVERB_WET * np.fft.rfft(w))) < 1e-4 * np.max(np.abs(wet[0]))


def _tail_db(H, G, sr=SR):
    """The click tail's level (10 ms on) of response H against G, dB."""
    a, b = np.fft.irfft(H), np.fft.irfft(G)
    k = int(0.01 * sr)
    return 10 * np.log10(np.sum(a[k:] ** 2) / np.sum(b[k:] ** 2))


def test_hybrids_own_eq_is_the_gap_and_the_file_closes_it():
    """By Hybrid's measured laws: all wet it plays its file x HR_WET, through Butterworth cuts when its EQ is on.
    With the plate, the old setting (EQ on, the file unfiltered) is about 1.8 dB under the mixer, as bounced in
    Calibration 5 (-1.81 dB); the new one (EQ off, the file filtered) matches."""
    ir = stems.reverb_ir("plate", None, SR).astype(np.float64)
    n = 4 * SR
    f = np.fft.rfftfreq(n, 1 / SR)
    _, want = mixfx.responses(n, SR, 120.0, dict(send=1 / mixfx.REVERB_WET), ir)   # the mixer's reverb, unit send
    bw = freqz(*butter(2, 180, "high", fs=SR), worN=f, fs=SR)[1] * freqz(*butter(2, 9000, "low", fs=SR), worN=f, fs=SR)[1]
    old = _spec(ir[0], n) * bw
    new = _spec(mixfx.reverb_filtered(ir, SR)[0], n)
    assert -2.1 < _tail_db(old, want[0]) < -1.5
    assert abs(_tail_db(new, want[0])) < 0.01


@needs_live
def test_convolver_switches_its_eq_off_unless_asked(tmp_path):
    ir = tmp_path / "ir.wav"
    import soundfile as sf
    sf.write(str(ir), np.zeros((100, 2), np.float32), SR)
    man = lambda d, k: d.find(k + "/Manual").get("Value")
    d = als.convolver(ir, tmp_path, 0.45)
    assert man(d, "Eq_On") == "false" and man(d, "Routing") == "3" and float(man(d, "DryWet")) == pytest.approx(als.reverb_wet(0.45)[0], abs=1e-6)
    e = als.convolver(ir, tmp_path, 0.45, eq=True)                              # (Calibrations 1 and 2, as bounced)
    assert man(e, "Eq_On") == "true" and (float(man(e, "Eq_LowBandFrequency")), float(man(e, "Eq_HighBandFrequency"))) == (180, 9000)
    t = next(t for t in livecal.plan2() if t["kind"] == "hybrid")
    (h,) = livecal._build2(t, ir, tmp_path, 0)
    assert man(h, "Eq_On") == "true"


def _hybrid_tail_db(h, wet, level):
    """The click's tail of a Hybrid Reverb set for `wet` at `level` and playing file h, by the measured laws (the knob,
    the file brought to level 1, x HR_WET), against the mixer's (wet x the same filtered response). dB"""
    w, dry = als.reverb_wet(wet, level)
    s_ = np.sin(w * np.pi / 2) ** 2
    return 20 * np.log10(np.sin(np.pi / 2 * s_) * als.HR_WET / als.ir_level(h) / dry / wet)


def test_hybrid_plays_every_file_at_one_energy():
    """Calibration 6 played the filtered plate at the unfiltered one's knob: +1.71 dB in every band, as bounced. With
    the file's level in the knob, 0. The level is per file: from about 1.1 to 1.7 dB down across the types."""
    for kind, decay, lo, hi in (("plate", None, 1.6, 1.85), ("room", None, 1.2, 1.5), ("hall", None, 1.0, 1.3), ("hall", 8.0, 1.0, 1.3)):
        h = mixfx.reverb_filtered(stems.reverb_ir(kind, decay, SR), SR)
        lv = als.ir_level(h)
        assert lo < -20 * np.log10(lv) < hi, (kind, decay, lv)
        assert lo < _hybrid_tail_db(h, 0.45, 1.0) < hi                       # (as Calibration 6 set it: +1.71 for the plate)
        assert abs(_hybrid_tail_db(h, 0.45, lv)) < 1e-9 and abs(_hybrid_tail_db(h, 0.9, lv)) < 1e-9
    assert als.ir_level(stems.reverb_ir("plate", None, SR)) == pytest.approx(1, abs=1e-5)   # (HR_WET's own file: level 1)


@needs_live
def test_the_export_carries_the_files_level(tmp_path):
    """series_makeup, the convolver's knob and the rack's reverb chain all read the same level from the file."""
    import soundfile as sf
    h = mixfx.reverb_filtered(stems.reverb_ir("plate", None, SR), SR)
    f = tmp_path / "Reverb plate filtered.wav"
    sf.write(str(f), h.T, SR, subtype="FLOAT")
    lv = als.ir_level(f)
    assert lv == pytest.approx(als.ir_level(h), rel=1e-6) and lv < 0.85
    rv = dict(ir=f, wet=0.45)
    assert als.series_makeup(None, rv) == pytest.approx(1 / als.reverb_wet(0.45, lv)[1])
    assert als.series_makeup(None, dict(rv, level=lv)) == als.series_makeup(None, rv)
    d = als.convolver(f, tmp_path, 0.45)
    assert float(d.find("DryWet/Manual").get("Value")) == pytest.approx(als.reverb_wet(0.45, lv)[0], abs=1e-6)
    rk = als.delay_reverb_rack(dict(note="1/8", feedback=0.35, amount=0.5), rv, tmp_path)
    vols = [float(b.find("MixerDevice/Volume/Manual").get("Value")) for b in rk.find("Branches")]
    assert vols == pytest.approx([1, 0.5, 0.45 * lv / als.HR_WET], abs=1e-5)
    assert als.ir_level(tmp_path / "missing.wav") == 1.0
