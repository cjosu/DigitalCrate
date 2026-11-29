"""A calibration set for the Live export's devices: what do Live's Delay, EQ Eight and Hybrid Reverb really do with
the values the exporter writes?

Nothing here can run Live, so the device mapping (als.mixer_eq, mixer_delay, convolver) rests on assumptions: the
Dry/Wet laws, what a synced-time index means, how Live plays an impulse response of ours. This writes one Live set
that measures them: a test signal (a click, then a sine sweep) through one device setting per track, each test in its
own stretch of the Arrangement, one after the other. You export the whole set once from Live; analyze() splits that
bounce by test and reports the gains, times and frequency responses.

    plan() -> the tests            write(dest=None) -> the .als (signal, impulse response and manifest.json beside it)
    analyze(wav, manifest) -> {test name: what was measured}
    python -m digitalcrate.livecal [folder]              python -m digitalcrate.livecal --analyze bounce.wav [manifest.json]
"""
import json
import sys
from pathlib import Path

import numpy as np

from . import config as C

BPM = 120.0
SLOT_BEATS = 32            # 8 bars: 16 s at 120
IMPULSE = 0.5              # one sample, at the slot's start
SWEEP_AT_BEATS = 8         # the sweep starts 2 bars in
SWEEP = (40.0, 16000.0, 1.0, 10 ** (-12 / 20))   # from Hz, to Hz, seconds, amplitude
POINTS = (50, 100, 200, 500, 1000, 2000, 4000, 5000, 8000, 12000)
REVERB = ("plate", None)   # the impulse response the reverb tests play: the mixer's plate at its own decay


def signal(sr=None):
    """The test signal, one slot long: a click, silence, a 1 s logarithmic sweep 2 bars in, silence. -> float32 (n,)"""
    sr = int(sr or C.SR)
    n = int(round(SLOT_BEATS * 60 / BPM * sr))
    y = np.zeros(n, np.float32)
    y[0] = IMPULSE
    f0, f1, T, amp = SWEEP
    t = np.arange(int(T * sr)) / sr
    k = np.log(f1 / f0)
    sw = amp * np.sin(2 * np.pi * f0 * T / k * (np.exp(t / T * k) - 1))
    fade = int(0.005 * sr)
    sw[:fade] *= np.linspace(0, 1, fade); sw[-fade:] *= np.linspace(1, 0, fade)
    a = int(round(SWEEP_AT_BEATS * 60 / BPM * sr))
    y[a:a + len(sw)] = sw
    return y


def plan():
    """The tests, in order: [{name, kind, device: None | "delay" | "eq" | "reverb", params: the values to write}].
    Delay params: sync (index), feedback, filter (bool), wet (Dry/Wet 0..1), mode (DryWetMode).
    EQ params: gains. Reverb params: wet (Dry/Wet 0..1), eq (its EQ section on)."""
    T = [dict(name="reference", kind="reference", device=None, params={})]
    for mode in (0, 1):
        for wet in (0.25, 0.5):
            T.append(dict(name=f"delay drywet {int(wet * 100)} mode {mode}", kind="drywet", device="delay",
                          params=dict(sync=3, feedback=0.0, filter=False, wet=wet, mode=mode)))
    for i in range(8):
        T.append(dict(name=f"delay time index {i}", kind="time", device="delay",
                      params=dict(sync=i, feedback=0.0, filter=False, wet=1.0, mode=0)))
    for fb in (0.5, 0.35):
        T.append(dict(name=f"delay feedback {int(fb * 100)}", kind="feedback", device="delay",
                      params=dict(sync=1, feedback=fb, filter=False, wet=1.0, mode=0)))
    for fb in (0.0, 0.5):
        T.append(dict(name=f"delay filter feedback {int(fb * 100)}", kind="filter", device="delay",
                      params=dict(sync=1, feedback=fb, filter=True, filter_hz=280.0, filter_width=8.0, wet=1.0, mode=0)))
    for g in (6.0, -6.0):
        T.append(dict(name=f"eq {g:+g} dB", kind="eq", device="eq", params=dict(gains=[g, g, g])))
    T.append(dict(name="reverb wet 100", kind="reverb", device="reverb", params=dict(wet=1.0, eq=True)))
    T.append(dict(name="reverb wet 50", kind="reverb", device="reverb", params=dict(wet=0.5, eq=True)))
    T.append(dict(name="reverb wet 100 eq off", kind="reverb", device="reverb", params=dict(wet=1.0, eq=False)))
    for k, t in enumerate(T):
        t["start_beat"], t["beats"] = k * SLOT_BEATS, SLOT_BEATS
    return T


