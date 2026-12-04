"""Ableton Live presets: Drum Racks (.adg) whose pads are your samples or a sample's syllable chops.

Built from a factory Live 12 Drum Rack as a template (so the XML is exactly what this Live version expects):
every pad is a clone of the template's first pad with the sample, name and note swapped and the Drum Sampler set
to play the whole sample (trigger mode, no effect, full filter) at its own level at velocity 127 (its Volume set by
the law measured in Calibration 4, als.drum_sampler_db). The template's own devices outside the pads (the factory
kit's Saturator after the Drum Rack, a Delay on a return) are switched off: the pads play dry, as on the page.

    drum_rack([(abs_wav_path, "pad name"), ...], "Rack name", out_path)     -> .adg
    chops(rel, n=16) -> [(y, start_s)]                                        syllable/onset slices of a sample
"""
import gzip
import re
from pathlib import Path

import numpy as np
import soundfile as sf

from . import config as C

TEMPLATE = Path("/Applications/Ableton Live 12 Suite.app/Contents/App-Resources/Core Library/Racks/Drum Racks/"
                "Sampled/Rattle Kit.adg")
BASE_NOTE = 36  # C1 = first pad
MAX_PADS = 128 - BASE_NOTE  # 92: pad k plays note 36 + k, and MIDI notes stop at 127


def _template():
    cands = [TEMPLATE] + sorted(Path("/Applications").glob("Ableton Live*/Contents/App-Resources/Core Library/"
                                                            "Racks/Drum Racks/*/*.adg"))
    for t in cands:
        if t.exists():
            x = gzip.open(t).read().decode("utf-8")
            if "<DrumBranchPreset" in x and "<DrumCell " in x:
                return x
    raise FileNotFoundError("no Ableton Live Drum Rack found to use as a template")


def _set(block, tag, value):
    """Set <Tag><Manual Value=...> (automatable param) or <Tag Value=...> (plain) inside the first occurrence."""
    m = re.search(rf"(<{tag}>\s*<LomId Value=\"0\" />\s*<Manual Value=\")([^\"]*)(\")", block)
    if m:
        return block[:m.start(2)] + str(value) + block[m.end(2):]
    return re.sub(rf"(<{tag} Value=\")[^\"]*(\")", lambda mm: mm.group(1) + str(value) + mm.group(2), block, count=1)


def _esc(s):
    s = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", "", str(s))  # (control characters: not well-formed XML)
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;")


