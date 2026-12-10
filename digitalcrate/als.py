"""A sketch as an Ableton Live set: one audio track per lane, an arrangement clip wherever that lane plays, at the
sketch's tempo, with muted lanes kept as muted tracks.

The set starts from Live's own empty template (DefaultLiveSet.als inside the installed Live app), so it has your
version's structure; nothing from Ableton is stored in this repo. Each lane's audio is the exact stem the sketchpad
renders (trimmed, tempo- and key-matched, faded, with your levels baked in), written next to the set; the clips
point into it, warped at the set's tempo so changing the tempo in Live still keeps them in time.
"""
import copy
import gzip
import re
import xml.etree.ElementTree as ET
from pathlib import Path

import numpy as np
import soundfile as sf

COLORS = {"Vocals": 26, "Vocal Atmospheres": 25, "Pads & Atmospheres": 16, "Strings & Orchestral": 14, "Chords & Keys": 13, "Bass & Sub": 2,
          "Percussion": 4, "Leads & Melodic": 9, "FX & Textures": 21}
WARP = {"beats": 0, "complex": 4, "pro": 6}


def template():
    apps = sorted(Path("/Applications").glob("Ableton Live*.app"), reverse=True)
    for a in apps:
        f = a / "Contents/App-Resources/Builtin/Templates/DefaultLiveSet.als"
        if f.exists():
            return f
    raise FileNotFoundError("Ableton Live isn't installed in /Applications (its empty set is the starting point)")


def spans(y, sr, bpm, total_beats, floor_db=-60.0):
    """Where a stem is sounding, in beats: [start, end) pairs snapped out to 16th notes; gaps under a beat bridged."""
    beat = 60.0 / bpm
    hop = int(sr * 0.01)
    m = np.abs(y).max(1) if y.ndim > 1 else np.abs(y)
    n = len(m) // hop
    if not n:
        return []
    env = m[: n * hop].reshape(n, hop).max(1)
    on = env > max(10 ** (floor_db / 20), env.max() * 10 ** (-50 / 20))
    out, k = [], 0
    while k < n:
        if not on[k]:
            k += 1
            continue
        j = k
        while j < n and on[j]:
            j += 1
        a, b = k * 0.01 / beat, j * 0.01 / beat
        if out and a - out[-1][1] < 1.0:
            out[-1][1] = b
        else:
            out.append([a, b])
        k = j
    q = 0.25
    return [[max(0.0, np.floor(a / q) * q), min(total_beats, np.ceil(b / q) * q)] for a, b in out]


def _text(v):
    """A value as text for the XML: control characters (track names from tags can hold them) are not well-formed."""
    return _CTRL.sub("", str(v))


_CTRL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


def _set(el, path, value):
    node = el.find(path)
    if node is None:
        raise KeyError(path)
    node.set("Value", _text(value))


CLIP = """<AudioClip Id="{id}" Time="{a}"><LomId Value="0" /><LomIdView Value="0" /><CurrentStart Value="{a}" /><CurrentEnd Value="{b}" />
<Loop><LoopStart Value="{ls}" /><LoopEnd Value="{le}" /><StartRelative Value="0" /><LoopOn Value="{loop}" /><OutMarker Value="{le}" /><HiddenLoopStart Value="{ls}" /><HiddenLoopEnd Value="{le}" /></Loop>
<Name Value="" /><Annotation Value="" /><Color Value="{color}" /><LaunchMode Value="0" /><LaunchQuantisation Value="0" />
<TimeSignature><TimeSignatures><RemoteableTimeSignature Id="0"><Numerator Value="4" /><Denominator Value="4" /><Time Value="0" /></RemoteableTimeSignature></TimeSignatures></TimeSignature>
<Envelopes><Envelopes /></Envelopes><ScrollerTimePreserver><LeftTime Value="0" /><RightTime Value="0" /></ScrollerTimePreserver>
<TimeSelection><AnchorTime Value="0" /><OtherTime Value="0" /></TimeSelection><Legato Value="false" /><Ram Value="false" />
<GrooveSettings><GrooveId Value="-1" /></GrooveSettings><Disabled Value="false" /><VelocityAmount Value="0" />
<FollowAction><FollowTime Value="4" /><IsLinked Value="true" /><LoopIterations Value="1" /><FollowActionA Value="4" /><FollowActionB Value="0" /><FollowChanceA Value="100" /><FollowChanceB Value="0" /><JumpIndexA Value="0" /><JumpIndexB Value="0" /><FollowActionEnabled Value="false" /></FollowAction>
<Grid><FixedNumerator Value="1" /><FixedDenominator Value="16" /><GridIntervalPixel Value="20" /><Ntoles Value="2" /><SnapToGrid Value="true" /><Fixed Value="false" /></Grid>
<FreezeStart Value="0" /><FreezeEnd Value="0" /><IsWarped Value="true" /><TakeId Value="0" /><IsInKey Value="false" /><ScaleInformation><Root Value="0" /><Name Value="0" /></ScaleInformation>
<SampleRef><FileRef><RelativePathType Value="1" /><RelativePath Value="" /><Path Value="" /><Type Value="2" /><LivePackName Value="" /><LivePackId Value="" /><OriginalFileSize Value="0" /><OriginalCrc Value="0" /></FileRef>
<LastModDate Value="0" /><SourceContext /><SampleUsageHint Value="0" /><DefaultDuration Value="{frames}" /><DefaultSampleRate Value="{sr}" /><SamplesToAutoWarp Value="0" /></SampleRef>
<Onsets><UserOnsets /><HasUserOnsets Value="false" /></Onsets><WarpMode Value="{warp}" /><GranularityTones Value="30" /><GranularityTexture Value="65" /><FluctuationTexture Value="25" />
<TransientResolution Value="6" /><TransientLoopMode Value="2" /><TransientEnvelope Value="{tenv}" /><ComplexProFormants Value="100" /><ComplexProEnvelope Value="128" />
<Sync Value="true" /><HiQ Value="true" /><Fade Value="true" />
<Fades><FadeInLength Value="0" /><FadeOutLength Value="0" /><ClipFadesAreInitialized Value="true" /><CrossfadeInState Value="0" /><FadeInCurveSkew Value="0" /><FadeInCurveSlope Value="0" /><FadeOutCurveSkew Value="0" /><FadeOutCurveSlope Value="0" /><IsDefaultFadeIn Value="true" /><IsDefaultFadeOut Value="true" /></Fades>
<PitchCoarse Value="0" /><PitchFine Value="0" /><SampleVolume Value="{gain}" />
<WarpMarkers><WarpMarker Id="0" SecTime="0" BeatTime="0" /><WarpMarker Id="1" SecTime="{sec1}" BeatTime="{beat1}" /></WarpMarkers>
<SavedWarpMarkersForStretched /><MarkersGenerated Value="false" /><IsSongTempoLeader Value="false" /><AutoWarpPending Value="false" /><WasMuted Value="false" /></AudioClip>"""


def write_set(dest, name, lanes, bpm, bars):
    """lanes: [{file (Path to a WAV in dest), label, category, mute, drums}] -> dest/<name>.als"""
    root = ET.parse(gzip.open(template())).getroot()
    ls = root.find("LiveSet")
    tracks = ls.find("Tracks")
    proto = tracks.find("AudioTrack")
    for t in list(tracks):
        if t.tag in ("AudioTrack", "MidiTrack", "GroupTrack"):
            tracks.remove(t)
    nxt = int(ls.find("NextPointeeId").get("Value"))
    total = bars * 4.0
    returns = [i for i, t in enumerate(list(tracks)) if t.tag == "ReturnTrack"]
    for k, lane in enumerate(lanes):
        t = copy.deepcopy(proto)
        t.set("Id", str(1000 + k))
        for el in t.iter():  # automation/modulation targets must be unique across the set
            if "Id" in el.attrib and pointee(el.tag):
                el.set("Id", str(nxt)); nxt += 1
        _set(t, "Name/EffectiveName", lane["label"])
        _set(t, "Name/UserName", lane["label"])
        color = COLORS.get(lane.get("category"), 0)
        _set(t, "Color", color)
        dc = t.find("DeviceChain")
        _set(dc, "Mixer/Speaker/Manual", "false" if lane.get("mute") else "true")
        y, sr = sf.read(str(lane["file"]), dtype="float32", always_2d=True)
        events = dc.find("MainSequencer/Sample/ArrangerAutomation/Events")
        secs = len(y) / sr
        for j, (a, b) in enumerate(spans(y, sr, bpm, total)):
            if b - a < 0.25:
                continue
            clip = ET.fromstring(CLIP.format(id=j, a=_num(a), b=_num(b), ls=_num(a), le=_num(b), loop="false", gain="1", tenv=100,
                                             color=color, frames=len(y), sr=sr,
                                             warp=WARP["beats" if lane.get("drums") else "complex"],
                                             sec1=f"{secs:.6f}", beat1=f"{secs * bpm / 60:.6f}"))
            _set(clip, "Name", lane["label"])
            _set(clip, "SampleRef/FileRef/RelativePath", lane["file"].name)
            _set(clip, "SampleRef/FileRef/Path", str(lane["file"]))
            _set(clip, "SampleRef/FileRef/OriginalFileSize", lane["file"].stat().st_size)
            _set(clip, "SampleRef/LastModDate", int(lane["file"].stat().st_mtime))
            events.append(clip)
        tracks.insert(len(tracks) - len(returns), t)
    ls.find("NextPointeeId").set("Value", str(nxt))
    # tempo: the dial and the tempo envelope's starting value
    main = ls.find("MainTrack") if ls.find("MainTrack") is not None else ls.find("MasterTrack")
    tempo = main.find("DeviceChain/Mixer/Tempo")
    _set(tempo, "Manual", _num(bpm))
    tid = tempo.find("AutomationTarget").get("Id")
    for env in main.iter("AutomationEnvelope"):
        if env.find("EnvelopeTarget/PointeeId").get("Value") == tid:
            for ev in env.iter("FloatEvent"):
                ev.set("Value", _num(bpm))
    tr = ls.find("Transport")
    _set(tr, "LoopStart", 0); _set(tr, "LoopLength", _num(total)); _set(tr, "LoopOn", "true")
    out = Path(dest) / f"{name}.als"
    xml = ET.tostring(root, encoding="unicode")
    with gzip.open(out, "wb") as f:
        f.write(('<?xml version="1.0" encoding="UTF-8"?>\n' + xml).encode("utf-8"))
    return out


def _clip(cid, c, color, drums, a, b):
    """An AudioClip looping c's file (exactly c["beats"] long) from a to b, warped 1:1 at the set's tempo.
    Warp mode: Beats, which at 1:1 plays the file as it is (Complex would process it even with nothing to stretch);
    Complex Pro only for a clip with a Transposition envelope, where Live has to shift the pitch. c["tenv"]: the track's
    Transients as Beats' Transient Envelope (100: none)."""
    info = sf.info(str(c["file"]))
    secs = info.frames / info.samplerate
    return ET.fromstring(CLIP.format(id=cid, a=_num(a), b=_num(b), ls="0", le=_num(c['beats']),
                                     loop="true", gain=f"{float(c.get('gain', 1)):.6f}", color=color,
                                     frames=info.frames, sr=info.samplerate, warp=WARP["pro" if c.get("pitch") else "beats"],
                                     tenv=int(c.get("tenv", 100)), sec1=f"{secs:.6f}", beat1=_num(c['beats'])))


def _transpose(clip, target, areas):
    """Pitch areas as the clip's Transposition envelope (Live: Clip View > Envelopes > Clip > Transposition): a step up
    or down in semitones over each area, 0 elsewhere. target: the track's TranspositionModulationTarget Id.
    areas: [(from beat, to beat, semitones)] in the clip's own beats, sorted, not overlapping. Event layout as Live
    writes a stepped envelope: one event far before the start, then two at each change (the old value, the new)."""
    at = lambda t: next((sm for a, b, sm in areas if a <= t < b), 0)
    first = at(0)
    merged, cur = [], first
    for t in sorted({x for a, b, _ in areas for x in (a, b) if x > 0}):
        merged.append((t, cur, at(t)))
        cur = at(t)
    events = [(-63072000, first)]
    for t, old, new_ in merged:
        if old != new_:
            events += [(t, old), (t, new_)]
    _envelope(clip, target, events)


