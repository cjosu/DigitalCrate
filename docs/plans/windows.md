# Plan: Windows support

Status: planned, not started. DigitalCrate currently runs on macOS (Apple Silicon) only.

## The idea

The app is a Python server with a browser front end, so most of it already runs anywhere. What ties it to the Mac
is a short list of things: one analysis library with no Windows build, an Apple-only speech model, a native
drag helper, and about a dozen calls to macOS tools. The plan replaces each with a cross-platform version behind one
small platform module, so the Mac keeps working exactly as it does now.

## Two routes

1. **Native Windows (the goal).** Everything below. The analysis library (Essentia) is about half of the work.
2. **WSL2 first (cheaper).** The app runs in Linux on Windows, and the browser runs on the Windows side. Essentia
   installs there. Only the GPU, lyrics and path items are needed. The drag helper and Explorer reveal won't
   work, and a library on a Windows drive (`/mnt/c/...`) scans slowly. This is a usable halfway point, but it isn't
   the finished product.

Recommended order: do steps 1 to 4 below, which also make WSL2 work. Then do Essentia, then the drag helper.

## What has to change

### 1. A platform module

New `digitalcrate/platform.py`. Every OS-specific call goes through it:

| Need | macOS now | Windows |
|---|---|---|
| Reveal a file | `open -R` (serve.py, export.py, browser.py, harmony.py, pads.py, combos.py, drumexport.py) | `explorer /select,<path>` |
| Open a file or URL | `open` | `os.startfile` |
| Bring Live to the front | `osascript` (mix/live_export.py) | `os.startfile` on the .als, or skip |
| Alerts | `osascript display alert` (app.py) | a message box via `ctypes`, or the browser |
| Single-instance lock | `fcntl.flock` (__main__.py) | `msvcrt.locking`, or the `portalocker` package for both |
| Memory pressure | `memory_pressure`, `sysctl` (memguard.py) | `psutil.virtual_memory()`, which works on both |
| Process limits | `resource` (__main__.py) | skip on Windows |
| Background processes | `start_new_session`, `SIGTERM` (serve.py, app.py) | `CREATE_NEW_PROCESS_GROUP`, `CTRL_BREAK_EVENT` / `terminate()` |
| Scheduled backups | `launchctl` (backup.py) | Task Scheduler (`schtasks`) |

### 2. Paths

- **The Ableton User Library:** `~/Music/Ableton/User Library` on the Mac, `~/Documents/Ableton/User Library` on
  Windows. Read Live's own preferences where possible (config.py, export.py, browser.py, combos.py, harmony.py,
  __main__.py).
- **Live's Core Library:** ableton.py's drum rack template points into `/Applications/Ableton Live 12 Suite.app`.
  On Windows it is under `C:\ProgramData\Ableton\Live 12 Suite\Resources\Core Library`. Search for both, and
  include the other editions (Standard, Intro).
- **Library drives:** settings that assume `/Volumes/...` should use whatever path the user picks, with drive
  letters allowed.
- **Live sets:** check that `als.py` writes Windows-style absolute sample paths that Live for Windows resolves, and
  that relative paths use the right separators. Calibrate with a set opened in Live for Windows, as the Mac exports
  were.

### 3. GPU and models

- `"mps"` in models.py and analyze.py becomes a `device()` helper: CUDA if present, then MPS, then CPU. On Windows
  without CUDA, half precision is off.
- The torch wheels on Windows are CPU-only by default. The installer offers the CUDA build when an NVIDIA GPU is
  present.
- Stem separation (Demucs, audio-separator) and beat tracking (beat-this) already run on CUDA or CPU. They are
  slower on CPU: expect several minutes a song.

### 4. Lyrics

`mlx-whisper` runs on Apple Silicon only. Use `faster-whisper` (CTranslate2, CPU or CUDA) on Windows and keep mlx on
the Mac, both behind the same function in lyrics.py. Check that the timestamps line up the same way.

### 5. Essentia (the largest item)

Essentia has no Windows wheels. The app uses four of its pieces:

| Essentia call | Where | Replacement |
|---|---|---|
| `KeyExtractor` | analyze.py | a chroma-based key profile (librosa CQT chroma + Krumhansl/Temperley profiles). The same method is already in the analysis scripts. |
| `RhythmExtractor2013` | analyze.py, conform.py | beat-this (already a dependency) for beats and tempo |
| `FrameGenerator` | analyze.py | numpy framing |
| `TensorflowInputMusiCNN` (mel input for the style model) | styles.py | the same mel spectrogram computed with librosa, matched to Essentia's parameters |

The risk is that keys, tempos and styles shift slightly against a library already analyzed on the Mac. To test:

1. Run both versions on the test library and on a few hundred real songs.
2. Report key agreement, tempo agreement (including half and double tempo) and style top-5 overlap.
3. Switch only when they agree as well as Essentia agrees with itself across versions.

Keep Essentia on the Mac until then, behind a setting.

### 6. ffmpeg

It is used for decoding and conversion (audio.py, process.py, scout.py, styles.py, app.py, master.py). On Windows, the
installer adds it (`winget install ffmpeg`, or a bundled `imageio-ffmpeg`), and the code finds it on PATH or there.

### 7. The app shell and installer

- **The launcher:** app.py builds `DigitalCrate.app` (Info.plist, `sips` icons). On Windows it makes a Start menu
  shortcut that runs `digitalcrate open` with an `.ico` file (Pillow can write one), plus an optional
  "start at login" shortcut.
- **The installer:** `install.sh` becomes `install.ps1`. It installs uv and Python 3.11, then creates the venv from a
  Windows lock file. `requirements.lock` is per platform: generate `requirements-windows.lock` with uv.
- **The window:** the app opens the browser in app mode. On Windows, use Edge or Chrome with `--app=`.

### 8. Drag to Live

`dragpad.swift` is a small native helper that lets you drag a sample from the browser straight into Live. Windows
needs its own helper for that: a small C# or Python program that starts an OLE drag of a file. It's optional for a
first release, since "Reveal" and "Send to Live" still work. Until then, hide the drag grip on Windows.

### 9. Tests and CI

- **CI:** add a `windows-latest` job to `.github/workflows/tests.yml`, running unit tests first and the `--ui`
  browser tests once they pass.
- **macOS-only tests:** mark tests that need macOS tools (the drag helper, osascript, launchctl) with a
  `mac_only` marker instead of letting them fail.
- **Paths in tests:** look for hardcoded `/` paths, `/tmp`, line endings and file locking. Windows can't delete or
  rename an open file, so make sure every audio file and SQLite connection is closed before its file is moved.

## Size

| Step | Effort |
|---|---|
| 1-4: platform module, paths, GPU, lyrics | small to medium |
| 5: Essentia replacement and agreement tests | medium to large, about half the total |
| 6-7: ffmpeg, launcher, installer | small to medium |
| 8: drag helper | medium, optional |
| 9: tests and CI | medium, mostly fixing what CI finds |

## Open questions

- Is there a Windows machine with Live to test on? The Live export calibration needs a real bounce on Windows.
- Is a Windows GPU expected (NVIDIA), or should the CPU path be the main target?
- Should the README promise Windows support before the drag helper exists?
