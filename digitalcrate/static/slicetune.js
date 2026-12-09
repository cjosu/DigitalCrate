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
  function resolve(steps, seed, cyc, pass, anchor) {
    steps = clean(steps, cyc);
    if (!steps || !num(anchor)) return null;
    const out = resolveOne(steps, seed, cyc, pass, anchor);
    if (!out.tgt.some(t => t !== null)) return null;
    if (out.tgt[0] === null || !(out.glide[0] > 0)) { out.prev = null; return out; }
    const last = resolveOne(steps, seed, cyc, pass - 1, anchor, null).tgt[cyc - 1];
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
  function prep(hz) {
    const n = hz.length, a = new Float64Array(n);
    for (let i = 0; i < n; i++) a[i] = hz[i] > 0 ? midiOf(hz[i]) : NaN;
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
  function reorder(m, hop, sr, N, order) {
    if (!order) return m;
    const cyc = order.length, hs = hop * sr, n = Math.ceil(N / hs) + 1, out = new Float64Array(n);
    for (let i = 0; i < n; i++) {
      const x = Math.min(N - 1, i * hs), s = Math.min(cyc - 1, Math.floor(x * cyc / N)), c = order[s];
      out[i] = c < 0 ? NaN : detAt(m, (Math.round(c * N / cyc) + x - Math.round(s * N / cyc)) / hs);
    }
    return out;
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
      for (let n = a; n < b; n++) {
        const d = detAt(m, n / hs);
        if (Number.isNaN(d)) continue;
        const x = (n - a) / (b - a);
        let tg = T, w = 1;
        if (g > 0 && x < g) { const u = x / g; if (prev !== null && prev !== undefined) tg = prev + (T - prev) * u; else w = u; }
        const c = Math.max(-MAXC, Math.min(MAXC, w * (tg - d)));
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

  const API = { F, MAXC, XR, GMAX, slopes, rng, passSeed, cleanNote, cleanStep, clean, resize, restep, pick, resolve, sig, anchor, rootOf, prep, detAt, reorder, ratios, plan, marks, bake, midiOf };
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
