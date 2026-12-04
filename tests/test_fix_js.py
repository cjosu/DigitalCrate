"""The page scripts parse, and studio.js's fetch-and-decode cache forgets a failed load (run under JavaScriptCore's
jsc, which ships with macOS; skipped where it isn't there)."""
import re
import subprocess
from pathlib import Path

import pytest

JSC = Path("/System/Library/Frameworks/JavaScriptCore.framework/Versions/Current/Helpers/jsc")
STATIC = Path(__file__).resolve().parent.parent / "digitalcrate" / "static"
pytestmark = pytest.mark.skipif(not JSC.exists(), reason="needs JavaScriptCore's jsc")


def _jsc(tmp_path, src):
    f = tmp_path / "t.js"
    f.write_text(src)
    r = subprocess.run([str(JSC), str(f)], capture_output=True, text=True, timeout=60)
    return r.returncode, r.stdout + r.stderr


def _parses(tmp_path, code):
    p = tmp_path / "code.js"
    p.write_text(code)
    return _jsc(tmp_path, f"new Function(readFile({str(p)!r}));print('ok')")


def test_studio_js_parses(tmp_path):
    rc, out = _parses(tmp_path, (STATIC / "studio.js").read_text())
    assert rc == 0 and "ok" in out, out


@pytest.mark.parametrize("page", ["activity.html", "drumlabel.html", "pairtest.html", "setup.html", "shootout.html",
                                  "taste.html"])
def test_page_scripts_parse(tmp_path, page):
    scripts = re.findall(r"<script>(.*?)</script>", (STATIC / page).read_text(), re.S)
    assert scripts
    for s in scripts:
        rc, out = _parses(tmp_path, s)
        assert rc == 0 and "ok" in out, (page, out)


def test_decoded_once_forgets_a_failed_load(tmp_path):
    js = (STATIC / "studio.js").read_text()
    lru = re.search(r"function lruMap\(max\)\{.*?\n\}\n", js, re.S).group(0)
    once = re.search(r"function decodedOnce\(.*?return cache\.get\(key\)\}", js, re.S).group(0)
    src = lru + once + r"""
let calls=0;
var fetch=u=>{calls++;return Promise.resolve(calls===1?{ok:false,status:500}:{ok:true,arrayBuffer:()=>Promise.resolve('bytes')})};
var AC={decodeAudioData:b=>Promise.resolve('decoded:'+b)};
const C=lruMap(4);
decodedOnce(C,'a','u').then(()=>print('first resolved?!'),e=>{
  print('first failed '+e.message+' cached='+C.has('a'));
  return decodedOnce(C,'a','u',b=>b+'+baked').then(v=>{print('second '+v+' calls='+calls);
    return decodedOnce(C,'a','u').then(v2=>print('third '+v2+' calls='+calls))})});
"""
    rc, out = _jsc(tmp_path, src)
    assert rc == 0, out
    assert "first failed HTTP 500 cached=false" in out
    assert "second decoded:bytes+baked calls=2" in out
    assert "third decoded:bytes+baked calls=2" in out      # a good load is kept
