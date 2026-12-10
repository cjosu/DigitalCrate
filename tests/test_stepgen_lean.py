"""Generate leans slightly toward a played part: places the player hit often stay longer as the density drops, places
played hard take more of the accents, but every place still comes and goes (a lean, not a template)."""
import json
import subprocess
from pathlib import Path

import numpy as np

JS = Path(__file__).resolve().parents[1] / "digitalcrate" / "static" / "stepgen.js"


def run(body):
    src = "var self=globalThis;" + JS.read_text() + "\n" + body
    return json.loads(subprocess.run(["node", "-e", src], capture_output=True, text=True, check=True).stdout)


def test_the_kept_steps_lean_to_the_played_places_but_only_slightly():
    got = run("""const G=self.STEPGEN,hit=new Array(16).fill(0),N=3000;
for(let k=1;k<=N;k++){const r=G.generate({voices:3,steps:16,res:16,density:0.5,run:[1,1],seed:k});r.seq.forEach((v,s)=>{if(v>=0)hit[s]++})}
console.log(JSON.stringify({hit:hit.map(x=>x/N),place:G.PLACE}))""")
    hit, place = np.array(got["hit"]), np.array(got["place"])
    assert np.corrcoef(hit, place)[0, 1] > 0.6            # (it leans the right way)
    assert hit.min() > 0.3 and hit.max() < 0.7            # (only a lean: every place still plays about as often as not)


def test_the_accents_lean_to_the_places_played_hard():
    got = run("""const G=self.STEPGEN,acc=new Array(16).fill(0),N=3000;
for(let k=1;k<=N;k++)G.feel({steps:16,res:16,seed:k}).acc.forEach((a,s)=>{acc[s]+=a});
console.log(JSON.stringify({acc:acc.map(x=>x/N),push:G.PUSH}))""")
    acc, push = np.array(got["acc"]), np.array(got["push"])
    assert np.corrcoef(acc, push)[0, 1] > 0.6
    assert acc.min() > 0.15 and acc.max() < 0.55
