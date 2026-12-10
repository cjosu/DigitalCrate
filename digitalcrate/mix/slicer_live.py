"""A Step Slicer as something to play in Live (export slicers="chops"): a Drum Rack with a Simpler per chop, and a MIDI
clip that plays the slicer's sequence.

The model (the page's, see loops._skip_shape): the cycle is n bars of res steps a bar; seq[s] is the layer (loop) that
plays step s, or a rest; that layer's order[s] (when it has one) is which of its own chops sits there (-1: none),
else the chop is its own step s. One pad per distinct (layer, chop[, reversed]) used, its Simpler playing that slice of
the layer's rendered loop, and one note per lit step.

The slicer's per-pass variation, in Live 12's own terms (p.cond[s] = {w, ab, fx, fw, fxn}, any of it missing):
  w         a step's chance (0..1, 1 when missing): the note's Probability (Live 12 MIDI note attribute).
  (a step's chance missing plays the first other layer that sounds at that step, as a second note at 1 - w.)
  fx, fw    a step's stutter or reverse, with the chance fw (1 when missing) that it plays in place of the plain step: two
            notes, the plain one at w x (1 - fw) and the effect's at w x fw. Live's own file format for a Play One
            probability group was not found in any file of Live 12 (its set files hold an empty NoteProbabilityGroups
            only), so the two are written as complementary Probabilities, which is not exactly Play One: they are
            independent chances (both can sound, or neither).
  ab        "A:B" ([a, b], a counted from 1): the step plays on pass a of every b, "fill" on pass k where k % F == F - 1 for
            the track's Fill every F (as the slicer plays it: slicetune.skip_step_pass), "nofill" on all the others. Live has no such condition, so the clip is written for P passes (passes) and the notes that
            do not play on a pass are left out of it.
  fxn       how many repeats a stutter has (default 4); the repeats are short notes in the step.
"""
import hashlib
import json
from pathlib import Path

import numpy as np

from .. import config as C
from . import slicetune

STUTTER_N = 4
NOTE_VEL = 100


def _cond(p, s):
    """Step s's condition as a dict ({} when it has none): the track's own (acond) under the step's own."""
    ac = slicetune.skip_cond_clean(p.get("acond"))
    if ac:
        own = _cond(dict(p, acond=None), s)
        return slicetune.skip_cond_merge(ac, slicetune.skip_cond_clean(own) if own else None) or {}
    c = p.get("cond")
    try:
        x = c.get(s, c.get(str(s))) if isinstance(c, dict) else c[s] if isinstance(c, (list, tuple)) and s < len(c) else None
    except (TypeError, IndexError):
        x = None
    return x if isinstance(x, dict) else {}


def _ab_cond(p, s):
    """Step s's A:B or fill condition alone as the resolver reads it ({"ab": [a, b] | "fill" | "nofill"}), or None. Its
    Probability and effect are written as Live's own, not drawn here."""
    return slicetune.skip_cond_clean({"ab": _cond(p, s).get("ab")})


def _track(p):
    """The track's Variations as the resolver reads them, with the fill (Fill every 0|2|4|8) and the seed only."""
    t = slicetune.skip_track(p)
    return {"fill": t["fill"], "seed": t["seed"]}


def passes(p):
    """How many passes the clip is written for: slicetune.skip_passes of the steps' A:B conditions and the track's Fill
    every (the audio render and the slicer's playback count them the same), at most 8 (1 when none). The audio render
    plays the same cycle P times round."""
    steps = max(1, int(p.get("n") or 1)) * max(1, int(p.get("res") or 16))
    effs = [{"fx": [e for e in slicetune.skip_fx_list(_cond(p, s)) if e.get("ab")]} for s in range(steps)]   # (an effect's own loops count too)
    return slicetune.skip_passes([_ab_cond(p, s) for s in range(steps)] + [slicetune.skip_cond_clean(e) for e in effs], _track(p), steps)


def _plays(p, s, t):
    """Whether step s's A:B or fill condition lets it play on pass t (0-based): slicetune.skip_step_pass, where a fill is
    pass k with k % F == F - 1 for the track's Fill every F."""
    c = _ab_cond(p, s)
    if c is None:
        return True
    tr = _track(p)
    return slicetune.skip_step_pass(c, tr["seed"], t, s, tr["fill"])["plays"]


