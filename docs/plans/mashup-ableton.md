# Plan: Mashup to Ableton Live

Status: steps 1 and 2 (the Arrangement and Session View exports) built. Step 4: the EQ, delay, reverb, harmonics,
octave, glue and master are written as Live's devices, their settings fitted to the mixer from two bounces of
calibration sets in Live (or, for EQ, delay and reverb, rendered into the parts instead). The bass duck is built but
left off: Live's devices don't match it well enough. The vocal and drum dips and the blends between snapshots are
not carried. Step 3 is built for drum rack tracks (a Drum Rack with MIDI clips, written but not yet opened in Live);
one-shot and pad tracks are still audio loops.

Spatial FX (slow obscuring effects over the whole run) is exported in the strip and arrangement layouts with effects
as Live devices: a Spatial FX EQ, Submerge and a Spatial FX Utility per modulating track, automated, and a Shadow
track beside a track with a shadow. See [the Spatial FX plan](spatial-fx.md).

## How a mashup maps onto a Live set

The export has four layouts (`layout` in `api/stems/export`): **session** (the default), **arrangement**, **both**,
and **strip**: the play strip's run on auto, with its holds and blends as automation
([the blend plan](blend.md), item 8; `hold` and `trans` in the request), and each snapshot a scene as in **both**
(a part's Session clip on the track it plays on in the run, a slot's second track included). The blend and Spatial
FX automation is the Arrangement's; how Live treats it while a scene plays is not yet checked in Live.

| Mashup | Live |
| --- | --- |
| a slot | a track (named after its role, and the song when it is the same throughout; colored by role) |
| a snapshot | Session: a scene named after it (A, B, C…; a mashup without snapshots is one scene named after the mix) · Arrangement: a section of `bars` bars with a locator |
| the strip of snapshots, in order | the scenes top to bottom · the sections end to end |
| a part (n bars of a stem) | an audio clip of exactly n bars at the set's tempo. Session: in its track's slot of that scene, looping over its own n bars · Arrangement: looping for its section |
| a one-shot or pad slot | step 1/2: its pattern as a looping audio clip, one cycle long (times 2 or 4 when it plays every 2nd or 4th pass, so the rests are in the clip) · step 3: a Simpler on a MIDI track, the hits as a MIDI clip |
| a drum rack slot | a MIDI track with a Drum Rack, a pad per rack pad and per take, and a looping MIDI clip of the pattern per scene or section ([below](#drum-racks-as-a-drum-rack-with-midi)), its swing and humanize in the notes or (`racks="groove"`) in a groove; or, with `racks="audio"`, the pattern as a looping audio clip |
| a slot not in a snapshot, or muted in only some | Session: an empty slot with its stop button, so launching the scene stops that track, as recalling the snapshot silences it · Arrangement: no clip in that section |
| a slot muted in every snapshot | its clips are written and the track's mute button (activator) is off |
| solo | the same slots soloed in every snapshot: the tracks' solo buttons; otherwise a slot soloed away counts as muted in that snapshot |
| tempo · volume | the set's tempo · the track fader at the slot's level in the first snapshot it plays in; a snapshot's own level relative to that as the clip's gain |

Parts are already rendered to the tempo and key (stretched and shifted here, not by Live), so a clip needs no
warping to be in time; it is marked warped 1:1 so it loops and still follows if you change the tempo in Live. The
warp mode is Beats, which at the file's own tempo plays it as it is (Complex and Complex Pro process the audio even
with nothing to stretch); only a clip with a Transposition envelope is in Complex Pro. If you change the set's tempo,
pick a warp mode for the tonal clips yourself. Session clips launch on the set's global quantization, with no
follow actions. The Session layout leaves the Arrangement empty; **both** writes the two, and Live plays the
Arrangement until a scene is launched.

## Steps

1. **Arrangement, dry (built).** One audio track per slot, the snapshots laid end to end (8 bars each by default)
   with locators; a mashup without snapshots is one section. Dry: no EQ, delay, reverb, harmonics or duck.
2. **Session scenes (built).** Each snapshot a scene, each part a clip in its track's slot, so snapshots can be
   launched. The clip slot and clip elements mirror Live's own sets (its lesson and demo sets), and the scene and
   slot lists are resized from the template's 8 to the number of snapshots.
3. **One-shots as Simpler + MIDI**, so hits stay editable in Live (the Simpler preset and MIDI writers exist). Built
   for drum rack tracks (below); one-shot and pad tracks are still audio.
4. **The effects, with Live's devices** (below).

## Step 4: recreating the effects in Live

The mixer's effects are simple and fully specified, so each has a close counterpart. Device XML would be taken from
the installed Live's own default presets and edited (as the Simpler and Drum Rack writers do), never stored here, so
it matches your Live version.

| Mashup effect | What it is | In Live | How close | Work |
| --- | --- | --- | --- | --- |
| **EQ** | low shelf 200 Hz, bell 1 kHz (Q 0.8), high shelf 5 kHz, ±12 dB | **EQ Eight** on the track: band 1 low shelf 200 Hz, band 4 bell 1 kHz Q 0.8, band 8 high shelf 5 kHz, the same gains; device off when the slot's EQ is off | very close (same filter types; slopes differ slightly near the corner) | medium |
| **Delay** | a send after the fader into a delay of one note value, 35% feedback, 4.5 kHz low-pass in the loop | a **return track per note value used** (at most four) with **Delay**: sync on, that note value, feedback 35%, filter on (low-pass about 4.5 kHz), 100% wet; the slot's amount as the track's **send** | close (Live's delay filter is a band-pass with width; set wide) | medium |
| **Reverb** | one shared convolution reverb, impulse response made by DigitalCrate (room / plate / hall + decay), 180 Hz high-pass in, 9 kHz low-pass out | a **return track** with **Hybrid Reverb** in convolution mode loading the *same impulse response*, exported as a WAV next to the set, with EQ Eight before it (high-pass 180 Hz); sends = each slot's reverb amount. Without Suite: **Reverb** with the decay time, pre-delay and damping set to match | identical in principle with Hybrid Reverb (same IR); approximate with Reverb | medium (Hybrid Reverb's reference to a user IR must be checked in Live) |
| **Harmonics** | a copy of the part driven through a soft clipper (tanh, +15.5 dB in), high-passed at 110 Hz, mixed in at −9 dB | a **return track** "Harmonics": **Saturator** (Analog Clip or Soft Sine, drive about +15 dB) then **EQ Eight** high-pass 110 Hz 24 dB/oct, return level −9 dB; the slot's send at 0 dB when on | approximate (Saturator's curves are not exactly tanh) | medium |
| **Duck** | the drums' lows (below 100 Hz) push a low shelf (120 Hz) on the bass down 3 to 12 dB | **Multiband Dynamics** on the bass, low band up to 120 Hz, sidechained from the drums track (its sidechain EQ low-passed at 100 Hz), set for the same depth | approximate (a compressor band, not a keyed shelf) | hard |
| **Blends between snapshots** | per layer: equal-power crossfade, or a filter handoff (one cutoff sweeping 20 Hz to 20 kHz, high-passing the outgoing part and low-passing the incoming at 24 dB/oct) | **automation** in the Arrangement over the transition's bars: track volume for a crossfade; an **Auto Filter** pair (24 dB) with the cutoff automated for a handoff | close | hard (automation envelopes) |

