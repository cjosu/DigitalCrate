# Plan: Mashup, the stem mixer (recombine drums, bass, vocals and the rest from different songs)

Status: phase 1 built, and from phase 2: half/double time, bar rotation, the still-harmony preference, choosing a song
yourself, saving combinations. Still to do: per-bar warping, grain- and section-aware picking, export.

How a slot looks and is played: [tracks.md](tracks.md).

Snapshots, blends between them and the low-end duck: [blend.md](blend.md).
Tops are the fifth part of a song. See [tracks.md](tracks.md).

## The idea

Slots that each play one stem (**drums**, **bass**, **vocals** or **other**): four to start with, up to eight, and
any slot's role can be changed. Each pulls a few bars of that stem from a different song.
Everything is stretched to one tempo and shifted to one key, loops in sync, and has its own loop position and
length, pitch, volume, EQ and delay. **🎲** on a slot pulls a new part that fits what's playing; **🎲 all** deals a
whole new combination. The mixer recommends parts, and learns from what you keep, rate and throw away.

## Design

**1. A stem library.** Songs are separated once (`htdemucs_ft`) and kept as four full-length FLAC stems under
`_data/stems/t<track>/`, with what the mixer needs to know about them:
- bar lines (Beat This!), tempo and key, as mining finds them;
- per bar and stem: how active the stem is (so loops start where something plays);
- per bar: the harmony (a 12-note chroma of bass + vocals + other), so two songs can be compared bar by bar;
- per stem: a sound embedding (CLAP), for learning what you like.

Songs come from your favorites' sources plus random mined songs. Reference-only artists are never used; hip-hop
contributes vocals only (the source policy).

**2. Rendering a part.** A part is (song, stem, first bar, bars). The server cuts those bars from the stem and
stretches them to exactly that many bars at the mixer's tempo (Signalsmith; Re-Pitch when nothing needs stretching),
shifted by the slot's semitones. Drums are never pitch-shifted. Parts are cached, so a part renders once (well under
a second for 4 bars).
*Pitch areas* (`pr`: [[a, b, semis], ...] in 16th steps of the loop as it plays, a splice's pieces one after the
other) move steps of a bass, vocals or other part further. With areas the render is segmented: output step s maps to
source frame s / L * S, so each run of steps at one shift is stretched on its own (one Signalsmith pass, with about
150 ms of the loop either side as context, read round the loop point), cut to its span and run 30 ms on into the next
run, which fades in over it (equal power, as a splice's joins); a run across the loop point is one run. The output is
exactly as long as without areas. The cache key gets "|p" + the areas as text only when there are any, so a part
without areas renders and caches exactly as before. Render time grows by about 0.3 s of audio per run.

**3. Playing.** The browser loops each rendered part sample-accurately on one shared bar clock (as the sketchpad
does). A new part comes in at the right place in the bar, not from its start. Per slot, live in the browser: volume,
mute, solo, a 3-band EQ, and a tempo-synced delay.

**4. Harmony.** Matching keys is not enough: a bass line follows its own song's chords.
- *Key:* every pitched slot is shifted by the smallest interval that brings its song's key to the mixer's key
  (relative major and minor count as the same), plus your own offset.
- *Fit:* two parts are compared bar by bar: the cosine of their chromas after transposition, looped to a common
  length. 1.0 means the same notes in every bar. The mixer shows the fit of what's playing.
- *Picking:* a new part for a pitched slot is chosen to fit the pitched parts already playing.
- *Rotation:* a candidate is also tried starting 1-3 bars later, and the start whose chords line up best wins.
- *Still harmony:* bass and other parts that sit on one or two chords score higher (they clash less).
- *Tempo:* a song near twice or half the mixer's tempo plays half-time or double-time (two of its bars per bar, or
  one over two), which greatly widens what can combine.
- To do: an option to keep bass and other from one song.

**5. Recommendations that learn.** Every candidate part gets a score:
- how active the stem is in those bars;
- how little it has to be stretched and shifted (drums smear beyond about ±15%; voices beyond about ±3 semitones);
- harmony fit with the pitched parts already playing;
- how close its sound is to parts you liked, minus parts you disliked (CLAP);
- how still its own harmony is (bass and other).

🎲 draws from the best-scoring parts with some randomness, so it explores. What teaches it:
- **👍 / 👎** on the whole combination (strong, every slot);
- **saving** a combination (the strongest yes);
- **re-rolling** a slot within a few seconds, or **removing** a part (weak "not this");
- **keeping** a part playing for a while, and **locking** it (weak "yes").

The weights start as sensible guesses and are refitted (ridge logistic regression, pulled toward the guesses) once
there are a dozen ratings, then after each new one. The mixer says how many ratings it has learned from.