def _chance(x, default=1.0):
    try:
        return max(0.0, min(1.0, float(default if x is None else x)))
    except (TypeError, ValueError):
        return default


def _fx_kind(x):
    x = str(x or "").lower()
    return "stutter" if x.startswith("stut") else "reverse" if x.startswith("rev") else "repeat" if x == "repeat" else None


def empty_map(y, steps, frm):
    """Which of a layer's chops are empty (silent) in its loop y (2, N): loops.skip_empty, the page's skEmpty
    (studio.js). -> [bool] * steps (True: empty)"""
    from .loops import skip_empty
    return skip_empty(y, frm, steps)


def plan(p, ok=None):
    """The slicer's clip as a plan: {steps, res, P, beats, hits: [{t (beat), len (beats), layer, chop, step, kind, prob}]},
    for the passes' P. kind: "" the chop, "rev" its reversed pad, "stut" its stutter's pad (a repeat is the chop again,
    on a pad of its own so it never doubles the plain note). A rest, a layer with no loop, a chop taken out (-1) and a
    step whose chance is 0 play nothing.
    ok(layer, step): whether that layer sounds at that step (not silent: the page's skOk). With it, a step whose chance w
    is under 1 also has a second note on the first other layer that sounds there, at 1 - w: where the chance misses,
    the slicer plays that layer (skAlt). Two independent Probabilities, not a Play One group."""
    from .loops import _skip_shape
    n, res, loops, seq, frm = _skip_shape(p)
    steps = n * res
    P = passes(p)
    seed = _track(p)["seed"]
    sb = 4.0 / res   # (a step in beats)
    hits = []

    def chop_at(i, s):
        o = loops[i].get("order")
        return o[s] if o else s

    for t in range(P):
        for s in range(steps):
            i = seq[s] if s < len(seq) else None
            if isinstance(i, bool) or not isinstance(i, (int, np.integer)) or not 0 <= i < len(loops) or loops[i].get("track") is None:
                continue
            i = int(i)
            c = chop_at(i, s)
            if c < 0:
                continue
            x = _cond(p, s)
            if not _plays(p, s, t):
                continue
            w = _chance(x.get("w"))
            if w <= 0:
                continue
            effs = [e for e in (slicetune.skip_fx_clean(e) for e in slicetune.skip_fx_list(x)) if e and slicetune.skip_ab_on(e.get("ab"), t, _track(p)["fill"])]   # (its effects this pass: each on its own passes, at its own chance)
            t0 = (t * steps + s) * sb
            plain = w
            for e in effs:
                if e["fx"] in ("reverse", "stutter"):   # (these take the plain step's place when they come)
                    plain *= 1 - _chance(e.get("fw"))
            if plain > 0:
                hits.append(dict(t=t0, len=sb * 0.98, layer=i, chop=c, step=s, kind="", prob=plain))
            for e in effs:
                fw = _chance(e.get("fw"))
                if fw <= 0:
                    continue
                if e["fx"] == "repeat":   # (the hit again on the next step, where that rests: an extra note at the effect's chance)
                    if s + 1 < steps and not (s + 1 < len(seq) and isinstance(seq[s + 1], (int, np.integer)) and not isinstance(seq[s + 1], bool) and seq[s + 1] >= 0):
                        hits.append(dict(t=(t * steps + s + 1) * sb, len=sb * 0.98, layer=i, chop=c, step=s + 1, kind="", prob=w * fw))
                elif e["fx"] == "reverse":
                    hits.append(dict(t=t0, len=sb * 0.98, layer=i, chop=c, step=s, kind="rev", prob=w * fw))
                elif e["fx"] == "stutter":
                    try:
                        k = max(2, min(16, int(e.get("fxn") or STUTTER_N)))
                    except (TypeError, ValueError):
                        k = STUTTER_N
                    for j in range(k):
                        hits.append(dict(t=t0 + j * sb / k, len=sb / k * 0.9, layer=i, chop=c, step=s, kind="stut", prob=w * fw))
            if w < 1 and ok is not None:   # (the chance misses: another layer that sounds here plays instead)
                q = next((q for q in slicetune.skip_alt_order(seed, t, s, len(loops))
                          if q != i and loops[q].get("track") is not None and chop_at(q, s) >= 0 and ok(q, s)), None)
                if q is not None:
                    hits.append(dict(t=t0, len=sb * 0.98, layer=q, chop=chop_at(q, s), step=s, kind="", prob=1 - w))
    hits = _felt(p, hits, seq, steps, sb)
    return dict(steps=steps, res=res, P=P, beats=P * n * 4.0, hits=hits)


