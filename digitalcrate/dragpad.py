"""Dragging samples into Live: a small native helper (dragpad.swift) that is a real file drag source.

A web page can only offer a dragged file as a download promise (Finder takes it, Live doesn't). So the helper lays a
tiny native window (the grip) over the grip of the sample row under the pointer, as the page tells it where that is:
pressing it is pressing a native window, and pulling it drags the file itself. It also has a small window holding the
selected sample (the drag window, "⇱ to Live"), and opens the Mac's save dialog for the Live set. It is compiled once
with the Swift compiler of Xcode's command-line tools (kept under _data/bin, rebuilt when the source changes), fed
lines on stdin and read on stdout.

    grip(path, rect, dpr, row) -> {"alive", "ms"}    hide()    events(wait) -> [{"ev": "click"|"drag", ...}]
    show(path, start=True) -> {"alive": bool} or {"error": ...}     build() -> the binary's path
"""
import hashlib
import itertools
import os
import queue
import shutil
import subprocess
import threading
import time
from pathlib import Path

from . import config as C

SRC = Path(__file__).with_name("dragpad.swift")
_LOCK = threading.Lock()
_PROC = None
_SEQ = itertools.count(1)
_COND = threading.Condition()  # guards _ACKED and _EVENTS, wakes whoever waits on them
_ACKED = set()                 # the GRIP/HIDE lines the helper has carried out (by number)
_EVENTS = []                   # what happened on the grip, for the page: clicks and drags
_SAVED = queue.Queue()
_PAD = False                   # the drag window is open (the page's selection is sent to it only then)


def binary(root=None):
    h = hashlib.sha1(SRC.read_bytes()).hexdigest()[:10]
    return Path(root or C.DATA_DIR / "bin") / f"dragpad-{h}"


def build(root=None):
    """The compiled helper (compiling it first if this source hasn't been yet: up to half a minute, once)."""
    out = binary(root)
    if out.exists():
        return out
    cc = shutil.which("swiftc")
    if not cc:
        raise RuntimeError("dragging into Live needs the Swift compiler: run xcode-select --install")
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_suffix(".tmp")
    r = subprocess.run([cc, "-o", str(tmp), str(SRC)], capture_output=True, text=True)
    if r.returncode:
        raise RuntimeError("couldn't build the drag helper: " + r.stderr.strip()[-300:])
    tmp.replace(out)
    for old in out.parent.glob("dragpad-*"):
        if old != out:
            old.unlink(missing_ok=True)
    return out


_LOG_LOCK = threading.Lock()


def _log(*parts):
    """One line in _data/dragpad.log (the last few hundred kept): what the page asked and what the helper did, to see
    what happened on a drag that didn't work. Appended; cut back to its last 400 lines once it passes 100 KB."""
    try:
        f = C.DATA_DIR / "dragpad.log"
        with _LOG_LOCK:
            with open(f, "a") as fh:
                fh.write(time.strftime("%H:%M:%S ") + " ".join(str(x) for x in parts) + "\n")
                big = fh.tell() > 100_000
            if big:
                f.write_text("\n".join(f.read_text().splitlines()[-400:]) + "\n")
    except OSError:
        pass


def _read(proc):
    """The helper's answers, as they come (a thread per helper)."""
    global _PAD
    for line in proc.stdout:
        line = line.rstrip("\n")
        kind, _, rest = line.partition("\t")
        if kind in ("CLICK", "OUT", "DONE", "CLOSED"):
            _log("helper:", line)
        if kind == "CLOSED":
            _PAD = False
            continue
        if kind == "SAVED":
            _SAVED.put(rest)
            continue
        with _COND:
            if kind == "AT":
                if len(_ACKED) > 256:  # (answers nobody waited for)
                    _ACKED.clear()
                _ACKED.add(rest)
            elif kind == "CLICK":
                _EVENTS.append({"ev": "click", "i": int(rest) if rest.lstrip("-").isdigit() else -1})
            elif kind == "OUT":
                _EVENTS.append({"ev": "out"})
            elif kind == "DONE":
                f = rest.split("\t")
                _EVENTS.append({"ev": "drag", "i": int(f[0]) if f[0].lstrip("-").isdigit() else -1,
                                "taken": len(f) > 1 and f[1] == "taken", "app": f[2] if len(f) > 2 else "?"})
            _COND.notify_all()
    with _COND:
        _COND.notify_all()  # (gone: nobody waits for it)