# ---------------------------------------------------------------- the mixer's effects as Live's devices
# Device XML is the installed Live's own default preset (Core Library/Defaults/Audio Effects/<name>.adv), with the
# values set; nothing from Ableton is stored here. Numbers below that come from Live's files: EQ Eight's filter types
# (1 low cut 12 dB, 2 low shelf, 3 bell, 5 high shelf, 6 high cut 12 dB: as its factory presets use them), Delay's
# synced times (the index into 1, 2, 3, 4, 5, 6, 8, 16 sixteenths), Hybrid Reverb's routing (3: convolution only, as
# its convolution presets) and its EQ's band types (0: a cut, 1: a shelf).
SIXTEENTHS = {"1/16": 0, "1/8": 1, "3/16": 2, "1/4": 3}
DEVICES = ("EQ Eight", "Delay", "Hybrid Reverb")


def _core():
    return template().parents[2] / "Core Library"


_XML = {}


def _cached(key, make):
    """An element parsed once (Live's files don't change under us); every caller gets its own copy."""
    if key not in _XML:
        _XML[key] = make()
    return copy.deepcopy(_XML[key])


def device(name):
    """Live's own preset of an audio effect, as its device element (a fresh copy): its default preset, or for a
    device Live ships no default for (Compressor, Multiband Dynamics...) the first of its factory presets; the
    builders below then set every value they depend on."""
    def make():
        f = _core() / "Defaults" / "Audio Effects" / f"{name}.adv"
        if not f.exists():
            more = sorted((_core() / "Devices" / "Audio Effects" / name).glob("*.adv"))
            if not more:
                raise FileNotFoundError(f"Live's {name} presets aren't where they are expected")
            f = more[0]
        return ET.parse(gzip.open(f)).getroot()[0]
    return _cached(("device", name), make)


def devices_ok():
    """Raises FileNotFoundError when the devices the effects need can't be taken from the installed Live."""
    for n in DEVICES:
        device(n)


def _par(dev, name, value):
    el = dev.find(f"{name}/Manual")
    if el is None:
        el = dev.find(name)  # (a plain setting, not a control that can be automated)
    if el is None or el.get("Value") is None:
        raise KeyError(f"{dev.tag} has no parameter {name}")
    el.set("Value", ("true" if value else "false") if isinstance(value, bool) else str(value) if isinstance(value, int) else f"{float(value):.6f}")


def eq8(bands, on=True):
    """EQ Eight with only these bands on. bands: [(mode, Hz, gain dB, Q)], at most 8. Adaptive Q is off, so a bell's
    width doesn't change with its gain (the mixer's doesn't)."""
    d = device("EQ Eight")
    _par(d, "On", bool(on))
    _par(d, "AdaptiveQ", False)
    for i in range(8):
        for side in ("ParameterA", "ParameterB"):
            _par(d, f"Bands.{i}/{side}/IsOn", False)
    for i, (mode, hz, gain, q) in enumerate(bands):
        b = f"Bands.{i}/ParameterA"
        _par(d, f"{b}/IsOn", True); _par(d, f"{b}/Mode", int(mode)); _par(d, f"{b}/Freq", hz)
        _par(d, f"{b}/Gain", gain); _par(d, f"{b}/Q", q)
    return d


def mixer_eq8(bands, on=True):
    """Optional eight Web Audio bands mapped to Live's corresponding filter modes."""
    from . import mixfx
    modes = dict(highpass=1, lowshelf=2, peaking=3, highshelf=5, lowpass=6)
    d = eq8([], on)
    for i, band in enumerate(mixfx.eq8_bands(bands)):
        b = f"Bands.{i}/ParameterA"
        for key, value in (("IsOn", band["on"]), ("Mode", modes[band["type"]]), ("Freq", band["hz"]),
                           ("Gain", band["gain"]), ("Q", 10 ** (band["q"] / 20) if band["type"] in ("lowpass", "highpass")
                            else 0.7071 if band["type"] in ("lowshelf", "highshelf") else band["q"])):
            _par(d, f"{b}/{key}", value)
    return d


def insert_delay(delay):
    d = mixer_delay(delay.get("note"), delay.get("feedback", 0.35), delay["amount"])
    _par(d, "DryWet", 1.0)
    return rack([("Dry", [], 1.0), ("Delay", [d], float(delay["amount"]))], name="Delay insert")


def insert_reverb(reverb, dest):
    lv = _rv_level(reverb)
    r = convolver(reverb["ir"], dest, reverb["wet"], level=lv)
    _par(r, "DryWet", 1.0)
    return rack([("Dry", [], 1.0), ("Reverb", [r], float(reverb["wet"]) * lv / HR_WET)], name="Reverb insert")


def mixer_eq(gains, on=True):
    """The mixer's EQ: low shelf 200 Hz, bell 1 kHz (Q 0.8), high shelf 5 kHz; past -6 dB on the high knob also its
    low-pass (mixfx.eq_lowpass_hz: two Butterworth stages, 24 dB an octave) as bands 4 and 5, each a 12 dB high cut at
    Q 0.7071 (EQ Eight's cuts are 12 or 48 dB: two 12s are the mixer's pair), left off when the mixer's is. The EQ is
    set as the track first plays (no automation), so the cutoff is fixed with it. Not measured in Live: a bounce
    should confirm it."""
    from . import mixfx
    lo, mid, hi = (max(-15.0, min(15.0, float(g))) for g in gains)
    hz = mixfx.eq_lowpass_hz(hi)
    return eq8([(2, 200, lo, 0.7071), (3, 1000, mid, 0.8), (5, 5000, hi, 0.7071)] + ([(6, hz, 0.0, 0.7071)] * 2 if hz else []), on)


def delay_wet(amount):
    """Delay's Dry/Wet for the mixer's delay amount (the echoes' level beside the untouched dry sound).
    Measured in Live 12 (livecal, a bounce of the calibration set): with DryWetMode 0 the knob at w plays the dry at
    cos^2(w pi/2) and the echoes at sin^2(w pi/2) (25%: 0.854 and 0.145; 50%: 0.5 and 0.5). So the echoes are `amount`
    of the dry at w = 2/pi atan(sqrt(amount)); the dry then plays at 1 / (1 + amount), which the exporter makes up in
    the clips' gain. (DryWetMode 1, Live's equal-loudness option, measured 0.974 and 0.225 at 25%: not used.)"""
    import math
    return 2 / math.pi * math.atan(math.sqrt(max(0.0, float(amount))))


# Hybrid Reverb as convolver() sets it, measured the same way (two bounces). All wet, it plays our impulse response
# 3.0 dB down (HR_WET) in every band, its shape and decay kept, 3 samples late; ConvoAlgoBlend changes nothing in
# convolution-only routing. Its Dry/Wet knob at w plays the dry at cos(pi/2 s) and the reverb at sin(pi/2 s) x HR_WET,
# with s = sin^2(w pi/2) (measured dry 0.9993, 0.9737, 0.228, 0.0384 at 10, 25, 75, 90%, and the reverb 0.038, 0.228,
# 0.9735, 0.999 of its all-wet level: the formula's own numbers to three places).
# Its EQ section is not the mixer's filters: a cut at slope 1 is a plain Butterworth (Q 0.707; Calibration 1's EQ on
# against EQ off, within 0.03 dB of one from 63 Hz to 12.5 kHz), where the page's biquads (Q 1 dB) rise 1.9 dB at
# 250 Hz and 1.8 dB at 8 kHz before they fall. That cost the reverb 1.8 to 2 dB (Calibration 5: -3.8 dB at 160-200 Hz,
# -3.7 at 8-10 kHz, -0.26 at 1 kHz). So the EQ is off and the export's response file has the mixer's filters in it
# (mixfx.reverb_filtered); with the EQ off Hybrid plays the file flat: -3.04 dB at every band and time, 2 samples late.
# And it plays every file at the same loudness, whatever the file's own (Calibration 6): the filtered plate, 1.736 dB
# quieter than the unfiltered one (RMS over both sides together), came out at -1.29 dB instead of -3.04, the same on
# both sides (per side its loss is 1.69 and 1.78 dB; by peak 1.61): so it scales a file by its energy, both sides as
# one. HR_WET is for a file at level 1 (ir_level), as the mixer's unfiltered response is (reverb_ir scales it so);
# any other file plays at HR_WET / its level, which reverb_wet's level and the rack's reverb chain take back out.
HR_WET = 0.708


def ir_level(ir):
    """An impulse response's level as Hybrid Reverb weighs it (see HR_WET): sqrt(sum of x^2 over both sides / 2), 1
    for the mixer's unfiltered response. ir: (channels, n), or a WAV's path. -> float (1 for a silent or missing file)"""
    if not isinstance(ir, np.ndarray):
        try:
            import soundfile as sf
            ir = sf.read(str(ir), dtype="float64", always_2d=True)[0].T
        except (OSError, RuntimeError):
            return 1.0
    x = np.asarray(ir, np.float64)
    x = x if x.ndim == 2 else x[None]
    e = float((x * x).sum()) / (2 if x.shape[0] == 2 else 1)            # (a mono file: taken as one side, both sides played)
    return float(np.sqrt(e)) if e > 1e-12 else 1.0


def _rv_level(rv):
    return float(rv["level"]) if rv.get("level") else ir_level(rv["ir"]) if rv.get("ir") else 1.0


def reverb_wet(ratio, level=1.0):
    """Hybrid Reverb's Dry/Wet for a reverb `ratio` times as loud as the dry sound (the mixer's 0.9 x amount), from
    the curve above, and what the knob leaves of the dry (the exporter makes that up after it). level: the file's
    (ir_level), which Hybrid divides out.
    -> (Dry/Wet 0..1, the dry's gain)"""
    import math
    x = math.atan(max(0.0, float(ratio)) * float(level) / HR_WET)       # pi/2 s: tan of it is the wanted wet over dry
    s_ = min(1.0, x / (math.pi / 2))
    return 2 / math.pi * math.asin(math.sqrt(s_)), math.cos(x)


DELAY_FILTER = (221.0, 9.0)   # Hz, width: Live's band-pass standing in for the mixer's 4.5 kHz low-pass, as below


def mixer_delay(note, feedback, amount):
    """The mixer's delay on its own track: one synced note value on both sides, its feedback, the echoes filtered.
    Live's filter is a band-pass; measured (second calibration bounce, 18 settings), its upper edge sits at
    frequency x 2^(width / 2): 200 Hz width 9, 280/8 and 400/7 (all 4.5 kHz) measure alike. The mixer's low-pass has
    a small peak before it falls (+0.9 dB at 2 kHz, +1.7 at 4 kHz, -0.3 at 5 kHz, -10 at 8 kHz, -21 at 12 kHz), which
    a band-pass edge can't follow. Closest measured: the 4.5 kHz edge, 1.87 dB RMS off over ten frequencies (-1.0,
    -3.8, -3.8, -1.5, -0.5 dB at 2, 4, 5, 8, 12 kHz). Between that row and the 6.3 kHz one, an edge at 5 kHz comes to
    1.60 dB (-1.0, -3.3, -3.0, +0.2, +1.4): worked out from the two rows, not measured itself, and a small gain. So
    DELAY_FILTER: 221 Hz at the full width of 9 (the low edge then 10 Hz). Each echo is 3 dB short around 4 to 5 kHz,
    and each repeat again. The time index and the feedback measured exact."""
    d = device("Delay")
    k = SIXTEENTHS.get(note, 1)
    _par(d, "DelayLine_Link", True); _par(d, "DelayLine_PingPong", False)
    for side in "LR":
        _par(d, f"DelayLine_Sync{side}", True); _par(d, f"DelayLine_SyncedSixteenth{side}", k)
        _par(d, f"DelayLine_Offset{side}", 0.0)
    _par(d, "Feedback", max(0.0, min(0.95, float(feedback))))
    _par(d, "Filter_On", True); _par(d, "Filter_Frequency", DELAY_FILTER[0]); _par(d, "Filter_Bandwidth", DELAY_FILTER[1])
    _par(d, "Modulation_AmountTime", 0.0); _par(d, "Modulation_AmountFilter", 0.0)
    _par(d, "DryWet", delay_wet(amount))
    d.find("DryWetMode").set("Value", "0")
    return d


