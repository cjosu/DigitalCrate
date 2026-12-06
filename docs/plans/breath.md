# Plan: Breath, slow obscuring effects in Mashup

Status: built (browser, strip, server shadow, Live export in the strip and arrangement layouts); not yet listened to
in the app, and the Live mapping not yet checked by a bounce. It builds on the mixer's effects and the play strip
([blend.md](blend.md)) and on the Live export ([mashup-ableton.md](mashup-ableton.md)).

## The idea

Some tracks of a mashup drift very slowly away and come back: a voice sinks into a dark hall, passes behind a wall,
narrows and wanders in the stereo field, and a smooth stretched shadow of it swells underneath. Each effect moves
between fully dry and partly wet over minutes, never faster than 2% of its range a second.

The hard part is not the effects but restraint. One conductor for the whole mix decides when each track breathes, so
only one or two things are deep at any moment, the voices rather than the low anchors, and the mix is dry where you
want it heard bare.

It comes from an offline prototype on one long mashup. What worked there, by ear, and what it changed here:

- A dark convolution hall with a soft 90 ms onset hides consonants without any spectral processing. Kept as Submerge.
- A high shelf and a small level drop linked to the hall reads as "further away". Kept, linked one to one.
- Slow sums of incommensurate sines (periods of one to four minutes) give motion that never repeats. Kept.
- The deeper variant was preferred, but a loudness make-up gain lifted an untouched drone, whose own wobble then
  came forward. **There is no make-up gain here**: the mix gets slightly quieter where tracks breathe deep. Anchors
  instead recede a little with everything else (below).
- A pad ensemble (chorus) risked beating. There is no chorus or ensemble here.

## What you see

**On the mix (the top bar):** `Breath off` / `Breath on`. When on: a depth slider (80% to begin with), a die for
other weather (a new seed: the same effects breathing at other times), the snapshot letters to clear at (only with two
or more snapshots; none chosen means the last one), `+1 min` (moves the mixer's breath clock on a minute, to hear it
without waiting; not saved) and a readout of what is breathing now (`vocals 42% · other 18%`, or `dry`).

**On each track** (once breath is on for the mix; until then the rows are exactly as before): a small `Breath`
device at the end of its effects row, lit when the track has effects, with a meter of how deep it is now (its
tooltip names the effects). Clicking it opens a menu with the five effects as checkboxes, a depth slider for
the track (100%) and `default`, which goes back to what that kind of track gets. That is all: no rates, no shapes.

| Kind of track | By default | Weight in the budget |
| --- | --- | --- |
| Vocals | Submerge, wall, space, shadow | 1.0 |
| Vocal one-shot | Submerge, wall, space | 0.85 |
| Other, pad, one-shot | Submerge, space | 0.6 |
| Tops | Submerge | 0.4 |
| Bass, drums, drum rack (the anchors) | Submerge, a little (12% of a voice's), following the whole mix | outside the budget |

Vowel drift is never on by default. A resonant peak turns a voice's own vibrato into a level wobble (FM to AM), which
would bring forward exactly what should recede. It is there for a track you choose it for.

## The conductor

Everything is a function of one clock in seconds and the mix's settings: `on`, `depth`, `seed`, `clear`, and per
track `fx` and `depth`. Nothing is random at play time, so the page, the strip and the Live set agree. The page
(`BREATH.conduct` in studio.js) and the server (`mix/breath.py conduct`) are the same arithmetic, number for number;
a browser test compares them.

On a 1 s grid, for each track:

1. **Desire.** Three slow sines (periods 90 to 280 s, the slowest loudest), seeded by the mix's seed and the slot id,
   then `smoothstep((x + 0.3) / 0.9)`: dry about a third of the time, fully wanting now and then. Times the kind's
   weight.
2. **Budget.** The desires of all tracks are summed; if the sum passes 1.25 (one track fully deep plus a quarter),
   every one is scaled down by the same factor. With the curves' contrast this keeps it to one deep track most of
   the time, rarely two, never three (checked over many seeds).
3. **Envelope.** Dry for the first 8 s, then a 60 s S-curve in. Before each clear point it goes down to dry over 45 s,
   stays dry for that snapshot's hold, and comes back over 60 s.
4. **Each effect's share.** Each of the track's effects has its own two slow sines (90 to 240 s) with the slowest's
   phase spread evenly between them (`2πj/n`), so a track's effects take turns rather than all moving together:
   `0.15 + 0.85 × smoothstep(...)`.
5. **Rate limit.** Each effect's curve is slew-limited to 0.02 a second, starting at 0, then scaled by the mix's
   depth and the track's.

An anchor (bass, drums, a rack) has no desire of its own: it follows how deep the whole mix is breathing
(`min(1, budgeted sum / 1.25)`), at 12% of a voice's depth, outside the budget. At the default depth that is at most
about 6% Submerge wet and 0.9 dB of shelf: it recedes slightly with everything else and stays an anchor. Turning it
off is one checkbox on the track.

The settings each curve `q` (0..1) drives:

| Effect | At q | Full depth (q = 1) |
| --- | --- | --- |
| Submerge | equal-power dry/wet `0.6 q`; 1 kHz high shelf `-9 q` dB; level `-2.5 q` dB | 60% wet, -9 dB shelf |
| Through a wall | 12 dB/oct low-pass, Q 0.6, falling evenly in octaves from 30 kHz (parked) to 1.5 kHz at q = 0.6, never below 1.1 kHz; 350 Hz bell `+1 q` dB; level `-1 q` dB | 1.1 kHz |
| Vowel drift | three bells, Q 2, `+4.5 q`, `+3.5 q`, `+2.5 q` dB, at the formants of a vowel drifting u o a e i (its own 200 to 400 s sines) | |
| Space drift | width `1 - 0.5 q (0.6 + 0.4 y1)`, balance `0.35 q y2` (y1, y2: their own 70 to 200 s sines) | width 50%, balance ±0.35 |
| Shadow | its gain `0.5 q` | -6 dB under the part |

The wall's mapping is the use case it was tuned for: a lead vocal chop that slowly drifts behind a wall, as if into
a forest. At the default depth a voice's deepest is about 1.5 to 2 kHz, reached on swells of a minute or more;
everything stays above 1.1 kHz, so it never turns to mud.

### Which clock

- **The mixer:** seconds since ▶ play (plus `+1 min` steps). It starts dry every time you press play. Snapshots
  switched in the mixer don't touch it, and clear points don't apply (the mixer has no timeline).
- **The play strip:** the run's own time, as auto plays it once through (each snapshot held `autoHold` bars, each
  transition its own bars, as `mix/strip.py strip_plan`). On auto it runs exactly with the audio clock. By hand, the
  master scrubs the transition (the clock is the transition's start plus the master's share of its bars), and a held
  snapshot's time runs on while it plays, up to its hold. A jump glides over about a second.
