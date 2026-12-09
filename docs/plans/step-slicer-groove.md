# Plan: swing and humanize on the Step Slicer

Status: not started. A note for later; nothing is built.

## The idea

The Step Slicer follows the mixer's Master Groove: each layer's loop is rendered bent to it, so the slicer already
swings when the groove does. It has no feel of its own on top. The drum rack has one (its **swing** and **human**
controls, `swing`, `human` and `seed` on the part, added to the Master Groove), and the slicer should get the same
three, with the same names and ranges, so the two read as one design.

## Why it isn't small

A rack plays separate hits, so swing moves a hit's start. The slicer plays runs of continuous audio (`_skip_runs`
joins consecutive steps on one layer whose chops follow each other), so there is nothing to move inside a run.

- **Swing** cuts every run into one chop per step and plays each off-beat chop late by the swing amount, its audio
  still taken from its straight place. The seams get the slicer's fades (`SKIP_XF` out, `skip_xin` in); a late chop
  leaves a short gap before it and cuts into the one after it, as on a sampler.
- **Humanize** moves each chop by a small random offset, from a seed kept on the part so a reload plays it the same;
  a re-roll draws a new seed, as the rack's does.
- With both at zero, runs stay whole, so existing mixes sound exactly as they do now.

## Where it has to change

All three must place the chops at the same times, or the strip and the Live set won't match the mixer:

- **The browser player** (studio.js, the slicer's gating of one voice per layer).
- **The server render** (`mix/loops.py`: `skip_loop` and `skip_render`, used by the play strip), and its cache key.
- **The Live export** (the slicer as an audio clip, from the same render).

Then the parts that carry any part setting: the controls in the slicer's header, `mixNow` and the snapshot copy,
`partSig` (so a change marks the mix and the snapshot changed), saving and loading, undo, and the help text.

## Tests

- A render test: with swing at zero the output equals today's; with swing on, the off-beat chop onsets sit late by
  the expected number of samples, and the same seed gives the same humanize offsets.
- A browser test: the controls change the part, mark it changed, survive a reload and a snapshot recall, and the
  play strip's render matches the mixer's timing.

## Open questions

- Should the slicer's swing add to the Master Groove, as the rack's does, or replace it? Adding matches the rack.
- At 1/8 and 1/32 step sizes, which off-beats does swing move: the step size's own, or always the sixteenths? Check
  what the rack does and match it.
