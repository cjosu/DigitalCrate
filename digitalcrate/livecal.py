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
    python -m digitalcrate.livecal --rack [folder]       the drum rack check (write_rack): a click and a small rack as
    python -m digitalcrate.livecal --rack-analyze bounce.wav [manifest rack.json]     baked MIDI, groove MIDI and audio
    python -m digitalcrate.livecal --cal4 [folder]       Calibration 4 (write_cal4): the Drum Sampler's level and
    python -m digitalcrate.livecal --cal4-analyze bounce.wav [manifest 4.json]        velocity laws, what else Cal 3 left
    python -m digitalcrate.livecal --fx [folder]         Calibration 7 (write_fx): the delay and reverb side by side,
    python -m digitalcrate.livecal --fx-analyze bounce.wav [manifest 7.json]          as the export writes them
    python -m digitalcrate.livecal --strip-analyze bounce.wav strip-render.wav set.als     the strip export ("as the
                                                         strip plays") bounced from Live, against the strip's render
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
        d = als.convolver(ir, dest, 1.0, eq=True)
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


def _deconv(seg, ref, sr, lo=45.0, hi=15000.0):
    """What a test did to a click, worked out from what it did to the reference slot's signal: seg's spectrum over
    ref's, inside the band the sweep covers, as a response in time (it wraps: what comes before 0 is at the end)."""
    n = len(ref)
    f = np.fft.rfftfreq(n, 1 / sr)
    X, Y = np.fft.rfft(ref), np.fft.rfft(seg, n)
    H = np.where((f >= lo) & (f <= hi), Y * np.conj(X) / (np.abs(X) ** 2 + 1e-12), 0)
    return np.fft.irfft(H, n)


def _sweep_gain(ref, man, sr):
    """How loud the reference slot's sweep came out, against how loud it was written (1 = as written)."""
    a = int(round(man["sweep_at_beats"] * 60.0 / man["bpm"] * sr))
    seg = ref[a:a + int(man["sweep"]["seconds"] * sr)]
    return float(np.abs(seg).max()) / man["sweep"]["amplitude"] if len(seg) else 0.0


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
    if man.get("version") == 2:
        return analyze2(wav, man)
    y, sr = sf.read(str(wav), dtype="float64", always_2d=True)
    x = y[:, 0]
    beat = 60.0 / man["bpm"] * sr
    slot = int(round(man["slot_beats"] * beat))
    six = beat / 4
    W = 8192
    segs = {t["name"]: x[int(round(t["start_beat"] * beat)):int(round(t["start_beat"] * beat)) + slot] for t in man["tests"]}
    ref = segs["reference"]
    p0, a0 = _peak(ref, 0, int(0.25 * sr))
    read_from = "click"
    if abs(a0) < 0.2 * man["impulse"] * max(1e-9, _sweep_gain(ref, man, sr)):
        # no click (Live fades a clip in, which takes its first sample away): every test's answer to a click is worked
        # out from its sweep instead, against the reference slot's sweep
        if not np.abs(ref).max() > 1e-6:
            raise ValueError("the bounce is silent where the reference test should be: was the whole set exported from bar 1?")
        read_from = "sweep"
        segs = {k: man["impulse"] * np.roll(_deconv(v, ref, sr), 64) for k, v in segs.items() if len(v) == len(ref)}
        ref = segs["reference"]
        p0, a0 = _peak(ref, 64, 32)
    lead = 64
    win = lambda seg, at: np.pad(seg, (lead, W))[int(at):int(at) + W]  # W samples from `lead` before `at`
    rwin = win(ref, p0)
    out = dict(reference=dict(click_at_samples=p0, click=round(a0, 5), gain_db=round(float(20 * np.log10(abs(a0) / man["impulse"])), 2), sr=sr,
                              read_from=read_from))
    ir, echo_at = None, {}
    for t in man["tests"]:
        if t["kind"] == "reference":
            continue
        s, P, r = segs.get(t["name"], np.zeros(0)), t["params"], {}
        if len(s) < slot // 2:
            out[t["name"]] = dict(error="the bounce ends before this test")
            continue
        if t["kind"] in ("drywet", "time", "feedback", "filter"):
            _, dry = _peak(s, p0, 4)
            far, end = int(p0 + 0.4 * six), int(p0 + (man["sweep_at_beats"] - 1) * beat)  # (after the click, before the sweep)
            if read_from == "sweep":
                end = int(p0 + 20 * six)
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


# ---------------------------------------------------------------- the second calibration set
# What the first left open, and everything the export doesn't carry yet: the Delay's filter, Hybrid Reverb's Dry/Wet
# and blend, stand-ins for the mixer's harmonics (Saturator) and octave (Roar), its glue and limiter (Compressor,
# Limiter), the bass duck (Multiband Dynamics or a Compressor keyed from the drums), and the structures they need
# (racks, a side-chain from another track, a group track, devices on Main). Most tests are one of a grid of settings;
# analyze2 ranks each grid by how far it is from the mixer's own sound for the same signal (mixfx), written beside
# the set as "expected" audio. Signals start a beat into their clip and the clips' Fade is off, so nothing depends on
# a clip's first samples.

LEAD_BEATS = 1
LEVELS = (-36, -30, -24, -18, -12, -6)                 # dB, the stepped tones
TONES = (80.0, 220.0)
TONE_S, TONE_GAP = 0.35, 0.05
DYN = ((-30, 0.5), (-12, 0.6), (-30, 0.6), (-6, 0.6), (-30, 0.6), (-1, 0.6), (-30, 0.6))   # (dB, seconds) of a 200 Hz tone
DYN_HZ = 200.0
DUCK_DBS = (3, 6, 9, 12)
BASS_HZ, BASS_HI = 70.0, 300.0
SLOTS = dict(sweep=8, levels=12, dyn=12, bass=12, key=12)   # beats


def _beats(b, sr):
    return int(round(b * 60 / BPM * sr))


def _tone(hz, db, secs, sr, fade=0.015):
    t = np.arange(int(secs * sr)) / sr
    y = 10 ** (db / 20) * np.sin(2 * np.pi * hz * t)
    f = int(fade * sr)
    y[:f] *= np.linspace(0, 1, f); y[-f:] *= np.linspace(1, 0, f)
    return y


def signals(sr=None):
    """The second set's test signals, each as long as its slot and starting a beat in. -> {name: float64 (n,)}
    sweep: the 1 s sine sweep. levels: 80 Hz then 220 Hz, each at six levels, then 60 + 90 Hz together.
    dyn: a 200 Hz tone stepping between quiet and loud. key: eight kick-like thumps, four loud then four quiet.
    bass: 70 Hz and 300 Hz held."""
    sr = int(sr or C.SR)
    lead = _beats(LEAD_BEATS, sr)
    out = {k: np.zeros(_beats(b, sr)) for k, b in SLOTS.items()}
    f0, f1, T, amp = SWEEP
    t = np.arange(int(T * sr)) / sr
    k = np.log(f1 / f0)
    sw = amp * np.sin(2 * np.pi * f0 * T / k * (np.exp(t / T * k) - 1))
    fd = int(0.005 * sr)
    sw[:fd] *= np.linspace(0, 1, fd); sw[-fd:] *= np.linspace(1, 0, fd)
    out["sweep"][lead:lead + len(sw)] = sw
    at = lead
    for hz in TONES:
        for db in LEVELS:
            y = _tone(hz, db, TONE_S, sr)
            out["levels"][at:at + len(y)] = y
            at += int((TONE_S + TONE_GAP) * sr)
    y = _tone(60.0, -12, 0.5, sr) + _tone(90.0, -12, 0.5, sr)
    out["levels"][at:at + len(y)] = y
    at = lead
    for db, secs in DYN:
        y = _tone(DYN_HZ, db, secs, sr, fade=0.002)
        out["dyn"][at:at + len(y)] = y
        at += len(y)
    tk = np.arange(int(0.15 * sr)) / sr
    kick = np.sin(2 * np.pi * 60 * tk) * np.exp(-tk / 0.06)
    for b in range(8):
        a = lead + _beats(b, sr)
        out["key"][a:a + len(kick)] += (0.5 if b < 4 else 0.125) * kick
    y = _tone(BASS_HZ, -12, 10 * 60 / BPM, sr, fade=0.05) + _tone(BASS_HI, -18, 10 * 60 / BPM, sr, fade=0.05)
    out["bass"][lead:lead + len(y)] = y
    return out


def level_windows(sr):
    """Where each stepped tone's steady middle is in the levels signal: [(Hz, dB, from sample, samples)], the window a
    whole number of cycles long."""
    out, at = [], _beats(LEAD_BEATS, sr)
    n = int(0.25 * sr)
    for hz in TONES:
        for db in LEVELS:
            out.append((hz, db, at + int(0.05 * sr), n))
            at += int((TONE_S + TONE_GAP) * sr)
    return out


def plan2():
    """The second set's tests, in order; the ones whose structure Live hasn't opened from us before (racks,
    side-chains, a group track) come last, marked risky. Each: {name, kind, grid, signal, beats, risky, params}."""
    T = []
    add = lambda name, kind, signal, params=None, grid=None, risky=False: T.append(
        dict(name=name, kind=kind, grid=grid, signal=signal, beats=SLOTS[signal], risky=risky, params=params or {}))
    add("reference sweep", "reference", "sweep")
    add("reference levels", "reference", "levels")
    add("reference dyn", "reference", "dyn")
    for hz in (200, 280, 400, 560, 800, 1100):
        for w in (7, 8, 9):
            add(f"delay filter {hz} Hz width {w}", "dfilt", "sweep", dict(hz=hz, width=w, feedback=0.0), grid="delay filter")
    for hz, w in ((280, 8), (560, 9)):
        add(f"delay filter {hz} Hz width {w} feedback 50", "dfilt", "sweep", dict(hz=hz, width=w, feedback=0.5))
    for w in (0.10, 0.25, 0.75, 0.90):
        add(f"reverb wet {int(w * 100)}", "hybrid", "sweep", dict(wet=w, blend=0.5))
    for b in (0.0, 0.25, 0.75, 1.0):
        add(f"reverb blend {int(b * 100)}", "hybrid", "sweep", dict(wet=1.0, blend=b))
    for kind in range(8):
        for drive in ((18, 24, 30) if kind in (0, 1, 3, 4) else (24,)):
            add(f"saturator type {kind} drive {drive}", "shaper", "levels", dict(device="saturator", type=kind, drive=drive),
                grid="saturator")
    for kind in range(12):
        for amount in ((0.25, 0.5, 1.0) if kind in (5, 6) else (0.5,)):
            add(f"roar type {kind} amount {int(amount * 100)}", "shaper", "levels", dict(device="roar", type=kind, amount=amount),
                grid="roar")
    for thr in (-18, -15, -12):
        for model in (0, 1):
            add(f"glue threshold {thr} {'rms' if model else 'peak'}", "dyn", "dyn",
                dict(device="compressor", threshold=thr, ratio=2.0, attack=30.0, release=250.0, knee=12.0, model=model), grid="glue")
    add("glue threshold -18 peak knee 6", "dyn", "dyn",
        dict(device="compressor", threshold=-18, ratio=2.0, attack=30.0, release=250.0, knee=6.0, model=0), grid="glue")
    add("limiter as a compressor", "dyn", "dyn",
        dict(device="compressor", threshold=-3, ratio=20.0, attack=1.0, release=100.0, knee=0.0, model=0), grid="limiter")
    add("limiter", "dyn", "dyn", dict(device="limiter", ceiling=-3.0, release=100.0), grid="limiter")
    add("master chain", "dyn", "dyn", dict(device="master"))
    for a in (0.3, 0.6, 1.0):
        add(f"harmonics rack {int(a * 100)}", "shaper", "levels", dict(device="rack", harm="drive", amount=a, type=1, drive=24), risky=True)
    for a in (0.5, 1.0):
        add(f"octave rack {int(a * 100)}", "shaper", "levels", dict(device="rack", harm="oct", amount=a, type=6, shaper_amount=0.5), risky=True)
    add("reference bass", "reference", "bass", risky=True)
    for thr in (-30, -24, -18):
        for ratio in (-0.5, -0.75, -1.0):
            add(f"duck multiband threshold {thr} ratio {ratio:g}", "duck", "bass",
                dict(device="multiband", threshold=thr, ratio=ratio, attack=10.0, release=100.0), grid="duck", risky=True)
    for rel in (50.0, 200.0):
        add(f"duck multiband threshold -24 ratio -0.75 release {rel:g}", "duck", "bass",
            dict(device="multiband", threshold=-24, ratio=-0.75, attack=10.0, release=rel), grid="duck", risky=True)
    for thr, ratio in ((-30, 2.0), (-24, 2.0), (-24, 4.0)):
        add(f"duck compressor threshold {thr} ratio {ratio:g}", "duck", "bass",
            dict(device="compressor", threshold=thr, ratio=ratio, attack=10.0, release=100.0, knee=6.0, sc_lowpass=100.0),
            grid="duck", risky=True)
    add("glue on a group", "dyn", "dyn", dict(device="group", threshold=-18, ratio=2.0, attack=30.0, release=250.0, knee=12.0, model=0),
        risky=True)
    return T


def _place(tests):
    at = 0
    for t in tests:
        t["start_beat"] = at
        at += t["beats"]
    return at


def expected(t, sig, sr, ir=None):
    """What the mixer itself (mixfx) makes of a test's signal, where it has a counterpart. -> array, {dB: array} for
    a duck test (one per depth), or None"""
    from . import mixfx
    P, x = t["params"], sig[t["signal"]]
    if t["kind"] == "dfilt":      # the echoes alone: the delay at amount 1, without the dry sound
        n = len(x)
        _, wet = mixfx.responses(n, sr, BPM, dict(delay=dict(note="1/8", feedback=P["feedback"], amount=1.0)))
        return np.fft.irfft(np.fft.rfft(x) * wet[0], n)
    if t["kind"] == "shaper":
        if P["device"] == "saturator":
            from scipy.signal import resample_poly
            return resample_poly(np.tanh(3 * np.clip(6 * resample_poly(x, 4, 1), -1, 1)), 1, 4)[:len(x)]
        if P["device"] == "roar":
            return np.abs(x)
        return x + P["amount"] * mixfx.harm_path(x, sr, P["harm"])
    if t["kind"] == "dyn":
        if P["device"] == "master":
            return mixfx.master(x, sr) / mixfx.MASTER_LEVEL   # (as the devices are written: without the mixer's own 0.9, the thresholds raised to match)
        return mixfx.compressor(x, sr, **(mixfx.LIMITER if t.get("grid") == "limiter" else mixfx.GLUE))[0]
    if t["kind"] == "duck":
        return {db: mixfx.duck(x, sig["key"], sr, db) for db in DUCK_DBS}
    return None


def _build2(t, ir, dest, key_index):
    """A test's devices for its track: a list of elements or functions of the tracks' ids (write_mashup's devices)."""
    from . import als
    P = t["params"]
    if t["kind"] == "dfilt":
        d = als.mixer_delay("1/8", P["feedback"], 0.0)
        als._par(d, "Filter_On", True); als._par(d, "Filter_Frequency", float(P["hz"])); als._par(d, "Filter_Bandwidth", float(P["width"]))
        als._par(d, "DryWet", 1.0)
        return [d]
    if t["kind"] == "hybrid":
        d = als.convolver(ir, dest, 1.0, eq=True)
        als._par(d, "DryWet", float(P["wet"])); als._par(d, "ConvoAlgoBlend", float(P["blend"]))
        return [d]
    shaper = lambda: als.saturator(P["type"], P["drive"]) if P.get("harm", "drive") == "drive" and P["device"] != "roar" \
        else als.roar(P["type"], P.get("shaper_amount", P.get("amount", 0.5)))
    if t["kind"] == "shaper":
        return [als.harmonics_rack(P["harm"], P["amount"], shaper(), level=1.0)] if P["device"] == "rack" else [shaper()]
    comp = lambda **kw: als.compressor(P["threshold"], P["ratio"], P["attack"], P["release"], P["knee"], P.get("model", 0), **kw)
    if t["kind"] == "dyn":
        if P["device"] == "master":
            return als.master_chain()
        if P["device"] == "limiter":
            return [als.limiter(P["ceiling"], P["release"])]
        return [] if P["device"] == "group" else [comp()]
    if t["kind"] == "duck":
        if P["device"] == "multiband":
            return [lambda ids: als.multiband_low(120.0, P["threshold"], P["ratio"], P["attack"], P["release"], sidechain=(ids[key_index], "Duck key"))]
        return [lambda ids: comp(sidechain=(ids[key_index], "Duck key"), sc_lowpass=P.get("sc_lowpass"))]
    return []


def _written(devs):
    """The values of every control of the devices put on a track, for the manifest."""
    out = []
    for d in devs:
        w = {"device": d.tag}
        for e in d.iter():
            m = e.find("Manual")
            if m is not None and e.find("LomId") is not None and e.tag not in ("On",) and "Modulation" not in e.tag and "Lfo" not in e.tag:
                w[e.tag if e.tag not in w else f"{e.tag}#{len(w)}"] = m.get("Value")
        out.append(w)
    return out


def default_dest2():
    return C.ABLETON_SAMPLES / "Mashups" / "_Calibration2"


def prepare2(dest):
    """The second set's audio, written without Live: the signals and the impulse response under Parts/, and the
    mixer's own version of every test that has one under Expected/. -> (signal files {name: path}, the impulse
    response's path, {test name: its expected file relative to dest, or {depth dB: file} for a duck test})"""
    import soundfile as sf
    from . import stems
    dest = Path(dest)
    parts, exp_dir = dest / "Parts", dest / "Expected"
    parts.mkdir(parents=True, exist_ok=True); exp_dir.mkdir(parents=True, exist_ok=True)
    sr = C.SR
    sig = signals(sr)
    files = {}
    for k, y in sig.items():
        files[k] = parts / f"Calibration {k}.wav"
        sf.write(str(files[k]), np.stack([y, y]).T, sr, subtype="FLOAT")
    ir = parts / "Reverb plate.wav"
    sf.write(str(ir), stems.reverb_ir(*REVERB).T, sr, subtype="FLOAT")
    exp = {}
    for t in plan2():
        e = expected(t, sig, sr)
        if e is None:
            continue
        names = {}
        for db, y in (e.items() if isinstance(e, dict) else [(None, e)]):
            f = exp_dir / (t["name"] + (f" {db} dB" if db is not None else "") + ".wav")
            sf.write(str(f), np.asarray(y, np.float32), sr, subtype="FLOAT")
            names[str(db)] = str(f.relative_to(dest))
        exp[t["name"]] = names["None"] if "None" in names else names
    return files, ir, exp


def manifest2(dest, variant, files, ir, exp):
    """A variant's tests placed one after the other, with their expected files, as its manifest's content."""
    dest = Path(dest)
    tests = [t for t in plan2() if variant == "full" or not t["risky"]]
    total = _place(tests)
    for t in tests:
        t["expected"] = exp.get(t["name"])
    return dict(version=2, variant=variant, bpm=BPM, sr=C.SR, total_beats=total, seconds=total * 60 / BPM, lead_beats=LEAD_BEATS,
                signals={k: str(Path(v).relative_to(dest)) for k, v in files.items()},
                reverb=dict(type=REVERB[0], decay=REVERB[1], ir=str(Path(ir).relative_to(dest))),
                duck_depths=list(DUCK_DBS), main_devices=variant == "full", tests=tests)


def write2(dest=None):
    """Write the second calibration set: "Calibration 2.als" (every test) and "Calibration 2 safe.als" (without the
    risky ones), each with its manifest ("manifest.json", "manifest safe.json"), the signals and impulse response
    under Parts/ and the mixer's own version of each test under Expected/. One track per test, each in its own
    stretch of the Arrangement at 120, faders at 0 dB (the duck tests' key track at its lowest: it is heard only by
    the side-chains). The full set also has two devices at rest on Main. -> the full set's path"""
    from . import als
    dest = Path(dest) if dest else default_dest2()
    files, ir, exp = prepare2(dest)
    out = None
    for variant in ("full", "safe"):
        man = manifest2(dest, variant, files, ir, exp)
        tests = man["tests"]
        tracks, groups = [], []
        ducks = [t for t in tests if t["kind"] == "duck" or (t["kind"] == "reference" and t["signal"] == "bass")]
        key_index = None
        for k, t in enumerate(tests):
            if t["signal"] == "bass" and key_index is None:   # the key track sits just before the first test that hears it
                key_index = len(tracks)
                tracks.append(dict(label="Duck key", category=None, volume=0.0004, mute=False, drums=True, devices=[],
                                   clips=[dict(file=files["key"], start=d["start_beat"], end=d["start_beat"] + d["beats"], beats=SLOTS["key"],
                                               gain=1.0, label="duck key", fade=False) for d in ducks]))
            devs = _build2(t, ir, dest, key_index)
            t["written"] = _written([d for d in devs if not callable(d)]) or ([dict(t["params"])] if devs else [])
            tr = dict(label=f"{k + 1:02d} {t['name']}", category=None, volume=1.0, mute=False, drums=False, devices=devs,
                      clips=[dict(file=files[t["signal"]], start=t["start_beat"], end=t["start_beat"] + t["beats"], beats=t["beats"],
                                  gain=1.0, label=t["name"], fade=False)])
            tracks.append(tr)
            if t["params"].get("device") == "group":
                P = t["params"]
                groups.append(dict(label="Glue group", devices=[als.compressor(P["threshold"], P["ratio"], P["attack"], P["release"], P["knee"], P["model"])]))
                t["written"] = _written(groups[-1]["devices"])
                tr["group"] = len(groups) - 1
                tracks.append(dict(label="group member 2 (silent)", category=None, volume=1.0, mute=False, drums=False, devices=[], clips=[],
                                   group=len(groups) - 1))
        main = dict(devices=[als.eq8([]), als.compressor(0.0, 1.0, 30.0, 250.0, 0.0)]) if variant == "full" else None   # (at rest: they change nothing)
        f = als.write_mashup(dest, "Calibration 2" if variant == "full" else "Calibration 2 safe", tracks, BPM, man["total_beats"],
                             [(t["start_beat"], t["name"]) for t in tests], scenes=None, arrangement=True, groups=groups, main=main)
        (dest / ("manifest.json" if variant == "full" else "manifest safe.json")).write_text(json.dumps(man, indent=1))
        out = out or f
    return out


# ---------------------------------------------------------------- reading the second bounce

def _amp(x, hz, sr):
    """The level of the sine at hz in x (x a whole number of its cycles long, or near enough). -> amplitude"""
    t = np.arange(len(x)) / sr
    return float(2 * abs(np.dot(x, np.exp(-2j * np.pi * hz * t))) / max(1, len(x)))


def harmonic_table(x, sr, n=5):
    """For each stepped tone of the levels signal: the levels (dB re full scale) of its first n harmonics in x.
    -> {"80 Hz -36 dB": [fundamental, 2nd, ...]}"""
    out = {}
    for hz, db, a, m in level_windows(sr):
        seg = x[a:a + m]
        out[f"{hz:g} Hz {db} dB"] = [round(20 * np.log10(max(1e-7, _amp(seg, hz * k, sr))), 2) for k in range(1, n + 1)] if len(seg) == m else None
    return out


def _table_distance(got, want, floor=-70.0):
    """How far two harmonic tables are apart once the best overall level difference is taken out: the RMS of the
    remaining differences in dB, over every harmonic that is above `floor` in either. -> (distance dB, level offset dB:
    how much louder `got` is)"""
    d = []
    for k, w in want.items():
        g = got.get(k)
        if not g or not w:
            continue
        d += [max(a, floor) - max(b, floor) for a, b in zip(g, w) if a > floor or b > floor]
    if not d:
        return None, None
    d = np.array(d)
    off = float(np.median(d))
    return round(float(np.sqrt(np.mean((d - off) ** 2))), 2), round(off, 2)


def _frames_db(x, sr, win=0.02, hop=0.01):
    w, h = int(win * sr), int(hop * sr)
    n = max(0, (len(x) - w) // h + 1)
    return np.array([10 * np.log10(max(1e-12, float(np.mean(x[i * h:i * h + w] ** 2)))) for i in range(n)])


def gain_curve(x, ref, sr):
    """The gain a device applied over time: x's level against ref's (the same signal without the device), in dB per
    10 ms, where ref is above -45 dB; elsewhere None. -> list"""
    a, b = _frames_db(x, sr), _frames_db(ref, sr)
    n = min(len(a), len(b))
    return [round(float(a[i] - b[i]), 2) if b[i] > -45 else None for i in range(n)]


def tone_curve(x, ref, hz, sr, cycles=3, hop=0.01):
    """The gain on one held tone over time: its level in x against ref, dB per 10 ms (None where ref has none)."""
    w, h = int(round(cycles * sr / hz)), int(hop * sr)
    out = []
    for i in range(0, min(len(x), len(ref)) - w, h):
        r = _amp(ref[i:i + w], hz, sr)
        out.append(round(float(20 * np.log10(max(1e-7, _amp(x[i:i + w], hz, sr)) / r)), 2) if r > 10 ** (-50 / 20) else None)
    return out


def _curve_distance(a, b):
    """RMS difference in dB between two gain curves, where both have a value. -> dB or None"""
    d = [x - y for x, y in zip(a, b) if x is not None and y is not None]
    return round(float(np.sqrt(np.mean(np.square(d)))), 2) if d else None


def _echo_response(h, at, sr, before=0.004, length=0.18):
    """The level of one echo at the ten frequencies, from a response in time (dB)."""
    n = len(h)
    a = int(at - before * sr)
    seg = np.take(h, np.arange(a, a + int(length * sr)), mode="wrap")
    S = np.fft.rfft(seg, n)
    return {str(hz): round(float(20 * np.log10(max(1e-9, abs(S[int(round(hz * n / sr))])))), 2) for hz in POINTS}


def _points_distance(a, b, floor=-40.0):
    d = [max(a[k], floor) - max(b[k], floor) for k in a if k in b]
    return round(float(np.sqrt(np.mean(np.square(d)))), 2) if d else None


def analyze2(wav, man):
    """What Live did in each test of the second calibration set, and for each grid of settings which came closest
    to the mixer.
    wav: the bounce (the whole loop brace from bar 1). man: the manifest's path (the one of the set that was bounced:
    "manifest.json" or "manifest safe.json"), or its content with "dir".

    Per test (measured, and "expected": the same from the mixer's own version of the test):
      delay filter: the first echo's level at ten frequencies (and the second's with feedback); distance = the RMS of
        the differences in dB over those frequencies (levels under -40 dB counted as -40).
      reverb: the dry sound's gain and the reverb's gain (against the mixer's response to the same signal).
      shapers and racks: the first five harmonics of each stepped tone; distance = the RMS difference in dB over all
        harmonics above -70 dB once the overall level difference ("level_offset_db", measured minus expected) is
        taken out.
      dynamics: the gain over time (dB per 10 ms) against the reference; distance = the RMS difference of the curves.
      duck: the gain on the bass's 70 Hz and 300 Hz tones over time; a distance for each depth (3, 6, 9, 12 dB).
    -> {"tests": {name: {...}}, "grids": {grid: [{name, distance, ...}, best first]}, "offset_samples", "notes"}"""
    import soundfile as sf
    if not isinstance(man, dict):
        f = Path(man)
        man = dict(json.loads(f.read_text()), dir=str(f.parent))
    base = Path(man.get("dir", "."))
    y, sr = sf.read(str(wav), dtype="float64", always_2d=True)
    x = y[:, 0]
    if sr != man["sr"]:
        from scipy.signal import resample_poly
        x = resample_poly(x, man["sr"], sr)
        sr = man["sr"]
    load = lambda rel: sf.read(str(base / rel), dtype="float64", always_2d=True)[0][:, 0]
    sig = {k: load(v) for k, v in man["signals"].items()}
    beat = 60.0 / man["bpm"] * sr
    tests = {t["name"]: t for t in man["tests"]}
    # a constant delay in the bounce: where the reference sweep sits against the signal as written
    r0 = tests["reference sweep"]
    a0 = int(round(r0["start_beat"] * beat))
    n0 = len(sig["sweep"])
    seg0 = np.zeros(n0 + 4096); seg0[:max(0, min(len(seg0), len(x) - a0))] = x[a0:a0 + len(seg0)]
    cc = np.fft.irfft(np.fft.rfft(seg0, 2 * len(seg0)) * np.conj(np.fft.rfft(sig["sweep"], 2 * len(seg0))), 2 * len(seg0))[:4096]
    off = int(np.argmax(np.abs(cc)))
    if float(np.abs(seg0).max()) < 1e-5:
        raise ValueError("the bounce is silent where the first test should be: was the whole set exported from bar 1?")

    def seg(t):
        a = int(round(t["start_beat"] * beat)) + off
        n = len(sig[t["signal"]])
        s = np.zeros(n)
        got = x[a:a + n]
        s[:len(got)] = got
        return s, len(got) >= n * 0.9

    refs = {t["signal"]: seg(t)[0] for t in man["tests"] if t["kind"] == "reference"}
    lead = int(round(man["lead_beats"] * beat))
    six = beat / 4
    out, grids = {}, {}
    ref_gain = float(np.abs(refs["sweep"]).max() / max(1e-9, np.abs(sig["sweep"]).max()))
    h_ref = _deconv(refs["sweep"], sig["sweep"], sr)
    p_ref = float(np.abs(h_ref).max())
    ir_exp = None
    for t in man["tests"]:
        s, whole = seg(t)
        P, r = t["params"], {}
        if not whole:
            out[t["name"]] = dict(error="the bounce ends before this test")
            continue
        exp = t.get("expected")
        if t["kind"] == "reference":
            ref = sig[t["signal"]]
            r["gain_db"] = round(float(20 * np.log10(max(1e-9, np.abs(s).max()) / max(1e-9, np.abs(ref).max()))), 2)
        elif t["kind"] == "dfilt":
            h = _deconv(s, refs["sweep"], sr)
            e = _deconv(load(exp), sig["sweep"], sr)
            d = int(round(2 * six))
            r["first_echo_db"], r["expected_first_echo_db"] = _echo_response(h, d, sr), _echo_response(e, d, sr)
            r["distance"] = _points_distance(r["first_echo_db"], r["expected_first_echo_db"])
            if P["feedback"]:
                r["second_echo_db"], r["expected_second_echo_db"] = _echo_response(h, 2 * d, sr), _echo_response(e, 2 * d, sr)
        elif t["kind"] == "hybrid":
            h = _deconv(s, refs["sweep"], sr)
            if ir_exp is None:
                g = load(man["reverb"]["ir"])
                wetsig = np.convolve(sig["sweep"], g)[:n0]
                ir_exp = _deconv(wetsig, sig["sweep"], sr)
            k = int(0.005 * sr)
            m = int(1.5 * sr)
            r["dry_gain"] = round(float(h[int(np.argmax(np.abs(h[:k])))] / p_ref * (1 if np.abs(h[:k]).max() > 0.02 * p_ref else 0)), 4)
            lag, gain, like = _fit(h[k:], ir_exp[k:k + m], int(0.05 * sr))   # (a noise-like response only matches at its exact place)
            r["wet_gain"], r["likeness"], r["wet_lag_ms"] = round(gain, 4), round(like, 4), round(lag / sr * 1000, 2)
            r["wet_rms_db"] = round(float(10 * np.log10(max(1e-12, float((h[k:k + m] ** 2).sum())) / max(1e-12, float((ir_exp[k:k + m] ** 2).sum())))), 2)
        elif t["kind"] == "shaper":
            r["harmonics_db"] = harmonic_table(s, sr)
            if exp:
                r["expected_harmonics_db"] = harmonic_table(load(exp), sr)
                r["distance"], r["level_offset_db"] = _table_distance(r["harmonics_db"], r["expected_harmonics_db"])
        elif t["kind"] == "dyn":
            r["gain_db"] = gain_curve(s, refs["dyn"], sr)
            if exp:
                from . import mixfx
                e = load(exp)
                late = int(mixfx.LOOKAHEAD * sr)                           # (the mixer's compressor answers 6 ms late)
                r["expected_gain_db"] = gain_curve(np.concatenate([e[late:], np.zeros(late)]), sig["dyn"], sr)
                r["distance"] = _curve_distance(r["gain_db"], r["expected_gain_db"])
            vals = [v for v in r["gain_db"] if v is not None]
            r["most_reduction_db"] = round(float(min(vals)), 2) if vals else None
        elif t["kind"] == "duck":
            bref = refs.get("bass", sig["bass"])
            r["gain_70_db"], r["gain_300_db"] = tone_curve(s, bref, BASS_HZ, sr), tone_curve(s, bref, BASS_HI, sr)
            vals = [v for v in r["gain_70_db"] if v is not None]
            r["most_reduction_db"] = round(float(min(vals)), 2) if vals else None
            r["distance"] = {}
            for db, rel in (exp or {}).items():
                e = load(rel)
                lo, hi = tone_curve(e, sig["bass"], BASS_HZ, sr), tone_curve(e, sig["bass"], BASS_HI, sr)
                a, b = _curve_distance(r["gain_70_db"], lo), _curve_distance(r["gain_300_db"], hi)
                r["distance"][db] = round(float(np.sqrt((a * a + b * b) / 2)), 2) if a is not None and b is not None else None
        out[t["name"]] = r
        if t.get("grid") and r.get("distance") is not None:
            grids.setdefault(t["grid"], []).append(dict(name=t["name"], params=P, distance=r["distance"],
                                                         **({"level_offset_db": r["level_offset_db"]} if "level_offset_db" in r else {})))
    ranked = {}
    for gname, rows in grids.items():
        if gname == "duck":
            for db in man.get("duck_depths", DUCK_DBS):
                rs = sorted((dict(r, distance=r["distance"].get(str(db))) for r in rows if r["distance"].get(str(db)) is not None),
                            key=lambda r: r["distance"])
                ranked[f"duck {db} dB"] = rs
        else:
            ranked[gname] = sorted(rows, key=lambda r: r["distance"])
    return dict(tests=out, grids=ranked, winners={k: v[0]["name"] for k, v in ranked.items() if v}, offset_samples=off,
                reference_gain=round(ref_gain, 4),
                notes="distances are in dB (see analyze2); a grid's first entry is the setting closest to the mixer")


# ---------------------------------------------------------------- the drum rack check: MIDI against rendered audio
# The export writes a drum rack as a Drum Rack with MIDI clips (stems.export racks="midi": the timing in the notes) or
# with the notes on the grid and the swing and humanize in a groove (racks="groove"); nothing here can open either in
# Live. This set answers both in one bounce, every test in its own stretch of the Arrangement, phase-aligned:
#   timing: a single click-like pad playing every 16th of a bar at swing 0, a middle and a high swing, each as the
#     baked MIDI, the groove MIDI at Timing 100%, and rendered audio (the reference); the groove at Timing 50% too;
#   humanize: every 8th over 8 bars (64 hits) with the groove's Random at three settings, and the mixer's own humanize
#     at the amounts those settings are taken to match (als.groove_random), rendered as audio;
#   the rack: one small rack (4 pads: a trim, tune, decay, take, choke group, softer hits, a flam, swing, a Delay) as
#     baked MIDI, as groove MIDI, and rendered as audio (the make-up in the clip's gain).
# analyze_rack reads a bounce: each click's time against where the mixer puts it, the Timing law, Random against
# spread, and the rack's levels and likeness.

RACK_LEAD = 4      # beats before the first test
RACK_REPS = 8      # times round the rack's pattern in each of its stretches
RACK_GAP = 8       # beats after each rack stretch (for the echoes to die away)
CLICK_GAP = 4      # beats after each click stretch
SWINGS = (0.0, 0.3, 0.6)          # the timing tests: none, a middle and the page's highest swing
TIMING_HALF = (0.3, 0.6)          # the swings also played at the groove's Timing 50%
HUMANS = (0.25, 0.5, 1.0)         # the humanize tests: the mixer's amounts (and Random at als.groove_random of each)
TIMING_BARS = 2                   # a timing test: 32 sixteenths
RANDOM_BARS = 8                   # a humanize test: 64 eighths, every one seeded apart


def click_signal(sr=None):
    """A click the time of whose peak can be read to a few microseconds: a 9-sample half-sine, then 20 ms of silence
    (no fade: it starts from nothing). -> stereo float32 (2, n)"""
    sr = int(sr or C.SR)
    y = np.zeros(int(0.02 * sr), np.float32)
    y[2:11] = 0.9 * np.sin(np.pi * np.arange(1, 10) / 10)
    return np.stack([y, y])


def click_peak(y):
    """The time of a click's peak in samples, refined between samples (a parabola through the top three)."""
    y = np.abs(np.asarray(y, np.float64))
    i = int(np.argmax(y))
    if 0 < i < len(y) - 1:
        a, b, c = y[i - 1], y[i], y[i + 1]
        d = a - 2 * b + c
        return i + (0.5 * (a - c) / d if d else 0.0)
    return float(i)


def rack_signals(sr=None, seed=7):
    """Four synthetic drum hits, a second take of the hat (its hit 10 ms in) and the click.
    -> {file name: stereo float32 (2, n)}"""
    sr = int(sr or C.SR)
    rng = np.random.default_rng(seed)
    t = lambda s: np.arange(int(s * sr)) / sr
    k = t(0.35); kick = 0.8 * np.sin(2 * np.pi * (50 + 80 * np.exp(-k / 0.03)) * k) * np.exp(-k / 0.12)
    s_ = t(0.25); snare = (0.4 * np.sin(2 * np.pi * 190 * s_) + 0.35 * rng.standard_normal(len(s_))) * np.exp(-s_ / 0.06)
    h = t(0.12); hat = 0.3 * np.diff(rng.standard_normal(len(h) + 1)) * np.exp(-h / 0.025)
    h2 = np.concatenate([np.zeros(int(0.01 * sr)), 0.25 * np.diff(rng.standard_normal(len(h) + 1)) * np.exp(-h / 0.04)])
    c = t(0.2); clap = 0.3 * rng.standard_normal(len(c)) * (np.exp(-c / 0.05) + 0.6 * np.exp(-np.abs(c - 0.012) / 0.003))
    out = {}
    for name, y in (("kick", kick), ("snare", snare), ("hat", hat), ("hat take", h2), ("clap", clap)):
        y = y.astype(np.float32)
        y[:int(0.002 * sr)] *= np.linspace(0, 1, int(0.002 * sr), dtype=np.float32)
        out[f"{name}.wav"] = np.stack([y, y])
    out["click.wav"] = click_signal(sr)
    return out


def rack_plan():
    """The rack: 4 pads (a trim and a tune on the snare, a decay and a take on the hat, a choke group, softer hits),
    swing, a flam, and a delay as its effect."""
    return dict(stem="rack", n=1, every=1, swing=0.25, human=0, seed=1, db=0, dly=0.25, dt="1/8", fb=0.35, pads=[
        dict(sample="kick.wav", kind="kick", steps=[0, 6, 8], vel={"6": 0.6}, db=0),
        dict(sample="snare.wav", kind="snare", steps=[4, 12], flam=[12], tune=-2, start=0.002, end=0.2, db=-2),
        dict(sample="hat.wav", kind="hat", steps=[2, 6, 10, 14], vel={"6": 0.5}, takes=["hat take.wav"], decay=0.06, choke=1, db=-4),
        dict(sample="clap.wav", kind="clap", steps=[3, 11], choke=1, db=-6)])


def click_rack(swing=0.0, human=0.0, bars=1, every=1):
    """The click on a pad of its own: every 16th (every=2: every 8th) of a pattern `bars` long, at full strength."""
    return dict(stem="rack", n=bars, every=1, swing=swing, human=human, seed=11, db=0,
                pads=[dict(sample="click.wav", kind="click", steps=list(range(0, 16 * bars, every)), db=0)])


def rack_tests():
    """The tests, in order: {name, kind (timing, random or rack), form (baked, groove or audio), rack (its pattern),
    groove (None, or als.groove's {name, swing, timing, random}), bars (how long it plays, in bars)}."""
    from . import als, stems
    out = []
    for s in SWINGS:
        r = click_rack(s)
        g = stems.rack_groove(r, BPM)
        out += [dict(name=f"swing {round(s * 100)} baked", kind="timing", form="baked", rack=r, groove=None, bars=TIMING_BARS),
                dict(name=f"swing {round(s * 100)} groove", kind="timing", form="groove", rack=r, groove=g, bars=TIMING_BARS),
                dict(name=f"swing {round(s * 100)} audio", kind="timing", form="audio", rack=r, groove=None, bars=TIMING_BARS)]
        if s in TIMING_HALF:
            out.append(dict(name=f"swing {round(s * 100)} groove timing 50", kind="timing", form="groove", rack=r,
                            groove=dict(g, name=g["name"] + " timing 50%", timing=50.0), bars=TIMING_BARS))
    for h in HUMANS:
        rnd = als.groove_random(h, BPM)
        out.append(dict(name=f"random {rnd:g}", kind="random", form="groove", rack=click_rack(0, 0, RANDOM_BARS, 2), human=h,
                        groove=dict(name=f"DigitalCrate random {rnd:g}%", swing=0.0, timing=100.0, random=rnd), bars=RANDOM_BARS))
    for h in HUMANS:
        out.append(dict(name=f"humanize {round(h * 100)} audio", kind="random", form="audio", rack=click_rack(0, h, RANDOM_BARS, 2),
                        human=h, groove=None, bars=RANDOM_BARS))
    rk = rack_plan()
    for form in ("baked", "groove", "audio"):
        out.append(dict(name=f"rack {form}", kind="rack", form=form, rack=rk, groove=stems.rack_groove(rk, BPM) if form == "groove" else None,
                        bars=None))
    return out


def default_dest3():
    return C.ABLETON_SAMPLES / "Mashups" / "_Calibration3"


def _hits(rack, start, beats, bpm, sr):
    """Where the mixer puts each hit of a rack over [start, start + beats) (stems.rack_hits), and the grid step each
    one is on: -> [(seconds from the set's start, grid seconds, 16th within the bar, grace)]"""
    from . import stems
    step = 60.0 / bpm / 4
    out = []
    for k in range(int(round(beats * 4))):
        for j, dt, v, w, grace in stems.rack_hits(rack, k, step):
            t0 = start * 60 / bpm + k * step
            out.append((t0 + dt, t0, k % 16, bool(grace)))
    return sorted(out)


def write_rack(dest=None):
    """Write the drum rack check, "Calibration 3.als" (rack_tests): six tracks, Click baked, Click groove, Click
    audio, Rack baked, Rack groove, Rack audio, each test in its own stretch starting on a bar with its pattern's
    first step (the clip's loop starts there), a locator at each; the grooves in the set's Groove Pool; the samples under Samples/ (the Drum Racks play
    copies under Parts/, as the export does) and "manifest rack.json" with every test's stretch, settings, groove and
    where the mixer puts each hit. -> the set's path"""
    import soundfile as sf
    from . import als, stems
    dest = Path(dest) if dest else default_dest3()
    samples, parts = dest / "Samples", dest / "Parts"
    samples.mkdir(parents=True, exist_ok=True); parts.mkdir(parents=True, exist_ok=True)
    for name, y in rack_signals().items():
        sf.write(str(samples / name), y.T, C.SR, subtype="FLOAT")
    regs = {}

    def pads_for(rack, key):
        reg = regs.setdefault(key, dict(pads=[], keys={}, names=set(), seen={}))
        return stems._rack_pads_midi(rack, reg, parts, root=samples)

    tracks = {k: dict(label=k, category="Percussion", volume=1.0, mute=False, drums=True, clips=[])
              for k in ("Click baked", "Click groove", "Click audio", "Rack baked", "Rack groove", "Rack audio")}
    rk = rack_plan()
    delay = dict(note=rk["dt"], feedback=rk["fb"], amount=rk["dly"])
    makeup = 1 + rk["dly"]
    for k in ("Rack baked", "Rack groove", "Rack audio"):
        tracks[k]["delay"] = delay
    tests, at, locators = [], float(RACK_LEAD), []
    for t in rack_tests():
        rack = t["rack"]
        L = 4.0 * max(1, int(rack.get("n") or 1)) * stems.rack_passes(rack)
        span = L * RACK_REPS if t["kind"] == "rack" else 4.0 * t["bars"]
        start = float(np.ceil(at / 4) * 4)   # (on a bar: the clip's loop, and its pattern, start with it)
        at = start + span + (RACK_GAP if t["kind"] == "rack" else CLICK_GAP)
        who = ("Rack " if t["kind"] == "rack" else "Click ") + t["form"]
        clip = dict(start=start, end=start + span, beats=L, label=t["name"])
        if t["form"] == "audio":
            f = parts / f"{'Rack' if t['kind'] == 'rack' else 'Click'} {t['name']}.wav"
            stems.rack_loop(rack, BPM, f, root=samples)
            clip.update(file=f, gain=makeup if t["kind"] == "rack" else 1.0, fade=False)
        else:
            note_of = pads_for(rack, t["kind"] == "rack")
            notes, _ = stems.rack_notes(rack, BPM, lambda j, w: note_of.get((j, w)), straight=t["form"] == "groove")
            clip.update(notes=[n[:4] for n in notes], groove=t["groove"])
        tracks[who]["clips"].append(clip)
        locators.append((start, t["name"]))
        hits = _hits(rack, start, span, BPM, C.SR)
        tests.append(dict({k: v for k, v in t.items() if k != "rack"}, track=who, start=start, end=start + span, beats=L,
                          rack=rack, hits=[list(h) for h in hits]))
    for k, key in (("Click baked", False), ("Click groove", False), ("Rack baked", True), ("Rack groove", True)):
        pads = [{k_: v for k_, v in q.items() if k_ != "variant"} for q in regs[key]["pads"]]
        tracks[k]["rack"] = dict(pads=pads, gain=makeup if key else None)
    total = float(np.ceil(at / 4) * 4)
    f = als.write_mashup(dest, "Calibration 3", list(tracks.values()), BPM, total, locators, scenes=None, arrangement=True)
    click = rack_signals()["click.wav"][0]
    man = dict(version=4, bpm=BPM, sr=C.SR, total_beats=total, seconds=round(total * 60 / BPM, 1), makeup=makeup,
               click_peak=click_peak(click) / C.SR, random_ms_guess=round(als.groove_random_ms(BPM), 1), tests=tests,
               pads={("rack" if key else "click"): [dict({k_: v for k_, v in q.items() if k_ not in ("file", "variant")},
                                                        file=str(Path(q["file"]).relative_to(dest))) for q in reg["pads"]]
                     for key, reg in regs.items()},
               note="hits: [where the mixer puts it (s), its grid step (s), its 16th in the bar, grace]; the rack's "
                    "first time round differs a little (the rendered loop has the last hits' tails and echoes wrapped "
                    "into its start): its stretches are compared from the second time round")
    (dest / "manifest rack.json").write_text(json.dumps(man, indent=1))
    return f


def _stats(x):
    x = np.asarray(x, np.float64)
    if not len(x):
        return dict(n=0)
    return dict(n=int(len(x)), mean_ms=round(float(x.mean()), 3), sd_ms=round(float(x.std()), 3),
                min_ms=round(float(x.min()), 3), max_ms=round(float(x.max()), 3))


def click_times(y, sr, hits, peak, span=None, within=0.06):
    """Each hit's click found in a bounce y (mono): every click in the stretch (span: (from, to) seconds; by default
    0.15 s round the hits), each a peak above a third of the loudest at least 5 ms from a louder one, refined between
    samples, taken in time order against the hits in time order when there are as many (Live may move a hit anywhere,
    as long as it keeps the order); else each click goes to the nearest hit still without one, the closest pairs first,
    no further than `within` seconds: a hit with no click left there is missing (NaN). (Calibration 3's baked swing
    clips lost the notes a swung note overlapped, and an audio clip its very first click: matched by nearness alone,
    those hits took a neighbor's click.) -> [measured seconds or NaN, for each hit in the order given]"""
    want = [h[0] + peak for h in hits]
    a, b = span or (min(want) - 0.15, max(want) + 0.15)
    a, b = max(0, int(a * sr)), min(len(y), int(b * sr))
    x = np.abs(y[a:b])
    if not len(x) or x.max() <= 0:
        return [float("nan")] * len(hits)
    cand = np.flatnonzero((x[1:-1] >= x[:-2]) & (x[1:-1] > x[2:]) & (x[1:-1] > x.max() / 3)) + 1
    sep, found = int(0.005 * sr), []
    for i in cand[np.argsort(-x[cand], kind="stable")]:
        if all(abs(i - j) >= sep for j in found):
            found.append(int(i))
    found = sorted(found)
    at = [(a + i + click_peak(x[i - 1:i + 2]) - 1) / sr for i in found]
    if len(at) == len(want):
        order = np.argsort(want, kind="stable")
        out = [0.0] * len(want)
        for k, o in enumerate(order):
            out[o] = at[k]
        return [t - peak for t in out]
    out = [float("nan")] * len(want)
    used = set()
    for d, i, k in sorted((abs(t - w), i, k) for i, w in enumerate(want) for k, t in enumerate(at) if abs(t - w) <= within):
        if out[i] != out[i] and k not in used:
            out[i] = at[k] - peak
            used.add(k)
    return out


def _compare(y, sr, man, a, b):
    """Two rack stretches (a: Live's, b: the rendered audio) from their second time round: levels, per 16th, lag,
    likeness."""
    spb = 60 / man["bpm"] * sr
    L = a["beats"]
    cut = lambda t: y[int(round((t["start"] + L) * spb)):int(round(t["end"] * spb))]
    m, r = cut(a), cut(b)
    n = min(len(m), len(r))
    m, r = m[:n], r[:n]
    db = lambda x: float(20 * np.log10(np.sqrt(np.mean(x ** 2)) + 1e-12))
    at = lambda i: int(round(i * spb / 4))
    per = [round(db(m[at(i):at(i + 1)]) - db(r[at(i):at(i + 1)]), 2) for i in range(int(round(L * 4)))]
    xc = np.fft.irfft(np.fft.rfft(m, 2 * n) * np.conj(np.fft.rfft(r, 2 * n)))
    lag = int(np.argmax(np.concatenate([xc[-200:], xc[:201]]))) - 200
    like = float(np.dot(m, r) / (np.linalg.norm(m) * np.linalg.norm(r) + 1e-12))
    return dict(live_db=round(db(m), 2), audio_db=round(db(r), 2), difference_db=round(db(m) - db(r), 2), per_16th_db=per,
                lag_samples=lag, likeness=round(like, 4), clipped=round(float(np.mean(np.abs(m) >= 0.999)), 4))


def _click_test(y, sr, man, t):
    """A click test of a bounce (Calibrations 3 and 4): each hit's time against where the mixer puts it; which hits
    are missing; how much of the stretch is clipped; for a timing test the swung (odd) 16ths and the straight (even)
    ones apart, for a random test the spread against the grid."""
    spb = 60 / man["bpm"]
    got = click_times(y, sr, t["hits"], man["click_peak"], (t["start"] * spb - 0.15, t["end"] * spb + 0.15))
    off = [(g - h[0]) * 1000 for g, h in zip(got, t["hits"]) if g == g]
    grid = [(g - h[1]) * 1000 for g, h in zip(got, t["hits"]) if g == g]
    lost = [h for g, h in zip(got, t["hits"]) if g != g]
    a0, b0 = int(t["start"] * spb * sr), int(t["end"] * spb * sr)
    r = dict(form=t["form"], offset=_stats(off), missing=len(lost), clipped=round(float(np.mean(np.abs(y[a0:b0]) >= 0.999)), 4))
    if lost:   # (which: the 16ths in the bar, and whether the first hit of the stretch is among them)
        r["missing_16ths"] = sorted({int(h[2]) for h in lost})
        r["missing_first"] = any(abs(h[0] - t["hits"][0][0]) < 1e-9 for h in lost)
    if t["kind"] == "timing":
        odd = [(g - h[1]) * 1000 for g, h in zip(got, t["hits"]) if g == g and h[2] % 2]
        even = [(g - h[1]) * 1000 for g, h in zip(got, t["hits"]) if g == g and not h[2] % 2]
        r.update(odd_vs_grid=_stats(odd), even_vs_grid=_stats(even),
                 odd_late_ms=round(float(np.mean(odd) - np.mean(even)), 3) if odd and even else None,
                 mixer_late_ms=round(float(t["rack"]["swing"]) * 60 / man["bpm"] / 4 * 1000, 3))
    else:
        r.update(vs_grid=_stats(grid), human=t.get("human"), random=(t.get("groove") or {}).get("random"))
    return r


def analyze_rack(wav, man):
    """A bounce of the rack check. -> {
      tests: per click test (_click_test), each hit's time against where the mixer puts it (ms: n, mean, sd, min,
        max), how many hits have no click (missing: which 16ths, and whether the stretch's first), the share of the
        stretch clipped, and for a swing the swung (odd) 16ths and the straight (even) ones apart, and how late the odd
        ones are against the even; for a random test the same against the grid;
      timing_law: per swing, how late the odd 16ths are at Timing 50% as a share of at 100% (0.5: Live scales the
        groove's offsets linearly), and at 100% as a share of the mixer's swing (1: the groove puts them where the
        mixer does);
      random: the spread (sd, ms) for each Random and for each of the mixer's humanize amounts; the fitted ms of sd per
        % of Random and per unit of humanize; the Random that matches humanize 1.0 (the export uses
        als.groove_random, set from this); and Live's Random at 100% as a uniform spread (random_ms_guess: the
        constant in use when the set was written);
      rack: the rack's baked and groove stretches against its rendered audio (levels, per 16th, lag, likeness, the
        share of the MIDI stretch clipped: a clipped bounce understates how much louder it is)}"""
    import soundfile as sf
    man = json.loads(Path(man).read_text()) if not isinstance(man, dict) else man
    y, sr = sf.read(str(wav), dtype="float64", always_2d=True)
    y = y.mean(1)
    tests, byname = {}, {t["name"]: t for t in man["tests"]}
    for t in man["tests"]:
        if t["kind"] in ("timing", "random"):
            tests[t["name"]] = _click_test(y, sr, man, t)
    law = {}
    for t in man["tests"]:
        if t["kind"] == "timing" and t["form"] == "groove" and (t.get("groove") or {}).get("timing") == 50.0:
            full = tests.get(t["name"].replace(" timing 50", ""))
            half = tests[t["name"]]
            if full and full.get("odd_late_ms") and half.get("odd_late_ms") is not None:
                law[t["name"]] = dict(share_at_50=round(half["odd_late_ms"] / full["odd_late_ms"], 4),
                                      share_of_mixer_at_100=round(full["odd_late_ms"] / full["mixer_late_ms"], 4) if full["mixer_late_ms"] else None)
    live = [(r["random"], r["vs_grid"]["sd_ms"]) for r in tests.values() if r.get("random") is not None and r["vs_grid"].get("n")]
    ours = [(r["human"], r["vs_grid"]["sd_ms"]) for r in tests.values() if r["form"] == "audio" and r.get("human") is not None and r["vs_grid"].get("n")]
    fit = lambda xy: float(sum(x * s for x, s in xy) / sum(x * x for x, _ in xy)) if xy and sum(x * x for x, _ in xy) else None
    a, b = fit(live), fit(ours)
    rnd = dict(live_sd_ms={f"{x:g}": s for x, s in live}, humanize_sd_ms={f"{x:g}": s for x, s in ours},
               sd_ms_per_random_pct=round(a, 5) if a else None, sd_ms_per_humanize=round(b, 4) if b else None,
               random_for_humanize_1=round(b / a, 2) if a and b else None,
               random_ms_at_100=round(a * 100 * np.sqrt(3), 2) if a else None, random_ms_guess=man.get("random_ms_guess"))
    rack = {}
    if all(k in byname for k in ("rack baked", "rack groove", "rack audio")):
        for k in ("rack baked", "rack groove"):
            rack[k] = _compare(y, sr, man, byname[k], byname["rack audio"])
    return dict(tests=tests, timing_law=law, random=rnd, rack=rack,
                notes="offsets in ms, Live's time minus the mixer's (a constant offset in the baked and audio tests is the "
                      "bounce's own); per_16th_db: one pattern's 16ths from the second time round, Live minus audio")


# ---------------------------------------------------------------- Calibration 4: the Drum Sampler's levels
# What Calibration 3 left open, in one short set at another tempo (90 BPM):
#   levels: a quiet tone (-40 dBFS: nothing clips even 22 dB up) on Drum Sampler pads set apart: Vel > Vol 100, 50,
#     35 and 0% across velocities, Volume 0 and -12 dB, a float copy, a lower and louder tone, a pad at -6 dB on its
#     chain, and a pad as the export sets it (als.DRUM_SAMPLER_DB, als.drum_velocity) at strengths 1, 0.6 and 0.3;
#     an audio clip of the tone beside them as the reference;
#   envelopes: a long tone through the envelopes the export writes (a 60 and a 250 ms decay after 5 ms, a 100 ms end);
#   timing: swing 60% baked with a note on every 16th of one key (notes now end before the next on their key), the
#     groove at 46 and 50% swing, Random 40% at this tempo (ms, or a share of the grid?); an audio clip starting on a
#     click with Live's own edge fades as written and switched off;
#   the rack: Calibration 3's rack as baked MIDI and as audio, both tracks at -6 dB (no clipping).
# analyze4 reads its bounce.

CAL4_BPM = 90.0
TONE_DB = -40.0
TONE_SECS = 0.3
# (name, sample, Drum Sampler Volume (None: as the export sets it), Vel > Vol, chain gain, velocities; for the
# export's own pad, strengths)
LEVEL_PADS = (("vel 100%", "tone.wav", 0.0, 1.0, 1.0, (127, 112, 96, 80, 64, 48, 32, 16, 1)),
              ("vel 50%", "tone.wav", 0.0, 0.5, 1.0, (127, 96, 64, 32, 1)),
              ("vel 35%", "tone.wav", 0.0, 0.35, 1.0, (127, 64, 1)),
              ("vel 0%", "tone.wav", 0.0, 0.0, 1.0, (127, 32)),
              ("volume -12 vel 0%", "tone.wav", -12.0, 0.0, 1.0, (127,)),
              ("volume -12 vel 100%", "tone.wav", -12.0, 1.0, 1.0, (127, 64)),
              ("float file", "tone float.wav", 0.0, 0.0, 1.0, (127,)),
              ("low tone", "tone low.wav", 0.0, 0.0, 1.0, (127,)),
              ("chain -6 dB", "tone.wav", 0.0, 0.0, 10 ** (-6 / 20), (127,)),
              ("as exported", "tone.wav", None, 1.0, 1.0, (1.0, 0.6, 0.3)))
ENVELOPES = (("decay 60 ms", dict(decay=0.06)), ("decay 250 ms", dict(decay=0.25)), ("end 100 ms", dict(start=0.0, end=0.1)))
SWINGS4 = (("swing 60 baked", 0.6, "baked"), ("swing 46 groove", 0.46, "groove"), ("swing 50 groove", 0.5, "groove"))
RANDOM4 = 40.0
RACK_REPS4 = 4


def cal4_signals(sr=None):
    """The tones and the click: {file name: (stereo float32 (2, n), subtype)}. The tones start and end with 5 ms
    raised-cosine fades (no clicks)."""
    sr = int(sr or C.SR)

    def tone(hz, db, secs):
        t = np.arange(int(secs * sr)) / sr
        y = 10 ** (db / 20) * np.sin(2 * np.pi * hz * t)
        f = int(0.005 * sr)
        ramp = 0.5 - 0.5 * np.cos(np.pi * np.arange(f) / f)
        y[:f] *= ramp
        y[-f:] *= ramp[::-1]
        return np.stack([y, y]).astype(np.float32)
    return {"tone.wav": (tone(1000.0, TONE_DB, TONE_SECS), "PCM_24"), "tone float.wav": (tone(1000.0, TONE_DB, TONE_SECS), "FLOAT"),
            "tone low.wav": (tone(300.0, TONE_DB + 10, TONE_SECS), "PCM_24"), "long tone.wav": (tone(1000.0, TONE_DB, 1.2), "PCM_24"),
            "click.wav": (click_signal(sr), "FLOAT")}


def default_dest4():
    return C.ABLETON_SAMPLES / "Mashups" / "_Calibration4"


def write_cal4(dest=None):
    """Write "Calibration 4.als" (see above): tracks Levels (a Drum Rack of the level and envelope pads), Tone audio,
    Click (a Drum Rack of the click pad, as the export sets it), Click audio, Rack baked and Rack audio; a locator at
    each test; "manifest 4.json" with each note's time and settings and each click test's hits. -> the set's path"""
    import soundfile as sf
    from . import als, stems
    from .ableton import BASE_NOTE
    dest = Path(dest) if dest else default_dest4()
    samples, parts = dest / "Samples", dest / "Parts"
    samples.mkdir(parents=True, exist_ok=True); parts.mkdir(parents=True, exist_ok=True)
    sig = cal4_signals()
    for name, (y, sub) in sig.items():
        sf.write(str(samples / name), y.T, C.SR, subtype=sub)
    for name, y in rack_signals().items():
        if name != "click.wav":
            sf.write(str(samples / name), y.T, C.SR, subtype="FLOAT")
    bpm, spb = CAL4_BPM, 60 / CAL4_BPM
    tests, locators = [], []
    at = 4.0
    # the reference: the tone as an audio clip, one beat
    ref = parts / "Tone reference.wav"
    y = np.zeros((2, int(round(spb * C.SR))), np.float32)
    y[:, :sig["tone.wav"][0].shape[1]] = sig["tone.wav"][0]
    sf.write(str(ref), y.T, C.SR, subtype="PCM_24")
    tone_audio = dict(label="Tone audio", category="Percussion", volume=1.0, mute=False, drums=True,
                      clips=[dict(file=ref, start=at, end=at + 1, beats=1.0, gain=1.0, fade=False, label="tone reference")])
    tests.append(dict(name="tone reference", kind="reference", form="audio", track="Tone audio", start=at, end=at + 1,
                      notes=[dict(time=at * spb, file="tone.wav")]))
    locators.append((at, "tone reference"))
    at += 4
    # the levels and the envelopes: one Drum Rack, a pad each
    pads, notes, level_notes = [], [], []
    pos = 0.0
    for k, (name, f, cell, v2v, chain, vels) in enumerate(LEVEL_PADS):
        note = BASE_NOTE + k
        pads.append(dict(name=name, file=samples / f, note=note, gain=chain, choke=0, start=0.0, length=1.0, transpose=0.0,
                         hold=TONE_SECS + 0.05, decay=0.005, cell_db=cell, vel_to_vol=v2v))
        for v in vels:
            vel = als.drum_velocity(v) if cell is None else int(v)
            notes.append((pos, note, 0.25, vel))
            level_notes.append(dict(pad=name, file=f, cell_db=cell, vel_to_vol=v2v, chain=chain, velocity=vel,
                                    strength=float(v) if cell is None else None, beat=at + pos))
            pos += 0.5
    pos = float(np.ceil(pos))
    env_notes = []
    for k, (name, x) in enumerate(ENVELOPES):
        note = BASE_NOTE + len(LEVEL_PADS) + k
        f = samples / "long tone.wav"
        pads.append(dict(name=name, file=f, note=note, gain=1.0, choke=0, **stems.rack_pad_cell(x, f)))
        notes.append((pos, note, 0.25, 127))
        env_notes.append(dict(pad=name, x=x, file="long tone.wav", velocity=127, beat=at + pos))
        pos += 1.0
    span = float(np.ceil(pos / 4) * 4)
    levels = dict(label="Levels", category="Percussion", volume=1.0, mute=False, drums=True, rack=dict(pads=pads, gain=None),
                  clips=[dict(notes=notes, beats=span, start=at, end=at + span, label="levels and envelopes", groove=None)])
    tests.append(dict(name="levels", kind="levels", form="midi", track="Levels", start=at, end=at + span, notes=level_notes,
                      envelopes=env_notes))
    locators.append((at, "levels"))
    at += span + 4
    # the timing: the click pad as the export sets it
    reg = dict(pads=[], keys={}, names=set(), seen={})
    click_clips, audio_clips = [], []
    timing = [(n, click_rack(s), form) for n, s, form in SWINGS4] + [("random 40", click_rack(0, 0, 4), "groove")]
    for name, rack, form in timing:
        note_of = stems._rack_pads_midi(rack, reg, parts, root=samples)
        L = 4.0 * max(1, int(rack.get("n") or 1))
        g = (stems.rack_groove(rack, bpm) if name != "random 40" else
             dict(name=f"DigitalCrate random {RANDOM4:g}%", swing=0.0, timing=100.0, random=RANDOM4)) if form == "groove" else None
        ns, _ = stems.rack_notes(rack, bpm, lambda j, w: note_of.get((j, w)), straight=form == "groove")
        span = L if name.startswith("random") else 2 * L   # (a swing test: its bar twice)
        click_clips.append(dict(notes=[n[:4] for n in ns], beats=L, start=at, end=at + span, label=name, groove=g))
        tests.append(dict(name=name, kind="random" if name.startswith("random") else "timing", form=form, track="Click",
                          start=at, end=at + span, beats=L, rack=rack, groove=g, hits=[list(h) for h in _hits(rack, at, span, bpm, C.SR)]))
        locators.append((at, name))
        at += span + 4
    clicks = parts / "Click every beat.wav"
    edge_rack = click_rack(0, 0, 1, 4)
    stems.rack_loop(edge_rack, bpm, clicks, root=samples)
    for name, edge in (("clip start, edges as written", None), ("clip start, edge fades off", False)):
        audio_clips.append(dict(file=clicks, start=at, end=at + 4, beats=4.0, gain=1.0, fade=False, label=name,
                                **({"edge_fades": False} if edge is False else {})))
        tests.append(dict(name=name, kind="edge", form="audio", track="Click audio", start=at, end=at + 4, beats=4.0,
                          hits=[list(h) for h in _hits(edge_rack, at, 4, bpm, C.SR)]))
        locators.append((at, name))
        at += 8
    click_pads = [{k: v for k, v in q.items() if k != "variant"} for q in reg["pads"]]
    click_track = dict(label="Click", category="Percussion", volume=1.0, mute=False, drums=True, clips=click_clips,
                       rack=dict(pads=click_pads, gain=None))
    click_audio = dict(label="Click audio", category="Percussion", volume=1.0, mute=False, drums=True, clips=audio_clips)
    # the rack, at -6 dB on both tracks
    rk = rack_plan()
    delay = dict(note=rk["dt"], feedback=rk["fb"], amount=rk["dly"])
    makeup = 1 + rk["dly"]
    L = 4.0 * stems.rack_passes(rk)
    rreg = dict(pads=[], keys={}, names=set(), seen={})
    note_of = stems._rack_pads_midi(rk, rreg, parts, root=samples)
    ns, _ = stems.rack_notes(rk, bpm, lambda j, w: note_of.get((j, w)))
    loop = parts / "Rack audio.wav"
    stems.rack_loop(rk, bpm, loop, root=samples)
    half = 10 ** (-6 / 20)
    rack_tracks = []
    for form in ("baked", "audio"):
        clip = dict(start=at, end=at + L * RACK_REPS4, beats=L, label=f"rack {form}")
        if form == "audio":
            clip.update(file=loop, gain=makeup, fade=False)
        else:
            clip.update(notes=[n[:4] for n in ns], groove=None)
        rack_tracks.append(dict(label=f"Rack {form}", category="Percussion", volume=half, mute=False, drums=True, delay=delay,
                                clips=[clip], **({"rack": dict(pads=[{k: v for k, v in q.items() if k != "variant"} for q in rreg["pads"]],
                                                                    gain=makeup)} if form == "baked" else {})))
        tests.append(dict(name=f"rack {form}", kind="rack", form=form, track=f"Rack {form}", start=at, end=at + L * RACK_REPS4,
                          beats=L, rack=rk))
        locators.append((at, f"rack {form}"))
        at += L * RACK_REPS4 + RACK_GAP
    total = float(np.ceil(at / 4) * 4)
    f = als.write_mashup(dest, "Calibration 4", [tone_audio, levels, click_track, click_audio] + rack_tracks, bpm, total,
                         locators, scenes=None, arrangement=True)
    man = dict(version=5, bpm=bpm, sr=C.SR, total_beats=total, seconds=round(total * 60 / bpm, 1), tone_db=TONE_DB,
               sampler_db=als.DRUM_SAMPLER_DB, vel_db=als.DRUM_VEL_DB, random_ms=round(als.groove_random_ms(bpm), 1),
               click_peak=click_peak(sig["click.wav"][0][0]) / C.SR, makeup=makeup, tests=tests,
               note="levels: each note's beat; envelopes: each pad's page settings (x); hits: [where the mixer puts it (s), "
                    "its grid step (s), its 16th in the bar, grace]")
    (dest / "manifest 4.json").write_text(json.dumps(man, indent=1, default=str))
    return f


def _env_db(y, sr, frame=0.005, secs=0.4):
    """A signal's level in dB, frame by frame (RMS over `frame` seconds) for its first `secs`."""
    n = int(frame * sr)
    k = int(secs / frame)
    y = np.asarray(y, np.float64)[:n * k]
    y = np.pad(y, (0, n * k - len(y)))
    return 20 * np.log10(np.sqrt(np.mean(y.reshape(k, n) ** 2, 1)) + 1e-9)


def analyze4(wav, man):
    """A bounce of Calibration 4. -> {
      reference: the tone's audio clip, its level against its file (dB: 0 when the bounce is untouched);
      levels: per level note, the Drum Sampler's gain (dB: the bounce against the tone, 50 to 250 ms into the note);
      law: sampler_db (Volume 0, Vel > Vol 100%, velocity 127: what als.DRUM_SAMPLER_DB should be), the same at Vel >
        Vol 0% and the two Volumes' difference, velocity curves (dB against velocity 127) at 100, 50 and 35%, the float
        file, the louder tone and the chain at -6 dB against the plain pad, and the export's own pad (dB against what
        the page plays: 0 everywhere when the mapping is right);
      envelopes: per envelope pad, Live's level and the page's frame by frame (5 ms, dB against the tone) and the RMS
        difference where the page is above -40 dB;
      tests: the click tests as analyze_rack reports them (and, for random, the ms of sd per % at this tempo);
      edges: for each clip-start test, its first click's peak against the others';
      rack: the rack's baked stretch against its audio (levels, per 16th, lag, likeness, clipped)}"""
    import soundfile as sf
    from . import stems
    man = json.loads(Path(man).read_text()) if not isinstance(man, dict) else man
    root = Path(man["_dir"]) if man.get("_dir") else None
    y, sr = sf.read(str(wav), dtype="float64", always_2d=True)
    y = y.mean(1)
    spb = 60 / man["bpm"]
    tone = 10 ** (man["tone_db"] / 20) / np.sqrt(2)           # (the tone's RMS while it holds)
    db = lambda x: float(20 * np.log10(np.sqrt(np.mean(np.asarray(x) ** 2)) + 1e-12))
    win = lambda t: y[int((t + 0.05) * sr):int((t + 0.25) * sr)]
    out = dict(tests={}, edges={})
    byname = {t["name"]: t for t in man["tests"]}
    ref = byname.get("tone reference")
    if ref:
        out["reference_db"] = round(db(win(ref["start"] * spb)) - 20 * np.log10(tone), 2)
    lv = byname.get("levels")
    if lv:
        rows = []
        for n in lv["notes"]:
            want = 20 * np.log10(tone) + (10 if n["file"] == "tone low.wav" else 0)
            rows.append(dict(n, gain_db=round(db(win(n["beat"] * spb)) - want, 2)))
        out["levels"] = rows
        at = lambda pad, vel: next((r["gain_db"] for r in rows if r["pad"] == pad and r["velocity"] == vel), None)
        curve = lambda pad: {str(r["velocity"]): round(r["gain_db"] - at(pad, 127), 2) for r in rows if r["pad"] == pad}
        plain = at("vel 0%", 127)
        mine = [r for r in rows if r["pad"] == "as exported"]
        out["law"] = dict(
            sampler_db=at("vel 100%", 127), sampler_db_vel_0=plain,
            volume_minus_12=round(at("volume -12 vel 0%", 127) - plain, 2) if plain is not None else None,
            volume_minus_12_vel_100=round(at("volume -12 vel 100%", 127) - at("vel 100%", 127), 2),
            curve_100=curve("vel 100%"), curve_50=curve("vel 50%"), curve_35=curve("vel 35%"), curve_0=curve("vel 0%"),
            curve_100_at_minus_12=curve("volume -12 vel 100%"),
            float_file=round(at("float file", 127) - plain, 2), low_tone=round(at("low tone", 127) - plain, 2),
            chain_minus_6=round(at("chain -6 dB", 127) - plain, 2),
            as_exported={f"{r['strength']:g}": round(r["gain_db"] - 20 * np.log10(r["strength"]), 2) for r in mine},
            notes="dB; the curves against velocity 127 of the same pad; as_exported against the page's strength (0: right)")
        envs = {}
        for e in lv.get("envelopes") or ():
            t0 = e["beat"] * spb
            live = _env_db(y[int(t0 * sr):], sr) - 20 * np.log10(tone)
            f = (root / "Samples" / e["file"]) if root else None
            if f is not None and f.exists():
                src = sf.read(str(f), dtype="float32", always_2d=True)[0].T
            else:
                src = cal4_signals(sr)[e["file"]][0]
            page = _env_db(stems._rk_voice(e["x"], src, False, 1.0)[0], sr) - 20 * np.log10(tone)
            on = page > -40
            t_to = lambda d, lvl: next((round(i * 5.0, 1) for i in range(len(d)) if d[i] < lvl and i > 1), None)
            envs[e["pad"]] = dict(live_db=[round(float(v), 1) for v in live[:60]], page_db=[round(float(v), 1) for v in page[:60]],
                                  rms_diff_db=round(float(np.sqrt(np.mean((live[on] - page[on]) ** 2))), 2) if on.any() else None,
                                  live_ms_to_minus_20=t_to(live, -20), page_ms_to_minus_20=t_to(page, -20),
                                  live_ms_to_minus_40=t_to(live, -40), page_ms_to_minus_40=t_to(page, -40))
        out["envelopes"] = envs
    for t in man["tests"]:
        if t["kind"] in ("timing", "random"):
            r = _click_test(y, sr, man, t)
            if t["kind"] == "random" and r["vs_grid"].get("n"):
                r["sd_ms_per_random_pct"] = round(r["vs_grid"]["sd_ms"] / t["groove"]["random"], 5)
                r["random_ms_at_100"] = round(r["sd_ms_per_random_pct"] * 100 * np.sqrt(3), 2)
            out["tests"][t["name"]] = r
        elif t["kind"] == "edge":
            pk = [float(np.abs(y[int(h[0] * sr):int(h[0] * sr) + int(0.01 * sr)]).max()) for h in t["hits"]]
            out["edges"][t["name"]] = dict(first=round(pk[0], 4), others=round(float(np.median(pk[1:])), 4),
                                           first_db=round(20 * np.log10(pk[0] / max(1e-9, float(np.median(pk[1:])))), 2))
    if "rack baked" in byname and "rack audio" in byname:
        out["rack"] = _compare(y, sr, man, byname["rack baked"], byname["rack audio"])
    out["notes"] = ("constants in use when written: sampler_db %s, vel_db %s, random_ms %s"
                    % (man.get("sampler_db"), man.get("vel_db"), man.get("random_ms")))
    return out


# ---------------------------------------------------------------- Calibrations 5 to 7: the delay and the reverb together
# The mixer plays a track's delay and reverb side by side, each fed the part after its fader; the export puts them on
# parallel chains of one rack (als.delay_reverb_rack). Calibration 5 checked that in one bounce (each test in its own
# 8 bars of the test signal: click, sweep) and found it right (superposition -122 dB), with the reverb alone 1.8 to
# 2 dB short of the mixer: Hybrid's EQ section is a Butterworth, not the page's biquads (see als.HR_WET). Calibration 6
# filtered the export's response file as the mixer does and switched Hybrid's EQ off: the shape came right, every band
# +1.71 dB, as Hybrid plays every file at the same energy (als.ir_level). Calibration 7 is the same check with that
# taken out too: the reference; the delay alone, the reverb alone at two levels, both, and the hall (another file, so
# another level), as the export writes them now; and the reverb as Calibration 5 wrote it (the file unfiltered,
# Hybrid's EQ on), for comparison. analyze_fx reads any of these bounces: each test's level against the mixer's own
# (mixfx.channel) in three windows and, for the click's tail, in octave bands; and how far "both" is from the two
# alone added up (all of it is linear: the rack is right when "both" = delay alone + reverb alone - reference).

FX_DELAY = dict(note="1/8", feedback=0.35, amount=0.5)
FX_SEND = 0.5
FX_WINDOWS = (("click tail", 0.01, 3.5), ("sweep", 4.0, 5.0), ("sweep tail", 5.01, 8.0))   # seconds into the slot
FX_TESTS = (("reference", None, 0, "plate"), ("delay", FX_DELAY, 0, "plate"), ("reverb", None, FX_SEND, "plate"),
            ("reverb send 1", None, 1.0, "plate"), ("both", FX_DELAY, FX_SEND, "plate"), ("reverb hall", None, FX_SEND, "hall"),
            ("reverb eq", None, FX_SEND, "plate"))   # (name, the delay, the reverb's send, its type)
FX_BANDS = (125, 250, 500, 1000, 2000, 4000, 8000)                     # Hz: octaves, for the click's tail
FX_SET = 7


def default_dest7():
    return C.ABLETON_SAMPLES / "Mashups" / f"_Calibration{FX_SET}"


def write_fx(dest=None):
    """Write "Calibration 7.als" and "manifest 7.json" (see above) under dest, the signal and the impulse responses
    (the mixer's, which the analysis models, and the export's filtered ones, which Live plays) under Parts/. Faders
    at 0 dB; each clip's gain is the export's make-up. -> the set's path"""
    import soundfile as sf
    from . import als, mixfx, stems
    dest = Path(dest) if dest else default_dest7()
    parts = dest / "Parts"
    parts.mkdir(parents=True, exist_ok=True)
    y = signal()
    sig = parts / "Calibration signal.wav"
    sf.write(str(sig), np.stack([y, y]).T, C.SR, subtype="FLOAT")
    files = {}
    for kind in {k for *_, k in FX_TESTS}:
        h = stems.reverb_ir(kind, None)
        files[kind] = (parts / f"Reverb {kind}.wav", parts / f"Reverb {kind} filtered.wav")
        sf.write(str(files[kind][0]), h.T, C.SR, subtype="FLOAT")
        sf.write(str(files[kind][1]), mixfx.reverb_filtered(h, C.SR).T, C.SR, subtype="FLOAT")
    tests, tracks = [], []
    for k, (name, dl, send, kind) in enumerate(FX_TESTS):
        ir, live_ir = files[kind]
        old = name == "reverb eq"   # (as Calibration 5 wrote it: the response unfiltered, Hybrid's own EQ cutting it)
        rv = dict(ir=ir if old else live_ir, wet=mixfx.REVERB_WET * send) if send else None
        tr = dict(label=f"{k + 1:02d} {name}", category=None, volume=1.0, mute=False, drums=False, devices=[])
        if old:
            tr["devices"] = [als.convolver(ir, dest, rv["wet"], eq=True)]
        else:
            tr.update(delay=dl, reverb=rv)
        t = dict(name=name, start_beat=k * SLOT_BEATS, beats=SLOT_BEATS, fx=dict(delay=dl, send=send), makeup=als.series_makeup(dl, rv),
                 ir=str(ir.relative_to(dest)), level=round(als.ir_level(rv["ir"]), 6) if rv else None)
        tr["clips"] = [dict(file=sig, start=t["start_beat"], end=t["start_beat"] + SLOT_BEATS, beats=SLOT_BEATS, gain=t["makeup"],
                            label=name, fade=False, edge_fades=False)]
        tests.append(t); tracks.append(tr)
    out = als.write_mashup(dest, f"Calibration {FX_SET}", tracks, BPM, len(tests) * SLOT_BEATS, [(t["start_beat"], t["name"]) for t in tests],
                           scenes=None, arrangement=True)
    man = dict(version=FX_SET, bpm=BPM, sr=C.SR, slot_beats=SLOT_BEATS, signal=str(sig.relative_to(dest)), ir=str(files["plate"][0].relative_to(dest)),
               live_ir=str(files["plate"][1].relative_to(dest)), windows=FX_WINDOWS, tests=tests)
    (dest / f"manifest {FX_SET}.json").write_text(json.dumps(man, indent=1))
    return out


def _band_db(got, want, sr, bands=FX_BANDS):
    """got against want in octave bands. -> {Hz: dB}"""
    f = np.fft.rfftfreq(len(got), 1 / sr)
    G, W = np.abs(np.fft.rfft(got)) ** 2, np.abs(np.fft.rfft(want)) ** 2
    out = {}
    for hz in bands:
        k = (f >= hz / np.sqrt(2)) & (f < hz * np.sqrt(2))
        out[str(hz)] = round(float(10 * np.log10((G[k].sum() + 1e-30) / (W[k].sum() + 1e-30))), 2)
    return out


def analyze_fx(wav, man):
    """A bounce of Calibration 5, 6 or 7 (the whole loop brace from bar 1). man: the manifest's path, or its content
    with "dir". -> {tests: {name: {window: dB against the mixer, None where both are silent}}, bands_db: {name: the
    click's tail in octave bands, dB against the mixer}, superposition_db: "both" against delay + reverb - reference
    (the residual's level under "both": very low when the rack is truly parallel at the right levels),
    series_vs_parallel_db (Calibration 5): per window, the old series layout against the rack, offset_samples}"""
    import soundfile as sf
    from . import mixfx
    if not isinstance(man, dict):
        f = Path(man)
        man = dict(json.loads(f.read_text()), dir=str(f.parent))
    base = Path(man.get("dir", "."))
    y, sr = sf.read(str(wav), dtype="float64", always_2d=True)
    x = y[:, 0]
    if sr != man["sr"]:
        from scipy.signal import resample_poly
        x = resample_poly(x, man["sr"], sr)
        sr = man["sr"]
    sig = sf.read(str(base / man["signal"]), dtype="float64", always_2d=True)[0][:, 0]
    irs = {}
    load_ir = lambda rel: irs.setdefault(rel, sf.read(str(base / rel), dtype="float64", always_2d=True)[0].T)   # (the mixer's own, unfiltered)
    n, beat = len(sig), 60.0 / man["bpm"] * sr
    tests = {t["name"]: t for t in man["tests"]}
    a0 = int(round(tests["reference"]["start_beat"] * beat))
    seg0 = np.zeros(n + 4096); got = x[a0:a0 + len(seg0)]; seg0[:len(got)] = got
    if float(np.abs(seg0).max()) < 1e-5:
        raise ValueError("the bounce is silent where the reference should be: was the whole set exported from bar 1?")
    cc = np.fft.irfft(np.fft.rfft(seg0, 2 * len(seg0)) * np.conj(np.fft.rfft(sig, 2 * len(seg0))), 2 * len(seg0))[:4096]
    off = int(np.argmax(np.abs(cc)))

    def seg(t):
        a = int(round(t["start_beat"] * beat)) + off
        s = np.zeros(n); got = x[a:a + n]; s[:len(got)] = got
        return s
    rms = lambda v: float(np.sqrt(np.mean(v * v)))
    win = lambda v, a, b: v[int(a * sr):int(b * sr)]

    def db(got, want):
        g, w = rms(got), rms(want)
        return None if max(g, w) < 1e-9 else round(float(20 * np.log10((g + 1e-15) / (w + 1e-15))), 2)   # (None: silent in both, -180 dB)
    S, out, bands = {}, {}, {}
    for name, t in tests.items():
        S[name] = seg(t)
        e = mixfx.channel(sig, sr, man["bpm"], t["fx"], load_ir(t.get("ir", man["ir"])) if t["fx"].get("send") else None)[0].astype(np.float64)
        out[name] = {w: db(win(S[name], a, b), win(e, a, b)) for w, a, b in man["windows"]}
        if name != "reference":
            w, a, b = man["windows"][0]
            bands[name] = _band_db(win(S[name], a, b), win(e, a, b), sr)
    res = dict(tests=out, bands_db=bands, offset_samples=off)
    if all(k in S for k in ("reference", "delay", "reverb", "both")):
        rest = S["both"] - (S["delay"] + S["reverb"] - S["reference"])
        res["superposition_db"] = round(float(20 * np.log10((rms(rest) + 1e-15) / rms(S["both"]))), 1)
    if "series" in S and "both" in S:
        res["series_vs_parallel_db"] = {w: db(win(S["series"], a, b), win(S["both"], a, b)) for w, a, b in man["windows"]}
    res["notes"] = ("dB, measured minus the mixer's; the delay alone and the reverb alone show what the devices themselves "
                    "miss (the delay's filter: about -3 dB per echo at 4-5 kHz), and both should miss by the same; "
                    "superposition_db below -30 means parallel")
    return res


# ---------------------------------------------------------------- the strip export: a bounce against the strip
# The Mashup export's "strip" layout (mix/strip.py) lays the play strip's run out in the Arrangement with its blends as
# automation. Its check is a bounce of the whole run (the loop brace) from Live, set against the strip's own sound (a
# render of the strip on auto): bar by bar, how loud each is (both brought to one level first) and how alike the two
# waveforms are, summed up between the set's locators (each snapshot's hold, each transition).

def strip_timeline(als_path):
    """A Live set's tempo, locators [(beat, name)] and loop brace length (beats), as the strip export writes them."""
    import gzip
    import xml.etree.ElementTree as ET
    ls = ET.parse(gzip.open(als_path)).getroot().find("LiveSet")
    main = ls.find("MainTrack") if ls.find("MainTrack") is not None else ls.find("MasterTrack")
    bpm = float(main.find("DeviceChain/Mixer/Tempo/Manual").get("Value"))
    locs = sorted((float(l.find("Time").get("Value")), l.find("Name").get("Value")) for l in ls.iter("Locator"))
    return bpm, locs, float(ls.find("Transport/LoopLength").get("Value"))


def _read(path, sr):
    import soundfile as sf
    y, r = sf.read(str(path), dtype="float64", always_2d=True)
    y = y.T if y.shape[1] > 1 else np.repeat(y.T, 2, 0)
    if r != sr:
        from scipy.signal import resample_poly
        y = resample_poly(y, sr, r, axis=1)
    return y[:2]


def analyze_strip(bounce, reference, bpm, locators, length, sr=None, max_lag=0.25):
    """A bounce of the strip export against the strip's own render. Both are brought to the same level over the run,
    the bounce lined up with the reference (the lag that makes them most alike, within max_lag seconds), then each bar
    compared: level (dB, bounce minus reference) and correlation (1: the same waveform). locators: [(beat, name)],
    each the start of a stretch that runs to the next (or to length, in beats).
    -> {lag_ms, stretches: [{name, bars: [first, last], level_db, corr_median, corr_min}], bars: [[bar, dB, corr]],
        worst: the 8 least alike bars}"""
    sr = int(sr or C.SR)
    a, b = _read(bounce, sr), _read(reference, sr)
    bar = 4 * 60.0 / float(bpm) * sr
    n = int(round(length / 4 * bar))
    a, b = (np.pad(x, ((0, 0), (0, max(0, n - x.shape[1]))))[:, :n] for x in (a, b))
    m = int(min(n, 30 * sr))
    L = int(max_lag * sr)
    am, bm = a[:, :m].mean(0), b[:, :m].mean(0)
    k = 1 << int(np.ceil(np.log2(2 * m)))
    xc = np.fft.irfft(np.fft.rfft(am, k) * np.conj(np.fft.rfft(bm, k)), k)
    lags = np.r_[np.arange(0, L + 1), np.arange(-L, 0)]
    lag = int(lags[np.argmax(xc[lags])])    # (positive: the bounce is late)
    a = np.roll(a, -lag, axis=1)
    if lag > 0:
        a[:, -lag:] = 0
    rms = lambda x: np.sqrt((x ** 2).mean() + 1e-20)
    a = a * rms(b) / rms(a)
    rows = []
    for j in range(int(length // 4)):
        s0, s1 = int(round(j * bar)), int(round((j + 1) * bar))
        u, v = a[:, s0:s1].ravel(), b[:, s0:s1].ravel()
        rows.append([j + 1, round(float(20 * np.log10(rms(u) / rms(v))), 2),
                     round(float(np.dot(u, v) / np.sqrt(np.dot(u, u) * np.dot(v, v) + 1e-20)), 3)])
    out = []
    edges = list(locators) + [(float(length), None)]
    for (t0, name), (t1, _) in zip(edges, edges[1:]):
        sel = [r for r in rows if t0 / 4 < r[0] <= t1 / 4 + 1e-9]
        if sel:
            out.append(dict(name=name, bars=[sel[0][0], sel[-1][0]], level_db=round(float(np.mean([r[1] for r in sel])), 2),
                            corr_median=round(float(np.median([r[2] for r in sel])), 3), corr_min=min(r[2] for r in sel)))
    return dict(lag_ms=round(lag / sr * 1000, 2), stretches=out, bars=rows, worst=sorted(rows, key=lambda r: r[2])[:8])


def main(argv=None):
    a = list(sys.argv[1:] if argv is None else argv)
    if a and a[0] == "--analyze":
        if len(a) < 2:
            raise SystemExit("usage: python -m digitalcrate.livecal --analyze bounce.wav [manifest.json]")
        man = a[2] if len(a) > 2 else default_dest2() / ("manifest safe.json" if "safe" in Path(a[1]).name.lower() else "manifest.json")
        res = analyze(a[1], man)
        if "--full" not in a and isinstance(res.get("tests"), dict):   # (the curves are long: leave them out unless asked)
            for r in res["tests"].values():
                for k in [k for k in r if k.endswith("gain_db") and isinstance(r[k], list) or k in ("gain_70_db", "gain_300_db")]:
                    r.pop(k)
        print(json.dumps(res, indent=1))
        return
    if a and a[0] == "--rack-analyze":
        if len(a) < 2:
            raise SystemExit("usage: python -m digitalcrate.livecal --rack-analyze bounce.wav [manifest rack.json]")
        print(json.dumps(analyze_rack(a[1], a[2] if len(a) > 2 else default_dest3() / "manifest rack.json"), indent=1))
        return
    if a and a[0] == "--cal4":
        f = write_cal4(a[1] if len(a) > 1 else None)
        print(f"Calibration 4: {f}\nmanifest and samples: {f.parent}")
        return
    if a and a[0] == "--cal4-analyze":
        if len(a) < 2:
            raise SystemExit("usage: python -m digitalcrate.livecal --cal4-analyze bounce.wav [manifest 4.json]")
        m = Path(a[2]) if len(a) > 2 else default_dest4() / "manifest 4.json"
        man = dict(json.loads(m.read_text()), _dir=str(m.parent))
        print(json.dumps(analyze4(a[1], man), indent=1))
        return
    if a and a[0] == "--fx":
        f = write_fx(a[1] if len(a) > 1 else None)
        print(f"Calibration {FX_SET}: {f}\nmanifest and signal: {f.parent}")
        return
    if a and a[0] == "--fx-analyze":
        if len(a) < 2:
            raise SystemExit(f"usage: python -m digitalcrate.livecal --fx-analyze bounce.wav [manifest {FX_SET}.json]")
        near = [Path(a[1]).parent / f"manifest {v}.json" for v in (7, 6, 5)]   # (a bounce saved beside its set)
        m = a[2] if len(a) > 2 else next((f for f in near if f.exists()), default_dest7() / f"manifest {FX_SET}.json")
        print(json.dumps(analyze_fx(a[1], m), indent=1))
        return
    if a and a[0] == "--strip-analyze":
        if len(a) < 4:
            raise SystemExit("usage: python -m digitalcrate.livecal --strip-analyze bounce.wav strip-render.wav set.als")
        bpm, locs, length = strip_timeline(a[3])
        res = analyze_strip(a[1], a[2], bpm, locs, length)
        if "--full" not in a:
            res.pop("bars")
        print(json.dumps(res, indent=1))
        return
    if a and a[0] == "--rack":
        f = write_rack(a[1] if len(a) > 1 else None)
        print(f"drum rack check: {f}\nmanifest and samples: {f.parent}")
        return
    if a and a[0] == "--v1":
        f = write(a[1] if len(a) > 1 else None)
    else:
        f = write2(a[0] if a else None)
    print(f"calibration set: {f}\nmanifests, signals and expected audio: {f.parent}")


if __name__ == "__main__":
    main()
