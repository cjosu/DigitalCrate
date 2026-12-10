"""Transients on a Step Slicer, in a real browser: a drag number in its header, and the Envelope shapes each layer's loop,
as it is dragged."""
import pytest

from test_drum_skipper import add_skipper, page, skipper_site  # noqa: F401  (the slicer's browser fixtures, shared)

pytestmark = pytest.mark.ui


def test_a_step_slicer_has_transients(page):
    sid = add_skipper(page)
    page.wait_for_selector(f'[data-mxrow="{sid}"] .trh [data-v="{sid}:tenv"]')                  # (in the header, beside density)
    assert page.locator(f'[data-mxrow="{sid}"] [data-dev="tenv"]').count() == 0
    assert page.text_content(f'[data-v="{sid}:tenv"] output') == "off"
    assert page.evaluate(f"CRATE.MX.slots['{sid}'].loops.every(l=>l._buf===l._raw)")       # (off: the loops as rendered)
    page.evaluate(f"CRATE.TR.set('{sid}','tenv',0)")
    page.wait_for_function(f"CRATE.MX.slots['{sid}'].loops.every(l=>l._buf&&l._buf!==l._raw)")
    quiet = page.evaluate(f"""(()=>{{const l=CRATE.MX.slots['{sid}'].loops[0],a=l._raw.getChannelData(0),b=l._buf.getChannelData(0);
        let ea=0,eb=0;for(let i=0;i<a.length;i++){{ea+=a[i]*a[i];eb+=b[i]*b[i]}}return eb/ea}})()""")
    assert quiet < 0.9
    assert page.evaluate(f"CRATE.MX.slots['{sid}'].tenv") == 0
    page.evaluate(f"CRATE.TR.set('{sid}','tenv',100)")
    page.wait_for_function(f"CRATE.MX.slots['{sid}'].loops.every(l=>l._buf===l._raw)")
    assert page.evaluate(f"CRATE.MX.slots['{sid}'].tenv") is None



def test_transients_are_heard_as_they_are_dragged(page):
    """Dragged down, before the pointer is let go, the layers' loops are already shaped."""
    sid = add_skipper(page)
    el = page.locator(f'[data-mxrow="{sid}"] .trh [data-v="{sid}:tenv"]')
    b = el.bounding_box()
    x, y = b["x"] + b["width"] / 2, b["y"] + b["height"] / 2
    page.mouse.move(x, y)
    page.mouse.down()
    page.mouse.move(x, y + 120, steps=10)
    page.wait_for_function(f"CRATE.MX.slots['{sid}'].loops.every(l=>l._buf&&l._buf!==l._raw)", timeout=5000)   # (before it is let go)
    page.mouse.up()
    assert page.evaluate(f"CRATE.MX.slots['{sid}'].tenv") < 100