def manifest(tests=None, sr=None, ir="Reverb plate.wav"):
    return dict(bpm=BPM, sr=int(sr or C.SR), slot_beats=SLOT_BEATS, impulse=IMPULSE, sweep_at_beats=SWEEP_AT_BEATS,
                sweep=dict(zip(("from_hz", "to_hz", "seconds", "amplitude"), SWEEP)), reverb=dict(type=REVERB[0], decay=REVERB[1], ir=ir),
                tests=tests or plan())


def _device(t, ir, dest):
    """A test's device as it goes in the set, and what was written. -> (element | None, {parameter: value})"""
    from . import als
    P = t["params"]
    if t["device"] == "delay":
        d = als.mixer_delay("1/8", P["feedback"], 0.0)
        for side in "LR":
            als._par(d, f"DelayLine_SyncedSixteenth{side}", int(P["sync"]))
        als._par(d, "Feedback", float(P["feedback"]))
        als._par(d, "Filter_On", bool(P["filter"]))
        if P["filter"]:
            als._par(d, "Filter_Frequency", P["filter_hz"]); als._par(d, "Filter_Bandwidth", P["filter_width"])
        als._par(d, "DryWet", float(P["wet"]))
        d.find("DryWetMode").set("Value", str(int(P["mode"])))
        keys = ("DelayLine_SyncL", "DelayLine_SyncedSixteenthL", "DelayLine_SyncedSixteenthR", "DelayLine_Link", "DelayLine_PingPong",
                "Feedback", "Filter_On", "Filter_Frequency", "Filter_Bandwidth", "DryWet")
        return d, dict({k: d.find(k + "/Manual").get("Value") for k in keys}, DryWetMode=d.find("DryWetMode").get("Value"))
    if t["device"] == "eq":
        d = als.mixer_eq(P["gains"])
        w = {f"Bands.{i}.{k}": d.find(f"Bands.{i}/ParameterA/{k}/Manual").get("Value") for i in range(3) for k in ("Mode", "Freq", "Gain", "Q")}
        return d, dict(w, AdaptiveQ=d.find("AdaptiveQ/Manual").get("Value"))
    if t["device"] == "reverb":
        d = als.convolver(ir, dest, 1.0)
        als._par(d, "DryWet", float(P["wet"]))
        als._par(d, "Eq_On", bool(P["eq"]))
        w = {k: d.find(k + "/Manual").get("Value") for k in (
            "DryWet", "Routing", "Send", "ConvoAlgoBlend", "PreDelay_Sync", "PreDelay_Time", "PreDelay_FeedbackTime", "StereoWidth", "Vintage",
            "BassMono", "Eq_On", "Eq_PreAlgo", "Eq_LowBandType", "Eq_LowBandFrequency", "Eq_LowBandGain", "Eq_LowBandSlope",
            "Eq_HighBandType", "Eq_HighBandFrequency", "Eq_HighBandGain", "Eq_HighBandSlope", "Eq_Peak1Gain", "Eq_Peak2Gain")}
        for k in ("Convolution_IrPostProcessingOn", "Convolution_IrAttackTime", "Convolution_IrDecayTime", "Convolution_IrSize"):
            w[k] = d.find(k).get("Value")  # (what could reshape the response: left as written here)
        return d, w
    return None, {}


def default_dest():
    return C.ABLETON_SAMPLES / "Mashups" / "_Calibration"


