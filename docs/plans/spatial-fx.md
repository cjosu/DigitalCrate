# Plan: Spatial FX, slow obscuring effects in Mashup

Naming: on the page the feature is **Spatial FX** and its slow movement across the mix is **spatial modulation**
(the top bar's `Modulate` switch). It was called Breath, and the code, the saved state (`breath`, `v: 2`), the CSS
classes and data attributes, and `mix/breath.py` keep that name, so older mixes load unchanged. Below, "breathing"
is the conductor's word for modulating.

Status: built (browser, strip, server shadow, Live export); the effects are per-track knobs, and breathing is an
option for the whole mix. Not yet listened to in the app, and the Live mapping not yet checked by a bounce. It builds on the mixer's effects and the play strip
([blend.md](blend.md)) and on the Live export ([mashup-ableton.md](mashup-ableton.md)).

## The idea

Slow obscuring effects on a mashup's tracks: a voice under a dark hall, further away, behind a wall, narrower, with
soft vowel peaks, or with a smooth stretched shadow of it underneath. Each is a knob on the track, set by hand like
its reverb or delay, neutral until you set it.

Then, optionally, the mix **modulates** (it breathes): the tracks drift very slowly away and come back, each knob moving between
dry and where you set it over minutes, never faster than 2% of its setting a second (by default; the
speed, density, and each track's amount, speed, priority and moving knobs are yours to set, within gentle limits). The hard part is not the effects
but restraint. One conductor for the whole mix decides when each track breathes, so only one or two things are deep
at any moment, the voices rather than the low anchors, and the mix is dry where you want it heard bare.

At first Spatial FX (then Breath) was one switch for the whole mix that turned every track's effects on by its kind. It is now the
knobs, so each effect is something you set rather than something switched on wholesale; the conductor modulates your
settings instead of replacing them.

It comes from an offline prototype on one long mashup. What worked there, by ear, and what it changed here:

- A dark convolution hall with a soft 90 ms onset hides consonants without any spectral processing. Kept as Hall.
- A high shelf and a small level drop linked to the hall reads as "further away". Kept as Distance, a knob of its
  own that breathes with Hall.
- Slow sums of incommensurate sines (periods of one to four minutes) give motion that never repeats. Kept.
- The deeper variant was preferred, but a loudness make-up gain lifted an untouched drone, whose own wobble then
  came forward. **There is no make-up gain here**: the mix gets slightly quieter where tracks breathe deep. Anchors
  instead recede a little with everything else (below).
- A pad ensemble (chorus) risked beating. There is no chorus or ensemble here.

## What you see

**On each track:** a `Spatial FX` device in its effects row, beside Reverb, lit when a knob is set, with a meter of how far
it breathes now. Clicking it opens its knobs, each a number like the track's reverb (drag, type, double-click to
reset), all neutral to begin with:

| Knob | Range | At 100% | Neutral |
| --- | --- | --- | --- |
| Hall | 0..100% | the whole sound under the hall (equal power: dry `cos`, hall `sin`) | 0% |
| Distance | 0..100% | the 1 kHz high shelf at -9 dB, the level -2.5 dB | 0% |
| Wall | 0..100%, shown as the cutoff | the low-pass's curve at 1: 1.5 kHz at 60%, 1.1 kHz from about 66% on (past that a touch more body and less level) | off |
| Width | 0..100% | the track as it is (0%: mono) | 100% |
| Vowel | 0..100% | bells +4.5, +3.5, +2.5 dB at the vowel's formants ("a" when held) | 0% |
| Shadow | 0..100% (stem tracks) | the shadow at -6 dB under the part | 0% |

While the mix modulates (or once any of it is set), a small `Modulation` part follows: `amount`, `speed` and
`priority` as numbers like the knobs, and a toggle per knob for whether it moves (see "Controlling the modulation").
Then `Modulates` (whether this track breathes when the mix modulates; on by default) and `reset` (every knob neutral,
and the track's modulation settings back to their defaults).

Hall and Distance are two knobs for what the prototype linked one to one: a hall without darkening is useful by
hand. While the mix breathes they ride one curve, so they still recede together.

**On the mix (the top bar):** `Modulate off` / `Modulate on`. When on: a depth slider (100% to begin with: how far
below your settings it breathes, 100% down to dry), the speed (a menu: free rates or cycles of bars), the density
(a second slider), a die for other weather (a new seed: the same knobs breathing
at other times), the snapshot letters to clear at (only with two or more snapshots; none chosen means the last one),
`+1 min` (moves the mixer's breath clock on a minute, to hear it without waiting; not saved) and a readout of what is
breathing now (`vocals 42% · other 18%`, `dry`, or `no knobs set`; a track's share times its amount).

| Kind of track | Weight in the budget |
| --- | --- |
| Vocals | 1.0 |
| Vocal one-shot | 0.85 |
| Other, pad, one-shot | 0.6 |
| Tops | 0.4 |
| Bass, drums, drum rack (the anchors) | outside the budget: they follow the whole mix |

## The conductor

Everything is a function of one clock in seconds and the mix's settings: `on`, `depth`, `seed`, `clear`, `rate`,
`sync`, `density`, and per track its knobs, `breathe`, `amount`, `speed`, `prio` and `hold` (and, synced, the
tempo). Nothing is random at play time, so the page, the strip and the Live set agree. The
page (`BREATH.conduct` and `BREATH.paramsAt` in studio.js) and the server (`mix/breath.py` `conduct` and `params`)
are the same arithmetic, number for number; a browser test compares them.

A track breathes when the mix does, its `breathe` is on and a knob is set that is not held. Its curves are the ones
its set, unheld knobs ride: `sub` (Hall and Distance), `wall`, `space` (Width), `vowel`, `shadow`. On a 1 s grid, for each track:

1. **Desire.** Three slow sines (periods 90 to 280 s, the slowest loudest), seeded by the mix's seed and the slot id,
   then `smoothstep((x + 0.3) / 0.9)`: dry about a third of the time, fully wanting now and then. Times the kind's
   weight and the track's priority.
2. **Budget.** The desires of all breathing tracks are summed; if the sum passes the budget, every one is scaled
   down by the same factor. The budget is 1.25 (one track fully deep plus a quarter) for up to 7 budgeted tracks (the
   voices and parts, not the anchors), then grows slower than their number: `1.25 × (n / 7)^0.8`, at most 5
   (`budget(n)` in mix/breath.py, `BREATH.budget` on the page), times the mix's density. Up to 7 tracks this keeps it to one deep track most
   of the time, rarely two, never three (checked over many seeds), as it always did.

   A fixed 1.25 starved a big mix: with 32 tracks breathing each moved at most about a tenth of its knobs, which is
   not heard. A budget growing with the count (linearly) would let a third of a big mix go deep at once: mud. Grown
   sublinearly, each track still moves audibly while the share of the mix that is deep at once falls as tracks are
   added (about a sixth of 7 tracks, an eighth of 32), and the cap keeps a very big mix from going deep everywhere.
   Each track's deepest over a half hour (the median of tracks across seeds; the lowest in brackets):

   | Budgeted tracks | Budget | Deepest before | Deepest now | Most deep (> 0.4) at once |
   | --- | --- | --- | --- | --- |
   | 3 | 1.25 | 0.59 (0.56) | 0.59 (0.56) | 2 |
   | 7 | 1.25 | 0.51 (0.27) | 0.51 (0.27) | 2 |
   | 16 | 2.42 | 0.23 (0.10) | 0.44 (0.20) | 4 |
   | 32 | 4.22 | 0.11 (0.05) | 0.36 (0.18) | 4 |
3. **Envelope.** Dry for the first 8 s, then a 60 s S-curve in. Before each clear point it goes down to dry over 45 s,
   stays dry for that snapshot's hold, and comes back over 60 s.
4. **Each curve's share.** Each of the track's curves has its own two slow sines (90 to 240 s) with the slowest's
   phase spread evenly between them (`2πj/n`), so a track's effects take turns rather than all moving together:
   `0.15 + 0.85 × smoothstep(...)`.
5. **Rate limit.** Each curve `b` (0..1) is slew-limited to 0.02 a second (the rate times the track's speed), starting
   at 0, and never past 1.

An anchor (bass, drums, a rack) has no desire of its own: its curve is how deep the whole mix is breathing
(`min(1, budgeted sum / budget(n))`, the budget before density), outside the budget, slewed at 0.02 / 0.12 a second
(as the older anchor share of 12% was slewed at 0.02); a slower speed slows that, a faster one does not quicken it.

Each knob then sits at `knob × (1 - depth × amount × (1 - b))`: at your setting when `b` is 1, at `1 - depth ×
amount` of it when `b` is 0. Held (the mix not breathing, the track's `breathe` off, or the knob in its `hold`) it is
the knob; Vowel held sits at "a", Width held has no wander. What
the knobs set, with `m` the curve's factor (1 held):

| Knob | Settings |
| --- | --- |
| Hall `h` | equal-power dry/wet `h m` |
| Distance `d` | 1 kHz high shelf `-9 d m` dB; level `-2.5 d m` dB |
| Wall `w` | 12 dB/oct low-pass, Q 0.6, at `max(1.1 kHz, 30 kHz × (1.5/30)^(w m / 0.6))` (30 kHz is parked: above hearing); 350 Hz bell `+1 w m` dB; level `-1 w m` dB |
| Vowel `v` | three bells, Q 2, `+4.5`, `+3.5`, `+2.5 × v m` dB, at the formants of a vowel drifting u o a e i (its own 200 to 400 s sines; "a" held) |
| Width `W` | with `n = 2 (1 - W) m`: width `1 - 0.5 n (0.6 + 0.4 y1)`, balance `0.35 n y2` (y1, y2: their own 70 to 200 s sines; held, y1 = 1 and y2 = 0, so the width is `W`) |
| Shadow `s` | its gain `0.5 s m` |

The wall's mapping is the use case it was tuned for: a lead vocal chop that slowly drifts behind a wall, as if into
a forest. Everything stays above 1.1 kHz, so it never turns to mud.

### Controlling the modulation

Every control's default is the conductor as it was before they existed, number for number (a test checks the curves
with every default written out against none), and each is saved only once changed, so an older mix loads and sounds
exactly as before. The page and the server clamp them alike:

| Control | Where | Range | Default | What it does |
| --- | --- | --- | --- | --- |
| `rate` | top bar, speed menu (free) | 0.25 to 8 %/s (the menu offers 0.5, 1, 2, 3, 4, 6, 8) | 2 %/s | the most a curve moves a second, and the pace of its slow sines |
| `sync` | top bar, speed menu (with the bars) | whole bars, 1 to 512 (the menu offers 8, 16, 32, 64, 128) | absent: free | the slow sines as a cycle of bars (below) |
| `density` | top bar, second slider | 0.5 to 3 (50 to 300%) | 1 | times the budget: fewer or more tracks deep at once |
| `amount` | track menu, Modulation | 0 to 1 | 1 | how much of the mix's swing this track takes |
| `speed` | track menu, Modulation | 0.25 to 4 (the menu offers 0.25, 0.5, 0.75, 1, 1.5, 2, 3, 4) | 1 | times the mix's rate (synced: the mix's cycle divided by it) |
| `prio` | track menu, Modulation (`priority`) | 0.25 to 4 (the same steps) | 1 | times its kind's weight in the budget |
| `hold` | track menu, Modulation (a toggle per knob) | knob names | none | those knobs stay where they are set while the rest move |

**Speed, free.** A track's pace is `s = clamp(rate × speed, 0.0025, 0.08) / 0.02`. Its slow sines (the desire, its
curves' shares, the vowel's drift, the stereo wander) run `s` times as fast (their time is `t × s`), and its slew is
`0.02 × s` a second. At the fastest, 8% a second, a full swing takes 12 s and the fastest wander lasts about 17 s:
still a glide, well under anything that zippers (the page glides every setting with `setTargetAtTime` anyway). At
the slowest, 0.25% a second, a swell lasts over half an hour. The envelope (the intro and the clear points) keeps
its seconds: it belongs to the run, not to the pace. An anchor's slew slows with a speed under 1 and never quickens.

**Speed, with the bars (sync).** It fits the conductor because the conductor is already a sum of slow sines on one
clock that starts on a bar line (the mixer's ▶ play, the strip's run, the Live set's bar 1). Synced, each of a
track's sine sums uses periods of the cycle, its half and its quarter (the vowel's drift and the stereo wander twice
that, as they were slower or wider), and each sine's phase is a whole number of bars (drawn from the same seed), so
each swell starts on a bar line. The cycle is the mix's bars divided by the track's speed, rounded to whole bars;
one under 30 s is doubled until it is not (still whole bars). The slew is as a free mix's whose slowest swell (about
240 s at 2 %/s) lasts the cycle, `clamp(0.02 × 240 / cycle, 0.0025, 0.08)`. What is not bar-locked: the budget
scales the swells (a track can be held back when others want the room), the slew rounds the fastest of them, and
the envelope's intro and clear points are in seconds. So the movement repeats every cycle once it is in (every two
cycles for the vowel and the wander), and its swells start with the bars, but a deep moment is not pinned to a
downbeat. Free and synced draw the same random numbers, so a seed's weather is recognizably its own either way.
Without a tempo (a caller that gives none) it runs free.

**Density.** The budget is `budget(n) × density`. At 0.5 the tracks share half as much (one at a time, and not as
deep); at 3 three times as much (many together). The anchors follow the mix against the budget without density,
so a sparse mix moves them less.

**Priority.** A track's desire is its kind's weight times `prio`, so a favored track takes more of the budget and
the others make way. A curve never passes 1 (the knob), however much a track wants.

**Amount.** `knob × (1 - depth × amount × (1 - b))`: 0 holds the track at its knobs while the conductor still
counts it in the budget (its priority is how it gives way).

**Which knobs move.** `hold` lists knobs that stay where they are set. Hall and Distance ride one curve, but either
can be held alone (the other still moves). A curve with every knob on it held is left out of the conductor (so its
phase spread among the others changes); a track with every set knob held does not breathe at all. The Live export
keeps a held knob's devices, set and not automated.

**The meter.** A track's meter shows how much of its knobs is on now, `max over its curves of 1 - depth × amount ×
(1 - b)`: full at your settings, and a track with a small amount stays near the top (at the defaults, the curve
itself, as before). The readout ranks tracks by their curve times their amount.

### Which clock

- **The mixer:** seconds since ▶ play (plus `+1 min` steps). It starts dry every time you press play. Snapshots
  switched in the mixer don't touch it, and clear points don't apply (the mixer has no timeline).
- **The play strip:** the run's own time, as auto plays it once through (each snapshot held `autoHold` bars, each
  transition its own bars, as `mix/strip.py strip_plan`). On auto it runs exactly with the audio clock. By hand, the
  master scrubs the transition (the clock is the transition's start plus the master's share of its bars), and a held
  snapshot's time runs on while it plays, up to its hold. A jump glides over about a second.
- **The Live set:** the same run, in beats from bar 1 (strip layout), or the snapshots end to end (arrangement).

So curves belong to the mix and its run, not to snapshots. A snapshot does not store or recall breath, and the strip
uses every slot that appears in any snapshot as its tracks (the budget is shared among them, and grows with them), where the mixer uses
the slots it has now. Clear points name snapshots because those are the moments you build the strip around.

## The effects in the browser

A chain (BLEND.mkChain) has a `core` node after its input; breath inserts a stage between the two when a track has a
knob set (and the mixer's effects are on), and takes it out 1.5 s after it has gone back to neutral (a knob reset,
the mixer dry). A track with nothing set has no stage at all. Order:

1. High shelf 1 kHz (Distance), peaking 350 Hz (the wall's body), low-pass (the wall), three peaking
   filters (the vowel). All native biquads.
2. Hall: the dry `cos(wet × π/2)` and a ConvolverNode with the dark hall `sin(wet × π/2)`, summed. The convolver is
   there only while the track's Hall is up, and goes 1.5 s after it has glided to none; at most one is made a tick,
   and until it is there the dry stays whole. One per track (one shared hall bus would bypass the track's own EQ and
   delay, as Live won't).
3. Space: a 2 × 2 gain matrix (mid/side width, then balance as `min(1, 1 ∓ balance)` per side).
4. Level.

Then the track's own EQ, harmonics, ducks, fader and sends, as before. The shadow plays into the chain's input (in
the strip, into the blend's input, so it fades with its part).

Every parameter is set with `setTargetAtTime` (time constant 0.25 s; 1.2 s after a jump or a change to the mix's
breathing) from a 200 ms tick, never stepped, and only when its target moves: a held knob is not automated once it is
there. Every value is clamped to a finite range first (gains ±24 dB, the level -60 to +12 dB, frequencies 20 Hz to
just under Nyquist, dry/wet, width and balance to theirs), so no setting can reach the mix as NaN or Infinity. The
filters stay a-rate: once a block, a fast-gliding cutoff leaves a faint zipper. The hall is fixed (no modulation), so
its tail cannot warble.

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

## When Breath went on, the mix went quiet

Reported: switching the older Breath (now Spatial FX) on muted the whole mix, and it stayed muted for a while after switching it off.
In the test browser (headless Chromium and Brave, 44.1, 48 and 96 kHz, a mix of stems, one-shots and a rack) the
output after the master chain stayed loud and finite throughout, so the cause was not pinned down by measurement.
What the older design did that fits the report: switching on put a stage with its own 6.5 s stereo convolver on
every track at once (every kind had Submerge, anchors too), building the hall and every convolver in one tick (about
0.2 s of the page's time on this machine), and re-told every filter of every stage its target five times a second
whether or not it moved; switching off kept all of it running for four more seconds before taking it out. On a real
output device, a render that falls behind is heard as silence, and it lasted exactly as long as the stages did.

Now none of that happens wholesale: a stage exists only on a track with a knob set, its hall only while Hall is up
(one made a tick), a held knob is not automated, everything is clamped finite, and a stage leaves 1.5 s after going
neutral. A browser test checks that the output stays loud and finite with every knob set on every kind of track
while the mix breathes, and that it is back, with every stage out, within two seconds of breathing off and the
knobs reset.

## When a big mix went silent after 30 s

Reported: "Lǎn_Huà_Méi (swell u)" (32 tracks, 27 of them muted, Spatial FX with Hall on 18) played for about 30 s in
Brave on a Mac and then went silent while the page played on, and other mixes stayed silent until a reload. The
graph was fine (finite, loud at every stage of the master chain). It took too long to render. Chromium's audio
service on macOS waits for each buffer only half its length (0.5 x 5.8 ms at 44.1 kHz) and plays silence when it is
late, so a render that keeps up with real time but takes more than half the buffer is heard as silence. Measured
in headless Chromium on an M4 (the traced render time of each 5.8 ms callback, as a share of it):

| | median | 99th pct | callbacks over half |
|---|---|---|---|
| swell u, before | 50-59% | 62-70% | 55-89% |
| swell u, now | 31-34% | 38-43% | 0% |
| ambient2 (gas d17b), before | 36-42% | 47-52% | 0-3% |
| ambient2 (gas d17b), now | 16-17% | 20-26% | 0% |

By feature (swell u's mean load before, 52%): the harmonics paths 17 points (every chain fed a 4x oversampled shaper
and seven filters even with harmonics at 0, muted tracks too), the halls 16 (12 or 13 convolvers on the render
thread; their tails run on other threads), the rest of the breath stages 5; shadows, the master chain and k-rate
filters about nothing. Now a chain feeds a harmonics path only while its harmonics are up (cut off 0.5 s after they
glide to 0: the same samples, a browser test renders both wirings offline). Opening another mix lets go of the old
one: its stages, convolvers and shadows go, and the graph and the load are the new mix's alone.

That was not enough on the user's Mac: swell u still went silent, later, on snapshot A, where 5 tracks play and 27
are muted. A node that is merely silent still costs its visit every block, and a big mix has hundreds. Now a muted
track idles (`BLEND.idleWire`): half a second after its volume has glided to 0, its input feeds a silent sink (its
source plays on, in time) and its volume feeds nothing, so its breath stage, hall, EQ and the rest drop out of the
render. Unmuted (or a snapshot or solo that has it playing), it is wired back at once, as its volume starts to rise
from 0, so it glides in without a click; its hall goes on from the tail it had when it went idle, not from what it
would have heard while muted. A chain muted ahead of time (the strip schedules a blend's settings) idles only after
that time; one coming back is live at once, before its fade. And the page's audio context asks for a bigger buffer
(`latencyHint: 'playback'`, 1024 frames, 23 ms in Chromium; "interactive" is 256, 5.8 ms), a setting by the mixer's
FX (🛡 stable, the default, or ⚡ low latency for playing pads and keys), used from the next reload. Swell u on
snapshot A, the same measure:

| | median | 99th pct |
|---|---|---|
| harmonics fix only, 5.8 ms buffer | 31-34% | 38-43% |
| muted tracks idle, 5.8 ms buffer | 15-16% | 21-22% |
| muted tracks idle, 23 ms buffer | 12-13% | 15-16% |

Then snapshot F (28 tracks playing, 18 with Hall) played for minutes and went silent. Traced for ten minutes, nothing
piles up: the nodes the render visits each block, the automation calls a second and the page's memory stay level.
What moves is the halls: the mix swells, so the number of tracks with Hall up climbs from 1 to 13 or 14 over the first
minutes and then wanders between 8 and 14, and each costs about 1.7% of a 23 ms callback on an M4 (on the render
thread alone). Two more things were visited every block for nothing, and are now out of the graph while unused: a
harmonics path's output at 0 (still wired into the EQ) and every chain's delay loop while its delay is off (a loop
with a delay in it is rendered whether it is heard or not; on again, it starts from a new, empty line). That took
the nodes visited each block from about 1030 to 610. Snapshot F, 23 ms buffer, minutes 1 to 10:

| | median | 99th pct | most |
|---|---|---|---|
| before | 0.29-0.44 | 0.36-0.57 | 0.72 |
| now | 0.22-0.37 | 0.28-0.44 | 0.44 |

(At 5.8 ms the same, a little higher at the top: 0.37-0.52 at 12 halls.)

The halls that are left can't be shared: the wet gain moves after the convolution, and the hall goes through the
track's own width, level, EQ, ducks, fader and sends. When the audio clock falls behind the wall clock (2% for 12 s,
or 15% in 4 s) a toast says the mix is too heavy; a render merely over half the buffer keeps the clock on time, so
that can still go silent without one.

## In Live

With effects "live", every track with a knob set gets, after its Blend (and fades) and before the mixer's own
effects, these devices set where its knobs are (held, they are plain settings). While the mix breathes, in the
**strip** layout (also **arrangement** and **both**, the snapshots end to end on the same clock), the lanes that move
are automated over the run. The **session** layout has the knobs held, and no breath at all while the mix breathes
(scenes have no timeline, and held at the knobs it would sound nowhere as it does in the mixer):

| Device | Set | Automated |
| --- | --- | --- |
| EQ Eight "Spatial FX EQ" | bands as the knobs need: vowel bells (mode 3, Q 2), the body bell 350 Hz (Q 0.8), the wall's high cut 12 dB (mode 6, Q 0.6), Distance's 1 kHz high shelf (mode 5, Q 0.71) | each band's Freq and Gain that moves (the wall's cutoff clamped to 22 kHz) |
| Hybrid Reverb "Submerge" (Hall) | convolution only, the dark hall as `Submerge hall.wav` in the parts, its EQ off | Dry/Wet, when it moves |
| Utility "Spatial FX" | Gain, Stereo Width, Balance | each that moves: Gain (the level times the reverb's make-up), Stereo Width, Balance |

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
breath: { v: 2, on (breathing), depth (0..1, 1), seed (1), clear: [letters] | absent (the last snapshot),
          rate (0.0025..0.08, absent: 0.02), sync (bars, absent: free), density (0.5..3, absent: 1),
          tracks: { slot: { hall, dist, wall, width, vowel, shadow (0..1, absent: neutral), breathe: false | absent,
                            amount (0..1, absent: 1), speed, prio (0.25..4, absent: 1), hold: [knobs] | absent } } }
```

The modulation controls were added to `v: 2` without a new version: each is absent at its default, and code that
predates them ignores them (an older page or server reads such a mix as at its defaults).

It is saved only once something of it is set, so a mix that never used it saves and compares (the unsaved-changes
signature) exactly as before. A knob back at neutral is dropped, a control back at its default too, and a track with
nothing set too. A duplicated track copies its whole entry (knobs and modulation).

**An older mix** (`breath` without `v`: `{on, depth, seed, clear, tracks: {slot: {fx, depth}}}`) loads as it was
saved and sounds as it did: `mix/breath.track` and `BREATH.track` map it to knobs, the same on the page and the
server. Off, it had no effects, so its knobs are neutral. On, each effect its kind had (or its track chose) sits at the
depth it reached, `q = depth × the track's depth` (an anchor's `× 0.12`): Hall `0.6 q`, Distance `q`, Wall `q`, Width
`1 - 0.5 q`, Vowel `q`, Shadow `q`; breathing on, at 100% depth; its effect list kept, so the conductor shares out
the budget as it did. The settings over time are then the older conductor's to rounding (a test checks them against
numbers it computed). The first change to it on the page writes it as knobs (`v: 2`).

## Words on the screen

| Where | Text |
| --- | --- |
| top bar | `Modulate off` / `Modulate on`, the depth slider (`Modulation depth`), the speed menu (`Modulation speed`: `free` rates as `2 %/s`, `with the bars` cycles as `32 bars`), the density slider (`Modulation density`), 🎲 (`other weather`), the clear-at letters, `+1 min`, the readout (`dry`, `stopped`, `no knobs set`, `vocals 42%`) |
| track | `Spatial FX` (its tooltip: the knobs set, or `nothing set`) |
| track menu | `Hall`, `Distance`, `Wall`, `Width`, `Vowel`, `Shadow`; `Modulation`: `amount`, `speed`, `priority` (`1×`), a toggle per knob; `Modulates`, `reset` |

## Left for later

Tape warmth and wow (gentle saturation and 2 to 4 cents of slow pitch drift) and a frozen halo (an occasional
reverb freeze of a voice's tail fading over 20 to 40 s): both need care not to sound like effects, and both would
need a pitch-moving or freezing device in Live that matches. A bounce of the mixer with breath. Shadows of one-shot
and pad tracks. Running the calibration set above.