def _pad(tpl, k, path, label, choke=0, vel_to_vol=None, db=0.0):
    """One pad from the template's first: vel_to_vol (Vel > Vol, 0..1) as given, else the template's own (the factory
    kits': 35%); the Drum Sampler's Volume so that velocity 127 plays the sample at its own level, db more. What
    falls outside the Drum Sampler's Volume range (-36..36 dB) goes on the pad's chain volume (as als.drum_rack)."""
    from .als import drum_sampler_db
    info = sf.info(str(path))
    if vel_to_vol is None:
        m = re.search(r'<Voice_VelocityToVolume>\s*<LomId Value="0" />\s*<Manual Value="([^"]*)"', tpl)
        vel_to_vol = float(m.group(1)) if m else 1.0
    vel_to_vol = max(0.0, min(1.0, float(vel_to_vol)))
    want = float(db or 0) - drum_sampler_db(vel_to_vol, 127)
    cell = max(-36.0, min(36.0, want))
    chain = max(0.0003162277571, min(1.99526238, 10 ** ((want - cell) / 20)))
    b = re.sub(r'<DrumBranchPreset Id="\d+">', f'<DrumBranchPreset Id="{k}">', tpl, count=1)
    b = re.sub(r'(<DrumBranchPreset Id="\d+">\s*<Name Value=")[^"]*', lambda m: m.group(1) + _esc(label), b, count=1)
    fr = (f'<FileRef>\n<RelativePathType Value="0" />\n<RelativePath Value="" />\n<Path Value="{_esc(str(path))}" />\n'
          f'<Type Value="2" />\n<LivePackName Value="" />\n<LivePackId Value="" />\n'
          f'<OriginalFileSize Value="{path.stat().st_size}" />\n<OriginalCrc Value="0" />\n</FileRef>')
    b = re.sub(r"<UserSample>.*?<FileRef>.*?</FileRef>", lambda m: m.group(0)[:m.group(0).index("<FileRef>")] + fr, b,
               count=1, flags=re.S)
    b = _set(b, "DefaultDuration", info.frames)
    b = _set(b, "DefaultSampleRate", info.samplerate)
    b = _set(b, "LastModDate", int(path.stat().st_mtime))
    for tag, v in [("Voice_Envelope_Mode", 0), ("Voice_Envelope_Attack", 0.0001),
                   ("Voice_Envelope_Hold", round(min(60.0, info.duration + 0.05), 4)), ("Voice_Envelope_Decay", 0.25),
                   ("Voice_PlaybackStart", 0), ("Voice_PlaybackLength", 1), ("Voice_Transpose", 0),
                   ("Voice_Filter_Frequency", 21999.9902), ("Voice_Filter_On", "false"), ("Effect_On", "false"),
                   ("Voice_VelocityToVolume", round(vel_to_vol, 6)), ("Volume", round(cell, 4)), ("Pan", 0)]:
        b = _set(b, tag, v)
    if chain != 1.0:  # the chain's own Volume (linear), in the branch's AudioBranchMixerDevice
        i = b.find("<AudioBranchMixerDevice")
        if i < 0:
            raise ValueError("the template's pad has no chain mixer to take its level")
        b = b[:i] + _set(b[i:], "Volume", f"{chain:.6f}")
    b = re.sub(r'(<BrowserContentPath Value=")[^"]*', r"\1", b)
    b = re.sub(r'(<ReceivingNote Value=")\d+', lambda m: m.group(1) + str(128 - (BASE_NOTE + k)), b)
    b = re.sub(r'(<ChokeGroup Value=")\d+', lambda m: m.group(1) + str(int(choke or 0)), b)  # 0 = none
    return b


GROUPS = ("InstrumentGroupDevice", "DrumGroupDevice", "AudioEffectGroupDevice", "MidiEffectGroupDevice")
KEEP = GROUPS + ("AudioBranchMixerDevice", "MidiBranchMixerDevice")


def _dry(x):
    """The template with every device outside the pads switched off (the racks and their chain mixers kept). A device
    whose On is mapped to a macro (Rattle Kit's Saturator: On and Dry/Wet on its "Dry/Wet" macro) gets that macro at 0
    too, so the mapping can't switch it back on. (In a preset a rack is a GroupDevicePreset: its device, holding the
    macros, then its chains' presets, so a device's macros are those of the innermost GroupDevicePreset round it.)"""
    presets, stack = [], []
    for m in re.finditer(r"<(/?)GroupDevicePreset\b[^>]*>", x):
        if not m.group(1):
            stack.append(m.start())
        elif stack:
            presets.append((stack.pop(), m.end()))
    edits, macros = [], set()  # edits: (start, end, new text); macros: (rack device's start, end, macro index)
    for m in re.finditer(r"<Device>\s*<(\w+) Id=\"\d+\">", x):
        if m.group(1) in KEEP:
            continue
        on = re.compile(r"<On>.*?</On>", re.S).search(x, m.end())
        if not on:
            continue
        blk = on.group(0)
        edits.append((on.start(), on.end(), re.sub(r'(<Manual Value=")true(")', r"\1false\2", blk, count=1)))
        ch, mc = re.search(r'<Channel Value="(\d+)"', blk), re.search(r'<NoteOrController Value="(\d+)"', blk)
        round_ = [p_ for p_ in presets if p_[0] < m.start() < p_[1]]
        if ch and mc and ch.group(1) == "16" and round_:
            g = re.compile(r"<(%s) Id=\"\d+\">" % "|".join(GROUPS)).search(x, max(round_)[0])
            if g:
                macros.add((g.start(), x.index(f"</{g.group(1)}>", g.start()), int(mc.group(1))))
    for a, b, n in macros:
        for mm in re.finditer(r"<MacroControls\.%d>\s*<LomId Value=\"0\" />\s*<Manual Value=\"([^\"]*)" % n, x[a:b]):
            edits.append((a + mm.start(1), a + mm.end(1), "0"))
    for a, b, t in sorted(edits, reverse=True):
        x = x[:a] + t + x[b:]
    return x


