# Plan: drum one-shots checked against their sound

Status: on hold. The check failed a listening test and is switched off: mining doesn't run it, and
`drumcheck --apply` refuses. The dry run, `--undo` and the review queue still work.

What the listen found: of four hits it called clean kicks, two were obvious snares, one a tom and one a kick. The
energy share under 150 Hz is high in nearly every hit cut from a full mix (the bass and low rumble under it carry
most of the raw energy), so it can't tell a kick from a snare or tom. Most hits are also several pieces at once.

What was tried next: ADTOF (a pretrained drum transcription model, run on each hit's source song) was scored against
the hand labels. Its cymbal and open-hat detection was much better than the filed labels, but it heard a kick in a
third of the hits labeled snare, tom or open hat, so its kicks were worse than the filed labels; its weights are also
CC BY-NC-SA, which can't ship with the app. It was dropped.

The way forward is more hand labels (the 108 so far hold only 6 hits filed as Kick), then a check rebuilt and
validated on them, with a listen before anything moves.

## The problem

Drum one-shots get their subtype from which DrumSep pieces jump at the onset (percussion._label), refined by CLAP.
Separation bleed makes that unreliable. Hits labeled "Kick" are often not clean kicks, and other subtypes are worse.
Measured on the library (2,561 one-shots):

- Of 281 Kicks, 73 have less than half their energy under 150 Hz, and 19 have less than a fifth.
- Of 276 "Shaker & Tamb" hits, 66 have three quarters of their energy under 150 Hz and nothing ringing above:
  kicks.
- Of 204 Rides, 110 have no high end still ringing 120 ms after the hit (below -30 dB); so do 42 of 73 Crashes.

Against the 108 hand labels from the drum-label page, the filed subtype has the whole set of pieces right in 24% of
hits.

## What predicts what you hear

One feature at a time, against the hand labels (ROC AUC):

| Piece | Best single feature | AUC |
| --- | --- | --- |
| Kick | share of energy under 150 Hz | 0.91 |
| Ringing cymbal (crash, ride, open hat) | energy above 5 kHz 120-500 ms after the peak, against the peak | 0.93 |
| Snare, rim, clap | share at 150-400 Hz; flatness at 1-5 kHz | 0.72 |
| Closed hat, shaker | share above 5 kHz | 0.80 |
| Tom, hand drum, timpani | low-band decay time | 0.77 |

A logistic model over all 21 features, scored leave-one-out, adds little (kick 0.93, cymbal 0.92), so the check uses
the two strong features as rules. The CLAP classifier trained on the labels (drumclass.py, leave-one-out: kick 0.90,
cymbal 0.86, snare 0.81) names a hit when the sound rules out its filed piece. Loudness weighting (A-weighting, a
high-pass at 60 Hz) made the kick feature worse, not better.

The labels also show something about combos: most hits filed as Kick + Hat or Kick + Snare were heard as a kick
alone. Of the 14 labeled kit hits with three quarters of their energy low and no ringing tail, 9 were labeled a
plain kick and 2 more a kick with something, wherever they were filed.

## Design

- **Evidence** (drumcheck.evidence): kick from the low share (none below 20%, clear above 60%); cymbal from the high
  tail (none below -30 dB, clear above -20 dB); a held low note (the low band within 6 dB of the peak 120-500 ms
  on, no falling pitch) is bass, not a drum.
- **Verdict** (drumcheck.verdict): the filed subtype as piece groups, minus pieces the sound rules out, plus pieces it
  clearly shows. Kick alone (low share at least 75%, no tail) wins over any kit subtype. Tom, hand drum, timpani and
  wood or metal are never called kicks (they're low and boomy too). Shaker & Tamb never gains a cymbal (tambourines
  ring). Any doubt (low share 20-40% on a kick, a tail of -27 to -20 dB under a kick, the model disagreeing) keeps
  the hit where it is and flags it for review.
- **Your word wins:** hits with an override that isn't the check's are skipped; a hit you labeled goes where your
  label says.

## Agreement with the hand labels

`digitalcrate drumcheck --calibrate`, the CLAP model scored leave-one-out:

| | Filed | After the check |
| --- | --- | --- |
| Whole set of pieces right | 26 of 108 (24%) | 40 (37%); the sound alone, 32% |
| Kick present or not | 76% | 81% |
| Snare | 70% | 72% |
| Closed hat | 69% | 76% |
| Cymbal | 69% | 80% |
| Tom | 81% | 82% |

20 hits move; 14 land exactly on the label, and none of the 20 was right where it was filed.

## Applying and undoing

Moves go through the running app (`/api/drumcheck/apply`), which uses recategorise exactly as the browser's
category menu does. The file moves to its new subtype folder; favorites, collections, sketches and the moved-paths
table follow; an override row records the old subtype. Each move is also noted in `drum_review` (kind `auto`) with
the override row it replaced, if any. `/api/drumcheck/undo` (`drumcheck --undo`) moves each back and restores the
override table as it was, skipping hits you've moved since. The app refuses both while any job is running.

Borderline hits are noted in `drum_review` (kind `review`) and queued at `/drumlabel?queue=review`. A label there
moves the hit as your own recategorise would, and trains the classifier.

## Not built

- A snare or closed hat hidden under a kick: no acoustic feature separates them reliably (the snare features score
  0.72), so they're left to review.
- Re-mining a song (percussion._write) still rewrites its hits without looking at overrides. The check runs again on
  the new hits, so they're filed by sound, but a hand move of an old hit is lost.
