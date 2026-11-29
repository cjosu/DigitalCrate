"""The drag window: a small native window holding the selected sample as a real file, to drag into Live.

A web page can only offer a dragged file as a download promise (Finder takes it, Live doesn't). dragpad.swift is a
window that is a real drag source. It is compiled once with the Swift compiler of Xcode's command-line tools (kept
under _data/bin, rebuilt when the source changes) and fed the selected sample's path on stdin.

    show(path, start=True) -> {"alive": bool} or {"error": ...}     build() -> the binary's path
"""
import hashlib
import shutil
import subprocess
import threading
from pathlib import Path

from . import config as C

SRC = Path(__file__).with_name("dragpad.swift")
_LOCK = threading.Lock()
_PROC = None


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
        raise RuntimeError("the drag window needs the Swift compiler: run xcode-select --install")
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_suffix(".tmp")
    r = subprocess.run([cc, "-o", str(tmp), str(SRC)], capture_output=True, text=True)
    if r.returncode:
        raise RuntimeError("couldn't build the drag window: " + r.stderr.strip()[-300:])
    tmp.replace(out)
    for old in out.parent.glob("dragpad-*"):
        if old != out:
            old.unlink(missing_ok=True)
    return out


def _send(line, start, arg):
    """Write a line to the helper, starting it (with arg) when it isn't running and start is set. -> alive"""
    global _PROC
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
        _PROC = subprocess.Popen([str(build()), arg], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        if arg == "-":
            _PROC.stdin.write(line + "\n")
            _PROC.stdin.flush()
        return True


def _file(path):
    f = (C.LIB_ROOT / path).resolve()
    return f if C.LIB_ROOT.resolve() in f.parents and f.exists() else None


def show(path, start=True):
    """Put a library file in the drag window. start: open the window if it isn't (else only a window already open
    follows: the page calls this as the selection moves, and stops once you have closed it)."""
    f = _file(path)
    if f is None:
        return {"error": "not a library file"}
    try:
        return {"alive": _send(str(f), start, str(f))}
    except RuntimeError as e:
        return {"error": str(e)}


def drag(path):
    """Start a real file drag of a library file at the pointer, now (the page calls this as a row is pulled, the mouse
    button still down): what Live takes. The helper is started without its window if it isn't running."""
    f = _file(path)
    if f is None:
        return {"error": "not a library file"}
    try:
        return {"alive": _send("DRAG\t" + str(f), True, "-")}
    except RuntimeError as e:
        return {"error": str(e)}


_ASK = threading.Lock()


def save_panel(folder, name):
    """The Mac's save dialog, opened by the helper (already running or quick to start: osascript took seconds to show
    one). -> the chosen path, "" if cancelled. RuntimeError if the helper can't be built or went away."""
    with _ASK:
        if not _send(f"SAVE\t{folder}\t{name}", True, "-"):
            raise RuntimeError("the helper isn't running")
        proc = _PROC
        while proc is not None:
            line = proc.stdout.readline()
            if not line:
                raise RuntimeError("the helper went away")
            if line.startswith("SAVED\t"):
                return line[6:].rstrip("\n")
    raise RuntimeError("the helper isn't running")


def warm():
    """Build the helper ahead of the first drag (the server calls this as it starts; a drag can't wait half a minute)."""
    def go():
        try:
            build()
        except Exception as e:
            print("drag window: not built:", str(e)[:160], flush=True)
    threading.Thread(target=go, daemon=True).start()
