"""Formant-aware vocal (re)tuning to a key, with deliberate imperfection.

    tune(y, key="Fm", strength=0.8, speed_ms=60, detune_cents=0, drift_cents=0, scale="key")

- pitch is tracked with pYIN, each voiced frame is pulled toward the nearest note of the scale by `strength`
  (1 = fully corrected), smoothed with a `speed_ms` time constant (0 = hard/robotic snap, 150+ = natural glide)
- `detune_cents` shifts everything a little sharp/flat (the slightly-off, wistful quality); `drift_cents`
  adds a slow wandering (tape-like, human) on top
- Rubber Band R3 applies the time-varying pitch map with formants preserved, so the voice keeps its character.
"""
import os
import subprocess
import tempfile

import numpy as np
import soundfile as sf

from . import config as C

SCALES = {"major": [0, 2, 4, 5, 7, 9, 11], "minor": [0, 2, 3, 5, 7, 8, 10],
          "pentatonic_minor": [0, 3, 5, 7, 10], "pentatonic_major": [0, 2, 4, 7, 9], "chromatic": list(range(12))}


def pitch_track(y, sr=C.SR, hop=256):
    import librosa
    from scipy.signal import resample_poly
    m = resample_poly(y.mean(0), 1, 2).astype(np.float32)   # 22.05 kHz
    f0, voiced, prob = librosa.pyin(m, fmin=70, fmax=1100, sr=sr // 2, frame_length=1024, hop_length=hop // 2 * 1)
    t = np.arange(len(f0)) * (hop // 2) / (sr // 2)
    return t, f0, voiced & (prob > 0.3)


def correction_curve(t, f0, voiced, tonic, scale, strength, speed_ms, detune_cents, drift_cents, seed=0):
    pcs = np.array(SCALES[scale])
    notes = np.array([tonic + p + 12 * o for o in range(0, 10) for p in pcs], float)
    midi = np.where(voiced, 69 + 12 * np.log2(np.maximum(f0, 1e-3) / 440), np.nan)
    raw = np.zeros_like(t)
    for i, mm in enumerate(midi):
        if np.isfinite(mm):
            raw[i] = (notes[np.argmin(np.abs(notes - mm))] - mm) * strength
    # smoothing: one-pole with time constant speed_ms; unvoiced frames relax toward 0
    dt = t[1] - t[0] if len(t) > 1 else 0.006
    a = np.exp(-dt / max(1e-4, speed_ms / 1000)) if speed_ms > 0 else 0.0
    rel = np.exp(-dt / 0.12)
    c = np.zeros_like(raw)
    prev = 0.0
    for i in range(len(raw)):
        prev = a * prev + (1 - a) * raw[i] if np.isfinite(midi[i]) else prev * rel
        c[i] = prev
    c += detune_cents / 100
    if drift_cents:
        rng = np.random.default_rng(seed)
        w = np.cumsum(rng.normal(0, 1, len(t)))
        from scipy.ndimage import gaussian_filter1d
        w = gaussian_filter1d(w, max(1, int(0.4 / dt)))
        w = (w - w.mean()) / (np.abs(w - w.mean()).max() + 1e-9)
        c += w * drift_cents / 100
    return c


def fast_track(m, sr=C.SR // 2, hop=256):
    """pitch_track for a whole song (a Mashup vocal stem, tracked once): m mono at sr (22.05 kHz) -> (seconds a frame,
    f0 in Hz, 0 where unvoiced). pYIN on a quarter-semitone grid at hop 256 finds the voicing and the note (30 s of a
    vocal stem in about 1 s here, against 12.5 s at pitch_track's tenth of a semitone and hop 128; a whole song in 10 to
    25 s, once), and YIN on the same frames gives the pitch between the grid's steps wherever it agrees with pYIN to a
    quarter tone (else pYIN's own)."""
    import librosa
    m = np.asarray(m, np.float32)
    if len(m) < 2048:
        return hop / sr, np.zeros(0, np.float32)
    f0, voiced, prob = librosa.pyin(m, fmin=70, fmax=1100, sr=sr, frame_length=1024, hop_length=hop, resolution=0.25)
    fine = librosa.yin(m, fmin=70, fmax=1100, sr=sr, frame_length=1024, hop_length=hop)[:len(f0)]
    on = voiced & (prob > 0.3) & np.isfinite(f0)
    f = np.where(on, f0, 0.0)
    near = on & (np.abs(12 * np.log2(np.maximum(fine, 1e-3) / np.maximum(f, 1e-3))) < 0.5)
    f[near] = fine[near]
    return hop / sr, f.astype(np.float32)


# Note bias and a correction that steps at a note change, adapted from Zita-AT1 / x42 fat1:
#   x42/fat1.lv2@96b3da4:src/retuner.cc, Retuner::finderror (and set_notebias, set_corrfilt in src/retuner.h).
#   Copyright (C) 2009-2011 Fons Adriaensen <fons@linuxaudio.org>. GNU General Public License, version 2 or (at your
#   option) any later version, which allows its use in this AGPL-3.0 project.
# The nearest scale note wins, except that the note sung last counts NOTE_BIAS nearer than it is (so a vibrato that
# crosses halfway to the next note does not flip between the two), and the error is smoothed only within a note: at a
# note change it jumps to the new note's at once. Glide 0 is the classic hard step; a longer glide keeps the voice's own
# movement inside a note (its vibrato) and pulls the note's centre in slowly. Unvoiced frames let the correction go
# (over 120 ms, as correction_curve does) and drop the bias after BIAS_HOLD seconds (fat1: after two missed estimates).
NOTE_BIAS = 0.6 / 13 * 12   # semitones: fat1's Bias control at 0.6 (0..1 of 1/13 octave; its default 0.5), 55 cents
BIAS_HOLD = 0.025           # seconds unvoiced before the last note stops counting nearer


def note_curve(t, midi, tonic, scale, strength, glide_ms, bias=NOTE_BIAS):
    """The correction (semitones, at the times t) that takes the pitch midi (fractional MIDI notes, NaN unvoiced) to
    the key's notes: strength 0..1 of the way, smoothed by glide_ms within a note. -> (c, note: the note aimed at, -1)."""
    pcs = np.array(SCALES[scale])
    notes = np.array([tonic + p + 12 * o for o in range(-1, 11) for p in pcs], float)
    dt = float(t[1] - t[0]) if len(t) > 1 else 0.006
    g = 1.0 if glide_ms <= 0 else 1 - np.exp(-dt / (glide_ms / 1000))   # (fat1: 4 * frsize / (filter * fsamp))
    rel = np.exp(-dt / 0.12)
    c, aim = np.zeros(len(midi)), np.full(len(midi), -1)
    err, last, off = 0.0, -1, 0.0
    for i, mm in enumerate(midi):
        if not np.isfinite(mm):
            err *= rel
            off += dt
            if off >= BIAS_HOLD:
                last = -1
        else:
            off = 0.0
            a = np.abs(notes - mm)
            if last >= 0:
                a[last] -= bias
            j = int(np.argmin(a))
            d = notes[j] - mm
            if j == last:
                err += g * (d - err)
            else:
                err, last = d, j
            aim[i] = int(notes[j])
        c[i] = err * strength
    return c, aim


def tune(y, key, strength=0.8, speed_ms=60, detune_cents=0.0, drift_cents=0.0, scale="key", seed=0,
         engine="vari"):  # tape-style won the blind tuning shootout (4.6 vs original 4.2)
    from .conform import parse_key
    tonic, mode = parse_key(key)
    sc = mode if scale == "key" else scale
    if sc in ("major", "minor") and scale == "key":
        sc = mode
    t, f0, v = pitch_track(y)
    if v.sum() < 3 and not detune_cents and not drift_cents:
        return y
    c = correction_curve(t, f0, v, tonic, sc, strength, speed_ms, detune_cents, drift_cents, seed)
    return apply_curve(y, t, c, engine)


ENGINES = ("rb_formant", "rb", "psola", "vari")


# Rubber Band applies a --pitchmap line when it reads that input frame, which (its pitch map runs in real-time mode,
# whose start delay the CLI takes off the output) is about 82 ms before the frame plays: measured here with a 220 Hz
# tone stepped by -2..+1 st at 0.7-3 s, Rubber Band 4.0.0 R3 -F, 79-86 ms early each time; Praat's overlap-add, within
# 5 ms. apply_curve(..., rb_lead=RB_LEAD) moves the map that much later (the Mashup's Tune; the sample editor's engines
# are as they were).
RB_LEAD = 0.082


def apply_curve(y, t, c, engine="rb_formant", rb_lead=0.0):
    """Apply a pitch-correction curve c (semitones at times t) to y (2, n). rb_lead: seconds Rubber Band's map is moved
    later (RB_LEAD: on time)."""
    n = y.shape[1]
    if engine == "vari":
        z = _vari(y, t, c)
    elif engine == "psola":
        z = np.stack([_psola(ch, t, c) for ch in y]) if y.shape[0] > 1 and not np.allclose(y[0], y[1]) else \
            np.repeat(_psola(y[0], t, c)[None], 2, 0)
    else:
        z = _rb_map(y, t + rb_lead, c, formant=engine == "rb_formant")
    return (z[:, :n] if z.shape[1] >= n else np.pad(z, ((0, 0), (0, n - z.shape[1])))).astype(np.float32)


def _rb_map(y, t, c, formant=True):
    with tempfile.TemporaryDirectory() as td:
        a, b, pm = (os.path.join(td, n) for n in ("in.wav", "out.wav", "map.txt"))
        sf.write(a, y.T, C.SR, subtype="FLOAT")
        frames = (np.asarray(t) * C.SR).astype(int)
        if len(frames) and frames[0] > 0:                        # (a map moved later starts where its first value is)
            frames, c = np.r_[0, frames], np.r_[c[0], c]
        keep = np.r_[True, np.abs(np.diff(c)) > 0.002]          # thin the map
        with open(pm, "w") as fh:
            for fr, cc in zip(frames[keep], c[keep]):
                fh.write(f"{fr} {cc:.4f}\n")
        subprocess.run(["rubberband", "-3", "-q"] + (["-F"] if formant else []) + ["--pitchmap", pm, a, b],
                       check=True, capture_output=True)
        return sf.read(b, dtype="float32", always_2d=True)[0].T


def _vari(y, t, c, up=4):
    """Time-varying varispeed (tape-style): the read rate follows 2^(c/12). Corrections are small (< 1/2 semitone),
    so timing moves by a few % at most and nothing is resynthesised."""
    from scipy.signal import resample_poly
    n = y.shape[1]
    rate = 2 ** (np.interp(np.arange(n) / C.SR, t, c) / 12)
    pos = np.concatenate([[0.0], np.cumsum(rate)[:-1]])          # read position (input samples) per output sample
    pos = pos[pos < n - 1]
    Y = resample_poly(y, up, 1, axis=1)                            # 4x oversampled -> linear interp is clean
    idx = pos * up
    i0 = np.floor(idx).astype(int)
    fr = (idx - i0).astype(np.float32)
    i1 = np.minimum(i0 + 1, Y.shape[1] - 1)
    return Y[:, i0] * (1 - fr) + Y[:, i1] * fr


def _psola(x, t, c):
    """Praat's pitch-synchronous overlap-add: re-targets each glottal period, formants stay put by construction."""
    import parselmouth
    from parselmouth.praat import call
    snd = parselmouth.Sound(x.astype(np.float64), sampling_frequency=C.SR)
    man = call(snd, "To Manipulation", 0.01, 70, 1100)
    pt = call(man, "Extract pitch tier")
    npts = call(pt, "Get number of points")
    pts = [(call(pt, "Get time from index", i), call(pt, "Get value at index", i)) for i in range(1, npts + 1)]
    call(pt, "Remove points between", 0, snd.duration + 1)
    for tp, f in pts:
        call(pt, "Add point", tp, f * 2 ** (np.interp(tp, t, c) / 12))
    call([pt, man], "Replace pitch tier")
    return call(man, "Get resynthesis (overlap-add)").values[0].astype(np.float32)


def report(y, key):
    """How far the sample sits from the key, for the UI ('mostly in tune' / '+23 cents sharp' …)."""
    from .conform import parse_key
    tonic, mode = parse_key(key)
    t, f0, v = pitch_track(y)
    midi = 69 + 12 * np.log2(np.maximum(f0[v], 1e-3) / 440)
    if not len(midi):
        return dict(voiced=0)
    dev = (midi - np.round(midi)) * 100
    pcs = (np.round(midi).astype(int) - tonic) % 12
    in_key = np.isin(pcs, SCALES[mode]).mean()
    return dict(voiced=round(float(v.mean()), 2), cents=round(float(np.median(dev)), 1),
                spread=round(float(np.std(dev)), 1), in_key=round(float(in_key), 2))
