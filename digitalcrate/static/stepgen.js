// A step pattern generator for any line of steps that hops between voices: a Step Slicer's layers, a drum rack's
// pads. One voice a step (or a rest), a home voice and a density over a fixed rank of the steps, so a
// pattern has a motif, repeats and a hierarchy instead of a scatter. Every draw comes from the seed: the same seed and
// the same input give the same pattern. Loaded by studio.js as window.STEPGEN (and usable in a worker or jsc).
//
// STEPGEN.generate({voices, steps, res, density, run, seed, ok, onsets}) -> {seq, rank, lay}
//   voices: how many; steps: the cycle's steps; res: steps a bar (16 by default; steps / res bars); density: the share
//   of the cycle that sounds (0..1); run: [shortest, longest] steps a run stays on one voice; seed: an integer;
//   ok(v, s): whether voice v sounds at step s (a slicer: not on a silent chop; default: always); onsets: per voice, an
//   array of booleans by step, true where that voice's sound starts there (a syllable, a hit), or null.
//   seq: the voice a step, -1 a rest; rank: each step's place in the pattern's order of what matters most (0 first);
//   lay: the voice a step at full density (-1 where no voice sounds).
// STEPGEN.pattern(same input) -> {lay, rank, order, seed}: the full pattern (order: its sounding steps, most important
//   first). STEPGEN.nest(seq, pat, density, ok, voices) -> seq: the density applied to a sequence on that pattern,
//   nested (down then up gives the same steps back); steps changed by hand stay where they can.
//
// The pattern:
// - a home voice (the one that sounds on most steps) and a one-bar motif: runs of run[0]..run[1] steps that start on
//   where a voice has an onset (no place of the bar is stronger than another: the steps are drawn at random); each run a voice of its own
//   (the first generation: one with an onset there eight times as likely), then a share of them sent home (the second
//   generation: HOME of them, half as often where home has no onset, never into a long cluster);
// - the sound changes more often than it stays (Colin: "a slight probabilistic preference for changing the sound"):
//   the voice just left weighs STAY of another's (two voices and a run of 1: it stays one time in three, never none),
//   halved again for each run it has already stayed;
// - over longer cycles a phrase: A A' (2 bars), A A' A B (4), A A' A B A A' A B' (8, and so on), A' and B' the motif
//   with two runs on other voices, B a second motif from the same home, the last bar ending in a fill (its last beat a
//   step at a time across the voices);
// - a fixed rank for the density: each step's place of the bar drawn at random, any 16th as likely as the downbeat,
//   the same at the same place of every bar; the density keeps the top of it;
// - a step whose voice does not sound there goes to another that does (the one before it down-weighted), else rests.
(function (G) {
  'use strict';
  const HOME = 0.4, STAY = 0.5;
  // a slight human lean, measured from a played percussion part (32 bars): how often each 16th of the bar is hit (PLACE)
  // and how hard (PUSH, of 127). LEAN of the draw follows them, the rest is an even draw: a place the player hit
  // often tends to stay as the density drops, a place played hard tends to take an accent; never more than a lean
  const PLACE = [0.69, 0.5, 0.75, 0.66, 0.88, 0.31, 0.75, 0.59, 0.72, 0.44, 1, 0.44, 0.81, 0.66, 0.62, 0.44];
  const PUSH = [0.79, 0.74, 0.8, 0.77, 0.77, 0.62, 0.72, 0.86, 0.77, 0.8, 0.83, 0.85, 0.56, 0.68, 0.85, 0.94];
  const LEAN = 0.6;
  const mean = a => a.reduce((x, y) => x + y, 0) / a.length;
  // a weighted draw's key (Efraimidis-Spirakis: u^(1/w), larger first), w leaned LEAN of the way to the table's value at the
  // 16th that place s of an R-step bar falls on
  const leanKey = (u, tab, s, R) => Math.pow(u, 1 / (1 - LEAN + LEAN * tab[Math.floor((s % R) * 16 / R) % 16] / mean(tab)));
  const stay = k => STAY * Math.pow(0.5, Math.max(0, k - 1));
  function rng(seed) {
    let a = (seed >>> 0) || 1;
    return () => { a = (a + 0x6D2B79F5) >>> 0; let t = a; t = Math.imul(t ^ (t >>> 15), t | 1); t ^= t + Math.imul(t ^ (t >>> 7), t | 61); return ((t ^ (t >>> 14)) >>> 0) / 4294967296; };
  }
  // a draw by weight, r in [0, 1); -1 when nothing weighs
  function pickW(w, r) {
    const t = w.reduce((a, x) => a + x, 0); if (!(t > 0)) return -1;
    let x = r * t; for (let i = 0; i < w.length; i++) { x -= w[i]; if (x < 0) return i; } return w.length - 1;
  }
  const runOf = r => { const a = Array.isArray(r) ? r : [1, 3], lo = Math.max(1, Math.min(64, Math.round(+a[0]) || 1)); return [lo, Math.max(lo, Math.min(64, Math.round(+a[1]) || lo))]; };

  function pattern(o) {
    const V = Math.max(0, o.voices | 0), cyc = Math.max(1, o.steps | 0), R = Math.max(1, Math.min(cyc, o.res | 0 || 16)), n = Math.max(1, Math.round(cyc / R));
    const ok = o.ok || (() => true), on = o.onsets || [], seed = o.seed | 0 || 1, rnd = rng(seed), [lo, hi] = runOf(o.run);
    const lay = new Array(cyc).fill(-1), rank = new Array(cyc).fill(cyc);
    if (!V) return { lay, rank, order: [], seed };
    const snd = (j, s) => { let k = 0; for (let b = 0; b < n; b++) if (b * R + s < cyc && ok(j, b * R + s)) k++; return k / n; };
    const ons = (j, s) => { const a = on[j]; if (!a) return 0; let k = 0; for (let b = 0; b < n; b++) if (a[b * R + s]) k++; return k / n; };
    const pick = w => pickW(w, rnd());
    let home = 0, most = -1;
    for (let j = 0; j < V; j++) { let k = 0; for (let s = 0; s < cyc; s++) if (ok(j, s)) k++; if (k > most) { most = k; home = j; } }
    const voiceAt = (s, not, prev, k) => pick(Array.from({ length: V }, (_, j) => j === not ? 0 : snd(j, s) * (1 + 7 * ons(j, s)) * (j === prev ? stay(k) : 1) + 0.001));
    const streak = (runs, i) => { let k = 0; for (let q = i; q >= 0 && runs[q][2] === runs[i][2]; q--) k++; return k; };
    const anyOn = s => { for (let j = 0; j < V; j++) if (ons(j, s) > 0) return true; return false; };
    const motif = () => {
      const runs = []; let s = 0;
      while (s < R) {
        const w = [], ls = [];
        for (let len = lo; len <= hi; len++) { const e = s + len; ls.push(Math.min(len, R - s)); if (e >= R) { w.push(4); break; } w.push(anyOn(e) ? 4 : 1); }
        const len = ls[Math.max(0, pick(w))], i = runs.length - 1;
        runs.push([s, len, voiceAt(s, -1, i >= 0 ? runs[i][2] : -1, i >= 0 ? streak(runs, i) : 0)]); s += len;
      }
      runs.forEach((r, i) => {
        const pv = i ? runs[i - 1][2] : -1;
        if (r[2] !== home && snd(home, r[0]) > 0 && rnd() < HOME * (ons(home, r[0]) > 0 ? 1 : 0.5) * (pv === home ? stay(streak(runs, i - 1)) : 1) * (runs[i + 1] && runs[i + 1][2] === home ? STAY : 1)) r[2] = home;
      });
      return runs;
    };
    const vary = (m, k) => { const v = m.map(r => r.slice()); for (let i = 0; i < k && v.length > 1; i++) { const r = v[Math.floor(rnd() * v.length)], j = voiceAt(r[0], r[2], -1, 0); if (j >= 0) r[2] = j; } return v; };
    const fill = m => {
      const cut = Math.round(R * 3 / 4), st = Math.max(1, R / 16), f = m.filter(r => r[0] < cut).map(r => r.slice()), last = f[f.length - 1];
      if (last && last[0] + last[1] > cut) last[1] = cut - last[0];
      for (let s = cut, prev = last ? last[2] : -1, k = 1; s < R; s += st) { const j = voiceAt(s, -1, prev, k); f.push([s, Math.min(st, R - s), j < 0 ? prev : j]); k = j === prev ? k + 1 : 1; prev = j < 0 ? prev : j; }
      return f;
    };
    const A = motif(), A2 = vary(A, 2), B = n >= 4 ? motif() : null, B2 = B ? vary(B, 2) : null;
    const bars = Array.from({ length: n }, (_, b) => { const q = b % 4, g = Math.floor(b / 4), m = n === 1 ? A : q === 1 ? A2 : q === 3 ? (g % 2 ? B2 : B) : A; return b === n - 1 && n > 1 ? fill(m) : m; });
    const tie = Array.from({ length: R }, (_, s) => -leanKey(rnd(), PLACE, s, R)), alt = Array.from({ length: R }, () => rnd()), steps = [];   // (a place of the bar: the same in every bar)
    bars.forEach((m, b) => m.forEach(([s, len, j]) => {
      for (let i = 0; i < len; i++) {
        const t = b * R + s + i; if (t >= cyc) break;
        steps.push({ t, b, key: tie[s + i] });
        if (j >= 0 && ok(j, t)) { lay[t] = j; continue; }
        const pv = s + i ? lay[t - 1] : -1;
        lay[t] = pickW(Array.from({ length: V }, (_, q) => q !== j && ok(q, t) ? (q === pv ? STAY : 1) : 0), alt[s + i]);
      }
    }));
    steps.sort((x, y) => x.key - y.key || x.b - y.b);
    const order = [];
    steps.forEach((x, r0) => { rank[x.t] = r0; if (lay[x.t] >= 0) order.push(x.t); });
    return { lay, rank, order, seed };
  }

  function nest(seq, pat, density, ok, voices) {
    const out = seq.slice(), cyc = out.length, V = voices | 0, rk = pat.rank, target = Math.round(Math.max(0, Math.min(1, +density || 0)) * cyc);
    ok = ok || (() => true);
    const lit = []; for (let s = 0; s < cyc; s++) if (out[s] >= 0 && ok(out[s], s)) lit.push(s);
    let h = lit.length;
    if (h > target) {
      if (lit.every(s => out[s] === pat.lay[s])) { lit.sort((a, b) => rk[b] - rk[a] || b - a); for (const s of lit) { if (h <= target) break; out[s] = -1; h--; } return out; }
      // (steps changed by hand since: whole runs of the sequence go, the weakest place first, each cut at its end)
      const runs = []; for (let s = 0; s < cyc; s++) { const l = runs[runs.length - 1]; if (out[s] < 0) continue; if (l && l[0] + l[1] === s && l[2] === out[s]) l[1]++; else runs.push([s, 1, out[s]]); }
      runs.sort((x, y) => rk[y[0]] - rk[x[0]] || y[0] - x[0]);
      for (const [a, len] of runs) { if (h <= target) break; for (let s = a + len - 1; s >= a && h > target; s--) if (ok(out[s], s)) { out[s] = -1; h--; } }
      return out;
    }
    for (const t of pat.order) { if (h >= target) break; if (out[t] < 0 && ok(pat.lay[t], t)) { out[t] = pat.lay[t]; h++; } }
    if (h < target && V) {   // (the pattern's own are in: rests take another voice that sounds there, in rank order, its neighbours down-weighted)
      const rnd = rng((pat.seed ^ 0x9E3779B9) >>> 0), all = Array.from({ length: cyc }, (_, s) => s).sort((a, b) => rk[a] - rk[b]);
      for (const t of all) {
        if (h >= target) break; if (out[t] >= 0) continue;
        const v = pickW(Array.from({ length: V }, (_, q) => ok(q, t) ? (q === out[t - 1] || q === out[(t + 1) % cyc] ? STAY : 1) : 0), rnd());
        if (v >= 0) { out[t] = v; h++; }
      }
    }
    return out;
  }

  function generate(o) {
    const pat = pattern(o), seq = nest(new Array(Math.max(1, o.steps | 0)).fill(-1), pat, o.density == null ? 1 : o.density, o.ok, o.voices);
    return { seq, rank: pat.rank, lay: pat.lay };
  }

  // the feel, a step at a time and fixed by the seed (each step's own draw, so the density keeps it as it keeps the
  // steps): acc, accented or not (a third of the cycle's steps, the ones the seed puts lowest). A hit sounds as long as
  // its note (the run of steps it holds) and on its own note: its length is the pattern's.
  // feel({steps, seed, res}) -> {acc: [0|1]}
  function feel(o) {
    const cyc = Math.max(1, o.steps | 0), r = rng(((o.seed | 0) ^ 0x5BD1E995) >>> 0), acc = new Array(cyc).fill(0), ua = [];
    const R = Math.max(1, o.res | 0 || 16);
    for (let s = 0; s < cyc; s++) ua.push(-leanKey(r(), PUSH, s, R));   // (the places played hard lean to the accents)
    Array.from({ length: cyc }, (_, s) => s).sort((a, b) => ua[a] - ua[b] || a - b).slice(0, Math.round(cyc / 3)).forEach(s => { acc[s] = 1; });
    return { acc };
  }

  G.STEPGEN = { generate, pattern, nest, feel, rng, pickW, HOME, STAY, stay, PLACE, PUSH, LEAN, v: 1 };
})(typeof self !== 'undefined' ? self : this);
