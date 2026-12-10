"""The step pattern generator (static/stepgen.js: a Step Slicer's randomize, and any line of voices), run under
JavaScriptCore's jsc (as test_slicer_tune does; skipped where it isn't there)."""
import json
import subprocess
from pathlib import Path

import pytest

JSC = Path("/System/Library/Frameworks/JavaScriptCore.framework/Versions/Current/Helpers/jsc")
STATIC = Path(__file__).resolve().parent.parent / "digitalcrate" / "static"
pytestmark = pytest.mark.skipif(not JSC.exists(), reason="needs JavaScriptCore's jsc")


def js(tmp_path, body):
    f = tmp_path / "t.js"
    f.write_text(f"load({str(STATIC / 'stepgen.js')!r});const G=STEPGEN;\n" + body)
    r = subprocess.run([str(JSC), str(f)], capture_output=True, text=True, timeout=120)
    assert r.returncode == 0, r.stdout + r.stderr
    return json.loads(r.stdout)


def streaks(seq):
    out, k = [], 0
    for i, j in enumerate(seq):
        if j < 0:
            k = 0
            continue
        k = k + 1 if i and seq[i - 1] == j else 1
        if i == len(seq) - 1 or seq[i + 1] != j:
            out.append(k)
    return out


def test_the_same_seed_gives_the_same_pattern_and_another_seed_another(tmp_path):
    r = js(tmp_path, """const o=s=>G.generate({voices:4,steps:32,res:16,density:0.75,run:[1,3],seed:s});
print(JSON.stringify([o(7),o(7),o(8)].map(x=>x.seq)));""")
    assert r[0] == r[1] and r[0] != r[2]


def test_density_nests_down_and_back_up(tmp_path):
    r = js(tmp_path, """const ok=(v,s)=>!(v===1&&s%5===0),o={voices:3,steps:32,res:16,run:[1,3],seed:42,ok},pat=G.pattern(o);
let seq=G.nest(new Array(32).fill(-1),pat,1,ok,3);const out={};
for(const d of [1,0.75,0.5,0.25,0.5,0.75,1]){seq=G.nest(seq,pat,d,ok,3);(out[d]=out[d]||[]).push(seq.slice())}
print(JSON.stringify(out));""")
    for d, seqs in r.items():
        assert all(s == seqs[0] for s in seqs), d                                       # the same steps back
        lit = sum(j >= 0 for j in seqs[0])
        assert lit == round(float(d) * 32), (d, lit)                                    # exactly the density
    on = lambda d: {k for k, j in enumerate(r[d][0]) if j >= 0}
    assert on("0.25") <= on("0.5") <= on("0.75") <= on("1")                             # nested
    assert all(not (j == 1 and k % 5 == 0) for k, j in enumerate(r["1"][0]))            # never where a voice does not sound


def test_a_motif_repeats_as_a_phrase(tmp_path):
    r = js(tmp_path, """print(JSON.stringify(Array.from({length:30},(_,k)=>G.generate({voices:4,steps:64,res:16,density:1,run:[1,3],seed:k+1}).seq)));""")
    for s in r:
        b = [s[i * 16:(i + 1) * 16] for i in range(4)]
        assert b[0] == b[2]                                                             # A A' A B
        assert sum(x != y for x, y in zip(b[0], b[1])) <= 6                             # A': two runs at most
        assert b[3] != b[0]                                                             # B, ending in a fill


def test_two_voices_and_runs_of_one_mostly_change_but_not_always(tmp_path):
    r = js(tmp_path, """print(JSON.stringify(Array.from({length:600},(_,k)=>G.generate({voices:2,steps:16,res:16,density:1,run:[1,1],seed:k+1}).seq)));""")
    same = sum(s[i] == s[i - 1] for s in r for i in range(1, 16)) / (15 * len(r))
    st = [k for s in r for k in streaks(s)]
    assert 0.15 <= same <= 0.45, same                                                   # neither an alternation nor a coin toss
    assert sum(k >= 6 for k in st) / len(st) < 0.02                                     # no clusters of six


def test_runs_start_on_onsets(tmp_path):
    r = js(tmp_path, """const on=[0,1,2].map(v=>Array.from({length:16},(_,s)=>(s+v*5)%8===0));
print(JSON.stringify({on,seqs:Array.from({length:200},(_,k)=>G.generate({voices:3,steps:16,res:16,density:1,run:[1,3],seed:k+1,onsets:on}).seq)}));""")
    on, starts, hit, steps, onsteps = r["on"], 0, 0, 0, 0
    for s in r["seqs"]:
        for k, j in enumerate(s):
            steps += 1
            onsteps += on[j][k]
            if k == 0 or s[k - 1] != j:
                starts += 1
                hit += on[j][k]
    assert hit / starts >= 0.5 and hit / starts >= 2 * onsteps / steps, (hit / starts, onsteps / steps)   # most runs start on an onset, far more than steps sit on one
