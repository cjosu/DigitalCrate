"""The mix to Ableton Live (docs/plans/mashup-ableton.md): export() and where it writes."""
import hashlib
import json
from pathlib import Path

import numpy as np

from .. import config as C
from . import core
from .core import DRUM_ROLES, REVERBS, RVB, rvb_clean, rvb_res
from .prep import library
from .groove import target
from .align import apply as align_apply
from .render import clean_cut, clean_fades, clean_pr, clean_tenv, CLEANABLE, cut_bars, half_bar, render, src_bars, clean_tune, TUNABLE
from .fits import info
from .strip import _skip_plays, section_label, section_name
from .loops import bounce_render, oneshot_loop, _rack_file, rack_groove, rack_loop, rack_notes, rack_pad_cell, skip_loop


# ---------------------------------------------------------------- to Ableton Live (docs/plans/mashup-ableton.md)

ROLE_CAT = dict(pad="Pads & Atmospheres", drums="Percussion", tops="Percussion", rack="Percussion", skip="Percussion", bass="Bass & Sub", vocals="Vocals", other="Chords & Keys", oneshot="Vocal Atmospheres")


def _copy_fresh(src, g):
    """Copy src to g unless g is already that file (copy2 keeps the time: the same size and time is the same copy)."""
    import shutil
    a = Path(src).stat()
    try:
        b = g.stat()
        if (b.st_size, b.st_mtime_ns) == (a.st_size, a.st_mtime_ns):
            return
    except FileNotFoundError:
        pass
    shutil.copy2(src, g)


