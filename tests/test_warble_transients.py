"""Warble (a pitch LFO on Other tracks) and Transients (Live's Transient Envelope on stem loops), in the mixer."""
import pytest

from test_ui import _device, _mixer, browser, page, site  # noqa: F401  (the browser fixtures, shared)

pytestmark = pytest.mark.ui


# The Warble's own engine on a known signal: a loop whose every sample is its own time, played at the speed the
# mixer gives it (1 + d·cos, in phase with the bar clock, joined d·L/2π along), so what comes out is where in the loop
# it is. It swings around its place by d·L/2π at most and never drifts from it, cycle after cycle.
WOB_OFFLINE = """async ([cents, L, t0, when]) => {
    const sr = 8000, n = sr * 40, ctx = new OfflineAudioContext(1, n, sr), loop = 16;
    const b = ctx.createBuffer(1, loop * sr, sr), x = b.getChannelData(0);
    for (let i = 0; i < x.length; i++) x[i] = i / sr;
    const d = 2 ** (cents / 1200) - 1, om = 2 * Math.PI / L, th = om * (when - t0), shift = d / om * Math.sin(th);
    const src = ctx.createBufferSource(), o = ctx.createOscillator(), g = ctx.createGain();
    src.buffer = b; src.loop = true;
    o.setPeriodicWave(ctx.createPeriodicWave(new Float32Array([0, Math.cos(th)]), new Float32Array([0, -Math.sin(th)]), {disableNormalization: true}));
    o.frequency.value = 1 / L; g.gain.value = d; o.connect(g); g.connect(src.playbackRate); o.start(when);
    src.connect(ctx.destination);
    const offset = ((when - t0) % loop + shift + loop) % loop;
    src.start(when, offset);
    const y = (await ctx.startRendering()).getChannelData(0), off = [];
    for (let i = Math.ceil(when * sr) + 64; i < n - 64; i += 40) {
        let e = y[i] - ((i / sr - t0) % loop);
        if (e > loop / 2) e -= loop; if (e < -loop / 2) e += loop;
        if (Math.abs(e) < 1) off.push([i / sr, e]);          // (the wrap's one sample aside)
    }
    return {bound: d / om, off};
}"""


def test_warble_swings_around_the_bar_and_never_drifts(page):
    for cents, L, when in ((50, 2.0, 0.7), (100, 4.0, 1.3), (25, 1.0, 0.0)):
        r = page.evaluate(WOB_OFFLINE, [cents, L, 0.0, when])
        errs = [e for t, e in r["off"]]
        assert max(abs(e) for e in errs) < r["bound"] * 1.08 + 0.0006          # never further than d·L/2π
        assert abs(sum(errs) / len(errs)) < r["bound"] * 0.1 + 0.0005          # around its place, not behind it
        late = [e for t, e in r["off"] if t > 30]
        assert max(abs(e) for e in late) < r["bound"] * 1.08 + 0.0006          # cycles later: no drift
        assert max(abs(e) for e in errs) > r["bound"] * 0.8                     # (and it does swing)


def test_warble_on_other_tracks(site, page):
    """Other tracks have a Warble card: on and off, Length in bars and Amount in cents, played live (no render);
    the track's own setting, saved and kept by a snapshot."""
    _mixer(site, page)
    page.wait_for_function("CRATE.MX.slots.other._s", timeout=60000)
    _device(page, "other", "wob")
    btn = '[data-mxwob="other"]'
    assert page.text_content(btn) == "Warble" and page.get_attribute(btn, "aria-pressed") == "false"
    assert page.evaluate("CRATE.MX.slots.other._s.w") is None
    for s in ("drums", "bass", "vocals"):
        _device(page, s, None)
        assert page.locator("[data-mxwob]").count() == 0
    _device(page, "other", "wob")
    page.click(btn)
    page.wait_for_function("CRATE.MX.slots.other._s&&CRATE.MX.slots.other._s.w")
    w = page.evaluate("(x=>({d:x.d,L:x.L,bar:CRATE.barLenM?CRATE.barLenM():null}))(CRATE.MX.slots.other._s.w)")
    assert w["d"] == pytest.approx(2 ** (25 / 1200) - 1)
    assert page.evaluate("JSON.parse(localStorage.getItem('dcStems')).slots.other.wob") == {"on": True, "len": 1, "amt": 25}
    assert page.get_attribute(btn, "aria-pressed") == "true"
    src = page.evaluate("window.__src = CRATE.MX.slots.other._s.src, 1")
    page.evaluate("CRATE.TR.set('other','wamt',60)")                                  # Amount: the same voice, deeper
    assert page.evaluate("CRATE.MX.slots.other._s.src === __src")
    assert page.evaluate("CRATE.MX.slots.other._s.w.d") == pytest.approx(2 ** (60 / 1200) - 1)
    L1 = page.evaluate("CRATE.MX.slots.other._s.w.L")
    page.evaluate("CRATE.TR.set('other','wlen',3)")                                    # Length 2 bars: it joins again
    page.wait_for_function("CRATE.MX.slots.other._s&&CRATE.MX.slots.other._s.src!==__src")
    assert page.evaluate("CRATE.MX.slots.other._s.w.L") == pytest.approx(2 * L1)
    assert page.text_content('[data-v="other:wlen"] output') == "2 bars"
    page.click("#sncap")                                                              # a snapshot keeps it
    page.wait_for_function("CRATE.MX.snaps.length===1&&CRATE.MX.snaps[0].slots.other.wob&&CRATE.MX.snaps[0].slots.other.wob.amt===60")
    page.click(btn)                                                                   # off: the settings stay
    page.wait_for_function("CRATE.MX.slots.other._s&&(!CRATE.MX.slots.other._s.w||CRATE.MX.slots.other._s.w.d===0)")
    assert page.evaluate("CRATE.MX.slots.other.wob") == {"on": False, "len": 2, "amt": 60}


