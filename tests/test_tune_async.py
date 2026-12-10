"""Tune never holds a deal: a tuned render whose song's pitch contour isn't tracked yet answers untuned at once and
tracks it in the background (tune_pending); the contour is also tracked when a song's stems are prepared."""
import threading
import time

import numpy as np
import pytest

from test_units import SR, _fake_stem_song

TUNE = dict(amt=1, spd=0, key="C")


@pytest.fixture
def song(tmp_path, stems_scratch, monkeypatch):
    """One prepared song and a stand-in contour that waits for a gate (and counts its calls) instead of tracking pYIN."""
    stems = stems_scratch
    _fake_stem_song(tmp_path, 1, 100, 0, "major", 0)
    for s in ("_CONTOUR_BUSY", "_CONTOUR_FAILED"):
        getattr(stems, s).clear()
    gate, calls = threading.Event(), []
    hop = 256 / (SR // 2)

    def fake(track, stem="vocals"):
        calls.append(track)
        gate.wait(10)
        out = stems.DIR / f"t{int(track)}" / f"{stem}-f0v{stems.CONTOUR_V}.npy"
        n = int(24 * 2.4 / hop)
        np.save(out, np.full(n, 220.0))
        return hop, np.full(n, 220.0)
    monkeypatch.setattr(stems, "contour", fake)
    stems.gate, stems.calls = gate, calls
    yield stems
    gate.set()
    for _ in range(100):
        if not stems._CONTOUR_BUSY:
            break
        time.sleep(0.05)
    for s in ("_CONTOUR_BUSY", "_CONTOUR_FAILED"):
        getattr(stems, s).clear()


def _wait(stems):
    for _ in range(200):
        if not stems._CONTOUR_BUSY:
            return
        time.sleep(0.05)
    raise AssertionError("contour never finished")


def test_a_tuned_render_of_an_uncontoured_song_returns_untuned_and_pending(song):
    stems = song
    t0 = time.time()
    tune, pending = stems.defer_tune(1, "vocals", stems.clean_tune(TUNE))
    assert tune is None and pending is True and time.time() - t0 < 1     # (the contour is still waiting on its gate)
    f = stems.render(1, "vocals", 0, 2, 100, 0, 1, tune=tune)
    assert f == stems.render(1, "vocals", 0, 2, 100, 0, 1)               # the untuned render, as without Tune
    # a part that isn't tunable, or no Tune at all, never waits or starts anything
    assert stems.defer_tune(1, "bass", stems.clean_tune(TUNE)) == (stems.clean_tune(TUNE), False)
    assert stems.defer_tune(1, "vocals", None) == (None, False)


def test_a_second_request_after_the_contour_finishes_is_tuned(song):
    stems = song
    want = stems.clean_tune(TUNE)
    assert stems.defer_tune(1, "vocals", want) == (None, True)
    song.gate.set()
    _wait(stems)
    assert stems.contour_ready(1, "vocals")
    assert stems.defer_tune(1, "vocals", want) == (want, False)


def test_concurrent_requests_start_one_contour_a_song(song):
    stems = song
    want = stems.clean_tune(TUNE)
    out = []
    ts = [threading.Thread(target=lambda: out.append(stems.defer_tune(1, "vocals", want))) for _ in range(8)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert out == [(None, True)] * 8
    song.gate.set()
    _wait(stems)
    assert stems.calls == [1]


def test_a_contour_that_fails_plays_untuned_and_is_not_asked_again(song, monkeypatch):
    stems = song

    def boom(track, stem="vocals"):
        stems.calls.append(track)
        raise RuntimeError("no pitch")
    monkeypatch.setattr(stems, "contour", boom)
    want = stems.clean_tune(TUNE)
    assert stems.defer_tune(1, "vocals", want) == (None, True)
    _wait(stems)
    assert stems.defer_tune(1, "vocals", want) == (None, False) and stems.calls == [1]


def test_asking_for_a_contour_twice_tracks_it_once(song):
    stems = song
    assert not stems.contour_ready(1, "vocals") and stems.contour_start(1, "vocals") is True
    assert stems.contour_start(1, "vocals") is True
    song.gate.set()
    _wait(stems)
    assert stems.calls == [1] and stems.contour_start(1, "vocals") is False   # (ready: nothing to start)


def test_preparing_a_songs_stems_writes_its_contour(tmp_path, monkeypatch, stems_scratch):
    from digitalcrate import audio, models
    stems = stems_scratch
    monkeypatch.setattr(audio, "decode", lambda *a, **k: (_ for _ in ()).throw(AssertionError("decoded again")))
    monkeypatch.setattr(models, "clap", lambda: type("C", (), {"embed_audio": staticmethod(lambda xs: np.ones((len(xs), 512), np.float32))})())
    monkeypatch.setattr(stems, "make_tops", lambda *a, **k: None)
    monkeypatch.setattr(stems, "make_chords", lambda *a, **k: None)
    seen = []
    monkeypatch.setattr(stems, "contour", lambda track, stem="vocals": seen.append((track, stem)))
    bar, nb = 2.4, 20
    t = np.arange(int(nb * bar * SR)) / SR
    part = lambda hz: np.stack([0.2 * np.sin(2 * np.pi * hz * t)] * 2).astype(np.float32)
    have = dict(tk=dict(bpm=100.0, pc=0, scale="major", camelot="8B", tempo_ok=True), bars=[b * bar for b in range(nb + 1)],
                stems=dict(drums=part(100), bass=part(55), vocals=part(440), other=part(330)))
    row = dict(id=7, path="/nowhere.flac", artist="A", title="T", policy="source", genre="")
    assert stems.prepare_track(None, row, have=have)["track"] == 7
    assert seen == [(7, "vocals")]
    # a contour that fails doesn't fail the preparation
    monkeypatch.setattr(stems, "contour", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("no pitch")))
    assert stems.prepare_track(None, dict(row, id=9), have=have)["track"] == 9


def test_preparing_really_writes_the_contour_file(tmp_path, monkeypatch, stems_scratch):
    """The real contour(): the file lands beside the vocals stem, current, and contour_ready says so."""
    import soundfile as sf
    from test_units import _sung
    stems = stems_scratch
    _fake_stem_song(tmp_path, 3, 110, 0, "major", 0)
    y = _sung(4, 110, 330.0)
    sf.write(str(stems.DIR / "t3" / "vocals.flac"), np.stack([y, y]).T, SR, format="FLAC", subtype="PCM_16")
    assert not stems.contour_ready(3, "vocals")
    hop, f0 = stems.contour(3, "vocals")
    assert stems.contour_ready(3, "vocals") and len(f0) > 0


# ---- the page: a pending Tune plays untuned, then swaps to the tuned render
from test_drum_skipper import page, skipper_site  # noqa: E402,F401  (the same synthetic site and browser)
from conftest import add_track  # noqa: E402


@pytest.fixture
def vocal_page(skipper_site, tmp_path_factory):
    """The page on the synthetic site, whose songs also have a vocals stem (the render requests are answered by the test)."""
    import json
    import soundfile as sf
    from playwright.sync_api import sync_playwright
    root = next(tmp_path_factory.getbasetemp().glob("skipper*"))
    for tid in (1, 2):
        d = root / "lib" / "_data" / "stems" / f"t{tid}"
        if d.exists():
            y = sf.read(str(d / "bass.flac"), dtype="float32")[0]
            sf.write(str(d / "vocals.flac"), y, 44100)
            m = json.loads((d / "meta.json").read_text())
            m["stems"] = ["drums", "bass", "vocals"]
            m["act"]["vocals"] = [1] * 24
            m["level"]["vocals"] = -12
            (d / "meta.json").write_text(json.dumps(m))
    with sync_playwright() as pw:
        browser = pw.chromium.launch(args=["--autoplay-policy=no-user-gesture-required"])
        page = browser.new_page(viewport={"width": 1440, "height": 1000})
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto(skipper_site)
        page.click("#tabM")
        page.wait_for_selector("#mxadd")
        yield page
        browser.close()
        assert not errors, errors


@pytest.mark.ui
def test_a_pending_tune_swaps_to_tuned_when_the_contour_is_ready(vocal_page):
    page = vocal_page
    wav = page.evaluate("""async () => (await CRATE.api('api/stems/render', {track: 1, stem: 'drums', bar0: 0, n: 2, bpm: 120, semis: 0})).url""")
    tuned = page.evaluate("""async () => (await CRATE.api('api/stems/render', {track: 2, stem: 'drums', bar0: 0, n: 2, bpm: 120, semis: 0})).url""")
    seen = []

    def render(r):
        body = r.request.post_data_json
        if body.get("stem") != "vocals":
            return r.continue_()
        seen.append(body.get("tune"))
        n = sum(1 for t in seen if t)
        pending = bool(body.get("tune")) and n < 3          # (the first two tuned requests: the contour is still being tracked)
        r.fulfill(json=dict(url=tuned if body.get("tune") and not pending else wav, sub=0, whole=False,
                            **({"tune_pending": True} if pending else {})))
    page.route("**/api/stems/render", render)
    add_track(page, "vocals")
    page.wait_for_function("(()=>{const id=Object.keys(CRATE.MX.slots).find(k=>CRATE.MX.roles[k]==='vocals');const p=id&&CRATE.MX.slots[id];return p&&p.buf&&!p._loading})()", timeout=60000)
    vid = page.evaluate("Object.keys(CRATE.MX.slots).find(k=>CRATE.MX.roles[k]==='vocals')")
    page.evaluate("(id) => { CRATE.MX.key = 'C'; window.TRACKS.select(id, 'fx'); }", vid)
    page.wait_for_selector(f'[data-mxtune="{vid}"]')
    page.click(f'[data-mxtune="{vid}"]')
    page.wait_for_function("(id) => CRATE.MX.slots[id]._tunePend === true", arg=vid, timeout=15000)
    assert page.locator(f'[data-mxtune="{vid}"]').inner_text().strip().lower().startswith("tuning")
    page.wait_for_function("(id) => !CRATE.MX.slots[id]._tunePend && /\\|t/.test(CRATE.MX.slots[id]._key || '')", arg=vid, timeout=30000)
    assert sum(1 for t in seen if t) >= 3
