"""The ＋ under the tracks: a dialog of the kinds of track in two groups (parts of songs, then instruments), each with a
＋; a click adds one, the arrows move and Enter adds; Esc closes it."""
import pytest

from test_ui import _mixer, browser, page, site  # noqa: F401  (the browser fixtures, shared)

pytestmark = pytest.mark.ui


def test_add_slot_lists_the_kinds_in_two_groups_and_a_click_adds_one(site, page):
    _mixer(site, page)
    n = page.evaluate("CRATE.MX.order.length")
    assert page.locator("#mxaddrole").count() == 0                                   # (the old select is gone)
    page.click("#mxadd")
    groups = page.evaluate("[...document.querySelectorAll('#mxaddmodal .mxaddgrid')].map(g=>[...g.querySelectorAll('[data-mxaddpick]')].map(b=>b.dataset.mxaddpick))")
    assert groups == [["drums", "bass", "other", "tops", "vocals"], ["oneshot", "vox", "pad", "rack", "vchop", "skip"]]
    assert page.locator("#mxaddmodal .mxaddpick .sub").count() == 0                  # (no descriptions on the cards)
    assert page.locator("#mxaddmodal .mxaddpick .mxaddplus").count() == 11           # (a ＋ on each)
    assert page.inner_text('[data-mxaddpick="skip"] b') == "Step Slicer"
    page.click('#mxaddmodal [data-mxaddpick="vocals"]')                              # a click adds it
    page.wait_for_function("n=>CRATE.MX.order.length===n+1", arg=n)
    assert page.evaluate("CRATE.MX.roles[CRATE.MX.order.at(-1)]") == "vocals" and not page.is_visible("#modal")
    page.click("#mxadd")                                                              # the keys: arrows move, Enter adds
    page.keyboard.press("ArrowRight"); page.keyboard.press("ArrowDown")              # (two columns) drums → bass → tops
    assert page.evaluate("document.activeElement.dataset.mxaddpick") == "tops"
    page.keyboard.press("Enter")
    page.wait_for_function("n=>CRATE.MX.order.length===n+2", arg=n)
    assert page.evaluate("CRATE.MX.roles[CRATE.MX.order.at(-1)]") == "tops"
    page.click("#mxadd"); page.keyboard.press("Escape")                              # Esc and cancel add nothing
    assert not page.is_visible("#modal")
    page.click("#mxadd"); page.click("#mxaddmodal [data-close]")
    assert not page.is_visible("#modal") and page.evaluate("CRATE.MX.order.length") == n + 2
