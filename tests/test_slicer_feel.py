"""The feel on a Step Slicer (static/stepgen.js feel, static/slicetune.js feelRuns and their twin in
mix/slicetune.py skip_feel_runs): each run of one layer sounds for its whole note at its first step's accent, alike in
the mixer (skipTick), the server's render (the strip, the bounce) and the playable Live export.
A slicer saved without it sounds and hashes as before. The browser test runs on test_drum_skipper's throwaway songs."""
import json
import subprocess
import time
from pathlib import Path

import numpy as np
import pytest

from digitalcrate.mix import slicetune as T
from conftest import add_track

JSC = Path("/System/Library/Frameworks/JavaScriptCore.framework/Versions/Current/Helpers/jsc")
STATIC = Path(__file__).resolve().parent.parent / "digitalcrate" / "static"
needs_jsc = pytest.mark.skipif(not JSC.exists(), reason="needs JavaScriptCore's jsc")


def _js(tmp_path, body):
    f = tmp_path / "t.js"
    f.write_text(f"load({str(STATIC / 'stepgen.js')!r});load({str(STATIC / 'slicetune.js')!r});\n" + body)
    r = subprocess.run([str(JSC), str(f)], capture_output=True, text=True, timeout=120)
    assert r.returncode == 0, r.stdout + r.stderr
    return json.loads(r.stdout)


@needs_jsc
def test_the_page_and_the_server_read_the_feel_alike(tmp_path):
    """On Generate's line and feel for a seed (STEPGEN.generate, STEPGEN.feel), the page's runs (feelRuns) are the
    server's (skip_feel_runs): the same hits and velocities, for any Accent; none without accents."""
    got = _js(tmp_path, """const out=[];for(const seed of [1,7,99,12345,2024]){for(const [cyc,V] of [[16,4],[32,3],[16,2]]){
      const g=STEPGEN.generate({voices:V,steps:cyc,res:16,density:0.875,run:[1,3],seed}),f=STEPGEN.feel({steps:cyc,seed});
      for(const amt of [50,100,0]){const F={acc:f.acc,accAmt:amt};out.push({seq:g.seq,F,runs:SLICETUNE.feelRuns(g.seq,F)})}}}
      out.push({seq:[0,0,1,1],F:{accAmt:20},runs:SLICETUNE.feelRuns([0,0,1,1],{accAmt:20})});print(JSON.stringify(out))""")
    for c in got:
        py = T.skip_feel_runs(c["seq"], c["F"])
        assert len(py) == len(c["runs"]) and all(a[:3] == b[:3] and abs(a[3] - b[3]) < 1e-9 for a, b in zip(py, c["runs"]))
    assert got[-1]["runs"] == [] and {round(r[3], 3) for c in got for r in c["runs"]} >= {1.135, 0.7}


def _env(tmp_path, monkeypatch, stems_scratch):
    from test_units import _skip_env
    return _skip_env(tmp_path, monkeypatch, stems_scratch)


def _rms(y, a, b):
    return float(np.sqrt(np.mean(y[:, a:b] ** 2)))


def test_the_server_plays_the_feel_and_a_slicer_without_it_as_before(tmp_path, monkeypatch, stems_scratch):
    """Four runs of four steps, each sounding its whole note: an accent (louder) and none (quieter), against the same
    slicer without the feel, which renders and hashes as before; a gate saved before is not read."""
    import soundfile as sf
    stems, part, wavs, made, bpm = _env(tmp_path, monkeypatch, stems_scratch)
    N = wavs[1].shape[1]
    st = N // 16
    p = dict(part, seq=[0] * 4 + [1] * 4 + [0] * 4 + [1] * 4)
    plain, felt = tmp_path / "a.wav", tmp_path / "b.wav"
    stems.skip_loop(p, bpm, plain)
    f0 = stems.skip_render(p, bpm)
    assert stems.skip_render(dict(p, accAmt=90, glen=[0] * 16, gateAmt=60), bpm) == f0     # (no accents: no feel, as before)
    stems.skip_loop(dict(p, glen=[0] * 16), bpm, felt)
    assert np.array_equal(sf.read(str(plain), dtype="float32")[0], sf.read(str(felt), dtype="float32")[0])
    acc = [0] * 8 + [1] * 4 + [0] * 4
    stems.skip_loop(dict(p, acc=acc), bpm, felt)
    a = sf.read(str(plain), dtype="float32")[0].T
    b = sf.read(str(felt), dtype="float32")[0].T
    assert abs(_rms(b, 300, 4 * st - 300) / _rms(a, 300, 4 * st - 300) - 0.7) < 0.01                  # (unaccented, the whole run)
    assert abs(_rms(b, 8 * st + 300, 12 * st - 300) / _rms(a, 8 * st + 300, 12 * st - 300) - 1.135) < 0.01   # (accented)
    assert stems.skip_render(dict(p, acc=acc), bpm) != f0