**Three modes (`effects` in `api/stems/export`; the page's effects select, with a ? beside it):**

- **live** (the default, "effects as Live devices"): the parts are exported dry and each track gets Live's devices
  set to match, as listed below. They can be changed in Live. It is an approximation: compared by ear in Live, the
  delay and the reverb sound different from the mixer, and the mapping has not been matched to Live yet (see the
  calibration set below).
- **rendered** ("effects rendered"): the exact but fixed alternative. Each part is written through the mixer's
  channel as the page computes it (`mixfx.channel`): the EQ, then the echoes and the reverb added to the dry sound,
  with what rings past the loop's end wrapped into its start, so the clip loops as the mixer sounds once it has
  settled. Every scene's clip carries that snapshot's own settings. No devices, no make-up gain; the part gets its
  own file, named with a short hash of the settings. Nothing can be changed in Live.
- **dry**: no effects. FX switched off in the mixer also gives this.

Not carried in any mode: harmonics and octave (not linear), the ducks (they depend on other tracks), the master and
glue, and the blends between snapshots.

What `mixfx` follows from the page: the EQ's three biquads, then the fader; after the fader the delay amount feeds a
delay line of one note value at the set's tempo, then a 4.5 kHz low-pass, whose output goes both to the mix and
through the feedback gain back into the line (so echo k has passed the low-pass k times, at amount x feedback^(k-1));
also after the fader the reverb amount feeds a 180 Hz high-pass, the impulse response, a 9 kHz low-pass and a gain
of 0.9. Not exact: the page runs at the browser's audio rate (often 48 kHz) and builds its impulse response at that
rate, the export at 44.1 kHz, so the reverb's noise is the same recipe but not the same samples; and the mixer's
reverb is one shared unit after the drums' and tops' group, which makes no difference to a single track's sound.

**The device mapping ("live" mode):**

- **EQ:** an EQ Eight on the track, bands 1 to 3 as the mixer's (low shelf 200 Hz, bell 1 kHz Q 0.8, high shelf 5 kHz),
  Adaptive Q off, the device switched off when the slot's EQ is. No device when all three gains are 0.
- **Delay:** a Delay on the track itself, not a return, because the note value and feedback are per track: synced to
  the note value on both sides, the feedback, the filter at 221 Hz, width 9 (its upper edge at 5 kHz) for the mixer's
  low-pass, and Dry/Wet from the amount by the curve measured in Live. The knob turns the dry down by
  1 / (1 + amount); the track's clips are turned up by the same in their gain.
- **Reverb:** a Hybrid Reverb on each track with reverb on, after the EQ and the delay, in convolution-only routing
  playing the mixer's own impulse response, written as a WAV with the parts (`stems.reverb_ir`, the page's `makeIR`
  in Python). The mixer's filters round the convolver are the device's own EQ, which shapes the reverb and leaves the
  dry sound alone: a 180 Hz low cut and a 9 kHz high cut. Dry/Wet is set from the curve measured in Live so the reverb
  is 0.9 x amount of the dry (`als.reverb_wet`); one impulse response file serves every track, and the clips' gain
  makes up the dry as for the delay (with both devices the two make-ups multiply). No return is
  used: the template's returns and every send stay as they are. One difference from the mixer: there the delay and
  the reverb are fed side by side, so the echoes are not reverberated; in Live the reverb comes after the delay and
  takes the echoes too.
- A track's settings are the ones it has in the first snapshot it plays in; changes from snapshot to snapshot are
  not carried. With FX off in the mixer, or a Live whose default device presets can't be found, the set is dry.

**Checked in Live:** the set opens, and the Delay shows the values written.

**Measured in Live 12** (one bounce of the calibration set below, 2026-11-29; read from the sweep, since Live's
automatic clip fade-in removed the click at each clip's first sample):

| What | Measured | What the exporter does with it |
| --- | --- | --- |
| Delay Dry/Wet, `DryWetMode` 0 | dry cos²(w·π/2), wet sin²(w·π/2): 0.854 and 0.145 at 25%, 0.5 and 0.5 at 50% | w = 2/π·atan(√amount), clip gain × (1 + amount). The first mapping assumed a plain crossfade, which left the echoes about 6.5 dB too quiet and the dry 1 dB too loud |
| Delay Dry/Wet, `DryWetMode` 1 (equal loudness) | 0.974 and 0.225 at 25%, 0.707 and 0.707 at 50% | not used |
| Delay synced time index 0 to 7 | 1, 2, 3, 4, 5, 6, 8, 16 sixteenths | as assumed |
| Delay feedback | each repeat exactly the knob's share (50%: 0.5, 35%: 0.35) | as assumed |
| Delay filter at 280 Hz, width 8 (first echo) | flat 100 Hz to 2 kHz, -2 dB at 4 kHz, -4 at 5 kHz, -12 at 8 kHz, -22 at 12 kHz, and -5 dB at 50 Hz; each repeat filtered again | kept. The mixer's low-pass is +2 dB at 4 kHz, 0 at 5 kHz, -10 at 8 kHz, with no low cut: Live's echoes are a little duller and thinner. Not yet fitted (a second set with a grid of filter settings would do it) |
| EQ Eight, the three bands at ±6 dB | within 0.1 dB of the mixer's EQ at all ten frequencies | as written |
| Hybrid Reverb, 100% wet, its EQ off | our impulse response 3.0 dB down in every band, same decay, no added delay | the reverb's level is put into the impulse response file (scaled by 0.9 × amount / 0.708) |
| Hybrid Reverb, 50% | dry 0.707, wet 0.707 of the above | first bounce; superseded by the curve below |
| **Second bounce (2026-11-29, Calibration 2)** | | |
| Hybrid Reverb Dry/Wet at 10, 25, 75, 90% | dry 0.9993, 0.9737, 0.228, 0.0384; the reverb 0.038, 0.228, 0.9735, 0.999 of its all-wet level: dry = cos(π/2·s), wet = sin(π/2·s) × 0.708 with s = sin²(w·π/2), to three places | the amount is on the knob (`als.reverb_wet`), the impulse response written unscaled |
| Hybrid Reverb blend at 0, 25, 75, 100%, all wet | no change at all | left alone; the 3 dB is the device's own |
| Delay filter, 18 settings | the upper edge is frequency × 2^(width/2): 200/9, 280/8 and 400/7 measure alike. Closest measured to the mixer's low-pass: the 4.5 kHz edge, 1.87 dB RMS over ten frequencies | 221 Hz, width 9 (a 5 kHz edge, between two measured rows: 1.60 dB; -1.0, -3.3, -3.0, +0.2, +1.4 dB at 2, 4, 5, 8, 12 kHz). The mixer's small peak at 4 kHz can't be had from a band-pass |
| Saturator, 8 curve types | Soft Sine (type 1) is closest to tanh(18x); its drive is a plain gain before the curve (exact), its ceiling the mixer's. Drive 24: 2.65 dB over five harmonics, 2.2 dB loud below the clip | type 1, drive 23 dB (between measured tables: 2.67 dB with no trim; fundamental, 3rd and 5th within 0.5 dB once the tone clips, weak harmonics 2 to 6 dB off below that) |
| Roar, 12 shaper types | type 6 rectifies: at amount 25% the 2nd and 4th harmonics +8.2 dB, flat to 0.1 dB for inputs up to -24 dB (1.25 dB over the test; squashed by 4 dB at -6 dB in). No other type does | type 6 at 25%, padded 12 dB round it, trimmed -8.23 dB |
| Compressor as the glue, 7 settings | threshold -12, peak, knee 12 is closest (0.81 dB over time): tones at -12, -6, -1 dB turned down 1.2, 2.9, 4.8 dB, the mixer 0.6, 2.6, 4.9. Live grabs about 3 times slower and lets go 4 to 8 times slower than the mixer at the same times | threshold -12, knee 12, peak; attack 10 ms, release 60 ms (scaled from the curves, not measured themselves) |
| The limiter | a Compressor at -3 dB, ratio 20: 0.15 dB (-1.75 against -1.79 dB); the Limiter device 0.18 dB | the Compressor |
| The glue on a group track | the same curve, sample for sample, as on a plain track | group tracks work |
| Racks | a rack's chains add as plain gains. The chain borrowed from Live's lesson set was panned 34% right, which showed as -3.1 dB on the left | pan set to center. The racks in that set also lacked the mixer's own gain on the harmonics path (0.35, 1.35): fixed |
| Duck, 14 settings | Multiband Dynamics takes 14 to 23 dB off the 70 Hz tone. A Compressor keyed from the drums' lows (threshold -24, ratio 4) takes 2.8 dB off against the mixer's 2.7 at the default depth (0.64 dB over time), but 2.9 dB off 300 Hz where the mixer takes 0.8, and nothing reaches the deeper depths (most: 4.2 dB) | built, off by default |
| The side-chain from another track, devices on Main | they play as written (the duck devices respond to the key track; the bounce is unchanged by the devices at rest on Main) | used |
| Hybrid Reverb's own EQ (180 Hz and 9 kHz cuts) | about -11 dB in the 60 to 125 Hz band, -3 dB at 125 to 250 Hz, -5 dB at 8 to 14 kHz, the middle untouched | as written: close to the mixer's filters |

**Still different from the mixer:** the Delay filter's shape (above); on a track with both, the reverb also acts on
the echoes; the mixer's reverb noise is generated at the browser's sample rate, the export's at 44.1 kHz (the same
recipe, not the same samples at 48 kHz).

