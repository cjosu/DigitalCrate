"""Tune on a Vocals layer is heard in the Layers audition; the audio buffer opens from the Mashup tab (🎹)."""
import json

import pytest

from conftest import add_track
from test_drum_skipper import page, skipper_site  # noqa: F401  (the same synthetic site and browser)

pytestmark = pytest.mark.ui


def _save_layer(page, role, part, song_key):
    page.evaluate("""async ([role, part, song_key]) => {
      await CRATE.api('api/stems/layer_save', {role, key: 'test:' + role + ':' + JSON.stringify(part), part, source: 'Artist 1 — Song 1',
                                               bpm: 120, song_key});
    }""", [role, part, song_key])


def _audition(page, lid_role):
    """Clicks the layer's ▶ and returns the body of the render request it makes."""
    seen = []

    def route(r):
        if r.request.method == "POST":
            seen.append(json.loads(r.request.post_data or "{}"))
        r.abort()
    page.route("**/api/stems/render", route)
    page.click("#mxlayersbtn")
    page.wait_for_selector(f'[data-lygrp="{lid_role}"] [data-lyaud]')
    page.click(f'[data-lygrp="{lid_role}"] [data-lyaud]')
    for _ in range(50):
        if seen:
            break
        page.wait_for_timeout(100)
    page.unroute("**/api/stems/render")
    return seen[0] if seen else None


def test_a_tuned_vocals_layer_is_auditioned_tuned_in_its_own_key(page):
    add_track(page, "vocals")
    part = dict(track=1, bar0=0, n=2, k=1, tune=dict(amt=0.8, spd=40))
    _save_layer(page, "vocals", part, "F#m")
    rq = _audition(page, "vocals")
    assert rq and rq["stem"] == "vocals" and rq["tune"] == dict(amt=0.8, spd=40, key="F#m")


def test_a_layer_without_tune_or_tune_off_is_auditioned_plain(page):
    add_track(page, "vocals")
    _save_layer(page, "vocals", dict(track=1, bar0=0, n=2, k=1, tune=dict(amt=1, spd=0, off=True)), "F#m")
    rq = _audition(page, "vocals")
    assert rq and rq["stem"] == "vocals" and not rq.get("tune")


def test_the_audio_buffer_opens_from_the_mashup_tab(page):
    assert page.evaluate("CRATE.MX && document.body.classList.contains('mash')")
    assert page.locator("#midibtn").is_visible()
    page.click("#midibtn")
    page.wait_for_selector("#midipanel")
    assert page.locator('[data-audiobuf="stable"]').is_visible() and page.locator('[data-audiobuf="low"]').is_visible()
    page.click('[data-audiobuf="low"]')
    assert page.evaluate("localStorage.getItem('dcAudioBuf')") == "low"
    page.click('[data-audiobuf="stable"]')


@pytest.mark.parametrize("tune,baked", [(dict(amt=1, spd=0), 1), (None, 0)])
def test_editable_areas_render_in_for_a_tuned_clip_only(tmp_path, monkeypatch, stems_scratch, tune, baked):
    """Live export, areas editable: Tune corrects the audio with the areas' shifts in it, so a tuned clip's areas are
    rendered in (no envelope, counted in tune_baked); an untuned clip keeps its areas as clip envelopes."""
    import numpy as np
    import soundfile as sf
    from test_units import _mash_env, _sung, SR
    stems, part, (A, B, C) = _mash_env(stems_scratch, tmp_path, monkeypatch)
    y = _sung(24, 110, 440 * 2 ** (-0.3 / 12))
    sf.write(str(stems.DIR / "t2" / "vocals.flac"), np.stack([y, y]).T, SR, format="FLAC", subtype="PCM_16")
    kw = dict(pr=[[0, 8, 2]])
    if tune:
        kw["tune"] = tune
    V = dict(A, order=["vocals"], slots=dict(vocals=part("vocals", 2, **kw)))
    r = stems.export("Unit tune areas", 110, "D", [V], reveal=False, effects="dry", areas="live")
    assert r["tune_baked"] == baked and r["areas"] == (0 if baked else 1)
