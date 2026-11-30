"""A sketch as an Ableton Live set: one audio track per lane, an arrangement clip wherever that lane plays, at the
sketch's tempo, with muted lanes kept as muted tracks.

The set starts from Live's own empty template (DefaultLiveSet.als inside the installed Live app), so it has your
version's structure; nothing from Ableton is stored in this repo. Each lane's audio is the exact stem the sketchpad
renders (trimmed, tempo- and key-matched, faded, with your levels baked in), written next to the set; the clips
point into it, warped at the set's tempo so changing the tempo in Live still keeps them in time.
"""
import copy
import gzip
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


def _set(el, path, value):
    node = el.find(path)
    if node is None:
        raise KeyError(path)
    node.set("Value", str(value))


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
<TransientResolution Value="6" /><TransientLoopMode Value="2" /><TransientEnvelope Value="100" /><ComplexProFormants Value="100" /><ComplexProEnvelope Value="128" />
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
            if "Id" in el.attrib and (el.tag.endswith("Target") or el.tag == "Pointee"):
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
            clip = ET.fromstring(CLIP.format(id=j, a=f"{a:g}", b=f"{b:g}", ls=f"{a:g}", le=f"{b:g}", loop="false", gain="1",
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
    _set(tempo, "Manual", f"{bpm:g}")
    tid = tempo.find("AutomationTarget").get("Id")
    for env in main.iter("AutomationEnvelope"):
        if env.find("EnvelopeTarget/PointeeId").get("Value") == tid:
            for ev in env.iter("FloatEvent"):
                ev.set("Value", f"{bpm:g}")
    tr = ls.find("Transport")
    _set(tr, "LoopStart", 0); _set(tr, "LoopLength", f"{total:g}"); _set(tr, "LoopOn", "true")
    out = Path(dest) / f"{name}.als"
    xml = ET.tostring(root, encoding="unicode")
    with gzip.open(out, "wb") as f:
        f.write(('<?xml version="1.0" encoding="UTF-8"?>\n' + xml).encode("utf-8"))
    return out


def write_arrangement(dest, name, tracks, bpm, total_beats, locators=()):
    """An arrangement of looping clips (write_mashup without Session clips).

    tracks: [{label, category, volume (linear, 1 = 0 dB), mute, drums,
              clips: [{file (a WAV exactly `beats` long at bpm), start, end (beats in the arrangement), beats, gain,
                       label}]}]
    locators: [(beat, name)]. Each clip loops its file from its start to its end, warped 1:1 at the set's tempo.
    -> dest/<name>.als"""
    return write_mashup(dest, name, tracks, bpm, total_beats, locators)


def _clip(cid, c, color, drums, a, b):
    """An AudioClip looping c's file (exactly c["beats"] long) from a to b, warped 1:1 at the set's tempo.
    Warp mode: Beats, which at 1:1 plays the file as it is (Complex would process it even with nothing to stretch);
    Complex Pro only for a clip with a Transposition envelope, where Live has to shift the pitch."""
    info = sf.info(str(c["file"]))
    secs = info.frames / info.samplerate
    return ET.fromstring(CLIP.format(id=cid, a=f"{a:g}", b=f"{b:g}", ls="0", le=f"{c['beats']:g}",
                                     loop="true", gain=f"{float(c.get('gain', 1)):.6f}", color=color,
                                     frames=info.frames, sr=info.samplerate, warp=WARP["pro" if c.get("pitch") else "beats"],
                                     sec1=f"{secs:.6f}", beat1=f"{c['beats']:g}"))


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
    env = ET.SubElement(clip.find("Envelopes/Envelopes"), "ClipEnvelope", Id="0")
    ET.SubElement(ET.SubElement(env, "EnvelopeTarget"), "PointeeId", Value=str(target))
    auto = ET.SubElement(env, "Automation")
    ev = ET.SubElement(auto, "Events")
    k = 0
    ET.SubElement(ev, "FloatEvent", Id=str(k), Time="-63072000", Value=f"{first:g}")
    for t, old, new_ in merged:
        if old == new_:
            continue
        for val in (old, new_):
            k += 1
            ET.SubElement(ev, "FloatEvent", Id=str(k), Time=f"{t:g}", Value=f"{val:g}")
    tv = ET.SubElement(auto, "AutomationTransformViewState")
    ET.SubElement(tv, "IsTransformPending", Value="false")
    ET.SubElement(tv, "TimeAndValueTransforms")
    ET.SubElement(ET.SubElement(env, "LoopSlot"), "Value")
    sp = ET.SubElement(env, "ScrollerTimePreserver")
    ET.SubElement(sp, "LeftTime", Value="0")
    ET.SubElement(sp, "RightTime", Value="0")


# ---------------------------------------------------------------- the mixer's effects as Live's devices
# Device XML is the installed Live's own default preset (Core Library/Defaults/Audio Effects/<name>.adv), with the
# values set; nothing from Ableton is stored here. Numbers below that come from Live's files: EQ Eight's filter types
# (1 low cut 12 dB, 2 low shelf, 3 bell, 5 high shelf, 6 high cut 12 dB: as its factory presets use them), Delay's
# synced times (the index into 1, 2, 3, 4, 5, 6, 8, 16 sixteenths), Hybrid Reverb's routing (3: convolution only, as
# its convolution presets) and its EQ's band types (0: a cut, 1: a shelf).
SIXTEENTHS = {"1/16": 0, "1/8": 1, "3/16": 2, "1/4": 3}
DEVICES = ("EQ Eight", "Delay", "Hybrid Reverb")


def device(name):
    """Live's default preset of an audio effect, as its device element (a fresh copy)."""
    f = template().parents[2] / "Core Library" / "Defaults" / "Audio Effects" / f"{name}.adv"
    if not f.exists():
        raise FileNotFoundError(f"Live's default {name} preset isn't where it is expected ({f.name})")
    return ET.parse(gzip.open(f)).getroot()[0]


def devices_ok():
    """Raises FileNotFoundError when the devices the effects need can't be taken from the installed Live."""
    for n in DEVICES:
        device(n)


def _par(dev, name, value):
    el = dev.find(f"{name}/Manual")
    if el is None:
        raise KeyError(f"{dev.tag} has no parameter {name}")
    el.set("Value", ("true" if value else "false") if isinstance(value, bool) else f"{value:g}" if isinstance(value, int) else f"{float(value):.6f}")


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


def mixer_eq(gains, on=True):
    """The mixer's EQ: low shelf 200 Hz, bell 1 kHz (Q 0.8), high shelf 5 kHz."""
    lo, mid, hi = (max(-15.0, min(15.0, float(g))) for g in gains)
    return eq8([(2, 200, lo, 0.7071), (3, 1000, mid, 0.8), (5, 5000, hi, 0.7071)], on)


def delay_wet(amount):
    """Delay's Dry/Wet for the mixer's delay amount (the echoes' level beside the untouched dry sound).
    Measured in Live 12 (livecal, a bounce of the calibration set): with DryWetMode 0 the knob at w plays the dry at
    cos^2(w pi/2) and the echoes at sin^2(w pi/2) (25%: 0.854 and 0.145; 50%: 0.5 and 0.5). So the echoes are `amount`
    of the dry at w = 2/pi atan(sqrt(amount)); the dry then plays at 1 / (1 + amount), which the exporter makes up in
    the clips' gain. (DryWetMode 1, Live's equal-loudness option, measured 0.974 and 0.225 at 25%: not used.)"""
    import math
    return 2 / math.pi * math.atan(math.sqrt(max(0.0, float(amount))))


# Hybrid Reverb as convolver() sets it, measured the same way: at Dry/Wet 50% the dry plays at 0.707, and the reverb is
# our impulse response at 0.707 x HR_WET (at 100% wet it came out 3.0 dB under the response in every band, its shape
# and decay kept). Its Dry/Wet law away from 50% isn't measured, so the knob stays at 50% and the reverb's level is put
# into the impulse response file itself (the exporter writes it scaled); the dry is made up in the clips' gain.
HR_WET, HR_HALF = 0.708, 0.7071


def mixer_delay(note, feedback, amount):
    """The mixer's delay on its own track: one synced note value on both sides, its feedback, the echoes filtered
    (Live's filter is a band-pass, set wide for the mixer's 4.5 kHz low-pass. Measured on the first echo: flat from 100 Hz to 2 kHz,
    -2 dB at 4 kHz, -4 at 5 kHz, -12 at 8 kHz, and -5 dB at 50 Hz; the mixer's has +2 dB at 4 kHz, 0 at 5 kHz, -10 at 8 kHz and
    no low cut, so Live's echoes are a little duller and thinner. The time index and the feedback measured exact)."""
    d = device("Delay")
    k = SIXTEENTHS.get(note, 1)
    _par(d, "DelayLine_Link", True); _par(d, "DelayLine_PingPong", False)
    for side in "LR":
        _par(d, f"DelayLine_Sync{side}", True); _par(d, f"DelayLine_SyncedSixteenth{side}", k)
        _par(d, f"DelayLine_Offset{side}", 0.0)
    _par(d, "Feedback", max(0.0, min(0.95, float(feedback))))
    _par(d, "Filter_On", True); _par(d, "Filter_Frequency", 280.0); _par(d, "Filter_Bandwidth", 8.0)
    _par(d, "Modulation_AmountTime", 0.0); _par(d, "Modulation_AmountFilter", 0.0)
    _par(d, "DryWet", delay_wet(amount))
    d.find("DryWetMode").set("Value", "0")
    return d


def convolver(ir, dest, wet=1.0):
    """Hybrid Reverb on a track, playing only an impulse response file of ours (a WAV under dest): no algorithm, no
    pre-delay, no shaping of the response. Its own EQ, which filters the reverb and not the dry sound, stands in for
    the mixer's filters round the convolver: a 180 Hz low cut and a 9 kHz high cut (band type 0 is the cut, as the
    factory presets use it; slope 1 is taken to be 12 dB per octave).
    Dry/Wet is 50%, the one setting measured in Live (HR_WET, HR_HALF): the reverb's level is in the file (the
    exporter scales the response), and the exporter makes up the dry in the clips' gain. wet: unused, kept for callers."""
    ir = Path(ir)
    info = sf.info(str(ir))
    d = device("Hybrid Reverb")
    h = d.find("ImpulseResponseHandler")
    ref = h.find("SampleSlot/Value/SampleRef")
    if ref is None:
        raise FileNotFoundError("Live's default Hybrid Reverb preset holds no impulse response to replace")
    _set(ref, "FileRef/RelativePathType", 1)
    _set(ref, "FileRef/RelativePath", str(ir.relative_to(dest)))
    _set(ref, "FileRef/Path", str(ir))
    _set(ref, "FileRef/OriginalFileSize", ir.stat().st_size)
    _set(ref, "FileRef/OriginalCrc", 0)
    _set(ref, "LastModDate", int(ir.stat().st_mtime))
    _set(ref, "DefaultDuration", info.frames)
    _set(ref, "DefaultSampleRate", info.samplerate)
    two = h.find("SampleSlotTrueStereo/Value")  # (a second file for the right input: ours is one stereo file)
    for c in list(two):
        two.remove(c)
    _set(d, "UserName", "")
    _set(d, "Convolution_IrPostProcessingOn", "false")
    _par(d, "Routing", 3)
    _par(d, "PreDelay_Sync", False); _par(d, "PreDelay_Time", 0.0); _par(d, "PreDelay_FeedbackTime", 0.0)
    _par(d, "Eq_On", True); _par(d, "Eq_PreAlgo", False)
    _par(d, "Eq_LowBandType", 0); _par(d, "Eq_LowBandFrequency", 180.0); _par(d, "Eq_LowBandGain", 1.0); _par(d, "Eq_LowBandSlope", 1)
    _par(d, "Eq_HighBandType", 0); _par(d, "Eq_HighBandFrequency", 9000.0); _par(d, "Eq_HighBandGain", 1.0); _par(d, "Eq_HighBandSlope", 1)
    _par(d, "Eq_Peak1Gain", 1.0); _par(d, "Eq_Peak2Gain", 1.0)
    _par(d, "Vintage", 0); _par(d, "StereoWidth", 1.0); _par(d, "BassMono", False)
    _par(d, "Send", 1.0); _par(d, "DryWet", 0.5)
    return d


def _renumber(el, nxt):
    """Fresh set-wide ids for everything automation can point at inside el. -> the next free id"""
    for e in el.iter():
        if "Id" in e.attrib and (e.tag.endswith("Target") or e.tag == "Pointee"):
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


def write_mashup(dest, name, tracks, bpm, total_beats, locators=(), scenes=None, arrangement=True):
    """The Mashup export as a Live set: clips in the Arrangement (as write_arrangement), in Session View, or both.
    tracks as for write_arrangement, plus solo (the track's solo button) and each clip's scene (its section's index).
    A clip's pitch: [(from beat, to beat, semitones)] becomes its Transposition envelope (_transpose).
    The effects (all optional): a track's eq: [low, mid, high] dB with eq_on (an EQ Eight, switched off when eq_on is
    false), delay: {note, feedback, amount} (a Delay), reverb: {ir: a WAV under dest, wet: its level beside the dry
    sound} (a Hybrid Reverb playing that impulse response: convolver). In that order on the track. The returns and
    every send stay as Live's template has them.

    scenes: None (no Session clips; the template's scenes left as they are) or [scene name], one per section; then a
    track's clip with "scene": k goes in its slot k, looping over its own `beats` (not the section's length), and a
    slot with no clip is empty with its stop button, so launching the scene stops that track.
    arrangement: whether the clips are also laid out in the Arrangement (with the locators and the loop brace).
    -> dest/<name>.als"""
    root = ET.parse(gzip.open(template())).getroot()
    ls = root.find("LiveSet")
    tr_el = ls.find("Tracks")
    proto = tr_el.find("AudioTrack")
    for t in list(tr_el):
        if t.tag in ("AudioTrack", "MidiTrack", "GroupTrack"):
            tr_el.remove(t)
    nxt = int(ls.find("NextPointeeId").get("Value"))
    returns = [i for i, t in enumerate(list(tr_el)) if t.tag == "ReturnTrack"]
    cid = 0
    for k, tr in enumerate(tracks):
        t = copy.deepcopy(proto)
        t.set("Id", str(1000 + k))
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

        devs = []
        if tr.get("eq") is not None:
            devs.append(mixer_eq(tr["eq"], tr.get("eq_on", True)))
        if tr.get("delay"):
            devs.append(mixer_delay(tr["delay"].get("note"), tr["delay"].get("feedback", 0.35), tr["delay"]["amount"]))
        if tr.get("reverb"):
            devs.append(convolver(tr["reverb"]["ir"], dest, tr["reverb"]["wet"]))
        devs.extend(tr.get("devices") or [])  # (device elements made by the caller: the calibration set's)
        nxt = _insert(t, devs, nxt)
        tpose = dc.find("MainSequencer/TranspositionModulationTarget")

        def ref(clip, c):
            _set(clip, "Name", c.get("label") or tr["label"])
            _set(clip, "SampleRef/FileRef/RelativePath", str(Path(c["file"]).relative_to(dest)))
            _set(clip, "SampleRef/FileRef/Path", str(c["file"]))
            _set(clip, "SampleRef/FileRef/OriginalFileSize", Path(c["file"]).stat().st_size)
            _set(clip, "SampleRef/LastModDate", int(Path(c["file"]).stat().st_mtime))
            if c.get("pitch") and tpose is not None:
                _transpose(clip, tpose.get("Id"), c["pitch"])
            return clip

        if arrangement:
            events = dc.find("MainSequencer/Sample/ArrangerAutomation/Events")
            for c in sorted(tr["clips"], key=lambda c: c["start"]):
                events.append(ref(_clip(cid, c, color, tr.get("drums"), c["start"], c["end"]), c))
                cid += 1
        if scenes is not None:
            for seq in ("MainSequencer", "FreezeSequencer"):  # Live keeps both lists as long as the scene list
                _slots(dc.find(f"{seq}/ClipSlotList"), len(scenes))
            slots = dc.find("MainSequencer/ClipSlotList")
            for c in tr["clips"]:
                v = slots[int(c["scene"])].find("ClipSlot/Value")
                if len(v):
                    raise ValueError(f"two clips for scene {c['scene']} on track {tr['label']}")
                v.append(ref(_clip(cid, c, color, tr.get("drums"), 0, c["beats"]), c))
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
            _set(s, "Tempo", f"{bpm:g}")  # the scene's own tempo stays off; this is only what it shows if turned on
            sc.append(s)
    if not arrangement:
        locators = ()
    lo = ls.find("Locators/Locators")
    if lo is not None:
        for k, (beat, nm) in enumerate(locators):
            e = ET.SubElement(lo, "Locator", Id=str(k))
            for tag, v in (("LomId", "0"), ("Time", f"{beat:g}"), ("Name", nm), ("Annotation", ""), ("IsSongStart", "false")):
                ET.SubElement(e, tag, Value=v)
    ls.find("NextPointeeId").set("Value", str(nxt))
    main = ls.find("MainTrack") if ls.find("MainTrack") is not None else ls.find("MasterTrack")
    tempo = main.find("DeviceChain/Mixer/Tempo")
    _set(tempo, "Manual", f"{bpm:g}")
    tid = tempo.find("AutomationTarget").get("Id")
    for env in main.iter("AutomationEnvelope"):
        if env.find("EnvelopeTarget/PointeeId").get("Value") == tid:
            for ev in env.iter("FloatEvent"):
                ev.set("Value", f"{bpm:g}")
    if arrangement:
        tp = ls.find("Transport")
        _set(tp, "LoopStart", 0); _set(tp, "LoopLength", f"{total_beats:g}"); _set(tp, "LoopOn", "true")
    out = Path(dest) / f"{name}.als"
    with gzip.open(out, "wb") as fh:
        fh.write(('<?xml version="1.0" encoding="UTF-8"?>\n' + ET.tostring(root, encoding="unicode")).encode("utf-8"))
    return out