**Calibration set (`digitalcrate/livecal.py`):** to replace the assumptions above with measurements.
`python -m digitalcrate.livecal` writes `Mashups/_Calibration/Calibration.als` in the Ableton samples folder: one track
per test, each in its own 8 bars of the Arrangement at 120 BPM, all playing the same signal (a click, then a sine
sweep 2 bars later). The tests: no device; the Delay at Dry/Wet 25% and 50% in both Dry/Wet modes; every synced time
index; feedback 35% and 50%; the filter as the exporter sets it; EQ Eight at +6 and -6 dB on all three bands; Hybrid
Reverb as the exporter sets it at 100% and 50% wet, and with its EQ off. `manifest.json` beside it lists each test's
place and the exact values written. Export the whole set from Live once (the Main output, the loop brace as the
range, WAV, no normalizing, no dither) and run `python -m digitalcrate.livecal --analyze <bounce.wav>`: it reports
each test's dry and wet gains, echo times in sixteenths, the gain per repeat, the filters' and EQ's responses at ten
frequencies, and how Live's reverb compares with our impulse response (gain, delay, likeness, length). The device
mapping is then to be corrected from those numbers.

**The rest of the mixer:** harmonics and octave, the glue and the master are written as Live devices by default in
the "live" mode (`export(..., extras=None)` takes `als.DEFAULT_EXTRAS`; True adds the duck, False leaves them all
out, or name some of `harmonics`, `duck`, `glue`, `master`). The mixer's own switches decide: a track's harmonics
amount, GLUE, MASTER, FX. Their settings are `als.EXTRAS`, from the second bounce.

How close each is:

