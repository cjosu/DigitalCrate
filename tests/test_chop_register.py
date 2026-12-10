"""One register a chop (Colin: "with any track you just need to pick a register"): a chop's contour with stretches the
tracker heard an octave off is folded whole into one register, on the page (SLICETUNE.chopReg) and the server alike."""
import json
import subprocess
from pathlib import Path

import numpy as np

from digitalcrate.mix.slicetune import chop_register

JS = Path(__file__).resolve().parents[1] / "digitalcrate" / "static" / "slicetune.js"


def _contour():
    m = np.full(60, 57.0) + np.linspace(0, 2, 60)   # (a syllable around A3, a slight rise)
    m[10:24] += 12   # (a long stretch heard an octave up: longer than the frame fold's window)
    m[40:46] -= 12   # (and one an octave down)
    m[30:33] = np.nan
    return m


def test_a_chop_keeps_one_register_on_the_server():
    out = chop_register(_contour())
    v = out[np.isfinite(out)]
    assert v.max() - v.min() < 6
    assert np.all(np.abs(np.diff(v)) < 2)


def test_the_page_folds_the_same():
    m = _contour()
    src = JS.read_text() + "\nconsole.log(JSON.stringify(Array.from(self.SLICETUNE.chopReg(Float64Array.from(%s))).map(x=>Number.isNaN(x)?null:x)))" % json.dumps([None if np.isnan(x) else x for x in m]).replace("null", "NaN")
    out = subprocess.run(["node", "-e", "var self=globalThis;" + src], capture_output=True, text=True, check=True).stdout
    page = np.array([np.nan if x is None else x for x in json.loads(out)])
    server = chop_register(m)
    assert np.allclose(np.nan_to_num(page, nan=-1), np.nan_to_num(server, nan=-1))
