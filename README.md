# DigitalCrate

<img src="digitalcrate/static/icon.png" alt="DigitalCrate icon" width="140" align="right">

[![tests](https://github.com/jaredhuling/DigitalCrate/actions/workflows/tests.yml/badge.svg)](https://github.com/jaredhuling/DigitalCrate/actions/workflows/tests.yml)

**Turn your record collection into a playable sample library.** DigitalCrate listens to the music you own, cuts out the
clean moments (exposed vocals, pads, chords, textures, drum hits), tags them by key, tempo, instrument and mood, and
gives you a studio to find, combine and shape them before they go into Ableton Live.

https://github.com/user-attachments/assets/6406cee2-f2c2-48e7-9744-504504cb812e

- **Mine** vocals, pads, chords, melodies, textures and drums from your own music.
- **Find** sounds by category, key or mood, by describing them, or by what fits a track you're making.
- **Combine** them in a sketchpad that keeps everything in key and on the grid, or build a track from the stems of
  different songs in Mashup.
- **Export** to Ableton: organized folders, stems, MIDI, Drum Racks and Live sets with editable devices.
- **Learn your taste** from stars, skips and listening, and rank what you haven't heard yet.

## Install

Mac with Apple Silicon. Paste into Terminal:

```bash
curl -fsSL https://raw.githubusercontent.com/jaredhuling/DigitalCrate/main/install.sh | bash
```

This installs the latest release of **DigitalCrate** in Applications. Run the command again to update. To follow
the newest code instead of releases, put `DIGITALCRATE_CHANNEL=main` before `bash`.

<details>
<summary>Install by hand / command line</summary>

```bash
git clone https://github.com/jaredhuling/DigitalCrate.git digitalcrate && cd digitalcrate
uv venv --python 3.11 .venv
uv pip install --python .venv/bin/python --no-deps -r requirements.lock
uv pip install --python .venv/bin/python --no-deps -e .
cp digitalcrate.example.toml digitalcrate.toml      # your music folder, where the library goes

source .venv/bin/activate
digitalcrate scan && digitalcrate scout             # catalog, then rank tracks
digitalcrate process --top 200                      # mine the 200 most promising
digitalcrate build && digitalcrate serve            # → http://localhost:8765
```

`--no-deps` is deliberate: one dependency pins a version that no longer installs. The first run downloads a few GB of
models.
</details>

## A first session

1. **Point it at your music.** The first time you open it, DigitalCrate asks for your music folder and how big a
   first batch to mine (10, 25 or 60 songs, about 10 minutes to an hour). It listens to a few hundred of your songs,
   mines the most promising, and opens the library.
2. **Listen.** In **Samples**, pick a tab such as Vocals or Pads. **↓** and **↑** preview as you move. **★** (F) keeps
   a sample, **✕** (X) hides it. A dozen of these give the taste model something to rank by.
3. **Follow a lead.** Select a sample: **Goes well with** lists what fits it, **⧉** plays a pair, and **💡 why this?**
   says why it was recommended.
4. **Sketch.** Press **A** to add samples to the **Sketchpad**, or open a ready-made kit from **Kits & sketches**.
   They play in one key and tempo. **⇩ Live set** sends the sketch to Ableton.
5. **Take one to Live.** Drag a row into Live by the grip at its left edge.
6. **Try Mashup.** It needs songs prepared as stems. Tick **also prepare them for Mashup** on the **⚙ Processing**
   tab, or run `digitalcrate stems`. Then open **🎛 Mashup**, deal parts with the die, keep a mix with **📸 snapshot**,
   and write it out with **⇩ Ableton**.

The **?** buttons in the app explain each feature in place.

## Features

### Browse

![Browsing: category tabs, ↓ to preview, why the taste model picked a sample, "goes well with", the Artists view](docs/img/browse-2.gif)

- Tabs for vocals, pads, strings & orchestral, chords, melodies, textures, bass and drums, plus an **Artists** view
  (artist → album → song) and a daily **🎲 Crate**.
- **★** keeps a sample, **✕** hides it; both teach the taste model.
- **Pads** hold one or two chords and loop seamlessly; **🎹 playable** turns one into a Simpler instrument tuned to
  its chord, with its chords as MIDI.
- **Goes well with** lists samples that fit by key, tempo and sound; **⧉** plays a pair together.
- **🔁 takes** groups a sound that comes round again in its song (the same hit, the same sung words, the same chord).
- **🕘 Recent actions** undoes anything.
- Arrow keys preview as you move; drag a row into Live by the grip at its left edge (⌥-drag for Finder).

### Sketchpad

![Sketchpad: trimming, faders, tempo matching](docs/img/sketch-2.gif)

- Layer up to 8 samples, all conformed to the project key and tempo.
- Trim, fade, loop, solo and mix each lane; match a loop's tempo or re-align it to the beat.
- Lay out sections (`AABA`) and choose which lanes play in each.
- Export as a bounce, stems, or an Ableton Live set. Full undo; ready-made **kits** to start from.

### Drum lane

![Building a kit around one kick, then velocity, a flam and humanize while it plays](docs/img/drumlane-2.gif)

- A 16-step sequencer for mined drum hits: velocity, flams, swing, humanize, choke groups and round-robin takes.
- **🔎 complete the kit** finds hits that sound recorded together. It compares how hits were recorded, not what drum
  they are, so a kick, snare and hat from different songs sit together. **🥁 build a kit around this** starts from
  any one hit.
- **🥁 slice into pads** cuts a drum loop into hits you can re-sequence.
- Export a Drum Rack plus a MIDI clip of the pattern.

### Mashup

**🎛 Mashup** (a prototype) builds a track out of stems from different songs. Each track plays one part (drums, tops,
bass, vocals or other) from a song of yours, all on one tempo and key, up to 48 tracks. The die on each track deals a
part that fits what's playing, and learns from what you keep and throw out.

- **Best fits…** lists a track's candidate parts in ranked order instead of a random deal. **More from this song…**
  lists the other samples cut from a one-shot's song.
- **One-shot**, **pad** and **drum rack** tracks play library samples on a step grid. One-shots and pads are shifted
  to the key. **Play it as a one-shot** turns any stem part into a one-shot track.
- **Splice pieces…** builds a part from pieces of its song: reorder, reverse, stretch, repeat, rests and crossfades.
- **Shape** fades a loop in and out and plays it backwards. **Pitch areas** move part of a track to another chord.
- **📸 snapshots** keep a mix, and the **▶ play strip** blends from one to the next.
- The heart on a track keeps its part in **Layers**, a panel of your favorite parts with tags and search, to put
  into any mashup.
- **⇩ Ableton** writes a Live set with a scene per snapshot and Live's own devices set to match your effects.

The [guide](docs/guide.md#mashup) has the detail.

### Chords

![Chord suggestions with the keyboard following the progression](docs/img/chords-2.gif)

- Progressions that fit any sample's notes, colored by its mood, with a keyboard display.
- Basslines (roots, root–fifth, walking…) to go with them.
- Export as MIDI or render straight into the sketchpad.

### Pads and Drum Racks

![Slicing a vocal into pads and recording a pattern](docs/img/pads-2.gif)

- **🎹 pads** slices a sample onto keys like an MPC; play it and record a quantized pattern.
- **🥁** next to any song, album or artist opens its drums as a playable rack, exportable to Ableton.

![Opening a song's Drum Rack and playing its pads](docs/img/drums-2.gif)

### Search

- **By sound:** "dusty piano chords, melancholy, -drums".
- **🎧 feels like…** a YouTube link or a song; finds samples with the same feel (nothing is sampled from it).
- **🎚 fits my track:** drop in a bounce of your own song. Samples come back ranked by how far they'd need to be
  shifted and stretched and how well they match its sound, each saying why. Your file is analyzed and deleted.
- **🌌 Galaxy** map of every sample, and search through transcribed lyrics.

### Editing

- An editor for trims, stretch, pitch (clean or tape), fades, reverse and seamless loops, plus your own AU and VST3
  effects.
- **✨ Suggested edits:** a dozen candidate edits (stretch, tape pitch, filters, your plugins) are rendered and scored
  by the taste model. You hear the best few, rate them, and it learns how strong you like each move.

### Taste

- ★, ✕, replays, skips, listening time and the parts you keep in Mashup train one shared model. It ranks samples,
  kits and edits, and has a say in the Mashup dice.
- **💡 why this?** shows what pushed a sample up or down and which of your favorites it's closest to.
- The **🧠 Taste** page reports its held-out accuracy and lists the samples that would teach it the most.
  `digitalcrate reco eval` measures how well each recommender predicts you ([plan](docs/plans/recommend.md)).

### Scout

- **🔭 Scout** searches YouTube for new music to sample and listens to each result. It scores each one for raw
  singing, sustained pads, or your styles (400 Discogs styles, learned from the songs you like).
- **🔭 more** digs through a good find's channel. ✕ and **add source** teach the ranking.
- Once a day it brings you a few new finds by itself.

### Mining and organizing

- **⚙ Processing** starts and watches mining runs, with a preview: new artists, most promising tracks, or more like
  your favorites.
- **Clean sources:** songs that MusicBrainz lists as sample-based are skipped, so you're never re-sampling a sample.
- **Collections**, and **sets** of favorites that fit together.
- MIDI-controller mapping and nightly backups.

## Pipeline

Each track is analyzed for tempo, beats and key, split into stems when drums or bass are in the way, and cut into
phrases, chops, loops and one-shots. Each candidate is scored for how clean and exposed it is, and only the good ones
are kept. CLAP embeddings power search, the taste model and "goes well with"; everything runs locally.

The **[guide](docs/guide.md)** covers every feature, how it works, the command line and configuration.

## Limitations

- **macOS on Apple Silicon only.**
- Built for **Ableton Live 12** (Drum Racks and Live sets use its own templates).
- Separation is very good, not perfect: listen before you commit.
- Local and single-user.

## Tests

```bash
uv pip install --python .venv/bin/python -e ".[dev]"
pytest            # unit tests (seconds)
pytest --slow     # end to end on a synthetic track
pytest --ui       # the app in a real browser (once: playwright install chromium)
```

## Credits and license

Built on [Demucs](https://github.com/facebookresearch/demucs),
[audio-separator](https://github.com/nomadkaraoke/python-audio-separator),
[LAION CLAP](https://github.com/LAION-AI/CLAP), [Essentia](https://essentia.upf.edu), [librosa](https://librosa.org),
[Rubber Band](https://breakfastquay.com/rubberband/), [Signalsmith Stretch](https://signalsmith-audio.co.uk/code/stretch/),
[WORLD](https://github.com/mmorise/World), [OpenVPI vocoders](https://github.com/openvpi/vocoders),
[basic-pitch](https://github.com/spotify/basic-pitch), [aalink](https://github.com/artfwo/aalink),
[yt-dlp](https://github.com/yt-dlp/yt-dlp), [Parselmouth](https://github.com/YannickJadoul/Parselmouth),
[mlx-whisper](https://github.com/ml-explore/mlx-examples), [Beat This!](https://github.com/CPJKU/beat_this),
[Pedalboard](https://github.com/spotify/pedalboard), [MusicBrainz](https://musicbrainz.org) and
[ListenBrainz](https://listenbrainz.org). Model licenses: [`models/README.md`](models/README.md).

**License:** [AGPL-3.0](LICENSE) (Essentia is AGPL-3.0).