**6. One-shots.** A slot can also play a library sample at chosen steps of a cycle of bars (a vocal chop in the
middle of bar 2, a stab at the end of bar 4). The dice chooses by how well the sample's notes sit on the chords of
some bar, after shifting to the key, plus the sample taste model's score (capped, or your favorites would be all you
get); the first hit goes on the bar it fits best. Hits are scheduled on the mixer's bar clock through the slot's own
chain, so volume, EQ, delay and reverb apply. Not yet: one-shot slots in the play-strip view (snapshots keep them,
the strip doesn't play them), and learning from which one-shots you keep beyond counting as a listen.

**How a sample's fit is scored** (one-shots and pads; `notes.py`, `stems.cycle_target`). Each sample's notes are
measured at 36 positions an octave, which gives its tuning (cents off the grid, and how steady) and the share of its
energy on each note, read on its own grid with the floor taken off. Each bar of the cycle gets a worth per note from
what the other tracks play: 1 for a chord tone (the chords of the stem parts' own bars, shifted as the parts are, and
the notes that stand out in the other one-shot and pad tracks), 0.25 for another note of the key, 0 for a note of the
key a semitone above a chord tone, -1 for a note outside the key. A chord tone a semitone from another chord tone of
the bar counts 0.5: two tracks whose chords disagree (a D chord over an F#m bass) make both notes of the rub chord tones,
and counted in full a sample on D and C# tied at 95-100% with one on the F# and A both chords share (in one mix the
40 best all sat at 95-100%; with the rub counted half, the 40 best had 60% less of their sound a semitone or a tritone
from the bed's main notes, rendered and measured). The fit is the sample's shares times those worths,
cut to 0..1. A sample that sits steadily 8 cents or more off the other tracks' tuning is dealt with the cents that
bring it in; where that retune crosses half a semitone (+40 cents raised 42) its notes are counted a semitone up,
where they will sound. The other one-shot and pad tracks' notes are counted where they play now: shifted from the
sample's filed key to the mixer's current key plus their offset, not by the semitones stored when they were dealt
(stale once the key moved). Only the tracks you hear count: a muted track, or one soloed away, is no harmony and no
part of the shared tuning (in the saved mixes, where many tracks are muted, this moved 58 of 131 fits by more than
0.1). Each track is read as it loops: a stem part over all its bars (a splice over its pieces, a rest adding nothing),
a one-shot on its own cycle and how often it comes, a pad held through, a stem part turned into a one-shot where its
hits fall. Over the length where they all come round together (at most 32 bars), each bar of the sample's cycle gets
the mean worth of the bars it plays over: a note is a full chord tone only if it is one every time (this moved 9 of
131). The fit and the shift shown on a one-shot or pad track follow the mix as it changes, without a new deal. The
earlier fit (the cosine of two 12-note chromas) matched vague samples to any harmony at 95-98% and ignored tuning; it
stays selectable (`fit: old` in `_data/reco/settings.json`). The logged deals can't tell the two apart yet (14 kept
one-shots of 144 dealt): this one is judged by ear. On 40 steady samples the tuning agreed with a pitch tracker within
15 cents for 85%.
A sample's shares are made after its floor is taken off, so a sample that is mostly noise, with a little more on the
right notes, scored like a clear chord, as a stem part's bars did. Each sample now also has a clarity, the share of
its energy above its median (from its 36-position measure; the 12-note chroma until it is measured), and its fit is
taken toward 0.25 below a clarity of 0.4: fit x c + 0.25 x (1 - c), c = clarity / 0.4 at most 1 (percussion as it
was). The library's measured samples run 0.19 / 0.44 / 0.82 (10th / 50th / 90th percentile), the same range as a bar's.
Saved one-shot and pad samples against every other sample of their pool, fitted to the rest of their saved mix (33
distinct, 27 one-shots, 5 pads, 1 vocal): the saved sample ranked above a random candidate 72.5% of the time [61, 82]
before, 74.0% [64, 83] after (+1.6 points [-1.9, +4.5]); thresholds 0.2-0.5 all measured +0.6 to +1.6, 0.6 +0.3;
taken toward 0 instead of 0.25 measured a little worse (-0.2), toward 0.5 a little better (+2.9 [-0.6, +7.0]), all
within the noise of 33 samples, so 0.25 is kept to match the stem parts. Unlike the logged deals, the saved mixes do
separate the fits. In a saved mix (4 stem parts, 10 one-shots, a pad) the best fits for an empty 1-bar one-shot
track had seven samples of clarity under 0.4 in its top 12, all at 0.96-1.00 (the first two at 0.07 and 0.13); after,
the five under 0.3 rank 516th to 3347th, the two at 0.37 43rd and 49th, and the new top 12 run 0.95-0.98 at clarity 0.40-0.97. For an empty 4-bar pad track two left the top 12 (clarity 0.34
and 0.37, to 144th and 486th); the new top 12 run 0.98-0.995 at clarity 0.40-0.82.

**How a stem part's fit is scored** (`stems.part_fit`, `stemfit: new | chords | old`). Half from its chords, half
from the notes its bars play. The chords: each bar's chord (its three strongest notes where no chord is known) against
the same per-bar worths, read the same way over the tracks you hear: 1 when every chord tone is one of the other
tracks', 0.5 when none is but all are in the key, 0 when all are outside it. The notes: each bar's 12-note harmony on
file (the song's bass, vocals and other together), its floor (the bar's median) taken off and made into shares, times
the worths a one-shot's notes get (1 a chord tone, 0.25 in the key, 0 a semitone above a chord tone, -1 outside the
key), cut to 0..1 and averaged over the bars that sound; read at the bars, semitones and cents the chords are. A bar
named by its chord alone ties every part of one chord that lands on the others' at 1.0: with several tracks playing,
the best-fits list for an empty 4-bar other track in a saved mix showed 127 of 320 songs at 100%, in no order, one of
them at 35% by the notes it plays (G and A natural against A flat). With the notes counted none of the 320 is at
100%, the top 12 run 0.95 to 0.99 with no ties, and that part falls from 16th to 234th. The chords alone stay
selectable (`stemfit: chords`).
One-shot and pad tracks count as harmony here too. A part from a song that sits steadily 8 cents or more off the
others' tuning is dealt with the cents that bring it in. Where the others' tuning is across the half-semitone line
from the song's (+45 against -45), it is brought in the long way (+90, not -10, which would play its C as their B), so
its named notes sound where they are scored; a part already in that was tuned the short way is scored a semitone off,
where it sounds. No saved pair of parts is like that; 3.4% of the library's song pairs are. Its takes are ranked, and
what you do with it logged, at the semitones and cents it plays at. Measured on the saved mixes (20-22 distinct saved
parts, the same song elsewhere in the mix left out): as a feature, chord overlap ranked the saved part above a random
candidate 74% of the time [67, 81] and tuning closeness 74% [65, 83], the cosine of the bars' chromas it replaces 54%
[44, 65]. In the dice itself (the saved song's best part against every other song's), the fit went from 0.52 to 0.65
(+0.13 [-0.03, +0.30]) and the whole score from 0.66 to 0.69 (+0.035 [-0.006, +0.073]): better, the interval touching
zero, so not shown by the switching rule; it is on by request, to judge by ear, and the old fit stays selectable.
Counting the notes was measured the same way (28 distinct saved parts against every other song's four most active
stretches, 95% bootstrap intervals over the parts): the saved part ranked above a random candidate 83% of the time
[75, 90] against 78% [70, 84] by the chords alone, +5.4 points [+1.6, +9.0]; the notes alone gave 80%, the lower of
the two 81%, a third notes and two thirds chords the same as half and half. In the dice (the saved song's best part
against every other song's best, 27 parts), the saved song's rank by fit went from the 72nd to the 78th percentile
(+6 [-1, +13]) and by whole score from the 78th to the 80th (+2.2 [+0.3, +4.0]). Fits run lower than before (the saved
parts' mean 0.89 to 0.80), as the notes rarely all land on chord tones. A roll or best-fits list over the library's
335 songs takes about 0.19 s, up from 0.12 s.
A bar's shares are made after the floor is taken off, so a bar that is mostly noise, with a little more on the right
notes, scored like a clear chord: by ear two of that list's top 12 were way off, both chaotic (a busy dance track,
a live jazz jam). Each bar now also has a clarity, the share of its chroma's energy above its median (the library's
clear parts about 0.4-0.7, chaotic ones 0.2-0.3), and its notes score is taken toward 0.25 (an in-key note's worth)
below a clarity of 0.4: score x c + 0.25 x (1 - c), c = clarity / 0.4 at most 1. Chosen on the saved mixes (29 parts
by then, the half-and-half fit at 83.8%) over thresholds 0.2-0.5, toward 0 or 0.25, with and without discounting the
chord half too: this one ranked the saved part above a random candidate 85.5% of the time [77.7, 91.5], +1.7 points
[+0.1, +3.3]; every threshold measured a little better, from +1.1 to +1.7. Discounting the chord half as well
measured worse at every threshold from 0.3 up (84.6% here), so the chord name is taken at its word. In the dice (28
parts, against the chords alone) the saved song's rank by fit went from the 73rd to the 83rd percentile (+10 [+3,
+17]), by whole score from the 79th to the 82nd (+3.4 [+1.4, +5.5]). On one saved mix's list the two parts heard
as off fell from 2nd and 12th to 60th and 34th, and the two other chaotic ones in the top 12 dropped out of it; the
new top 12's bars have clarity 0.37-0.69.

## Limits

- Separation artifacts show more in an exposed stem than in a mix (see separation grain).
- Tempo changes inside the chosen bars are averaged out (one stretch per part, not one per bar).
- A song with a wrong key or downbeat on file gives parts that clash or start mid-bar; the fit score catches the first.

## Phases

1. **Prototype (built):** library pass for ~100 songs, the four slots with 🎲, lock, loop position and length, pitch,
   volume, mute/solo, EQ, delay, harmony fit, 👍/👎 and the learning score.
2. **Smarter:** static-harmony preference, bar rotation for fit, per-bar warping, grain-aware picking, sections
   (prefer exposed sections for vocals), "more like this slot".
3. **Out of the mixer:** bounce a combination to a sample or the sketchpad; export a Live set with each stem on its
   own track, warped.

## Open questions

- Should a liked combination be saved as a sketch, a sample, or its own kind of thing?
- How much should the mixer explore (new songs) against exploit (songs whose parts you've liked)?