def test_transients_on_stem_loops(site, page):
    """A stem track's Transients knob (Live's Transient Envelope): the loop's hits found where they are, each sound
    fading out after its hit, to clicks at 0; 100 leaves the loop as it is."""
    _mixer(site, page)
    # the hits of a known loop: clicks on a quiet hum, a quarter second apart, are found within 2 ms
    hits = page.evaluate("""(() => {
        const sr = 44100, b = new AudioBuffer({length: sr * 2, numberOfChannels: 1, sampleRate: sr}), x = b.getChannelData(0);
        for (let i = 0; i < x.length; i++) x[i] = 0.01 * Math.sin(2 * Math.PI * 110 * i / sr);
        for (let k = 0; k < 8; k++) for (let i = 0; i < 2000; i++) x[k * sr / 4 + 300 + i] += 0.8 * Math.exp(-i / 300) * Math.sin(i * 0.7);
        const g0 = CRATE.TR.tenvGain(b, false, 0), g99 = CRATE.TR.tenvGain(b, false, 99), at = 300 + sr / 4;
        return {hits: CRATE.TR.hits(b, false).map(i => i / sr), click: g0[at + Math.round(sr * 0.03)], open: g99[at + Math.round(sr * 0.03)], top: g0[at + 10]};
    })()""")
    want = [k / 4 + 300 / 44100 for k in range(8)]
    assert len(hits["hits"]) == 8 and all(abs(a - b) < 0.002 for a, b in zip(hits["hits"], want))
    assert hits["click"] < 1e-3 and hits["top"] > 0.9 and hits["open"] > 0.98
    _device(page, "drums", "tenv")
    assert page.text_content('[data-v="drums:tenv"] output') == "off"
    page.evaluate("window.__buf = CRATE.MX.slots.drums._s.src.buffer")
    page.evaluate("CRATE.TR.set('drums','tenv',0)")
    page.wait_for_function("CRATE.MX.slots.drums._s&&CRATE.MX.slots.drums._s.src.buffer!==__buf")
    assert page.evaluate("JSON.parse(localStorage.getItem('dcStems')).slots.drums.tenv") == 0
    quiet = page.evaluate("""(() => {   // at 0, most of the loop is silence between the clicks
        const p = CRATE.MX.slots.drums, a = p.buf.getChannelData(0), b = p._s.src.buffer.getChannelData(0);
        let ea = 0, eb = 0; for (let i = 0; i < a.length; i++) { ea += a[i] * a[i]; eb += b[i] * b[i]; }
        return eb / ea;
    })()""")
    assert quiet < 0.3
    _device(page, "drums", "tenv")
    assert page.text_content('[data-v="drums:tenv"] output') == "0"
    page.evaluate("CRATE.TR.set('drums','tenv',100)")
    page.wait_for_function("CRATE.MX.slots.drums._s&&CRATE.MX.slots.drums._s.src.buffer===CRATE.MX.slots.drums.buf")
    assert "tenv" not in page.evaluate("JSON.parse(localStorage.getItem('dcStems')).slots.drums")