def convolver(ir, dest, wet=1.0, eq=False, level=None):
    """Hybrid Reverb on a track, playing only an impulse response file of ours (a WAV under dest): no algorithm, no
    pre-delay, no shaping of the response. The file holds the mixer's filters round its convolver already
    (mixfx.reverb_filtered), so the device's own EQ is off. Its bands are still written as a 180 Hz low cut and a
    9 kHz high cut (band type 0, slope 1: 12 dB per octave), the first calibrations' setting: eq=True switches them on
    (Calibrations 1 and 2, which play the response unfiltered; about 2 dB short of the mixer, see HR_WET).
    wet: how loud the reverb is to be beside the dry sound (the mixer's 0.9 x amount); the Dry/Wet knob is set for
    it from the curve measured in Live (reverb_wet, at the file's level: ir_level, read from it unless given), and the
    exporter makes up the dry after it."""
    ir = Path(ir)
    d = device("Hybrid Reverb")
    h = d.find("ImpulseResponseHandler")
    ref = h.find("SampleSlot/Value/SampleRef")
    if ref is None:
        raise FileNotFoundError("Live's default Hybrid Reverb preset holds no impulse response to replace")
    _sample_ref(ref, ir, dest)
    two = h.find("SampleSlotTrueStereo/Value")  # (a second file for the right input: ours is one stereo file)
    for c in list(two):
        two.remove(c)
    _set(d, "UserName", "")
    _set(d, "Convolution_IrPostProcessingOn", "false")
    _par(d, "Routing", 3)
    _par(d, "PreDelay_Sync", False); _par(d, "PreDelay_Time", 0.0); _par(d, "PreDelay_FeedbackTime", 0.0)
    _par(d, "Eq_On", bool(eq)); _par(d, "Eq_PreAlgo", False)
    _par(d, "Eq_LowBandType", 0); _par(d, "Eq_LowBandFrequency", 180.0); _par(d, "Eq_LowBandGain", 1.0); _par(d, "Eq_LowBandSlope", 1)
    _par(d, "Eq_HighBandType", 0); _par(d, "Eq_HighBandFrequency", 9000.0); _par(d, "Eq_HighBandGain", 1.0); _par(d, "Eq_HighBandSlope", 1)
    _par(d, "Eq_Peak1Gain", 1.0); _par(d, "Eq_Peak2Gain", 1.0)
    _par(d, "Vintage", 0); _par(d, "StereoWidth", 1.0); _par(d, "BassMono", False)
    _par(d, "Send", 1.0); _par(d, "DryWet", reverb_wet(wet, ir_level(ir) if level is None else level)[0])
    return d


def series_makeup(delay=None, reverb=None):
    """What a Delay then a Hybrid Reverb on a track leave of the dry sound, turned back up: each Dry/Wet turns it down
    (delay_wet: to 1 / (1 + amount); reverb_wet), and the exporter puts this in the clips' gain, or for a track with
    harmonics on the harmonics rack's chains (stems.export). delay: {amount}, reverb: {wet, ir or level} (either may
    be None)."""
    return (1 + float(delay["amount"]) if delay else 1.0) * (1 / reverb_wet(reverb["wet"], _rv_level(reverb))[1] if reverb else 1.0)


def delay_reverb_rack(delay, reverb, dest, gain=1.0):
    """The mixer's delay and reverb side by side, as it plays them: each fed the part after its fader, the echoes and
    the reverb added to it (so the echoes are not reverberated). An Audio Effect Rack of three chains: "Dry" (empty),
    "Delay" (mixer_delay all wet) and "Reverb" (convolver all wet), at the levels the mixer gives them beside the dry
    sound: the echoes at amount (the Delay all wet plays them at 1: delay_wet's sin^2), the reverb at wet x level /
    HR_WET (all wet it plays the response HR_WET / its level: ir_level). Both all-wet levels are the measured ones (livecal); the rack's
    chains are plain gains. gain: on every chain (write_mashup takes the clips' series make-up back out with it).
    delay: {note, feedback, amount}; reverb: {ir, wet}."""
    d = mixer_delay(delay.get("note"), delay.get("feedback", 0.35), delay["amount"])
    _par(d, "DryWet", 1.0)
    lv = _rv_level(reverb)
    r = convolver(reverb["ir"], dest, reverb["wet"], level=lv)
    _par(r, "DryWet", 1.0)
    g = float(gain)
    return rack([("Dry", [], g), ("Delay", [d], float(delay["amount"]) * g), ("Reverb", [r], float(reverb["wet"]) * lv / HR_WET * g)],
                name="Delay & Reverb")


# ---------------------------------------------------------------- the rest of the mixer: harmonics, duck, glue, master
# Not switched on in the export yet (stems.export's extras): their settings are to be chosen from a bounce of the
# second calibration set (livecal), which is also what proves that Live opens these elements. Structure from Live's
# own files: Saturator and Roar from their default presets, Compressor and Multiband Dynamics from a factory preset,
# an Audio Effect Rack as a set holds one (from a set in Live's lessons), a group track and a side-chain's routing
# from Live's "Podcast & Radio" template.

def saturator(kind=0, drive=0.0, out=0.0, wet=1.0):
    """Saturator as a plain shaper: curve type `kind` (its Type index), drive and output in dB, the Color section,
    the DC filter and the output clipper off."""
    d = device("Saturator")
    _par(d, "On", True); _par(d, "Type", int(kind)); _par(d, "PreDrive", float(drive)); _par(d, "PostDrive", float(out))
    _par(d, "PreDcFilter", False); _par(d, "ColorOn", False); _par(d, "BaseDrive", 0.0); _par(d, "ColorDepth", 0.0)
    _par(d, "PostClip", 0); _par(d, "DryWet", float(wet))
    _set(d, "Oversampling", "true")
    return d


def roar(kind=0, amount=0.5, bias=0.0, trim=1.0):
    """Roar as one shaper and nothing else: stage 1's curve `kind` (its Shaper_Type index), amount and bias; its
    filter, tone, feedback, modulation and output compressor off or at rest; all wet."""
    d = device("Roar")
    _par(d, "On", True); _par(d, "Input_InputGain", 1.0); _par(d, "Input_ToneAmount", 0.0); _par(d, "Input_ColorOn", False)
    _par(d, "Input_RoutingMode", 0)
    _par(d, "Stage1_On", True); _par(d, "Stage1_Shaper_On", True); _par(d, "Stage1_Shaper_Type", int(kind))
    _par(d, "Stage1_Shaper_Amount", float(amount)); _par(d, "Stage1_Shaper_Bias", float(bias)); _par(d, "Stage1_Shaper_Trim", float(trim))
    _par(d, "Stage1_Filter_On", False)
    _par(d, "Feedback_FeedbackAmount", 0.0); _par(d, "GlobalModulationAmount", 0.0)
    _par(d, "Output_CompressionAmount", 0.0); _par(d, "Output_OutputGain", 1.0); _par(d, "Output_DryWet", 1.0)
    return d


def _sidechain(d, source):
    """Switch a device's side-chain to another track's sound after its devices. source: (the track's Id, its name)."""
    sc = d.find("SideChain")
    if sc is None:
        raise KeyError(f"{d.tag} has no side-chain")
    _par(sc, "OnOff", bool(source))
    r = sc.find("RoutedInput/Routable")
    if source:
        _set(r, "Target", f"AudioIn/Track.{int(source[0])}/PostFxOut")
        _set(r, "UpperDisplayString", str(source[1])); _set(r, "LowerDisplayString", "Post FX")
    else:
        _set(r, "Target", "AudioIn/None"); _set(r, "UpperDisplayString", "No Output"); _set(r, "LowerDisplayString", "")
    _par(sc, "RoutedInput/Volume", 1.0); _par(sc, "DryWet", 1.0)


def compressor(threshold=-18.0, ratio=2.0, attack=30.0, release=250.0, knee=12.0, model=0, lookahead=0, makeup=0.0,
               sidechain=None, sc_lowpass=None):
    """Compressor: threshold and knee in dB, attack and release in ms, model 0 peak / 1 RMS, lookahead its index
    (0, 1, 2 for 0, 1 and 10 ms), no automatic make-up. sidechain: (track Id, name) keys it from that track;
    sc_lowpass: Hz, filters the key with the side-chain EQ's low-pass (taken to be SideChainEq_Mode 5)."""
    d = device("Compressor")
    _par(d, "On", True); _par(d, "Threshold", 10 ** (float(threshold) / 20)); _par(d, "Ratio", float(ratio))
    _par(d, "ExpansionRatio", 1.0); _par(d, "Attack", float(attack)); _par(d, "Release", float(release))
    _par(d, "AutoReleaseControlOnOff", False); _par(d, "Gain", float(makeup)); _par(d, "GainCompensation", False)
    _par(d, "DryWet", 1.0); _par(d, "Model", int(model)); _par(d, "LogEnvelope", True); _par(d, "Knee", float(knee))
    _par(d, "LookAhead", int(lookahead)); _par(d, "SideListen", False)
    _sidechain(d, sidechain)
    _par(d, "SideChainEq_On", bool(sc_lowpass))
    if sc_lowpass:
        _par(d, "SideChainEq_Mode", 5); _par(d, "SideChainEq_Freq", float(sc_lowpass)); _par(d, "SideChainEq_Q", 0.7071)
    return d


def multiband_low(split=120.0, threshold=-24.0, ratio=-0.75, attack=10.0, release=100.0, sidechain=None, peak=True, soft=False):
    """Multiband Dynamics working on the lows only: the band under `split` Hz is compressed above `threshold` (dB)
    by `ratio` (the device's own -1..1 number), the other two bands left alone. sidechain: (track Id, name)."""
    d = device("Multiband Dynamics")
    _par(d, "On", True); _par(d, "SplitLowMid", float(split)); _par(d, "SplitMidHigh", 6000.0)
    _set(d, "SplitLowMidOn", "true"); _set(d, "SplitMidHighOn", "true")
    _par(d, "SoftKnee", bool(soft)); _par(d, "EnvelopeIsPeak", bool(peak)); _par(d, "OutputGain", 0.0)
    _par(d, "GlobalAmount", 1.0); _par(d, "GlobalTime", 1.0)
    for b in ("Low", "Mid", "High"):
        _par(d, f"Gain{b}", 0.0); _par(d, f"InputGain{b}", 0.0); _set(d, f"Solo{b}", "false"); _par(d, f"Active{b}", True)
        _par(d, f"BelowThreshold{b}", -80.0); _par(d, f"BelowRatio{b}", 0.0)
        _par(d, f"AboveThreshold{b}", float(threshold) if b == "Low" else 0.0)
        _par(d, f"AboveRatio{b}", float(ratio) if b == "Low" else 0.0)
        _par(d, f"Attack{b}", float(attack)); _par(d, f"Release{b}", float(release))
    _set(d, "SideListen", "false")
    _sidechain(d, sidechain)
    return d


def limiter(ceiling=-3.0, release=100.0):
    """Limiter: its ceiling in dB, no gain, a fixed release in ms."""
    d = device("Limiter")
    _par(d, "On", True); _par(d, "Gain", 0.0); _par(d, "Ceiling", float(ceiling)); _par(d, "Release", float(release))
    _par(d, "AutoRelease", False); _par(d, "Maximize", False)
    return d


def harm_filters(kind="drive", stage="post", pad=0.0):
    """The filters round a harmonics shaper, as EQ Eights. drive: after it, two 110 Hz low cuts. oct: before it
    ("pre") two 100 Hz high cuts; after it two 50 Hz low cuts and a 240 Hz high cut. (12 dB each: the mixer's
    are pairs of 12 dB filters; Q as theirs.) pad: dB taken off everything before the shaper and put back after
    it, as a low shelf up at 22 kHz (a band whose gain measured exact): it keeps the shaper in the range of levels
    where it measured clean."""
    if kind != "oct":
        return eq8([(1, 110, 0, 1.122), (1, 110, 0, 1.122)])
    shelf = [(2, 22000, -pad if stage == "pre" else pad, 0.7071)] if pad else []
    if stage == "pre":
        return eq8([(6, 100, 0, 0.7071), (6, 100, 0, 0.7071)] + shelf)
    return eq8([(1, 50, 0, 0.7071), (1, 50, 0, 0.7071), (6, 240, 0, 0.7071)] + shelf)


def _rack_template():
    """An empty Audio Effect Rack with one chain, as a Live set holds it: the smallest one in the sets Live ships
    (its lessons), its devices, preset reference and macro names cleared."""
    def make():
        root = _core() / "Lessons"
        for f in sorted(root.rglob("*.als"), key=lambda f: f.stat().st_size):
            if b"AudioEffectGroupDevice" not in gzip.open(f).read():
                continue
            racks = [r for r in ET.parse(gzip.open(f)).getroot().iter("AudioEffectGroupDevice")
                     if r.find("Branches") is not None and len(r.find("Branches")) and not len(r.find("ReturnBranches"))
                     and not list(r.iter("KeyMidi"))]
            if not racks:
                continue
            r = min(racks, key=lambda r: sum(1 for _ in r.iter()))
            br = r.find("Branches")
            for b in list(br)[1:]:
                br.remove(b)
            for dv in br[0].iter("Devices"):
                for c in list(dv):
                    dv.remove(c)
            for e in r.iter("LastPresetRef"):
                for c in list(e.find("Value")):
                    e.find("Value").remove(c)
            for e in r.iter("LomId"):
                e.set("Value", "0")
            for i in range(16):
                if r.find(f"MacroDisplayNames.{i}") is not None:
                    r.find(f"MacroDisplayNames.{i}").set("Value", f"Macro {i + 1}")
            snaps = r.find("MacroVariations/MacroSnapshots")
            if snaps is not None:
                for c in list(snaps):
                    snaps.remove(c)
            _set(r, "UserName", "")
            return r
        raise FileNotFoundError("no Audio Effect Rack found in Live's lesson sets to build on")
    return _cached(("rack",), make)