def write(dest=None):
    """Write the calibration set: <dest>/Calibration.als, the test signal, the impulse response and manifest.json.
    One track per test, its clip in its own 8 bars of the Arrangement, faders at 0 dB, the loop brace over it all.
    -> the .als"""
    import soundfile as sf
    from . import als, stems
    dest = Path(dest) if dest else default_dest()
    parts = dest / "Parts"
    parts.mkdir(parents=True, exist_ok=True)
    y = signal()
    sig = parts / "Calibration signal.wav"
    sf.write(str(sig), np.stack([y, y]).T, C.SR, subtype="FLOAT")
    ir = parts / "Reverb plate.wav"
    sf.write(str(ir), stems.reverb_ir(*REVERB).T, C.SR, subtype="FLOAT")
    tests = plan()
    tracks = []
    for k, t in enumerate(tests):
        d, written = _device(t, ir, dest)
        t["written"] = written
        tracks.append(dict(label=f"{k + 1:02d} {t['name']}", category=None, volume=1.0, mute=False, drums=False,
                           devices=[d] if d is not None else [],
                           clips=[dict(file=sig, start=t["start_beat"], end=t["start_beat"] + t["beats"], beats=SLOT_BEATS,
                                       gain=1.0, label=t["name"])]))
    out = als.write_mashup(dest, "Calibration", tracks, BPM, len(tests) * SLOT_BEATS,
                           [(t["start_beat"], t["name"]) for t in tests], scenes=None, arrangement=True)
    (dest / "manifest.json").write_text(json.dumps(manifest(tests, ir=str(ir.relative_to(dest))), indent=1))
    return out


# ---------------------------------------------------------------- reading the bounce

def _peak(x, at, half):
    """The largest sample (signed) within half samples of at. -> (position, value)"""
    a = max(0, int(at) - half)
    seg = x[a:int(at) + half + 1]
    if not len(seg):
        return int(at), 0.0
    i = int(np.argmax(np.abs(seg)))
    return a + i, float(seg[i])


def _response(seg, ref, sr, points=POINTS):
    """|seg's spectrum / ref's| in dB at a few frequencies (both the same length, each holding one click's answer)."""
    n = len(ref)
    S, R = np.fft.rfft(seg, n), np.fft.rfft(ref, n)
    out = {}
    for hz in points:
        k = int(round(hz * n / sr))
        out[str(hz)] = round(float(20 * np.log10(max(1e-9, abs(S[k])) / max(1e-9, abs(R[k])))), 2)
    return out


def _fit(out, want, max_lag):
    """Where and how loud `want` sits in `out`: the lag (samples, 0..max_lag) of the best match, the gain that fits it
    there, and how alike the two are at that lag (1 = the same shape). -> (lag, gain, correlation)"""
    n = len(want)
    m = n + max_lag
    o = np.zeros(m); o[:min(m, len(out))] = out[:m]
    cc = np.fft.irfft(np.fft.rfft(o, 2 * m) * np.conj(np.fft.rfft(want, 2 * m)), 2 * m)[:max_lag + 1]
    lag = int(np.argmax(np.abs(cc)))
    seg = o[lag:lag + n]
    ww = float(want @ want) or 1e-12
    gain = float(seg @ want) / ww
    corr = float(seg @ want) / (np.sqrt(float(seg @ seg) * ww) or 1e-12)
    return lag, gain, corr


