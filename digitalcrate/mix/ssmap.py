"""One Signalsmith Stretch following a time map (mix/signalsmith/ssmap.cpp): the engine of the groove warp.

The Python binding of Signalsmith Stretch (python_stretch) seeks, processes, flushes and resets on every call, so a
loop fed to it in pieces restarts at each piece; the library itself keeps its state across process() calls, with the
stretch ratio given as input and output sample counts a call. The shim drives one stretcher through the whole map,
built on demand with clang++ (macOS, the only platform this app runs on) into the library's build folder, keyed by the
sources' hash, and loaded with ctypes. No compiler, a failed build or one over BUILD_TIMEOUT: None, and the part
plays unwarped; the build is tried once a run (about a second), one thread at a time.

    ss_map(y, P, T, N)   y (channels, frames) float32 -> (channels, N): input positions P mapped to output positions
                         T (same length, both increasing from 0, T[-1] = N); None when the shim cannot be built
"""
import ctypes
import hashlib
import os
import shutil
import subprocess
import threading
from pathlib import Path

import numpy as np

from .. import config as C

HERE = Path(__file__).resolve().parent / "signalsmith"
BUILD_TIMEOUT = 120
_lib = None
_tried = False
_lock = threading.Lock()


def _compiler():
    """The system's clang++ (Xcode's command line tools), else a clang++ on PATH; None without one. /usr/bin/clang++ is
    a stub until the tools are installed (xcode-select -p fails), so it is not tried then."""
    if Path("/usr/bin/clang++").exists():
        try:
            if subprocess.run(["/usr/bin/xcode-select", "-p"], capture_output=True, timeout=10).returncode == 0:
                return "/usr/bin/clang++"
        except (OSError, subprocess.SubprocessError):
            pass
    cxx = shutil.which("clang++")
    return cxx if cxx and cxx != "/usr/bin/clang++" else None


def _build():
    srcs = [HERE / "ssmap.cpp", HERE / "signalsmith-stretch.h", *sorted((HERE / "dsp").glob("*.h"))]
    h = hashlib.sha1(b"".join(p.read_bytes() for p in srcs)).hexdigest()[:12]
    out = C.DATA_DIR / "build" / f"ssmap-{h}.dylib"
    if out.exists():
        return out
    cxx = _compiler()
    if not cxx:
        print("ssmap: no clang++ (xcode-select --install): parts play unwarped", flush=True)
        return None
    tmp = out.with_name(f"{out.stem}.{os.getpid()}.tmp.dylib")
    cmd = [cxx, "-O2", "-std=c++17", "-shared", "-fPIC", "-I", str(HERE), str(HERE / "ssmap.cpp"), "-o", str(tmp)]
    try:
        out.parent.mkdir(parents=True, exist_ok=True)
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=BUILD_TIMEOUT)
        if r.returncode != 0:
            print(f"ssmap: build failed, parts play unwarped:\n{r.stderr[-2000:]}", flush=True)
            return None
        os.replace(tmp, out)
    except (OSError, subprocess.SubprocessError) as e:
        print(f"ssmap: build failed, parts play unwarped: {e}", flush=True)
        return None
    finally:
        tmp.unlink(missing_ok=True)
    return out


def _load():
    global _lib, _tried
    if _tried:
        return _lib
    with _lock:   # (one build; the others wait for it, then read _lib)
        if _tried:
            return _lib
        try:
            path = _build()
            if path is not None:
                lib = ctypes.CDLL(str(path))
                lib.ss_map.restype = ctypes.c_long
                lib.ss_map.argtypes = [ctypes.POINTER(ctypes.c_float), ctypes.c_int, ctypes.c_long,
                                       ctypes.POINTER(ctypes.c_long), ctypes.POINTER(ctypes.c_long), ctypes.c_int,
                                       ctypes.POINTER(ctypes.c_float), ctypes.c_long, ctypes.c_double, ctypes.c_int]
                _lib = lib
        except (OSError, AttributeError) as e:
            print(f"ssmap: cannot load the build, parts play unwarped: {e}", flush=True)
        _tried = True
        return _lib


def ss_map(y, P, T, N, cheaper=False):
    lib = _load()
    if lib is None:
        return None
    y = np.ascontiguousarray(y, dtype=np.float32)
    ch, M = y.shape
    pin = np.rint(np.asarray(P, float)).astype(np.int64)
    pout = np.rint(np.asarray(T, float)).astype(np.int64)
    pin[0] = pout[0] = 0
    pin = np.minimum(np.maximum.accumulate(pin), M)
    pout = np.maximum.accumulate(pout)
    n = len(pin)
    total = int(pout[-1])
    out = np.zeros((ch, total + 8192), np.float32)   # (room for the warm-up and the flushed tail)
    lat = lib.ss_map(y.ctypes.data_as(ctypes.POINTER(ctypes.c_float)), ch, M,
                     pin.ctypes.data_as(ctypes.POINTER(ctypes.c_long)), pout.ctypes.data_as(ctypes.POINTER(ctypes.c_long)), n,
                     out.ctypes.data_as(ctypes.POINTER(ctypes.c_float)), out.shape[1], float(C.SR), int(cheaper))
    z = out[:, lat:lat + total]
    return z[:, :N] if z.shape[1] >= N else np.pad(z, ((0, 0), (0, N - z.shape[1])))