def rack(chains, name=""):
    """An Audio Effect Rack whose chains play side by side. chains: [(name, [device elements], volume as a gain)].
    Ids inside are set when the rack is put on a track (_insert)."""
    r = _rack_template()
    _set(r, "UserName", name)
    br = r.find("Branches")
    proto = br[0]
    br.remove(proto)
    for k, (nm, devs, vol) in enumerate(chains):
        b = copy.deepcopy(proto)
        b.set("Id", str(k))
        _set(b, "Name/EffectiveName", nm); _set(b, "Name/UserName", nm)
        _set(b, "IsSelected", "true" if k == 0 else "false")
        _set(b, "MixerDevice/Volume/Manual", f"{max(0.0003162277571, min(1.99, float(vol))):.6f}")
        _set(b, "MixerDevice/Speaker/Manual", "true")
        _set(b, "MixerDevice/Panorama/Manual", "0")  # (the chain borrowed from Live's lesson set is panned: found in the bounce as -3.1 dB on the left)
        inner = b.find("DeviceChain")[0].find("Devices")
        for i, d in enumerate(devs):
            d.set("Id", str(i))
            inner.append(d)
        br.append(b)
    return r


HARM_GAIN = {"drive": 0.35, "oct": 1.35}     # the mixer's own gain on each harmonics path (mixfx.HARM)

# The settings of the mixer's harmonics, glue, master and duck as Live devices, from the second calibration bounce
# (livecal, Live 12.2; distances are RMS dB as livecal.analyze2 defines them).
#
# drive: Saturator's Soft Sine (type 1). Its drive is a plain gain before the curve (drive 18 at a level measures
#   exactly as drive 24 at 6 dB less), and its ceiling is the mixer's (+0.1 dB when clipped flat). Of the measured
#   drives 24 dB came closest to tanh(18x): 2.65 dB over the first five harmonics, but 2.2 dB too loud below the
#   clip. Between the measured tables, 23 dB needs no trim (0.5 dB) at 2.67 dB: once the tone clips (above about
#   -24 dB in) the fundamental, 3rd and 5th are within 0.5 dB; below that Live's weak harmonics differ by 2 to 6 dB.
# oct: Roar's shaper type 6 turns the signal the same way up as the mixer's |x|: at amount 25% the 2nd and 4th
#   harmonics are 8.2 dB up, within 0.1 dB of each other, for inputs up to -24 dB (1.25 dB over the whole test; by
#   -6 dB in it squashes: 2nd -4 dB, 4th +1 dB). So the chain is padded by 12 dB round the Roar (harm_filters) and
#   trimmed by -8.23 dB. Types 5 and the rest are not rectifiers (25 dB off). The padded chain itself is not measured.
# glue: the Compressor in peak mode with the knee at 12 comes closest at threshold -12, not the mixer's -18 (its
#   knee starts at the threshold, Live's is centered): 0.81 dB over time; held tones at -12, -6 and -1 dB are turned
#   down 1.2, 2.9 and 4.8 dB against the mixer's 0.6, 2.6 and 4.9. At the mixer's 30 ms and 250 ms Live was about 3
#   times slower to grab and 4 to 8 times slower to let go (the mixer's compressor speeds up by itself), so attack
#   and release are shortened to 10 and 60 ms: scaled from the curves, not measured themselves.
# limiter: a Compressor at -3 dB, ratio 20, 1 ms, 100 ms: 0.15 dB (-1.75 dB against the mixer's -1.79 on a tone
#   at -1 dB); the Limiter device 0.18 dB.
# duck: a full-band Compressor keyed from the drums' lows comes closest, and only for the default depth: threshold
#   -24, ratio 4 takes 2.8 dB off the bass's 70 Hz against the mixer's 2.7 (0.64 dB over time), but takes the same
#   off 300 Hz, where the mixer takes 0.8; its depth follows how loud the drums are, where the mixer's is fixed once
#   they are loud enough (a kick 6 dB quieter than the test's would not duck at all). No measured setting reaches
#   the deeper depths (most: 4.2 dB at -30, ratio 2). Multiband Dynamics took 14 to 23 dB off. Not good enough to
#   be on by default.
EXTRAS = dict(drive=dict(type=1, drive=23.0, level=1.0), oct=dict(type=6, amount=0.25, pad=12.0, level=10 ** (-8.23 / 20)),
              glue=dict(threshold=-12.0, knee=12.0, model=0, attack=10.0, release=60.0),
              limiter=dict(threshold=-3.0, ratio=20.0, attack=1.0, release=100.0, knee=0.0),
              duck=dict(threshold=-24.0, ratio=4.0, attack=10.0, release=100.0, knee=6.0, lowpass=100.0,
                        deep=dict(threshold=-30.0, ratio=2.0)))
DEFAULT_EXTRAS = ("harmonics", "glue", "master")   # what the export writes unless told otherwise: the duck is left out
MASTER_LEVEL = 0.9          # the mixer's own level before its master chain (mixfx.MASTER_LEVEL)


def harmonics_rack(kind, amount, shaper=None, level=None, gain=1.0):
    """The mixer's harmonics as a rack of two chains: "Dry" (the part as it comes in: the mixer adds the harmonics back
    before its EQ, so the EQ goes after the rack) and "Harmonics" or "Octave" (the shaper between its filters) at the
    mixer's own gain for that path x amount x level.
    shaper: the device standing in for the mixer's shaper, and level: what it needs on top to sit as loud as the
    mixer's (both from EXTRAS unless given: the calibration set gives its own); gain: a level for the whole rack
    (both chains), where the mixer turns the part down to make room."""
    kind = "oct" if kind == "oct" else "drive"
    K = EXTRAS[kind]
    pad = K.get("pad", 0.0) if shaper is None else 0.0
    if shaper is None:
        shaper = roar(K["type"], K["amount"]) if kind == "oct" else saturator(K["type"], K["drive"])
    level = K["level"] if level is None else level
    wet = ([harm_filters("oct", "pre", pad)] if kind == "oct" else []) + [shaper, harm_filters(kind, "post", pad)]
    return rack([("Dry", [], float(gain)),
                 ("Octave" if kind == "oct" else "Harmonics", wet, HARM_GAIN[kind] * float(amount) * float(level) * float(gain))],
                name="Harmonics")


def glue_device(up=0.0):
    """The mixer's glue (Web Audio's compressor at -18 dB, knee 12, ratio 2) as the Compressor that measured
    closest to it (EXTRAS). up: dB added to its threshold."""
    g = EXTRAS["glue"]
    return compressor(g["threshold"] + up, 2.0, g["attack"], g["release"], g["knee"], g["model"])


def master_chain():
    """The mixer's master as devices for the Main track: a 30 Hz low cut and the 12 kHz shelf, the glue, the limiter
    (EXTRAS). The mixer turns the mix down to 0.9 before this chain; on Main the fader comes after the devices, so
    the thresholds are raised by that much (0.92 dB) and the fader is to be set to 0.9."""
    import math
    up = -20 * math.log10(MASTER_LEVEL)
    l = EXTRAS["limiter"]
    return [eq8([(1, 30, 0, 0.707), (5, 12000, -1.5, 0.7071)]), glue_device(up),
            compressor(l["threshold"] + up, l["ratio"], l["attack"], l["release"], l["knee"])]


def duck_device(source, depth=3.0):
    """The bass duck as a Compressor keyed from the drums track's lows. source: (track Id, name). depth: the mixer's
    dB; only the default 3 dB has a measured setting close to it, deeper ones get the deepest measured (EXTRAS)."""
    K = dict(EXTRAS["duck"], **(EXTRAS["duck"]["deep"] if float(depth) > 4.5 else {}))
    return compressor(K["threshold"], K["ratio"], K["attack"], K["release"], K["knee"], 0, sidechain=source, sc_lowpass=K["lowpass"])


def _group_template():
    def make():
        f = _core() / "Templates" / "Podcast & Radio.als"
        if not f.exists():
            raise FileNotFoundError("Live's Podcast & Radio template (the pattern for a group track) isn't there")
        root = ET.parse(gzip.open(f)).getroot()
        g = root.find("LiveSet/Tracks/GroupTrack")
        if g is None:
            raise FileNotFoundError("Live's Podcast & Radio template holds no group track")
        for c in list(g.find("DeviceChain/DeviceChain/Devices")):
            g.find("DeviceChain/DeviceChain/Devices").remove(c)
        for e in g.iter("AutomationEnvelopes"):
            for c in list(e.find("Envelopes") if e.find("Envelopes") is not None else ()):
                e.find("Envelopes").remove(c)
        return g
    return _cached(("group",), make)


def _group(gid, name, proto, n_scenes, color=0):
    """A group track (Id gid) for a set whose audio tracks look like proto: as many sends as they have, a slot per
    scene, no devices."""
    g = _group_template()
    g.set("Id", str(gid))
    _set(g, "Name/EffectiveName", name); _set(g, "Name/UserName", name); _set(g, "Color", color)
    _set(g, "TrackGroupId", -1); _set(g, "TrackUnfolded", "true")
    sends = g.find("DeviceChain/Mixer/Sends")
    for c in list(sends):
        sends.remove(c)
    for h in proto.find("DeviceChain/Mixer/Sends"):
        sends.append(copy.deepcopy(h))
    slots = g.find("Slots")
    sp = copy.deepcopy(slots[0])
    for c in list(slots):
        slots.remove(c)
    for k in range(n_scenes):
        e = copy.deepcopy(sp)
        e.set("Id", str(k))
        slots.append(e)
    _set(g, "DeviceChain/Mixer/Volume/Manual", "1"); _set(g, "DeviceChain/Mixer/Speaker/Manual", "true")
    return g


# ---------------------------------------------------------------- drum racks: a Drum Rack on a MIDI track, MIDI clips
# Every element from Live's own files, read at run time: the MIDI track from the empty template set (as the audio
# track), the Drum Rack and its pad (chain) frame from a set Live ships that holds a plain Drum Rack (no return chains,
# no macros in use: the demo song in its lessons), the pad's device from the Drum Sampler's default preset with the
# sample reference as a factory Drum Rack's Drum Sampler holds one, Utility from its factory presets, the MIDI clip
# from a set in the lessons. A pad's note: Live writes ReceivingNote as 128 minus the note (a set's Drum Rack: the pad
# named Kick on 92 plays note 36, the first its clips use).


def _lesson_sets():
    return sorted((_core() / "Lessons").rglob("*.als"), key=lambda f: f.stat().st_size)


def _drum_parts():
    """(an empty Drum Rack as a set holds one, a pad's frame without its device): the plainest Drum Rack in Live's
    lesson sets (no return chains, macros unnamed, every pad a single device with no sends)."""
    def make():
        for f in _lesson_sets():
            if b"DrumGroupDevice" not in gzip.open(f).read():
                continue
            for r in ET.parse(gzip.open(f)).getroot().iter("DrumGroupDevice"):
                rb, br = r.find("ReturnBranches"), r.find("Branches")
                if rb is None or len(rb) or br is None or not len(br):
                    continue
                if any(not (e.get("Value") or "").startswith("Macro ") for e in r if e.tag.startswith("MacroDisplayNames.")):
                    continue
                frame = next((b for b in br if len(b.find("DeviceChain/MidiToAudioDeviceChain/Devices")) == 1
                              and b.find("MixerDevice/SendInfos") is not None and not len(b.find("MixerDevice/SendInfos"))), None)
                if frame is None:
                    continue
                frame = copy.deepcopy(frame)
                devs = frame.find("DeviceChain/MidiToAudioDeviceChain/Devices")
                for c in list(devs):
                    devs.remove(c)
                for e in frame.iter("BrowserContentPath"):
                    e.set("Value", "")
                rack = copy.deepcopy(r)
                for c in list(rack.find("Branches")):
                    rack.find("Branches").remove(c)
                for e in rack.iter("LomId"):
                    e.set("Value", "0")
                _set(rack, "UserName", "")
                return rack, frame
        raise FileNotFoundError("no plain Drum Rack found in Live's lesson sets to build on")
    return _cached(("drumparts",), make)


