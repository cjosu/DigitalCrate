"""One silent-chop rule: the page's skEmpty (static/studio.js, run under JavaScriptCore's jsc on a stand-in for its
AudioBuffer) and loops.skip_empty (the strip's, the exports' and slicer_live.empty_map's) find the same empty chops on
the same signal: a synthetic vocal with phrases, reverb tails and bleed, and a drum loop with hits, decays and bleed."""
import json
import re
import subprocess
from pathlib import Path

import numpy as np
import pytest

from digitalcrate import config as C
from digitalcrate.mix.loops import skip_empty
from digitalcrate.mix.slicer_live import empty_map

JSC = Path("/System/Library/Frameworks/JavaScriptCore.framework/Versions/Current/Helpers/jsc")
STUDIO = Path(__file__).resolve().parent.parent / "digitalcrate" / "static" / "studio.js"
pytestmark = pytest.mark.skipif(not JSC.exists(), reason="needs JavaScriptCore's jsc")
CYC = 16


def _page_fn():
    s = STUDIO.read_text()
    a = s.index("const SK_EMPTY_ANY=")
    b = s.index("function skEmpty")
    e = s.index("l._eb=b;l._ek=key;l._em=out;return out}", b) + len("l._eb=b;l._ek=key;l._em=out;return out}")
    return s[a:e]


def _vocal(rng, sr, n):
    t = np.arange(n) / sr
    y = rng.normal(0, 10 ** (-52 / 20), (2, n))                        # bleed under everything
    cl = n // CYC
    for c in (0, 1, 2, 5, 6, 9):                                       # sung chops, each at its own level
        a, b = c * cl, (c + 1) * cl
        amp = 10 ** (rng.uniform(-18, -10) / 20)
        env = np.minimum(1, np.arange(b - a) / 400) * np.minimum(1, (b - a - np.arange(b - a)) / 400)
        y[:, a:b] += amp * np.sin(2 * np.pi * rng.uniform(180, 420) * t[a:b]) * env
    for c in (3, 7, 10):                                               # reverb tails: the last sung chop's, fading
        a, b = c * cl, (c + 1) * cl
        y[:, a:b] += 10 ** (-26 / 20) * np.exp(-np.arange(b - a) / (0.25 * cl)) * rng.normal(0, 1, (2, b - a))
    for c in (12,):                                                    # a short breath, quiet
        a = c * cl
        y[:, a:a + 600] += 10 ** (-40 / 20) * rng.normal(0, 1, (2, 600))
    return y.astype(np.float32)


def _drums(rng, sr, n):
    y = rng.normal(0, 10 ** (-58 / 20), (2, n))
    cl = n // CYC
    for c in (0, 4, 8, 10, 12, 14):
        a = c * cl + int(rng.integers(0, 300))
        k = np.arange(min(cl, 5000))
        y[:, a:a + len(k)] += 10 ** (-6 / 20) * np.exp(-k / 700) * rng.normal(0, 1, (2, len(k)))
    for c in (5, 13):                                                  # a hit's decay only, and one that sits on the line
        a = c * cl
        y[:, a:a + 1500] += 10 ** (-48 / 20) * rng.normal(0, 1, (2, 1500))
    y[:, 3 * cl - 150:3 * cl] += 10 ** (-8 / 20) * rng.normal(0, 1, (2, 150))   # the next chop's hit, early (last 4 ms)
    return y.astype(np.float32)


def _page(tmp_path, y, frm):
    d = tmp_path / f"{frm}.json"
    d.write_text(json.dumps({"sr": C.SR, "ch": [c.tolist() for c in y]}))
    js = tmp_path / f"{frm}.js"
    js.write_text(f"""{_page_fn()}
const skFrom=f=>f;
const D=JSON.parse(read({str(d)!r}));
const chs=D.ch.map(c=>Float32Array.from(c));
const l={{_buf:{{length:chs[0].length,numberOfChannels:chs.length,sampleRate:D.sr,getChannelData:i=>chs[i]}},_bn:1,_bk:'k'}};
print(JSON.stringify(skEmpty({{n:1,res:{CYC},from:'{frm}'}},l)));
""")
    r = subprocess.run([str(JSC), str(js)], capture_output=True, text=True, timeout=300)
    assert r.returncode == 0, r.stdout + r.stderr
    return json.loads(r.stdout.strip().splitlines()[-1])


@pytest.mark.parametrize("frm,make", [("vocals", _vocal), ("drums", _drums)])
def test_the_strip_and_the_live_export_find_what_the_page_finds(tmp_path, frm, make):
    y = make(np.random.default_rng(7), C.SR, int(4.0 * C.SR))
    page = _page(tmp_path, y, frm)
    assert skip_empty(y, frm, CYC) == page
    assert empty_map(y, CYC, frm) == page
    assert any(page) and not all(page)                                  # the signal has both kinds of chop