def _send(line, start, arg):
    """Write a line to the helper, starting it (with arg) when it isn't running and start is set. -> alive"""
    global _PROC, _PAD
    with _LOCK:
        if _PROC is not None and _PROC.poll() is None:
            try:
                _PROC.stdin.write(line + "\n")
                _PROC.stdin.flush()
                return True
            except OSError:
                pass
        _PROC = None
        if not start:
            return False
        _PAD = arg != "-"
        _PROC = subprocess.Popen([str(build()), arg], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, bufsize=1)
        threading.Thread(target=_read, args=(_PROC,), daemon=True).start()
        if arg == "-":
            _PROC.stdin.write(line + "\n")
            _PROC.stdin.flush()
        return True


def _file(path):
    f = (C.LIB_ROOT / path).resolve()
    return f if C.LIB_ROOT.resolve() in f.parents and f.exists() else None


def _off():
    return bool(os.environ.get("DIGITALCRATE_NO_DIALOG"))  # (the tests: no window on the screen)


def _ask(line, start, wait):
    """Send a numbered GRIP/HIDE line and wait (up to wait s) until the helper has carried it out."""
    seq = str(next(_SEQ))
    t = time.perf_counter()
    if not _send(line.replace("\t#\t", f"\t{seq}\t", 1), start, "-"):
        return {"alive": False}
    with _COND:
        done = _COND.wait_for(lambda: seq in _ACKED or _PROC is None or _PROC.poll() is not None, timeout=wait)
        _ACKED.discard(seq)
    return {"alive": True, "acked": bool(done) and _PROC is not None, "ms": round((time.perf_counter() - t) * 1000, 2)}


def grip(path, rect, dpr=1, row=-1, wait=0.5, pointer=False):
    """Lay the native grip over this screen rectangle (x, y, w, h in the page's screen CSS px) for a library file.
    pointer: x, y are the grip's top left minus the pointer instead (CSS px), placed from where the pointer is.
    Starts the helper if it isn't running. -> {"alive", "acked", "ms": the time until the helper had it in place}"""
    f = _file(path)
    if f is None:
        return {"error": "not a library file"}
    if _off():
        return {"alive": False, "off": True}
    try:
        x, y, w, h = (round(float(v), 2) for v in rect)
        _log("grip", "from the pointer" if pointer else "at", x, y, w, h, "dpr", dpr, "row", row)
        return _ask(f"{'GRIPAT' if pointer else 'GRIP'}\t#\t{x}\t{y}\t{w}\t{h}\t{float(dpr or 1)}\t{int(row)}\t{f}", True, wait)
    except (TypeError, ValueError):
        return {"error": "a grip needs x, y, w, h"}
    except RuntimeError as e:
        return {"error": str(e)}


def hide(wait=0.5):
    """Take the grip away (nothing to do if the helper isn't running)."""
    return _ask("HIDE\t#\t", False, wait)


def events(wait=25.0):
    """What happened on the grip since last asked (clicks and drags), waiting up to wait s for something."""
    with _COND:
        _COND.wait_for(lambda: _EVENTS, timeout=wait)
        out = _EVENTS[:]
        _EVENTS.clear()
    return out


def show(path, start=True):
    """Put a library file in the drag window. start: open the window if it isn't (else only a window already open
    follows: the page calls this as the selection moves, and stops once you have closed it)."""
    global _PAD
    f = _file(path)
    if f is None:
        return {"error": "not a library file"}
    if not start and not _PAD:
        return {"alive": False}
    try:
        alive = _send(str(f), start, str(f))
        _PAD = _PAD or (alive and start)
        return {"alive": alive}
    except RuntimeError as e:
        return {"error": str(e)}


_ASK = threading.Lock()


def save_panel(folder, name):
    """The Mac's save dialog, opened by the helper (already running or quick to start: osascript took seconds to show
    one). -> the chosen path, "" if cancelled. RuntimeError if the helper can't be built or went away."""
    with _ASK:
        while not _SAVED.empty():
            _SAVED.get_nowait()
        if not _send(f"SAVE\t{folder}\t{name}", True, "-"):
            raise RuntimeError("the helper isn't running")
        while True:
            try:
                return _SAVED.get(timeout=1)
            except queue.Empty:
                proc = _PROC
                if proc is None or proc.poll() is not None:
                    raise RuntimeError("the helper went away")


def warm():
    """Build the helper ahead of the first drag (the server calls this as it starts; a drag can't wait half a minute)."""
    def go():
        try:
            build()
        except Exception as e:
            print("drag window: not built:", str(e)[:160], flush=True)
    threading.Thread(target=go, daemon=True).start()