def _drum_cell():
    """Live's default Drum Sampler, and the sample reference a factory Drum Rack's Drum Sampler holds (the default
    has none)."""
    def make():
        f = _core() / "Defaults" / "Instruments" / "Drum Sampler.adv"
        if not f.exists():
            raise FileNotFoundError("Live's Drum Sampler preset isn't where it is expected")
        cell = ET.parse(gzip.open(f)).getroot()[0]
        from .ableton import _template
        ref = next((c.find("UserSample/Value/SampleRef") for c in ET.fromstring(_template()).iter("DrumCell")
                    if c.find("UserSample/Value/SampleRef") is not None), None)
        if ref is None or cell.find("UserSample/Value") is None:
            raise FileNotFoundError("no Drum Sampler with a sample in Live's factory Drum Racks")
        return cell, ref
    return _cached(("drumcell",), make)


def _midi_clip_template():
    """An empty MIDI clip as Live writes one in a clip slot (from the smallest lesson set with one): its notes and
    envelopes cleared."""
    def make():
        for f in _lesson_sets():
            if b"<MidiClip " not in gzip.open(f).read():
                continue
            for s in ET.parse(gzip.open(f)).getroot().iter("ClipSlot"):
                c = s.find("ClipSlot/Value/MidiClip")
                if c is None or c.find("Notes/KeyTracks") is None or c.find("Notes/NoteIdGenerator/NextId") is None:
                    continue
                c = copy.deepcopy(c)
                for path in ("Notes/KeyTracks", "Envelopes/Envelopes", "Notes/PerNoteEventStore/EventLists", "Notes/NoteProbabilityGroups"):
                    e = c.find(path)
                    if e is not None:
                        for x in list(e):
                            e.remove(x)
                return c
        raise FileNotFoundError("no MIDI clip found in Live's lesson sets to build on")
    return _cached(("midiclip",), make)


def drums_ok():
    """Raises FileNotFoundError (or KeyError) when something a Drum Rack track needs can't be taken from the installed
    Live: the MIDI track, the rack and its pad, the Drum Sampler, the MIDI clip, Utility."""
    root = ET.parse(gzip.open(template())).getroot()
    if root.find("LiveSet/Tracks/MidiTrack") is None:
        raise FileNotFoundError("Live's empty set holds no MIDI track")
    _drum_parts(); _drum_cell(); _midi_clip_template(); utility(1.0)


def _sample_ref(ref, path, dest):
    """Point a SampleRef at a WAV under dest, by a path relative to the set (as the audio clips are)."""
    path = Path(path)
    info = sf.info(str(path))
    _set(ref, "FileRef/RelativePathType", 1)
    _set(ref, "FileRef/RelativePath", str(path.relative_to(dest)))
    _set(ref, "FileRef/Path", str(path))
    _set(ref, "FileRef/LivePackName", ""); _set(ref, "FileRef/LivePackId", "")
    _set(ref, "FileRef/OriginalFileSize", path.stat().st_size)
    _set(ref, "FileRef/OriginalCrc", 0)
    _set(ref, "LastModDate", int(path.stat().st_mtime))
    _set(ref, "DefaultDuration", info.frames)
    _set(ref, "DefaultSampleRate", info.samplerate)
    return ref


def drum_cell(path, dest, start=0.0, length=1.0, transpose=0.0, hold=None, decay=0.25, volume=0.0, velocity=1.0):
    """A Drum Sampler playing a sample (a file under dest) in its trigger mode, nothing else on (no filter, no
    effect, centered). start and length: shares of the whole sample; transpose: semitones (tape-style: the pitch and
    the speed together), split into its whole and fine parts; hold and decay: its envelope in seconds (hold from the
    note's start, then the decay); volume in dB; velocity: how much the note's velocity sets the level (1: fully)."""
    cell, ref = _drum_cell()
    v = cell.find("UserSample/Value")
    v.append(_sample_ref(copy.deepcopy(ref), path, dest))
    whole = int(round(float(transpose)))
    _par(cell, "On", True)
    _par(cell, "Voice_Transpose", max(-48, min(48, whole)))
    _par(cell, "Voice_Detune", max(-0.5, min(0.5, float(transpose) - whole)))
    _par(cell, "Voice_VelocityToVolume", max(0.0, min(1.0, float(velocity))))
    _par(cell, "Voice_ModulationAmount", 0.0)
    _par(cell, "Voice_Filter_On", False)
    _par(cell, "Voice_Envelope_Mode", 0)
    _par(cell, "Voice_Envelope_Attack", 0.0001)
    _par(cell, "Voice_Envelope_Hold", max(0.001, min(60.0, float(hold if hold is not None else 60.0))))
    _par(cell, "Voice_Envelope_Decay", max(0.001, min(60.0, float(decay))))
    _par(cell, "Voice_PlaybackStart", max(0.0, min(1.0, float(start))))
    _par(cell, "Voice_PlaybackLength", max(0.0, min(1.0, float(length))))
    _par(cell, "Volume", max(-36.0, min(36.0, float(volume))))
    _par(cell, "Pan", 0.0)
    _par(cell, "Effect_On", False)
    return cell


CHAIN_MAX = 1.99526238   # a Drum Rack pad's (chain's) volume at its top: +6 dB
# How loud the Drum Sampler plays a sample against the sample itself, at its Volume 0 dB (its Volume and the pad's
# chain add on in dB), measured in Calibration 4 (Live 12, a 1 kHz tone at -40 dBFS that can't clip, 22 notes on pads
# set apart):
#   gain (dB) = DRUM_FLOOR_DB + vel_to_vol x DRUM_VEL_DB x (velocity - DRUM_VEL_PIVOT) = -0.47 + v x 0.40 x (vel - 70)
# straight in dB in the velocity, its slope in proportion to Vel > Vol: at 100% 0.40 dB a step (112: -6.0, 64: -25.2,
# 1: -50.4 against 127), at 50% 0.20, at 35% 0.14; at 0% the velocity changes nothing and the gain is -0.47 dB. So
# the +22.3 dB at velocity 127 and Vel > Vol 100% is the velocity scaling itself, 0.4 x (127 - 70) = 22.8 dB over the
# -0.47. Every one of the 22 notes (Vel > Vol 100, 50, 35 and 0%, Volume 0 and -12 dB) within 0.01 dB of the law. The
# float file, a 300 Hz tone 10 dB louder and the chain at -6 dB: exactly as the plain pad (0.00, 0.00, -6.00 dB).
DRUM_FLOOR_DB = -0.47
DRUM_VEL_DB = 0.40       # dB a velocity step at Vel > Vol 100%
DRUM_VEL_PIVOT = 70      # the velocity at which Vel > Vol changes nothing


def drum_sampler_db(vel_to_vol=1.0, velocity=127):
    """How many dB louder than the sample the Drum Sampler plays it at Volume 0 dB (Calibration 4's law, above)."""
    return DRUM_FLOOR_DB + max(0.0, min(1.0, float(vel_to_vol))) * DRUM_VEL_DB * (float(velocity) - DRUM_VEL_PIVOT)


# The Drum Sampler's gain at velocity 127 and Vel > Vol 100%, as the export sets its pads: the Volume goes this far
# below the level wanted. Calibration 3 measured +22.30 dB on the rack's kick (the first value, 22.3); Calibration 4
# +22.33 on the tone, and with it the export's pad played the page's strengths 1, 0.6 and 0.3 within 0.1 dB (+0.03,
# +0.07, +0.09) and Calibration 3's rack came out 0.32 dB under its audio form overall, every 16th within 0.8 dB,
# likeness 0.91 (was 11.95 dB over before this, 0.69).
DRUM_SAMPLER_DB = drum_sampler_db(1.0, 127)     # 22.33


def drum_velocity(v, vel_to_vol=1.0):
    """The MIDI velocity at which the Drum Sampler plays a hit at the page's strength v (a gain, 0..1) against its
    velocity 127, by Calibration 4's law: 127 + 20 log10(v) / (0.40 x vel_to_vol); 0.6 is 116, 0.3 is 101 at Vel > Vol
    100%. At Vel > Vol 0% velocity changes nothing: 127. -> 1..127"""
    import math
    v, k = float(v), max(0.0, min(1.0, float(vel_to_vol))) * DRUM_VEL_DB
    if k <= 0:
        return 127
    if v <= 0:
        return 1
    return max(1, min(127, int(round(127 + 20 * math.log10(min(1.0, v)) / k))))


# The Drum Sampler's Decay against the page's: Live's falls straight in dB (exponentially, as the page's) but about 84
# dB over its Decay, where the page's falls 40 dB over its decay (rkHit, _rk_voice). Calibration 4, a tone after a 5 ms
# hold: at Decay 60 ms Live fell 1.40 dB a ms (the page 0.667; to -20 dB in 20 ms against 35, to -40 in 35 against 65),
# at 250 ms 0.335 (the page 0.160; 65 against 130 ms, 125 against 255): 2.10 and 2.095 times as fast (fitted frame by
# frame, 0.11 and 0.06 dB rms). So the export writes Live's Decay as the page's decay x 2.1, and the two fall alike.
# Live's hold: its fall starts 0.4 and 1.5 ms after the 5 ms set (same fits), left as it is.
DRUM_DECAY_RATIO = 2.1


def drum_rack(pads, dest):
    """A Drum Rack whose pads play our samples. pads: [{name, file (a WAV under dest), note, gain (the pad's level,
    linear: its chain's volume, the rest in the Drum Sampler past +6 dB, set drum_sampler_db under it), mute (the
    chain's speaker off), choke (0 none, 1 to 16), and drum_cell's start, length, transpose, hold, decay}]; for the
    calibration sets, cell_db (the Drum Sampler's own Volume, as Live shows it, instead) and vel_to_vol (Vel > Vol,
    0..1; 1 by default). Ids inside are set when the rack is put on a track (_insert)."""
    import math
    rack, frame = _drum_parts()
    br = rack.find("Branches")
    for k, p in enumerate(pads):
        g = max(1e-6, float(p.get("gain", 1.0)))
        chain = min(CHAIN_MAX, max(0.0003162277571, g))
        vol = float(p["cell_db"]) if p.get("cell_db") is not None else 20 * math.log10(g / chain) - drum_sampler_db(p.get("vel_to_vol", 1.0))
        cell = p["device"]() if p.get("device") else drum_cell(p["file"], dest, p.get("start", 0.0), p.get("length", 1.0), p.get("transpose", 0.0), p.get("hold"),
                         p.get("decay", 0.25), vol, p.get("vel_to_vol", 1.0))   # (device: a pad's own instrument, a Simpler per chop: mix/slicer_live.py)
        b = copy.deepcopy(frame)
        b.set("Id", str(k))
        _set(b, "Name/EffectiveName", p["name"]); _set(b, "Name/UserName", p["name"])
        _set(b, "IsSelected", "true" if k == 0 else "false")
        cell.set("Id", "0")
        b.find("DeviceChain/MidiToAudioDeviceChain/Devices").append(cell)
        _set(b, "MixerDevice/Volume/Manual", f"{chain:.6f}")
        _set(b, "MixerDevice/Speaker/Manual", "false" if p.get("mute") else "true")
        _set(b, "MixerDevice/Panorama/Manual", "0")
        _set(b, "BranchInfo/ReceivingNote", 128 - int(p["note"]))
        _set(b, "BranchInfo/ChokeGroup", max(0, min(16, int(p.get("choke") or 0))))
        br.append(b)
    return rack


def utility(gain=1.0):
    """Utility as a plain gain (linear: Live 12 keeps it so, up to 35 dB): stereo, full width, centered, nothing else."""
    d = device("Utility")
    _par(d, "On", True)
    for k in ("PhaseInvertL", "PhaseInvertR", "Mono", "BassMono", "Mute", "DcFilter"):
        _par(d, k, False)
    _par(d, "ChannelMode", 1); _par(d, "StereoWidth", 1.0); _par(d, "MidSideBalance", 1.0)
    _par(d, "Balance", 0.0); _par(d, "Gain", max(0.0, min(56.2, float(gain))))
    return d


