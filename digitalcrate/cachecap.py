"""A size cap for a cache folder (the Mashup's renders: stems.CACHE). Least recently used files go first (the later
of their access and change times: a volume that doesn't record access times falls back to when the file was made).
Only plain files directly in the folder; never one being written (tmp*, .*, *.tmp) or one made in the last minutes."""
import os
import threading
import time
from pathlib import Path

MIN_AGE = 600      # s: a file this new may still be in use (just rendered, about to play)
EVERY = 300        # s: soon() checks at most this often
_LAST = {}
_LOCK = threading.Lock()


def _busy(name):
    return name.startswith(("tmp", ".")) or name.endswith(".tmp")


def trim(folder, cap, min_age=MIN_AGE, now=None):
    """Delete the least recently used files in folder until its files total at most cap bytes. -> (files, bytes)
    deleted."""
    folder = Path(folder)
    if cap is None or cap <= 0 or not folder.is_dir():
        return 0, 0
    root, now = folder.resolve(), time.time() if now is None else now
    files, total = [], 0
    with os.scandir(folder) as it:
        for e in it:
            try:
                if not e.is_file(follow_symlinks=False):
                    continue
                st = e.stat(follow_symlinks=False)
            except OSError:
                continue
            total += st.st_size
            used = max(st.st_atime, st.st_mtime)
            if not _busy(e.name) and now - used >= min_age:
                files.append((used, st.st_size, e.path))
    n = freed = 0
    for _, size, p in sorted(files):
        if total <= cap:
            break
        p = Path(p)
        if p.resolve().parent != root:  # (never outside the folder)
            continue
        try:
            p.unlink()
        except OSError:
            continue
        total -= size
        n, freed = n + 1, freed + size
    return n, freed


def _low():
    try:  # this thread only, in the background band (CPU and disk): PRIO_DARWIN_THREAD, PRIO_DARWIN_BG
        os.setpriority(3, 0, 0x1000)
    except (OSError, AttributeError):
        pass


def soon(folder, cap):
    """trim() in a background thread at low priority, at most once every EVERY seconds per folder."""
    key = str(folder)
    with _LOCK:
        if cap is None or cap <= 0 or time.time() - _LAST.get(key, 0) < EVERY:
            return None
        _LAST[key] = time.time()

    def go():
        _low()
        try:
            n, freed = trim(folder, cap)
            if n:
                print(f"render cache: {n} old files deleted ({freed / 2**30:.1f} GB) to stay under "
                      f"{cap / 2**30:.1f} GB", flush=True)
        except Exception as e:
            print("render cache trim failed:", e)
    t = threading.Thread(target=go, daemon=True, name="cachecap")
    t.start()
    return t