def drum_rack(pads, name, out, vel_to_vol=None):
    """pads: [(Path to wav, label[, choke group[, level in dB]])] (the first MAX_PADS, 92: pad k is note 36 + k). vel_to_vol: the Drum Sampler's Vel > Vol
    on every pad (None: the factory kit's own, 35%). At velocity 127 every pad plays its sample at its own level (its
    level in dB more), and at a strength's velocity as als.drum_velocity(strength, vel_to_vol) gives it. Writes a
    gzipped .adg; returns its path."""
    x = _template()
    spans = [m.span() for m in re.finditer(r"<DrumBranchPreset Id=\"\d+\">.*?</DrumBranchPreset>", x, re.S)]
    first, last = spans[0][0], spans[-1][1]
    tpl = x[spans[0][0]:spans[0][1]]
    body = "\n".join(_pad(tpl, k, Path(pd[0]), pd[1], pd[2] if len(pd) > 2 else 0, vel_to_vol, pd[3] if len(pd) > 3 else 0.0)
                     for k, pd in enumerate(pads[:MAX_PADS]))
    x = _dry(x[:first] + "\0PADS\0" + x[last:]).replace("\0PADS\0", body)
    # rack names: every UserName that carried the factory kit's name
    kit = re.search(r'<UserName Value="([^"]+)"', x)
    if kit:
        x = x.replace(f'<UserName Value="{kit.group(1)}"', f'<UserName Value="{_esc(name)}"')
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    with gzip.open(out, "wb") as fh:
        fh.write(x.encode("utf-8"))
    return out


SIMPLER_DIR = Path("/Applications/Ableton Live 12 Suite.app/Contents/App-Resources/Core Library")


def _simpler_templates():
    """(the default Simpler, a sample part from a factory Simpler preset): Live's own XML, as for racks."""
    roots = [SIMPLER_DIR] + sorted(Path("/Applications").glob("Ableton Live*/Contents/App-Resources/Core Library"))
    for r in roots:
        d = r / "Defaults" / "Instruments" / "Simpler.adv"
        if not d.exists():
            continue
        for f in sorted((r / "Devices" / "Instruments" / "Simpler").glob("*/*.adv")):
            x = gzip.open(f).read().decode("utf-8")
            m = re.search(r"<MultiSamplePart Id=.*?</MultiSamplePart>", x, re.S)
            if m:
                return gzip.open(d).read().decode("utf-8"), m.group(0)
    raise FileNotFoundError("no Ableton Live Simpler preset found to use as a template")