def _envelope(clip, target, events):
    """A clip envelope on the parameter whose automation target is `target`, as Live writes one: events [(beat,
    value)], the first at Live's far-before-the-start time holding the starting value."""
    env = ET.SubElement(clip.find("Envelopes/Envelopes"), "ClipEnvelope", Id=str(len(clip.find("Envelopes/Envelopes"))))
    ET.SubElement(ET.SubElement(env, "EnvelopeTarget"), "PointeeId", Value=str(target))
    auto = ET.SubElement(env, "Automation")
    ev = ET.SubElement(auto, "Events")
    for k, (t, val) in enumerate(events):
        ET.SubElement(ev, "FloatEvent", Id=str(k), Time=_num(t), Value=_num(val))
    tv = ET.SubElement(auto, "AutomationTransformViewState")
    ET.SubElement(tv, "IsTransformPending", Value="false")
    ET.SubElement(tv, "TimeAndValueTransforms")
    ET.SubElement(ET.SubElement(env, "LoopSlot"), "Value")
    sp = ET.SubElement(env, "ScrollerTimePreserver")
    ET.SubElement(sp, "LeftTime", Value="0")
    ET.SubElement(sp, "RightTime", Value="0")


def fade_events(fi, fo, beats):
    """A stem track's fade in and out (beats, stems.clean_fades) as the events of a clip envelope on a Utility's Gain
    (linear: 0 silent, 1 as it is), over one pass of the clip's loop: from 0 up to 1 over the first fi beats, down to 0
    over the last fo. A linked clip envelope goes round with the loop, so every pass fades, as the mixer plays it."""
    far = -63072000
    ev = [(far, 0.0), (0, 0.0), (fi, 1.0)] if fi else [(far, 1.0)]
    if fo:
        ev += [(beats - fo, 1.0), (beats, 0.0)]
    out = []
    for t, v in ev:   # (a fade in that ends where the fade out begins: one event there)
        if not out or (t, v) != out[-1]:
            out.append((t, v))
    return out


def _num(x):
    """A number as Live writes one: plain decimals (no exponent), up to 9 places."""
    s = f"{float(x):.9f}".rstrip("0").rstrip(".")
    return "0" if s in ("", "-0") else s


def midi_clip(cid, c, color, a, b):
    """A MidiClip looping c's notes (c["beats"] long) from a to b. c: {notes: [(beat, pitch, length in beats,
    velocity)], beats, label, groove_id (the Id of its groove in the set's pool; -1 or none: no groove)}. Notes go in one key track per pitch (lowest first), each in time order, numbered from 1
    with the clip's next note id after them, as Live writes them."""
    clip = _midi_clip_template()
    clip.set("Id", str(cid)); clip.set("Time", _num(a))
    L = float(c["beats"])
    for tag, v in (("CurrentStart", a), ("CurrentEnd", b), ("Loop/LoopStart", 0), ("Loop/LoopEnd", L), ("Loop/StartRelative", 0),
                   ("Loop/OutMarker", L), ("Loop/HiddenLoopStart", 0), ("Loop/HiddenLoopEnd", L)):
        _set(clip, tag, _num(v))
    _set(clip, "Loop/LoopOn", "true")
    _set(clip, "Name", c.get("label") or "")
    _set(clip, "Color", color)
    _set(clip, "LaunchMode", 0); _set(clip, "LaunchQuantisation", 0)
    _set(clip, "ScrollerTimePreserver/LeftTime", 0); _set(clip, "ScrollerTimePreserver/RightTime", _num(L))
    _set(clip, "TimeSelection/AnchorTime", 0); _set(clip, "TimeSelection/OtherTime", 0)
    _set(clip, "Legato", "false"); _set(clip, "Ram", "false"); _set(clip, "Disabled", "false")
    _set(clip, "GrooveSettings/GrooveId", int(c.get("groove_id", -1))); _set(clip, "VelocityAmount", 0)
    _set(clip, "FollowAction/FollowActionEnabled", "false")
    for tag in ("FollowAction/JumpIndexA", "FollowAction/JumpIndexB"):
        if clip.find(tag) is not None:
            _set(clip, tag, 0)
    _set(clip, "IsWarped", "true"); _set(clip, "TakeId", 0)
    if clip.find("IsInKey") is not None:
        _set(clip, "IsInKey", "false")
    if clip.find("ScaleInformation/Root") is not None:
        _set(clip, "ScaleInformation/Root", 0); _set(clip, "ScaleInformation/Name", 0)
    kts = clip.find("Notes/KeyTracks")
    nid = 1
    for k, pitch in enumerate(sorted({int(n[1]) for n in c["notes"]})):
        kt = ET.SubElement(kts, "KeyTrack", Id=str(k))
        ns = ET.SubElement(kt, "Notes")
        for n_ in sorted((n for n in c["notes"] if int(n[1]) == pitch), key=lambda n: tuple(n[:4])):
            t, dur, vel = n_[0], n_[2], n_[3]
            ev = ET.SubElement(ns, "MidiNoteEvent", Time=_num(t), Duration=_num(dur), Velocity=str(int(vel)), OffVelocity="64")
            if len(n_) > 4 and n_[4] is not None and float(n_[4]) < 1:   # a note's chance (Live 12's Probability, 0..1), as Live writes it
                ev.set("Probability", _num(max(0.0, min(1.0, float(n_[4]))))); ev.set("IsEnabled", "true")
            ev.set("NoteId", str(nid))
            nid += 1
        ET.SubElement(kt, "MidiKey", Value=str(pitch))
    _set(clip, "Notes/NoteIdGenerator/NextId", nid)
    return clip


# ---------------------------------------------------------------- grooves
# A rack's swing and humanize as a groove in the set's Groove Pool (stems.export racks="groove"): a 16ths groove whose
# reference bar has every other 16th as late as the mixer's swing puts it, so at Timing 100% Live plays the notes on
# the grid where the mixer plays them; humanize as the groove's Random. The Groove element is taken from Live's own
# empty set (its pool holds one, "Swing 16ths 66"), else from the smallest lesson set whose pool holds one.
GROOVE_GRID = 3            # the groove's base: 1/16 (Live's "Swing 16ths" grooves have 3; their 8ths 1, 32nds 5)
GROOVE_BAR = 4.0           # beats: the reference clip is one bar
# What Live's Random at 100% does to a note's timing: a uniform spread of up to this share of a 16th either way (the
# groove's grid), so in ms it changes with the tempo. Calibration 3 (Live 12, 120 BPM, 64 hits a setting): Random 10,
# 20 and 40% spread the clicks with an sd of 2.96, 5.93 and 11.86 ms, linear at 0.2964 ms of sd per % (uniform-looking:
# no hit beyond the uniform's edge), so 100% is +-0.2964 x 100 x sqrt(3) = +-51.3 ms, 0.411 of a 125 ms 16th.
# Calibration 4 (90 BPM): Random 40% gave an sd of 15.75 ms, 0.394 ms per %, so 100% is +-68.2 ms, 0.409 of a 166.7
# ms 16th: 1.33 times the ms at 120 BPM, which is 120 / 90. Taken as 0.41 of a 16th (both within 0.3%).
# The mixer's humanize is in ms whatever the tempo (rack_hits, rkPlan: up to 12 ms x its amount, uniformly), so
# Random = 100 x 12 ms x amount / (0.41 x a 16th in ms): 23.4 x amount at 120 BPM, 17.6 x amount at 90 (groove_random).
# (Calibration 3's own seeded hits, sd 6.77 ms at humanize 1, give 22.8 at 120 BPM.)
GROOVE_RANDOM_SHARE = 0.41
# The most swing a 16ths groove can carry: Live takes each note to the nearest 16th of the groove's reference bar, so
# a swung 16th pushed past half a 16th counts as the next one. Calibration 3: swing 30% (of a 16th) played exactly
# (37.585 ms late against the mixer's 37.5), swing 60% not at all (the swung 16ths on the grid, at Timing 100% and
# 50% alike). Calibration 4 (90 BPM): 46% played 76.689 ms late against the mixer's 76.667, and 50% 83.333 against
# 83.333, exactly. So up to 50%, the most measured to work, a groove is used; a rack swung more has its timing in the
# notes instead (stems.export says which), and baked swing is exact (60%: 100.0 ms late against 100.0).
GROOVE_SWING_MAX = 0.5


def groove_random_ms(bpm):
    """How far Live's Random at 100% moves a note either way at this tempo (ms): GROOVE_RANDOM_SHARE of a 16th."""
    return GROOVE_RANDOM_SHARE * 15000.0 / float(bpm)


def groove_random(human, bpm):
    """The groove's Random (%) for the mixer's humanize amount (0..1) at this tempo: the same spread of timing (the
    mixer's 12 ms x amount against groove_random_ms)."""
    return round(max(0.0, min(100.0, 100.0 * 12.0 * max(0.0, float(human or 0)) / groove_random_ms(bpm))), 1)


def groove_fits(swing, prof=None):
    """Whether a groove can carry this swing (a share of a 16th, as the mixer's): up to GROOVE_SWING_MAX. prof: the
    mixer's groove (16 shares of a 16th) on top: every 16th's offset within GROOVE_SWING_MAX either way."""
    if prof:
        return all(abs(float(swing or 0) * (k % 2) + float(v)) <= GROOVE_SWING_MAX + 1e-9 for k, v in enumerate(prof))
    return float(swing or 0) <= GROOVE_SWING_MAX + 1e-9


def groove_key(g):
    """What makes two grooves the same one: its name, swing, Timing, Random and the mixer's groove under it."""
    return (g.get("name") or "", round(float(g.get("swing") or 0), 6), round(float(g.get("timing", 100.0)), 3),
            round(float(g.get("random") or 0), 3), tuple(round(float(v), 4) for v in g.get("prof") or ()))


def groove_template():
    """(a Groove as a set's Groove Pool holds one, where it was taken from): from Live's own empty set, else the
    smallest lesson set whose pool has one."""
    def make():
        for f in [template()] + _lesson_sets():
            if b"<Groove Id=" not in gzip.open(f).read():
                continue
            g = ET.parse(gzip.open(f)).getroot().find("LiveSet/GroovePool/Grooves/Groove")
            if g is not None and g.find("Clip/Value/MidiClip/Notes/KeyTracks/KeyTrack/Notes/MidiNoteEvent") is not None:
                return copy.deepcopy(g), f.name
        raise FileNotFoundError("no groove in Live's empty set or lesson sets to build on")
    return _cached(("groove",), make)


def groove_times(swing, beats=GROOVE_BAR, prof=None):
    """The reference clip's notes: every 16th of a bar, every other one swing x a 16th late (as stems.rack_hits), and
    each moved by the mixer's groove there (prof: 16 shares of a 16th, slot 0 the downbeat; None: none)."""
    return [k / 4 + (float(swing) / 4 if k % 2 else 0.0) + (float(prof[k % 16]) / 4 if prof else 0.0)
            for k in range(int(round(beats * 4)))]


def groove(gid, g):
    """A Groove for the pool. g: {name, swing (a share of a 16th, as the mixer's), timing (%), random (%), prof (the
    mixer's groove, or none)}: base 1/16, Quantize 0, Velocity 0 (the velocities stay on the notes)."""
    el, _ = groove_template()
    el.set("Id", str(gid))
    name = g.get("name") or "DigitalCrate groove"
    _set(el, "Name", name)
    clip = el.find("Clip/Value/MidiClip")
    clip.set("Time", "0")
    for tag, v in (("CurrentStart", 0), ("CurrentEnd", GROOVE_BAR), ("Loop/LoopStart", 0), ("Loop/LoopEnd", GROOVE_BAR),
                   ("Loop/StartRelative", 0), ("Loop/OutMarker", GROOVE_BAR), ("Loop/HiddenLoopStart", 0),
                   ("Loop/HiddenLoopEnd", GROOVE_BAR), ("ScrollerTimePreserver/LeftTime", 0),
                   ("ScrollerTimePreserver/RightTime", GROOVE_BAR), ("TimeSelection/AnchorTime", 0), ("TimeSelection/OtherTime", 0)):
        if clip.find(tag) is not None:
            _set(clip, tag, _num(v))
    _set(clip, "Loop/LoopOn", "true")
    _set(clip, "Name", name)
    kts = clip.find("Notes/KeyTracks")
    kt = kts.find("KeyTrack")
    proto = copy.deepcopy(kt.find("Notes/MidiNoteEvent"))
    for x in list(kts):
        kts.remove(x)
    kt.set("Id", "0")
    ns = kt.find("Notes")
    for x in list(ns):
        ns.remove(x)
    for k, t in enumerate(groove_times(g.get("swing") or 0, prof=g.get("prof"))):
        n = copy.deepcopy(proto)
        n.set("Time", _num(t)); n.set("Duration", "0.0625"); n.set("Velocity", "127"); n.set("NoteId", str(k + 1))
        ns.append(n)
    _set(kt, "MidiKey", 36)
    kts.append(kt)
    _set(clip, "Notes/NoteIdGenerator/NextId", len(ns) + 1)
    _set(el, "Grid", GROOVE_GRID)
    _set(el, "QuantizationAmount", 0)
    _set(el, "TimingAmount", _num(max(0.0, min(100.0, float(g.get("timing", 100.0))))))
    _set(el, "RandomAmount", _num(max(0.0, min(100.0, float(g.get("random") or 0)))))
    _set(el, "VelocityAmount", 0)
    if el.find("Annotation") is not None:
        _set(el, "Annotation", "")
    sc = el.find("SourceContext")   # (made here, not loaded from a groove file: no source, as a groove file holds it)
    if sc is not None:
        for x in list(sc):
            sc.remove(x)
    return el