def _digest(f):
    """A short hash of a file's bytes: what an export names a file made from it by (its effects rendered in)."""
    h = hashlib.sha1()
    with open(f, "rb") as fh:
        for b in iter(lambda: fh.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()[:8]


def _rack_pads_midi(p, reg, parts, root=None):
    """Put a rack slot's pads into its Drum Rack (reg: the track's {pads, keys, names}, shared by every section it plays
    in: a pad set the same way in two sections is one pad), its sample and takes copied into parts. A pad's takes get
    pads of their own on the notes after it, named "<name> take 2"... -> {(pad index, take): note}"""
    from ..ableton import BASE_NOTE
    from ..export import _safe
    out = {}

    def copy(path):
        src = _rack_file(path, root)
        if src is None:
            return None
        h = hashlib.sha1(str(path).encode()).hexdigest()[:6]
        g = parts / (_safe(f"Rack - {Path(str(path)).stem}")[:60] + f" {h}{src.suffix.lower()}")
        _copy_fresh(src, g)  # (a sample re-cut since the last export of this name: copied again)
        return g

    for j, x in enumerate(p.get("pads") or ()):
        key = json.dumps([x.get("sample"), list(x.get("takes") or []), x.get("start") or 0, x.get("end"), x.get("tune") or 0,
                          x.get("decay") or 0, float(x.get("db") or 0), int(x.get("choke") or 0), x.get("label") or x.get("kind") or ""])
        if key not in reg["keys"]:
            f = copy(x.get("sample"))
            notes = []
            if f is not None:
                base = str(x.get("label") or x.get("kind") or Path(str(x.get("sample"))).stem).strip() or "pad"
                name, k = base, 2
                while name in reg["names"]:  # (the same name for a pad set another way in another snapshot)
                    name = f"{base} ({k})"; k += 1
                reg["names"].add(name)
                common = dict(gain=10 ** (float(x.get("db") or 0) / 20), choke=int(x.get("choke") or 0), variant=key)
                for w, (path, take) in enumerate([(x.get("sample"), False)] + [(t, True) for t in x.get("takes") or []]):
                    g = f if w == 0 else copy(path)
                    note = BASE_NOTE + len(reg["pads"])
                    if g is None or note > 127:
                        notes.append(None)
                        continue
                    reg["pads"].append(dict(common, name=name if w == 0 else f"{name} take {w + 1}", file=g, note=note,
                                            **rack_pad_cell(x, g, take)))
                    notes.append(note)
            reg["keys"][key] = notes
        for w, note in enumerate(reg["keys"][key]):
            if note is not None:
                out[j, w] = note
    return out


REVERB_WET = 0.9


def _live_reverb(kind, decay, pre=0, hc=None):
    """The response file the Live export's Hybrid Reverb plays (the mixer's, its filters in it: mixfx.reverb_filtered;
    a track's own pre-delay as silence at its start and its high cut filtered in) and its level as Hybrid weighs it
    (als.ir_level). -> (float32 (2, n), level)"""
    from .. import als, mixfx
    hc = float(hc or mixfx.REVERB_HC)
    key = (kind if kind in REVERBS else "plate", float(decay or 0), float(pre or 0), hc)
    if key not in _LIVE_IR:
        ir = mixfx.reverb_filtered(reverb_ir(kind, decay, extra=pre), C.SR, hc=hc)
        if len(_LIVE_IR) >= 8:
            _LIVE_IR.pop(next(iter(_LIVE_IR)))
        _LIVE_IR[key] = (ir, als.ir_level(ir))
    return _LIVE_IR[key]


_LIVE_IR = {}

def reverb_ir(kind="plate", decay=None, sr=None, extra=0):
    """The mixer's reverb as its impulse response: the page's BLEND.makeIR, number for number (the same seeded noise,
    three bands each with its own decay, a few early echoes, scaled to the same loudness whatever its length).
    extra: a track's own pre-delay in ms, silence before it (as the page's makeIR). -> float32 (2, n)"""
    from scipy.signal import lfilter
    sr = int(sr or C.SR)
    kind = kind if kind in REVERBS else "plate"
    R = REVERBS[kind]
    T = max(0.2, min(8.0, float(decay or 0) or R["decay"]))
    n = int(np.ceil((T * 1.25 + R["pre"]) * sr))
    pre = int(R["pre"] * sr)
    m, er = n - pre, int(R["er"])
    draws = 2 * (4 * m + 2 * er)
    # the page's generator (seed = seed * 1664525 + 1013904223 mod 2^32, from 1234567), all its draws at once:
    # x_k = a^k x_0 + c (a^(k-1) + ... + 1), the powers and their sums wrapping in 32 bits as its seed does
    ak = np.cumprod(np.full(draws, 1664525, np.uint32), dtype=np.uint32)
    geo = np.concatenate([[1], 1 + np.cumsum(ak[:-1], dtype=np.uint32)]).astype(np.uint32)
    u = (ak * np.uint32(1234567) + np.uint32(1013904223) * geo).astype(np.uint32) / 4294967296.0
    out = np.zeros((2, n))
    t = np.arange(m) / sr
    kL, kH = np.exp(-2 * np.pi * 350 / sr), np.exp(-2 * np.pi * 3500 / sr)
    tL, tM, tH = T * 1.15, T, T * (0.35 + 0.45 * R["bright"])
    att = int(0.012 * sr)
    e = lambda b: 10 ** (-3 * t / b)  # -60 dB at each band's decay time
    k = 0
    for ch in range(2):
        x = (u[k:k + 4 * m].reshape(m, 4).sum(1) - 2) * 1.2
        k += 4 * m
        lp = lfilter([1 - kL], [1, -kL], x)
        lp2 = lfilter([1 - kH], [1, -kH], x)
        low, high, mid = lp, x - lp2, lp2 - lp
        out[ch, pre:] = (low * e(tL) * 1.6 + mid * e(tM) + high * e(tH) * R["bright"]) * np.minimum(1, np.arange(m) / att)
        for j in range(er):
            at = pre + int((0.004 + u[k] * 0.05) * sr * (1.6 if kind == "hall" else 1))
            sign = -1 if u[k + 1] < 0.5 else 1
            k += 2
            if at < n:
                out[ch, at] += sign * (0.9 - j * 0.08)
    out *= 1 / np.sqrt((out ** 2).sum() / 2 + 1e-12)
    off = int(np.floor(max(0.0, float(extra or 0)) * sr / 1000))
    return np.pad(out, ((0, 0), (off, 0))).astype(np.float32) if off else out.astype(np.float32)


def _export_fx(p):
    """A slot's effects as the Live set takes them: {eq, eq_on, delay, send, dry} with only what is in use.
    dry: what the Delay device leaves of the dry sound (made up in the clip's gain)."""
    out = {}
    from .. import mixfx
    if p.get("eq8") is not None:
        out["eq8"], out["eq_on"] = mixfx.eq8_bands(p["eq8"]), p.get("eqOn") is not False
    if p.get("fxOrder") is not None:
        out["fxOrder"] = mixfx.fx_order(p["fxOrder"])
    eq = [float(g or 0) for g in (list(p.get("eq") or []) + [0, 0, 0])[:3]]
    if any(eq) and "eq8" not in out:
        out["eq"], out["eq_on"] = eq, p.get("eqOn") is not False
    amount = float(p.get("dly") or 0)
    if amount > 0 and p.get("dlyOn") is not False:
        fb = p.get("fb")
        out["delay"] = dict(note=p.get("dt") or "1/8", feedback=0.35 if fb is None else float(fb), amount=amount)
    rev = float(p.get("rev") or 0)
    if rev > 0 and p.get("revOn") is not False:
        out["send"] = rev
        if rvb_clean(p.get("rvb")):   # (its own reverb: rvb_res against the mixer's, where the export has it)
            out["rvb"] = rvb_clean(p.get("rvb"))
    return out


def _export_mutes(sections):
    """What the export does with mute and solo. A slot muted (or soloed away) in every section it is in: its clips
    are all written and the track's mute button (activator) is off. Muted in only some: no clip in those sections
    (in Session, an empty slot with its stop button). Solo: when the same slots are soloed in every section it
    becomes the tracks' solo button; otherwise a slot soloed away in a section counts as muted there.
    -> ({(section index, slot id) to write}, {slot ids soloed in Live}, {slot ids muted throughout})"""
    sets = [{sid for sid, p in (sec.get("slots") or {}).items() if p and p.get("solo")} for sec in sections]
    solo = sets[0] if sets and sets[0] and all(x == sets[0] for x in sets) else set()
    off, present = {}, {}
    for si, sec in enumerate(sections):
        for sid, p in (sec.get("slots") or {}).items():
            if not p:
                continue
            o = bool(p.get("mute")) or (not solo and bool(sets[si]) and sid not in sets[si])
            off[si, sid] = o
            present.setdefault(sid, []).append(o)
    off_all = {sid for sid, v in present.items() if all(v)}
    keep = {(si, sid) for (si, sid), o in off.items() if not o or sid in off_all}
    return keep, solo, off_all


def track_tag(nums, sid, lane=0):
    """A Live track's number from the mixer's (nums: {slot id: n}): "3", a slot's second track "3b"; None when the
    slot has none."""
    try:
        n = int((nums or {}).get(sid))
    except (TypeError, ValueError):
        return None
    if n < 1:
        return None
    return f"{n}{chr(97 + lane) if 0 < lane < 26 else ''}"


def export(name, bpm, key, sections, bars=8, reveal=True, layout="session", areas="baked", effects="live", reverb=None, to=None, extras=None, glue=True, master=True, racks="midi",
           hold=None, trans=None, breath=None, nums=None, groove=None, names=None, slicers="audio"):
    """The mashup as a Live set: a track per slot; every part a looping clip of exactly its bars at the tempo.
    Parts and the set go to <Ableton samples>/Mashups/<name>/.

    Mute and solo carry over as _export_mutes says.
    effects: what becomes of the mixer's EQ, delay and reverb. "live" (also True) writes them as Live's devices on
    each track (als.write_mashup), set as the track has them in the first section it plays in: an approximation that
    can be changed in Live; a Live whose device presets can't be found gives a dry set instead. "rendered" writes
    them into each part's audio as the mixer computes them (mixfx.channel), the echoes and reverb that ring past the
    loop's end wrapped into its start; each section's clip has that section's own settings; no devices. "dry" (also
    False) leaves them out. reverb: the mixer's {type, decay}. Harmonics, the ducks, the master and the blends are
    never written. The result's effects: {mode, eq, delay, reverb: how many tracks, note: why a mode fell back,
    not_carried: with "live", how many snapshots have a part whose effects differ from its track's devices (left out
    when none; the strip puts such a part on a track of its own, or says so in its note)}.
    extras: with effects "live", the rest of the mixer as devices too: some of "harmonics", "duck", "glue", "master",
    True for all, False for none; None is als.DEFAULT_EXTRAS (harmonics, glue, master: the ones a bounce of the
    calibration set showed close enough; the duck is not). harmonics: a rack on each track that has some (the part
    beside its driven or octave copy), the part's level compensation on the rack's chains; duck: a compressor on each
    bass track keyed from the drums track (a section's duck: {slot id: {on, db}} can switch it off); glue: a group
    track round the drums, tops and drum racks with a compressor, when `glue`; master: the master chain on the Main
    track, its fader at 0.9, when `master`. The result's effects["extras"] counts what was written.
    areas: "baked" renders pitch areas into the parts as the mixer plays them (the clip then plays its file as it is).
    "live" leaves them out of the audio and writes each as a step in its clip's Transposition envelope, so it can be
    changed in Live: Live's Complex Pro warping then does the shift, which sounds different from the mixer.
    A stem track's fades (fadein, fadeout: beats, clean_fades): a Utility first on its track whose Gain each clip's
    envelope moves from 0 up and back down every pass of the loop (als.fade_events), which you can change in Live; with
    effects "rendered", or a Live without Utility, rendered into the part before its effects. The result's fades: {clips,
    form: "envelope" or "rendered"}.

    layout: "session" puts each section (a snapshot, or just the mixer as it is) in a scene of its own, its parts in
    their tracks' slots, each clip looping over its own length; a track that doesn't play in a section has an empty
    slot there with its stop button, so launching the scene silences it, as recalling the snapshot does.
    "arrangement" lays the sections end to end in the Arrangement, `bars` each, with a locator each. "both" does both.
    "strip" lays out the play strip's run as its auto plays it once through (mix/strip.py; docs/plans/blend.md): each
    snapshot held `hold` bars (auto's hold, saved with the mix), then each transition over its own bars with every
    layer's style and window from `trans` (the mix's), ending on the last snapshot after its hold. A part's clip spans
    where it sounds, its loop in phase with bar 1 as the strip's clock is; a slot gets a second track where its
    outgoing and incoming parts overlap, or where its devices must be set another way. Each track has a "Blend"
    Utility first (before its effects, as the strip's blend comes before them, so a reverb or delay rings on after its
    part has gone) whose Gain automation is the blend (crossfade, filter handoff's edges, a cut's ramp) and a layer's
    level gliding where its audio stays; a track with a filter handoff also has a "Blend filter" EQ Eight (two 12 dB
    cuts each way, the strip's 24 dB) whose cutoffs are automated. Locators at each snapshot and each transition, the
    loop brace over the run. And each snapshot a scene, as "both" has them: a part's Session clip on the track it
    plays on in the run (a second track's too), at its snapshot's level, looping from its start; the Blend and breath
    automation is the Arrangement's (what Live does with it while a scene plays: see docs/guide.md). Mute and solo: a muted part does not play there (as in the strip); solo is not
    used. The result's strip: {hold, bars, transitions, tracks (the second tracks), note}.

    to: where to write the set instead (a path ending in .als): the set goes there under that name, its parts in
    "<name> Parts" beside it.

    racks: what a drum rack slot becomes. "midi" (the default): a MIDI track with a Drum Rack, a pad per rack pad (and
    per take, on the notes after it) playing its sample (copied into the parts) as the page plays it, as far as Live's
    Drum Sampler can (_rack_pads_midi), and a MIDI clip per scene or section with every hit of the pattern
    (rack_notes); the make-up an audio track puts in its clips' gain goes into a Utility after the Drum Rack. A pad
    muted wherever it plays is a muted pad with its notes; muted in only some sections, its notes are left out there.
    "groove": as "midi", but the notes on the grid (rack_notes straight; a flam's grace hit stays a note) and the
    swing and humanize's timing in a groove in the set's Groove Pool (rack_groove), one per distinct setting, that
    every clip of the rack points at: changeable in Live by the groove's Timing (100%: as the mixer) and Random. A
    rack with neither gets no groove. A rack swung more than a groove can carry (als.groove_fits: Live reads a 16th
    pushed past half a 16th as the next one) has its timing in the notes, as "midi", in that section; the result's
    racks["baked"] names those racks and racks["note"] says why. "audio": the pattern rendered as a looping audio clip
    (rack_loop), the safe choice. With effects "rendered", or a Live without what the MIDI form needs, racks are audio
    and the result's racks["note"] says why; a Live without a groove to build on writes "groove" as "midi".

    breath: the mix's breath (Spatial FX on the page: mix/breath.py, docs/plans/spatial-fx.md), with effects "live":
    each track with a knob set gets its devices ("Spatial FX EQ", "Submerge", a "Spatial FX" Utility) at its knobs; in the strip, arrangement and both
    layouts, while the mix breathes, automated over the run, and a slot with a shadow a "Shadow" track beside it (its
    stretched wash as clips where its parts play, the shadow's gain times the part's blend on a Utility's gain).
    Scenes have no timeline: the session layout has the knobs held, and none of it while the mix breathes (as it
    sounds nowhere held). The result's breath: {tracks, shadows, note}.

    sections: [{label, name, order: [slot ids], roles: {id: stem}, slots: {id: part with its mix settings}}]: label, the
    snapshot's letter (what the breath's clear points name); name, its own name if it has one, which the scenes and
    locators then carry instead of the letter (strip.section_name)

    names: {slot id: the name Colin gave the track}: a Live track takes it in place of its role's word.
    nums: {slot id: n}, the mixer's track numbers (kept for the life of the mix): each Live track's name starts with its
    slot's, "3 Vocals · ...", a slot's second track "3b", its Shadow track "3 Shadow · ..." (track_tag)

    groove: the mixer's groove, "" (auto), "straight" or a slot id (mix/groove.py: target), resolved in each section
    from what plays there (a skipper's loops as its id~i): every stem part and skipper loop rendered to it, a rack's
    hits on it (in its notes; with racks "groove", in its Live groove's reference bar with its swing, and a rack whose
    swing and groove together go past what a groove can carry has its timing in the notes, as a swing past it does).
    A splice keeps its own timing; the breath's shadow is the plain part's. None: no groove, as before. The result's
    groove: each section's {label, from}."""
    from ..als import write_mashup
    if areas not in ("baked", "live"):
        raise ValueError(f"unknown areas {areas!r}: baked or live")
    if racks not in ("midi", "groove", "audio"):
        raise ValueError(f"unknown racks {racks!r}: midi, groove or audio")
    live = areas == "live"
    mode = {True: "live", False: "dry", None: "dry"}[effects] if isinstance(effects, (bool, type(None))) else effects
    if mode not in ("rendered", "live", "dry"):
        raise ValueError(f"unknown effects {effects!r}: rendered, live or dry")
    ordered = [(sec, sid, p) for sec in sections for sid, p in (sec.get("slots") or {}).items()
               if p and p.get("fxOrder") is not None]
    if mode == "rendered" and ordered:
        from . import breath as BRm
        br_cfg = BRm.config(breath)
        roles = dict(BRm.run_tracks(sections))
        for sec, sid, p in ordered:
            role = roles.get(sid, p.get("stem", sid))
            if BRm.moving(BRm.track(br_cfg, sid, role)):
                raise ValueError(f"Ordered rendered export cannot render active Spatial FX on {sid}. Use effects as Live devices, or reset that track's Spatial FX.")
            d = (sec.get("duck") or {}).get(sid) or {}
            # A configured duck is silent without an audible key source in this snapshot.
            slots = sec.get("slots") or {}
            solo = any(q and q.get("solo") for q in slots.values())
            keys = {roles.get(i, q.get("stem", i)) for i, q in slots.items()
                    if q and not q.get("mute") and (not solo or q.get("solo"))}
            vocal = "vocals" in keys
            drum = bool(keys & {"drums", "tops"})
            depth = float(d.get("db", 3))
            active = ((role == "bass" and "drums" in keys and depth > 0)
                      or (role in ("tops", "other") and vocal and depth > 0)
                      or (role == "other" and drum and float(d.get("ddb", 3)) > 0))
            if d.get("on") is not False and active:
                raise ValueError(f"Ordered rendered export cannot render active Duck on {sid}. Switch Duck off on that track, or choose dry export. Live devices retain the documented Duck limitations.")
    fx_note = None
    if mode == "live":
        from .. import als as _als
        try:
            _als.devices_ok()
        except (FileNotFoundError, KeyError, OSError) as e:
            mode, fx_note = "dry", f"none: {e}"
    effects = mode == "live"
    ALL = ("harmonics", "duck", "glue", "master")
    if extras is None and effects:
        extras = _als.DEFAULT_EXTRAS
    extras = set(ALL if extras is True else () if not extras else [extras] if isinstance(extras, str) else extras) if effects else set()
    if extras - set(ALL):
        raise ValueError(f"unknown extras {sorted(extras - set(ALL))}: {', '.join(ALL)}")
    if extras:
        try:
            if "harmonics" in extras:
                _als._rack_template(); _als.device("Saturator"); _als.device("Roar")
            if "duck" in extras:
                _als.device("Multiband Dynamics")
            if "glue" in extras:
                _als._group_template()
            if extras & {"glue", "master"}:
                _als.device("Compressor")
        except (FileNotFoundError, KeyError, OSError) as e:
            extras, fx_note = set(), f"extras left out: {e}"
    has_rack = any(((sec.get("roles") or {}).get(sid) or (p or {}).get("stem")) == "rack"
                   for sec in sections for sid, p in (sec.get("slots") or {}).items() if p)
    rk_note = None
    if has_rack and racks != "audio" and mode == "rendered":
        racks, rk_note = "audio", "as audio: the effects are rendered into it"
    elif has_rack and racks != "audio":
        from .. import als as _als_rk
        try:
            _als_rk.drums_ok()
        except (FileNotFoundError, KeyError, OSError) as e:
            racks, rk_note = "audio", f"as audio: {e}"
        if racks == "groove":
            try:
                _als_rk.groove_template()
            except (FileNotFoundError, KeyError, OSError) as e:
                racks, rk_note = "midi", f"timing in the notes: {e}"
    rack_reg = {}
    skc_reg, skc_out, sk_note = {}, dict(pads=0, notes=0), None
    has_skip = any(((sec.get("roles") or {}).get(sid) or (p or {}).get("stem")) == "skip"
                   for sec in sections for sid, p in (sec.get("slots") or {}).items() if p)
    if slicers == "chops" and has_skip:   # (slicers="chops": a Step Slicer as a Drum Rack of Simplers with its sequence as MIDI: mix/slicer_live.py)
        from .. import als as _als_sk
        try:
            if mode == "rendered":
                raise ValueError("the effects are rendered into it")
            _als_sk._drum_parts(); _als_sk._midi_clip_template(); _als_sk.utility(1.0)   # (not drums_ok: no Drum Sampler is needed)
            from .. import ableton as _ab_sk
            _ab_sk._simpler_templates()
        except (FileNotFoundError, KeyError, OSError, ValueError) as e:
            slicers, sk_note = "audio", f"as audio: {e}"
    rk_baked = {}   # (racks="groove": the racks swung too far for a groove, their timing in the notes: {name: swing %})
    from ..als import groove_fits as als_groove_fits
    roles_of = {}
    rev_kind = (reverb or {}).get("type") if (reverb or {}).get("type") in REVERBS else "plate"
    rev_decay = (reverb or {}).get("decay")
    used = dict(eq=set(), delay=set(), reverb=set())
    irs = {}
    rendered_harmonics = set()

    n_align = align_skipped = 0

    def aligned(f, al):
        """The part's file with its phase alignment (align.apply) rendered in: its own file beside it."""
        import soundfile as sf
        ms, pol = round(float(al.get("ms") or 0), 1), -1 if al.get("pol") == -1 else 1
        g = f.with_name(f"{f.stem} al{ms:+g}{'-' if pol < 0 else ''}.wav")
        if not g.exists():
            y, sr = sf.read(str(f), dtype="float32", always_2d=True)
            sf.write(str(g), align_apply(y.T, sr, dict(ms=ms, pol=pol)).T, sr, subtype="FLOAT")
        return g

    def baked(f, p, sid):
        """The part's file with this slot's effects rendered in (f itself when it has none in use)."""
        import soundfile as sf
        from .. import mixfx
        fx = _export_fx(p)
        if fx.get("eq_on") is False:
            fx.pop("eq", None)
            fx.pop("eq8", None)
        on = mixfx.in_use(fx)
        if p.get("fxOrder") is not None and float(p.get("harm") or 0) > 0:
            rendered_harmonics.add(sid)
            fx["harm"] = dict(amount=max(0.0, min(1.0, float(p["harm"]))), kind="oct" if p.get("hk") == "oct" else "drive", up=bool(p.get("hup")))
        if not any(on.values()) and not fx.get("harm"):
            return f
        for k_, v in on.items():
            if v:
                used[k_].add(sid)
        # (keyed by the part's own audio too: a pattern, sample or area changed under the same effects is a new file)
        sig = json.dumps([fx, rev_kind, rev_decay, float(bpm), _digest(f)], sort_keys=True)
        g = f.with_name(f"{f.stem} fx{hashlib.sha1(sig.encode()).hexdigest()[:8]}.wav")
        if not g.exists():
            y, sr = sf.read(str(f), dtype="float32", always_2d=True)
            ir = None
            if on["reverb"]:   # (the mixer's response, or the track's own room, decay and pre-delay: rvb_res)
                t_, d_, pre_, _hc = rvb_res(fx.get("rvb"), rev_kind, rev_decay)
                if (t_, d_, pre_, sr) not in irs:
                    irs[t_, d_, pre_, sr] = reverb_ir(t_, d_, sr, extra=pre_)
                ir = irs[t_, d_, pre_, sr]
            sf.write(str(g), mixfx.channel(y.T, sr, bpm, fx, ir).T, sr, subtype="FLOAT")
        return g
    def fx_sig(p_):
        """How a part's devices are set (None with no devices): parts that differ can't share a track's devices."""
        if not effects:
            return None
        fx_ = _export_fx(p_)
        if fx_.get("eq_on") is False:   # (an EQ switched off sounds as none)
            fx_.pop("eq", None); fx_.pop("eq8", None); fx_.pop("eq_on")
        return json.dumps([fx_, max(0.0, min(1.0, float(p_.get("harm") or 0))) if "harmonics" in extras else 0,
                           p_.get("hk") == "oct"], sort_keys=True)
    if layout not in ("session", "arrangement", "both", "strip"):
        raise ValueError(f"unknown layout {layout!r}: session, arrangement, both or strip")
    plan = lanes = None
    if layout == "strip":
        from .. import als as _als_s
        from .strip import strip_plan, strip_lanes
        try:
            _als_s.device("Utility"); _als_s.device("EQ Eight")
        except (FileNotFoundError, KeyError, OSError) as e:
            raise ValueError(f"the strip's blends need Live's Utility and EQ Eight: {e}")
        plan = strip_plan(sections, trans, hold, bpm)

        def lane_sig(key):   # (a track's devices are set once: parts whose effects differ go on tracks of their own)
            si_, sid_ = key
            return fx_sig((sections[si_].get("slots") or {})[sid_])
        lanes = strip_lanes(plan["spans"], lane_sig)
    from ..export import _safe
    lib = library()
    if to:  # a place and name you chose: the set there, its parts in "<name> Parts" beside it
        to = Path(to).expanduser()
        dest, set_name = to.parent, _safe(to.stem)
        parts = dest / f"{set_name} Parts"
    else:
        dest, set_name = C.MASHUPS_DIR / _safe(name), _safe(name)
        parts = dest / "Parts"
    parts.mkdir(parents=True, exist_ok=True)
    bars = max(1, int(bars))
    from . import breath as BRm
    br_cfg, br_auto, br_note, br_ir = BRm.config(breath), {}, None, None
    br_set = any(BRm.moving(BRm.track(br_cfg, sid, role)) for sid, role in BRm.run_tracks(sections))
    if br_set:
        if layout == "session" and br_cfg["on"]:
            br_note = "left out: scenes have no timeline for spatial modulation (export the arrangement or as the strip plays)"
        elif mode != "live":
            br_note = f"left out: effects {mode}"
        else:
            try:
                from .. import als as _als_b
                _als_b.device("Utility"); _als_b.device("EQ Eight"); _als_b.device("Hybrid Reverb")
            except (FileNotFoundError, KeyError, OSError) as e:
                br_note = f"left out: {e}"
            else:
                labels = [section_label(sec, k) for k, sec in enumerate(sections)]
                if plan:
                    br_auto = BRm.automation(br_cfg, sections, plan["starts"], plan["end"], plan["hold"] * 4, bpm, labels)
                else:
                    br_auto = BRm.automation(br_cfg, sections, [k * bars * 4 for k in range(len(sections))],
                                             len(sections) * bars * 4, bars * 4, bpm, labels, breathe=layout != "session")
                if layout == "session":   # (a shadow track's clips and gain follow the run: none in scenes)
                    for a in br_auto.values():
                        a["fx"] = [f for f in a["fx"] if f != "shadow"]
                if any(v > 1e-9 for a in br_auto.values() for _, v in a["sub_wet"]):
                    import soundfile as sf
                    br_ir = parts / "Submerge hall.wav"
                    sf.write(str(br_ir), BRm.hall_ir(C.SR).T, C.SR, subtype="FLOAT")
    tracks, order = {}, []
    grooves = []
    locators, n_clips, n_areas, n_fades, n_tune_baked = [], 0, 0, 0, 0
    fx_of, fx_lost = {}, set()   # (a track's devices as its first part sets them; the snapshots whose own settings differ)
    from ..als import fade_events

    def fader_ok():
        """Whether the installed Live has the Utility a track's fades are drawn on (else they are rendered in)."""
        if "ok" not in fade_note:
            try:
                from .. import als as _als_f
                _als_f.device("Utility")
                fade_note["ok"] = True
            except (FileNotFoundError, KeyError, OSError) as e:
                fade_note.update(ok=False, note=f"rendered: {e}")
        return fade_note["ok"]
    fade_note = {}
    if plan:   # (the strip: a part plays where the strip plays it, muted ones nowhere; no mute or solo buttons)
        keep, solo, off_all = set(plan["spans"]), set(), set()
    else:
        keep, solo, off_all = _export_mutes(sections)
    for si, sec in enumerate(sections):
        start = plan["starts"][si] if plan else si * bars * 4
        locators.append((start, section_name(sec, si)))
        if plan and si < len(plan["trans"]):
            locators.append((plan["trans"][si]["start"], plan["trans"][si]["label"]))
        slots = sec.get("slots") or {}
        state = dict(bpm=bpm, key=key, slots={i: p for i, p in slots.items() if p and p.get("track") is not None})
        inf = info(state)["slots"]
        gv = None   # (the section's groove: its parts as the page's state has them, a skipper's loops as id~i)
        if groove is not None:
            gs = {}
            for sid_ in sec.get("order") or list(slots):
                p_ = slots.get(sid_) or {}
                role_ = (sec.get("roles") or {}).get(sid_) or p_.get("stem") or sid_
                if role_ == "skip":
                    frm = str(p_.get("from") or "drums")
                    gs.update({f"{sid_}~{i}": dict(q, stem="drums" if frm == "low" else frm)
                               for i, q in enumerate(p_.get("loops") or ()) if q and q.get("track") is not None})
                elif p_.get("track") is not None:
                    gs[sid_] = dict(p_, stem=role_)
            tg = target(dict(groove=groove, slots=gs), lib)
            gv = tg["prof"]
            grooves.append(dict(label=tg["label"], **{"from": tg["from"]}))
        for sid in sec.get("order") or list(slots):
            p = slots.get(sid)
            if not p or (si, sid) not in keep:
                continue
            tk = sid if not plan or not lanes[si, sid] else f"{sid}~{lanes[si, sid] + 1}"   # (the track it goes on)
            role = (sec.get("roles") or {}).get(sid) or p.get("stem") or sid
            clip_fades, clip_tenv = None, 100
            ar_baked = False
            if role in ("oneshot", "vox", "pad"):
                if not p.get("sample") or not p.get("steps"):
                    continue
                f = parts / (_safe(f"{'Pad' if role == 'pad' else 'One-shot'} - {p.get('artist', '')} - {p.get('title', '')}")[:70] + f" {sid[-4:]}{si}.wav")
                beats = oneshot_loop(p, bpm, key, f, areas=not live)
                if mode == "rendered":
                    g = baked(f, p, sid)
                    if g != f:
                        f.unlink(missing_ok=True)  # (the pattern without its effects: not used by this set)
                        f = g
                pn, every = int(p.get("n") or 1), int(p.get("every") or 1)
                ar = [(a_ + 16 * pn * e, b_ + 16 * pn * e, sm) for e in range(every) for a_, b_, sm in clean_pr(p.get("pr"), 16 * pn)]
                label = f"{p.get('artist', '')} — {p.get('title', '')} (one-shot)"
            elif role == "rack" and racks != "audio":  # a drum rack: a Drum Rack of its pads, its pattern as notes
                if not any(x.get("sample") and x.get("steps") and not x.get("mute") for x in p.get("pads") or ()):
                    continue
                reg = rack_reg.setdefault(tk, dict(pads=[], keys={}, names=set(), seen={}))
                note_of = _rack_pads_midi(p, reg, parts)
                grooved = racks == "groove" and als_groove_fits(p.get("swing"), gv)
                if racks == "groove" and not grooved:
                    rk_baked.setdefault(" — ".join(x_ for x_ in (p.get("artist"), p.get("title")) if x_) or f"drum rack {sid}",
                                       round(float(p.get("swing") or 0) * 100))
                notes, beats = rack_notes(p, bpm, lambda j, w: note_of.get((j, w)), straight=grooved, groove=gv)
                pads_ = p.get("pads") or []
                key_of = {j: next(q["variant"] for q in reg["pads"] if q["note"] == nt) for (j, w), nt in note_of.items() if w == 0}
                for j, v_ in key_of.items():
                    reg["seen"].setdefault(v_, []).append(bool(pads_[j].get("mute")))
                f, ar = None, []
                label = f"{p.get('artist', '')} — {p.get('title', '')} (drum rack)"
            elif role == "rack":  # a drum rack: its pattern as one loop (the pads summed, as they are)
                if not any(x.get("sample") and x.get("steps") and not x.get("mute") for x in p.get("pads") or ()):
                    continue
                f = parts / (_safe(f"Drum rack - {p.get('artist', '')} - {p.get('title', '')}")[:70] + f" {sid[-4:]}{si}.wav")
                beats = rack_loop(p, bpm, f, groove=gv)
                if mode == "rendered":
                    g = baked(f, p, sid)
                    if g != f:
                        f.unlink(missing_ok=True)
                        f = g
                ar = []
                label = f"{p.get('artist', '')} — {p.get('title', '')} (drum rack)"
            elif role == "skip":  # a step slicer: its cycle as one loop (always audio, whatever racks says)
                if not _skip_plays(p):
                    continue
                if slicers == "chops":   # a Drum Rack with a Simpler per chop, its sequence as notes with their chances
                    from . import slicer_live
                    reg = skc_reg.setdefault(tk, dict(pads=[], keys={}))
                    notes, beats = slicer_live.build(p, bpm, parts, reg, dest, groove=gv, key=key)
                    if not notes:
                        continue
                    f, ar = None, []
                    label = f"{p.get('artist', '')} — {p.get('title', '')} ({'vocal chopper' if p.get('from') == 'vocals' else 'step slicer, chops'})"
                else:
                    vc = p.get("from") == "vocals"   # (a Vocal Chopper: its passes as one loop, as the play strip has it)
                    f = parts / (_safe(f"{'Vocal Chopper' if vc else 'Step Slicer'} - {p.get('artist', '')} - {p.get('title', '')}")[:70] + f" {sid[-4:]}{si}.wav")
                    beats = skip_loop(p, bpm, f, groove=gv, key=key)   # (a vocals slicer's drawn Tune is in the key)
                    if mode == "rendered":
                        g = baked(f, p, sid)
                        if g != f:
                            f.unlink(missing_ok=True)
                            f = g
                    ar = []
                    label = f"{p.get('artist', '')} — {p.get('title', '')} ({'vocal chopper' if vc else 'step slicer'})"
            elif p.get("track") is not None and int(p["track"]) in lib:
                m = lib[int(p["track"])]
                k, n = float(p.get("k") or 1), int(p.get("n") or 4)
                semis = (inf.get(sid) or {}).get("semis", 0) + float(p.get("ct") or 0) / 100
                legacy = bool(p.get("legacyLoop"))
                cond = int(p.get("cond") or 0) if role == "bass" or role in CLEANABLE else 0
                tune = dict(p["tune"], key=key) if role in TUNABLE and isinstance(p.get("tune"), dict) and key else None
                # (Tune corrects the audio with the areas' shifts in it, so a tuned clip's areas are rendered in even when
                # editable: Live shifting them afterwards would take the notes off the key)
                cut = clean_cut(p.get("cut"), len(m["bars"]) - 1)
                beats = (cut_bars(cut) / k if cut else n) * 4
                ar = clean_pr(p.get("pr"), int(round(beats * 4)), whole=True) if role not in DRUM_ROLES else []
                ar_baked = bool(live and ar and clean_tune(tune))
                # the track's fades: rendered into the part with the effects, else a Utility's envelope (editable)
                fades = clean_fades((p.get("fadein"), p.get("fadeout")), beats)
                bake = any(fades) and (mode == "rendered" or not fader_ok())
                # Transients: Live's own Transient Envelope on the clip (Beats), else rendered in: effects rendered, or
                # a clip in Complex Pro for its editable areas
                tenv = clean_tenv(p.get("tenv"))
                tenv_in = tenv < 100 and (mode == "rendered" or bool(live and ar))
                # backwards: rendered so (Live has no reverse to switch), the fades after it as ever; the areas are
                # rendered before the mirror, or, editable, their steps mirrored to where they sound
                back = bool(p.get("back"))
                src = bounce_render(p["bounce"], bpm, key, float(p.get("ct") or 0) / 100) if p.get("bounce") else \
                    render(p["track"], role, p["bar0"], n, bpm, semis, k, legacy=legacy, cond=cond, cut=cut,
                             xf=p.get("xf") or 0, pr=ar if ar_baked else None if live else ar, fade=fades if bake else None, back=back,
                             groove=gv, tune=tune, tenv=tenv if tenv_in else 100)
                if back and live:
                    L_ = int(round(beats * 4))
                    ar = sorted((L_ - b_, L_ - a_, sm) for a_, b_, sm in ar)
                b0 = half_bar(p["bar0"])
                variant = (" legacy" if legacy else "") + (f" {'even' if role == 'bass' else 'clean'}{cond}" if cond else "") + \
                    (" tuned" if clean_tune(tune) else "")
                # (the render's own name, which holds all it plays: tempo, length, tops, areas...; a re-export
                # under the same name after any change is a new file, never the last export's)
                f = parts / (_safe(f"{role.capitalize()} - {m['artist']} - {m['title']}")[:64]
                                      + f" b{b0 + 1:g}-{b0 + src_bars(n, k):g} {semis:+g}st{variant} {src.stem}.wav")
                _copy_fresh(src, f)
                al = p.get("align") if role == "bass" and isinstance(p.get("align"), dict) else None
                if al and (al.get("ms") or al.get("pol") == -1):
                    if mode == "rendered":   # (the loop moved and flipped in the file; the Live-devices form keeps the render as it is)
                        f = aligned(f, al)
                        n_align += 1
                    else:
                        align_skipped += 1
                if mode == "rendered":
                    f = baked(f, p, sid)
                label = f"{m['artist']} — {m['title']} · " + (f"{len(cut)} pieces" if cut else f"bars {b0 + 1:g}–{b0 + src_bars(n, k):g}")
                if any(fades):
                    n_fades += 1
                    if not bake:
                        clip_fades = fade_events(*fades, beats)
                if tenv < 100 and not tenv_in:
                    clip_tenv = tenv
            else:
                continue
            db = float(p.get("db") or 0)
            if tk not in tracks:
                order.append(tk)
                tracks[tk] = dict(label=(names or {}).get(sid) or {"oneshot": "One-shot", "vox": "Vocal shot", "rack": "Drum rack", "skip": "Step Slicer"}.get(role, role.capitalize()), category=ROLE_CAT.get(role),
                                   volume=10 ** (db / 20), db=db, drums=role in DRUM_ROLES, clips=[], names=set(),
                                   mute=sid in off_all, solo=sid in solo, lane=lanes[si, sid] if plan else 0,
                                   tag=track_tag(nums, sid, lanes[si, sid] if plan else 0), **(_export_fx(p) if effects else {}))
                roles_of[tk] = role
                amount = max(0.0, min(1.0, float(p.get("harm") or 0)))
                if "harmonics" in extras and amount > 0:
                    import soundfile as sf
                    from .. import mixfx
                    kind = "oct" if p.get("hk") == "oct" else "drive"
                    if f is None:  # (a MIDI drum rack: the pattern as audio only to measure it, as the mixer does)
                        import tempfile
                        with tempfile.TemporaryDirectory() as td:
                            (skip_loop(p, bpm, Path(td) / "rack.wav", groove=gv, key=key) if role == "skip"
                             else rack_loop(p, bpm, Path(td) / "rack.wav", groove=gv))
                            y, ysr = sf.read(str(Path(td) / "rack.wav"), dtype="float64", always_2d=True)
                    else:
                        y, ysr = sf.read(str(f), dtype="float64", always_2d=True)
                    comp = 1.0 if p.get("hup") else mixfx.harm_comp(y.T, mixfx.harm_path(y.T, ysr, kind), amount)
                    tracks[tk]["harm"] = dict(kind=kind, amount=amount, gain=float(comp))
                d = (sec.get("duck") or {}).get(sid) or {}
                if "duck" in extras and role == "bass" and d.get("on") is not False:
                    tracks[tk]["duck_db"] = max(0.0, min(12.0, float(d["db"]))) if d.get("db") is not None else 3.0
            tr = tracks[tk]
            if not plan and fx_of.setdefault(tk, fx_sig(p)) != fx_sig(p):   # (the strip: on a track of its own, or st_out's note)
                fx_lost.add(si)
            tr["names"].add(label.split(" · ")[0])
            # (a device's Dry/Wet turns the dry down: the delay's to 1 / (1 + amount), the reverb's as als.reverb_wet says
            # (both curves measured in Live); one after the other, the two make-ups multiply)
            from ..als import series_makeup
            makeup = 1.0 if tr.get("fxOrder") is not None else series_makeup(tr.get("delay"), dict(wet=REVERB_WET * tr["send"], level=_live_reverb(*rvb_res(tr.get("rvb"), rev_kind, rev_decay))[1]) if tr.get("send") else None)
            if tr.get("harm"):  # a shaper must get the part at its own level: the make-up goes after it, on the rack's chains
                if "made_up" not in tr["harm"]:
                    tr["harm"]["gain"] *= makeup
                    tr["harm"]["made_up"] = True
                makeup = 1
            tr["clips"].append(dict(file=f, start=start, end=start + bars * 4, beats=beats, gain=makeup * 10 ** ((db - tr["db"]) / 20),
                                    label=label, scene=si, pitch=[(a_ / 4, b_ / 4, sm) for a_, b_, sm in ar] if live and not ar_baked else []))
            if plan:   # (where the strip plays it, its loop in phase with the run's bar 1, as the strip's clock runs)
                sp = plan["spans"][si, sid]
                tr["clips"][-1].update(start=sp["start"], end=sp["end"], offset=sp["start"] % beats, span=sp)
            if "shadow" in (br_auto.get(sid) or {}).get("fx", ()) and p.get("track") is not None and f is not None \
                    and role not in ("oneshot", "vox", "pad", "rack", "skip") and int(p["track"]) in lib:
                import soundfile as sf
                sh = BRm.shadow_render(p["track"], role, p["bar0"], n, bpm, semis, k, legacy=legacy, cond=cond, cut=cut,
                                       xf=p.get("xf") or 0, pr=ar or None, tune=tune)
                g_ = parts / (_safe(f"Shadow - {m['artist']} - {m['title']}")[:64] + f" {sh.stem[-24:]}.wav")
                _copy_fresh(sh, g_)
                c_ = tr["clips"][-1]
                sb = sf.info(str(g_)).duration * float(bpm) / 60
                tr.setdefault("shadows", []).append(dict(file=g_, start=c_["start"], end=c_["end"], beats=sb, gain=1.0,
                                                         label="shadow", scene=si, offset=c_["start"] % sb, fade=False,
                                                         edge_fades=False, pitch=[]))
            if clip_tenv < 100:
                tr["clips"][-1]["tenv"] = clip_tenv
            if clip_fades:
                tr["clips"][-1]["fades"] = clip_fades
                tr["fades"] = True
            if f is not None:
                # Live's own fades at an audio clip's edges off, its Fade too: every part is a loop the mixer plays as
                # it is. Calibration 4: the default fade-in cut a clip's first transient to -34.8 dB (Fade already off);
                # with the edge fades off it was kept (0 dB). No click can come of it: a stem part is rendered with 2 ms
                # in and out (render), and the one-shot, pad and rack loops wrap their tails round to the start.
                tr["clips"][-1].update(fade=False, edge_fades=False)
            if f is None and role == "skip":   # (a slicer's chops: its notes as built, with their chances)
                tr["clips"][-1]["notes"] = notes
                skc_out["notes"] += len(notes)
            elif f is None and racks == "groove" and als_groove_fits(p.get("swing"), gv):  # (its swing and humanize: a groove in the set's pool)
                tr["clips"][-1]["groove"] = rack_groove(p, bpm, gv)
            if f is None and role != "skip":  # (its notes, each with its pad's kind of pad and whether that pad is muted here: settled below)
                tr["clips"][-1]["raw"] = [(t_, pt_, d_, v_, key_of.get(j_), bool(pads_[j_].get("mute"))) for t_, pt_, d_, v_, j_ in notes]
            if ar_baked:
                n_tune_baked += 1
            else:
                n_areas += len(ar)
            n_clips += 1
    if not n_clips:
        raise ValueError("nothing to export: the mashup has no parts playing")
    rk_out = dict(pads=0, notes=0)
    for sid, reg in rack_reg.items():  # the Drum Racks, now that every section's pads are known
        tr = tracks[sid]
        off = {v for v, seen in reg["seen"].items() if all(seen)}   # muted wherever it plays: a muted pad with its notes
        for c in tr["clips"]:
            c["notes"] = [(t_, pt_, d_, v_) for t_, pt_, d_, v_, var, m in c.pop("raw") if not m or var in off]
            rk_out["notes"] += len(c["notes"])
        gains = [c["gain"] for c in tr["clips"]]
        same = all(abs(g - gains[0]) < 1e-6 for g in gains)
        for c in tr["clips"]:   # (the make-up and a snapshot's own level: a MIDI clip has no gain, a Utility does)
            c["level"] = None if same else c["gain"]
        tr["rack"] = dict(pads=[dict({k_: v_ for k_, v_ in q.items() if k_ != "variant"}, mute=q["variant"] in off) for q in reg["pads"]],
                          gain=None if same and abs(gains[0] - 1) < 1e-6 else gains[0])
        rk_out["pads"] += len(reg["pads"])
    for sid, reg in skc_reg.items():  # the slicers' Drum Racks of Simplers
        if sid in tracks and tracks[sid]["clips"]:
            tr = tracks[sid]
            gains = [c["gain"] for c in tr["clips"]]
            same = all(abs(g - gains[0]) < 1e-6 for g in gains)
            for c in tr["clips"]:   # (the make-up and a snapshot's own level: a MIDI clip has no gain, a Utility does)
                c["level"] = None if same else c["gain"]
            tr["rack"] = dict(pads=reg["pads"], gain=None if same and abs(gains[0] - 1) < 1e-6 else gains[0])
            skc_out["pads"] += len(reg["pads"])
    st_out = None
    if plan:   # a slot's second track right after its first; every track's blend as automation (mix/strip.py)
        from .strip import strip_envelopes
        base = {tk: tk.split("~")[0] for tk in order}
        first = {}
        for tk in order:
            first.setdefault(base[tk], len(first))
        order.sort(key=lambda tk: (first[base[tk]], tracks[tk]["lane"]))
        for tk in order:
            tracks[tk]["blend"] = strip_envelopes([c.pop("span") for c in sorted(tracks[tk]["clips"], key=lambda c: c["start"])])
        approx = sorted({r["stem"] for t_ in plan["trans"] for r in t_["rows"].values() if r["kind"] == "same" and effects
                         and json.dumps(_export_fx(r["a"]), sort_keys=True) != json.dumps(_export_fx(r["b"]), sort_keys=True)})
        st_out = dict(hold=plan["hold"], bars=plan["end"] / 4, transitions=len(plan["trans"]),
                      tracks=sum(1 for tk in order if tracks[tk]["lane"]))
        notes_ = []
        if approx:
            notes_.append(f"EQ, delay and reverb that glide on a layer that stays ({', '.join(approx)}) keep their first "
                          "setting; its level glides")
        if mode == "rendered":
            notes_.append("effects rendered into the parts: their tails end with each clip")
        if notes_:
            st_out["note"] = "; ".join(notes_)
    br_out = None
    if br_auto:   # every breathing track's devices and automation; a shadow track after a track with shadows
        br_out = dict(tracks=0, shadows=0)
        for tk in list(order):
            a = br_auto.get(tk.split("~")[0])
            if not a:
                continue
            tracks[tk]["breath"] = dict(a, ir=br_ir)
            br_out["tracks"] += 1
            sh = tracks[tk].pop("shadows", None)
            if not sh:
                continue
            ev = a["shadow"]
            if tracks[tk].get("blend"):
                ev = _ev_product(ev, tracks[tk]["blend"]["gain"])
            sk = f"{tk}~sh"
            tracks[sk] = dict(label=f"Shadow · {tracks[tk]['label']}"[:80], category=tracks[tk].get("category"), volume=tracks[tk]["volume"],
                              db=tracks[tk]["db"], drums=False, clips=sh, names=set(), mute=tracks[tk].get("mute"), solo=False,
                              lane=0, breath=dict(a, ir=br_ir), shadow_gain=ev, tag=tracks[tk].get("tag"))
            order.insert(order.index(tk) + 1, sk)
            br_out["shadows"] += 1
    elif br_note is None and br_cfg["on"]:
        br_note = "no track has a Spatial FX knob set"
    for tk in order:
        tracks[tk].pop("shadows", None)
    out_tracks = []
    for sid in order:
        tr = tracks[sid]
        tag = tr.pop("tag", None)
        if len(tr["names"]) == 1:  # one song throughout: name the track after it
            tr["label"] = f"{tr['label']} · {next(iter(tr['names']))}"[:80]
        if tag:   # (its number from the mixer, a second track's with its letter)
            tr["label"] = f"{tag} {tr['label']}"[:80]
        elif tr.get("lane"):   # (a slot's second track: where its parts overlap or its devices differ)
            tr["label"] = f"{tr['label'][:75]} ({tr['lane'] + 1})"
        out_tracks.append(tr)
    scenes = [section_name(sec, si) for si, sec in enumerate(sections)] if layout != "arrangement" else None
    if effects and any(t.get("send") for t in out_tracks):
        import soundfile as sf
        mixer = rvb_res(None, rev_kind, rev_decay)
        files = {}
        for t in out_tracks:  # (a response per setting, shared by the tracks with it: each reverb's level is its device's Dry/Wet, als.reverb_wet)
            if not t.get("send"):
                continue
            key = rvb_res(t.get("rvb"), rev_kind, rev_decay)
            if key not in files:
                ir, level = _live_reverb(*key)
                kind_, decay_, pre_, hc_ = key
                own = "" if key == mixer else (f" pre {pre_:g}ms" if pre_ else "") + (f" cut {hc_ / 1000:g}k" if hc_ < RVB["hc"][1] else "")
                f = parts / f"Reverb {kind_} {(ir.shape[1] - 2048) / C.SR - pre_ / 1000:.2f}s{own} filtered.wav"   # (the mixer's filters in it: Hybrid's EQ is off)
                sf.write(str(f), ir.T, C.SR, subtype="FLOAT")
                files[key] = (f, level)
            t["reverb"] = dict(ir=files[key][0], wet=REVERB_WET * t["send"], level=files[key][1])
        if any(k_ != mixer for k_ in files):
            fx_note = (fx_note + "; " if fx_note else "") + (
                "Tracks with their own reverb play their own response file in Hybrid Reverb: its room, decay and "
                "pre-delay made as the mixer makes them, its high cut filtered in. Hybrid's own Pre-Delay and EQ stay "
                "off, as calibrated; a pre-delay longer than the rooms' own few milliseconds and a high cut have not "
                "been checked against Live by a bounce")
    groups, main, written = [], None, {}
    for t_ in out_tracks:
        (t_.get("harm") or {}).pop("made_up", None)
    if "glue" in extras and glue:
        members = [sid for sid in order if roles_of.get(sid) in ("drums", "tops", "rack", "skip") and sid in tracks]
        if members:  # a group's tracks sit together, after their group track: the tops move up beside the drums
            at = order.index(members[0])
            order[:] = [s_ for s_ in order[:at] if s_ not in members] + members + [s_ for s_ in order[at:] if s_ not in members]
            groups.append(dict(label="Drums", devices=[_als.glue_device()]))
            for sid in members:
                tracks[sid]["group"] = 0
            out_tracks = [tracks[sid] for sid in order]
            written["glue"] = len(members)
    if "duck" in extras:
        drums = next((k for k, sid in enumerate(order) if roles_of.get(sid) == "drums"), None)
        for sid in order:
            if drums is not None and tracks[sid].get("duck_db"):
                tracks[sid]["devices"] = [lambda ids, db=tracks[sid]["duck_db"], src=drums: _als.duck_device((ids[src], "Drums"), db)]
                written["duck"] = written.get("duck", 0) + 1
    if "master" in extras and master:
        main = dict(devices=_als.master_chain(), volume=_als.MASTER_LEVEL)
        written["master"] = 1
    if "harmonics" in extras:
        written["harmonics"] = sum(1 for t_ in out_tracks if t_.get("harm"))
    als = write_mashup(dest, set_name, out_tracks, float(bpm), plan["end"] if plan else len(sections) * bars * 4, locators, scenes=scenes,
                       arrangement=layout != "session", groups=groups, main=main)
    fx = dict(mode=mode, eq=sum(1 for t in out_tracks if t.get("eq") or t.get("eq8")), delay=sum(1 for t in out_tracks if t.get("delay")),
              reverb=sum(1 for t in out_tracks if t.get("send"))) if mode == "live" else dict(mode=mode, **{k_: len(v) for k_, v in used.items()})
    if rendered_harmonics:
        fx["extras"] = dict(harmonics=len(rendered_harmonics))
    if ordered and mode == "live":
        fx_note = (fx_note + "; " if fx_note else "") + "Ordered insert devices; Duck retains Live export limitations (not the mixer's cross-track envelopes)."
    if fx_note:
        fx["note"] = fx_note
    if fx_lost:   # (each track's devices are set from the first snapshot it plays in)
        fx["not_carried"] = len(fx_lost)
    n_rk = sum(1 for sid in order if roles_of.get(sid) == "rack")
    if extras:
        fx["extras"] = dict({k_: 0 for k_ in sorted(extras)}, **written)
    if reveal:
        import subprocess
        subprocess.run(["open", "-R", str(als)])
    res = dict(dest=str(dest), als=als.name, tracks=len(out_tracks), clips=n_clips, sections=len(sections), bars=bars,
               layout=layout, scenes=len(scenes or ()), areas=n_areas, areas_as=areas, tune_baked=n_tune_baked, effects=fx)
    if st_out:
        res["strip"] = st_out
    if groove is not None:
        res["groove"] = grooves
    if br_out or br_note:
        res["breath"] = dict(br_out or dict(tracks=0, shadows=0), **({"note": br_note} if br_note else {}))
    if n_align or align_skipped:   # (a bass part's phase alignment: in the audio of a rendered set; not in the Live-devices form)
        res["align"] = dict(clips=n_align, form="rendered" if n_align else "none",
                            **({"note": f"{align_skipped} bass clips not aligned: the Live-devices form plays the render as it is"}
                               if align_skipped else {}))
    if n_fades:   # (how many clips fade, and how: a Utility's envelope you can change in Live, or in the audio)
        res["fades"] = dict(clips=n_fades, form="rendered" if mode == "rendered" or fade_note.get("ok") is False else "envelope",
                            **({"note": fade_note["note"]} if fade_note.get("note") else {}))
    if n_rk:
        if racks == "groove":
            from ..als import groove_key
            rk_out["grooves"] = len({groove_key(c["groove"]) for t_ in out_tracks for c in t_["clips"] if c.get("groove")})
        if rk_baked:
            from ..als import GROOVE_SWING_MAX
            rk_out["baked"] = sorted(rk_baked)
            why = (f"timing in the notes for {', '.join(f'{k} (swing {v}%)' for k, v in sorted(rk_baked.items()))}: "
                   f"a groove carries at most {round(GROOVE_SWING_MAX * 100)}% swing")
            rk_note = f"{rk_note}; {why}" if rk_note else why
        res["racks"] = dict(form=racks, tracks=n_rk, **(rk_out if racks != "audio" else {}), **({"note": rk_note} if rk_note else {}))
    if skc_reg or sk_note:
        res["slicers"] = dict(form="chops" if skc_reg else "audio", tracks=len(skc_reg), **skc_out, **({"note": sk_note} if sk_note else {}))
    return res


def _ev_product(a, b):
    """Two automation lanes [(beat, value)] multiplied, at every breakpoint of either (each linear between its own)."""
    ta, va = [t for t, _ in a], [v for _, v in a]
    tb, vb = [t for t, _ in b], [v for _, v in b]
    times = sorted(set(ta) | set(tb))
    return [(t, float(np.interp(t, ta, va) * np.interp(t, tb, vb))) for t in times]


def export_default(name):
    """Where export() writes a mashup's set when you don't choose: <Ableton samples>/Mashups/<name>/<name>.als"""
    from ..export import _safe
    return C.MASHUPS_DIR / _safe(name) / f"{_safe(name)}.als"


def reveal_song(track):
    """Show a song's own file (in your music folder) in Finder, selected. -> its path"""
    import subprocess
    r = core.connect().execute("SELECT path FROM tracks WHERE id=?", (int(track),)).fetchone()
    f = Path(r["path"]) if r and r["path"] else None
    if f is None or not f.exists():
        raise ValueError("that song's file isn't where it was (is the drive connected?)")
    subprocess.Popen(["open", "-R", str(f)])
    return str(f)


def export_root(folder=None):
    """The folder Mashup exports go to (each in a folder of its own inside). folder: make it this one from now on
    (written to the config file; takes effect at once). -> the folder"""
    if folder:
        from .. import app
        f = Path(folder).expanduser()
        f.mkdir(parents=True, exist_ok=True)
        C.MASHUPS_DIR = app.set_path("mashups", f)
    return C.MASHUPS_DIR


def export_ask(name):
    """The Mac's save dialog for the Live set, starting at the default place and name. -> the chosen path (ending in
    .als), "" if it is the default, or None when cancelled."""
    import os
    import subprocess
    d = export_default(name)
    if os.environ.get("DIGITALCRATE_NO_DIALOG"):  # (the tests: no window to answer)
        return ""
    d.parent.mkdir(parents=True, exist_ok=True)
    try:  # the helper's own dialog: there at once
        from .. import dragpad
        out = dragpad.save_panel(d.parent, d.name)
    except Exception:  # (no Swift compiler: AppleScript's, which takes a few seconds to come up)
        q = lambda t: '"' + str(t).replace("\\", "\\\\").replace('"', '\\"') + '"'
        r = subprocess.run(["osascript", "-e", "tell current application to activate", "-e",
                            f"POSIX path of (choose file name with prompt \"Save the Live set as\" default name {q(d.name)} "
                            f"default location POSIX file {q(d.parent)})"], capture_output=True, text=True)
        out = "" if r.returncode else r.stdout.strip()
    if not out:
        try:
            d.parent.rmdir()  # (cancelled: the folder made for the dialog goes again, if nothing is in it)
        except OSError:
            pass
        return None
    f = Path(out)
    f = f if f.suffix.lower() == ".als" else f.with_name(f.name + ".als")
    return "" if f == d else str(f)