def simpler(path, name, out, loop=None, root=None):
    """A Simpler preset (.adv) playing path, with a forward sustain loop (start, end in frames) if given: the
    sound plays from its start and holds on the loop while a key is down. root: the MIDI note that plays it as
    recorded (a pad in F: F plays it as is, G plays it a tone up)."""
    path = Path(path)
    info = sf.info(str(path))
    x, part = _simpler_templates()
    n = info.frames
    fr = (f'<FileRef>\n<RelativePathType Value="0" />\n<RelativePath Value="" />\n<Path Value="{_esc(str(path))}" />\n'
          f'<Type Value="2" />\n<LivePackName Value="" />\n<LivePackId Value="" />\n'
          f'<OriginalFileSize Value="{path.stat().st_size}" />\n<OriginalCrc Value="0" />\n</FileRef>')
    part = re.sub(r"<FileRef>.*?</FileRef>", lambda m: fr, part, count=1, flags=re.S)
    part = re.sub(r'(<Name Value=")[^"]*', lambda m: m.group(1) + _esc(name), part, count=1)
    part = re.sub(r'(<SampleEnd Value=")\d+', lambda m: m.group(1) + str(n - 1), part, count=1)
    part = re.sub(r'(<DefaultDuration Value=")\d+', lambda m: m.group(1) + str(n), part, count=1)
    part = re.sub(r'(<DefaultSampleRate Value=")\d+', lambda m: m.group(1) + str(info.samplerate), part, count=1)
    part = re.sub(r'(<LastModDate Value=")\d+', lambda m: m.group(1) + str(int(path.stat().st_mtime)), part, count=1)
    part = re.sub(r"<WarpMarkers>.*?</WarpMarkers>", "<WarpMarkers />", part, count=1, flags=re.S)
    a, b = loop if loop else (0, n - 1)
    sus = (f'<SustainLoop>\n<Start Value="{a}" />\n<End Value="{b}" />\n<Mode Value="{1 if loop else 0}" />\n'
           f'<Crossfade Value="0" />\n<Detune Value="0" />\n</SustainLoop>')
    part = re.sub(r"<SustainLoop>.*?</SustainLoop>", lambda m: sus, part, count=1, flags=re.S)
    part = re.sub(r"(<ReleaseLoop>.*?<End Value=\")\d+", lambda m: m.group(1) + str(n - 1), part, count=1, flags=re.S)
    if root is not None:
        part = re.sub(r'(<RootKey Value=")\d+', lambda m: m.group(1) + str(int(root)), part, count=1)
    x = x.replace("<SampleParts />", "<SampleParts>\n" + part + "\n</SampleParts>", 1)
    if loop:  # Simpler's own loop controls: the region ends at the loop end; the loop is its last stretch
        x = _set(x, "SampleLength", round((b + 1) / n, 6))
        x = _set(x, "LoopOn", "true")
        x = _set(x, "LoopLength", round((b - a) / max(1, b), 6))
        x = _set(x, "LoopFade", 0)
    else:
        x = _set(x, "LoopOn", "false")
    x = re.sub(r'(<UserName Value=")[^"]*', lambda m: m.group(1) + _esc(name), x, count=1)
    x = re.sub(r"<LastPresetRef>.*?</LastPresetRef>", "<LastPresetRef>\n<Value />\n</LastPresetRef>", x, count=1,
               flags=re.S)
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    with gzip.open(out, "wb") as fh:
        fh.write(x.encode("utf-8"))
    return out


def segments(rel, n=16, min_len=0.08):
    """Where a sample would be sliced (chops / drum-lane slices): [(start s, end s)], at most n."""
    from .edit import _load
    y = _load(rel)
    return [(a / C.SR, e / C.SR) for a, e in _segs(y, n, min_len)]


def _segs(y, n, min_len):
    import librosa
    sr = C.SR
    on = librosa.onset.onset_detect(y=y.mean(0), sr=sr, hop_length=256, backtrack=True, units="samples").tolist()
    b = sorted(set([0] + [o for o in on if o > 0] + [y.shape[1]]))
    segs = [[a, e] for a, e in zip(b[:-1], b[1:])]
    segs = [s for s in segs if s[1] - s[0] > 0] or [[0, y.shape[1]]]
    while len(segs) > n or any(s[1] - s[0] < min_len * sr for s in segs) and len(segs) > 1:
        k = int(np.argmin([s[1] - s[0] for s in segs]))
        j = k - 1 if k == len(segs) - 1 or (k > 0 and segs[k - 1][1] - segs[k - 1][0] < segs[k + 1][1] - segs[k + 1][0]) else k + 1
        a, c = min(k, j), max(k, j)
        segs[a:c + 1] = [[segs[a][0], segs[c][1]]]
    return segs


def chops(rel, n=16, min_len=0.08):
    """Slice a sample at onsets (syllables / notes) into at most n chops, merging the shortest neighbours."""
    from .edit import _load
    y = _load(rel)
    sr = C.SR
    segs = _segs(y, n, min_len)
    out = []
    for a, e in segs:
        z = y[:, a:e].copy()
        f = min(int(0.004 * sr), z.shape[1] // 4)
        if f:
            z[:, :f] *= np.linspace(0, 1, f, dtype=np.float32)
            z[:, -f:] *= np.linspace(1, 0, f, dtype=np.float32)
        out.append((z, a / sr))
    return out