def _felt(p, hits, seq, steps, sb):
    """The slicer's feel (Generate's accent a step: loops._skip_feel, slicetune.skip_feel_runs on its line) on its notes,
    as the mixer plays it: each note at its run's velocity (NOTE_VEL, more or less with the accent). A slicer without the
    feel keeps its notes as they were."""
    from .loops import _skip_feel
    F = _skip_feel(p, steps)
    if not F:
        return hits
    line = [j if isinstance(j, int) and not isinstance(j, bool) else -1 for j in (list(seq[:steps]) + [-1] * steps)[:steps]]
    at = {}
    for s0, L, j, vel in slicetune.skip_feel_runs(line, F):
        for s in range(s0, s0 + L):
            at[s] = vel
    return [dict(h, vel=max(1, min(127, int(round(NOTE_VEL * at[h["step"]]))))) if h["step"] in at else h for h in hits]


def _layer_audio(p, i, bpm, groove=None, key=None):
    """Layer i's loop as the audio render plays it (loops.skip_loop's loop_of: rendered at the tempo, level-matched), a
    (2, N) float32; None when it cannot be rendered. A vocals slicer with a drawn melody has the loop cut in and sung to
    pass 0 of the melody (slicetune.skip_tuned); its chops are then in step order, so the second value is True."""
    import soundfile as sf
    from . import loops as L
    n, res, loops, seq, frm = L._skip_shape(p)
    q = loops[i]
    try:
        f = L.render(q["track"], "drums" if frm == "low" else frm, q["bar0"], n, float(bpm), float(q.get("semis") or 0),
                     q.get("k") or 1, with_tops=False if frm == "drums" else None, groove=groove)
        y, _ = sf.read(str(f), dtype="float32", always_2d=True)
    except (FileNotFoundError, KeyError, OSError, TypeError, ValueError, IndexError, RuntimeError):
        return None, False
    y = np.ascontiguousarray(y.T)
    if y.shape[0] == 1:
        y = np.repeat(y, 2, 0)
    y = y[:2]
    if not y.shape[1]:
        return None, False
    y = (y * L.skip_gain(y)).astype(np.float32)
    if L.clean_tenv(p.get("tenv")) < 100:   # (Transients: the whole loop shaped before its chops, as skip_loop does)
        y = L.transients_loop(y, L.C.SR, L.clean_tenv(p.get("tenv")))
    mel = L._skip_melody(p, n * res)
    if mel:
        z = L.skip_tuned(y, q, frm, n * res, bpm, key or p.get("key"), L.skip_xin(frm), mel["pitch"], mel["pseed"],
                         mel.get("formant", "keep"), groove=groove)
        if z is not None:
            return np.ascontiguousarray(z[:2]).astype(np.float32), True
    return y, False


def simpler(path, dest, start, end, name, reverse=False):
    """A Simpler (Live's own default preset, a sample part from one of its factory presets) playing frames start..end of
    a WAV under dest, once per note (Classic mode, no loop, a 4 ms release so a short note ends cleanly), at 0 dB with
    the velocity changing nothing. reverse: Simpler's own Reverse. -> the OriginalSimpler element"""
    import re
    import xml.etree.ElementTree as ET
    import soundfile as sf
    from .. import ableton, als
    x, part = ableton._simpler_templates()
    info = sf.info(str(path))
    root = ET.fromstring(x.split("?>", 1)[1])
    dev = root[0] if root.tag == "Ableton" else root
    pe = ET.fromstring(part)
    ref = pe.find("SampleRef")   # (the preset's own reference, pointed at our file; where it was found is not ours to keep)
    als._sample_ref(ref, path, dest)
    for c in list(ref.find("SourceContext") if ref.find("SourceContext") is not None else ()):
        ref.find("SourceContext").remove(c)
    als._set(pe, "Name", name)
    als._set(pe, "SampleStart", int(start)); als._set(pe, "SampleEnd", int(end))
    als._set(pe, "SustainLoop/Start", int(start)); als._set(pe, "SustainLoop/End", int(end)); als._set(pe, "SustainLoop/Mode", 0)
    als._set(pe, "ReleaseLoop/Start", int(start)); als._set(pe, "ReleaseLoop/End", int(end))
    wm = pe.find("SampleWarpProperties/WarpMarkers")
    for c in list(wm):
        wm.remove(c)
    for e in pe.iter("UserOnsets"):
        for c in list(e):
            e.remove(c)
    parts = dev.find("Player/MultiSampleMap/SampleParts")
    for c in list(parts):
        parts.remove(c)
    parts.append(pe)
    als._set(dev, "Player/Reverse/Manual", "true" if reverse else "false")
    als._set(dev, "Globals/PlaybackMode", 0)
    als._set(dev, "Player/LoopModulators/LoopOn/Manual", "false")
    als._set(dev, "VolumeAndPan/Volume/Manual", 0)
    als._set(dev, "VolumeAndPan/VolumeVelScale/Manual", 0)
    als._set(dev, "VolumeAndPan/Envelope/ReleaseTime/Manual", 4)
    als._set(dev, "UserName", name)
    lp = dev.find("LastPresetRef")
    if lp is not None:
        for c in list(lp):
            lp.remove(c)
        ET.SubElement(lp, "Value")
    return dev


