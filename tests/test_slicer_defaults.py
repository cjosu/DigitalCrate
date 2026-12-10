"""Save as default for <stem> slicers: a Step Slicer track's settings kept on the server as the start of every new slicer
of that stem (the fixture's songs have drums and bass stems, so bass stands in for vocals; the code is stem-blind)."""
import json
import time
import urllib.request

import pytest
from conftest import set_dens, dens_val, set_run, run_val, add_track, set_sknum, sknum_val
from test_drum_skipper import page, skipper_site  # noqa: F401  (the fixtures)

pytestmark = pytest.mark.ui

IDS = "Object.keys(CRATE.MX.slots).filter(k=>CRATE.MX.roles[k]==='skip')"


def dealt(page, count, known=()):
    page.wait_for_function(f"(()=>{{const ids={IDS}.filter(k=>!{json.dumps(list(known))}.includes(k));const p=ids.length&&CRATE.MX.slots[ids[0]];"
                           f"return p&&p.loops&&p.loops.length==={count}&&p.loops.every(l=>l._buf)&&!p._loading}})()", timeout=90000)
    ids = [k for k in page.evaluate(IDS) if k not in known]
    if page.evaluate("CRATE.MX.on"):
        page.click("#mxplay")
    page.wait_for_function("!CRATE.MX.on")
    return ids[0]


def new_slicer(page, count=4, known=()):
    add_track(page, "skip")
    return dealt(page, count, known)


def to_stem(page, sid, stem, count):
    page.select_option(f'[data-skfrom="{sid}"]', stem)
    page.wait_for_function(f"(()=>{{const p=CRATE.MX.slots['{sid}'];return p&&p.from==='{stem}'&&p.loops.length==={count}"
                           "&&p.loops.every(l=>l._buf)&&!p._loading})()", timeout=90000)


def set_bass_slicer(page, sid):
    to_stem(page, sid, "bass", 4)
    time.sleep(1)                                           # (the deal's own save and redraw first)
    set_sknum(page, "skres", sid, 8)
    page.wait_for_function(f"CRATE.MX.slots['{sid}'].res===8")
    set_dens(page, sid, "0.6")
    page.wait_for_function(f"CRATE.MX.slots['{sid}'].density===0.6")
    set_sknum(page, "skcount", sid, 3)
    page.wait_for_function(f"(()=>{{const p=CRATE.MX.slots['{sid}'];return p.loops.length===3&&p.loops.every(l=>l._buf)&&!p._loading}})()", timeout=90000)
    page.evaluate(f"(()=>{{CRATE.MX.slots['{sid}'].rev=0.3;CRATE.mxSave()}})()")


def save_default(page, sid):
    page.click(f'[data-trmore="{sid}"]')
    item = page.locator(f'[data-mxsldefault="{sid}"]')
    assert item.inner_text() == "Save as default for bass slicers"
    item.click()
    page.wait_for_selector("text=New bass slicers will start like this")


def server_defaults(page):
    return json.loads(urllib.request.urlopen(page.url.split("#")[0] + "api/stems/skip_defaults", data=b"{}", timeout=10).read())["defaults"]


def settings(page, sid):
    return page.evaluate(f"(()=>{{const p=CRATE.MX.slots['{sid}'];return {{n:p.loops.length,len:p.n||1,res:p.res,dens:p.density,rev:p.rev||0,from:p.from||'drums',bufs:p.loops.every(l=>l._buf)}}}})()")


def test_a_saved_default_starts_every_new_slicer_of_that_stem(page):
    first = new_slicer(page)
    set_bass_slicer(page, first)
    save_default(page, first)
    d = server_defaults(page)["bass"]
    assert (d["count"], d["res"], d["density"], d["fx"]["rev"]) == (3, 8, 0.6, 0.3) and "loops" not in d and "seq" not in d
    second = new_slicer(page, 4, [first])
    assert settings(page, second)["n"] == 4 and settings(page, second)["res"] == 16      # (a drums slicer is unaffected)
    to_stem(page, second, "bass", 3)
    s = settings(page, second)
    assert (s["n"], s["res"], s["dens"], s["rev"], s["bufs"]) == (3, 8, 0.6, 0.3, True)
    assert page.evaluate(f"CRATE.MX.slots['{second}'].seq.length") == 8 and page.evaluate(f"CRATE.MX.slots['{second}'].loops[0].track") is not None


def test_a_slicer_you_changed_keeps_its_settings_when_its_stem_changes(page):
    first = new_slicer(page)
    set_bass_slicer(page, first)
    save_default(page, first)
    other = new_slicer(page, 4, [first])
    set_sknum(page, "skres", other, 32)
    page.wait_for_function(f"CRATE.MX.slots['{other}'].res===32")
    to_stem(page, other, "bass", 4)
    assert settings(page, other)["res"] == 32 and settings(page, other)["n"] == 4


def test_the_default_survives_a_reload_and_a_new_mix_and_saving_again_replaces_it(page):
    first = new_slicer(page)
    set_bass_slicer(page, first)
    save_default(page, first)
    page.evaluate("localStorage.clear()")                   # (a new mix: nothing of this one is left in the browser)
    page.reload()
    page.click("#tabM")
    page.wait_for_selector("#mxadd")
    fresh = new_slicer(page)
    to_stem(page, fresh, "bass", 3)
    s = settings(page, fresh)
    assert (s["n"], s["res"], s["dens"], s["rev"]) == (3, 8, 0.6, 0.3)
    set_sknum(page, "skcount", fresh, 2)    # (set it another way and save again: the new one replaces the old)
    page.wait_for_function(f"CRATE.MX.slots['{fresh}'].loops.length===2")
    set_dens(page, fresh, "0.4")
    page.wait_for_function(f"CRATE.MX.slots['{fresh}'].density===0.4")
    time.sleep(0.2)
    save_default(page, fresh)
    d = server_defaults(page)["bass"]
    assert (d["count"], d["density"]) == (2, 0.4)
    third = new_slicer(page, 4, [fresh])
    to_stem(page, third, "bass", 2)
    s = settings(page, third)
    assert (s["n"], s["dens"], s["res"]) == (2, 0.4, 8)