def pointee(tag):
    """Whether an element's Id is one of the set's pointee ids (unique across the set, below NextPointeeId): automation
    and modulation targets, Pointee, and a MIDI track's ControllerTargets.<n> (Live refused a set whose MIDI tracks,
    cloned from the template, shared them: "non-unique Pointee IDs")."""
    return tag.endswith("Target") or tag == "Pointee" or (tag.startswith("ControllerTargets.") and tag[18:].isdigit())


def _renumber(el, nxt):
    """Fresh set-wide ids for everything automation can point at inside el. -> the next free id"""
    for e in el.iter():
        if "Id" in e.attrib and pointee(e.tag):
            e.set("Id", str(nxt)); nxt += 1
    return nxt


def _insert(track, devs, nxt):
    """Put devices at the end of a track's chain, in order. -> the next free id"""
    chain = track.find("DeviceChain/DeviceChain/Devices")
    used = {int(d.get("Id")) for d in chain if d.get("Id") is not None}
    k = 0
    for d in devs:
        while k in used:
            k += 1
        d.set("Id", str(k)); used.add(k)
        nxt = _renumber(d, nxt)
        chain.append(d)
    return nxt


def _slots(csl, n):
    """A track's clip slot list resized to n empty slots (Ids 0..n-1), each with its stop button, as Live writes them."""
    proto = copy.deepcopy(csl[0])
    for s in list(csl):
        csl.remove(s)
    for k in range(n):
        s = copy.deepcopy(proto)
        s.set("Id", str(k))
        v = s.find("ClipSlot/Value")
        for c in list(v):
            v.remove(c)
        _set(s, "HasStop", "true")
        csl.append(s)


def blend_devices(blend):
    """The play strip's blend on a track (stems.export's "strip" layout): a "Blend filter" EQ Eight when the track
    hands a part over by filter (bands 1 and 2 a 12 dB low cut each, 3 and 4 a 12 dB high cut each, Q 0.71: two
    Butterworth stages each way, the strip's 24 dB an octave; parked at 10 Hz and 22 kHz), then a "Blend" Utility.
    blend: {gain, lp, hp}, each [(beat, value)] with the starting value first (lp / hp may be None). -> [devices]"""
    out = []
    if blend.get("lp") or blend.get("hp"):
        bands = ([(1, blend["hp"][0][1], 0.0, 0.7071)] * 2 if blend.get("hp") else []) + \
                ([(6, blend["lp"][0][1], 0.0, 0.7071)] * 2 if blend.get("lp") else [])
        e = eq8(bands)
        _set(e, "UserName", "Blend filter")
        out.append(e)
    u = utility(blend["gain"][0][1])
    _set(u, "UserName", "Blend")
    out.append(u)
    return out


def blend_targets(devs, blend):
    """[(automation target id, events)] for blend_devices' parameters (after _insert has numbered them)."""
    out = []
    if len(devs) == 2:
        k = 0
        for side in ("hp", "lp"):
            if blend.get(side):
                for j in (k, k + 1):
                    out.append((devs[0].find(f"Bands.{j}/ParameterA/Freq/AutomationTarget").get("Id"), blend[side]))
                k += 2
    out.append((devs[-1].find("Gain/AutomationTarget").get("Id"), blend["gain"]))
    return out


def breath_devices(br, dest):
    """A track's breath (Spatial FX on the page: mix/breath.py automation(); docs/plans/spatial-fx.md) as Live's
    devices, in the page's order: "Spatial FX EQ" (EQ Eight: the vowel's three bells, the wall's 350 Hz body and 12 dB high cut at Q 0.6, Distance's
    1 kHz high shelf: only the bands its knobs use), "Submerge" (Hybrid Reverb playing the dark hall, br["ir"], in
    convolution-only routing: Hall), then "Spatial FX" (Utility: the level, width and balance, and the make-up for what the
    reverb's Dry/Wet takes off the dry: the page's dry/wet is equal power, Hybrid's measured curve is not, see HR_WET).
    Each is set to where its lane starts; only a lane that moves (the mix modulating) is automated.
    br: {fx: [the curves its knobs ride], ir: the hall's WAV, and lanes [(beat, value)]: sub_wet, shelf_db, level_db,
    lp_hz, body_db, f1..f3, g1..g3, width, balance}. -> (devices, targets(devices) -> [(automation target id, events)]
    once inserted)"""
    import math
    fx = br["fx"]
    first = lambda k: br[k][0][1]
    moves = lambda k: max(v for _, v in br[k]) - min(v for _, v in br[k]) > 1e-9
    hall = any(v > 1e-9 for _, v in br["sub_wet"])
    shelf = any(abs(v) > 1e-9 for _, v in br["shelf_db"])
    bands, lanes = [], []   # lanes: (band index, "Freq" | "Gain", lane name, convert)
    if "vowel" in fx:
        for j in range(3):
            lanes += [(len(bands), "Freq", f"f{j + 1}", float), (len(bands), "Gain", f"g{j + 1}", float)]
            bands.append((3, first(f"f{j + 1}"), first(f"g{j + 1}"), 2.0))
    if "wall" in fx:
        lanes.append((len(bands), "Gain", "body_db", float))
        bands.append((3, 350.0, first("body_db"), 0.8))
        hz = lambda v: max(30.0, min(22000.0, float(v)))
        lanes.append((len(bands), "Freq", "lp_hz", hz))
        bands.append((6, hz(first("lp_hz")), 0.0, 0.6))
    if shelf:
        lanes.append((len(bands), "Gain", "shelf_db", float))
        bands.append((5, 1000.0, first("shelf_db"), 0.7071))
    devs = []
    if bands:
        e = eq8(bands)
        _set(e, "UserName", "Spatial FX EQ")
        devs.append(e)

    def knob(w):   # Submerge's equal-power wet -> (Dry/Wet, the make-up after it)
        th = max(0.0, min(1.0, float(w))) * math.pi / 2
        if th < 1e-6:
            return 0.0, 1.0
        k, dry = reverb_wet(math.tan(th), ir_level(br["ir"]))
        return k, math.cos(th) / dry if dry > 1e-6 else 1.0
    rv = None
    if hall:
        rv = convolver(br["ir"], dest, 0.0)
        _set(rv, "UserName", "Submerge")
        _par(rv, "DryWet", knob(first("sub_wet"))[0])
        devs.append(rv)
    wet = br.get("sub_wet") if hall else None
    times = sorted({t for t, _ in br["level_db"]} | {t for t, _ in (wet or ())})
    at = lambda ev, t: float(np.interp(t, [a for a, _ in ev], [b for _, b in ev]))
    gain = [(t, 10 ** (at(br["level_db"], t) / 20) * (knob(at(wet, t))[1] if wet else 1.0)) for t in times]
    u = utility(gain[0][1])
    _set(u, "UserName", "Spatial FX")
    _par(u, "StereoWidth", first("width")); _par(u, "Balance", first("balance"))
    devs.append(u)

    def targets(ds):
        out = []
        if bands:
            for j, what, name, conv in lanes:
                if moves(name):
                    out.append((ds[0].find(f"Bands.{j}/ParameterA/{what}/AutomationTarget").get("Id"), [(t, conv(v)) for t, v in br[name]]))
        if rv is not None and moves("sub_wet"):
            out.append((rv.find("DryWet/AutomationTarget").get("Id"), [(t, knob(v)[0]) for t, v in wet]))
        if max(g for _, g in gain) - min(g for _, g in gain) > 1e-9:
            out.append((u.find("Gain/AutomationTarget").get("Id"), gain))
        for lane, par in (("width", "StereoWidth"), ("balance", "Balance")):
            if moves(lane):
                out.append((u.find(f"{par}/AutomationTarget").get("Id"), br[lane]))
        return [(tid, ev if ev and ev[0][0] <= -1e6 else [(-63072000, ev[0][1])] + list(ev)) for tid, ev in out]
    return devs, targets


def _automate(track, targets):
    """Arrangement automation on a track: targets [(automation target id, [(beat, value)])], the first event at
    Live's far-before-the-start time holding the starting value, as Live writes an envelope."""
    envs = track.find("AutomationEnvelopes/Envelopes")
    for target, events in targets:
        env = ET.SubElement(envs, "AutomationEnvelope", Id=str(len(envs)))
        ET.SubElement(ET.SubElement(env, "EnvelopeTarget"), "PointeeId", Value=str(target))
        auto = ET.SubElement(env, "Automation")
        ev = ET.SubElement(auto, "Events")
        for k, (t, val) in enumerate(events):
            ET.SubElement(ev, "FloatEvent", Id=str(k), Time=_num(t), Value=_num(val))
        tv = ET.SubElement(auto, "AutomationTransformViewState")
        ET.SubElement(tv, "IsTransformPending", Value="false")
        ET.SubElement(tv, "TimeAndValueTransforms")