| | Remaining difference | Verdict |
| --- | --- | --- |
| Harmonics (driven) | the harmonics a bass makes once it clips the shaper (most of the time) are within 0.5 dB; quiet passages have weaker upper harmonics. The mixer's shaper answers 4 ms late and Live's doesn't, so where the harmonics overlap the part (about 110 to 250 Hz) they add up a little differently, by up to about 2 dB | a fair approximation: on |
| Octave | Roar's rectifier is clean at the levels the padded chain keeps it at (0.1 to 0.3 dB on the 2nd and 4th harmonics). The chain as now written (pad, trim, right gain) was not itself in the bounce | a fair approximation, the least proven: on. Needs Suite |
| Glue | held levels within 0.6 dB; how fast it grabs and lets go is scaled, not measured | a fair approximation: on |
| Master | the limiter within 0.05 dB; the glue as above; the two filters are EQ Eight bands (measured exact) | a fair approximation: on |
| Duck | right depth on the test's kicks at the default 3 dB, but it turns the whole bass down instead of its lows, its depth follows the drums' level (a kick 6 dB quieter would not duck at all, the mixer's would fully), and deeper settings can't be reached | poor: off unless asked for |

| Mixer | In Live | State |
| --- | --- | --- |
| Harmonics (the driven sound): the part x6 into tanh(3x), two 110 Hz high-passes, x 0.35 x amount, added to the part | an Audio Effect Rack on the track: chain "Dry" (the mixer's EQ on it, since the harmonics are taken before the EQ), chain "Harmonics" (Saturator Soft Sine at 23 dB, then an EQ Eight with two 110 Hz low cuts) at 0.35 x amount | on |
| Octave: the lows under 100 Hz turned the same way up, tidied by 50 Hz and 240 Hz filters, x 1.35 x amount | the same rack with EQ Eight (two 100 Hz high cuts, 12 dB off), Roar as one shaper (type 6 at 25%), EQ Eight (two 50 Hz low cuts, a 240 Hz high cut, 12 dB back) at 1.35 x amount, trimmed -8.23 dB. Saturator has no rectifier | on. Needs Suite |
| The level compensation for harmonics (`harmComp`) | worked out from the part's audio (`mixfx.harm_comp`) and put on both chains of the rack, with the delay's and reverb's make-up, so the shaper gets the part at its own level | built |
| Duck: the drums' lows (under 100 Hz, rectified, smoothed at 20 Hz, x13, held at 1) push the bass's 120 Hz shelf down by up to the depth | a Compressor on the bass keyed from the drums track through its side-chain's 100 Hz low-pass | off: poor match (above) |
| Vocal and drum dips (a shelf and six or seven bands on Tops and Other, each band following the same band of the voice or drums) | no counterpart: it would take a side-chained device per band per track, and none of Live's follows a band of another track into an EQ band | not built |
| Glue: Web Audio's compressor (-18 dB, knee 12, ratio 2, 30 ms, 250 ms) on Drums and Tops together | a group track round those tracks (the tops moved up beside the drums) with a Compressor at -12 dB, knee 12, ratio 2, 10 ms, 60 ms | on, with GLUE |
| Master: x 0.9, 30 Hz high-pass, 12 kHz shelf -1.5 dB, the glue's compressor, a limiter (-3 dB, ratio 20) | on the Main track: EQ Eight, the glue's Compressor, a second Compressor as the limiter; the Main fader at 0.9 and the thresholds 0.92 dB higher, since Live's fader comes after its devices | on, with MASTER |

`mixfx.py` holds a Python version of each of these paths (`drive_path`, `octave_path`, `harm_comp`, `duck`,
`compressor`, `glue`, `master`), checked against the page's own audio graph rendered in the browser
(`test_the_mixer_port_matches_the_page`). One thing that check found: the browser's oversampled shaper answers 192
samples late (at 44.1 kHz), so the mixer's driven harmonics are 4 ms behind the part; Live compensates its devices'
delays, so its rack won't have that.

**Calibration 2 (`python -m digitalcrate.livecal`):** writes `Mashups/_Calibration2/` in the Ableton samples folder:
`Calibration 2.als` (94 tests, 253 bars at 120 BPM, 8 min 26 s) and `Calibration 2 safe.als` (the first 73 tests, 190
bars, 6 min 20 s), each with its manifest, the signals under `Parts/` and the mixer's own version of each test under
`Expected/`. One track per test, each in its own stretch of the Arrangement; signals start a beat into their clip and
the clips' Fade is off, so nothing hangs on a clip's first samples (the first set's click was lost to Live's fade-in).

| Tests | Signal | What it settles |
| --- | --- | --- |
| Delay filter: 200 to 1100 Hz x width 7, 8, 9 (18), two with feedback | sine sweep | the frequency and width closest to the mixer's 4.5 kHz low-pass |
| Hybrid Reverb at Dry/Wet 10, 25, 75, 90% and blend 0, 25, 75, 100% (8) | sine sweep | its Dry/Wet curve; whether the blend sets the level in convolution-only routing |
| Saturator: all 8 curve types at drive 24 dB, four of them also at 18 and 30 (16) | 80 Hz and 220 Hz at six levels | the curve and drive closest to tanh(18x), and its level |
| Roar: all 12 shaper types at amount 50%, types 5 and 6 also at 25 and 100% (16) | the same | which type rectifies |
| Compressor as the glue: threshold -18, -15, -12 x peak, RMS, and knee 6 (7); the limiter as a Compressor and as Limiter (2); the master chain as written (1) | a 200 Hz tone stepping between -30 and up to -1 dB | the settings closest to the mixer's compressor |
| risky, at the end: the harmonics rack at 30, 60, 100% and the octave rack at 50, 100% (5) | the stepped tones | that racks open, and that a chain's volume is a plain gain |
| risky: the duck as Multiband Dynamics over threshold x ratio and two releases (11), as a Compressor (3), a bass reference | a held 70 + 300 Hz bass, keyed by eight kick-like thumps on a track heard only by the side-chains | that a side-chain from another track opens; the setting for each depth |
| risky: the glue on a group track with two member tracks (1); in the full set also an EQ Eight and a Compressor at rest on Main | the stepping tone | that a group track and devices on Main open |

`livecal.analyze` reads the bounce: per test the measured numbers beside the mixer's, and per grid the settings
ranked by distance to the mixer, the closest first. The distances: for filters the RMS difference in dB at ten
frequencies; for shapers the RMS difference in dB of the first five harmonics of each tone at each level, after
taking out the overall level difference (reported as the trim); for dynamics and the duck the RMS difference in dB
between the gain-over-time curves. The first set's analysis now also works without the click, from the sweep.

**Steps (done once, 2026-11-29; to repeat after a change to the devices):** run
`.venv/bin/python -m digitalcrate.livecal`; open `Calibration 2.als` in Live (if Live refuses it, open
`Calibration 2 safe.als`); export the loop brace from the Main output as WAV at 44.1 kHz, 32 bit, no normalizing, no
dither, not as a loop; then `.venv/bin/python -m digitalcrate.livecal --analyze <bounce.wav> <manifest.json>`. The
set written now differs from the one that was bounced: its racks are centered and carry the mixer's gains.

**Not checked in Live yet:** the octave chain as now written; the glue's 10 ms and 60 ms; whether the group track
and the side-chains looked right on screen (they play right); a whole mashup exported with these devices, by ear.

**Order within step 4:** returns and sends (delay, reverb, harmonics) first: they are the most audible and share
one mechanism (a return with devices, a send per track). Then EQ Eight per track. Then the duck. Blend automation
last.

**How we'd know it matches:** Live can't be driven from here, so each effect would be checked two ways. A printed
reference of the mashup "as heard" in the browser (rendered offline through the same chain) goes into the set on a
muted track, level-matched, to A/B by ear. And for the linear effects (EQ, reverb with the shared IR), the browser's
output for a test signal can be compared with a bounce from Live that you make once.

**Risks:** device XML differs between Live versions (hence taking it from the installed Live); Hybrid Reverb needs
Suite; a send's dB scale is not the mixer's linear amount (mapped as 20·log10 of the amount).

## Drum racks as a Drum Rack with MIDI

Three forms, chosen beside the other export choices (shown only when the mashup has a rack, with a `?`):

| Form | `racks=` | Swing and humanize |
| --- | --- | --- |
| **racks as Drum Racks** (the default) | `"midi"` | in the notes' timing, exactly where the mixer plays each hit; fixed once in Live |
| **racks as Drum Racks, groove editable** | `"groove"` | the notes on the grid; the swing a groove in the set's Groove Pool, humanize its Random ([below](#the-groove-form)) |
| **racks as audio** | `"audio"` | rendered into the loop (`stems.rack_loop`), the same set byte for byte as before |

The baked form stays the default until Calibration 3 is bounced. A mashup without racks is written the same in every
form. The two MIDI forms differ only in the notes' timing and the grooves; everything below holds for both.

| Rack | In Live |
| --- | --- |
| the track | a MIDI track (Live's empty template's MIDI track), named and colored as the audio form was, its fader at the slot's level, mute and solo and its place in the Glue group as for audio tracks |
| the kit | a Drum Rack, the first device on the track, with no return chains and no macros in use |
| a pad | a pad (chain) on note 36 + its place, named after the pad's name or its kind, playing a Drum Sampler with a copy of the pad's sample under the parts folder, referenced relative to the set |
| a pad's takes | a pad each on the notes right after it, "<name> take 2", "take 3"…, the same settings; each hit goes to the note of the take the schedule (`rack_hits`) gives it, so the alternation is exact and editable |
| the same pad set another way in another snapshot (another sample, level, trim, tune, decay or choke group) | a pad of its own, "<name> (2)" |
| start and end | the Drum Sampler's Start and Length, as shares of the whole sample (a take: from its own hit, `hit_start`) |
| tune | Transpose (whole semitones) and Detune (the rest), taken to be tape-style (pitch and speed together) as the page's |
| decay | the envelope in its trigger mode: hold 5 ms, then Decay at the pad's decay x 2.1 (`als.DRUM_DECAY_RATIO`: the Drum Sampler falls 84 dB over its Decay where the page falls 40, Calibration 4). Without a decay: held for the trimmed length (less 4 ms, then a 4 ms fade, its Decay 8.4 ms, as the page fades a set end) |
| level | the pad's chain volume (its dB as a gain; past +6 dB the rest on the Drum Sampler's Volume). The Drum Sampler's Volume sits 22.33 dB down (`als.DRUM_SAMPLER_DB`): at 0 dB, Vel > Vol 100% and velocity 127 it plays a sample 22.33 dB louder than it is (`als.drum_sampler_db`, the law measured in Calibration 4, below) |
| mute | muted wherever it plays: the pad's chain muted, its notes in the clips (unmute it in Live to hear it). Muted in only some snapshots: its notes are left out of those clips |
| choke group | the pad's Choke group (1 to 3, as in the page) |
| velocity | the velocity at which the Drum Sampler, its Vel > Vol at 100%, plays the hit's strength (a gain; a flam's grace hit at 0.45 of its hit): 127 + 20·log10(strength) / 0.40 (`als.drum_velocity`), so 0.6 is 116, 0.45 is 110 and 0.3 is 101. Calibration 4: the Drum Sampler is straight in dB, 0.40 dB a velocity step at Vel > Vol 100%; the export's pad played strengths 1, 0.6 and 0.3 within 0.1 dB |
| the pattern | a MIDI clip per scene (Session) and per section (Arrangement): every hit of `rack_hits` at its exact time in beats (swing, humanize and flams as timing; a grace hit before the start comes round from the end), notes 0.9 of a 16th long (a grace hit 15 ms), each ending 5 ms before the next on its key (a swung note that ran into the next 16th's note on its key silenced it in Calibration 3); looping over cycle x every x `rack_passes` beats, as the audio form's loop |
| EQ, Delay, Reverb, Harmonics | as on an audio track, after the Drum Rack |
| the make-up gain (the delay's and the reverb's Dry/Wet turning the dry down) and a snapshot's own level | an audio track keeps these in its clips' gain, which a MIDI clip doesn't have. They go into a **Utility** right after the Drum Rack, before the effects: the same place in the signal as the clips' gain, and a plain linear gain (Live 12 keeps Utility's Gain so, up to +35 dB). When every clip has the same level, the Utility is set to it (and left out at 0 dB); when snapshots differ, each MIDI clip gets a clip envelope on the Utility's Gain holding its level. The Drum Rack's own chain volumes were not used for this: they top out at +6 dB and would have to be set on every pad |

**Where each element comes from (read at run time, never stored here):** the MIDI track from Live's empty template
set (`DefaultLiveSet.als`, as the audio track); the Drum Rack and the frame of a pad (its chain with its mixer, sends
and note settings) from the plainest Drum Rack in the sets under Core Library/Lessons (no return chains, macros
unnamed, each pad one device with no sends: today the one in the demo song, Live 12.2); the pad's device from the Drum
Sampler's default preset (Core Library/Defaults/Instruments), with the sample reference a factory Drum Rack's Drum
Sampler holds (the default has none); Utility from its factory presets; the MIDI clip from the smallest lesson set
with one in a clip slot, its notes and envelopes cleared. Structure compared element by element with Live's own: the
written Drum Rack, pad and MIDI clip have exactly the element paths of the demo song's (the MIDI track: those of the
template's, a subset of the demo's 12.2 track); the Drum Sampler those of a factory kit's plus the default preset's
reference to itself. A pad's note is written as Live writes it (ReceivingNote = 128 minus the note: the demo's Kick
on 92 plays the clips' note 36). Notes go in one key track per pitch, numbered from 1, the clip's next note id after
them; all automation and modulation ids are renumbered set-wide and stay below NextPointeeId.

**What Live can't express (or we don't know yet):**

