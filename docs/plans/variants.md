# Plan: chord variants of a part in Mashup

Status: step 1 built (a chord for every bar of a prepared song, and the key of each stretch; parts are shifted by
the key of their own bars). Step 3 built, reshaped as pitch areas (one-shots and pads first: an area of a track moved
to another chord of the key; docs/guide.md), then for bass, vocals and other tracks (rendered by the server). Since
2026-12 an area is offered every shift, scored note by note (below).
Steps 2 and 4 not built.

## The idea

From one part you like (a pad, say), get a handful of variants that are the same sound on a different chord and
still fit everything else in the mashup. Switch between them by hand, keep them in snapshots, or have the track
step through them as it loops.

## What was looked at

One real case: CFCF, *The Colours of Life*, the Other stem at bar 997.

- The loop there is **A minor** (bars 997 to 999), then F, then C.
- The 110 bars around it use only four chords in the same sound: C (59 bars), G (24), Am (20), F (19). So this
  song already holds the pad on I, V, vi and IV of C major.
- The song is filed as **F minor**, which is right for other stretches of its 40 minutes but wrong here. The mixer
  shifts the part by the filed key, so this stretch is currently shifted as if it were in F minor. Long pieces that
  change key need a key per stretch (below).

Ways to make a variant:

| Way | What it gives | Quality |
| --- | --- | --- |
| **Other bars of the same stem** on a different chord | The same instruments playing another chord of the song | As good as the original: nothing is processed |
| **Transposing the part** to another chord of the key with the same quality (a minor chord to the key's other minor chords, a major to its other majors) | Chords the song never plays | Good within about 5 semitones; the sound's character shifts with it |
| **Changing notes inside the chord** (major to minor, as Melodyne DNA or Pitchmap do) | Any chord | No open-source tool does this well; a student project and research code only. Not pursued |
| **Replaying it**: the pad as a sampler instrument with the chords as MIDI (the existing playable-pads export) | Any chord | Sounds like a sampler, not the record; useful in Live, not in the mixer |

Transposing a sampled chord and keeping to the same chord quality is the long-standing sampler practice (a chain
of the key's major chords, a chain of its minor chords).

## Design

1. **Know the chords.** When a song is prepared, run the chord recognizer already used for pads over its Other and
   Bass stems and keep one chord per bar in its meta. A pass fills this in for songs already prepared.
2. **Local key.** From those chords, a key per stretch of the song (the key whose chords cover the surrounding 16
   to 32 bars best). A part uses its stretch's key, not the song's one filed key.
3. **Variants of a part.** For the part in a track, offer:
   - the same stem's other stretches of the same length that sit on one chord, a different one, in the same local
     key, where the stem is active (most like the current part first, by sound);
   - transpositions of the current part to the key's other chords of the same quality, by the shorter way up or
     down, at most 5 semitones.
   Each is named by its chord and its place in the mashup's key (Am · vi, F · IV), and scored against what the other
   tracks play, as the dice scores parts.
4. **Using them.**
   - A **Chords** entry under the track's ⋯ opens a row of the variants; a click swaps the part in (it goes into
     the track's history, so ↶ returns).
   - **Snapshots** already keep a track's part and pitch, so a variant per snapshot needs nothing new.
   - **A sequence** (later): a track holds up to four variants and steps to the next each time its loop comes
     round, so one track plays a progression. The server renders each; the browser already schedules loops on the
     bar clock.

## Step 1 as built

`digitalcrate/songkeys.py`. The chord recognizer runs over Other + Bass once per song (about a second), and the meta
keeps `chords` (one a bar) and `keys` (`[first bar, pitch class, scale]` per stretch). A stretch's key is the one
whose chords cover it best, with two guards against false changes: the filed key has a head start and a change must
hold for a while; and the stretch's notes (the per-bar chroma, an independent reading) must fit the new key better
than the filed one, by more when the change is to the same tonic in the other mode. On the first 173 songs, 16 leave
their filed key somewhere. Not checked by ear. `digitalcrate stems --chords-only` fills in songs prepared before;
new songs get it as they are prepared.

For step 2, note that chords read from Other + Bass name the harmony (an A minor pad over an F bass reads as F);
variants of a pad may want the chords of Other alone.

## Pitch choices: every shift, note by note (2026-12)

The menu of an area (`stems.pitch_options`) used to stand the sample for one triad or note (its filed chords, else
the best of the 24 triads against its summed notes) and offer only the shifts that moved that onto a chord of the key
of the same kind, within 5 semitones: 2 to 7 choices, scored against each bar's notes summed. A sung line was squeezed
into one triad, and most shifts (a minor chord as the top of a major one, 9ths, a change of chord quality, anything
past 5) were never offered. Now every shift from -12 to 12 is offered and scored (`shift_fits`):

- The sample's notes over time (`notes.line`: 36-bin CQT frames of about 23 ms, named on the sample's own tuning grid,
  the floor off; measured when first asked for, about 20 ms for a short sample, then kept in memory and in a small
  file in the render cache) placed where its hits play them: steps, trim, gate, tape speed or warp, held to the next
  hit round its loop, backwards, and its delay's echoes, each quieter by the feedback.
- Against what the other tracks you hear sound at each quarter bar, each track's notes sharing its level (dB): a
  note's worth is `IV` of the interval to each sounding note (on it 1, a fifth 0.8, a third 0.6, a sixth 0.4 to 0.5,
  a fourth 0.5, a 9th or 7th 0.4, a tritone -0.4, a semitone -0.8 to -1), plus `OUTK` outside the key. A quarter
  where nothing pitched sounds says nothing; a turn where the track rests counts as such (its `every`).
