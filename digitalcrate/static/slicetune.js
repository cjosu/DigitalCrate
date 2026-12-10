// The Step Slicer's drawn Tune: the vocal layers of a slicer pulled hard onto a drawn melody, a pass at a time.
//
// The melody is the slicer's, not a layer's: p.pitch[s], for each step s of the cycle, is null (sung as it is there) or
// {n, g, w, alts}, whichever layer plays the step. n: semitones from the mixer key's root, sung by each layer in its own
// register (the root nearest the median of its voiced pitch: anchor), so one melody works across voices from different
// songs and follows the key when it changes. g: how many steps (from the step's start; a fraction of one, or several)
// the pitch spends sliding from the step before's target (0: a hard step at the line). A glide longer than its step
// runs on over the steps after it that hold the same note (a slope drawn across them); from a step without a target it
// pulls the voice's own pitch in over at most its own step. w: the note's
// chance (default 1); alts: other notes for the step, [{n, g, w}], each with its chance. Every pass draws each step once
// from a random source seeded by the slicer's p.pseed and the pass (resolve): chances under 100% in all leave the rest
// of the time to the voice as it is; over 100%, they are shares. Moving, copying or randomizing chops never touches it.
//
// The engine (bake) works on a whole pass of a layer's audio, as it plays (its chops cut in): the pitch of each moment
// goes from detected (the song's contour, tracked once on the server: render.contour) to the target, so within a step
// the voice sits on the target, its own vibrato and drift flattened (a hard tune); a glide follows its ramp. Two ways,
// both exact in time (unvoiced or untargeted stretches play as they were):
//   'keep' (the default): pitch-synchronous overlap-add (TD-PSOLA). A grain two periods long is taken at each pitch
//     period of the voice (a mark on the waveform's peak) and laid down a target period apart: the pitch moves and the
//     formants (the voice's character) stay. As Praat's overlap-add, which retune.py's 'psola' engine uses on the server.
//   'move': resampling with whole pitch periods jumped (crossfaded over one fragment) whenever the read position gets
//     more than half a jump from the write position: tape-style, the formants move with the pitch. The jump scheme is
//     adapted from Zita-AT1 / x42 fat1:
//       x42/fat1.lv2@96b3da4:src/retuner.cc, Retuner::process (the jump decision at each fragment, a jump being a whole
//       number of pitch periods at least a fragment long, the crossfade over one fragment, the unvoiced reset).
//       Copyright (C) 2009-2011 Fons Adriaensen <fons@linuxaudio.org>. GNU General Public License, version 2 or (at
//       your option) any later version, which allows its use in this AGPL-3.0 project.
// mix/slicetune.py is the same in numpy (the strip and the Live set): keep them together.
//
// Loaded twice: in the page (window.SLICETUNE: the model, the resolver, the contour helpers) and as a Worker (bake).
(function (G) {
  'use strict';
  const F = 128;        // samples a fragment ('move'): the jump decision is made at each one, and a jump crossfades over one
  const MAXC = 24;      // semitones: the largest correction
  const GAP = 2;        // contour frames: an unvoiced gap this short inside a note is bridged
  const XR = 64;        // samples ('keep'): where a target starts or stops, the tuned and the plain voice cross over 2 XR
  const SM = 16;        // samples ('keep'): the marks are looked for on the voice smoothed over 2 SM + 1

  // ---- the seeded random source: mulberry32, one draw a step, so a step's choice does not move when another step
  // gains alternatives. Python: mix/slicetune.py _rng (the same arithmetic, mod 2^32)
  function rng(seed) {
    let a = seed >>> 0;
    return () => {
      a = (a + 0x6D2B79F5) >>> 0;
      let t = a;
      t = Math.imul(t ^ (t >>> 15), t | 1);
      t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
      return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
    };
  }
  function passSeed(seed, pass) {
    let h = (Math.imul(((seed | 0) ^ 0x9E3779B9) >>> 0, 0x85EBCA6B) ^ Math.imul(pass | 0, 0xC2B2AE35)) >>> 0;
    h = (h ^ (h >>> 16)) >>> 0;
    return h;
  }

  const num = v => v !== null && v !== '' && v !== undefined && typeof v !== 'boolean' && Number.isFinite(+v);
  const clamp01 = v => Math.max(0, Math.min(1, +v || 0));
  const GMAX = 64;      // steps: the longest glide
  const glideOf = v => Math.round(Math.max(0, Math.min(GMAX, +v || 0)) * 1000) / 1000;
  const cent = v => Math.round(+v * 100) / 100;
  const chance = v => num(v) ? Math.round(Math.max(0, Math.min(1, +v)) * 1000) / 1000 : 1;
  // a note as saved: {n, g, w} with the numbers made numbers (a note to a cent, a glide and a chance in 0..1; g and w
  // left out at 0 and 1), or null
  function cleanNote(o) {
    if (!o || typeof o !== 'object' || !num(o.n)) return null;
    const out = { n: cent(o.n) }, g = glideOf(o.g), w = chance(o.w);
    if (g) out.g = g;
    if (w !== 1) out.w = w;
    return out;
  }
  // a step as saved: null, or a note with its alternatives (alts: notes, left out when none)
  function cleanStep(st) {
    const out = cleanNote(st);
    if (!out) return null;
    const alts = Array.isArray(st.alts) ? st.alts.map(cleanNote).filter(Boolean) : [];
    if (alts.length) out.alts = alts;
    return out;
  }
  // a melody as saved (cyc steps), or undefined when no step has a note
  function clean(steps, cyc) {
    if (!Array.isArray(steps)) return undefined;
    const out = Array.from({ length: cyc }, (_, s) => cleanStep(steps[s]));
    return out.some(Boolean) ? out : undefined;
  }
  // a melody made cyc steps when the length changes from was steps: repeated a pass at a time, or cut (skSetLen does
  // the same to the sequence)
  function resize(steps, was, cyc) {
    if (!Array.isArray(steps)) return undefined;
    const out = [];
    while (out.length < cyc) for (let s = 0; s < was && out.length < cyc; s++) out.push(steps[s] || null);
    return clean(out, cyc);
  }
  // a new step size (f new steps an old one): finer, each step repeated, its glide on the first copy (over as much
  // time as before, as far as the copy goes); coarser, the first of each group (skres does the same to the sequence)
  function restep(steps, f, cyc) {
    if (!Array.isArray(steps)) return undefined;
    const out = [];
    for (let s = 0; s < cyc; s++) {
      const st = cleanStep(steps[Math.floor(s / f)]);
      if (st) { const g = s % f ? 0 : glideOf((st.g || 0) * f); if (g) st.g = g; else delete st.g; }
      out.push(st);
    }
    return clean(out, cyc);
  }

  // the note a step plays on a draw u in [0, 1): its note or one of its alternatives, by their chances (all together
  // under 1: the rest of the time, none), or null (sung as it is)
  function pick(st, u) {
    if (!st) return null;
    const opts = [st, ...(st.alts || [])].map(o => ({ n: o.n, g: o.g || 0, w: o.w === undefined ? 1 : o.w })).filter(o => o.w > 0);
    const total = opts.reduce((a, o) => a + o.w, 0);
    if (!total) return null;
    let x = u * Math.max(1, total);
    for (const o of opts) { if (x < o.w) return o; x -= o.w; }
    return null;
  }
  // one pass's targets: {tgt: MIDI note a step or null, glide: 0..1 a step}; anchor: the MIDI note a note of 0 is
  // prevLast: where the pass before ended (a glide over the loop point starts there)
  function resolveOne(steps, seed, cyc, pass, anchor, prevLast) {
    const r = rng(passSeed(seed || 1, pass)), tgt = new Array(cyc), glide = new Array(cyc);
    for (let s = 0; s < cyc; s++) {
      const c = pick(steps[s], r());
      tgt[s] = c ? anchor + c.n : null;
      glide[s] = c ? c.g : 0;
    }
    return slopes(tgt, glide, prevLast === undefined ? null : prevLast);
  }
  // glides longer than a step laid out as the engine plays them: a glide of G steps from A (the step before) to B over
  // the steps that hold B: each of them ramps a share of the way (glide 1), the last one partly. Targets to 1/1000 st
  function slopes(tgt, glide, prevLast) {
    const T = tgt.slice(), Gs = glide.slice(), cyc = tgt.length;
    for (let s = 0; s < cyc; s++) {
      const G = glide[s], B = tgt[s];
      if (B === null || !(G > 1)) continue;
      const A = s ? tgt[s - 1] : prevLast;
      if (A === null || A === undefined) { Gs[s] = 1; continue; }   // (from the voice's own pitch: over its step)
      let k = 1;
      while (k < G && s + k < cyc && tgt[s + k] === B && !glide[s + k]) k++;
      const L = Math.min(G, k);
      for (let i = 0; i < Math.ceil(L); i++) { T[s + i] = A + (B - A) * Math.min(1, (i + 1) / L); Gs[s + i] = Math.min(1, L - i); }
    }
    return { tgt: T.map(t => t === null ? null : Math.round(t * 1000) / 1000), glide: Gs.map(g => Math.round(g * 1000) / 1000) };
  }
  // pass's targets as it plays: its steps, and where the step before its first one aimed (the last of the pass before,
  // so a glide over the loop point starts where the music was). null: no step has a target this pass
  // prevSteps: the pass before's steps when they are not these (a melody longer or shorter than the cycle: resolveAt)
  function resolve(steps, seed, cyc, pass, anchor, prevSteps) {
    steps = clean(steps, cyc);
    if (!steps || !num(anchor)) return null;
    const out = resolveOne(steps, seed, cyc, pass, anchor);
    if (!out.tgt.some(t => t !== null)) return null;
    if (out.tgt[0] === null || !(out.glide[0] > 0)) { out.prev = null; return out; }
    const before = prevSteps ? clean(prevSteps, cyc) || new Array(cyc).fill(null) : steps;
    const last = resolveOne(before, seed, cyc, pass - 1, anchor, null).tgt[cyc - 1];
    const again = resolveOne(steps, seed, cyc, pass, anchor, last);   // (a glide from the loop point starts where the last pass ended)
    again.prev = last;
    return again;
  }
  // what a resolved pass plays, as text: the same text is the same audio (the cache's key)
  const sig = res => JSON.stringify([res.tgt, res.tgt.map((t, s) => t === null ? 0 : res.glide[s]), res.prev]);

  // ---- the contour (render.contour, mapped to the layer's loop by the server: hop seconds a frame, Hz, 0 unvoiced)
  const midiOf = hz => 69 + 12 * Math.log2(hz / 440);
  // the MIDI note a note of 0 is: the key's root (0..11) in the octave nearest the median of the layer's voiced pitch
  function anchor(hz, root) {
    const v = [];
    for (let i = 0; i < hz.length; i++) if (hz[i] > 0) v.push(midiOf(hz[i]));
    if (!v.length || !num(root)) return null;
    v.sort((a, b) => a - b);
    const m = v.length % 2 ? v[(v.length - 1) / 2] : (v[v.length / 2 - 1] + v[v.length / 2]) / 2;
    return root + 12 * Math.floor((m - root) / 12 + 0.5);
  }
  // a key ('Fm', 'C#', 'Bb minor', 'F♯m') -> its root's pitch class, or null
  function rootOf(key) {
    const m = /^\s*([A-Ga-g])([#♯b♭]?)/.exec(String(key || ''));
    if (!m) return null;
    const pc = { c: 0, d: 2, e: 4, f: 5, g: 7, a: 9, b: 11 }[m[1].toLowerCase()];
    return (pc + (m[2] === '#' || m[2] === '♯' ? 1 : m[2] === 'b' || m[2] === '♭' ? -1 : 0) + 12) % 12;
  }
  // Hz a frame -> MIDI a frame (NaN unvoiced), a short unvoiced gap inside a note bridged and a lone frame's octave slip
  // (a median of three) smoothed over
  // the register: each voiced frame an octave (or two) off the median of the voiced frames around it (FOLD frames either
  // side; within 3 semitones of a whole octave, so a real leap stays) folded back, so a frame the tracker heard an octave off (a halved or doubled period) is put back and
  // a lone jump of an octave is gone (Python: mix/slicetune.py _fold)
  const FOLD = 15;
  function fold(a) {
    const n = a.length, out = Float64Array.from(a);
    for (let i = 0; i < n; i++) {
      if (Number.isNaN(a[i])) continue;
      const w = [];
      for (let k = Math.max(0, i - FOLD); k <= Math.min(n - 1, i + FOLD); k++) if (!Number.isNaN(a[k])) w.push(a[k]);
      w.sort((x, y) => x - y);
      const h = w.length >> 1, med = w.length % 2 ? w[h] : (w[h - 1] + w[h]) / 2, d = a[i] - med;
      const k = Math.round(d / 12);
      if (Math.abs(d) > 6 && Math.abs(d - 12 * k) <= 3) out[i] = a[i] - 12 * k;   // (an octave off, give or take 3: not a real leap of a fifth or a sixth)
    }
    return out;
  }
  // one register for a chop (Colin: "pick a register"): its prepared contour, every voiced frame folded by whole octaves
  // to within 6 semitones of the chop's own median, so no stretch of one syllable is ever tuned an octave from the rest
  // (Python: mix/slicetune.py chop_register)
  function chopReg(m) {
    const out = Float64Array.from(m), w = [];
    for (const x of m) if (!Number.isNaN(x)) w.push(x);
    if (!w.length) return out;
    w.sort((x, y) => x - y);
    const h = w.length >> 1, med = w.length % 2 ? w[h] : (w[h - 1] + w[h]) / 2;
    for (let i = 0; i < m.length; i++) if (!Number.isNaN(m[i])) out[i] = m[i] - 12 * Math.round((m[i] - med) / 12);
    return out;
  }
  function prep(hz) {
    const n = hz.length, a0 = new Float64Array(n);
    for (let i = 0; i < n; i++) a0[i] = hz[i] > 0 ? midiOf(hz[i]) : NaN;
    const a = fold(a0);
    for (let i = 1; i < n; i++) {
      if (!Number.isNaN(a[i]) || Number.isNaN(a[i - 1])) continue;
      let j = i;
      while (j < n && Number.isNaN(a[j])) j++;
      if (j < n && j - i <= GAP) for (let k = i; k < j; k++) a[k] = a[i - 1] + (a[j] - a[i - 1]) * (k - i + 1) / (j - i + 1);
      i = j;
    }
    const out = Float64Array.from(a);
    for (let i = 1; i < n - 1; i++) {
      const x = a[i - 1], y = a[i], z = a[i + 1];
      if (Number.isNaN(x) || Number.isNaN(y) || Number.isNaN(z)) continue;
      out[i] = Math.max(Math.min(x, y), Math.min(Math.max(x, y), z));
    }
    return out;
  }
  // the detected pitch (MIDI) at frame position u: between two voiced frames, a line; else the nearer frame's
  function detAt(m, u) {
    const i = Math.floor(u), f = u - i, a = i >= 0 && i < m.length ? m[i] : NaN, b = i + 1 >= 0 && i + 1 < m.length ? m[i + 1] : NaN;
    const near = f < 0.5 ? a : b;
    if (Number.isNaN(near)) return NaN;
    return Number.isNaN(a) || Number.isNaN(b) ? near : a + (b - a) * f;
  }
  // the contour of a layer re-cut in an order (l.order: the chop each step plays, -1 none), frame for frame at the same
  // hop: what plays at each moment is the chop's own moment
  // fx (a pass's effects, vary): a reversed step reads its chop backwards, a stuttered one its first 1/n again and again
  function reorder(m, hop, sr, N, order, fx) {
    if (!order && !fx) return m;
    const cyc = (order || fx).length, hs = hop * sr, n = Math.ceil(N / hs) + 1, out = new Float64Array(n);
    for (let i = 0; i < n; i++) {
      const x = Math.min(N - 1, i * hs), s = Math.min(cyc - 1, Math.floor(x * cyc / N)), c = order ? order[s] : s;
      out[i] = c < 0 ? NaN : detAt(m, (Math.round(c * N / cyc) + fxAt(fx && fx[s], x - Math.round(s * N / cyc), Math.round((s + 1) * N / cyc) - Math.round(s * N / cyc))) / hs);
    }
    return out;
  }
  // where the dx-th sample of an n-sample step reads in its chop under an effect (none: dx)
  function fxAt(f, dx, n) {   // (reversed, then stuttered, as cut plays them; other effects read it as it is)
    const st = fxOf(f, 'stutter'), rv = !!fxOf(f, 'reverse');
    let at = dx;
    if (st) { const k = st.n || 4, seg = Math.max(1, Math.floor(n / k)); at = dx - Math.min(k - 1, Math.floor(dx / seg)) * seg; }
    return rv ? n - 1 - at : at;
  }

  // ---- the engine
  // Catmull-Rom between y[i] and y[i+1], the loop read round (it is a cycle)
  function cub(y, N, p) {
    let i = Math.floor(p);
    const f = p - i;
    i = ((i % N) + N) % N;
    const y0 = y[(i - 1 + N) % N], y1 = y[i], y2 = y[(i + 1) % N], y3 = y[(i + 2) % N];
    return y1 + 0.5 * f * (y2 - y0 + f * (2 * y0 - 5 * y1 + 4 * y2 - y3 + f * (3 * (y1 - y2) + y3 - y0)));
  }
  // the ratio a sample is read at (1: as it is; 0 in act where no target or no voice), from a resolved pass
  function ratios(N, sr, m, hop, res) {
    const cyc = res.tgt.length, hs = hop * sr, ratio = new Float64Array(N).fill(1), act = new Uint8Array(N);
    for (let s = 0; s < cyc; s++) {
      const T = res.tgt[s];
      if (T === null) continue;
      const a = Math.round(s * N / cyc), b = Math.round((s + 1) * N / cyc), g = res.glide[s] || 0, prev = s ? res.tgt[s - 1] : res.prev;
      const fv = []; for (let f = Math.floor(a / hs); f < Math.min(m.length, Math.ceil(b / hs)); f++) if (f >= 0 && !Number.isNaN(m[f])) fv.push(m[f]);
      fv.sort((x, y) => x - y);
      const md = fv.length ? (fv.length % 2 ? fv[fv.length >> 1] : (fv[(fv.length >> 1) - 1] + fv[fv.length >> 1]) / 2) : null;   // (the step's own pitch: its correction is about T - md, never an octave more)
      for (let n = a; n < b; n++) {
        const d = detAt(m, n / hs);
        if (Number.isNaN(d)) continue;
        const x = (n - a) / (b - a);
        let tg = T, w = 1;
        if (g > 0 && x < g) { const u = x / g; if (prev !== null && prev !== undefined) tg = prev + (T - prev) * u; else w = u; }
        let c = w * (tg - d);
        if (md !== null) { const e = c - w * (tg - md), k = Math.round(e / 12); if (Math.abs(e) > 6 && k && Math.abs(e - 12 * k) <= 3) c -= 12 * k; }   // (a frame read an octave off the step's own pitch: corrected as the step is, never an octave jump)
        c = Math.max(-MAXC, Math.min(MAXC, c));
        if (md !== null) c = Math.max(w * (tg - md) - 6, Math.min(w * (tg - md) + 6, c));
        ratio[n] = Math.pow(2, c / 12);
        act[n] = 1;
      }
    }
    return { ratio, act };
  }
  // where each fragment reads from: the read position at its start is C[n0] + J (C: the ratios summed); a fragment
  // that starts on a target jumps whole periods (at least a fragment) when it is more than half a jump off; one that
  // starts without goes back on time. -> {J: the offset before each fragment, jump: each fragment's jump, M, Jend}
  function plan(N, sr, m, hop, ratio, act) {
    const C = new Float64Array(N + 1);
    for (let n = 0; n < N; n++) C[n + 1] = C[n] + ratio[n];
    const M = Math.max(0, Math.floor((N - F) / F)), J = new Float64Array(M), jump = new Float64Array(M), hs = hop * sr;
    let off = 0;
    for (let j = 0; j < M; j++) {
      const n0 = j * F, e = C[n0] + off - n0;
      J[j] = off;
      if (!act[n0]) { if (Math.abs(e) > 1e-6) jump[j] = -e; }
      else {
        const d = detAt(m, n0 / hs), P = sr / (440 * Math.pow(2, (d - 69) / 12)), D = P * Math.ceil(F / P);
        if (e > D / 2) jump[j] = -D; else if (e < -D / 2) jump[j] = D;
      }
      off += jump[j];
    }
    return { C, J, jump, M, Jend: off };
  }
  // ---- 'move': resampling and period jumps
  function bakeMove(chs, sr, m, hop, res, ratio, act) {
    const N = chs[0].length, { C, J, jump, M, Jend } = plan(N, sr, m, hop, ratio, act);
    const xf = Float64Array.from({ length: F }, (_, i) => 0.5 - 0.5 * Math.cos(Math.PI * (i + 0.5) / F));
    const T0 = M * F, TL = N - T0, xt = Float64Array.from({ length: TL }, (_, i) => 0.5 - 0.5 * Math.cos(Math.PI * (i + 0.5) / TL));
    return chs.map(y => {
      const o = new Float32Array(N);
      for (let j = 0; j < M; j++) {
        const n0 = j * F, off = J[j], dj = jump[j];
        if (dj) for (let i = 0; i < F; i++) { const p = C[n0 + i] + off, v = xf[i]; o[n0 + i] = (1 - v) * cub(y, N, p) + v * cub(y, N, p + dj); }
        else for (let i = 0; i < F; i++) o[n0 + i] = cub(y, N, C[n0 + i] + off);
      }
      // the tail: back to the loop as it is, on time, so the next pass (whatever its targets) starts where this one ends
      for (let i = 0; i < TL; i++) { const n = T0 + i, v = xt[i]; o[n] = (1 - v) * cub(y, N, C[n] + Jend) + v * y[n]; }
      return o;
    });
  }

  // ---- 'keep': pitch-synchronous overlap-add
  const hzOf = d => 440 * Math.pow(2, (d - 69) / 12);
  const rnd = x => Math.floor(x + 0.5);
  // the detected pitch at every sample (MIDI, NaN unvoiced) and the voiced stretches [[a, b), ...]
  function detAll(N, sr, m, hop) {
    const hs = hop * sr, det = new Float64Array(N), runs = [];
    for (let n = 0; n < N; n++) det[n] = detAt(m, n / hs);
    for (let n = 0; n < N; n++) {
      if (Number.isNaN(det[n])) continue;
      let b = n;
      while (b < N && !Number.isNaN(det[b])) b++;
      runs.push([n, b]);
      n = b;
    }
    return { det, runs };
  }
  // the analysis marks of a voiced stretch [a, b): one a period, each on the waveform's highest point within a quarter
  // period of where the last mark and its period put it (the first, within one period of the stretch's start)
  function marks(x, sr, det, a, b) {
    const out = [], peak = (lo, hi) => { let k = lo; for (let i = lo + 1; i <= hi; i++) if (x[i] > x[k]) k = i; return k; };
    let t = peak(a, Math.min(b - 1, a + rnd(sr / hzOf(det[a]))));
    out.push(t);
    for (;;) {
      const P = sr / hzOf(det[t]), pred = t + P;
      if (pred >= b) break;
      const lo = Math.max(t + 1, rnd(pred - P / 4)), hi = Math.min(b - 1, rnd(pred + P / 4));
      if (hi < lo) break;
      t = peak(lo, hi);
      out.push(t);
    }
    return out;
  }
  function bakeKeep(chs, sr, m, hop, res, ratio, act) {
    const N = chs[0].length, { det, runs } = detAll(N, sr, m, hop), K = chs.length;
    const x = new Float64Array(N);
    for (let n = 0; n < N; n++) { let v = 0; for (let c = 0; c < K; c++) v += chs[c][n]; x[n] = v / K; }
    // the marks are found on the voice smoothed over 2 SM + 1 samples (its upper harmonics' little peaks gone)
    const X = new Float64Array(N + 1);
    for (let n = 0; n < N; n++) X[n + 1] = X[n] + x[n];
    for (let n = 0; n < N; n++) x[n] = (X[Math.min(N, n + SM + 1)] - X[Math.max(0, n - SM)]) / (2 * SM + 1);
    const out = chs.map(() => new Float64Array(N)), ws = new Float64Array(N);
    for (const [a, b] of runs) {
      let tuned = false;
      for (let n = a; n < b && !tuned; n++) tuned = act[n] === 1;
      if (!tuned) continue;   // (no target in it: it plays as it is)
      const A = marks(x, sr, det, a, b);
      let ts = a, k = 0;
      while (ts < b) {
        const ti = rnd(ts);
        if (ti >= b) break;
        while (k + 1 < A.length && Math.abs(A[k + 1] - ts) < Math.abs(A[k] - ts)) k++;
        const L = Math.max(1, rnd(sr / hzOf(det[A[k]])));
        for (let i = -L; i <= L; i++) {
          const w = 0.5 + 0.5 * Math.cos(Math.PI * i / (L + 1)), o = ((ti + i) % N + N) % N, s = ((A[k] + i) % N + N) % N;
          for (let c = 0; c < K; c++) out[c][o] += chs[c][s] * w;
          ws[o] += w;
        }
        ts += sr / hzOf(det[ti]) / ratio[ti];
      }
    }
    // where a target is, the overlap-add (levelled where grains pile up); elsewhere the voice as it is; a crossover of
    // 2 XR samples at each edge
    const S = new Float64Array(N + 1);
    for (let n = 0; n < N; n++) S[n + 1] = S[n] + act[n];
    return chs.map((y, c) => {
      const o = new Float32Array(N), z = out[c];
      for (let n = 0; n < N; n++) {
        const v = (S[Math.min(N, n + XR + 1)] - S[Math.max(0, n - XR)]) / (2 * XR + 1);
        o[n] = v ? v * z[n] / Math.max(1, ws[n]) + (1 - v) * y[n] : y[n];
      }
      return o;
    });
  }
  // a pass of a layer, tuned: chs (its channels, Float32Array each, N samples, one cycle of the loop), sr, m (prep()'d
  // contour on the layer's time, reordered as it plays), hop (seconds a frame), res (resolve()), mode ('keep': the
  // formants kept, the default; 'move': tape-style). Same length, same timing.
  function bake(chs, sr, m, hop, res, mode) {
    const N = chs[0].length;
    if (!res || N < 4 * F) return chs.map(c => Float32Array.from(c));
    const { ratio, act } = ratios(N, sr, m, hop, res);
    return mode === 'move' ? bakeMove(chs, sr, m, hop, res, ratio, act) : bakeKeep(chs, sr, m, hop, res, ratio, act);
  }

  // ---- the melody's own length: p.pitch may run longer (or shorter) than the chops' cycle, plen bars against the
  // slicer's n. Pass k of the cycle sings the melody's steps k*cyc .. k*cyc+cyc-1, round its own length
  function win(steps, cyc, pass) {
    const P = Array.isArray(steps) ? steps.length : 0;
    if (!P) return undefined;
    if (P === cyc) return steps;
    return Array.from({ length: cyc }, (_, s) => steps[(((pass * cyc + s) % P) + P) % P] || null);
  }
  function resolveAt(steps, seed, cyc, pass, anchor) {
    const P = Array.isArray(steps) ? steps.length : 0;
    if (!P) return null;
    return P === cyc ? resolve(steps, seed, cyc, pass, anchor) : resolve(win(steps, cyc, pass), seed, cyc, pass, anchor, win(steps, cyc, pass - 1));
  }

  // ---- Variations: each pass of a slicer's cycle drawn again, from the one seed (p.pseed), so the mixer, the strip and
  // the Live set play the same passes. Python: mix/slicetune.py (skip_draw, skip_cond_clean, skip_vary, skip_cut,
  // skip_passes); keep them together.
  // The draw is a stateless hash of (seed, pass, step, lane), the pass in place of a time and the step and a lane (what
  // the draw is for) as its index (see THIRD_PARTY_NOTICES.md).
  const LN = { chance: 1, fx: 2, drift: 3, rank: 4, swap: 5, alt: 16, vary: 32, pick: 48, perm: 64, fxk: 80 };   // (fxk + k: a step's effect k > 0, the first on fx)
  function murmur(x) {
    x |= 0;
    x ^= x >>> 16;
    x = Math.imul(x, 0x85ebca6b);
    x ^= x >>> 13;
    x = Math.imul(x, 0xc2b2ae35);
    x ^= x >>> 16;
    return x >>> 0;
  }
  function draw(seed, pass, step, lane) {
    const T = Math.floor(pass), i = (lane | 0) * 8192 + (step | 0) + 1;
    let key = (T >>> 0) ^ Math.imul((Math.floor(T / 4294967296) >>> 0) ^ 0x85ebca6b, 0xc2b2ae35);
    key ^= Math.imul(i ^ 0x7f4a7c15, 0x9e3779b9);
    key ^= Math.imul((seed | 0) ^ 0x165667b1, 0x27d4eb2d);
    return murmur(key >>> 0) / 4294967296;
  }
  // which passes a step plays: every pass, a of every b (1:2 … 4:4, 1:8), the fill pass, or every pass but the fill
  const PLAYS = [[1, 2], [2, 2], [1, 3], [2, 3], [3, 3], [1, 4], [2, 4], [3, 4], [4, 4], [1, 8]];
  // a step's condition as saved: null, or {w: its chance (left out at 1), ab: [a, b] | 'fill' | 'nofill' (left out:
  // every pass), fx: 'stutter' | 'reverse', fw: the effect's chance (left out at 1), fxn: a stutter's repeats 2..4, 4 when missing,
  // as mix/slicer_live.py reads it}
  function cleanCond(c) {
    if (!c || typeof c !== 'object') return null;
    const o = {}, w = chance(c.w);
    if (w !== 1) o.w = w;
    const ab = cleanAb(c.ab);
    if (ab !== undefined) o.ab = ab;
    const sw = chance(c.sw), sab = cleanLoopAb(c.sab);   // (Swap chop: on its loops sab, at chance sw, another chop plays the step)
    if (sw > 0 && c.sw != null) { o.sw = sw; if (sab !== undefined) o.sab = sab; }
    const fx = [], seen = new Set();   // (its effects: one is kept as it always was, {fx, fw, fxn, gd}; several as fx: [{fx, fw, fxn, gd}])
    for (const e of fxList(c)) { const x = cleanFx(e); if (x && !seen.has(fxKey(x))) { seen.add(fxKey(x)); fx.push(x); } }
    if (fx.length === 1 && fx[0].ab === undefined) Object.assign(o, fx[0]); else if (fx.length) o.fx = fx;   // (an effect with its own plays: in the list)
    return Object.keys(o).length ? o : null;
  }
  // a condition's effects as a list ({fx: 'stutter' | 'reverse' | 'glide' | 'repeat', fw, fxn, gd}), one saved alone read as one
  function fxList(c) {
    if (!c || !c.fx) return [];
    return Array.isArray(c.fx) ? c.fx.filter(e => e && typeof e === 'object') : [{ fx: c.fx, fw: c.fw, fxn: c.fxn, gd: c.gd }];
  }
  // one effect as saved: glide: a Vocal Chopper's, gd its signed semitones ±1..12; repeat: the hit again on the step after it
  // a step's plays as saved: 'fill' | 'nofill' | [a, b] (pass a of every b, one of PLAYS), or undefined (every pass)
  function cleanAb(v) {
    if (v === 'fill' || v === 'nofill') return v;
    if (Array.isArray(v)) { const a = Math.round(+v[0]), b = Math.round(+v[1]); if (PLAYS.some(x => x[0] === a && x[1] === b)) return [a, b]; }
    return undefined;
  }
  // whether plays ab lets pass k play (F: the track's Fill every, 0 off)
  function abOn(ab, k, F) {
    const isFill = F > 0 && (((k % F) + F) % F) === F - 1;
    if (ab === 'fill') return isFill;
    if (ab === 'nofill') return !isFill;
    if (Array.isArray(ab)) return (((k % ab[1]) + ab[1]) % ab[1]) === ab[0] - 1;
    return true;
  }
  // an effect's row: its kind, a glide up and a glide down apart
  function fxKey(e) { return e.fx === 'glide' ? (e.gd > 0 ? 'glideup' : 'glidedown') : e.fx; }
  // an effect's own passes: loop a of every b (1 <= a <= b <= 8; 1 of 1: every loop, left out), or a fill rule
  function cleanLoopAb(v) {
    if (v === 'fill' || v === 'nofill') return v;
    if (Array.isArray(v)) { const a = Math.round(+v[0]), b = Math.round(+v[1]); if (b >= 2 && b <= 8 && a >= 1 && a <= b) return [a, b]; }
    return undefined;
  }
  function cleanFx(e) {
    if (!e || !['stutter', 'reverse', 'glide', 'repeat', 'pitch'].includes(e.fx)) return null;
    const o = { fx: e.fx }, fw = chance(e.fw), ab = cleanLoopAb(e.ab);
    if (fw !== 1) o.fw = fw;
    if (ab !== undefined) o.ab = ab;   // (its own plays: it comes only on those passes)
    if (e.fx === 'stutter') o.fxn = [2, 3, 4].includes(+e.fxn) ? +e.fxn : 4;
    if (e.fx === 'glide') { const g = Math.round(+e.gd) || -7; o.gd = Math.max(-12, Math.min(12, g)) || -7; }
    if (e.fx === 'pitch') { const g = Math.round(+e.ps) || 12; o.ps = Math.max(-12, Math.min(12, g)) || 12; }   // (pitch: the whole hit that many semitones away)
    return o;
  }
  // a pass's effect of a kind on a step (f: one effect, or {fx: 'multi', list}), or null; without: f with that kind gone
  function fxOf(f, kind) { if (!f) return null; if (f.fx === 'multi') return f.list.find(x => x.fx === kind) || null; return f.fx === kind ? f : null; }
  function fxWithout(f, kind) { if (!f) return null; if (f.fx !== 'multi') return f.fx === kind ? null : f; const l = f.list.filter(x => x.fx !== kind); return l.length > 1 ? { fx: 'multi', list: l } : l[0] || null; }
  function fxWith(f, g) { if (!f) return g; if (!g) return f; return { fx: 'multi', list: [...(f.fx === 'multi' ? f.list : [f]), ...(g.fx === 'multi' ? g.list : [g])] }; }
  // a slicer's conditions as saved (cyc steps), or undefined when no step has one
  function conds(cond, cyc) {
    if (!Array.isArray(cond)) return undefined;
    const out = Array.from({ length: cyc }, (_, s) => cleanCond(cond[s]));
    return out.some(Boolean) ? out : undefined;
  }
  const int = (v, lo, hi) => Math.max(lo, Math.min(hi, Math.round(+v) || 0));
  // the track's settings: fill every 0 (off) | 2 | 4 | 8 passes, vary -100..100, drift 0..50 (% of the cycle), the seed
  function trackOf(p) {
    return { fill: [2, 4, 8].includes(+p.fill) ? +p.fill : 0, vary: int(p.vary, -100, 100), drift: int(p.drift, 0, 50), seed: Math.max(1, Math.round(+p.pseed) || 1) };
  }
  // another layer for step s: the first of prefs (an order drawn from the seed) that sounds there, as studio.js skAlt
  // picks one that sounds, but seeded, so every pass resolves the same on the page and on the server
  function altOf(ok, count, j, s, prefs) {
    for (const q of prefs || []) if (q >= 0 && q !== j && ok(q, s)) return q;
    return -1;
  }
  // one step's condition on pass k, knowing nothing of layers (a drum rack's pads can use it as the slicer does): c
  // (cleanCond's), seed, k, key (the step, or any whole number naming one: its draws are its own), fill (the track's
  // Fill every, 0 off). -> {plays: whether it plays this pass (its passes, then its chance), fx: its effect this pass
  // when it plays, or null}
  function stepPass(c, seed, k, key, fill) {
    if (!c) return { plays: true, fx: null };
    const F = fill || 0, isFill = F > 0 && (((k % F) + F) % F) === F - 1;
    let plays = true;
    if (c.ab === 'fill') plays = isFill;
    else if (c.ab === 'nofill') plays = !isFill;
    else if (c.ab) plays = (((k % c.ab[1]) + c.ab[1]) % c.ab[1]) === c.ab[0] - 1;
    if (plays && c.w !== undefined && c.w < 1) plays = draw(seed, k, key, LN.chance) < c.w;
    if (plays && c.sw > 0 && abOn(c.sab, k, F) && draw(seed, k, key, LN.swap) < c.sw) plays = false;   // (Swap chop on its loops)
    if (!plays) return { plays: false, fx: null };
    const on = [];   // (each effect drawn on its own lane: the first on LN.fx, as one always was)
    fxList(c).forEach((e, i) => { if (abOn(e.ab, k, F) && (e.fw === undefined || draw(seed, k, key, i ? LN.fxk + i : LN.fx) < e.fw)) on.push(e.fx === 'reverse' ? { fx: 'reverse' } : e.fx === 'glide' ? { fx: 'glide', d: e.gd || -7 } : e.fx === 'repeat' ? { fx: 'repeat' } : e.fx === 'pitch' ? { fx: 'pitch', d: e.ps || 12 } : { fx: 'stutter', n: e.fxn || 4 }); });
    return { plays: true, fx: on.length > 1 ? { fx: 'multi', list: on } : on[0] || null };
  }
  const SCAN = 512;   // passes a kept change (vary left of 0) is looked for back
  // pass k of a slicer: V {seq, cond, layers: [{order (null: its own), em (its empty chops by chop, null: unknown)}],
  // fill, vary, drift, seed}. -> {seq: the layer each step plays this pass (-1 a rest), orders: each layer's chops this
  // pass (null: as placed), fx: each step's effect this pass (null, {fx: 'reverse'} or {fx: 'stutter', n})}.
  //  1. Drift: a density drawn within ±drift of what is placed; below it the weakest lit steps rest (the end of each
  //     run first, then by the seed), above it rests fill (in an order fixed by the seed) with a layer that sounds there
  //     (the one before, else another).
  //  2. Conditions: a step off its passes, or whose chance misses, plays another layer that sounds there (none: its
  //     own); a step that plays draws its effect.
  //  3. Vary (see THIRD_PARTY_NOTICES.md): p =
  //     (2d-1)², d = (vary+100)/200. Left of 0, a step takes a new sounding chop with chance p on a pass and keeps it
  //     (its latest change, looked for back to pass 1); right of 0 it jumps for that pass only, the jumps dealt from a
  //     shuffle of the sounding chops drawn that pass (a seeded shuffle), so +100 is a fresh shuffle every pass.
  //     Empty chops are never picked.
  function vary(V, k, alt) {
    alt = alt || altOf;
    const seq0 = V.seq || [], cyc = seq0.length, L = (V.layers || []).length, seed = V.seed || 1, layers = V.layers || [];
    const chopAt = (j, s) => { const o = layers[j] && layers[j].order; return o ? o[s] : s; };
    const ok = (j, s) => { const l = layers[j]; if (!l) return false; if (!l.em) return true; const c = chopAt(j, s); return c >= 0 && !l.em[c]; };
    const prefs = (s, first) => {
      const q = Array.from({ length: L }, (_, x) => x), d = q.map(x => draw(seed, k, s, LN.alt + x));
      q.sort((a, b) => d[a] - d[b] || a - b);
      return first !== undefined && first >= 0 ? [first, ...q] : q;
    };
    const out = seq0.map(j => Number.isInteger(j) && j >= 0 && j < L ? j : -1);
    if (V.drift > 0 && cyc) {
      const lit = [], rests = [], weak = new Array(cyc).fill(0);
      for (let s = 0; s < cyc;) {
        let e = s + 1;
        while (e < cyc && out[e] === out[s]) e++;
        for (let i = s; i < e; i++) weak[i] = out[s] >= 0 ? (i - s + 1) / (e - s) + 0.3 * draw(seed, 0, i, LN.rank) : draw(seed, 0, i, LN.rank);
        s = e;
      }
      for (let s = 0; s < cyc; s++) { if (out[s] >= 0 && ok(out[s], s)) lit.push(s); else if (out[s] < 0) rests.push(s); }
      const h = lit.length, u = draw(seed, k, 0, LN.drift);
      const target = Math.max(0, Math.min(cyc, Math.round(h + (2 * u - 1) * V.drift / 100 * cyc)));
      if (target < h) {
        lit.sort((a, b) => weak[b] - weak[a] || a - b);
        for (let i = 0; i < h - target; i++) out[lit[i]] = -1;
      } else if (target > h) {
        rests.sort((a, b) => weak[a] - weak[b] || a - b);
        let room = target - h;
        for (const s of rests) {
          if (room <= 0) break;
          const q = alt(ok, L, -1, s, prefs(s, s ? out[s - 1] : out[cyc - 1]));
          if (q >= 0) { out[s] = q; room--; }
        }
      }
    }
    const fx = new Array(cyc).fill(null), F = V.fill || 0;
    for (let s = 0; s < cyc; s++) {
      const j = out[s], c = V.cond && V.cond[s];
      if (j < 0 || !c || seq0[s] !== j) continue;   // (a condition is the placed step's: a drift's fill has none)
      const d = stepPass(c, seed, k, s, F);
      if (!d.plays) { const q = alt(ok, L, j, s, prefs(s)); if (q >= 0) out[s] = q; continue; }
      fx[s] = d.fx;
    }
    const orders = layers.map((l, j) => {
      if (!V.vary || !l) return null;
      const snd = [];
      for (let c = 0; c < cyc; c++) if (!l.em || !l.em[c]) snd.push(c);
      if (!snd.length) return null;
      const pr = (V.vary / 100) * (V.vary / 100), o = l.order ? l.order.slice() : Array.from({ length: cyc }, (_, s) => s);
      let changed = false;
      const put = (s, c) => { if (o[s] !== c) { o[s] = c; changed = true; } };
      if (V.vary < 0) {
        for (let s = 0; s < cyc; s++) {
          if (out[s] !== j) continue;
          for (let m = k; m >= 1 && m > k - SCAN; m--) if (draw(seed, m, s, LN.vary + j) < pr) { put(s, snd[Math.floor(draw(seed, m, s, LN.pick + j) * snd.length)]); break; }
        }
      } else {
        const d = snd.map(c => draw(seed, k, c, LN.perm + j)), perm = snd.map((c, i) => i).sort((a, b) => d[a] - d[b] || a - b).map(i => snd[i]);
        let i = 0;
        for (let s = 0; s < cyc; s++) if (out[s] === j && (pr >= 1 || draw(seed, k, s, LN.vary + j) < pr)) put(s, perm[i++ % perm.length]);
      }
      return changed ? o : null;
    });
    return { seq: out, orders, fx };
  }
  // pass k of a drum rack (its pads the voices: several can hit one step). R {cyc, pads: [{steps, cond (by step, or
  // null), ok (it has a sample and plays)}], fill, vary, drift, seed}. Vary and drift are the slicer's own (vary above,
  // unchanged): the rack seen as one layer whose chop at each step is the pad that leads it (the lowest hitting it; a
  // rest, the one before), its empty chops the pads that cannot play, so Vary picks another pad and Drift rests or
  // fills steps. Then each placed hit's condition (stepPass, its key pad * 1024 + step): off its passes or a missed
  // chance it rests (pads play together: there is no other layer to fall to); a stutter's repeats ride on the hit.
  // -> hits: a list a step of {j: the pad that plays, from: the pad placed there, fx}
  function rackPass(R, k) {
    const cyc = R.cyc, pads = R.pads || [], n = pads.length, seed = R.seed || 1;
    const placed = Array.from({ length: cyc }, () => []);
    pads.forEach((x, j) => { if (x && x.ok) for (const s of x.steps || []) if (s >= 0 && s < cyc && !placed[s].includes(j)) placed[s].push(j); });
    placed.forEach(a => a.sort((u, v) => u - v));
    let hits = placed.map(a => a.map(j => ({ j, from: j, fx: null })));
    if ((R.vary || R.drift) && n && n <= cyc) {
      const lead = new Array(cyc).fill(-1);
      for (let s = 0; s < cyc; s++) if (placed[s].length) lead[s] = placed[s][0];
      const first = lead.findIndex(j => j >= 0);
      if (first >= 0) for (let i = 1; i <= cyc; i++) { const s = (first + i) % cyc; if (lead[s] < 0) lead[s] = lead[(s - 1 + cyc) % cyc]; }
      const order = lead.map(j => j < 0 ? 0 : j), em = Array.from({ length: cyc }, (_, c) => !(c < n && pads[c] && pads[c].ok));
      const r = vary({ seq: placed.map(a => a.length ? 0 : -1), cond: null, layers: [{ order, em }], fill: 0, vary: R.vary || 0, drift: R.drift || 0, seed }, k);
      const o = r.orders[0] || order;
      hits = hits.map((h, s) => {
        if (r.seq[s] < 0) return [];
        if (!h.length) return [{ j: o[s], from: -1, fx: null }];
        if (o[s] === h[0].j || h.some(x => x.j === o[s])) return h;
        return [{ j: o[s], from: h[0].from, fx: null }, ...h.slice(1)];
      });
    }
    return hits.map((h, s) => h.filter(x => {
      const c = x.from >= 0 && pads[x.from].cond ? pads[x.from].cond[s] : null;
      if (!c) return true;
      const d = stepPass(c, seed, k, x.from * 1024 + s, R.fill || 0);
      x.fx = fxOf(d.fx, 'stutter');
      return d.plays;
    }));
  }
  // a pass's effects as text (the cache's key; '' for none)
  const fxSig1 = f => f.fx === 'reverse' ? 'r' : f.fx === 'glide' ? 'g' + f.d : f.fx === 'again' ? 'a' : f.fx === 'repeat' ? 'p' : f.fx === 'pitch' ? 'q' + f.d : 's' + f.n;
  const fxSig = fx => fx && fx.some(Boolean) ? fx.map(f => f ? (f.fx === 'multi' ? f.list.map(fxSig1).join('+') : fxSig1(f)) : '').join(',') : '';
  // a layer's loop (chs: its channels, one cycle) cut in an order with a pass's effects: skReorder's runs (each faded
  // out over the 4 ms before its last line and in from its first, xin seconds), a step with an effect a run of its own:
  // reversed, its chop read backwards; a stutter, the chop's first 1/n played n times, each 2 ms faded and 0.8 the last.
  function cut(chs, sr, order, xin, fx) {
    const N = chs[0].length, cyc = (order || fx).length, X = Math.max(2, Math.round(0.004 * sr)), XI = Math.max(2, Math.round(xin * sr)), XS = Math.max(2, Math.round(0.002 * sr));
    const runs = [], fxAtS = s => fx && fx[s] || null;
    for (let s = 0; s < cyc; s++) {
      const c = order ? order[s] : s;
      if (!(c >= 0)) continue;
      const l = runs[runs.length - 1], f = fxAtS(s);
      if (!f && l && !l[3] && l[0] + l[1] === s && (l[2] + l[1]) % cyc === c) l[1]++;
      else runs.push([s, 1, c, f]);
    }
    if (runs.length > 1) {
      const f = runs[0], l = runs[runs.length - 1];
      if (!f[3] && !l[3] && f[0] === 0 && l[0] + l[1] === cyc && (l[2] + l[1]) % cyc === f[2]) { runs.shift(); l[1] += f[1]; }
    }
    return chs.map(y => {
      const o = new Float32Array(N);
      for (const [s0, L, c0, f] of runs) {
        const a = Math.round(s0 * N / cyc), b = Math.round((s0 + L) * N / cyc), n = b - a, src = Math.round(c0 * N / cyc);
        const st = fxOf(f, 'stutter'), rv = !!fxOf(f, 'reverse'), m = st ? st.n || 4 : 1, seg = Math.max(1, Math.floor(n / m));   // (reversed, then stuttered)
        for (let i = 0; i < n; i++) {
          let w = 1;
          if (L < cyc) { if (i < XI) w *= (i + 0.5) / XI; if (i >= n - X) w *= (n - i - 0.5) / X; }
          let at = i;
          if (m > 1) {
            const r = Math.min(m - 1, Math.floor(i / seg)), ii = i - r * seg, end = r < m - 1 ? seg : n - r * seg;
            for (let q = 0; q < r; q++) w *= 0.8;
            if (r > 0 && ii < XS) w *= (ii + 0.5) / XS;
            if (ii >= end - XS) w *= (end - ii - 0.5) / XS;
            at = ii;
          }
          if (rv) at = n - 1 - at;
          o[(((a + i) % N) + N) % N] += y[(((src + at) % N) + N) % N] * w;
        }
      }
      return o;
    });
  }
  // how many passes the strip and the Live set render as one loop: the plays' periods and the fill's (their least
  // common multiple), 2 when a chance, vary, drift or an effect is on (and a melody's chance or alternatives), at most
  // 8; then with the melody's own length (plen steps against cyc), its period in passes too
  const gcd = (a, b) => b ? gcd(b, a % b) : a, lcm = (a, b) => a / gcd(a, b) * b;
  function passes(cond, track, cyc, pitch) {
    let P = 1, rnd = !!(track && (track.vary || track.drift));
    if (track && track.fill) P = lcm(P, track.fill);
    for (const c of cond || []) {
      if (!c) continue;
      if (Array.isArray(c.ab)) P = lcm(P, c.ab[1]);
      else if (c.ab && track && track.fill) P = lcm(P, track.fill);
      if (c.w !== undefined && c.w < 1 || c.fx || c.sw) rnd = true;
      if (Array.isArray(c.sab)) P = lcm(P, c.sab[1]); else if (c.sab && track && track.fill) P = lcm(P, track.fill);
      for (const e of fxList(c)) { if (Array.isArray(e.ab)) P = lcm(P, e.ab[1]); else if (e.ab && track && track.fill) P = lcm(P, track.fill); }   // (an effect's own plays)
    }
    for (const st of pitch || []) if (st && ((st.w !== undefined && st.w < 1) || (st.alts && st.alts.length))) rnd = true;
    if (rnd) P = lcm(P, 2);
    P = Math.min(8, P);
    const ps = Array.isArray(pitch) ? pitch.length : 0;
    return ps && ps !== cyc && cyc ? lcm(P, lcm(ps, cyc) / cyc) : P;
  }

  // ---- the Vocal Chopper (studio.js vc*; Python: mix/vchop.py chop_pass, chop_runs, chop_snap, chop_note; keep them
  // together). Its line: seq[s] the chop (a highlighted section of its material) step s plays, -1 a rest.
  // pass k of a chopper: C {seq, cond, count (its chops), fill, vary, drift, seed}. The slicer's own vary, twice and
  // unchanged: first with the chops as its layers (every one sounds anywhere), so Drift rests or fills steps with a chop,
  // a step off its passes or whose chance misses plays another chop (never silence), and a step draws its effect; then,
  // when Vary is on, the line seen as one layer whose chop at each step is the chop it plays (a rest: the one before),
  // its empty chops the numbers that are no chop, as a drum rack's pads are (rackPass), so Vary changes chops.
  // -> {seq: the chop a step plays this pass, fx: each step's effect}
  function chopPass(C, k) {
    const seq0 = (C.seq || []).map(j => Number.isInteger(j) && j >= 0 && j < (C.count | 0) ? j : -1), cyc = seq0.length, n = C.count | 0, seed = C.seed || 1;
    const layers = Array.from({ length: n }, () => ({ order: null, em: null }));
    const r = vary({ seq: seq0, cond: C.cond || null, layers, fill: C.fill || 0, vary: 0, drift: C.drift || 0, seed }, k);
    let seq = r.seq;
    if (C.vary && n) {
      const lead = seq.slice(), first = lead.findIndex(j => j >= 0), W = Math.max(cyc, n);   // (more chops than steps: the line padded with rests, so any chop can be drawn)
      if (first >= 0) for (let i = 1; i <= cyc; i++) { const s = (first + i) % cyc; if (lead[s] < 0) lead[s] = lead[(s - 1 + cyc) % cyc]; }
      const pad = a => a.concat(new Array(W - cyc).fill(-1));
      const order = pad(lead.map(j => j < 0 ? 0 : j)).map(j => j < 0 ? 0 : j), em = Array.from({ length: W }, (_, c) => c >= n);
      const v = vary({ seq: pad(seq.map(j => j >= 0 ? 0 : -1)), cond: null, layers: [{ order, em }], fill: 0, vary: C.vary, drift: 0, seed }, k);
      const o = v.orders[0];
      if (o) seq = seq.map((j, s) => j >= 0 ? o[s] : -1);
    }
    let fx = r.fx;
    if (Array.isArray(C.nst)) { fx = fx.slice(); for (let s = 1; s < cyc; s++) if (seq[s] >= 0 && seq[s - 1] === seq[s] && C.nst[s] && !fx[s]) fx[s] = { fx: 'again' }; }   // (a note that begins right after the same chop's: a hit of its own)
    return repeats({ seq, fx }, null, true);
  }
  // the repeat effect laid out on a pass (r: vary's or chopPass's {seq, orders, fx}; V: vary's input, its layers' orders;
  // held: a chopper's, a hit its run of steps, else a slicer's, a hit a step):
  // a hit whose step drew 'repeat' plays again, once, on the step right after it (after its run), only where that step
  // rests this pass (never over a note): the same layer and chop (its order there set to the hit's), its effect
  // {fx: 'again'} (a new hit: its run starts there, the first cut by it). The hit itself plays plain. (Python:
  // mix/slicetune.py skip_repeats)
  function repeats(r, V, held) {
    const fx0 = r.fx || [], cyc = r.seq.length;
    if (!fx0.some(f => fxOf(f, 'repeat'))) return r;
    const seq = r.seq.slice(), fx = fx0.slice(), orders = r.orders ? r.orders.slice() : undefined, own = new Set();
    for (let s = 0; s < cyc; s++) {
      if (!fxOf(fx0[s], 'repeat')) continue;
      fx[s] = fxWithout(fx0[s], 'repeat');   // (its other effects stay on it, and go with the repeat: it repeats the hit as it plays)
      const j = r.seq[s];
      if (!(j >= 0)) continue;
      let e = s;
      while (held && e + 1 < cyc && r.seq[e + 1] === j && !fx0[e + 1]) e++;
      const t = e + 1;
      if (t >= cyc || r.seq[t] >= 0 || seq[t] >= 0) continue;
      seq[t] = j; fx[t] = fxWith({ fx: 'again' }, fxWithout(fx0[s], 'repeat'));
      if (orders && V && V.layers && V.layers[j]) {
        if (!own.has(j)) { orders[j] = (orders[j] || V.layers[j].order || Array.from({ length: cyc }, (_, i) => i)).slice(); own.add(j); }
        orders[j][t] = orders[j][s];
      }
    }
    return orders ? { seq, orders, fx } : Object.assign({}, r, { seq, fx });
  }
  // a pass's hits: runs of one chop over consecutive steps (a held note), a step with an effect a hit of its own.
  // -> [[first step, steps, chop, its effect or null]]
  function chopRuns(seq, fx) {
    const runs = [];
    for (let s = 0; s < seq.length; s++) {
      const j = seq[s];
      if (!(j >= 0)) continue;
      const l = runs[runs.length - 1], f = fx && fx[s] || null;
      if (!f && l && (!l[3] || l[3].fx === 'again') && l[2] === j && l[0] + l[1] === s) l[1]++;   // (a multi with 'again': its own hit)   // ('again': a note's own beginning, its tail goes on)
      else runs.push([s, 1, j, f]);
    }
    return runs;
  }
  // the feel on a Step Slicer's line (Python: mix/slicetune.py skip_feel_runs): its hits are the runs of one layer
  // within the cycle, each as long as it is (its note's length) at its first step's accent (STEPGEN.feel: F.acc, a value a
  // step; F.accAmt 0..100, 50 to start). -> [[first step, steps, layer, velocity]]. No accents: no feel (a slicer saved
  // before it plays as it did)
  function feelOn(F, cyc) { return !!F && Array.isArray(F.acc) && F.acc.length === cyc; }
  function feelRuns(seq, F) {
    const cyc = seq.length, out = [];
    if (!feelOn(F, cyc)) return out;
    const A = F.acc, a = (F.accAmt == null || !Number.isFinite(+F.accAmt) ? 50 : Math.max(0, Math.min(100, +F.accAmt))) / 100;
    for (let s = 0; s < cyc; s++) {
      const j = seq[s];
      if (!(j >= 0)) continue;
      const l = out[out.length - 1];
      if (l && l[2] === j && l[0] + l[1] === s) { l[1]++; continue; }
      out.push([s, 1, j, (A[s] ? 100 + 27 * a : 100 - 60 * a) / 100]);
    }
    return out;
  }
  const SCALE = { major: [0, 2, 4, 5, 7, 9, 11], minor: [0, 2, 3, 5, 7, 8, 10] };
  // a key ('Fm', 'C#', 'Bb minor') -> {root, minor}, or null
  function keyOf(key) {
    const root = rootOf(key);
    if (root === null) return null;
    const rest = String(key).trim().replace(/^[A-Ga-g][#♯b♭]?/, '').trim().toLowerCase();
    return { root, minor: (rest === 'm' || rest.startsWith('min')) && !rest.startsWith('maj') };
  }
  // the key's note nearest v (MIDI, a float), the lower on a tie (ableton.key_tune's rule)
  function chopSnap(v, K) {
    if (!K) return v;
    const sc = SCALE[K.minor ? 'minor' : 'major'], lo = Math.floor(v) - 2;
    let best = null;
    for (let x = lo; x < lo + 6; x++) if (sc.includes(((x - K.root) % 12 + 12) % 12) && (best === null || Math.abs(x - v) < Math.abs(best - v))) best = x;
    return best === null ? v : best;
  }
  // each chop's note spread across the key (Python: mix/vchop.py chop_spread): chop j takes the scale degree ord[j % 7]
  // (root, third, fifth, then the others), else the next in that order when it would sing what the chop before sings,
  // each time the key's note of that degree nearest where it was sung (sung[j], MIDI, its song's octave), never more
  // than 6 semitones from it: no octave jumps. null for a chop with no note (or no key)
  function chopSpread(sung, K) {
    if (!K) return sung.map(() => null);
    const sc = SCALE[K.minor ? 'minor' : 'major'], ord = [0, 2, 4, 1, 3, 5, 6], out = [];
    let prev = null;
    sung.forEach((v, j) => {
      if (v === null || v === undefined || !Number.isFinite(+v)) { out.push(null); prev = null; return; }
      v = +v; let t = null;
      for (let i = 0; i < 7; i++) {
        const pc = (K.root + sc[ord[(j + i) % 7]]) % 12;
        let c = null;
        for (let x = Math.ceil(v - 6); x <= Math.floor(v + 6); x++) if (((x % 12) + 12) % 12 === pc && (c === null || Math.abs(x - v) < Math.abs(c - v))) c = x;
        if (t === null) t = c;
        if (c !== prev) { t = c; break; }
      }
      out.push(t); prev = t;
    });
    return out;
  }
  // what a hit sings: sung (the chop's own note, MIDI, or null when unpitched), mel (a melody note this pass, in
  // semitones from the key's root, or null), wheel (semitones), K (keyOf, or null), tune (on unless false).
  // Tuned (on, a key, a pitched chop): the key's note nearest (the melody's note in the chop's own register, else its
  // sung note) plus the wheel, sung by the engine (tgt). Else tape-style: shift semitones, the wheel plus the melody's
  // distance from the sung note. -> {tgt: MIDI or null, shift: semitones from the chop as it is}
  function chopNote(sung, mel, wheel, K, tune) {
    const w = Math.round(+wheel || 0);
    if (sung === null || sung === undefined || !Number.isFinite(+sung)) return { tgt: null, shift: w };
    const base = mel !== null && mel !== undefined && K ? K.root + 12 * Math.floor((sung - K.root) / 12 + 0.5) + mel : sung;
    if (tune !== false && K) { const t = chopSnap(base + w, K); return { tgt: t, shift: Math.round((t - sung) * 100) / 100 }; }
    return { tgt: null, shift: Math.round((base + w - sung) * 100) / 100 };
  }

  // the wheel on a hit that sounds tgt (MIDI, its own note: chopNote's, or null): the semitones it bends it by, live.
  // Tuned (on, a key, a note): from the key's note to the key's note, the nearest to tgt plus the wheel, never between;
  // else the wheel's whole semitones (Python: mix/vchop.py chop_bend)
  function chopBend(tgt, wheel, K, tune) {
    const w = Number.isFinite(+wheel) ? +wheel : 0;
    if (tune !== false && K && tgt !== null && tgt !== undefined && Number.isFinite(+tgt)) return chopSnap(+tgt + w, K) - +tgt;
    return Math.round(w);
  }

  // the glide effect on a hit sounding tgt: its staircase to the note d semitones away, a step at a time (Tune
  // steps everything: with Tune on, every note of the key between, landing on the key's note nearest tgt + d; off, every
  // semitone). -> its steps after the first, semitones from tgt (Python: mix/vchop.py chop_glide)
  function chopGlide(tgt, d, K, tune) {
    const n = Math.round(+d) || 0, sg = Math.sign(n), out = [];
    if (!n) return out;
    if (tune !== false && K && tgt !== null && tgt !== undefined && Number.isFinite(+tgt)) {
      const t0 = +tgt, end = chopSnap(t0 + n, K), sc = SCALE[K.minor ? 'minor' : 'major'];
      for (let x = Math.round(t0) + sg; sg > 0 ? x <= end : x >= end; x += sg) if (sc.includes(((x - K.root) % 12 + 12) % 12)) out.push(x - t0);
      return out;
    }
    for (let i = 1; i <= Math.abs(n); i++) out.push(sg * i);
    return out;
  }

  const API = { F, MAXC, XR, GMAX, slopes, rng, passSeed, cleanNote, cleanStep, clean, resize, restep, pick, resolve, resolveAt, win, sig, anchor, rootOf, prep, detAt, reorder, fxAt, ratios, plan, marks, bake, midiOf,
    fold, chopReg, LN, draw, PLAYS, cleanCond, conds, trackOf, altOf, stepPass, rackPass, vary, fxSig, cut, passes, chopPass, chopRuns, repeats, fxList, cleanFx, fxKey, cleanLoopAb, fxOf, fxWithout, fxWith, keyOf, chopSnap, chopNote, chopSpread, feelOn, feelRuns, chopBend, chopGlide };
  G.SLICETUNE = API;

  // ---- as a Worker: {type:'buf', key, chs, sr, m, hop} keeps a layer's audio (its chops cut in) and contour;
  // {type:'bake', job, key, res, mode, delay} answers {job, key, chs} (or {job, key, missing: true} when the audio is gone)
  if (typeof WorkerGlobalScope !== 'undefined' && G instanceof WorkerGlobalScope) {
    const bufs = new Map();
    G.onmessage = e => {
      const q = e.data;
      if (q.type === 'buf') {
        bufs.delete(q.key);
        bufs.set(q.key, q);
        while (bufs.size > 16) bufs.delete(bufs.keys().next().value);
        return;
      }
      if (q.type !== 'bake') return;
      const run = () => {
        const b = bufs.get(q.key);
        if (!b) { G.postMessage({ job: q.job, key: q.key, missing: true }); return; }
        const t = Date.now(), chs = bake(b.chs, b.sr, b.m, b.hop, q.res, q.mode);
        G.postMessage({ job: q.job, key: q.key, chs, ms: Date.now() - t }, chs.map(c => c.buffer));
      };
      if (q.delay > 0) setTimeout(run, q.delay); else run();
    };
  }
})(typeof self !== 'undefined' ? self : this);
