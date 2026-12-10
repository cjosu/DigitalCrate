# DigitalCrate guide

Everything the [README](../README.md) skips. The small **?** buttons in the app explain features in place too.

New to it? The [3-minute video](../README.md) at the top of the README shows the main features with sound.

## Contents

- [First session](#first-session)
- [Browse](#browse) · [Sketchpad](#sketchpad) · [Drum lane](#drum-lane) · [Chords](#chords) · [Pads](#pads) ·
  [Drum Racks from songs](#drum-racks-from-songs) · [Drum check](#drum-check)
- [Mashup](#mashup): [getting started](#getting-started) · [tracks and parts](#tracks-and-parts) ·
  [mixing and effects](#mixing-and-effects) · [Spatial FX](#spatial-fx) · [the dice and fits](#the-dice-and-fits) ·
  [one-shots and pads](#one-shots-and-pads) · [drum rack tracks](#drum-rack-tracks) · [Step Slicer tracks](#step-slicer-tracks) ·
  [Vocal Chopper tracks](#vocal-chopper-tracks) ·
  [shaping and splicing](#shaping-and-splicing) · [snapshots and the play strip](#snapshots-and-the-play-strip) ·
  [layers](#layers) · [export to Ableton](#export-to-ableton) · [how Mashup works](#how-mashup-works)
- [Search](#search) · [Editing](#editing) · [Taste](#taste) · [Scout](#scout) · [Organizing](#organizing) ·
  [Mining](#mining-and-sources) · [Export](#export) · [Master check](#master-check) · [Keyboard and MIDI](#keyboard-and-midi)
- [How it works](#how-it-works) · [Command line](#command-line) · [Library on disk](#the-library-on-disk) ·
  [Configuration](#configuration)

## First session

1. **Setup.** The first time you open the app, it asks for your music folder (only read, never changed) and where the
   library goes. Choose a first batch of 10, 25 or 60 songs (about 10 minutes to an hour). It listens to a few
   hundred songs, mines the most promising, and opens the library. The first run also downloads its listening models
   (about 2 GB).
2. **Rate as you listen.** In **Samples**, pick a category tab. ↓ / ↑ (J / K) preview as you move. **F** stars a
   sample, **X** hides it. Each one teaches the [taste model](#taste); sort by *for you* once you have a few.
3. **Find partners.** Select a sample. **Goes well with** lists what fits it, **⧉** plays the pair, **💡 why this?**
   explains the pick.
4. **Sketch.** **A** adds the sample to the [Sketchpad](#sketchpad); **Kits & sketches** has ready-made kits.
   **⇩ Live set** writes it for Ableton, or drag a single row into Live by its grip.
5. **Mashup.** Prepare some songs (tick **also prepare them for Mashup** on **⚙ Processing**, or run
   `digitalcrate stems`), then open **🎛 Mashup** and see [getting started](#getting-started).
6. **More music.** **⚙ Processing** mines more of your library; **🔭 Scout** finds new sources on YouTube.

## Browse

- **Tabs** for each category (with counts), **🎲 Crate**, an **Artists** view (artist → album → song), and filters for
  *this track · this album · this artist* in the sample panel.
- **★** keeps a sample (linked into `Favorites/`); **✕** means *not for me*: it disappears and teaches the taste model.
- **🗑 delete** removes a sample; *Same song* deletes everything cut from a song (favorites and edits are kept).
  Deleted files go to a trash folder until `digitalcrate trash --empty`.
- **Goes well with** lists partners scored on key (Camelot wheel and the notes actually played), tempo, role and sound.
  **⧉** plays a pair together, **💾** saves it as a sketch.
- **🕘 Recent actions** lists every ★, ✕, category move, collection change and delete, each with undo.
- **Added recently** narrows any sort to the latest run, day or week.
- **∞ hold** on a pad, drone or held chord plays it and holds it on its seamless loop until you stop it.
- **🔁 takes:** a sample that comes round again in its song (the same drum hit, the same sung words, the same chord)
  is grouped with its other takes. Click the tag on a row to hear them back to back; the sample panel lists them with
  **▶ play all**, and **T** steps to the next take.
- **Pads** are sounds that hold one or two chords and keep still, so they loop and can be played. Sustained samples
  that move through more chords live in **Strings & Orchestral** (orchestral passages) or **Chords & Keys** (synth
  progressions); one-shots that die away (a struck key, a pluck) are in Chords & Keys. The panel shows a sample's own
  chords (*Fm → D♭*).
- **🎹 playable** (pads, strings, chords) makes an instrument for Live in `Playable pads/`: a Simpler preset tuned to
  the sample's chord, so each key plays it from that note and holds it on its loop, plus its chords as a MIDI clip to
  start from. **♪ MIDI** transcribes its actual notes.
- **Sections:** with song sections found, a filter picks samples from the intro, verse, chorus, a break or the
  outro (*intro · break · outro* are where songs are most exposed), and the panel says where a sample comes from.
- **Drag into Live** by the grip, the column of dots at the left edge of each sample row: press it and pull. A click
  on the grip selects the row.
  - A web page can't hand Live a file itself. So as the pointer comes onto a row, a small helper lays a native copy
    of the grip exactly over it (it lights up in the accent color). Pressing it starts a real file drag, the same as
    dragging from Finder, and Live shows where the sample will land.
  - ⌥-drag a row for the page's own drag (Finder and the desktop take it, Live doesn't). **↗ Finder** shows the file.
  - **⇱ to Live** opens a small window that holds the selected sample as a real file, to drag from if the grip ever
    doesn't take. It follows the sample you select until you close it.
  - The helper is built on first use and needs Xcode's command-line tools. The server log has a line for each drag
    (`drag window: dropped on Live, taken`).

## Sketchpad

Up to 8 lanes, in the project key and tempo. Open a kit in it or add samples with **＋**.

- **Timing:** amber lines are the project's bars and beats; white ticks are the clip's attacks. Rhythmic clips can
  **⟷ match tempo**; **↺ re-align** puts a selection's first attack on the beat; ⌥-drag slides a lane.
- **Per lane:** trim, on/off, solo, fades, repeat every N bars, keep its own key, and a relative fader (all start at 0 dB).
- **∞ hold** (in a lane's ⋯) sustains the lane for the whole repeat length, so a 3-second pad becomes a 4-bar bed.
  It goes round the sample's seamless loop when the library found one inside the part you use, else round a
  crossfaded loop of that part: the attack plays once and the body after it loops.
- **Tempo:** − / +, type it, or tap.
- **Arrangement:** type sections (`AABA`) and their length, then tick the sections each lane plays in.
- **Undo:** ↶ ↷ (⌘Z / ⌘⇧Z). **save •** turns amber with unsaved changes (⌘S). The sketch survives a refresh.
- **▾ hide** keeps it playing behind a small bar; samples you play are heard over it.
- **Out:** save, bounce to a new sample, **⇩ stems** (one WAV per lane, aligned from bar 1), or **⇩ Live set**
  (one track per lane, clips where it plays).
- **Kits** are dealt for you: a vocal the taste model likes, plus parts from other songs that fit it. **↻ new kits**
  deals again.

## Drum lane

Drum one-shots you add become pads in a step sequencer (16 steps a bar, 1 or 2 bars).

- **Steps:** click for on → soft → off; scroll for exact velocity; ⌥-click for a flam.
- **Feel:** swing, humanize, and choke groups (closed hat cuts off open hat).
- **🔁 takes** (round robin): a pad alternates between other hits of the same drum from the same song, so repeated
  hits sound played rather than copied. The rack export puts each take on its own pad and the MIDI follows the
  same order.
  - By default the takes play **in turn** (main, 2, 3, main…). **Shuffled** plays every take once in a random order,
    then a new order, never the same take twice running; 🎲 gives a different shuffle. Both play the same way every
    time, so bounces and exports match what you heard.
  - **⇧-click a step** to pin it to one take (the step shows its number); ⇧-click again to move on, back to auto.
  - The takes row under the pad plays each take (▶ 1, ▶ 2…), and **★** makes one the main hit. 🔁 shows or hides
    the row; **off** goes back to one take.
- **✨ starter** writes a pattern from the pad types.
- **🔎 complete the kit** suggests hits for the kinds you're missing that sound recorded alike (it compares the
  recording's character, not the drum type; AUC 0.83 at picking a song's own drums). **↻ more**, **✕** next,
  **≈** steer toward one hit. **🥁 build a kit around this** on any drum hit starts one.
- **Pads start on the hit** (most mined hits open with 20–40 ms of lead-in). Click a pad's name to trim, tune, shorten
  its decay, or open the full editor. Each pad has a volume fader; every change is heard immediately.
- **🥁 slice into pads** cuts a drum loop at its hits, each on its step, ready to re-sequence.
- **⇩ MIDI + rack** writes a Drum Rack of the pads and a MIDI clip of the pattern for Live: each pad at its level
  here, each step's strength as the velocity that plays it at that level in Live's Drum Sampler. A rack holds 92
  pads, takes included; past that the rest are left out and the message says so.

## Mashup

**🎛 Mashup** recombines drums, tops, bass, vocals and "other" (keys, guitars, pads) from different songs on one
tempo and key. It's a prototype. See the [Mashup plan](plans/stems.md).

### Getting started

- **Prepare songs first.** `digitalcrate stems` separates the sources of your favorites plus some random mined songs
  (a few minutes a song, about 65 MB each) and keeps their stems. Reference-only artists are never used. Hip-hop gives
  vocals only.
  - `digitalcrate stems --new-artists --random 100` takes songs by artists Mashup has nothing from yet, one song an
    artist.
  - `digitalcrate stems "/path/to/album" "/path/to/another"` takes every mined song under those folders, as after an
    ingest.
  - Open **songs prepared for Mashup** to put a song's stem straight into a track.
- **Mining for Mashup too:** on the Processing page, **also prepare them for Mashup** keeps each mined song's stems
  as well. It uses the separation mining already makes: about 80 MB and a minute more a song. A song with no drums,
  which mining leaves whole, is separated for Mashup too, about 2 minutes more. Songs with no steady 4/4 are left
  out. From the command line: `digitalcrate process … --mashup`.
- **Keys within a song:** a long piece can pass through several keys. Each prepared song has a chord for every bar
  and a key for each stretch, and a part is shifted by the key of its own bars (the track shows it). Songs prepared
  earlier get this from `digitalcrate stems --chords-only` (about a second a song).
- **Tops** holds the hi-hat, ride and crash. Pick them with the Tops button in the song list. Drums plays the
  rest of the kit once a song has Tops. **digitalcrate stems** makes Tops for earlier songs first, adding about
  15 to 20 MB per song. Use `digitalcrate stems --tops-only` to prepare just those songs. Until then, Drums plays
  the whole kit. Old Drums parts get their Tops on a track directly below as soon as the song has them.
- **The bar** is one row: **Layers**; then what the parts are fitted to, **▶ play**, **tempo**, **key** and
  **groove**; then dealing and judging, **🎲 all**, **♥ favorites**, **👍 👎** and the harmony fit (*fits 91%*);
  then the mix's **name**, a menu; and **⇩ Ableton…**. The mix's own effects are the **Mix bus** row at the foot of
  the tracks (see Mixing and effects), and **Whole song / Loops** sit on the line above the first track.
- **The name menu** (click the mix's name; a ● on it while there are unsaved changes) holds what is done to the mix as
  a whole: **Save** (⌘S), **Rename…**, **Open…** (⌘O), **New**, **Revert to saved**, **Clear all slots** and
  **Delete**. **New** starts a new mashup: an empty slate, with the name cleared, to build up track by track (the die
  on a track, or **all**, deals when you want it). It asks first if you have unsaved changes. **Clear all slots**
  empties every track (locked ones too) and the snapshot strip, after a *sure?*; saved mashups are not touched. The
  menu stays open while an item asks *sure?*. **Rename…** turns the name into a field: **Enter** or leaving it keeps
  the name, **Esc** leaves it as it was.
- **Tempo and key** are the mixer's own. *Auto* key follows the "other" slot. Parts are stretched to the tempo,
  shifted by the smallest interval to the key, and nudged onto the **Master Groove**.
  Drag the tempo number up or right to increase it, down or left to decrease it; hold **Shift** for finer changes.
  Release to apply the tempo. You can still click and type a value; **Esc** cancels a drag.
- **Master Groove** is the feel the tracks share, the **groove** menu in the bar beside tempo and key. Every prepared song carries
  its own: how far its hits sit off the sixteenth-note grid, measured from its drums against its own beats. The menu
  starts on the highest track whose song has one, and every part is bent to it, so a loose bassline and a swung
  break land on the same hits. **none** leaves every part its own feel; **straight** puts every hit on the grid; a
  **track** in the menu makes that track the one the rest follow (remove it and the menu goes back to the highest
  track). Drum racks and Step Slicers follow it too (a rack adds the groove
  to its own swing), and a track's line shows its song's own feel (*· swing 18%*). A spliced part keeps its own
  timing, and a half-time part (a song at about twice the tempo) keeps the swing inside each of its steps.
  Songs prepared earlier get a groove from `digitalcrate stems --groove-only`; until then they play as
  they are.
- **Save** keeps a named combination (with no name, it is saved as "Mix" and the date). Saving under the name of
  another saved combination, or over one saved again elsewhere (another window) since you opened it, asks first.
  **Revert to saved** and **Delete** act on the combination you opened; Delete asks *sure?*.
- **Opening a saved mix:** the bar shows the open one's name; **Open…** in its menu (or **⌘O**) opens a list under it
  of every saved mix, the most recently saved first, each with its tracks, snapshots and when it was saved. Versions of a mix
  ("name (dub)", "name 2", "name 3") are one row that opens to them, and saves made without a name ("Mix" and a date)
  are one dimmed row. Type to search (across every version); **↑ ↓** and **Enter** open one, **→ ←** show or hide a
  row's versions, **Esc** closes. The open mix is marked with ●. Opening another drops unsaved changes (the list
  says so when there are any).
- **Keys:** **Space** starts and stops the mashup or the play strip when it is open. **⌘Z** / **⌘⇧Z** undo and redo
  a change. **⌘S** saves, **⌘O** opens a saved mix.
- **A mashup left playing** can be stopped from any tab: **■ stop mashup** appears beside the Mashup tab, and
  **■ stop all** stops it too.

### Tracks and parts

Each track has a header, a waveform and stable **Shape / Pitch / FX** buttons. Click a button to open its attached editor; click that same yellow **▾** button to close it. **▸** means closed. Selecting a track does not open an editor automatically. Each layer remembers its last mode and whether you left it open during this session. Escape also closes the editor after canceling an active gesture or text edit. Other tracks keep playing with their settings. Track names support Enter and Space selection. At narrow widths the full-size cards scroll horizontally. The header shows the stem, song and loop's bars.
Hover over the song for the full name and why that part was picked.

Each track has a number, shown in a small box before its role. It is given when the track is added and kept for the
life of the mix: removing a track leaves a gap, a duplicate takes the next number, and a track keeps its number in
every snapshot it is in. The number is saved with the mix, shows in the play strip and the copy picker, and starts
the track's name in the Live set. A mix saved before numbers is numbered when it opens, in the mixer's order.

- **Rename a track** by double-clicking its name in the header (or **⋯ → Rename…**): type in place, **Enter** or leaving the field keeps it, **Esc** leaves it, and an empty name goes back to the role's word. The icon and number stay; the name is the track's, so a deal keeps it, and it is saved with the mix, shown in the strip, the play strip and the Master Groove menu, and sent with the Live export.
- **Speed** (in **⋯**, beside **Plays**, and the keys **\*** and **:** with the track's row focused) plays a track ×2 or :2 of the sound as dealt, one step at a time and no further than those. On a stem part and on a Step Slicer's layers it doubles or halves the song bars played per mixer bar (the facts line says **×2** or **:2**, with the half-time or double-time it was dealt in); on a one-shot, vocal one-shot or pad it goes 12 semitones up or down, tape-style, speed and pitch together; a drum rack has none (its pads have tune). A deal keeps the speed.
- **The die** pulls another part that fits what's playing (see [the dice and fits](#the-dice-and-fits)). **All**
  deals every unlocked track. **↶ ↷** go back and forward through a track's parts. **S** solos the track (and unsolos the others; ⌘-click adds to the solos), **M** mutes
  it, and the volume slider resets to 0 dB on a double-click.
- **⋯** opens the track's options:
  - **Choose the song** opens a search and uses the song's best-fitting bars (✕, **Esc** or a click elsewhere closes
    it).
  - **Best fits…** and, on a one-shot track, **More from this song…** (see [the dice and fits](#the-dice-and-fits)).
  - **Other takes** goes through other stretches of the same song.
  - **Splice pieces…** and **Play it as a one-shot** (see [shaping and splicing](#shaping-and-splicing)).
  - **Keep on "all"** locks the part. **Duplicate** copies the track and its settings right below. **Copy to
    snapshots…** puts the track into other snapshots (see [snapshots](#snapshots-and-the-play-strip)). **Empty this
    track** takes out its part. **Plays** changes the role, and **Remove the track** removes it.
- **＋** (the round button under the tracks) adds another track, up to 48. It opens the kinds of track, each with what it plays: a stem role, a
  **one-shot**, a **vocal one-shot**, a **pad**, a **drum rack**, a **Vocal Chopper** or a **Step Slicer**. Double-click one to add it (or
  move to it with the arrows and press Enter); Esc closes it. A vocal one-shot track is a one-shot track that is dealt voices only (Vocals and Vocal
  Atmospheres); you can still put any sample on it yourself. Drag a track by its name to move it up or down.
- **Move the loop.** The waveform shows the whole stem, with the loop lit and the rest gray. Drag the right edge to
  change the length, the left edge to change the start while holding the end, or inside to move the loop. Click the
  gray to start the loop there. With the waveform focused, **← →** move it and **⇧← ⇧→** shorten or lengthen it.
  For a splice, plain clicks audition the nearest existing section, drags pan the view and keep its pieces, and
  **← →** select sections. To move a section, drag its numbered tab (see [shaping and splicing](#shaping-and-splicing)).
  The edges snap to whole mixer bars, up to 16. Half-time snaps to every second song bar and double-time takes two
  mixer bars per song bar. The old loop keeps playing until the new one is ready.
  - **Half and quarter bars:** set **Snap** to **½ bar** or **¼ bar** in the track's **⋯** menu. Dragging the loop,
    **← →** and a click on the gray then move it in half or quarter bars, so the loop can start inside a bar (the
    header then reads, say, "bars 12.5–15.5" or "bars 12.25–15.25"). The loop's length stays whole bars: the edges
    still change it a bar at a time. Back on **1 bar**, a loop that starts inside a bar moves a bar at a time and
    keeps its offset. The snap is kept with the track. Pitch areas already go by beats (two beats are half a bar),
    and splice pieces by half bars.
- **Zoom and pan.** Pinch or hold **⌘** or **Ctrl** while scrolling to zoom around the pointer, down to two bars.
  Swipe sideways or drag the gray to pan. Hover over a waveform for **Loop** and **Whole song**. **Loops** and
  **Whole song** on the line above the first track change the view across the mixer; tracks open on their loops, and your choice is
  remembered. The white line follows playback.
- **Pitch** takes semitones and cents, including on drums. Drag either number up or to the right for more, hold
  **Shift** for a drag five times finer, click it to type a value, or focus it and press **↑ ↓**. Double-click to
  reset. The line under a number shows where it sits in its range. The pitch changes when you let go. A track's
  semitones move that track against the key; they don't change the mashup's key or the other tracks.

### Mixing and effects

- **Effects:** open **FX** to edit the track's device cards. Numbers follow as you drag; Shift is finer, click to type, and double-click resets. Device power and editor selection are separate.
- **EQ Eight** has eight draggable numbered points over the actual response curve. Select a point or its numbered button, then edit Frequency, Gain, Q/Resonance, Type and On below. Bell and shelves use vertical gain; Low cut and High cut move horizontally and use resonance in dB. Shelf Q and cut Gain are unavailable. Shift-drag is finer; Escape cancels a drag. The whole EQ power keeps stored settings. Disabled bands stay selectable; selecting one does not turn it on. Opening the graph preserves legacy audio; the first actual edit carries its original filters into the eight-band state.
- **Effect order:** drag a card's header grip, or focus it and press Alt+Left/Right. Spatial FX, Harmonics, EQ, Duck, Delay and Reverb can move; Source Even/Clean/Tune/Transients/Warble stays outside the chain. Untouched mixes keep their original Processing/parallel Sends routing. The first committed reorder puts Delay and Reverb into the track's chain as dry-plus-wet inserts; the cards then show **Effect order**. Bypassed devices keep their position. Order and EQ follow saves, snapshots, Layers and undo.
- **Align to the drums** (a bass track's **⋯** menu, on by default) shifts the bass loop by up to ±8 ms and flips it when that makes its lows add to the first drums track's kick instead of cancelling; it is measured by itself whenever either part changes, the bass line's facts read `· aligned +2.1 ms, inverted`, and the Live set carries it in the rendered-effects form.
- **Delay** has time in notes, feedback and amount. **Reverb** has the amount the track sends, and the track's own
  **Room**, **Decay**, **Pre-delay** and **High cut**. Left alone, they are the mixer's (room, plate or hall, and its
  decay, on the **Mix bus**'s Reverb card), so older mixes sound as they did. Picking a room gives that room's own decay; double-click
  Decay to go back. Pre-delay adds a gap before the reverb starts, on top of the room's own few milliseconds. High
  cut darkens what the track sends (off at 9 kHz, the reverb's own top). Tracks with the same room, decay and
  pre-delay share one reverb, and a high cut alone costs nothing extra; each other setting in use costs about as
  much to play as one more track. All of it follows saves, snapshots, Layers, undo and the export. Device dots turn power on/off while retaining settings. **FX on / off** (on the Mix bus row, where a track has S and M) switches every track's processing and harmonics together; Duck retains its existing independent behavior. A muted track costs nothing to play, so a big mix with most tracks muted stays light; unmuted, its effects come back (a reverb tail starts afresh).
- **The Mix bus** is the last row of the tracks, as Live's Main track: **FX on / off** where a track has S and M, a line
  saying how it is set (*Glue −1.8 dB · Master −0.9 dB · Reverb plate 1.8 s · Modulate off*), and **▸ FX**, a dock of
  cards made as a track's: **Glue**, **Master**, **Reverb** (the return every track's send feeds: type and decay) and
  **Spatial FX** (**Modulate** and its controls).
- **🛡 stable / ⚡ low latency** (the **audio buffer** line in 🎹 MIDI controller and audio, whose 🎹 button is in the top bar on the Mashup tab too) sets the audio buffer,
  from the next reload. Stable, the default, gives a heavy mix time to render (on a Mac a buffer that comes late plays
  as silence); low latency makes pads and keys answer quicker. If a mix is too heavy to play in real time, a message
  says so, and on low latency it has a button to use the stable buffer from the next reload.
- **Harmonics** (stem tracks) keeps the level steady as you add overtones, and a pure sub-bass starts at 100%.
  **Octave** gives new parts a clean octave above the lows, so a 45 Hz note gains a 90 Hz overtone that you can hear
  on monitors or headphones. Switch Octave off for the driven sound when you want higher overtones that carry on
  phone or laptop speakers. Parts saved before this switch keep their original sound.
- **Even** holds down stray bass peaks. It eases heavy sub when there is enough bass above it to balance against.
  It brings bass parts closer in loudness by ear. New bass parts start with Even on, and older parts open with it
  off. **FX** leaves Even as you set it. The dry Ableton export uses the same bass render.
- **Clean** (Other and Vocals tracks) takes out drum hits that leaked into the part when the song was separated,
  the quiet ticks behind a pad or a voice. Click again for a stronger pass (**Clean+**), once more for off. It can
  soften the part's own attacks, so compare with it off; the setting is the track's and a new part keeps it.
- **Tune** (Vocals tracks) pulls the singing to the mixer's key, note by note, the way Auto-Tune does. **Strength**
  is how far each note moves (100% all the way); **Glide** is how slowly, within a note: 0 ms is the hard, stepped
  effect, and 50 to 150 ms keeps the voice's own slides and vibrato. A note that wavers near the next one stays the
  note it was. The voice keeps its character and its timing stays on the bar. The part renders again when you let
  go; the first time for a song, its singing is measured first (several seconds). The setting is the track's and a
  new part keeps it; snapshots, saves, undo and the Ableton export carry it.
- **Transients** (stem tracks) is Live's Transient Envelope: the loop's hits are found, and each sound fades out
  after its hit. **Envelope** at 100 (off) leaves the loop as it is; lower, each sound is shorter; at 0 only clicks
  on the hits are left. It is heard when you let go. In the Ableton export it is the clip's own Transient Envelope
  (Beats), which you can change in Live; with **effects rendered**, or on a clip with editable pitch areas (Complex
  Pro), it is rendered into the audio. Live finds its own hits, so it is close, not identical. On a **Step Slicer**
  it shapes each layer's whole loop before its chops are cut, so a chop keeps the fade of the hit it starts after;
  the play strip and the Ableton export (audio, or the playable chops) have it rendered in.
- **Warble** (Other tracks) swings the pitch up and down like a worn tape or a slow vibrato. **Length** is one wobble,
  down and up again (¼ bar to 8 bars); **Amount** is how far it bends each way, in cents (10 to 30 is worn tape, 100
  a semitone). It speeds the loop up and slows it down evenly, so the loop stays on the bar. It plays live: nothing
  renders again. The setting is the track's and a new part keeps it; snapshots, saves and undo carry it. The Ableton
  export leaves it out (like the ducks).
- **Duck** starts on. Drums lower the Bass track's lows. Vocals lower the whole Tops track and the bands of Other
  where the voice is loud. These amounts start at 3 dB. Other's Duck has **vocals** and **drums** amounts under one
  switch; the drums amount starts at 2 dB when the mix or snapshot has no saved amount. Drag either amount from 0 to
  12 dB to set how much room Other makes. **FX** leaves Duck as you set it. Muted tracks duck nothing. Older mixes
  and snapshots use the defaults for missing settings and keep any saved Duck switches.
- **Glue** (a card on the Mix bus, beside **Master**) holds the loudest hits a little across Drums and Tops together. The number shows how
  much it is taking off while you play. Glue starts on and stays as set when you switch **FX**. When a drum part is
  prepared, its gain follows a −8 dBFS peak ceiling on its source kit.
- **Master** (a card on the Mix bus) turns on a light mastering chain for the mixer. It trims the low and high ends and adds compression
  and limiting. The readout shows the compressor's gain reduction during playback. The switch is on for new
  mixes and is kept with the mix.

### Spatial FX

**Spatial FX** is a set of slow, obscuring effects on each track, set by hand like its reverb or delay. Click a
track's **Spatial FX** device for its knobs; each is a number you drag, type or double-click to reset, and all of
them start neutral, so a track sounds as it is until you set one:

| Knob | What it does | Range |
| --- | --- | --- |
| **Hall** | how much of the track sits under a long dark hall: consonants smear and it goes far back | 0 to 100% of the sound |
| **Distance** | further away: the highs above 1 kHz down and the level a little | 100% is -9 dB of highs and -2.5 dB of level |
| **Wall** | a gentle low-pass, as if through a wall; it shows where the cutoff is | off, then down to 1.5 kHz at 60%, never below 1.1 kHz |
| **Width** | narrower toward mono | 100% is the track as it is, 0% is mono |
| **Vowel** | soft formant peaks of a vowel | 100% is +4.5, +3.5 and +2.5 dB |
| **Shadow** | a copy of the part stretched into a wordless wash, under it (stem tracks only) | 100% is the wash 6 dB under the part |

The Spatial FX device is lit when a knob is set. Vowel can bring a voice's vibrato forward, so use it with care. For
the shadow, the server stretches the part into a smooth wash the first time (a few seconds) and keeps it. **reset**
puts every knob back. The design is in [docs/plans/spatial-fx.md](plans/spatial-fx.md).

**Modulate** (the Mix bus's Spatial FX card, under its **▸ FX**) is optional: it is the spatial modulation, the slow movement across the whole mix. It starts
off, and off, the knobs stay where you set them. Switched on, one conductor moves every track's knobs slowly between
dry and where you set them, never past them, a few tracks at a time:

- Only one track is deep at a time (rarely two) in a mix of a few tracks. Voices go deepest; Other, pads and
  one-shots less; Tops a little. Bass, drums and drum racks are anchors: they follow how deep the whole mix is
  modulating. A knob moves at most 2% of its setting a second.
- A big mix shares more: past 7 modulating tracks (not counting the anchors) the room for depth grows, more slowly
  than the number of tracks, so each track's movement stays clearly audible with 16 or 32 tracks while only a small
  share of the mix is deep at once.
- **Depth** sets how far below your settings it goes: 100% (to begin with) down to dry, 50% down to half. The die
  gives other weather: the same knobs modulating at other times. Nothing is random while it plays, so the same
  settings move the same way every time and in the Live set.
- It starts dry each time you press play and comes in over the first minute. **+1 min** moves it on, to hear it
  without waiting. The readout says what is moving now, and each track's Spatial FX device has a meter of how much
  of its knobs is on (full: at your settings; a track with a small amount stays near the top).
- A track's **Modulates** switch (in its Spatial FX menu) takes it out of the modulation: its knobs stay where
  they are.
- **Speed** (the menu beside Depth) sets how fast it moves. **Free**, it is the most any knob moves in a second:
  2%/s to begin with (a full swing in about a minute), from 0.5%/s to 8%/s. **With the bars**, its slow swells last
  a cycle of 8 to 128 bars (and halves and quarters of it), each starting on a bar line, so the movement repeats with
  the music. A cycle shorter than 30 seconds is doubled until it isn't, so it never turns into a wobble.
- **Density** (the second slider) sets how many tracks go deep at once: 100% (to begin with) is a few at a time;
  lower, one at a time and not as deep; higher (up to 300%), many together.
- While the mix modulates, each track's Spatial FX menu has a **Modulation** part:

  | Control | What it does | Range |
  | --- | --- | --- |
  | **amount** | how far this track swings: 100% all the way between your settings and the bottom of the depth, 0% it stays where you set it | 0 to 100% (100%) |
  | **speed** | how fast this track moves beside the rest; with the bars, its cycle is the mix's divided by it, in whole bars | 0.25× to 4× (1×) |
  | **priority** | how strongly it asks for its turn to go deep: higher, it goes deep more often and the others make way | 0.25× to 4× (1×) |
  | **Hall** … **Shadow** | which knobs move; one switched off stays where you set it while the others move | all on |

  However the speeds combine, no knob moves faster than 8% of its setting a second, and the bass, drums and racks
  never faster than they always did. Every setting saves only when you change it, so older mixes sound the same.
- In the **play strip**, the modulation follows the run as auto plays it, and moving the master moves it too. With
  two or more snapshots, the letters at the top choose where it **clears**: dry by the time the strip reaches that
  snapshot and through its hold. With none chosen it clears at the last snapshot, so the strip ends as dry as it
  began. Snapshots don't store Spatial FX: it belongs to the whole mix.
- **FX** off leaves Spatial FX out too. There is no make-up gain: where tracks go deep, the mix is a little quieter
  rather than lifting what is left.
- A mix saved with the older Breath (the earlier name, one switch for every track) opens and sounds as it did: its
  tracks' knobs show how deep each effect went, and Modulate is on if Breath was.

### The dice and fits

- **The die** picks each track's next part and renders it ahead of time, and the mixer tries to avoid songs it is
  already using. It moves through the library: each track remembers the songs it dealt lately (also after a
  reload) and leaves them out, and draws from the best-fitting quarter of the rest.
- **♥ favorites** (next to **🎲 all**) makes every die deal from your favorites alone; click it again to deal from
  the whole library. A stem track, a Step Slicer and a drum rack get parts from the songs of your favorites; a
  one-shot, vocal one-shot or pad track gets your favorite samples themselves. Favorites are the samples you hearted
  in the library and the track parts you kept in [Layers](#layers). When none of them fits a track (its tempo, key,
  or kind), a message says so and the track keeps its part. The switch is remembered in this browser, not with the
  mix. Best fits, More from this song and a song you choose yourself are unaffected.
- **Best fits…** (in **⋯**) lists the parts that fit the harmony playing best, in order, with how well each fits.
  The die draws from the good ones; this shows you the top 8 to 40. Click one to hear it, and the next. It works for
  one-shot and pad tracks too.
- **More from this song…** (one-shot tracks) lists the other samples cut from the same song, best fit first,
  whatever their length (loops left out).
- **How a one-shot or pad is chosen to fit.** The die and the best-fits list go by the sample's notes against each
  bar's chords: chord tones count for it, other notes of the key a little, notes outside the key against it. The
  other one-shot and pad tracks count as harmony too.
  - A sample that sits a little sharp or flat of the other tracks is dealt already tuned: its **ct** box shows the
    cents (set it to 0 to hear it as recorded).
  - The sample plays at the key's shift (from the key it is filed in) unless another shift up to 7 semitones away
    fits clearly better where its hits play, judged note by note as the **Pitch** menu judges it (a filed key can be
    wrong, and a line can sit better a fourth away). Then its **st** box shows that shift.
- **Stem parts** are chosen by their bars' chords and the notes those bars play, and come tuned to the other tracks
  too. The Taste page has a switch back to the earlier fit for each (**fit** for one-shots and pads, **stemfit** for
  stems, which can also go by the chords alone).
- **Harmony fit** compares the pitched parts' notes bar by bar after shifting (100% = the same notes).
- How the dice weighs its choices and learns is under [how Mashup works](#how-mashup-works).

### One-shots and pads

- **One-shot tracks** play a library sample at chosen moments. Set a cycle of 1, 2, 4 or 8 bars and click a step to
  place or remove a hit. The die picks a sample that fits. A new sample, from the die, a best fit or your own choice,
  keeps your steps.
  - **Choose a sample** searches the library, **▶** plays it once, and **✦ Mashup** in the sample panel sends the
    current sample to a one-shot track.
  - The sample follows the mashup's key, and the pitch numbers also change its speed. Bar numbers under the steps
    are tinted by how well it fits each bar's harmony.
  - **Every time**, **every 2nd** and **every 4th** set how often the cycle plays.
  - The waveform at each hit shows its length. Drag across **Trim** to choose the piece that plays, drag an edge to
    adjust it, or double-click for the whole sample.
  - **Shape** opens a full-width waveform with a time axis and exact trim times. Hold **Shift** while dragging for
    finer control. The start and end buttons nudge by 5 ms, or 1 ms with **Shift**. Use **fade in** and **fade out**
    to shape hits, and **warp** to fit the piece to ¼, ½, 1 or 2 bars at the mixer tempo while keeping its pitch, or
    to any length in beats (a 16th note is 0.25; type anything finer). **◀ reverse** plays the piece backwards.
  - **⇧-click** a hit to have it play the first half of the piece, then a quarter, then all of it again.
  - The **Harmonics** switch adds overtones to low one-shots.
- **Pad tracks** hold a library pad (a held chord, strings, a vocal bed) under the cycle: add one with **＋ →
  Pad**. The die deals one whose notes sit on every bar's harmony, shifted to the key. It starts as one hit that
  lasts the whole cycle, going round a loop, with a soft fade in and out. It is a one-shot track with **∞ hold** on (in **Shape**), so everything a one-shot does works: more hits
  re-attack the pad, and trim, fades and effects apply. A held hit lasts until the next one, so the sample sounds
  longer than its own length; with **every 2nd** or **4th** the last hit holds to the end of its turn and the
  track rests the other times round. Hold always sustains, on any one-shot, trimmed, warped or reversed: it goes
  round the sample's seamless loop when the library found one inside the piece you play, else round a crossfaded
  loop of the piece (the attack plays once, then the body after it loops). Renders and the Live set hold it the same
  way. Turn **∞ hold** off to hear the sample once at its own length.

### Drum rack tracks

**＋ → Drum rack** adds a step sequencer of drum hits with the drum lane's features. It is dealt a kit from
one song's hits (a kick, a snare or clap, a hat where the song has one, and up to three more), with no steps: you
place the beats (**generate** in Edit writes a pattern if you want one). When the song lacks a kick, a snare or a hat,
the kit finder adds the one that sounds most like the rest. Pads start on their hit and play as they are (never
shifted to the key), on the mixer's clock, through the track's one chain (volume, mute, solo, EQ, delay, reverb),
and through Glue with Drums and Tops.

- **The lane** shows a row a pad, each named at its left in its kind's color (kick, snare, clap, hat, shaker,
  cymbal, tom, perc; the same colors in the Edit grid). **↕** makes it taller: a row a pad big enough to click
  its steps right there (the same clicks as in Edit), and a pad's name plays it. ↕ again goes back to the usual
  height. Each track remembers its height.
- **Edit** opens the grid below the track. Steps: click for a hit, Shift-click for softer, softest and full again,
  scroll for its strength a tenth at a time, Alt-click for a flam (a soft grace hit 20 ms before), ⌘-click to pin
  a hit to one take. **swing** delays every other 16th; **humanize** loosens timing (up to ±12 ms) and strength
  (up to ±15%), the same every time round and in the export. **×2** doubles the cycle (1, 2, 4 bars) with the
  pattern repeated, ready to vary. **generate** writes a pattern: one pad a step, hopping between them round a home
  pad, in phrases over the cycle (the first bar varied, a second motif, the last bar ending in a fill), a kick
  leaning to the downbeats and a snare to the backbeat; each press a new one. **density** is how much of the cycle
  plays: down, whole runs become rests; up, rests fill with a pad, along the same pattern. **run** is how many steps
  it stays on one pad, at least and at most. Both work as in a Step Slicer.
- **Each pad** has a play button, a name box (type your own name, such as "Boom"; empty shows its kind; the name
  is kept with the rack and is the pad's name when exported), two dice: **song** (another hit of that kind from the
  same song, or the one that sounds most like the kit when the song has no more) and **other** (another hit of
  that kind from any other song in the library), level, mute and remove. Click the pad's sample name (▸) for its
  settings: its kind, the start and end (drag the lines on its picture, **to the hit**, **from 0**, **full
  length**), tune (tape-style), decay, choke group, **takes (round robin)** (in turn or shuffled, ▶ each, ★ makes
  one the pad's own, unpin, takes off), **copy steps** and **paste steps** (onto any pad of any rack), and **build a
  kit around this**.
- **The kit finder** (**build a kit around this** on a pad, **complete the kit** for the whole kit) lists hits for
  each kind that sound recorded alike: ▶ hear, ≈ steer toward one, ✕ the next one, ＋ add it, ‹ and **↻ more** to
  page, **also kinds you have** for alternatives, **take the first of each** to put them in (in place of the pad
  of that kind, its steps kept, or as new pads).
- **+ pad** searches your drum hits (by kind, artist or song); a rack holds 16 pads. A drum loop (search "loop") in
  the results **slices into pads**, in place of the pads there: cut at its hits, each a pad on the step where it
  falls. (Vocals are chopped in a [Vocal Chopper](#vocal-chopper-tracks).) **from a sketch**
  copies in the drum lane of a saved sketch: pads, pattern, swing, humanize, flams, trims, tune, decay, choke
  groups and takes.
- **Beats** (at the bottom of Edit) keeps a rack you like for another mashup.
  - **save beat** stores the kit (each pad's sample and sound settings) and the pattern (steps, strengths, flams,
    pins, length, swing, humanize) under a name, with the tempo it was made at. Saving under a name already used
    asks before replacing it.
  - The list shows this rack's kit first (outlined; the same samples in any order count as the same kit), then the
    kits that share the most of its pads, then the rest. **name kit** names a kit once for all its beats, and new
    beats on it are named after it.
  - On each beat: **▶** tries it on this track (**keep**, or **back to my rack**). **use pattern** keeps this rack's
    pads and gives each the steps of the beat's pad with the same sample, else one of the same kind, and says which
    of the beat's pads had nowhere to go and which of yours went silent. **use beat** puts in its pads and pattern.
    **rename** and **×** (delete) ask first. Each change is a step of ↶ ↷ and undo.
  - **drum rack from a saved beat** beside the **＋** button starts a new rack track with a beat.
- **The cycle** is 1, 2 or 4 bars (longer: the pattern comes round again) and can play every 2nd or 4th time.
- **Dealing:** the track's die and **all** deal another kit and keep every beat you placed. Each pad with steps comes
  back as a pad of the same kind with the same steps, strengths, flams, name, choke group and level, playing the
  new kit's drum of that kind (or the kit finder's when the new kit has none). The kit's other pads come empty
  (**Keep on "all"** keeps the rack). It has no harmony, so the fit and the best-fits lists pass over it.
- **Variations** (the tab after **FX**, as on a Step Slicer: see [Step Slicer tracks](#step-slicer-tracks)) makes the
  pattern change from pass to pass. Its **Steps** card sets every hit's **Chance**, **Plays** and **Effect** (a
  stutter; a rack has no reverse); a hit whose chance misses, or that is off its passes, rests. **⌥-scroll** over a
  hit steps its chance 10% at a time (scroll alone is still its strength). The **Movement** card's **Vary** puts
  another pad on a step for a pass (left of 0 it keeps it), **Drift** rests the weakest hits or fills a rest, and
  **Fill** sets the fill pass. The play strip and the Live set render as many passes as it takes to come round.
- Snapshots, undo, ↶ ↷, duplicate and saving keep everything. In **▶ play strip** it comes in, changes and goes out
  with its layer's transition like any other layer, playing its pattern as one loop rendered on the server. For the
  Live set, see [export to Ableton](#export-to-ableton).

### Step Slicer tracks

**＋ → Step Slicer** adds a track that hops between layers. It is dealt four drums parts from four songs,
each one bar long at the mixer's tempo (the whole kit), and a sequence over the bar's sixteen steps saying which
layer plays on each step. Every layer keeps the mixer's phase, so a step plays its layer from that step's own place in
the bar: the first beat of one song's drums, then the second beat of another's. The track plays through one chain
(volume, mute, solo, EQ, delay, reverb and the other effects, under the lane as on every track) and through Glue with
Drums and Tops.

- **The lane** shows a row a layer: its die and its song at the left, its waveform under the steps, and a light step
  over the layer that plays there. The layers are level-matched by the loudness of what sounds in them, so a hop
  never jumps in volume. The line follows playback; the step sounding lights up, and a thin line in its row shows
  where in that song its chop comes from (another place than the step when chops were moved or shuffled). A row's **die** deals another layer for that row alone;
  the track's die deals them all.
- **Steps** behave as a step sequencer's. Click an empty step to have that layer play there; click a step to select
  it (**⇧-click** or **⌘-click** for more, or drag across empty steps); drag a step to another layer, or along the bar,
  and the selection moves with it; double-click a step, or press **Backspace** or **Delete** with the lane focused,
  to take it out (a rest: nothing plays there); **Esc** drops the selection; the arrow keys nudge it.
- **The stem** it skips between is the first select in the header: **drums** (the whole kit), **drums (low)** (the
  kit without its tops, from songs that have Tops), **tops**, **bass** or **other**. Changing it deals new layers of that stem and keeps the sequence. (Vocals have their own track, the [Vocal Chopper](#vocal-chopper-tracks); a slicer of vocals saved before it opens as one.) Pitched layers are shifted
  to the mixer's key, bar by bar, like a track's part, and follow the key when it changes.
- **layers** sets how many it hops between (1 to 8, shown as **N layers**): more are dealt at once; with fewer, the last ones go. The **×**
  on a row takes that layer out. Either way the steps that lose their layer go to the layers that stay, so the density
  holds. **1/8**, **1/16** and **1/32** set the step size; the sequence is kept as closely as it can be.
- **length** (1, 2, 4, 8 or 16 bars, as a stem track's loop length) is how many bars every layer is cut to from its song and how long the sequence runs: a longer one repeats the steps, a shorter one cuts them, and the density and run stay; **↶ ↷** and **⌘Z** keep it, and the die deals new layers at the same length.
- **density** is how much of the cycle sounds: drag it down and whole runs become rests, up and rests fill with a
  layer again. **run** is the range randomize draws from: **1 – 3** means a run stays on one layer for one to three
  steps. **randomize** writes a new sequence from both, as a pattern rather than a scatter: a one-bar motif of runs
  that start on the beats and 8ths, and where a layer's chop starts a syllable or a hit, a share of them coming back to
  the layer with the most sound (its home). The sound changes more often than it stays, so one layer seldom plays
  for long, and with two layers it is not a plain back and forth either. A longer cycle plays the motif as a phrase:
  A A' over two bars, A A' A B over four (A' and B' change a couple of runs, B is a second motif), the last bar ending
  in a fill. Each pattern has its own order of what matters most, the strongest places first, and the density keeps
  the top of it: drag it down and back up and the same pattern comes back. **↶ ↷** and **⌘Z** bring back a press
  with its pattern. All of these can be changed at any time.
- **Silent chops.** A layer is silent in places: a gap between a singer's lines, a breath, a reverb tail, another
  stem's bleed, the space between hits. Randomize, density, **Shuffle its chops** and every die never light a step
  there: a lit step always sounds, and a silent step is a rest. A run that reaches a silent place goes on in the layer next to it
  if that one sounds there, else another that does, else it rests; density fills only where a layer sounds, and when
  there is less sound than it asks for it fills what it can. A die that brings in a layer silent under lit steps moves
  them the same way once the new audio is in, and the density fills back what went to rests: all one step for
  **↶ ↷** and **⌘Z**. A slicer saved before this check has its steps moved the same way once, when it opens. A step
  you put on a silent chop yourself stays there, drawn hollow, and its tooltip says nothing sounds there.
- **A layer's chops.** Each lit step is a piece of its layer's audio, drawn under it, as a slice of an audio clip in
  an arrangement is. Drag a step and its sound goes with it (to another layer's row it plays that layer's own sound
  there); **⌥-drag** copies it, and **⌘D** copies the selected steps right after themselves; double-click, or
  **Backspace** with the lane focused, takes a step out. An empty step holds its own place's sound, the one drawn
  faint under it, so a click there puts that in. Click a layer's name for its menu: **Shuffle its chops** deals a
  random chop that sounds to each of its steps, every one at most once while there are enough; **Song's order** puts every step back to its own
  sound. A dot marks a step playing a chop from elsewhere, and its tooltip says which. Deals, the length and the step
  size keep the chops as they keep the sequence, and so do snapshots, **↶ ↷**, saving, the play strip and the Live set.
- **Bounce to a layer.** **⋯ → Bounce to a layer** on a Step Slicer keeps what it plays as audio: the server renders it
  as the play strip does (its chops, sequence, levels and melody, none of the track's effects) at the mixer's tempo and
  key, and saves it twice: as a loop in your library (tagged **bounce**, with its tempo, bars, key and the songs it came
  from), and in **Layers** under the slicer's stem. The note that follows offers **Flatten**:
  the slicer's layers become the one bounced layer, every step on it (**↶** brings them back). A row's name menu has
  **Use a bounce…**: pick one of your bounced layers to play in that row.
- **Variations.** The **Variations** tab (after **FX**, on Step Slicer tracks) makes the loop change from pass to
  pass, so it doesn't tire. Every pass is drawn from one seed, so the mixer, the play strip and the Live set play the
  same passes. Its **Steps** card edits the steps selected in the lane, or every lit step when none are (its title
  counts them). Every effect is a row, each with its own chance (0 %: off) and its own loops (**loop a of b**), and
  several can come on the same hit: **Repeat** (the step's chop again on the next step, when that step rests that
  pass), **Reverse** (the chop backwards) and **Stutter** (its first part again and again, each a little quieter,
  ×2 to ×4). A rule saved before (a step's own chance or its passes) plays as it did and shows as an "old" tag on the
  card's title, whose ✕ takes it off. **Transients** and **density** are drag numbers in the slicer's header, heard as
  they move.

  The **Movement** card sets the whole track:
  - **Vary**: at 0 the chops play as placed. Left of 0, each pass a few steps take another chop of their layer and keep
    it, so the loop slowly mutates (further left, faster). Right of 0, steps jump to another chop for that pass only;
    at 100 every pass is a new shuffle. A chop where nothing sounds is never picked.
  - **Drift**: each pass the density moves up to this far either way from what is placed. Below it the weakest steps
    rest (the ends of runs first); above it rests fill with a layer that sounds there. The first steps of each run
    always play.
  - **Fill**: off, or every 2, 4 or 8 passes; the last pass of each is the fill.
  - Its **die** draws every pass again (chances, plays, effects, vary, drift and the melody's notes); what is placed
    stays.

  A lit step shows its rule at rest: dimmed by its chance, with small marks for its passes (**1/4**, **F**, **¬F**), a
  stutter (**⁞**), a reverse (**◂**) and a note with others to sing (**♯**); its tooltip names each. A step's rule
  travels with it when it is dragged, ⌥-dragged or copied with ⌘D, and deals, the length, the step size, snapshots,
  **↶ ↷**, **⌘Z** and saving keep it.
- **Exports.** The play strip and the Live set render a slicer with Variations as several passes in one loop: enough for its plays and fill to come round (2 when a chance, vary, drift or
  an effect is on), at most 8.
- **Save as default for <stem> slicers** (in **⋯**) keeps this slicer's settings as the start of every new Step Slicer of its stem, in every mix and browser: layers, length, step size, density, run, volume, effects (EQ, delay, reverb send and the rest of its chain; the mix's Spatial FX knobs are not), the Variations' Vary, Drift and Fill. Never the layers' audio, steps, chops or conditions. A new slicer's first deal uses it; changing the stem of a slicer you have not touched applies that stem's default too; saving again replaces it.

### Vocal Chopper tracks

**＋ → Vocal Chopper** adds a track for vocal chops: a few vocal loops from different songs, their silences cut out and
what is sung joined into one waveform, cut into chops at its syllables and words. You play the chops, sequence them in
a piano roll under the waveform, and every chop is sung in the mixer's key. Nothing needs a click to start: as it is
added it deals two songs' vocals (each song's whole vocal, whatever its tempo), shows **finding chops…** on the waveform while
the server joins them, highlights the chops it found, and writes a first sequence, playing from the next bar if the
mix is playing. A vocals Step Slicer saved before there was a Vocal Chopper opens as one.

- **The loops** sit above the waveform, each tinted with the colour its part of the waveform has. Each plays at its
  own song's speed and pitch (the chopper's vocals are dealt whatever their tempo). **Loops** in the header (a number
  you drag up or down, 1 to 8) sets how many are joined; **Bars** (1, 2, 4, 8, 16 or **All**, to start) how much of
  its song each loop takes: All is every sung part of the song. A loop's **die** deals another vocal in its place, the track's die deals them all, and **×** takes one out.
  Its **▾** opens its song under the loops to pick its bars there (◀ ▶ step to the sung bars before or after). Its
  name, then **Use…**, puts another vocal in its place: a Vocals track's bars from this mix, one of your bounced
  vocals, or a vocal loop from your library. Its **st** number moves that song's chops up or down (−12 to +12
  semitones, in the key while Tune is on) without cutting them again. When a loop changes, only its own chops are
  found again; the others stay where you left them.
- **Clean vocals.** A chopper sings each song's lead vocal alone, its backing voices and then its reverb and echoes
  taken off (a karaoke model, then a de-reverb model held gentle, steadied and under 6 kHz only, so it adds no hiss:
  [`models/README.md`](../models/README.md)). They are made once a
  song, in the background, the first time a chopper deals it (a few minutes a song, one song at a time); until then it
  plays the stem as it is, and when they come in every chop stays where it was (the cuts are made where the stem is
  silent). Where the karaoke model hears no lead in a sung stretch (a chorus of stacked voices, a voice it takes for
  backing), that stretch stays as it was, so no chop goes silent. **Clean** off plays the stems as they are.
- **The waveform** is the loops' sung parts end to end (only real silence, more than 0.2 s under −50 dB, is cut).
  It opens fitted to its whole length: **⌘-scroll** (or ctrl-scroll, or a pinch) zooms it about the pointer, and a
  sideways scroll or the strip under it moves along it. Its chops are proposed over all of it, the best syllables of
  each stretch, up to 24. Its **chops** are the highlighted sections on it, each in its own colour and named by the note it sings. Click a
  section to hear it; drag it to move it, or drag an edge to start or end it elsewhere, and it plays as it moves.
  **Click the waveform where there is no chop** to add one there (on the nearest onset), as long as **New chop** in
  the space at the waveform's left says (1/32 to 1 bar, at the mix's tempo; 1/8 to start), up to the next chop. A
  new chop goes on the next free key. **Backspace** takes the selected chop out (its notes go, the chops after it move
  down a key). The line low in each section is the chop's own pitch: drag it up or down (−12 to +12 semitones),
  double-click it back to 0, or press **⌥↑ ⌥↓**.
- **Clean vocal** (in **⋯**, on to start) plays each song's lead vocal alone with its reverb taken off. A song is
  cleaned once, in the background: until it is ready the chopper plays it as it is, and then the clean audio takes its
  place with the chops where they were, without stopping.
- **Clear chops** (in **⋯**, or **⌘A** with the pointer over the waveform, then **Backspace**) takes every chop and
  its notes out in one step, and the roll says to click the waveform. From then on the chopper is chopped by hand:
  loops dealt later bring no chops of their own. **Find chops** (in **⋯**) brings the found chops and a new sequence
  back. Editing chops (adding, moving, resizing, taking one out) never rewrites the sequence: every note stays on its
  chop; only **Generate**, a new deal and **Find chops** write a new one.
- **The piano roll** has a row for each chop, each on its own key: chop 1 on **C3**, chop 2 on **C♯3**, and so
  on, with the computer key that plays it and the note it sings at the left. That key lights in the chop's colour
  while you hold its key or MIDI note, while a click on it plays, and as the sequence plays it. The roll takes a
  piano roll's gestures. The roll holds notes, each with its own start and length: click an empty step to put a
  one-step note of that row's chop there (every time, playing or not, whatever was selected: it becomes the selection;
  a press that moves is a marquee). A note drawn right after another of the same chop is a note of its own and plays
  the chop again (each note's start has a bright left edge). Drag a note's right edge to make it longer or shorter;
  it stops at the next note's start. drag a hit to move it (to another row, it becomes that
  chop), **⌥-drag** or **⌘D** to copy, double-click or **Backspace** to take it out, **⇧-click** or a drag across
  empty steps to select more, and **⌘A** selects every hit. A selection stays lit while it plays.
- **Generate** writes a new sequence: a home chop and a one-bar motif, the runs starting where
  a chop was sung in its own bar more often than anywhere else, phrases over longer sequences ending in a fill, and
  the chop changing more often than it repeats. A hit lasts as long as its note. **density** (a drag number in the header, like **Accent**; 14 of 16 steps to
  start) is how much of the sequence plays: drag it down and the weakest steps go, back up and the same ones return.
  **run** is how many steps one chop holds, at least and at most. About one hit in three is **accented** (a thicker
  bar), and **Accent** sets how much louder those are.
- **Its keys** play the chops as Live's computer keyboard does: **A W S E D F T G Y H U J K O L P ;** from C3 up (A
  is chop 1), **Z X** an octave down or up, **C V** velocity down or up, while the chopper is the selected track and
  you are not typing in a box. MIDI notes play them too, C3 (note 60) as chop 1. A chop plays the moment its key goes
  down and stops when it is let go; a chop played again stops its last.
- **The wheel** beside the roll is a pitch bend: drag it up or down or scroll it, up to 7 semitones either way; let go
  and it springs back to 0. It bends everything the chopper plays, at once, played or sequenced. A MIDI controller's
  pitch bend turns it, and so does its mod wheel (or any knob set in **🎹 → Vocal Chopper wheel**).
- **Pitch moves live.** Every pitch control (the wheel, a chop's own line, a song's **st**, **Transpose**, **Chop
  notes**, **Tune** and its **Strength** and **Glide**, the mixer's key) moves the chops sounding now as you move
  it, not only the next one.
- **Tune** (its card in the **Pitch** tab, on to start) sings every chop on a note of the mixer's key, frame by
  frame: **Strength** 100 % is the hard, stepped sound (0: as sung), **Glide** how slowly it moves between notes (0:
  a hard step). With Tune on every pitch move, the wheel's included, steps from a note of the key to a note of the
  key, never through the notes between. **Transpose** moves every chop by up to 12 semitones, **Chop notes** spreads
  the chops across the key (root, third and fifth first, neighbours never alike, each within 6 semitones of where it
  was sung) or keeps each on its own sung note, and **Voice** keeps the voice's tone or lets it shift with the pitch.
  A chop the pitch tracker heard an octave off is read in its song's octave, so nothing jumps an octave. The first
  time a chop plays on a note it is sped up or slowed down to it; from the next time on it is properly tuned.
- **Variations** (the tab after **FX**) edit the steps selected in the roll, else the selected chop (click its key: its
  rules hold for every hit of it, shown on its key), else every lit step. Every effect is a row: **Repeat** (the note
  again on the next step when that one is empty), **Reverse**, **Glide up**, **Glide down** (semitones, stepping
  through the key) and **Pitch** (the whole hit up to 12 semitones up or down), each with its own chance (0 %: off)
  and its own loops (**loop a of b**); several can come on the same hit. A rule saved before shows as an "old" tag
  on the card's title, and its ✕ takes it off. **Change chops**, **Density drift** and **Fill** work as on a Step
  Slicer.
- **Pitch** (the tab) also gives steps their own notes: **Note** for the steps selected in the roll, **Auto** to give
  every hit an in-key note and some others to choose from each loop, and **Length** for how long the line of notes is.
- **Out.** **⋯ → Bounce to a layer** keeps what it plays as a vocal loop in your library and in Layers. The play strip
  and the Live set render it from the same joined waveform: in Live, each chop on its own key from C3 up as an
  instrument, and a MIDI clip of its hits, every loop's variations written out (glides play as their first note).

### Shaping and splicing

- **Draw another loop:** **⌘-drag** (or **Ctrl-drag**) across a stem's waveform. It adds a section to the existing
  splice without opening an editor. Whole-bar Snap draws whole bars; the finer Snap settings draw half bars.
  **Esc** cancels. The numbered chips above the waveform show the sections in playback order; drag them to reorder.
- **Move a section in the song:** each section has a numbered tab with a grip (⠿) along the top of the waveform,
  in its color. Drag the tab left or right: the section follows the pointer with a tooltip showing the bar it would
  start on, and is kept where you let go (one undo step). It moves by whole bars, or by half bars when it starts on a
  half bar or Snap is finer; hold **Shift** for half bars. It keeps its length, its place in the play order and its
  pitch areas. **Esc** puts it back. A click on the tab selects that section, which helps when two sections play the
  same bars (their tabs are stacked). With the waveform focused, **⌥← ⌥→** nudge the selected section.
- **Repeat loop / Follow order:** click a section's chip to audition it repeatedly. **Follow order** lets that
  section finish, then continues through the following sections and wraps back to the first. This repeat-one
  audition is temporary: saved mixes, snapshots, Layers and exports keep the full section order. The original
  splice editor below still provides section lengths, repeats, reverse, stretch, rests and crossfades.
- **Splice pieces…** (in **⋯**) builds the part from pieces of its song played one after the other.
  - Set each piece's bar and length (whole bars; ½ and 1½ are in the menu, and 12.5 as a bar means the middle of
    bar 12). Add one with **＋ piece** or by **⌥-clicking** the waveform (**⌥⇧** for a half bar), drag a block to
    reorder (or use ←), remove with ✕.
  - A piece can play backwards (**rev**), take twice or half as long (**2× long**, **½× long**, its pitch kept), or
    play several times over (**×2**, **×3**…: a loop within the loop). **＋ rest** adds a bar of silence.
  - A strip shows what plays, left to right, each piece in its own color; the song's waveform shows where each comes
    from in the same color, and the play line goes through them in turn.
  - **Crossfade** blends every join (and where the loop comes round): each piece runs on a moment into its song,
    fading out under the next.
  - **One stretch again** explicitly replaces the splice with one continuous loop.
- **Play it as a one-shot** (in **⋯**) turns the part into a one-shot track: the same audio, placed on steps of a
  cycle (it starts as once, then a rest of the same length), with a one-shot's trim, fades and warp. ↶ brings the
  loop back.
- **Fade in and fade out.** Each Drums, Tops, Bass, Vocals and Other track can fade in at the start of its loop and
  out at its end, every time round, like a clip's fades in a DAW.
  - Drag the small white handle at the loop's top-left corner to the right for a fade in, or the one at the
    top-right corner to the left for a fade out. The faded part is dimmed and the line shows the level. Fades snap
    to quarter beats (hold **Shift** for sixteenths of a beat). On a splice they are set in Shape only.
  - Fades are in beats so they stay in time with the loop when you change the tempo. The level follows a straight
    line, the fades together are never longer than the loop, and the effects (delay, reverb) ring on after a fade
    out as they do after any sound.
  - A new part from the die keeps the track's fades. Snapshots, saves, undo, duplicates and Layers keep them.
- **Shape** (after the track's effects) on a Drums, Tops, Bass, Vocals or Other track opens a panel under it: the
  loop as you hear it, start to end, with **fade in** and **fade out** sliders (0 up to the loop's length, in
  quarter beats, each following the handle as you drag it), **◀ reverse**, **▶ hear it** (the loop once, as it
  plays) and **done**.
- **◀ reverse** plays the whole loop backwards.
  - The order is: the loop as it plays (its bars, or a splice's pieces with their own **rev**, stretches, repeats
    and crossfades, and the pitch areas), then the whole of it mirrored, then the fades, then the effects. So a
    splice A B C plays C B A, each piece backwards (a piece already backwards plays forwards), and the fade in is
    always at the start of what you hear.
  - Pitch areas stay with the audio they shift: they are set on the loop as it plays forwards, and their bands stay
    where they were.
  - In the song's waveform the loop keeps its place, with a **◀ reversed** tag; the play line runs back through it,
    and the fade in is the handle at the loop's right end. The splice panel still edits the pieces in their forward
    order and says the loop is reversed.
  - The track keeps reverse for a new part from the die, as it keeps its fades, and the die and **Best fits** then
    judge each part as it will sound, backwards. Snapshots, saves, undo, duplicates and Layers keep it (a reversed
    part is a layer of its own).
  - Each Shape change (reverse on or off, a fade set) is a step of the track's **↶ ↷**, and going back to an earlier
    part brings back the direction and fades it had. **Play it as a one-shot** turns it into the one-shot's own
    **◀ reverse**.
- **Pitch areas on one-shot, vocal one-shot and pad tracks** move the track, or part of it, to another pitch.
  - **Pitch** (beside Shape) opens the choices for the whole cycle. For a part only, drag across the waveform under
    the steps or along the bar numbers (or **Shift-drag** across the steps) to choose an area, snapped to 16ths. Hold
    **⌥** as you start the drag for a quarter of a 16th, to catch one syllable or note. A Shift-click on a single
    step still sets how much of the piece it plays.
  - A menu below the track lists where the area can go: every shift from -12 to 12 semitones, each named by the
    chord (or note) the sample plays moved there, with its place in the key (Ab, III in F minor; Db, bII in C) and
    its shift, best fit with the other tracks first.
  - The fit follows the sample note by note: what it plays at each moment (where its hits, trim, warp and tape
    speed put it, and its delay's echoes) against what the other tracks you hear play then. So a sung line is judged
    as a line and a held note counts for the chord it is held over. A note on a chord tone, or a fifth, third or
    sixth from one, fits; a 9th or 11th fits fairly; a semitone or a tritone from what sounds does not; notes
    outside the key count a little against.
  - The pitch it plays at now stays first unless another fits clearly better, shifts down go a little ahead of
    shifts up, and far shifts (an octave changes the sound, not the harmony) fall behind. The best 8 show, with
    **as it is** wherever it ranks; **all 25** lists every shift.
  - The **free** boxes take any shift from -12 to 12 semitones, with cents on top (2 st and 25 ct is +2.25 st; 0 st
    and -40 ct is -0.4 st), and **clear** puts the area back. Picking a chord sets whole semitones and puts the
    cents back to 0. Chord names and the fit go by the nearest semitone (an area at +0.4 st still plays the chord it
    played), while the sound is shifted by the exact amount.
  - The area shows as a band on the track; click it to change it. In its menu, **start** and **end** move either end
    a quarter step at a time, the area going with them. A fine area is named by the points it begins and ends at
    (1.3.1½: bar 1, beat 3, halfway into its first 16th).
  - An area shifts the part of the sound that lies under it and leaves its timing alone. Each shift is rendered;
    until the render has come, a moment, it plays faster or slower instead. A hit starts at the pitch of the area it
    starts in and, held or just ringing, changes pitch where an area begins or ends, going on from where the sample
    had got to, with a short crossfade. A pad held on its seamless loop is shifted tape-style. With **warp**, each
    shift gets its own render, which plays as soon as it has come.
  - The fit tint under the bars and the other tracks' fit follow the areas. A new sample from the die drops them
    (another sample has another chord); a shorter cycle cuts them; undo, snapshots, duplicates and saves keep them.
- **Pitch areas on Bass, Vocals and Other tracks.** Pitch shifts notes higher or lower while keeping the tempo. It opens the attached editor with Semitones/Cents fields and Apply first; **Suggested shifts** reveals the ranked choices, with **all** showing every shift.
  - **Pitch** (at the end of the track's effects row) opens the choices for the whole loop. For a part only,
    **Shift-drag** along the waveform inside the loop, snapped to beats (Shift-click: one beat); a plain drag
    moves a single loop and preserves a splice.
  - The choices are every shift from -12 to 12, named by where the chord the area's bars hold most lands (an area
    across a chord change names them all; they move together), scored with the same fit as **Best fits**.
  - The part is rendered again with the area at its pitch, the same length, with a 30 ms crossfade at each edge; the
    old loop plays until the new one is ready. The area shows as a band along the bottom of the loop (on a splice,
    wherever the pieces play those beats); click it to change it.
  - Moving or resizing the loop or the splice keeps the areas on the same beats of the loop (cut to its new length);
    a new part from the die or another take drops them. **Play it as a one-shot** does not carry them over yet. Not
    yet: drum tracks.

### Snapshots and the play strip

- **📸 snapshot** keeps the mixer as it is, in a strip above the slots (A, B, C… up to 16, A to P). Click one to
  bring it back; while playing, what plays carries on and the snapshot comes in on the next bar line, from its top.
  **↻** replaces it, **🗑** deletes it (the blend out of the one before it then leads to the one after). Moving,
  duplicating or deleting a snapshot takes its Spatial FX clear point with it. Tempo and key belong to the strip,
  and 💾 saves the strip too.
- Double-click a snapshot, or select it and click **✎ rename**, to name it (*Intro*, *Drop*): Enter keeps the name,
  Esc leaves it as it was, and an empty name goes back to the letter alone. The chip then shows its letter and name
  (what changed stays in its tooltip), the play strip calls it by name, and so do the Live set's scenes and locators.
  The name is saved with the mix, and renaming counts as a change to save.
- Each snapshot after A names the kinds of track that differ from the one before it, each kind once with a count
  (*rack · vox 2 · one-shot 14 · pad*), or *same*. Hover over it for what came in, went out and changed.
- The snapshot you are on keeps your work: what you change is written into it when you move on (to another snapshot,
  the play strip, a save or an export), or at once with **↻**. **📸** makes the changes a new snapshot instead and
  leaves the one you were on as it was. Clicking the snapshot you are on again drops the changes (with an undo).
- **Copy a track to other snapshots.** A track you add while on a snapshot is in that snapshot only: the others don't
  have it, so it is silent there and the play strip brings it in or takes it out. To put it in others too, choose
  **Copy to snapshots…** in the track's **⋯** menu. A picker opens under the track with a chip per snapshot (its
  letter and name); click chips to pick them, or use **all**, **after B** or **before B** (when you are on B), or
  **none**.
  - The copy is the track as it plays now: its part, level, mute, EQ, delay, reverb, harmonics, duck, steps, trim,
    shape and pitch areas. It goes into each snapshot's track order just under the track above it in the mixer.
    Spatial FX knobs belong to the track in every snapshot, so they come along anyway.
  - A chip marked *has it* already has a part in that track. **where it is already** chooses what happens there:
    **leave it as it is** (the default) or **overwrite it with this**.
  - The snapshot you are on is marked *here* and can't be picked. Your edits in the mixer stay edits: they are kept
    in it when you move on, as always, or dropped if you click it again.
  - A copy counts as a change to save, and ⌘Z undoes it. In the play strip, the track comes in or goes out with the
    usual default (filter handoff over the whole transition) wherever one snapshot has it and the next doesn't.
- **▶ play strip** shows two snapshots side by side, every slot of both, with the transition between them: for each
  layer that differs a style (filter handoff or crossfade), the bars it changes over, and its own slider. The
  **master** moves them all. Fully on the right snapshot, the arrow moves the view on. **auto** holds each snapshot
  (**hold**: 4, 8 or 16 bars, saved with the mix; 8 for a mix saved before it), makes the transition over its bars
  and moves on by itself. The design is in [docs/plans/blend.md](plans/blend.md).
- Every track plays in the strip: stem parts, drum racks, Step Slicers, and one-shot, vocal one-shot and pad tracks, each as it
  plays in the mixer (steps, hold, trim, warp, fades, pitch areas, level and effects). A one-shot or pad track counts
  as changed between two snapshots when anything on it differs, its level, EQ or reverb included, so it gets a
  transition of its own; when nothing differs it plays on through the move without starting again.

### Layers

- **Favorite and dislike on a track:** every track has a heart and a thumbs-down beside its song.
  - The heart keeps the track's part in **Layers** and likes it. On a stem track it teaches the recommendations to
    deal more parts like this one; on a one-shot, vocal one-shot or pad track it also stars the sample in your
    library, as in the Samples tab.
  - The thumbs-down is the dislike: fewer parts like this one on a stem track, not-for-me for a library sample.
  - A dislike takes a favorite back, and a second click on either takes it back. A small box opens after a favorite
    to tag it there and then; it closes by itself if you leave it.
- **Layers** (the first button in the bar, with how many you have) opens a panel at the right with the parts you
  favorited, grouped by what they are: Drums, Tops, Bass, Vocals, Other, One-shots, Vocal shots, Pads, Racks and Step Slicers. Each
  layer keeps its part as it was when you favorited it: the song's bars, splice and pitch areas, or the sample with
  its steps, trim and shape, or the rack's pads and pattern, with its effects. Favoriting the same part again updates
  it rather than adding another.
  - **Find one:** type in the search box (names, songs, tags), or click tags at the top to show only the layers that
    have all of them (click again to drop one).
  - **On each layer:** **▶** plays it once at the mixer's tempo, in its own key. **put in** puts it in a track of its
    kind: an empty one, else the first one that isn't locked (↶ on that track goes back to what was there), else a
    new track. **＋ track** always adds a new track. Either way it follows the mashup's tempo and key, as any part you
    put in does.
  - **A bounced layer** (from **⋯ → Bounce to a layer** on a Step Slicer) is audio, not a song's bars: **put in** and **＋ track**
    play that file in a track of the slicer's stem, fitted to the mixer's tempo and key like any loop; a slicer's row can play
    it too (its name menu, **Use a bounce…**).
  - **＋ tags** or **edit tags** adds tags (Enter after each; the ones you have used are offered as you type; tags are
    kept in lowercase) and removes them (×). **rename** names it (Enter). The heart unfavorites it: it leaves the
    panel and the track's heart goes off. Its name and tags are kept in case you favorite it again.
  - Layers are kept in the library's database (the `mash_layers` table), so they are there in every mashup.

### Export to Ableton

**⇩ Ableton…** writes the mashup as a Live set: a track per slot, each part a looping clip at the tempo. Each Live
track's name starts with its track's number from the mixer ("3 Vocals · Artist — Title"); a Shadow track carries
its track's number. The button opens the export's options, each with its **?**: the **layout** and the **effects**,
**pitch areas** (when the mix has any), **drum racks** (when it has a rack) and **bars each** (in the arrangement);
your last choices are kept. **⇩ save the Live set…** then asks where to save it.
[What carries over](plans/mashup-ableton.md#what-carries-over) lists each control.

- **Scenes and arrangement.** In Session View each snapshot is a scene (A, B, C…; without snapshots, one scene),
  each part a clip in its track's slot looping over its own bars. A slot that isn't in a snapshot, or is muted only
  there, is an empty slot with its stop button, so launching the scene sounds like recalling the snapshot. A slot
  muted throughout keeps its clips on a muted track. A snapshot's own level becomes the clip's gain. The set can
  instead lay the snapshots end to end in the Arrangement (4, 8 or 16 bars each, with a marker each), or both.
- **As the strip plays.** With two snapshots or more, the layout menu has **as the strip plays**: the play strip on
  auto, once through, as one continuous Arrangement. Each snapshot is held for the strip's hold, each transition
  takes its own bars, and every layer changes with its own style and bars, as the strip plays it. The run ends on
  the last snapshot after its hold (auto stops there; it does not go back to the first). A part's clip runs only
  where it sounds, its loop in step with bar 1, so clips overlap where a blend does; a slot gets a second track for
  that (its number with "b", as "3b"), or when its parts need their effects set another way. Every track starts with
  a **Blend** Utility whose Gain automation is the blend: crossfades, a cut's short ramp, and a level that glides on
  a layer that stays. A filter handoff also gets a **Blend filter** EQ Eight with automated cutoffs. Both come before the track's
  effects, so reverb and delay ring on after a part has gone. There is a locator at each snapshot and at each
  transition, and the loop brace spans the whole run. A muted part plays nowhere, as in the strip. Each snapshot is
  also a scene in Session View, to launch while you work: its parts on the tracks they play on in the run (a
  second track's clips too), each at the snapshot's own level, looping from its start. The Blend and Spatial FX
  automation is only in the Arrangement, and a scene's clips may still play through it as it stands where the
  Arrangement's playhead is, so a track can come in silent or filtered. If one does, move its Blend Gain: Live then
  leaves that automation off until you press **Back to Arrangement**. Not yet checked in Live.
- **Groove.** Parts are exported already bent to the Master Groove, so the clips play it in Live as they do here.
  A drum rack's notes carry it too, and in the groove-editable form the set's Groove Pool groove holds the rack's
  swing and the Master Groove together, a sixteenth at a time. Not yet checked in Live.
- **Where it goes.** It asks where to save, in the Mac's save dialog, starting at `Mashups/<name>/` in your Ableton
  samples folder. Enter keeps that; another place or name puts the set there and its parts in `<name> Parts` beside
  it. After saving somewhere else, **always save mashups in this folder** in the message makes that folder the usual
  place (for example on an external drive; it is the `mashups` line of the config file). Folders of earlier exports
  can be moved there in Finder. Exporting again under the same name writes new part files (named by their content)
  and leaves the old ones in the parts folder.
- **Effects** come along one of two ways (the **?** beside the choice explains them).
  - **effects as Live devices** (the default) sets Live's own devices to match, fitted to the mixer by measuring
    them in Live. On each track that uses them: an EQ Eight (hi's low-pass as two 12 dB high cuts), a Delay, and a Hybrid Reverb playing the mixer's own
    impulse response with the mixer's filters in it, its own EQ off. A track with its own reverb plays a file of its
    own: its room, decay and pre-delay made as the mixer makes them, its high cut filtered in (Hybrid's own Pre-Delay
    and EQ stay off; a long pre-delay and the high cut in such a file have not yet been checked against Live by a
    bounce, and the message after the export says so). A track with both delay and reverb sits them
    side by side in a Delay & Reverb rack (Dry, Delay and Reverb chains, as the mixer runs them). Harmonics become a
    rack that plays the part beside a Saturator (the driven sound) or a Roar (the octave), before the EQ. With **GLUE** on, Drums
    and Tops go into a group track with a Compressor; with **MASTER** on, the Main track gets an EQ Eight and two
    Compressors, its fader at -0.9 dB. You can change all of it in Live. It is close, not identical (the echoes are
    a little duller around 4 to 5 kHz; the compressors keep their own pace). Each track's devices are set from the
    first snapshot it plays in: a later snapshot's levels and mutes carry, but not its own EQ, delay, reverb or
    harmonics, and the message after the export says how many snapshots that leaves out (**effects rendered** keeps
    them). **As the strip plays** instead puts such a part on a second track set its way, except a layer that stays
    into the next snapshot, which keeps its first settings (the message says which).
  - **effects rendered** writes EQ, delay and reverb into each part's audio, the
    echoes and reverb wrapped round the loop, each snapshot with its own settings. Nothing to change in Live, and no
    glue or master. Ordered tracks additionally render their harmonics in the chosen order. Ordered rendered export explicitly rejects active Spatial FX or Duck rather than dropping them; bypass ineffective stages or use native Live devices.
  - **dry**, or FX switched off, leaves them out. The ducks and the blends between snapshots are not exported.
- **Spatial FX** comes along with **effects as Live devices**: each track with a Spatial FX knob set gets a
  Spatial FX EQ (EQ Eight), Submerge (Hybrid Reverb playing the dark hall, for Hall) and a Spatial FX Utility
  (level, width, balance), set where the knobs are. While the mix modulates, in **as the strip plays** and in the
  arrangement, they are automated over the run, and a track with a shadow gets a **Shadow** track beside it. Scenes
  have no timeline: a scenes-only set has the knobs held, and no Spatial FX at all while the mix modulates (with
  **both** or **as the strip plays**, the scenes play through the Arrangement's automation). Effects
  dry leaves Spatial FX out. Legacy rendered export retains its earlier Spatial limitation; ordered rendered export reports an error when it would omit active Spatial FX. Native ordered export maps the representable device blocks and EQ8, with its Duck limitation reported in the export result. Native mapping is not a sample-identical bounce in Live.
- Named snapshots name the scenes and locators: a snapshot called *Drop* is the scene *Drop* and the locator *Drop*
  (*Intro › Drop* for the transition into it); one without a name keeps its letter.
- **Fades** become a Utility first on the track and, on each of its clips, an envelope on the Utility's Gain (Clip
  View, Envelopes, Utility, Gain) that fades in and out every time the clip loops, so you can change them in Live.
  With **effects rendered** they are in the audio instead.
- **Reverse:** Live has no reverse switch to set, so a track played backwards (**◀ reverse** in Shape) is exported as
  reversed audio in the clip's file, its fades after it as the editable envelope.
- A loop that starts on a half bar is exported from that half bar.
- **Pitch areas** on stem tracks are rendered into the parts, as you hear them here (**areas rendered**). **areas
  editable** instead writes each as a step in the clip's Transposition envelope (Clip View, Envelopes, Clip,
  Transposition), which you can move or change in Live (an area with cents is written as its exact value, such as
  2.25). Live's Complex Pro warping then does the shift, so it sounds different.
- **Drum rack tracks** become, by default, a MIDI track with Live's Drum Rack (**racks as Drum Racks**, shown only
  when the mashup has one).
  - A pad for each of yours, named after it, playing a copy of its sample with its start and end, tune, decay,
    level, mute and choke group, and a pad for each take on the notes after it.
  - Each snapshot's pattern is a MIDI clip with every hit at its exact time (swing, humanize, flams) and its
    strength as the velocity, so you can edit both in Live.
  - The pads' levels, velocities and decays are set to how Live's Drum Sampler was measured to play them, so the
    rack sounds as it does here (within about a dB).
  - The level an audio track keeps in its clips' gain (the make-up for the delay's and reverb's Dry/Wet, a
    snapshot's own level) is a Utility right after the Drum Rack.
  - **racks as Drum Racks, groove editable** (beside the other export choices, with a **?**) puts the notes on the
    grid instead and the swing in a groove in the set's Groove Pool ("DigitalCrate swing 25%"). The groove's Timing
    then changes the swing in Live (100% as here, 0% straight) and its Random the humanize (Live's own randomness,
    set to the same spread as yours at the set's tempo). A rack swung more than 50% can't be a groove in Live: its
    swing stays in its notes, and the export says so. Without a groove to build on, the groove form keeps the timing
    in the notes.
  - **racks as audio** writes the pattern as an audio loop rendered as the mixer plays it, the safe choice if Live
    refuses the set; with takes every kind of clip runs until they line up again (up to 6 cycles).
  - With **effects rendered**, or a Live without a factory Drum Rack, racks are audio, and the message says so.

### How Mashup works

- **How the dice picks:** each candidate part scores by the starting guesses (how active it is, how little it has to
  be stretched and shifted, how well its notes fit what's playing, how still its harmony is, and how close its sound
  is to the stems you kept rather than threw out, with its own song left out), plus your taste model's score for the
  stem's sound and its song: what you starred in the library and kept in Mashup. The taste term decides the order;
  how widely the dice spreads its deals over the best songs is as before (it would otherwise keep dealing the same
  few songs you like most).
- **Parts you turned down come back less:** a part you re-rolled within seconds (or 20 s of listening), removed or
  disliked, and never kept, scores lower the next times, more for each time, fading by half in a week. The rest of
  that song's stem gets a milder version. Anything you keep, lock, snapshot, save, rate 👍 or listen to for a minute
  clears it. (Before, a part re-rolled away was dealt again and re-rolled again 118 times out of 127.)
- **It learns:** 👍 and 👎 rate the whole combination; a part you throw out within seconds counts a little against
  it, one you keep or lock a little for it. These feed the taste model (refitted in the background).
- The model switch for the dice is on the Taste page (see [Taste](#taste)).

## Chords

**🎼 chords** suggests progressions for a sample and plays them on a pad with a keyboard display.

- Chords are scored on how much of the sample's notes they contain; progressions favor good movement and smooth voice
  leading, flavored by mood (soulful → 7ths and 9ths, dark → minor 9ths, ethereal → sus and add9).
- If the sample has its own changes: *follows* enriches them, *reharmonized* substitutes.
- **Bass:** held roots, root–fifth, 8ths, syncopated, or walking.
- Export as **MIDI** (chords and bass on separate tracks), or render both into the sketchpad.

## Pads

**🎹 pads** slices a sample at its syllables or notes onto keys (`1–4 · Q–R · A–F · Z–V`). Play them, **● record** a
quantized 1–4 bar pattern, save it as a sample, or export the slices as a Drum Rack.

## Drum Racks from songs

**🥁** next to a song, album or artist opens its drum hits as a playable rack. Drop the pads you don't want and export
an Ableton Drum Rack (`.adg`).

## Drum check

**On hold:** the check failed a listening test (it called obvious snares and toms clean kicks), so it is switched
off. Mining doesn't run it and `drumcheck --apply` refuses; the dry run, `--undo` and the review queue still work. See
[docs/plans/drum-check.md](plans/drum-check.md). What follows describes the check as built.

Drum one-shots are labeled by which separated drum pieces strike, and that often goes wrong: a "Kick" that is a
conga, a "Shaker" that is a kick, a kick with a cymbal ringing over it filed as a plain kick. The drum check listens
to each hit and compares it with its subtype:

- **Kick:** most of the energy under 150 Hz. A hit filed as something else with three quarters of its energy down
  there and nothing ringing above it is a kick alone.
- **Cymbal:** energy above 5 kHz still ringing 120-500 ms after the hit. A kick or snare with one becomes
  **Kick + Cymbal** or **Snare + Cymbal**; a closed hat that rings is an open hat. Tambourines ring too, so **Shaker &
  Tamb** is left alone.
- **Not a drum:** a low note that holds, without a kick's falling pitch, is bass in the drum stem.
- When the sound rules out the filed piece, the drum classifier learned from your labels (below) names what it is, if
  it clearly favors one piece that fits the sound.

Each hit comes out **clean**, **combo** (another piece is there too), **wrong** (it's something else) or
**borderline**. Only clear cases move; borderline ones stay where they are and wait for you. Hits you moved yourself
are never touched, and a hit you labeled goes where your label says.

- **Review:** the **Processing** page shows how many hits wait for review, linking to `/drumlabel?queue=review`.
  Each plays with the reason it was flagged. Mark every piece you hear and press Enter: the hit is filed under the
  subtype your label names, and the label also trains the classifier. **Not sure** or **Not a drum** leaves it
  where it is.
- **Mining** runs the check on every new hit: clear failures are filed right, borderline ones join the review queue,
  and held bass notes are dropped.
- **Your library:** `digitalcrate drumcheck` is a dry run. It writes nothing and prints, per subtype, how many hits are
  clean, would move and where, and would be flagged, with examples. `--out FILE` saves every verdict.
  `drumcheck --apply` sends the moves and flags to the running app, which makes them as it makes your own moves
  (files into their new folders, favorites, collections and sketches following). It won't while a job is running.
- **Undo:** `digitalcrate drumcheck --undo` puts back every hit the check moved, each with its old subtype, folder and
  category override as before. A hit you've moved again since stays where you put it.
- **Drum labels:** `/drumlabel` without the queue is the original labeling round, a stratified handful of hits. The
  check was tuned against those labels: it agrees with them on the whole set of pieces in 37% of hits, against 24%
  for the filed subtypes, and it gets more right on every piece. See [docs/plans/drum-check.md](plans/drum-check.md).

## Search

- **≈ by sound:** describe it ("dusty piano chords, melancholy, -drums"); commas mean AND, `-word` pushes away.
- **🎧 feels like…:** a YouTube link, a file, or "artist – title"; finds what feels like it. Nothing is sampled from it.
- **🎚 fits my track:** drop in a bounce of your own song; samples are ranked by key distance, loop stretch and sound,
  each saying why. One click adopts its key and tempo. The file is analyzed and deleted, never stored or sent.
- **🌌 Galaxy:** every sample on a map by sound.
- **Lyrics:** Whisper transcribes vocal samples; search them, or filter *with words* / *wordless*.

## Editing

- **Editor:** trims, stretch, pitch (clean or **tape**), Tone, fades, reverse, and **Tune to** a key. ↺ reset.
- **Selecting part of a sample:** drag on the waveform. Bar lines are counted from where the selection starts (the line
  marked 2 is two bars on), and the length sticks at whole bars (1, 2, 3…) of the sample's
  tempo, or the project's; hold ⌥ to move freely, or untick *stick to bars*. The same goes for trimming a sketchpad
  lane. The fade knobs sit on the selection's top corners; the waveform under a fade stays visible, faintly.
- **Loops:** with *loop* on, the crossfade blends the selection's end into the audio that leads into its start (the
  shaded lead-in before the selection). The saved file is exactly the selection's length and starts clean, so it
  loops seamlessly and still plays right from the top. The settings an edit was saved with are kept with it.
- **Drums:** Punch, Decay, Drive and Low cut; pitch defaults to tape.
- **Your plugins:** any installed AU or VST3 effect, with its controls.
- **✨ Suggested edits:** a dozen candidate edits are rendered and judged by your taste model; you get the best three
  (different kinds) plus a wildcard. Rate them 👍/👎 (optionally *too much*, *too subtle*, *sounds processed*,
  *wrong mood*) and it learns which moves you like, and how strong. They're worked out in the background when the
  editor opens.
- **Variations:** generative reworks chosen by what you've liked.

## Taste

- Learns from ★, ✕, collections and what you've heard, and from the stems you keep or throw out in Mashup.
- **How recommendations work:** one shared taste model ranks "for you", the crate, discover, sets, Fits my track,
  drum kits, Mashup's one-shots and pads, the edit suggestions' judge, and adds its say to the Mashup dice.
  - It is a Bayesian model of the sound you like (CLAP embeddings, with a smooth nonlinear term), the sample's type
    and measurements, and each song's and artist's own lift, shrunk by how much songs differ.
  - A favorite counts yes; a sample you heard and didn't star counts no; one you never heard counts nothing. A stem
    you kept in Mashup is evidence about the same taste, weighted by how far Mashup choices follow it.
  - It knows how sure it is: **discover** is a draw from that uncertainty, so a sound it hasn't seen you rate gets a
    fair chance.
  - It refits in the background (10-15 s) after you rate or listen; meanwhile the previous fit serves, so **why
    this?** and the Taste page can lag a fresh rating by a few seconds.
  - **Today's vibe** still uses the earlier model, which weighs recent listening.
- **The switch:** on the Taste page, under *Which model deals*:
  - `samples` is **new** (the shared model) or **old** (the earlier blend).
  - `mashup` is **new** (guesses + taste), **w0** (the guesses alone) or **old** (the weights learned before, which
    measured no better than chance).
  - `fit` (one-shots and pads) is **new** (the sample's notes against each bar's chords and the key) or **old** (the
    sample's chroma against the bars').
  - `stemfit` (stem parts) is **new** (half each bar's chord, half the notes its bars play), **chords** (each bar's
    chord alone) or **old** (the bars' chroma, pitched stem tracks only).
  - Saved in `_data/reco/settings.json`.
- **What is logged:** every Mashup deal is an impression (what else was on offer, each one's chance, the model that
  dealt it); what became of each part (replaced, kept, saved, rated…) is an outcome. The "for you" and discover
  rankings the page is served are logged too, once per ranking (the top 50 with their scores and the model). This is
  what lets a later model be tested against how the current one dealt.
- **💡 why this?** on any sample: its rank, what drove it (the model, closeness to a like, its song), what pulled it
  up or down, and the liked samples it's closest to.
- **🧠 Taste page:** honest held-out accuracy over time for the model in use, *How well each recommender predicts
  you* (every surface's latest harness result: the model in use, the one it replaced, the interval, or "too little
  data"; **measure again** runs every task in the background), what it has learned in words (still read from the
  earlier model, and labeled so), where it's wrong, and which samples would teach it most.
- **`digitalcrate reco eval`** measures every recommender on held-out data, read-only: by song, forward in time, by
  sample. `--task mashup_part`, `--quick`, `--show` (the last results). `digitalcrate reco log` lists what is logged.
  Results go to `_data/reco/runs/`.
- **Your styles:** songs are tagged with 400 Discogs styles from their audio; the ones behind your likes guide
  **🔭 Scout** and suggest new artists via ListenBrainz.

## Scout

Finds new music to sample on YouTube. Nothing enters the library until you press **add source**.

- **Search for** 🎤 raw singing, 🌫 pads & textures, or 🧭 your styles. It listens to a minute of each result (the
  middle of long videos) and scores it for that. Playlists, DJ mixes and music videos are skipped.
- Finds are **grouped by search** and ranked within their kind. **▶** plays the three best moments; the title opens
  YouTube at the best one.
- **🔭 more** on a good find listens through its channel and searches built from its title and artist, with titles
  that promise what you're after ("acapella", "drone") first.
- **add source** downloads and mines it, and also prepares its stems for Mashup when it has a steady 4/4 (an
  acapella or a drone is mined but left out of Mashup). Turn off **stems for Mashup** at the top of the tab to skip
  that (`ingest --no-mashup` from the command line).
- **✕** and **add source** teach the ranking: closer to what you added, further from what you dismissed.
- **dig deeper** repeats a search further down YouTube's results.
- The daily run deletes the previews of finds over 14 days old that you skipped or added (or that were filtered out);
  finds still waiting keep theirs.
- **Daily finds:** once a day while the app is open, it runs up to three searches by itself (more like your latest
  add, your best search again, one you haven't tried) and shows the results at the top. Turn it off in the tab.

## Organizing

- **📁 Collections:** named sets of samples for a project, also kept as folders of links in `Collections/`.
- **🧩 Sets:** your favorites grouped into sets of 3–6 that all fit together, each with what would complete it.
- **Project mode:** a key and tempo (or Ableton Link) that previews, the sketchpad and exports conform to.

## Mining and sources

- **⚙ Processing** runs and watches mining: *breadth* (new artists across genres), *most promising*, or *like my
  favorites*, with a preview first. Whole-library passes (styles, lyrics, credits) start here too.
- **First run:** the app asks for your folders, mines a first batch, and opens the library. **⚙** changes folders
  later; **⏻** turns it off.
- **Sample credits:** songs MusicBrainz lists as sample-based are skipped. If MusicBrainz can't be reached, the
  song is tried again next time rather than marked as checked.
- **Long songs:** a song over 60 minutes is skipped as *too long*.
- **Mining again** (`--reprocess`) keeps a song's old samples until its new ones are written; a run that stops halfway
  leaves them as they were.
- **Backups:** `digitalcrate backup --install` saves ratings, favorites, sketches, edits and config nightly (14 kept);
  `--restore FILE` puts one back.

## Export

To `Ableton User Library/Samples/DigitalCrate/…` with an `_info.csv`, optionally conformed to a key and tempo, with
MIDI for tonal samples and a Drum Rack (drum hits start on the hit; the first 92 samples). Samples with a sustain loop
get it baked in, stored in the WAV (the `smpl` chunk most samplers read), and a Simpler preset (`.adv`) next to them
that holds on the loop while a key is down. From the CLI:
`digitalcrate export --favorites --rack --key Fm --bpm 124`.

## Master check

**Master check** (top bar; also on the Mashup tab) measures a finished mix and says, in plain words, whether it is
ready to release and what to do if not. It doesn't change the audio: it tells you which devices to put on Live's Main
track.

- **What to check:** drop a bounce on the panel, choose the file, or paste its path (WAV, AIFF, FLAC; an MP3 works
  but its peaks are a little off). On the Mashup tab, **record and check** plays the mashup and records 30 s to 2 min
  of the mixer's output (after MASTER when it is on); that is a sketch of the finished track, so check the Live
  bounce before release.
- **The answer first:** one line such as "Ready to release with +2.0 dB of gain", or what to fix. Below it, a card
  per topic, each with its number, a verdict (**Fine**, **Worth a look**, **Fix**), why it matters and what to do;
  **How to do it in Live** opens the steps.
- **What it measures:**
  - *Loudness* (integrated, LUFS, as streaming services measure it). Spotify and YouTube play music at about
    -14 LUFS, Apple Music at -16. A quiet mix with room under its peaks is told how much gain to add with no limiter;
    a quiet, dynamic piece whose peaks are already high is told to stay as it is rather than be limited up to -14.
    A loud master is told it will be turned down, so nothing is gained by pushing it.
  - *True peak* (dBTP, between the samples): -1 dBTP or lower, so encoding to MP3 or AAC doesn't clip.
  - *Clipping:* flat tops in the waveform, which a limiter can't undo.
  - *Dynamics:* the loudness range (LU) and how far the peaks stand above the average. Very even but not squashed
    means "add no compression".
  - *Low end in mono* (below 120 Hz) and the *stereo* width overall, for phones, small speakers, clubs and vinyl.
  - *DC offset*, *tone* (described, not judged, without a reference), *the start* and *the ending* (a cut-off end,
    too little or too much silence, the length of the fade) and *delivery* (format and bit depth).
- **Charts:** short-term loudness over the whole track, with -14 and your average marked; and the band balance, the
  share of the energy in each octave. Hover either for the values.
- **On the Main track in Live:** the devices in order (Utility for Bass Mono or DC, an optional EQ Eight, Utility for
  the gain, a Limiter at -1 dB with True Peak on), then bounce and check the bounce here.
- **References (optional):** add released tracks you'd like yours to sit beside, by path or by dropping them on the
  reference box. Their loudness, peaks, range, width and band shares appear in a table next to yours, their balance
  in the chart, and a few cards compare the two. They are only measured: never copied, never kept, and a dropped one
  is forgotten when the page closes. The advice still aims at the streaming targets, not at a reference's loudness.

## Keyboard and MIDI

- ↓/↑ (J/K) move through the list with a preview (P toggles it), Enter edits, F ★, X ✕, C 📁, A adds to the
  sketchpad, / searches, ? lists everything.
- **🎹 MIDI controller:** map play, next, ★, ✕ and the chop pads (*learn*, then the pad). Chrome, Edge or Firefox.
- **Vocal Chopper:** with a Vocal Chopper selected in Mashup, **A W S E D F T G Y H U J K O L P ;** play its chops from
  C3 up (Live's computer keyboard: **Z X** octave, **C V** velocity), MIDI notes from C3 (60) up play them too, and
  pitch bend and the mod wheel turn its wheel. **⌘A** over its waveform selects every chop.

## How it works

```mermaid
flowchart LR
  A[Your music] -->|scan| DB[(SQLite)]
  A -->|scout: CLAP on snippets| R[ranking]
  R --> P
  subgraph P[process / drums, per track]
    direction TB
    d[tempo · beats · key] --> s{drums or bass?}
    s -->|yes| sep[Demucs / RoFormer stems]
    s -->|no| raw[original mix]
    sep --> cut[phrases · chops · loops · one-shots]
    raw --> cut
    cut --> q[cleanliness · CLAP · key · note]
  end
  P --> DB --> B[build: moods · compatibility · kits] --> L[SampleLibrary/ + Browser.html]
  DB --> S[serve: search · conform · sketchpad · chords · racks]
```

- **Mining:** Essentia (tempo, key) and Beat This! (beats, downbeats). Stems (Demucs, MelBand RoFormer) only when drums
  or bass are present. Candidates are scored 0–1 for cleanliness; ≥ 0.40 is kept.
- **Drums:** Demucs drums → MDX23C DrumSep → one-shots, combinations and 1/2/4-bar loops.
- **Source policy:** sample-based producers (Burial, Gas, Madlib…) are reference only, never sampled; hip-hop is
  vocals only. Extend it in `digitalcrate.toml`.
- **Compatibility:** harmony (Camelot + chroma) × tempo × role and sound.
- **Taste:** a hierarchical Bayesian logistic regression (Laplace posterior) on CLAP principal directions, a
  Gaussian-process term through 400 landmark sounds, the sample's metadata, and song and artist random effects, with
  every prior's strength set by the evidence and the probabilities calibrated. Mashup choices enter with their own
  offset and a learned trust. See [docs/plans/recommend.md](plans/recommend.md).
- **Conforming:** the smallest pitch shift to the key; Signalsmith Stretch or tape-style Re-Pitch, picked in blind
  listening tests.
- **Chords:** basic-pitch notes + chroma, mood-colored vocabulary, beam search with voice-leading terms.
- **Groove:** onsets from each prepared song's drums stem (librosa at 5.8 ms, set back to the attack), laid on the
  song's bar lines in sixteenths, less how far its beats lag its hits (its *lag*, 10–17 ms on the songs measured, so
  a straight song reads straight); the median offset of each of the sixteen slots is the song's groove, and the
  median of the odd ones its swing. A part is bent to the target by one Signalsmith Stretch stream over the whole
  loop (the engine the tempo fit already uses, its state carried through the map as Live's Complex mode carries a
  clip through its warp markers): every hit of the bar is a point of the map, placed on its 16th, the stretch
  between hits spread evenly; nothing is cut or restarted. The stream is a small C++ shim round the vendored
  header, built once with clang++ into the library's build folder.
- **Sustain loops:** inside the steady part of a sound, the loop end's waveform is matched against every earlier
  position (normalized cross-correlation), checked for level and timbre, and the seam's spectral jump is measured;
  a short crossfade is baked in when needed. About 55% of sustained samples loop cleanly.
- **Separation grain:** a sample cut from a stem is compared with the original mix at the same spot; a separation
  mask that flickers from frame to frame between 1 and 8 kHz is the watery "musical noise" separators leave. Grainy
  cuts are tagged and rank lower, and `grain --recut` cuts them again with Demucs's fine-tuned model (`htdemucs_ft`,
  which mining now uses: far less grainy in blind listening) in place, keeping favorites and sketches pointing at
  them.
- **Takes:** samples of one song that don't overlap and are of similar length group when they are the same drum
  type and close in sound (drums), share at least half their sung words (vocals), or (keys, strings, pads and
  melodies, as one family) sound nearly alike and play the same notes, or play the same notes with a similar sound
  and the same loudness shape over time: the same figure again in a changed arrangement.
- **Pads:** chords from [madmom](https://github.com/CPJKU/madmom)'s deep-chroma chord recognizer. A pad holds at
  most 2 distinct chords, with its chroma close to its average throughout and a steady level. Mining also looks for
  pads on purpose: stretches of the instrument stem that hold 1–2 chords, cut into 2, 4 or 8 bars starting on the
  chord change (or 6–12 s without a steady tempo).
- **Song sections:** [All-In-One](https://github.com/mir-aidj/all-in-one) (optional), with its neighborhood
  attention reimplemented in plain PyTorch so it needs no compiled NATTEN. Mining reuses its stems (about 5 s a song);
  exposed sections get a small bonus and loops avoid crossing a section change.

## Command line

```text
scan [--root DIR]                  catalog the music folder
scout                              rank tracks for sample-worthy material
process [filters]                  --artist A --match S --genre G --all --top N [--for vocals|pads|rnb]
                                   --drum-only --reprocess --mashup --words --build
drums --top N                      mine percussion
build                              moods, compatibility, kits, folder views, Browser.html
serve [--port 8765] · open · app   the app
firstrun [--mine N]                what the setup page runs
status                             how many tracks are in each state
trash [--empty]                    deleted samples
taste                              how well the taste model predicts you (reco eval --task sample_taste --quick)
reco eval [--task T] [--quick]     every recommender on held-out data (read-only); reco eval --show, reco log
ingest URL|FILE|FOLDER [--drums]   add a source and mine it (--no-mashup: don't keep its stems for Mashup)
export --favorites|--kit K|--ids … [--rack] [--key Fm --bpm 124]
backup [--install] [--restore ZIP]
ytscout "query" [--mode voice|pads|guided]   also --more VIDEO_ID, --auto (the daily finds)
styles · lyrics · credits          whole-library passes
notes [--limit N]                  measure one-shots' and pads' notes and tuning, for Mashup's harmony fit
policy                             apply the source policy to every track
loops [--redo]                     find sustain loops in pads, drones and held chords
pads [--redo] [--no-move]          label chords of sustained samples; move non-pads to Strings & Orchestral
drumcheck [--out F] [--apply] [--undo]   check drum one-shots against their sound (dry run by default)
pads --mine [--limit N]            look at mined songs again for pads only (adds, removes nothing)
grain [--recut]                    score stem samples for separation grain; --recut: cut grainy ones again
stems [--random N] [--limit N]     prepare songs for Mashup (favorites' sources + N random, 40 by default)
stems --new-artists · FOLDER …     songs by artists Mashup lacks; every mined song under these folders
stems --tops-only · --chords-only  Tops, or chords and keys, for songs already prepared
stems --groove-only                onsets and groove (swing), for songs already prepared
sections [--limit N]               song sections (needs All-In-One)
reloop [--fix]                     re-cut older loops onto downbeats
```

## The library on disk

```
SampleLibrary/
  Vocals/ · Vocal Atmospheres/ · Pads & Atmospheres/ · Strings & Orchestral/ · Chords & Keys/
  Melodies & Leads/ · Textures & Field/ · Bass & Sub/ · Percussion/      split by subtype
  Edits/ · Favorites/ · Collections/ · Kits/ · _By Key/ · _By Tempo/
  _Reference/ (never exported) · _data/ (database, trash)
```

File names carry what Ableton's search needs: `VoxChop_05A-Cm-Ab_136bpm_Artist-Title_1m42s_ae127b.wav`. Add the folder
in Live under *Places → Add Folder…*.

## Configuration

Setup saves folders to `~/.config/digitalcrate/digitalcrate.toml`; a `digitalcrate.toml` in the repo (see
`digitalcrate.example.toml`) or `DIGITALCRATE_MUSIC` / `DIGITALCRATE_LIBRARY` / `DIGITALCRATE_ABLETON_SAMPLES` override
it. A `[genres]` table fixes wrong genre tags. Mashup's render cache (`_data/stems/cache`) is kept under 6 GB, least
recently used files deleted first and made again when needed: `render_cache_gb` in the config file or
`DIGITALCRATE_RENDER_CACHE_GB` changes it (`DIGITALCRATE_RENDER_CACHE_GB=0`: no cap). Thresholds: `digitalcrate/config.py`. Models:
[`models/README.md`](../models/README.md). `tools/gifs.py` regenerates the GIFs (`DIGITALCRATE_HIDE="Artist"` leaves an
artist out). `tools/perf.py` times page load, every tab and opening a saved mashup; run it against a mirror of your
library (`perf.py mirror`, then `perf.py serve`), which reads your audio but can't write to the library.

Jobs the app starts run below it: library passes at the lowest CPU and disk priority, ingest and scouting a step
higher, mining runs just under the app, so playing and browsing stay quick while they work. One heavy job (mining,
ingest, scouting) and one library pass run at a time; others wait their turn.