def _slug(s):
    return hashlib.sha1(str(s).encode()).hexdigest()[:8]


def build(p, bpm, parts, reg, dest, groove=None, key=None, label=""):
    """A slicer slot's pads and notes. reg: the track's {pads, keys, files} shared by every section it plays in (a chop
    of the same loop is one pad). The layers' loops are written under parts. -> (notes [(beat, pad note, beats, velocity,
    probability)], beats), notes only for pads that could be made (a layer that cannot be rendered plays nothing)."""
    if str(p.get("from") or "drums") == "vocals":   # (a Vocal Chopper: its own pads, its chops)
        return build_chopper(p, bpm, parts, reg, dest, groove=groove, key=key)
    import soundfile as sf
    from ..ableton import BASE_NOTE
    from ..export import _safe
    from . import loops as L
    n_, res_, loops_, _seq, frm = L._skip_shape(p)
    steps = n_ * res_
    base = " - ".join(x for x in (p.get("artist"), p.get("title")) if x) or "Step Slicer"
    audio, empty = {}, {}
    for i, q in enumerate(loops_):
        if q.get("track") is None:
            continue
        y, tuned = _layer_audio(p, i, bpm, groove, key)
        if y is None:
            continue
        h = hashlib.sha1(y[:, ::97].tobytes()).hexdigest()[:8]
        f = parts / (_safe(f"Slicer - {base}")[:56] + f" L{i + 1} {h}.wav")
        if not f.exists():
            sf.write(str(f), y.T, C.SR, subtype="FLOAT")
        audio[i] = (f, y.shape[1], tuned)
        empty[i] = empty_map(y, steps, frm)

    def ok(q, s):   # (a layer sounds at a step: its chop there is not empty; one with no audio does not)
        if q not in audio:
            return False
        o = loops_[q].get("order")
        c = s if audio[q][2] else (o[s] if o else s)
        return c >= 0 and not empty[q][c]

    pl = plan(p, ok)
    notes = []
    for h in pl["hits"]:
        i, kind = h["layer"], h["kind"]
        if i not in audio:
            continue
        f, N, tuned = audio[i]
        cc = h["step"] if tuned else h["chop"]   # (a sung loop comes cut in step order: the chop is the step it plays in)
        k = (str(f), cc, kind)
        if k not in reg["keys"]:
            note = BASE_NOTE + len(reg["pads"])
            if note > 127:
                reg["keys"][k] = None
            else:
                a, b = int(round(cc * N / steps)), int(round((cc + 1) * N / steps)) - 1
                nm = f"L{i + 1} chop {cc + 1}" + {"rev": " rev", "stut": " stutter"}.get(kind, "")
                reg["pads"].append(dict(name=nm, file=f, note=note, gain=1.0, mute=False,
                                        device=(lambda f=f, a=a, b=b, nm=nm, rev=kind == "rev": simpler(f, dest, a, b, nm, rev))))
                reg["keys"][k] = note
        if reg["keys"][k] is not None:
            notes.append((h["t"], reg["keys"][k], h["len"], h.get("vel", NOTE_VEL), h["prob"]))
    return notes, pl["beats"]