def write_mashup(dest, name, tracks, bpm, total_beats, locators=(), scenes=None, arrangement=True, groups=(), main=None):
    """The Mashup export as a Live set: clips in the Arrangement, in Session View, or both.
    tracks: [{label, category, volume (linear, 1 = 0 dB), mute, solo (the track's solo button), drums,
              clips: [{file (a WAV exactly `beats` long at bpm), start, end (beats in the arrangement), beats, gain,
                       label, scene (its section's index)}]}]
    locators: [(beat, name)]. Each clip loops its file from its start to its end, warped 1:1 at the set's tempo.
    A clip's pitch: [(from beat, to beat, semitones)] becomes its Transposition envelope (_transpose).
    The effects (all optional): a track's eq: [low, mid, high] dB with eq_on (an EQ Eight, switched off when eq_on is
    false), delay: {note, feedback, amount} (a Delay), reverb: {ir: a WAV under dest, the mixer's filters in it
    (mixfx.reverb_filtered), wet: its level beside the dry sound, level: the file's (ir_level; read from it if left out)} (a Hybrid Reverb playing that response: convolver). In that order on the track; a track with both a
    delay and a reverb gets them side by side in one rack instead (delay_reverb_rack), as the mixer plays them. The
    caller makes up what the devices in series would leave of the dry (series_makeup) in the clips' gain, or with harm
    in its gain; for such a rack that make-up is taken back out (on the rack's chains, or on harm's gain, which keeps
    the harmonics rack's Dry chain under its +6 dB top). The returns and every send stay as Live's template has them.
    A track's breath: as breath_devices takes it (the breath EQ, Submerge and a Utility, after the blend and fades,
    before the effects above, their parameters automated); shadow_gain: [(beat, gain)] for a "Shadow" Utility first.
    Beyond those (the calibration set, and the export's extras): a track's harm: {kind, amount, gain} (the harmonics
    rack, before the EQ); a track's devices: device elements put after them,
    or functions of `ids` (a {track index: its Id in the set} dict) returning one, for a device that listens to
    another track; a track's group: the index into groups of the group track it plays into. groups: [{label,
    devices}], each written before its first member. main: {devices, volume} for the Main track. A clip's fade:
    False switches its Fade off. A track's fades: True puts a Utility first on it (before the effects, where the mixer
    fades a part), and each of its clips' fades, [(beat, gain)] (fade_events), is a clip envelope on its Gain; a clip
    without them holds it at 1.
    A track with rack: {pads (as drum_rack takes them), gain (None: no Utility)} is a MIDI track playing a Drum Rack
    of those pads, a Utility after it at that gain (where an audio track's clips have their gain), then the effects as
    above; its clips are MIDI clips: {notes: [(beat, pitch, length, velocity)], beats, start, end, scene, label, level
    (None, or the Utility's gain while that clip plays, as a clip envelope), groove (None, or groove()'s {name, swing,
    timing, random}: the clip plays through that groove, one in the set's Groove Pool per distinct setting, and the
    set's global groove amount is put at 100%)}.

    scenes: None (no Session clips; the template's scenes left as they are) or [scene name], one per section; then a
    track's clip with "scene": k goes in its slot k, looping over its own `beats` (not the section's length), and a
    slot with no clip is empty with its stop button, so launching the scene stops that track.
    arrangement: whether the clips are also laid out in the Arrangement (with the locators and the loop brace).
    -> dest/<name>.als"""
    root = ET.parse(gzip.open(template())).getroot()
    ls = root.find("LiveSet")
    tr_el = ls.find("Tracks")
    proto = tr_el.find("AudioTrack")
    mproto = tr_el.find("MidiTrack")
    for t in list(tr_el):
        if t.tag in ("AudioTrack", "MidiTrack", "GroupTrack"):
            tr_el.remove(t)
    nxt = int(ls.find("NextPointeeId").get("Value"))
    returns = [i for i, t in enumerate(list(tr_el)) if t.tag == "ReturnTrack"]
    cid = 0
    ids = {k: 1000 + k for k in range(len(tracks))}
    n_scenes = len(scenes) if scenes is not None else len(ls.find("Scenes"))
    made = {}
    gids = {}
    specs = [c["groove"] for tr in tracks for c in tr.get("clips") or () if c.get("groove")]
    if specs:   # the grooves, one per distinct setting, after the pool's own (Live's empty set holds one)
        gr = ls.find("GroovePool/Grooves")
        if gr is None:
            raise FileNotFoundError("Live's empty set holds no Groove Pool")
        g0 = 1 + max([int(x.get("Id")) for x in gr] or [-1])
        for g in specs:
            key = groove_key(g)
            if key not in gids:
                gids[key] = g0 + len(gids)
                gr.append(groove(gids[key], g))
        for e in ls.iter("GlobalGrooveAmount"):   # (0 in Live's empty set: no groove would play)
            _set(e, "Manual", 100)
    for k, tr in enumerate(tracks):
        gi = tr.get("group")
        if gi is not None and gi not in made:  # its group track comes first, then the members
            g = _group(900 + int(gi), groups[gi].get("label") or "Group", proto, n_scenes)
            nxt = _renumber(g, nxt)
            nxt = _insert(g, [d(ids) if callable(d) else d for d in groups[gi].get("devices") or []], nxt)
            tr_el.insert(len(tr_el) - len(returns), g)
            made[gi] = 900 + int(gi)
        rk = tr.get("rack")
        if rk is not None and mproto is None:
            raise FileNotFoundError("Live's empty set holds no MIDI track")
        t = copy.deepcopy(mproto if rk is not None else proto)
        t.set("Id", str(1000 + k))
        if gi is not None:
            _set(t, "TrackGroupId", made[gi])
            _set(t, "DeviceChain/AudioOutputRouting/Target", "AudioOut/GroupTrack")
            _set(t, "DeviceChain/AudioOutputRouting/UpperDisplayString", "Group")
            _set(t, "DeviceChain/AudioOutputRouting/LowerDisplayString", "")
        nxt = _renumber(t, nxt)
        _set(t, "Name/EffectiveName", tr["label"])
        _set(t, "Name/UserName", tr["label"])
        color = COLORS.get(tr.get("category"), 0)
        _set(t, "Color", color)
        dc = t.find("DeviceChain")
        _set(dc, "Mixer/Speaker/Manual", "false" if tr.get("mute") else "true")
        _set(dc, "Mixer/Volume/Manual", f"{min(1.99, max(0.0004, float(tr.get('volume', 1)))):.6f}")
        if tr.get("solo"):
            _set(dc, "Mixer/SoloSink", "true")  # the track's solo button

        devs, util, fader = [], None, None
        bl = tr.get("blend")
        bdevs = blend_devices(bl) if bl else []   # (the strip's blend: first, before the effects; after a Drum Rack)
        if rk is None:
            devs.extend(bdevs)
        sdev = None
        if tr.get("shadow_gain"):   # (a shadow track: its gain, the shadow's curve times its part's blend, first)
            sdev = utility(tr["shadow_gain"][0][1])
            _set(sdev, "UserName", "Shadow")
            devs.append(sdev)
        if tr.get("fades") and rk is None:   # (a stem track's fade in and out: a Utility its clips' envelopes move)
            fader = utility(1.0)
            devs.append(fader)
        if rk is not None:  # a drum rack: the Drum Rack, then a Utility where an audio track has its clips' gain
            devs.append(drum_rack(rk["pads"], dest))
            devs.extend(bdevs)
            if rk.get("gain") is not None:
                util = utility(rk["gain"])
                devs.append(util)
        brdevs, brtargets = breath_devices(tr["breath"], dest) if tr.get("breath") else ([], None)
        if tr.get("fxOrder") is not None:
            from . import mixfx
            blocks = dict(spatial=brdevs, harm=[], eq=[], duck=[], dly=[], rev=[])
            h = tr.get("harm")
            if h:
                blocks["harm"] = [harmonics_rack(h["kind"], h["amount"], gain=1.0)]
            if tr.get("eq8") is not None:
                blocks["eq"] = [mixer_eq8(tr["eq8"], tr.get("eq_on", True))]
            elif tr.get("eq") is not None:
                blocks["eq"] = [mixer_eq(tr["eq"], tr.get("eq_on", True))]
            if tr.get("delay"):
                blocks["dly"] = [insert_delay(tr["delay"])]
            if tr.get("reverb"):
                blocks["rev"] = [insert_reverb(tr["reverb"], dest)]
            blocks["duck"] = [d(ids) if callable(d) else d for d in tr.get("devices") or []]
            for key in mixfx.fx_order(tr["fxOrder"]):
                devs.extend(blocks[key])
            if h and h.get("gain", 1.0) != 1:
                devs.append(utility(h["gain"]))
        else:
            devs.extend(brdevs)   # (breath before the mixer's own effects, as the page has it before the EQ)
            dl, rv = tr.get("delay"), tr.get("reverb")
            both = series_makeup(dl, rv) if dl and rv else None   # (both: side by side in a rack, the caller's make-up taken back out)
            if tr.get("harm"):  # before the EQ: the mixer adds its harmonics back before the EQ, which shapes both
                h = tr["harm"]
                devs.append(harmonics_rack(h["kind"], h["amount"], gain=h.get("gain", 1.0) / (both or 1)))
            if tr.get("eq8") is not None:
                devs.append(mixer_eq8(tr["eq8"], tr.get("eq_on", True)))
            elif tr.get("eq") is not None:
                devs.append(mixer_eq(tr["eq"], tr.get("eq_on", True)))
            if both:
                devs.append(delay_reverb_rack(dl, rv, dest, 1.0 if tr.get("harm") else 1 / both))
            elif dl:
                devs.append(mixer_delay(dl.get("note"), dl.get("feedback", 0.35), dl["amount"]))
            elif rv:
                devs.append(convolver(rv["ir"], dest, rv["wet"], level=_rv_level(rv)))
            devs.extend(d(ids) if callable(d) else d for d in tr.get("devices") or [])
        nxt = _insert(t, devs, nxt)
        if bl:
            _automate(t, blend_targets(bdevs, bl))
        if brtargets:
            _automate(t, brtargets(brdevs))
        if sdev is not None:
            ev = tr["shadow_gain"]
            _automate(t, [(sdev.find("Gain/AutomationTarget").get("Id"), ev if ev[0][0] <= -1e6 else [(-63072000, ev[0][1])] + list(ev))])
        tpose = dc.find("MainSequencer/TranspositionModulationTarget")
        level = util.find("Gain/AutomationTarget").get("Id") if util is not None else None
        fgain = fader.find("Gain/AutomationTarget").get("Id") if fader is not None else None

        def ref(clip, c):
            if rk is not None:  # (a MIDI clip: its level, when the clips differ, as an envelope on the Utility's gain)
                if c.get("level") is not None and level is not None:
                    _envelope(clip, level, [(-63072000, float(c["level"]))])
                return clip
            _set(clip, "Name", c.get("label") or tr["label"])
            _set(clip, "SampleRef/FileRef/RelativePath", str(Path(c["file"]).relative_to(dest)))
            _set(clip, "SampleRef/FileRef/Path", str(c["file"]))
            _set(clip, "SampleRef/FileRef/OriginalFileSize", Path(c["file"]).stat().st_size)
            _set(clip, "SampleRef/LastModDate", int(Path(c["file"]).stat().st_mtime))
            if c.get("fade") is False:
                _set(clip, "Fade", "false")
            if c.get("edge_fades") is False:   # (Calibration 4: Live's own fades at the clip's edges off)
                _set(clip, "Fades/IsDefaultFadeIn", "false"); _set(clip, "Fades/IsDefaultFadeOut", "false")
            if c.get("pitch") and tpose is not None:
                _transpose(clip, tpose.get("Id"), c["pitch"])
            if fgain is not None:
                _envelope(clip, fgain, c.get("fades") or [(-63072000, 1.0)])
            return clip

        make = (lambda cid_, c, a, b: midi_clip(cid_, dict(c, groove_id=gids[groove_key(c["groove"])] if c.get("groove") else -1), color, a, b)) \
            if rk is not None else \
            (lambda cid_, c, a, b: _clip(cid_, c, color, tr.get("drums"), a, b))
        if arrangement:
            events = dc.find("MainSequencer/ClipTimeable/ArrangerAutomation/Events" if rk is not None else "MainSequencer/Sample/ArrangerAutomation/Events")
            for c in sorted(tr["clips"], key=lambda c: c["start"]):
                clip = ref(make(cid, c, c["start"], c["end"]), c)
                if c.get("offset"):   # (where in its loop it starts: in phase with the run, as the play strip plays)
                    _set(clip, "Loop/StartRelative", _num(c["offset"]))
                events.append(clip)
                cid += 1
        if scenes is not None:
            for seq in ("MainSequencer", "FreezeSequencer"):  # Live keeps both lists as long as the scene list
                _slots(dc.find(f"{seq}/ClipSlotList"), len(scenes))
            slots = dc.find("MainSequencer/ClipSlotList")
            for c in tr["clips"]:
                v = slots[int(c["scene"])].find("ClipSlot/Value")
                if len(v):
                    raise ValueError(f"two clips for scene {c['scene']} on track {tr['label']}")
                v.append(ref(make(cid, c, 0, c["beats"]), c))
                cid += 1
        tr_el.insert(len(tr_el) - len(returns), t)
    if scenes is not None:
        sc = ls.find("Scenes")
        sproto = copy.deepcopy(sc[0])
        for s in list(sc):
            sc.remove(s)
        for k, nm in enumerate(scenes):
            s = copy.deepcopy(sproto)
            s.set("Id", str(k))
            _set(s, "Name", nm)
            _set(s, "Tempo", _num(bpm))  # the scene's own tempo stays off; this is only what it shows if turned on
            sc.append(s)
    if not arrangement:
        locators = ()
    lo = ls.find("Locators/Locators")
    if lo is not None:
        for k, (beat, nm) in enumerate(locators):
            e = ET.SubElement(lo, "Locator", Id=str(k))
            for tag, v in (("LomId", "0"), ("Time", _num(beat)), ("Name", _text(nm)), ("Annotation", ""), ("IsSongStart", "false")):
                ET.SubElement(e, tag, Value=v)
    mt = ls.find("MainTrack") if ls.find("MainTrack") is not None else ls.find("MasterTrack")
    if main:
        nxt = _insert(mt, [d(ids) if callable(d) else d for d in main.get("devices") or []], nxt)
        if main.get("volume") is not None:
            _set(mt, "DeviceChain/Mixer/Volume/Manual", f"{float(main['volume']):.6f}")
    ls.find("NextPointeeId").set("Value", str(nxt))
    main = mt
    tempo = main.find("DeviceChain/Mixer/Tempo")
    _set(tempo, "Manual", _num(bpm))
    tid = tempo.find("AutomationTarget").get("Id")
    for env in main.iter("AutomationEnvelope"):
        if env.find("EnvelopeTarget/PointeeId").get("Value") == tid:
            for ev in env.iter("FloatEvent"):
                ev.set("Value", _num(bpm))
    if arrangement:
        tp = ls.find("Transport")
        _set(tp, "LoopStart", 0); _set(tp, "LoopLength", _num(total_beats)); _set(tp, "LoopOn", "true")
    out = Path(dest) / f"{name}.als"
    with gzip.open(out, "wb") as fh:
        fh.write(('<?xml version="1.0" encoding="UTF-8"?>\n' + ET.tostring(root, encoding="unicode")).encode("utf-8"))
    return out