def analyze(wav, man):
    """What Live did in each test, from the bounce of the calibration set.
    wav: the exported file (the whole loop brace, from bar 1). man: manifest.json's path, or its content with "dir"
    (the set's folder, for the impulse response). Gains are relative to the reference click; times are counted from
    where the reference click lands in its slot (so a constant delay in the export doesn't matter).
    -> {"reference": {...}, test name: {...}}"""
    import soundfile as sf
    from . import mixfx
    if not isinstance(man, dict):
        f = Path(man)
        man = dict(json.loads(f.read_text()), dir=str(f.parent))
    y, sr = sf.read(str(wav), dtype="float64", always_2d=True)
    x = y[:, 0]
    beat = 60.0 / man["bpm"] * sr
    slot = int(round(man["slot_beats"] * beat))
    six = beat / 4
    W = 8192
    segs = {t["name"]: x[int(round(t["start_beat"] * beat)):int(round(t["start_beat"] * beat)) + slot] for t in man["tests"]}
    ref = segs["reference"]
    p0, a0 = _peak(ref, 0, int(0.25 * sr))
    if abs(a0) < 1e-6:
        raise ValueError("no click found at the start of the bounce: was the whole set exported from bar 1?")
    lead = 64
    win = lambda seg, at: np.pad(seg, (lead, W))[int(at):int(at) + W]  # W samples from `lead` before `at`
    rwin = win(ref, p0)
    out = dict(reference=dict(click_at_samples=p0, click=round(a0, 5), gain_db=round(float(20 * np.log10(abs(a0) / man["impulse"])), 2), sr=sr))
    ir, echo_at = None, {}
    for t in man["tests"]:
        if t["kind"] == "reference":
            continue
        s, P, r = segs[t["name"]], t["params"], {}
        if len(s) < slot // 2:
            out[t["name"]] = dict(error="the bounce ends before this test")
            continue
        if t["kind"] in ("drywet", "time", "feedback", "filter"):
            _, dry = _peak(s, p0, 4)
            far, end = int(p0 + 0.4 * six), int(p0 + (man["sweep_at_beats"] - 1) * beat)  # (after the click, before the sweep)
            if t["kind"] == "filter":  # a filtered echo has no sharp peak: its time is the same setting's, unfiltered
                e1 = p0 + echo_at.get(int(P["sync"]), int(round(2 * six)))
                w1 = _peak(s, e1, 64)[1]
            else:
                e1, w1 = _peak(s, (far + end) // 2, (end - far) // 2)
                if t["kind"] == "time":
                    echo_at[int(P["sync"])] = e1 - p0
            r.update(dry_gain=round(dry / a0, 4), wet_gain=round(w1 / a0, 4), echo_sixteenths=round((e1 - p0) / six, 3),
                     echo_ms=round((e1 - p0) / sr * 1000, 2))
            if t["kind"] in ("feedback", "filter"):
                d = e1 - p0
                _, w2 = _peak(s, e1 + d, 64)
                _, w3 = _peak(s, e1 + 2 * d, 64)
                r.update(repeat_ratio=round(w2 / w1, 4) if abs(w1) > 1e-6 else None,
                         repeat_ratio_next=round(w3 / w2, 4) if abs(w2) > 1e-6 else None)
            if t["kind"] == "filter":
                d = e1 - p0
                r["first_echo_db"] = _response(win(s, e1), rwin, sr)
                r["second_echo_db"] = _response(win(s, e1 + d), rwin, sr)
        elif t["kind"] == "eq":
            r["response_db"] = _response(win(s, p0), rwin, sr)
        elif t["kind"] == "reverb":
            if ir is None:
                h, hsr = sf.read(str(Path(man.get("dir", ".")) / man["reverb"]["ir"]), dtype="float64", always_2d=True)
                if hsr != sr:
                    from scipy.signal import resample_poly
                    h = resample_poly(h, sr, hsr, axis=0)
                ir = h[:, 0]
            from scipy.signal import lfilter
            hp, lp = mixfx.biquad("highpass", sr, 180), mixfx.biquad("lowpass", sr, 9000)
            shaped = lfilter(lp[0] / lp[1][0], lp[1] / lp[1][0], lfilter(hp[0] / hp[1][0], hp[1] / hp[1][0], ir))
            _, dry = _peak(s, p0, 4)
            body = s[p0 + 8:]  # (past the click itself, when the dry sound is in)
            for nm, h in (("ir", ir), ("ir_filtered", shaped)):
                want = man["impulse"] * h[8:]
                lag, gain, corr = _fit(body, want, int(0.2 * sr))
                r[nm] = dict(gain=round(gain * man["impulse"] / abs(a0), 4), gain_db=round(float(20 * np.log10(max(1e-9, abs(gain * man["impulse"] / a0)))), 2),
                             lag_ms=round(lag / sr * 1000, 2), correlation=round(corr, 4))
            r["dry_gain"] = round(dry / a0, 4)
            tail = np.abs(s[p0:])
            r["rms_db"] = round(float(10 * np.log10(max(1e-12, float((s[p0 + 8:p0 + len(ir)] ** 2).sum())) / (a0 * a0))), 2)
            r["ours_rms_db"] = round(float(10 * np.log10(float((ir ** 2).sum()))), 2)
            last = np.nonzero(tail > 10 ** (-60 / 20) * max(tail.max(), 1e-9))[0]
            r["length_s"] = round(float(last[-1] / sr), 3) if len(last) else 0.0
            r["ours_length_s"] = round(len(ir) / sr, 3)
        out[t["name"]] = r
    return out


def main(argv=None):
    a = list(sys.argv[1:] if argv is None else argv)
    if a and a[0] == "--analyze":
        if len(a) < 2:
            raise SystemExit("usage: python -m digitalcrate.livecal --analyze bounce.wav [manifest.json]")
        man = a[2] if len(a) > 2 else default_dest() / "manifest.json"
        print(json.dumps(analyze(a[1], man), indent=1))
        return
    f = write(a[0] if a else None)
    print(f"calibration set: {f}\nmanifest: {f.parent / 'manifest.json'}")


if __name__ == "__main__":
    main()