- The decay: both are exponential, and Live's Decay is written at 2.1 x the page's so they fall alike (Calibration
  4). Live's fall starts 0.4 to 1.5 ms after the 5 ms hold; the page cuts a hit at 1.5 x its decay (-60 dB), Live
  goes quiet at its Decay (-84 dB).
- Velocity: the page plays a hit's strength as a plain gain; the Drum Sampler at Vel > Vol 100% is straight in dB,
  0.40 dB a velocity step (Calibration 4), so a velocity can play any strength down to -50 dB, within 0.2 dB (half a
  step).
- Start and Length are taken to be shares of the whole sample (not of what is left after Start).
- Choke: in the page a flam's grace hit doesn't choke; in Live every note of the group does. The page's choke fades
  over 4 ms; Live's at its own speed.
- A pad's retriggers: the page lets a hit ring under the next one of the same pad; whether the Drum Sampler does is
  not known.
- Humanize, baked: in the notes' timing and velocity, fixed. In the groove form its timing is the groove's Random,
  which is Live's own randomness (below), and its velocity stays in the notes.
- The 4 ms fade at a set end comes after the end in Live, within it in the page.
- More than 92 pads and takes in one rack (past note 127): the rest are left out.

**Checked in Live (Calibrations 3 and 4, below):** the set opens with its Drum Racks, MIDI clips and grooves; the
baked timing is exact; the grooves put the 16ths where the mixer does up to their swing limit; the levels and
velocities as written play the page's (the rack 0.32 dB under its audio form, every 16th within 0.8 dB). **Not
checked yet:** the Utility's clip envelopes. If Live refuses a set, the
page's **racks as audio** writes the rack as before.

### The groove form

`export(..., racks="groove")`. The same Drum Rack, pads, Utility and effects as the baked form; only the timing moves.

