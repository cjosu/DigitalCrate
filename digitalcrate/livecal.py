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
    python -m digitalcrate.livecal --rack [folder]       the drum rack check (write_rack): a Drum Rack with MIDI beside
    python -m digitalcrate.livecal --rack-analyze bounce.wav [manifest rack.json]     the same rack rendered as audio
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
        d = als.convolver(ir, dest, 1.0)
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
# The export writes a drum rack as a Drum Rack with MIDI clips (stems.export racks="midi"); nothing here can open it in
# Live. This set holds one small rack twice, phase-aligned: first as the export writes it (a MIDI track with the Drum
# Rack, a Utility for the make-up and a Delay), then, after a gap, as the rendered loop the audio form writes (the same
# Delay, the make-up in the clip's gain). Bounced from Live, the two stretches should sound alike; analyze_rack says
# how far apart they are.

RACK_LEAD = 4      # beats before the MIDI stretch
RACK_REPS = 8      # times round the pattern in each stretch
RACK_GAP = 8       # beats between them (for the echoes to die away)


def rack_signals(sr=None, seed=7):
    """Four synthetic drum hits and a second take of the hat (its hit 10 ms in). -> {file name: stereo float32 (2, n)}"""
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
    return out


def rack_plan():
    """The rack: 4 pads (a trim and a tune on the snare, a decay and a take on the hat, a choke group, softer hits),
    swing, a flam, and a delay as its effect."""
    return dict(stem="rack", n=1, every=1, swing=0.25, human=0, seed=1, db=0, dly=0.25, dt="1/8", fb=0.35, pads=[
        dict(sample="kick.wav", kind="kick", steps=[0, 6, 8], vel={"6": 0.6}, db=0),
        dict(sample="snare.wav", kind="snare", steps=[4, 12], flam=[12], tune=-2, start=0.002, end=0.2, db=-2),
        dict(sample="hat.wav", kind="hat", steps=[2, 6, 10, 14], vel={"6": 0.5}, takes=["hat take.wav"], decay=0.06, choke=1, db=-4),
        dict(sample="clap.wav", kind="clap", steps=[3, 11], choke=1, db=-6)])


def default_dest3():
    return C.ABLETON_SAMPLES / "Mashups" / "_Calibration3"


def write_rack(dest=None):
    """Write the drum rack check: "Calibration 3.als" with the rack as a Drum Rack with MIDI (track 1), then the same
    rack rendered as audio (track 2), each RACK_REPS times round, both starting on a multiple of the pattern's length;
    the samples under Samples/ (the Drum Rack plays copies under Parts/, as the export does), "manifest rack.json"
    with where each stretch is and every note. -> the set's path"""
    import soundfile as sf
    from . import als, stems
    dest = Path(dest) if dest else default_dest3()
    samples, parts = dest / "Samples", dest / "Parts"
    samples.mkdir(parents=True, exist_ok=True); parts.mkdir(parents=True, exist_ok=True)
    for name, y in rack_signals().items():
        sf.write(str(samples / name), y.T, C.SR, subtype="FLOAT")
    rack = rack_plan()
    reg = dict(pads=[], keys={}, names=set(), seen={})
    note_of = stems._rack_pads_midi(rack, reg, parts, root=samples)
    notes, L = stems.rack_notes(rack, BPM, lambda j, w: note_of.get((j, w)))
    loop = parts / "Rack loop.wav"
    stems.rack_loop(rack, BPM, loop, root=samples)
    makeup = 1 + rack["dly"]
    span = L * RACK_REPS
    lead = int(np.ceil(RACK_LEAD / L)) * L
    m0 = lead
    a0 = m0 + span + int(np.ceil(RACK_GAP / L)) * L
    total = a0 + span + int(np.ceil(RACK_GAP / L)) * L
    delay = dict(note=rack["dt"], feedback=rack["fb"], amount=rack["dly"])
    pads = [{k: v for k, v in q.items() if k != "variant"} for q in reg["pads"]]
    tracks = [dict(label="Rack as MIDI", category="Percussion", volume=1.0, mute=False, drums=True, delay=delay,
                   rack=dict(pads=pads, gain=makeup),
                   clips=[dict(notes=[n[:4] for n in notes], beats=L, start=m0, end=m0 + span, label="rack as MIDI")]),
              dict(label="Rack as audio", category="Percussion", volume=1.0, mute=False, drums=True, delay=delay,
                   clips=[dict(file=loop, start=a0, end=a0 + span, beats=L, gain=makeup, label="rack as audio", fade=False)])]
    f = als.write_mashup(dest, "Calibration 3", tracks, BPM, total, [(m0, "MIDI"), (a0, "audio")], scenes=None, arrangement=True)
    man = dict(version=3, bpm=BPM, sr=C.SR, beats=L, reps=RACK_REPS, total_beats=total, midi=[m0, m0 + span], audio=[a0, a0 + span],
               makeup=makeup, rack=rack, notes=[list(n[:4]) for n in notes],
               pads=[dict({k: v for k, v in q.items() if k != "file"}, file=str(Path(q["file"]).relative_to(dest))) for q in pads],
               note="the first time round differs a little: the rendered loop has the last hits' tails (and echoes) wrapped "
                    "into its start; compare from the second time round")
    (dest / "manifest rack.json").write_text(json.dumps(man, indent=1))
    return f


def analyze_rack(wav, man):
    """The two stretches of a bounce of the rack check, from the second time round: their levels, the level difference
    per 16th (dB, the MIDI stretch against the audio one), how far apart their hits are in time, and how alike they
    are. -> dict"""
    import soundfile as sf
    man = json.loads(Path(man).read_text()) if not isinstance(man, dict) else man
    y, sr = sf.read(str(wav), dtype="float64", always_2d=True)
    y = y.mean(1)
    spb = 60 / man["bpm"] * sr
    L = man["beats"]
    cut = lambda a, b: y[int(round((a + L) * spb)):int(round(b * spb))]
    m, a = cut(*man["midi"]), cut(*man["audio"])
    n = min(len(m), len(a))
    m, a = m[:n], a[:n]
    db = lambda x: float(20 * np.log10(np.sqrt(np.mean(x ** 2)) + 1e-12))
    at = lambda i: int(round(i * spb / 4))
    per = [round(db(m[at(i):at(i + 1)]) - db(a[at(i):at(i + 1)]), 2) for i in range(int(round(L * 4)))]
    xc = np.fft.irfft(np.fft.rfft(m, 2 * n) * np.conj(np.fft.rfft(a, 2 * n)))
    lag = int(np.argmax(np.concatenate([xc[-200:], xc[:201]]))) - 200
    like = float(np.dot(m, a) / (np.linalg.norm(m) * np.linalg.norm(a) + 1e-12))
    return dict(midi_db=round(db(m), 2), audio_db=round(db(a), 2), difference_db=round(db(m) - db(a), 2), per_16th_db=per,
                lag_samples=lag, likeness=round(like, 4),
                notes="per_16th_db: one pattern's 16ths (the first loop of each stretch skipped), MIDI minus audio")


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