def test_the_live_notes_carry_the_feel(tmp_path):
    """The playable Live export: each note at its run's velocity, as long as before; a slicer without the feel keeps
    its notes."""
    from digitalcrate.mix import slicer_live as S
    p = dict(stem="skip", loops=[dict(track=1, bar0=0, n=1, k=1), dict(track=2, bar0=0, n=1, k=1)], n=1, res=16,
             seq=[0] * 4 + [1] * 4 + [-1] * 8)
    base = S.plan(p)["hits"]
    assert all("vel" not in h for h in base)
    hits = S.plan(dict(p, glen=[0] * 16, acc=[0] * 4 + [1] + [0] * 11))["hits"]
    assert [(h["step"], h["len"]) for h in hits] == [(h["step"], h["len"]) for h in base]
    assert {h["vel"] for h in hits if h["step"] < 4} == {70} and {h["vel"] for h in hits if 4 <= h["step"] < 8} == {114}


# ---------------------------------------------------------------- in the page, against a real server
from test_drum_skipper import skipper_site, page, SKIP_ID  # noqa: E402,F401  (the throwaway songs and the browser)


@pytest.mark.ui
def test_a_new_slicer_has_the_feel_its_header_numbers_and_plays_it_as_the_server_reads_it(page):
    """A new Step Slicer starts at 14 of 16 steps with Generate's accents for its seed; Accent is a drag number beside
    density and run (no Gate: a hit lasts its note); randomize draws new accents. Playing, the mixer's runs, gates and velocities are the
    server's (skip_feel_runs) on the same line. A slicer without the feel (an older one) schedules none."""
    add_track(page, "skip")
    page.wait_for_function(f"(()=>{{const id={SKIP_ID};const p=id&&CRATE.MX.slots[id];return p&&p.loops&&p.loops.length===4&&p.loops.every(l=>l._buf)&&!p._loading&&p.acc}})()", timeout=60000)
    sid = page.evaluate(SKIP_ID)
    P = f"CRATE.MX.slots['{sid}']"
    seed, dens, acc = page.evaluate(f"[{P}.rseed,{P}.density,{P}.acc]")
    assert dens == 0.875 and sum(1 for j in page.evaluate(f"{P}.seq") if j >= 0) == 14
    f = page.evaluate(f"STEPGEN.feel({{steps:16,seed:{seed}}})")
    assert f["acc"] == acc and page.evaluate(f"{P}.oct") is None and page.evaluate(f"{P}.glen") is None
    el = page.locator(f'[data-mxrow="{sid}"] .trh [data-v="{sid}:vcacc"]')
    assert el.count() == 1 and el.get_attribute("role") == "spinbutton" and page.locator(f'[data-v="{sid}:vcgate"]').count() == 0
    page.click(f'[data-skrand="{sid}"]')
    page.wait_for_function(f"{P}.rseed!=={seed}")
    seed2 = page.evaluate(f"{P}.rseed")
    assert page.evaluate(f"STEPGEN.feel({{steps:16,seed:{seed2}}}).acc") == page.evaluate(f"{P}.acc")
    # playing: the runs scheduled are the server's
    page.evaluate("CRATE.skTune.flog=[]")
    if not page.evaluate("CRATE.MX.on"):
        page.click("#mxplay")
    page.wait_for_function(f"CRATE.skTune.flog.filter(x=>x.id==='{sid}'&&x.k>=16&&x.k<32).length>=3", timeout=20000)
    time.sleep(2.2)
    seq, F = page.evaluate(f"[{P}.seq,CRATE.skVarOut({P})]")
    want = {r[0]: r for r in T.skip_feel_runs(seq, F)}
    got = page.evaluate(f"CRATE.skTune.flog.filter(x=>x.id==='{sid}'&&x.k>=16&&x.k<32)")
    assert got and all(x["s"] in want for x in got)
    for x in got:
        r = want[x["s"]]
        assert (x["L"], x["j"]) == (r[1], r[2]) and abs(x["vel"] - r[3]) < 1e-9
    assert {x["s"] for x in got} == set(want)                                         # (every run of the pass)
    # an older slicer (no feel): nothing scheduled for it, its density as saved
    page.evaluate(f"(()=>{{const p={P};delete p.acc;p.density=0.6;CRATE.mxSave()}})()")
    time.sleep(0.6)
    page.evaluate("CRATE.skTune.flog=[]")
    time.sleep(1.5)
    assert page.evaluate(f"CRATE.skTune.flog.filter(x=>x.id==='{sid}').length") == 0 and page.evaluate(f"{P}.density") == 0.6
    page.click("#mxplay")