| In the mixer | In Live |
| --- | --- |
| the hits | notes on the grid (`stems.rack_notes(..., straight=True)`: `rack_hits` without swing and humanize's timing). A flam's grace hit stays a note 20 ms before its hit: it is part of the pattern, not of the feel |
| velocity, including humanize's ±15% | on the notes, as in the baked form; the groove's Velocity is 0 |
| swing | a groove in the set's Groove Pool (`stems.rack_groove`, `als.groove`): base 1/16, one bar of reference notes with every other 16th swing x a 16th late (exactly where `rack_hits` puts it), Timing 100%, Quantize 0. Named after the page's amount: "DigitalCrate swing 25%" |
| humanize's timing | the same groove's Random (`als.groove_random`), with " humanize 50%" in its name. Live's Random at 100% moves a note up to 0.41 of a 16th either way (Calibrations 3 and 4), the mixer's humanize up to 12 ms whatever the tempo, so Random = 100 x 12 ms x humanize / (0.41 x a 16th in ms): 23.4% x humanize at 120 BPM, 17.6% at 90 |
| swing past 50% of a 16th | no groove for that rack: its timing goes in the notes, as the baked form, and the result's `racks["baked"]` names it and `racks["note"]` says why. A 16ths groove can't carry it: Live reads a 16th pushed past half a 16th as the next one (Calibration 3: swing 60% played straight; Calibration 4: 46 and 50% exact) |
| two racks (or two snapshots) with different swing or humanize | a groove each; the same settings share one |
| no swing and no humanize | no groove (the clip's groove stays None) |

Every MIDI clip of the rack points at its groove (`GrooveSettings/GrooveId`), and the set's global groove amount is put
at 100% (Live's empty set has it at 0, under which no groove plays; every lesson set has 100). In Live you can then:
change the swing with the groove's **Timing** (100%: as in the mixer, 0%: straight, in between: taken to scale the
offsets linearly, as Calibration 3 measured), swap the groove for another of Live's from the browser, change the humanize with
**Random**, or commit the groove to the notes.

**Where the structure comes from (read at run time):** the Groove element from the Groove Pool of Live's own empty set
(`DefaultLiveSet.als`, which holds one, "Swing 16ths 66", with an empty source as a groove file has), else from the
smallest lesson set whose pool holds one (Creating Manual Mappings, Quick Start Song). Its reference clip's notes,
name, loop and amounts are replaced; Live's own groove stays in the pool. Groove Ids follow the pool's own; a groove
holds no automation targets, so pointee ids are untouched. The grid value 3 (1/16) is the one Live's "Swing 16ths"
grooves have (their 8ths 1, 32nds 5), and their reference bars confirm the reading: "Swing 16ths 54" has its offbeat
16ths at 0.27 beats, 54% of an 8th.

**Still open:**

- Live's Random can never match the mixer's seeded nudges note for note; only the spread is matched (at any tempo:
  Random is a share of the grid, measured at 120 and 90 BPM).
- A grace hit: taken to move with the 16th it is nearest, so it keeps its 20 ms.
- Swing between 50% and 60%: not measured; a groove is used up to 50%, the largest that played exactly.

**The check (`python -m digitalcrate.livecal --rack`):** writes `Mashups/_Calibration3/Calibration 3.als` in the
Ableton samples folder, one bounce of about 4 minutes (472 beats at 120 BPM) answering the baked form's questions and
the groove form's. Six tracks: Click baked, Click groove, Click audio (a Drum Rack, or audio, playing one short click:
a 9-sample half-sine, whose peak can be timed to a few microseconds), and Rack baked, Rack groove, Rack audio (the
small rack: 4 pads, a trimmed and tuned snare with a flam, a hat with a decay and a take, softer hits, a choke group,
swing 25%, a Delay; the make-up in a Utility or the clip's gain). Every test in its own stretch, starting on a bar
with its pattern's first step, a locator at each:

| Tests | What they answer |
| --- | --- |
| the click on every 16th of a bar, 2 bars, at swing 0, 30 and 60%, each as baked MIDI, groove MIDI at Timing 100%, and rendered audio (the reference) | the baked form's timing; whether the groove puts each 16th where the mixer does; the swing past 50% |
| the same at swing 30 and 60% with the groove at Timing 50% | the Timing law |
| the click on every 8th over 8 bars (64 hits): the groove's Random at 10, 20, 40%; the mixer's humanize at 25, 50, 100% (what those are taken to match) as audio | Random against the spread it gives, and the mapping from humanize |
| the rack 8 times round as baked MIDI, groove MIDI and audio | velocity curve, decay shape, start and length, takes, choke, flams under a groove: levels and likeness against the audio |

`manifest rack.json` beside it lists every test (track, stretch, groove, settings) and every hit: where the mixer puts
it, its grid step, its 16th. To check: open the set in Live (does it open; does the Groove Pool show the DigitalCrate
grooves; do the Drum Racks show their pads, the clips their notes on the grid or swung), then export the loop brace
from the Main output as WAV (44.1 kHz, 32 bit, no normalizing, no dither) and run
`python -m digitalcrate.livecal --rack-analyze <bounce.wav>`. It reports, per click test, each hit's offset from
where the mixer puts it (mean and spread, ms; for swing the swung and straight 16ths apart); the Timing law (the
lateness at 50% as a share of at 100%, and at 100% as a share of the mixer's); Random against spread (sd in ms per %
of Random and per unit of humanize, the Random that matches humanize 1.0, and Live's 100% as a uniform spread beside
the guess); and for the rack, its baked and groove stretches against its audio from the second time round (overall
level, the level of each 16th, the time offset, how alike they are, how much of it clipped). A hit with no click
near it is counted as missing (`missing`, `missing_16ths`) rather than given a neighbor's click.

### Calibration 3, measured

One bounce of Calibration 3 (Live 12, 2026-11-30, 120 BPM). Read with `python -m digitalcrate.livecal --rack-analyze`;
the rack's levels with a fit of each hit against the page's own voices (in the stretches' unclipped samples).

| What | Measured | What the exporter does with it |
| --- | --- | --- |
| Baked timing (swing 0, 30, 60%) | every click that played, exactly where the mixer puts it (swung 16ths 37.585 and 75.068 ms late against 37.5 and 75.0; the 0.07 ms is the clipped click's peak) | kept |
| Baked swing 30 and 60%, the straight 16ths | 14 of 16 missing: a swung note 0.9 of a 16th long ran into the next 16th's note on the same key, and that note never sounded (only each loop's first did). The analyzer had matched those hits to the swung click before them, hence the odd "-76 ms" means | every note now ends 5 ms before the next on its key (`stems.rack_notes`); the analyzer counts such hits as missing |
| Groove at swing 30%, Timing 100% | the swung 16ths 37.585 ms late, the mixer's 37.5; the straight ones on the grid | kept |
| Timing law (swing 30%, Timing 50%) | 0.5001 of the lateness at 100%: linear | as assumed |
| Groove at swing 60%, Timing 100% and 50% | the swung 16ths on the grid: Live reads a note past half a 16th as the next 16th's | a rack swung past 46% (`als.GROOVE_SWING_MAX`, the most Live's own 16ths grooves have) is baked in the groove form, named in the result; raised to 50% after Calibration 4 |
| Groove Random 10, 20, 40% | sd 2.96, 5.93, 11.86 ms: 0.2964 ms per %, linear, uniform-looking. 100% is ±51.3 ms | Random = 23.4% x humanize (was 40%); Calibration 4 showed it scales with the tempo (`als.GROOVE_RANDOM_SHARE`) |
| The mixer's humanize 25, 50, 100% (audio) | sd 1.69, 3.38, 6.77 ms (uniform ±12 ms x amount gives 6.93 at 1) | (Random 22.8% x humanize matches these seeded hits exactly) |
| Audio clips, the clip's very first click | 0.016 instead of 0.9: Live's automatic fade-in at a clip's start (as in Calibration 1). The analyzer had matched that hit to the next click, hence the 125 to 200 ms maxima | analyzer counts it as missing; edge fades off in the export after Calibration 4 |
| The rack, MIDI against audio (baked and groove alike) | 11.95 dB louder overall, +7.4 to +22.3 dB a 16th, likeness 0.69, 31% of the MIDI stretch clipped at full scale. Where nothing clipped: +22.3 dB | see the next three rows |
| The Drum Sampler at Volume 0 dB, Vel > Vol 100%, velocity 127 | +22.30 dB against the page's kick (the kick alone, before any echo, 0.9997 alike); the click pads clipped flat (at least +11 dB). Fitted with the echoes: clap +21.5, snare +20.4, hat +16 to +17.5 dB | its Volume set 22.3 dB down (`als.DRUM_SAMPLER_DB`). The chain volumes (0, -2, -4, -6 dB) and the Utility's make-up were right: the per-pad differences follow the envelopes, not the levels |
| Vel > Vol 100% at velocity 76 (the kick at 0.6) and 57 (a grace hit at 0.45) | 19.3 to 22.0 dB under velocity 127 (the page: 4.4 dB); about 29 dB (a poor fit) | velocities written as 127 + 20·log10(strength) / 0.40 (`als.drum_velocity`); the law confirmed in Calibration 4 |
| The hat's 60 ms decay | 3 to 5 dB under the page in its first 50 ms | Calibration 4: Live's Decay falls 2.1 times as fast; now written at 2.1 x |

### Calibration 4

`python -m digitalcrate.livecal --cal4` writes `Mashups/_Calibration4/Calibration 4.als`: 101 seconds at 90 BPM (a
second tempo, for Random), what Calibration 3 left open and nothing else. Its tone is at -40 dBFS, so nothing clips
even 22 dB up, and the rack's tracks are at -6 dB.

| Tests | What they answer |
| --- | --- |
| a 1 kHz tone on Drum Sampler pads: Vel > Vol 100% at nine velocities, 50% at five, 35% at three, 0% at two; Volume -12 dB at 0 and 100%; a float copy; a 300 Hz tone 10 dB louder; a pad at -6 dB on its chain; and a pad as the export sets it at strengths 1, 0.6, 0.3. Beside it an audio clip of the tone | the Drum Sampler's gain at Volume 0 (`DRUM_SAMPLER_DB`) with and without velocity, the Volume law, the velocity curve's shape at three settings (and so at the factory kits' 35%), that the gain doesn't depend on the file or its level, the chain law; and whether the export's pad now plays the page's level (`as_exported`: 0 dB at each) |
| a 1.2 s tone through the envelopes the export writes: a 60 and a 250 ms decay after 5 ms, and a 100 ms end | the decay's shape against the page's, frame by frame |
| the click every 16th at swing 60% baked; grooves at 46 and 50%; Random 40% over 64 hits | the notes no longer silence each other; the groove's swing limit; Random at 90 BPM against 120 (ms, or a share of the grid) |
| an audio clip starting on a click, as the export writes it and with Live's edge fades off | whether `IsDefaultFadeIn` false keeps a clip's first transient |
| Calibration 3's rack as baked MIDI and as audio, 4 times round | the whole MIDI form against the audio form at the new mapping (within 1 dB is the aim) |

To check: open the set, export the loop brace from the Main output as WAV (44.1 kHz, 32 bit float, no normalizing, no
dither) and run `python -m digitalcrate.livecal --cal4-analyze <bounce.wav>`.

### Calibration 4, measured

One bounce of Calibration 4 (Live 12, 2026-11-30, 90 BPM). Read with `python -m digitalcrate.livecal --cal4-analyze`.
It contradicts nothing in Calibration 3; it settles that calibration's open questions.

| What | Measured | What the exporter does with it |
| --- | --- | --- |
| The Drum Sampler's gain at Volume 0 dB, Vel > Vol 100%, velocity 127 | +22.33 dB (the tone; Calibration 3's kick: +22.30) | `als.DRUM_SAMPLER_DB` 22.33, now the value of the law below |
| Velocity at Vel > Vol 100% (against 127) | 112: -6.0, 96: -12.4, 80: -18.8, 64: -25.2, 48: -31.6, 32: -38.0, 16: -44.4, 1: -50.4 dB: 0.40 dB a step, straight | `als.drum_velocity`: 127 + 20·log10(strength) / (0.40 x Vel > Vol) |
| Velocity at Vel > Vol 50% and 35% | 0.20 and 0.14 dB a step (50%: 64 is -12.6, 1 is -25.2; 35%: 64 is -8.82, 1 is -17.64); at 127: +10.93 and +7.51 dB | the slope in proportion to Vel > Vol |
| Vel > Vol 0% | velocity changes nothing (127 and 32 alike); -0.47 dB | the law's floor |
| The law, all 22 notes (Vel > Vol 100, 50, 35, 0%; Volume 0 and -12 dB) | gain = -0.47 + Vel > Vol x 0.40 x (velocity - 70) dB, every note within 0.01 dB. At velocity 70 Vel > Vol changes nothing; the +22.33 at 127 is the velocity scaling itself | `als.drum_sampler_db(vel_to_vol, velocity)`; a pad's Volume is set below its level by it at velocity 127, whatever its Vel > Vol |
| Volume -12 dB (Vel > Vol 0 and 100%) | exactly -12.00 dB in both | Volume adds in dB |
| A float file; a 300 Hz tone 10 dB louder; the chain at -6 dB | 0.00, 0.00, -6.00 dB against the plain pad | the gain depends on neither the file nor its level; the chain adds in dB |
| The export's pad at strengths 1, 0.6, 0.3 (velocities 127, 116, 101) | +0.03, +0.07, +0.09 dB against the page | kept |
| Calibration 3's rack, MIDI against audio | -0.32 dB overall, every 16th within 0.8 dB (-0.76 to +0.37), likeness 0.91, nothing clipped (Calibration 3: +11.95 dB, 0.69) | kept |
| Decay 60 ms (after a 5 ms hold) | Live falls 1.40 dB a ms, the page 0.667: to -20 dB in 20 against 35 ms, to -40 in 35 against 65; 2.10 x as fast (fitted frame by frame, 0.11 dB rms), its fall starting 0.4 ms after the hold | Live's Decay written at the page's decay x 2.1 (`als.DRUM_DECAY_RATIO`) |
| Decay 250 ms | 0.335 dB a ms against 0.160: to -20 dB in 65 against 130 ms, to -40 in 125 against 255; 2.095 x (0.06 dB rms), starting 1.5 ms after the hold | the same: both are straight in dB, Live's falling 84 dB over its Decay, the page's 40 |
| A 100 ms end (held, then a 4 ms fade) | 2.2 dB rms against the page, mostly the onset; both at -20 and -40 dB by 100 ms | kept, its 4 ms Decay also x 2.1 |
| Baked swing 60% | every swung 16th 100.0 ms late against the mixer's 100.0; none missing (the notes no longer cut each other) | kept |
| Groove at swing 46% and 50% | 76.689 ms against 76.667, and 83.333 against 83.333: exact | `als.GROOVE_SWING_MAX` 0.5 (was 0.46): a groove up to 50%, the largest measured to work (60% failed in Calibration 3) |
| Groove Random 40% at 90 BPM | sd 15.75 ms, 0.394 ms per % (120 BPM: 0.296); 100% is ±68.2 ms. The ratio 1.33 is 120 / 90: Random is a share of the grid, ±0.41 of a 16th (0.411 at 120 BPM, 0.409 at 90) | `als.GROOVE_RANDOM_SHARE` 0.41; `als.groove_random(humanize, bpm)` sets the mixer's 12 ms spread at the set's tempo |
| An audio clip starting on a click: as written (Fade off) and with Live's edge fades off | the first click at -34.83 dB (0.016 against 0.9); with `IsDefaultFadeIn` and `IsDefaultFadeOut` false, 0.00 dB | every audio clip of the export has Fade and both edge fades off (below) |

**Audio clips' fades.** The mixer plays every part as a loop with no fades of its own, so the export turns Live's
off on every audio clip (stems, one-shots, pads, racks as audio, effects rendered): the clip's Fade and its default
fade-in and fade-out. Nothing can click for it: a stem part is rendered with 2 ms in and out (`stems.render`), and
the one-shot, pad and rack loops wrap their tails round to the start, so the end runs into the start as it does in
the mixer.

**The drum lane's ⇩ MIDI + rack** (`drumexport`, `ableton.drum_rack`), checked against the same law: it wrote each
Drum Sampler at Volume 0 with the factory kit's Vel > Vol (35%) and velocity round(strength x 127), so a full hit
played 7.5 dB over the sample, a 0.55 step +4.7 dB over its gain, 0.3 +5.5, a full hit's flam (0.45) +4.7, a 0.05
hit +16.6; the pads also missed their level in the lane (its fader and normalizing), and the factory kit's Saturator
(driven 1.1 dB, its color EQ and soft clip) played on after the rack. Now: Vel > Vol 100%, each Volume at the pad's
level in the lane less 22.33 dB, the velocities from `als.drum_velocity` (every strength within 0.2 dB), and the
kit's Saturator and return Delay switched off. Racks of chops and kits keep the factory 35% (gentler to play by hand),
their Volume at -7.51 dB so velocity 127 plays the sample at its own level.

## What carries over

Baked: rendered into the part's audio file. Clip / track: a setting on the Live clip or track.

| Control | State | How, or why not |
| --- | --- | --- |
| Tempo | carried over | the set's tempo; parts are rendered at it and warped 1:1 |
| Key | carried over (baked) | parts are shifted to the key; Live's own scale setting is not set |
| Volume | carried over (track, clip) | track fader; a snapshot's own level as clip gain |
| Mute | carried over (track, Session slot) | muted throughout: the track's mute button, clips kept; muted in some snapshots: no clip there (an empty slot with stop) |
| Solo | carried over when sent (track) | same in every snapshot: the track's solo button; otherwise muted where soloed away. The page doesn't keep solo in a snapshot yet, so today it doesn't reach the export |
| Track name, role color, clip names | carried over (track, clip) | role and song; the clip is named after its song and bars |
| Loop position and length | carried over (baked, clip) | the bars are rendered; the clip loops over them |
| Loop on a half bar | carried over (baked) | the part is rendered from the half bar; the clip starts where the loop does |
| Half and double time | carried over (baked) | |
| Stem track fades in and out | carried over (clip envelope, or baked) | a Utility first on the track; each clip's envelope on its Gain goes 0 to 1 over the fade in and back to 0 over the fade out, a straight line in gain as the mixer's, every pass of the loop. "effects rendered": in the audio. Not yet opened in Live |
| Pitch offset and cents | carried over (baked) | |
| Pitch areas | carried over (baked, or clip envelope) | by default rendered into the part, as the mixer plays them. As an option ("areas editable") left out of the audio and written as steps in the clip's Transposition envelope, pointing at the track's transposition target; Live's Complex Pro warp then does the shift. The envelope is not checked in Live yet |
| Splices (pieces, rev, 2× and ½× long, repeats, rests, crossfade) | carried over (baked) | |
| Stem track reverse (Shape) | carried over (baked) | Live has no reverse switch to set on a clip: the part's file is the mirrored render (the splice and pitch areas first). The fades stay the Utility envelope, at the start and end of what you hear; editable pitch areas are mirrored to the beats where they sound |
| Even (bass) | carried over (baked) | the same bass render |
| One-shot steps, cycle, every, gate, hold, reverse, trim, warp, fades, pitch | carried over (baked) | the pattern is rendered as one loop; step 3 makes the hits MIDI |
| Snapshots | carried over | scenes (Session) or sections with locators (Arrangement) |
| EQ | carried over (track device, or baked) | EQ Eight with the same three bands; off when the slot's EQ is off. The first snapshot's settings |
| 8-band EQ | carried over (track device, or baked) | an EQ Eight with the track's eight bands, in place of the three-band one. The first snapshot's settings |
| Delay | carried over (track device, or baked) | a Delay on the track: note value, feedback, filter, and Dry/Wet from the amount (the clips' gain makes up the dry). Close, not identical: Live's filter is a band-pass. The first snapshot's settings |
| Reverb | carried over (track device, or baked) | a Hybrid Reverb on the track playing the mixer's impulse response, Dry/Wet from the amount (the clips' gain makes up the dry). In Live it also reverberates the delay's echoes, which the mixer doesn't. The level against the mixer's is unconfirmed. The first snapshot's settings |
| A track's own reverb (room, decay, pre-delay, high cut) | carried over (track device, or baked) | the track's Hybrid Reverb plays a file of its own, made as the mixer makes it, the high cut filtered in; tracks with the same settings share a file, and a track without them plays the mixer's. Hybrid's own Pre-Delay and EQ stay off. A pre-delay past the rooms' own and the high cut are not yet checked against Live by a bounce |
| Effect order | carried over (track devices in that order, or baked) | the devices sit in the track's order; rendered, the harmonics are rendered in the order too. Rendered with an order, an active Spatial FX or Duck stops the export with an error instead of being dropped. Not a sample-identical match: not yet checked by a bounce |
| Spatial FX | carried over with Live devices | an EQ Eight, a Hybrid Reverb (Submerge, for Hall) and a Utility per track that uses it, set where the knobs are; automated over the run while the mix modulates (Arrangement and the strip layout); a Shadow track beside a track with a shadow. Scenes alone hold the knobs. Left out when dry |
| Harmonics, Octave | carried over (a rack on the track), a fair approximation | a rack on the track: the part beside a Saturator (driven) or Roar (octave) between EQ Eights (step 4) |
| Duck | not carried by default (built for the bass, a poor match: `extras`); the vocal and drum dips have no counterpart | Multiband Dynamics on the bass, keyed from the drums track (step 4) |
| FX switch | carried over | FX off: the set is written dry |
| A snapshot's own effect settings | carried over when rendered | "effects rendered": each scene's clip has its snapshot's settings. As devices: the first snapshot's only |
| Master, Glue | carried over (devices on Main; a group track with a Compressor), a fair approximation | an EQ Eight and two Compressors on the Main track; a group track round Drums and Tops with a Compressor (step 4) |
| Blends and transitions between snapshots | carried over in the strip layout | **as the strip plays**: a Blend Utility's Gain automation (and a Blend filter EQ Eight for a filter handoff) before the track's effects; overlapping clips on a second track. Other layouts: Session scenes switch at once, on the launch quantization. Not yet checked in Live |
| Master Groove | carried over (baked; a groove for racks) | parts are rendered bent to it; a drum rack's notes carry it, and in the groove-editable form the Groove Pool groove holds it with the rack's swing. Not yet checked in Live |
| Speed (×2, :2) | carried over (baked) | a part's loop and a slicer's layers are rendered at the speed; a one-shot, vocal one-shot or pad an octave up or down |
| Kick and bass alignment | carried over when rendered | "effects rendered": the bass's shift and flip are written into its file. With Live devices the part is left as rendered and the alignment is skipped (counted in the export's result) |
| Step Slicer | carried over (baked) | the cycle rendered as one loop on an audio track (its layers, sequence, shuffle and chops), the track's effects as on any other |
| Drum rack tracks | carried over (a Drum Rack with MIDI clips; or baked) | by default a MIDI track with a Drum Rack, a pad per pad and per take, a MIDI clip of the pattern per scene or section, the make-up in a Utility ([above](#drum-racks-as-a-drum-rack-with-midi)); not yet opened in Live. **racks as Drum Racks, groove editable**: the same with the notes on the grid and a groove ([above](#the-groove-form)). **racks as audio**, or with effects rendered: the pattern rendered as one loop (`stems.rack_loop`) on an audio track. Either way the track's effects as on any other |
| Drum rack pads: steps, velocity, swing, humanize, flams, takes | carried over (MIDI notes; or a groove) | every hit at its time and velocity; takes on their own pads' notes. Groove editable: swing and humanize's timing as a groove's Timing and Random (the Random scale measured in Calibrations 3 and 4, at the set's tempo); a swing past 50% stays in the notes |
| Drum rack pads: start, end, tune, decay, level, mute, choke group | carried over (Drum Sampler and pad settings), close | level, velocity and decay set to the laws measured in Calibration 4 (above) |
| Pan | nothing to carry | the mixer has no pan |
| Lock, ratings, recommendations, slot history | not carried | DigitalCrate's own; Live has no counterpart |
