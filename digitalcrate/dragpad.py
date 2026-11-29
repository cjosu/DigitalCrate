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


def show(path, start=True):
    """Put a library file in the drag window. start: open the window if it isn't (else only a window already open
    follows: the page calls this as the selection moves, and stops once you have closed it)."""
    global _PROC
    f = (C.LIB_ROOT / path).resolve()
    if C.LIB_ROOT.resolve() not in f.parents or not f.exists():
        return {"error": "not a library file"}
    with _LOCK:
        if _PROC is not None and _PROC.poll() is None:
            try:
                _PROC.stdin.write(str(f) + "\n")
                _PROC.stdin.flush()
                return {"alive": True}
            except OSError:
                pass
        _PROC = None
        if not start:
            return {"alive": False}
        try:
            exe = build()
        except RuntimeError as e:
            return {"error": str(e)}
        _PROC = subprocess.Popen([str(exe), str(f)], stdin=subprocess.PIPE, text=True)
        return {"alive": True}