- **The Live set:** the same run, in beats from bar 1 (strip layout), or the snapshots end to end (arrangement).

So curves belong to the mix and its run, not to snapshots. A snapshot does not store or recall breath, and the strip
uses every slot that appears in any snapshot as its tracks (the budget is shared among them), where the mixer uses
the slots it has now. Clear points name snapshots because those are the moments you build the strip around.

## The effects in the browser

A chain (BLEND.mkChain) has a `core` node after its input; breath inserts a stage between the two when a track has
effects, and takes it out four seconds after it has gone back to neutral. Order:

1. High shelf 1 kHz (Submerge's distance), peaking 350 Hz (the wall's body), low-pass (the wall), three peaking
   filters (the vowel). All native biquads.
2. Submerge: the dry `cos(wet × π/2)` and a ConvolverNode with the dark hall `sin(wet × π/2)`, summed. One convolver
   per breathing track with Submerge (one shared hall bus would bypass the track's own EQ and delay, as Live won't).
3. Space: a 2 × 2 gain matrix (mid/side width, then balance as `min(1, 1 ∓ balance)` per side).
4. Level.

Then the track's own EQ, harmonics, ducks, fader and sends, as before. The shadow plays into the chain's input (in
the strip, into the blend's input, so it fades with its part).

Every parameter is set with `setTargetAtTime` (time constant 0.25 s; 1.2 s after a jump) from a 200 ms tick, never
stepped. The parameters that move are gains (no zipper possible) and biquad frequencies and gains moving at most a
few percent a second, which Web Audio recomputes per block without audible steps at these rates. The hall is fixed
(no modulation), so its tail cannot warble.

**The dark hall** (`BREATH.hallIR` and `mix/breath.hall_ir`, the same recipe and the same numbers): Gaussian-ish noise
(four LCG uniforms summed, as the mixer's own reverb) in four bands, split by one-pole low-passes at 250 Hz, 1 kHz
and 3 kHz, decaying in 6.0, 5.0, 3.2 and 1.6 s; a 90 ms soft onset and 30 ms pre-delay; two one-pole low-passes at
5.5 kHz and two high-passes at 90 Hz; left and right different noise; the last 0.5 s faded; unit energy per side.

**The shadow** is made on the server (`api/stems/shadow`, `mix/breath.shadow_render`), cached beside the part's own
render. It is paulstretch, done carefully: the part read round its loop, 0.74 s Hann windows (2^15 samples at
44.1 kHz) at 4x overlap, every frame's magnitudes kept (smoothed with its neighbors) and its phases random but the same
on both sides, written round its own loop so the end meets the start; then low-passed at 6 kHz, high-passed at
100 Hz and matched to the part's RMS. The stretch is `round(90 s / the part's length)` clamped to 8..50 times, so the
wash is about 90 s long and loops without a seam. Its random phases are seeded, so it is the same file every time.
A source's tremolo or chopping is smeared away by the long windows. Rubber Band was not used: at 8 to 50 times it
turns grainy, which a phase-randomized spectral stretch with long windows does not.

Only stem parts have a shadow. A one-shot, pad or rack track has no render to stretch here.

## On the server

The server renders only the shadow. The mixer has no server bounce, and the Live export's "rendered" effects mode
renders each clip once, so a curve over the whole run cannot be in it: with effects rendered or dry, breath is left
out and the result says so.

## In Live

With effects "live" and the **strip** layout (also **arrangement** and **both**, the snapshots end to end on the same
clock), every breathing track gets, after its Blend (and fades) and before the mixer's own effects:

| Device | Set | Automated |
| --- | --- | --- |
| EQ Eight "Breath EQ" | bands as the effects need: vowel bells (mode 3, Q 2), the body bell 350 Hz (Q 0.8), the wall's high cut 12 dB (mode 6, Q 0.6), the 1 kHz high shelf (mode 5, Q 0.71) | each band's Freq and Gain that moves (the wall's cutoff clamped to 22 kHz) |
| Hybrid Reverb "Submerge" | convolution only, the dark hall as `Submerge hall.wav` in the parts, its EQ off | Dry/Wet |
| Utility "Breath" | | Gain (the level times the reverb's make-up), Stereo Width, Balance |

Submerge's Dry/Wet: the page's dry/wet is equal power; Hybrid's measured curve plays the dry at `cos(π/2 s)` and the
hall at `0.708 sin(π/2 s)` with `s = sin²(knob π/2)` (als.HR_WET). So the knob is set for the wanted hall-to-dry ratio
`tan θ` (`als.reverb_wet`) and the Utility after it turns the dry back to `cos θ`: the same dry and wet as the page.

A slot with a shadow gets a **Shadow** track right after it: its wash as clips where the part plays (in phase with
the page's clock), a Utility "Shadow" first whose Gain is the shadow's curve times the part's blend, then the same
breath devices and automation as the track. In the page the shadow goes through the track's own EQ and sends too; in
Live it does not (a track can't play into another track's devices).

Breakpoints every 2 s, flat stretches thinned. Session scenes have no timeline: no breath there (the result's note
says so). The result has `breath: {tracks, shadows, note}`.

### Calibration plan

As for the strip's export (`livecal.py`): a set of tests to bounce once in Live and analyze.

1. Hybrid Reverb with `Submerge hall.wav` at Dry/Wet 10, 25, 50, 75%: check that the dry and the hall come out at
   `reverb_wet`'s numbers for this file (they were measured with the mixer's own response; this file's level is 1).
2. EQ Eight's high cut 12 dB at Q 0.6 at 1.5, 3 and 8 kHz against the page's lowpass at `Q = 20 log10 0.6` dB: the
   page's Q is in dB for lowpass, Live's is plain; expect within 0.2 dB.
3. EQ Eight bells at Q 2 and the 1 kHz shelf: as the mixer EQ's measurement (already within 0.1 dB at its settings).
4. Utility Stereo Width 50% and Balance ±0.35 on a test with different left and right: confirm the width is mid/side
   (as the page's matrix) and the balance law (the page assumes the far side down linearly, the near side whole).
5. One track with every lane automated over 2 minutes, bounced, against the page's render of the same curves
   (`livecal.analyze_strip` already compares a bounce bar by bar): checks that Live's automation interpolates linearly
   between the breakpoints as assumed.

The mapping is then corrected from the numbers, not by ear.

## What is stored

In the mixer's saved state, beside `snaps` and `trans`:

```
breath: { on, depth (0..1, 0.8), seed (1), clear: [letters] | absent (the last snapshot),
          tracks: { slot: { fx: [effects] | absent (the kind's default), depth (0..1, 1) } } }
```

It is saved only once breath was ever touched, so an older mix, or one that never breathed, saves and compares
(the unsaved-changes signature) exactly as before. Off by default.

## Words on the screen

| Where | Text |
| --- | --- |
| top bar | `Breath off` / `Breath on`, the depth slider, 🎲 (`other weather`), the clear-at letters, `+1 min`, the readout (`dry`, `stopped`, `vocals 42%`) |
| track | `Breath` (its tooltip: the effects, or `none`) |
| track menu | `Submerge`, `Through a wall`, `Vowel drift`, `Space drift`, `Shadow`, `depth`, `default` |

## Left for later

Tape warmth and wow (gentle saturation and 2 to 4 cents of slow pitch drift) and a frozen halo (an occasional
reverb freeze of a voice's tail fading over 20 to 40 s): both need care not to sound like effects, and both would
need a pitch-moving or freezing device in Live that matches. A bounce of the mixer with breath. Shadows of one-shot
and pad tracks. Running the calibration set above.