- Ranked with small priors: the track's own pitch first unless another fits clearly better (`STAY` 0.1), shifts down
  a little ahead (`DOWN` 0.06), far shifts behind (`FAR` 0.5 an octave; both raised after A/B listening, where the smaller and the downward shift won near ties). Frames on the beat count a little more
  (`METER`), notes held under `PASS` (0.1 s) less. The menu shows the best 8 and "all 25".
- The dice: a dealt one-shot or pad plays at the key's shift unless another within 7 semitones fits better by
  `DEAL_BY` (0.1) beyond `STAY` (`deal_off`). On the 119 samples kept at their dealt pitch in the saved mashups it
  moves 1. POLICY 10.

How it was measured: every pitch choice in the saved mashups (an area set, or a track's semitones moved) that was not
arranged by an assistant, 20 of them in 6 mashups (from the current list and the daily backups), each scored in its
snapshot with the other tracks as they were, from the pitch the dealer gave it; and the 119 samples kept as dealt.
"Among alternatives" is the rank of the shift chosen among the shifts other than the one it had (the menu's job).

| | old | new, weights chosen on all | new, held out (one mashup at a time) |
| --- | --- | --- | --- |
| choice offered at all | 75% | 100% | 100% |
| among alternatives: first | 45% (of 2 to 6) | 55% (of 24) | 45% (of 24) |
| among alternatives: in the first 3 | 70% | 75% | 70% |
| kept samples: their pitch ranked first | 78% | 95% | 99% |

Too few choices to tell small differences apart (one choice is 5 points). Tried and left out: the other one-shot
tracks by the notes they sound at each quarter (worse: 45% first), the per-chord-tone weights `cycle_target` uses
for the dice (worse on every measure), each quarter's best note scaled to 1 (worse). The dice's own fit and the
best-fits lists still judge samples at the key's shift, by their summed notes against each bar (`_fit_samples`):
scoring every sample of the pool at every shift is the next step if wanted.

## Order

1. Chords per bar and the local key (also fixes parts of long pieces being shifted by the wrong key).
2. The Chords row with same-song variants.
3. Transposed variants.
4. The sequence.

## Risks

- The chord recognizer names major and minor triads only; sevenths and suspended chords come out as the nearest
  triad, which is fine for grouping but not for naming.
- A bass line under a variant still plays the old root. The fit score will show it; the variants could be offered
  for the Bass track in the same step.
