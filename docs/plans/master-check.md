# Plan: Master check

Status: built (`digitalcrate/master.py`, `/api/master`, the Master check panel in `studio.js`); tests in
`tests/test_master.py` and `tests/test_ui.py`.

## The idea

A musician with a finished mix and no mastering experience wants to know two things: is it ready, and if not, what
exactly to do in Live. The panel answers the first in one line and the second as a short list of devices on the Main
track. Every number comes with a verdict and a reason, and "nothing to do" is a real answer: a quiet ambient piece
is not told to get loud.

## What it measures

`master.measure_audio` works in 30 s blocks, so memory stays small for long tracks (an 11-minute mix: about 4 s).

| Measurement | How |
|---|---|
| Integrated loudness | ITU-R BS.1770: K-weighting, 400 ms blocks every 100 ms, gates at -70 LUFS and -10 LU |
| Short-term loudness, loudness range | 3 s windows every 100 ms; range = 95th minus 10th percentile after a -20 LU gate |
| True peak | 4x oversampling (polyphase), in blocks with a margin |
| Clipping | runs of 4 or more samples at the file's own peak (also clipping that was turned down later) |
| Band shares, octave balance | Welch spectrum of the mid signal (Hann, 2^15, 50% overlap) |
| Width | side vs mid energy and L-R correlation, for the whole mix and below 120 Hz (4th-order low pass) |
| DC, edges | channel means; peak per 10 ms against -60 dBFS for lead-in and tail; first and last few ms; fade length from the short-term curve |

## The advice

- Loudness aims at -14 LUFS (Spotify, YouTube) and mentions -16 (Apple Music). Gain is suggested only up to what the
  true peak allows at -1 dBTP; a limiter is suggested only for up to 4 dB more and only when the material is not
  dynamic (loudness range under 8 LU and peaks less than 16 dB above the average). Otherwise: turn up as far as the
  peaks allow and stop.
- A loud master gets "it will be turned down"; one louder than -9 LUFS also gets "ease off the limiter".
- Peaks-to-loudness under 8 dB reads as squashed. A very even mix with intact peaks gets "add no compression".
- Without a reference, tone is described, never judged. With references, band differences of 3 dB or more are worth
  a look, phrased as optional ("a different balance can be the point").
- A recording from the mixer skips the start and ending, which a recording doesn't have.

## Inputs and privacy

A path on disk, a dropped file (decoded in a temporary folder that is removed straight after), or the Mashup as it
plays (the mixer's output recorded in the browser with a ScriptProcessor tap, sent as a WAV). References are measured
the same way and never copied; only their paths are remembered in the browser, and the measurements live in memory
for the session. Nothing derived from a reference is written to the library or the repository.

## Why not a job

The analysis loads no models and needs little memory, so it runs in the request (one at a time, behind a lock) like
"fits my track", not as a background job: the one-heavy-job rule is about model-loading jobs.