def build_chopper(p, bpm, parts, reg, dest, groove=None, key=None):
    """A Vocal Chopper's pads and notes (vchop.chop_plan: its P passes resolved, so the notes carry its chances, plays,
    Vary, Drift and effects): one pad per chop as a hit sings it (its tuned note, or its tape-style shift) and kind ("",
    "rev" its reversed pad, "stut" its stutter's), its Simpler playing that chop of the material (written once under
    parts) or, tuned or moved, its own file of it; one note per hit, its run's length, probability 1 (a stutter's
    repeats short notes in it). -> (notes [(beat, pad note, beats, velocity, probability)], beats)"""
    import soundfile as sf
    from ..ableton import BASE_NOTE
    from ..export import _safe
    from . import vchop as V
    pl = V.chop_plan(p, bpm, groove, key)
    if pl is None or not pl["hits"]:
        return [], max(1, int(p.get("n") or 1)) * 4.0
    base = " - ".join(x for x in (p.get("artist"), p.get("title")) if x) or "Vocal Chopper"
    mat, N, cyc, sig = pl["mat"], pl["N"], pl["cyc"], pl["meta"]["sig"]
    mf = parts / (_safe(f"Chopper - {base}")[:56] + f" {sig[:8]}.wav")
    if not mf.exists():
        sf.write(str(mf), mat.T, C.SR, subtype="FLOAT")
    sb, cache, notes = 4.0 / pl["res"], {}, []
    for h in pl["hits"]:
        kind = "rev" if slicetune.skip_fx_of(h["fx"], "reverse") else "stut" if slicetune.skip_fx_of(h["fx"], "stutter") else ""
        nt = h.get("note0") or h["note"]   # (in Live a hit is its note as it starts: its own, bent by the wheel's line there)
        tag = f"t{float(nt['tgt']):g}" if nt["tgt"] is not None else f"r{float(nt['shift']):g}" if nt["shift"] else ""
        k = (str(mf), h["A"], h["B"], tag, kind)
        if k not in reg["keys"]:
            own = not kind and nt is h["note"] and (h["j"], "own") not in reg["keys"]   # (a chop as it sings: on its own key, C3 + j)
            note = 60 + h["j"] if own else max(60 + len(pl["chops"]), BASE_NOTE + len(reg["pads"]), max([60 + len(pl["chops"]) - 1] + [x["note"] for x in reg["pads"]]) + 1)
            if own:
                reg["keys"][(h["j"], "own")] = note
            if note > 127:
                reg["keys"][k] = None
            else:
                if tag:
                    z = V.chop_audio(cache, mat, pl["f0"], pl["hop"], h["A"], h["B"], nt, pl["mode"])
                    f = parts / (_safe(f"Chopper - {base}")[:48] + f" {sig[:6]} c{h['j'] + 1} {tag}.wav")
                    if not f.exists():
                        sf.write(str(f), z.T, C.SR, subtype="FLOAT")
                    a, b = 0, max(1, z.shape[1]) - 1
                else:
                    f, a, b = mf, h["A"], max(h["A"] + 1, h["B"]) - 1
                nm = f"chop {h['j'] + 1}" + (f" {V.note_name(nt['tgt'])}" if nt["tgt"] is not None else
                                             f" {nt['shift']:+g} st" if nt["shift"] else "") + {"rev": " rev", "stut": " stutter"}.get(kind, "")
                reg["pads"].append(dict(name=nm, file=f, note=note, gain=1.0, mute=False,
                                        device=(lambda f=f, a=a, b=b, nm=nm, rev=kind == "rev": simpler(f, dest, a, b, nm, rev))))
                reg["keys"][k] = note
        if reg["keys"][k] is None:
            continue
        t0, D = (h["k"] * cyc + h["s0"]) * sb, h["L"] * sb
        vel = max(1, min(127, int(round(h.get("vel", NOTE_VEL)))))   # (Generate's feel: its accent; it lasts as long as its note)
        if kind == "stut":
            r = int((h["fx"] or {}).get("n") or STUTTER_N)
            for i in range(r):
                notes.append((t0 + i * D / r, reg["keys"][k], D / r * 0.9, vel, 1.0))
        else:
            notes.append((t0, reg["keys"][k], D * 0.98, vel, 1.0))
    return notes, pl["P"] * pl["n"] * 4.0
