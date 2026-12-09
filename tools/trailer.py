"""Record and cut the README trailer (about 3:30) from the running app, with ffmpeg for the encodes.

    uv run --no-project --with playwright==1.55.0 --with numpy --with soundfile --with scipy --with pillow \\
        python tools/trailer.py [out_dir] [record|edit|all|sync|small] [shot ...]

record films the shots (all, or the ones named: cold browse goeswell search galaxy taste mining sketch drumlane chords
mashup snaps export scout fits edits tastepage) into out_dir/work/clips; edit cuts them; all does both; sync films
the A/V sync check; small re-encodes only the small file. Put the bed WAVs (m2.wav, m3.wav from the audition
scripts) in out_dir/bed first.

Two libraries are used. Everything you hear comes from the Creative Commons demo library, served on :8766 (started
here with /Volumes/X9/DigitalCrateDemo/demo.env if it isn't running, and stopped again at the end). The views that
need a big library (Galaxy, Taste, Scout, Processing, a long list) are filmed on your own library on :8765 and are
muted in the cut. Your own library is only read: as in tools/gifs.py, of the requests that can write (stars,
listens, saves, deletes, deals), none reach either server; private names (the config's reference entries and
DIGITALCRATE_SCRUB) are scrubbed live on every frame, and their samples are hidden outright on your library.

How a shot is recorded: Chromium headless at 1920x1080, the page zoomed (CSS zoom, devicePixelRatio to match) so the
app reads at the size of a 1440-wide screen. Frames come from the DevTools screencast with their own timestamps;
the page's sound is tapped inside the page (every AudioContext's destination is a gain that feeds a recorder, and
<audio> previews are routed through it), so nothing plays aloud. Each take starts with a click sent through the tap
at a known context time, which measures the recorder's delay; samples are then placed on the wall clock through
the context's own output timestamps, so sound and picture line up (checked: `trailer.py out sync`).

The cut (edit): shots, captions (tools/trailer/caption.html, rendered by the browser), title and end cards, gentle
zooms onto the part in use, crossfades, a bed (the approved Mashup mix "Trailer M2", rendered by the audition
scripts) under the muted shots, -14 LUFS integrated and a true peak at or under -1 dBTP. Writes trailer_v1.mp4,
trailer_v1_small.mp4 (for the GitHub upload, under 10 MB), poster.png and shots.json (the timeline).

Environment: TRAILER_DEMO / TRAILER_REAL (the two servers), TRAILER_BED (a folder with the bed WAVs m2.wav and
m3.wav), TRAILER_NAME (the output's base name, default "trailer_v1").
"""
import asyncio
import base64
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import time
import urllib.request
from pathlib import Path
from urllib.parse import urlparse, unquote

import numpy as np
import soundfile as sf

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from digitalcrate import config as C  # noqa: E402  (your config: the private names; the demo has its own server)

ASSETS = Path(__file__).resolve().parent / "trailer"
ARGS = sys.argv[1:]
OUT = Path(ARGS.pop(0)) if ARGS and ("/" in ARGS[0] or ARGS[0].startswith(".")) else ROOT / "trailer_out"
STAGE = ARGS.pop(0) if ARGS and ARGS[0] in ("record", "edit", "all", "sync", "small") else "all"
ONLY = ARGS
WORK = OUT / "work"
CLIPS = WORK / "clips"
for d in (OUT, WORK, CLIPS):
    d.mkdir(parents=True, exist_ok=True)

DEMO = os.environ.get("TRAILER_DEMO", "http://localhost:8766/")
REAL = os.environ.get("TRAILER_REAL", "http://localhost:8765/")
DEMO_ENV = Path("/Volumes/X9/DigitalCrateDemo/demo.env")
DEMO_LIB = "/Volumes/X9/DigitalCrateDemo/lib"
BED = Path(os.environ.get("TRAILER_BED", OUT / "bed"))
NAME = os.environ.get("TRAILER_NAME", "trailer_v1")
W, H, FPS, SR = 1920, 1080, 30, 48000
# measured with `trailer.py out sync`: a sound and a change on screen made by one click arrive 22 ms apart on average
# (the screencast stamps a frame a little before the sound is out); the sound is moved that much earlier
AV_SHIFT = 0.022
# the mix's true-peak ceiling: AAC adds up to about 1.5 dB of overshoot, so the encoded files stay at or under -1 dBTP
CEIL = float(os.environ.get("TRAILER_CEIL", "-2.6"))

HIDE = [n.strip() for n in os.environ.get("DIGITALCRATE_HIDE", "").split(",") if n.strip()]
PRIVATE = [n for n in [*C._cfg.get("reference_artists", []), *C._cfg.get("reference_exact", []),
                       *os.environ.get("DIGITALCRATE_SCRUB", "").split(","), *HIDE] if n.strip()]
HIDE_REAL = PRIVATE  # your own songs: never on screen

# the sketchpad full width (the app's own wide layout, as on the Scout and Mashup tabs) and taller (normally 46vh)
WIDE_SK = ".app{grid-template-columns:1fr!important}aside,.detail,#dsplit{display:none!important}.sk{max-height:64vh}"
M5 = "Trailer M5 · Soul Syrup keys on Dawn Faded"
S1 = "Trailer S1 · Soul Syrup guitar + Enthusiast melody"
S2 = "Trailer S2 · Brazilian Sunsets guitar + brass"

# ---------------------------------------------------------------------------------------------- in the page

SCRUB = r"""
(()=>{const names=__NAMES__;
 navigator.sendBeacon=(u,d)=>{fetch(u,{method:'POST',body:d,keepalive:true}).catch(()=>{});return true};
 window.__scrubLog=[];
 if(names.length){const re=new RegExp('\\b('+names.map(n=>n.replace(/[.*+?^${}()|[\]\\]/g,'\\$&')).join('|')+')\\b','gi');
  const code=n=>{const p=n.parentNode;return p&&(p.nodeName==='SCRIPT'||p.nodeName==='STYLE')};
  const sub=n=>{if(code(n)||!re.test(n.nodeValue)){re.lastIndex=0;return}re.lastIndex=0;
   window.__scrubLog.push([n.nodeValue.slice(0,70),n.parentNode&&n.parentNode.closest&&(n.parentNode.closest('[id]')||{}).id]);
   n.nodeValue=n.nodeValue.replace(re,'(private)')};
  const attr=el=>{for(const a of ['title','placeholder','aria-label','value'])if(el.getAttribute&&el.getAttribute(a)&&re.test(el.getAttribute(a))){re.lastIndex=0;el.setAttribute(a,el.getAttribute(a).replace(re,'(private)'))}re.lastIndex=0};
  const fix=root=>{if(root.nodeName==='SCRIPT'||root.nodeName==='STYLE')return;attr(root);const w=document.createTreeWalker(root,NodeFilter.SHOW_TEXT|NodeFilter.SHOW_ELEMENT);let n;
   while((n=w.nextNode()))n.nodeType===3?sub(n):attr(n)};
  new MutationObserver(ms=>ms.forEach(m=>{if(m.type==='characterData')sub(m.target);else if(m.type==='attributes')attr(m.target);
   m.addedNodes.forEach(x=>x.nodeType===3?sub(x):x.nodeType===1&&fix(x))})).observe(document,{subtree:true,childList:true,characterData:true,attributes:true,attributeFilter:['title','placeholder','aria-label','value']});
  document.addEventListener('DOMContentLoaded',()=>fix(document.body))}
})();
"""

# the page at the size of a 1440-wide screen, crisp: CSS zoom, canvases drawn at the matching pixel ratio; a mouse dot
LOOK = r"""
(()=>{const Z=__ZOOM__,css=__CSS__;
 Object.defineProperty(window,'devicePixelRatio',{get:()=>Z});
 const put=()=>{document.documentElement.style.zoom=Z;if(css){const s=document.createElement('style');s.textContent=css;document.head.appendChild(s)}
  const d=document.createElement('div');d.id='fakecur';
  d.style.cssText='position:fixed;left:-40px;top:-40px;width:20px;height:20px;margin:-10px 0 0 -10px;border-radius:50%;background:rgba(255,255,255,.9);border:2px solid #000;box-shadow:0 1px 6px rgba(0,0,0,.5);z-index:2147483647;pointer-events:none;transition:transform .09s;zoom:'+(1/Z);
  document.documentElement.appendChild(d);
  addEventListener('mousemove',e=>{d.style.left=e.clientX+'px';d.style.top=e.clientY+'px'},true);
  addEventListener('mousedown',()=>d.style.transform='scale(.68)',true);addEventListener('mouseup',()=>d.style.transform='',true)};
 document.readyState==='loading'?document.addEventListener('DOMContentLoaded',put):put();
})();
"""

# every AudioContext's destination is a gain feeding a recorder (ScriptProcessor: AudioWorklet modules never load in
# headless Chromium); <audio> elements go through the first context. Nothing reaches the real output.
TAP = r"""
(()=>{const NA=window.AudioContext;if(!NA||window.__tapOn)return;window.__tapOn=true;
 const destGet=Object.getOwnPropertyDescriptor(BaseAudioContext.prototype,'destination').get;window.__taps=[];
 class TapAC extends NA{constructor(...a){super(...a);const ctx=this,real=destGet.call(this),tap=NA.prototype.createGain.call(this);
   Object.defineProperty(this,'destination',{get:()=>tap,configurable:true});
   const T={ctx,tap,chunks:[],pairs:[],marks:[],sr:this.sampleRate,id:window.__taps.length};window.__taps.push(T);
   const sp=NA.prototype.createScriptProcessor.call(this,16384,2,2),z=NA.prototype.createGain.call(this);z.gain.value=0;
   tap.connect(sp);sp.connect(z);z.connect(real);T.sp=sp;
   sp.onaudioprocess=e=>{const i=e.inputBuffer;T.chunks.push({f:Math.round(e.playbackTime*T.sr),L:i.getChannelData(0).slice(0),R:i.getChannelData(1).slice(0)})};
   setInterval(()=>{try{const o=ctx.getOutputTimestamp();if(o.performanceTime>0)T.pairs.push([o.contextTime,performance.timeOrigin+o.performanceTime])}catch(e){}},200);
   T.calib=()=>{const t=ctx.currentTime+0.25,o=NA.prototype.createOscillator.call(ctx),g=NA.prototype.createGain.call(ctx);o.frequency.value=3000;
     g.gain.value=0;g.gain.setValueAtTime(0.95,t);g.gain.setValueAtTime(0,t+0.004);o.connect(g);g.connect(tap);o.start(t);o.stop(t+0.01);T.marks.push(t);return t}}}
 window.AudioContext=TapAC;window.webkitAudioContext=TapAC;
 const routed=new WeakSet(),play=HTMLMediaElement.prototype.play;
 HTMLMediaElement.prototype.play=function(...a){try{if(!routed.has(this)){routed.add(this);if(!window.__taps[0])new TapAC();
   const T=window.__taps[0];T.ctx.createMediaElementSource(this).connect(T.tap)}}catch(e){console.warn('tap',e)}return play.apply(this,a)};
 const enc=a=>{const u=new Uint8Array(a.buffer);let s='';for(let i=0;i<u.length;i+=32768)s+=String.fromCharCode.apply(null,u.subarray(i,i+32768));return btoa(s)};
 window.__drain=()=>window.__taps.map(T=>({id:T.id,sr:T.sr,marks:T.marks,pairs:T.pairs.splice(0),
   chunks:T.chunks.splice(0).map(c=>({f:c.f,L:enc(c.L),R:enc(c.R)}))}));
})();
"""

# ---------------------------------------------------------------------------------------------- read-only routes

# of the requests that can write, only these reach a server; every other POST (and the GETs that save) gets "{}"
READ_POSTS = re.compile(r"/api/(edit/preview|refsearch|drumkit|activity/plan|"
                        r"stems/(render|peaks|info|fits|oswarp|rackloop|saved|library|shifts|alts|layers))$")
WRITE_GETS = re.compile(r"/api/(quit|setup/(save|start|choose))\b")
AUDIO_EXT = re.compile(r"\.(wav|mp3|flac|m4a|aif|aiff|ogg)$", re.I)


class Take:
    """One recorded shot: a browser context on one of the libraries, its frames and its sound."""

    def __init__(self, browser, name, base, zoom=1.3333, css="", size=(W, H), hide=None):
        self.b, self.name, self.base, self.zoom, self.css, self.size = browser, name, base, zoom, css, size
        self.hide = HIDE_REAL if hide is None and base == REAL else (hide or [])
        self.dir = WORK / "frames" / name
        shutil.rmtree(self.dir, ignore_errors=True)
        self.dir.mkdir(parents=True)
        self.frames, self.audio, self.marks, self.boxes, self.heard = [], {}, {}, {}, set()
        self.handlers, self.blocked = [], []
        self.mx, self.my = size[0] / 2, size[1] / 2

    async def __aenter__(self):
        self.ctx = await self.b.new_context(viewport={"width": self.size[0], "height": self.size[1]})
        await self.ctx.add_init_script(SCRUB.replace("__NAMES__", json.dumps(PRIVATE)))
        await self.ctx.add_init_script(LOOK.replace("__ZOOM__", str(self.zoom)).replace("__CSS__", json.dumps(self.css)))
        await self.ctx.add_init_script(TAP)
        await self.ctx.route(re.compile(r".*"), self._route)
        self.page = await self.ctx.new_page()
        self.page.on("console", lambda m: print(f"    [{self.name}] {m.text[:160]}") if m.type == "error" else None)
        return self

    async def __aexit__(self, *a):
        await self.ctx.close()

    # --- routing
    def on(self, pattern, fn):
        """fn(route, body) -> True when it answered the request itself."""
        self.handlers.append((re.compile(pattern), fn))

    async def _route(self, route):
        r = route.request
        u = urlparse(r.url)
        path = u.path
        if not path.startswith("/api/"):
            if AUDIO_EXT.search(path):
                self.heard.add(unquote(path).lstrip("/"))
            return await route.continue_()
        body = None
        if r.method == "POST":
            try:
                body = json.loads(r.post_data or "{}")
            except Exception:
                body = {}
        for pat, fn in self.handlers:
            if pat.search(path) and await fn(route, body):
                return
        if r.method == "POST" and re.search(r"/api/stems/(pick|oneshot|best)$", path):
            if (body or {}).get("deal") == "pre":  # the die's look-ahead: not needed, and not to be recorded
                return await route.fulfill(status=200, content_type="application/json", body="{}")
            body.pop("deal", None)  # a deal, but not recorded
            return await route.continue_(post_data=json.dumps(body))
        write = WRITE_GETS.search(path) if r.method in ("GET", "HEAD") else not READ_POSTS.search(path)
        if write:
            self.blocked.append(path)
            return await route.fulfill(status=200, content_type="application/json", body="{}")
        await route.continue_()

    # --- loading
    async def open(self, path="", ready="typeof S!=='undefined' && document.querySelectorAll('#list .row').length>3"):
        await self.page.goto(self.base + path)
        if ready:
            await self.page.wait_for_function(ready, timeout=180000)
        if self.hide:  # hidden like deleted samples, so they never come up (as gifs.py's DIGITALCRATE_HIDE)
            n = await self.page.evaluate("""h=>{const H=new Set(h.map(x=>x.toLowerCase()));let n=0;
                const hit=x=>{x=String(x||'').toLowerCase();for(const h of H)if(x.includes(h))return true;return false};
                S.forEach((s,i)=>{if(hit(s[F.artist])||hit(s[F.title])||hit(s[F.path])){GONE.add(i);n++}});
                for(let k=ARTISTS.length-1;k>=0;k--)if(hit(ARTISTS[k].name))ARTISTS.splice(k,1);
                render();return n}""", self.hide)
            print(f"  {self.name}: hid {n} of your own samples")
        await self.page.evaluate("window.__scrubLog=[]")
        await self.page.mouse.move(self.mx, self.my)

    # --- recording
    async def begin(self):
        self.cdp = await self.ctx.new_cdp_session(self.page)
        self.cdp.on("Page.screencastFrame", self._frame)
        await self.cdp.send("Page.startScreencast", {"format": "jpeg", "quality": 93, "everyNthFrame": 1})
        await self.page.evaluate("window.__taps.forEach(T=>T.calib())")
        await asyncio.sleep(1.1)
        self._pump = asyncio.ensure_future(self._drainer())
        await self.mark("begin")

    def _frame(self, ev):
        ts = ev["metadata"].get("timestamp") or time.time()
        p = self.dir / f"f{len(self.frames):06d}.jpg"
        p.write_bytes(base64.b64decode(ev["data"]))
        self.frames.append((ts, p.name))
        asyncio.ensure_future(self.cdp.send("Page.screencastFrameAck", {"sessionId": ev["sessionId"]}))

    async def _drainer(self):
        while True:
            await asyncio.sleep(2)
            await self.drain()

    async def drain(self):
        try:
            taps = await self.page.evaluate("window.__drain?window.__drain():[]")
        except Exception:
            return
        for t in taps:
            a = self.audio.setdefault(t["id"], dict(sr=t["sr"], pairs=[], chunks=[]))
            a["pairs"] += t["pairs"]
            a["marks"] = t["marks"]
            for c in t["chunks"]:
                a["chunks"].append((c["f"], np.frombuffer(base64.b64decode(c["L"]), np.float32),
                                    np.frombuffer(base64.b64decode(c["R"]), np.float32)))

    async def now(self):
        return await self.page.evaluate("(performance.timeOrigin+performance.now())/1000")

    async def mark(self, label):
        self.marks[label] = await self.now()
        return self.marks[label]

    async def box(self, label, sel, pad=10):
        bb = await self.page.locator(sel).first.bounding_box()
        if bb:
            self.boxes[label] = [bb["x"] - pad, bb["y"] - pad, bb["width"] + 2 * pad, bb["height"] + 2 * pad]
        return bb

    async def end(self, mute=False):
        await self.mark("end")
        await asyncio.sleep(0.4)
        self._pump.cancel()
        await self.drain()
        await self.cdp.send("Page.stopScreencast")
        leaks = await self.page.evaluate("window.__scrubLog||[]")
        await asyncio.sleep(0.3)
        t0, t1 = self.marks["begin"], self.marks["end"]
        audio, info = (np.zeros((int((t1 - t0) * SR), 2), np.float32), []) if mute else self.mixdown(t0, t1)
        sf.write(CLIPS / f"{self.name}.wav", audio, SR, subtype="FLOAT")
        n = self.video(t0, t1, CLIPS / f"{self.name}.mp4")
        meta = dict(name=self.name, base=self.base, dur=n / FPS, marks={k: v - t0 for k, v in self.marks.items()},
                    boxes=self.boxes, audio=info, leaks=len(leaks), leak_where=sorted({str(x[1]) for x in leaks}),
                    heard=sorted(self.heard), blocked=sorted(set(self.blocked)), zoom=self.zoom)
        (CLIPS / f"{self.name}.json").write_text(json.dumps(meta, indent=1, ensure_ascii=False))
        where = f"{len(leaks)} private names scrubbed (where: {', '.join(meta['leak_where'])})" if leaks else "no private names reached the page"
        print(f"  {self.name}: {n / FPS:.1f} s, {len(self.frames)} frames, {where}; audio {info}")
        shutil.rmtree(self.dir, ignore_errors=True)
        return meta

    def mixdown(self, t0, t1):
        """Every tap as one stereo track from t0 to t1 (epoch seconds), placed by its context's output clock."""
        n = int(round((t1 - t0) * SR))
        out, info = np.zeros((n, 2), np.float32), []
        for tid, a in self.audio.items():
            if not a["chunks"] or len(a["pairs"]) < 2 or not a.get("marks"):
                continue
            P = np.array(a["pairs"])
            k, b = np.polyfit(P[:, 0], P[:, 1] / 1000, 1)  # epoch seconds = k * contextTime + b
            asr, N = a["sr"], len(a["chunks"][0][1])
            parts, prev, drops = [], None, []
            for f, L, R in a["chunks"]:  # one stream; a real dropout (a jump in playbackTime) is kept as silence
                if prev is not None and f - prev - N > N // 2:
                    parts.append(np.zeros((f - prev - N, 2), np.float32)); drops.append(f - prev - N)
                parts.append(np.stack([L, R], 1)); prev = f
            x = np.concatenate(parts)
            hits = np.flatnonzero(np.abs(x[:, 0]) > 0.5)  # the calibration click: the loudest thing so far
            if not len(hits):
                raise RuntimeError(f"{self.name}: calibration click not found in tap {tid}")
            s_m, tm = int(hits[0]), a["marks"][0]
            t_first = k * (tm - s_m / asr) + b - AV_SHIFT
            if asr != SR:
                from scipy.signal import resample_poly
                x = resample_poly(x, SR, asr, axis=0).astype(np.float32)
            i0 = int(round((t_first - t0) * SR))
            j0, j1 = max(0, i0), min(n, i0 + len(x))
            if j1 > j0:
                out[j0:j1] += x[j0 - i0:j1 - i0]
            info.append(dict(tap=tid, clock=round(float(k), 7), delay_ms=round(1000 * (s_m / asr - (tm - a["chunks"][0][0] / asr)), 1), drops=drops))
        return out, info

    def video(self, t0, t1, path):
        """30 fps from the screencast (each frame held until the next), near-lossless."""
        ts = np.array([t for t, _ in self.frames])
        names = [nm for _, nm in self.frames]
        nfr = int(round((t1 - t0) * FPS))
        seq = [names[max(0, int(np.searchsorted(ts, t0 + i / FPS, side="right") - 1))] for i in range(nfr)]
        lines, k = [], 0
        while k < len(seq):
            m = k
            while m + 1 < len(seq) and seq[m + 1] == seq[k]:
                m += 1
            lines.append(f"file '{seq[k]}'\nduration {(m - k + 1) / FPS:.6f}")
            k = m + 1
        lines.append(f"file '{seq[-1]}'")
        (self.dir / "list.txt").write_text("\n".join(lines) + "\n")
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", str(self.dir / "list.txt"),
                        "-vf", f"scale={W}:{H}:flags=lanczos,fps={FPS},format=yuv420p", "-frames:v", str(nfr),
                        "-c:v", "libx264", "-crf", "10", "-preset", "fast", "-r", str(FPS), str(path)], check=True)
        return nfr

    # --- acting (smooth, visible)
    async def move(self, x, y, dur=0.55):
        x0, y0 = self.mx, self.my
        n = max(6, int(dur * 60))
        for i in range(1, n + 1):
            u = i / n
            e = u * u * (3 - 2 * u)
            await self.page.mouse.move(x0 + (x - x0) * e, y0 + (y - y0) * e)
            await asyncio.sleep(dur / n)
        self.mx, self.my = x, y

    async def at(self, sel, dx=0.5, dy=0.5, nth=0):
        loc = self.page.locator(sel).nth(nth)
        await loc.scroll_into_view_if_needed()
        bb = await loc.bounding_box()
        return bb["x"] + bb["width"] * dx, bb["y"] + bb["height"] * dy

    async def click(self, sel, dur=0.55, dx=0.5, dy=0.5, nth=0, settle=0.12):
        x, y = await self.at(sel, dx, dy, nth)
        await self.move(x, y, dur)
        await asyncio.sleep(settle)
        await self.page.mouse.down(); await asyncio.sleep(0.06); await self.page.mouse.up()

    async def drag(self, x1, y1, dur=0.8):
        await self.page.mouse.down()
        await self.move(x1, y1, dur)
        await self.page.mouse.up()

    async def key(self, k):
        await self.page.keyboard.press(k)

    async def wait(self, s):
        await asyncio.sleep(s)

    async def until(self, js, timeout=60):
        await self.page.wait_for_function(js, timeout=timeout * 1000)


# ---------------------------------------------------------------------------------------------- the shots

async def shot_cold(b):
    """A piano phrase from the demo library playing in the list: its row, its waveform in the panel."""
    async with Take(b, "cold", DEMO, zoom=1.2) as t:
        await t.open()
        pg = t.page
        i = await pg.evaluate("S.findIndex(s=>s[F.id]==='5ac8d4')")
        await pg.evaluate(f"document.querySelector('#list .row[data-i=\"{i}\"]').scrollIntoView({{block:'center'}})")
        await t.wait(0.6)
        await t.box("row", f"#list .row[data-i='{i}']")
        x, y = await t.at(f"#list .row[data-i='{i}'] [data-play]")
        await t.move(x + 300, y + 120, 0.01)
        await t.begin()
        await t.wait(0.5)
        await t.click(f"#list .row[data-i='{i}'] [data-play]", dur=0.6)
        await t.mark("play")
        await t.wait(1.2)
        await t.click(f"#list .row[data-i='{i}'] .name", dx=0.3, dur=0.5)  # select it: the panel shows its waveform
        await t.wait(0.4)
        await t.box("detail", "#detail")
        await t.wait(9.5)
        return await t.end()


async def shot_browse(b):
    """Category tabs and the arrow keys: each row previews as you move."""
    async with Take(b, "browse", DEMO, zoom=1.2) as t:
        await t.open()
        await t.box("list", "#list")
        await t.begin()
        await t.wait(0.4)
        await t.click('#cats [data-v="Chords & Keys"]')
        await t.mark("keys")
        await t.wait(0.7)
        await t.click("#list .row:nth-of-type(1) [data-play]")
        await t.mark("p0")
        for k in range(3):  # a bar of 100 bpm each
            await t.wait(2.4)
            await t.key("ArrowDown")
            await t.mark(f"p{k + 1}")
        await t.wait(2.0)
        await t.click('#cats [data-v="Strings & Orchestral"]')
        await t.wait(0.6)
        await t.click("#list .row:nth-of-type(2) [data-play]")
        await t.mark("p4")
        await t.wait(2.6)
        await t.click('#cats [data-v="Pads & Atmospheres"]')
        await t.wait(0.6)
        await t.click("#list .row:nth-of-type(1) [data-play]")
        await t.mark("p5")
        await t.wait(3.0)
        return await t.end()


async def shot_goeswell(b):
    """A pad, what goes well with it, ⧉ plays the pair."""
    async with Take(b, "goeswell", DEMO, zoom=1.2) as t:
        await t.open()
        pg = t.page
        i = await pg.evaluate("S.findIndex(s=>s[F.id]==='e7a997')")  # Ketsa, Cello: a held string chord
        await t.begin()
        await t.wait(0.3)
        await t.click('#cats [data-v="Pads & Atmospheres"]')
        await t.wait(0.8)
        await t.click(f"#list .row[data-i='{i}'] [data-play]")
        await t.wait(0.3)
        await t.click(f"#list .row[data-i='{i}'] .name", dx=0.3)
        await t.mark("sel")
        await t.wait(3.0)
        await t.box("detail", "#detail")
        if await pg.locator('#detail [data-gcat="Chords & Keys"]').count():
            await t.click('#detail [data-gcat="Chords & Keys"]')
            await t.wait(1.2)
        pair = "#detail [data-pair]"
        if await pg.locator(pair).count():
            await t.click(pair, nth=0)
            await t.mark("pair")
        await t.wait(6.5)
        return await t.end()


async def shot_search(b):
    """Describe a sound: the list re-ranks by what it sounds like."""
    async with Take(b, "search", DEMO, zoom=1.2) as t:
        await t.open()
        await t.begin()
        await t.wait(0.3)
        await t.click("#sndbtn")
        await t.wait(0.4)
        await t.click("#search", dx=0.3)
        await t.page.keyboard.type("warm piano chords, melancholy, -drums", delay=55)
        await t.wait(0.3)
        await t.key("Enter")
        await t.mark("enter")
        await t.until("document.body.innerText.includes('sounds like “')", 120)
        await t.wait(0.8)
        await t.mark("results")
        await t.box("list", "#list")
        await t.click("#list .row:nth-of-type(4) [data-play]")  # Ketsa, Night Jazz: keys
        await t.mark("play")
        await t.wait(4.0)
        return await t.end()


async def shot_galaxy(b):
    """Galaxy: every sample of your library by sound (muted in the cut)."""
    async with Take(b, "galaxy", REAL, zoom=1.0) as t:
        await t.open()
        pg = t.page
        await pg.click("#tabG")
        await t.wait(4)
        cv = pg.locator("#list canvas").first
        bb = await cv.bounding_box()
        await t.box("map", "#list canvas")
        cx, cy = bb["x"] + bb["width"] * 0.5, bb["y"] + bb["height"] * 0.5
        await t.move(cx, cy, 0.01)
        await t.begin()
        await t.wait(0.6)
        await t.move(cx - bb["width"] * 0.12, cy - bb["height"] * 0.08, 1.0)
        for _ in range(9):  # zoom in around the pointer
            await pg.mouse.wheel(0, -120)
            await t.wait(0.12)
        await t.wait(0.6)
        await pg.mouse.down()
        await t.move(cx + bb["width"] * 0.05, cy + bb["height"] * 0.02, 1.4)
        await pg.mouse.up()
        await t.wait(0.4)
        for _ in range(5):
            await pg.mouse.wheel(0, -120)
            await t.wait(0.14)
        await t.move(cx + bb["width"] * 0.1, cy - bb["height"] * 0.05, 1.2)
        await t.wait(1.5)
        return await t.end(mute=True)


async def shot_taste(b):
    """★ and ✕ teach the taste model; 💡 why this? (your library: nothing is written, muted in the cut)."""
    async with Take(b, "taste", REAL) as t:
        await t.open()
        pg = t.page
        await t.until("TASTE.loaded", 120)
        await pg.click('#cats [data-v="Chords & Keys"]')
        await t.wait(1.0)
        await t.begin()
        await t.wait(0.4)
        await t.click("#list .row:nth-of-type(1) .name", dx=0.3)
        await t.wait(0.9)
        await t.click("#list .row:nth-of-type(1) .star", dur=0.5) if await pg.locator("#list .row:nth-of-type(1) .star").count() else await t.key("f")
        await t.mark("star")
        await t.wait(0.9)
        await t.click("#list .row:nth-of-type(2) .name", dx=0.3)
        await t.wait(0.8)
        await t.key("x")
        await t.mark("nope")
        await t.wait(0.9)
        await t.click("#list .row:nth-of-type(3) .name", dx=0.3)
        await t.wait(0.8)
        await t.click("#whybtn")
        await pg.wait_for_selector("#whybox b", timeout=60000)
        await t.mark("why")
        await t.box("detail", "#detail")
        await t.wait(4.0)
        return await t.end(mute=True)


async def shot_mining(b):
    """Processing: what the next mining run would take (your library, muted in the cut; nothing is started)."""
    async with Take(b, "mining", REAL) as t:
        await t.open()
        pg = t.page
        await pg.click("#tabP")
        await t.wait(3.5)
        await t.begin()
        await t.wait(0.5)
        await t.click("text=Most promising")
        await t.wait(0.6)
        await t.click("text=Preview")
        await t.mark("preview")
        await t.wait(4.0)
        await pg.mouse.wheel(0, 500)
        await t.wait(2.5)
        return await t.end(mute=True)


async def shot_sketch(b):
    """Sketchpad S2: every lane in one key and tempo, sections A and B."""
    async with Take(b, "sketch", DEMO, css=WIDE_SK) as t:
        await t.open()
        pg = t.page
        await pg.click("#tabK")
        await pg.wait_for_selector("[data-skopen]", timeout=30000)
        await t.wait(0.8)
        await t.begin()
        await t.wait(0.3)
        await t.click(f"[data-skopen='{S2}']")
        await t.until("SK.lanes.length&&SK.lanes.every(l=>l.state==='ok')&&SK.playing")
        await t.mark("play")
        await t.wait(0.6)
        await t.box("sk", "#sk")
        await t.move(*(await t.at("#sk", 0.45, 0.35)), 0.8)
        await t.wait(17.5)
        return await t.end()


async def shot_drumlane(b):
    """Sketch S1: the drum lane's pattern from hits of different songs, swing while it plays."""
    async with Take(b, "drumlane", DEMO, css=WIDE_SK) as t:
        await t.open()
        pg = t.page
        await pg.click("#tabK")
        await pg.wait_for_selector("[data-skopen]", timeout=30000)
        await t.wait(0.8)
        await t.begin()
        await t.click(f"[data-skopen='{S1}']")
        await t.until("SK.lanes.length&&SK.lanes.every(l=>l.state==='ok')&&SK.playing")
        await t.mark("play")
        await pg.evaluate("(()=>{const e=document.querySelector('[data-dswing]');e&&e.scrollIntoView({block:'center'})})()")
        await t.wait(0.5)
        await t.box("sk", "#sk")
        sw = await pg.locator("[data-dswing]").first.bounding_box()
        await t.wait(5.0)
        x0 = sw["x"] + sw["width"] * 0.12 / 0.6
        await t.move(x0, sw["y"] + sw["height"] / 2, 0.8)
        await t.mark("swing")
        await pg.mouse.down()
        await t.move(sw["x"] + sw["width"] * 0.3 / 0.6, sw["y"] + sw["height"] / 2, 1.2)
        await t.wait(2.2)
        await t.move(x0, sw["y"] + sw["height"] / 2, 1.0)
        await pg.mouse.up()
        await t.wait(1.0)
        if await pg.locator("[data-dfind]").count():
            await t.click("[data-dfind]")
            await t.mark("find")
        await t.wait(6.0)
        return await t.end()


async def shot_chords(b):
    """Chord suggestions for a keys loop, the keyboard following; then the loop as pads."""
    async with Take(b, "chords", DEMO) as t:
        await t.open()
        pg = t.page
        i = await pg.evaluate("S.findIndex(s=>s[F.id]==='da4b9e')")  # Ketsa, Soul Syrup: guitar chords, A minor
        await pg.evaluate(f"select({i},'list')")
        await t.wait(1.0)
        await t.begin()
        await t.wait(0.3)
        await t.click("#chordsopen")
        await pg.wait_for_selector(".chopt", timeout=60000)
        await pg.locator("#chordbox").scroll_into_view_if_needed()
        await t.wait(0.5)
        await t.box("chords", "#chordbox")
        await t.click("[data-chplay='0']")
        await t.mark("chords")
        await t.wait(8.0)
        await t.click("[data-chplay='0']")  # stop
        await t.wait(0.3)
        # pads from the Night Jazz organ (D minor): its hits sit on the 8th grid, a Gm bar then a D bar (picked by ear;
        # the guitar loop above has a chromatic slide that rubs when chopped)
        i = await pg.evaluate("S.findIndex(s=>s[F.id]==='38df4f')")
        await pg.evaluate(f"select({i},'list')")
        await t.wait(0.4)
        await t.click("#padsopen")
        await pg.wait_for_selector("#pads .pad", timeout=60000)
        await pg.locator("#pads").scroll_into_view_if_needed()
        await t.wait(0.5)
        await t.box("pads", "#pads")
        await t.mark("pads")
        beat = 60 / 114.58
        for k in "1.12.34.w.we.rs.1.12.34.w.we.r":
            if k != ".":
                await t.key(k)
            await t.wait(beat / 2)
        await t.wait(1.0)
        return await t.end()


def _mix_state(name):
    req = urllib.request.Request(DEMO + "api/stems/saved", data=json.dumps({"name": name}).encode(),
                                 headers={"Content-Type": "application/json"})
    return json.loads(urllib.request.urlopen(req).read())["mixes"][0]["state"]


async def _open_mix(t, name):
    pg = t.page
    await pg.click("#tabM")
    await pg.wait_for_selector("#mxload", timeout=60000)
    await t.wait(0.5)
    await pg.select_option("#mxload", label=name)
    await t.until("document.querySelectorAll('[data-sn]').length>=4")
    await t.until("document.querySelector('#mxplay')&&document.querySelector('#mxplay').classList.contains('on')", 60)


async def shot_mashup(b):
    """M5 dealt part by part: the keys, then each die deals the mix's own part for its track."""
    st = _mix_state(M5)
    parts = {"drums": st["snaps"][1]["slots"]["drums"], "bass": st["snaps"][1]["slots"]["bass"],
             "pad1": st["snaps"][3]["slots"]["pad1"]}
    async with Take(b, "mashup", DEMO, zoom=1.25) as t:
        async def deal(route, body):  # the die on an empty track deals the approved mix's part
            slot = (body or {}).get("slot")
            if slot in parts:
                p = {k: v for k, v in parts[slot].items() if k not in ("mute", "lock", "solo")}
                await route.fulfill(status=200, content_type="application/json", body=json.dumps({"part": p}))
                return True
        t.on(r"/api/stems/(pick|oneshot)$", deal)
        await t.open()
        await _open_mix(t, M5)
        await t.page.click("#mxplay")  # stopped while the shot starts
        await t.wait(1.0)
        await t.box("top", ".mxtop")
        await t.begin()
        await t.wait(0.3)
        await t.click("#mxplay")
        await t.mark("play")
        await t.wait(5.6)
        for slot in ("drums", "bass", "pad1"):
            await t.click(f"[data-mxroll='{slot}']")
            await t.mark("deal_" + slot)
            await t.until(f"(()=>{{const b=document.querySelector('[data-mxwave=\"{slot}\"]');return !!b}})()", 60)
            await t.wait(5.4)
        await t.box("mixer", ".mx")
        await t.wait(3.0)
        return await t.end()


async def shot_snaps(b):
    """M5's snapshots while it plays (each comes in on the next bar), then the play strip blending A into B."""
    async with Take(b, "snaps", DEMO, zoom=1.25) as t:
        await t.open()
        await _open_mix(t, M5)
        await t.page.click("#mxplay")
        await t.wait(1.0)
        await t.box("strip", "#snbar")
        await t.begin()
        await t.wait(0.3)
        await t.click("#mxplay")
        await t.mark("play")
        await t.wait(3.3)
        for k in (1, 2, 3):
            await t.click(f"[data-sn='{k}']")
            await t.mark(f"sn{k}")
            await t.wait(6.0)
        await t.click("#snplay")
        await t.mark("strip")
        await t.page.wait_for_selector("#pb", timeout=30000)
        await t.wait(0.8)
        await t.box("pb", "#pb")
        if not await t.page.evaluate("!!document.querySelector('#pbplay.on')"):
            await t.click("#pbplay")
        await t.mark("pbplay")
        await t.wait(3.0)
        m = await t.page.locator("#pbm").bounding_box()
        y = m["y"] + m["height"] / 2
        await t.move(m["x"] + 4, y, 0.6)
        await t.page.mouse.down()
        await t.mark("blend")
        await t.move(m["x"] + m["width"] - 4, y, 5.5)
        await t.page.mouse.up()
        await t.wait(3.5)
        return await t.end()


async def shot_export(b):
    """⇩ Ableton: the Live set is written (its folder listed afterwards in the cut)."""
    async with Take(b, "export", DEMO, zoom=1.25) as t:
        async def ask(route, body):  # the save dialog: the usual place
            await route.fulfill(status=200, content_type="application/json", body=json.dumps({"to": ""}))
            return True

        async def export(route, body):  # written for real (into the demo's export folder), but not shown in Finder
            body["reveal"] = False
            body.pop("to", None)
            resp = await route.fetch(post_data=json.dumps(body))
            data = await resp.json()
            (WORK / "export.json").write_text(json.dumps(data, indent=1))
            await route.fulfill(response=resp, body=json.dumps(data))
            return True
        t.on(r"/api/stems/exportas$", ask)
        t.on(r"/api/stems/export$", export)
        await t.open()
        await _open_mix(t, M5)
        await t.page.click("[data-sn='3']")
        await t.wait(4)
        await t.box("top", ".mxtop")
        await t.begin()
        await t.wait(0.5)
        await t.click("#mxexport")                 # ⇩ Ableton…: the export's options, then its save
        await t.page.wait_for_selector("#mxexgo")
        await t.click("#mxexgo")
        await t.mark("click")
        await t.page.wait_for_selector("#toast:not([hidden])", timeout=180000)
        await t.mark("done")
        await t.box("toast", "#toast")
        await t.wait(5.0)
        return await t.end()


async def shot_scout(b):
    async with Take(b, "scout", REAL, zoom=1.15) as t:
        await t.open()
        await t.page.click("#tabY")
        await t.wait(4)
        await t.begin()
        await t.wait(0.5)
        await t.move(W * 0.5, H * 0.45, 1.2)
        await t.page.mouse.wheel(0, 300)
        await t.wait(2.5)
        return await t.end(mute=True)


async def shot_fits(b):
    async with Take(b, "fits", REAL) as t:
        await t.open()
        await t.begin()
        await t.wait(0.4)
        await t.click("#mybtn")
        await t.wait(3.0)
        return await t.end(mute=True)


async def shot_edits(b):
    """✨ suggest edits, opened on a sample of your library (nothing is rendered or rated)."""
    async with Take(b, "edits", REAL) as t:
        await t.open()
        await t.until("TASTE.loaded", 120)
        await t.page.click('#cats [data-v="Vocals"]')
        await t.wait(1)
        await t.begin()
        await t.click("#list .row:nth-of-type(2) .name", dx=0.3)
        await t.wait(1.0)
        if await t.page.locator("#sgbtn").count():
            await t.box("detail", "#detail")
            x, y = await t.at("#sgbtn")
            await t.move(x, y, 0.8)
        await t.wait(2.0)
        return await t.end(mute=True)


async def shot_tastepage(b):
    async with Take(b, "tastepage", REAL, zoom=1.25) as t:
        await t.open()
        await t.page.click("#tabT")
        await t.wait(4)
        await t.begin()
        await t.wait(0.5)
        await t.move(W * 0.35, H * 0.4, 1.0)
        await t.wait(2.0)
        return await t.end(mute=True)


async def shot_sync(b):
    """The sync check: a tone and a white square triggered together by one click in the page."""
    async with Take(b, "sync", DEMO) as t:
        await t.open()
        await t.page.evaluate("""()=>{const d=document.createElement('div');d.id='flash';
          d.style.cssText='position:fixed;left:0;top:0;width:220px;height:220px;background:#000;z-index:2147483646';
          document.documentElement.appendChild(d);
          addEventListener('mousedown',()=>{d.style.background=d.style.background==='rgb(255, 255, 255)'?'#000':'#fff';
            const o=AC.createOscillator(),g=AC.createGain();o.frequency.value=880;o.connect(g);g.connect(AC.destination);
            g.gain.setValueAtTime(0.5,AC.currentTime);g.gain.setValueAtTime(0,AC.currentTime+0.08);o.start();o.stop(AC.currentTime+0.1)},true)}""")
        await t.begin()
        for gap in (0.6, 1.3, 0.7, 1.1, 0.9, 1.5, 0.8, 1.0, 0.65, 1.2, 0.75, 1.05, 0.95, 1.4, 0.85, 1.15):
            await t.wait(gap)
            await t.page.mouse.down(); await t.page.mouse.up()
        await t.wait(1.0)
        return await t.end()


SHOTS = [shot_cold, shot_browse, shot_goeswell, shot_search, shot_galaxy, shot_taste, shot_mining, shot_sketch,
         shot_drumlane, shot_chords, shot_mashup, shot_snaps, shot_export, shot_scout, shot_fits, shot_edits,
         shot_tastepage]


def demo_server():
    """The demo library's own server, if it isn't running yet: returns the process to stop afterwards."""
    try:
        urllib.request.urlopen(DEMO + "api/libroot", timeout=3)
        return None
    except Exception:
        pass
    env = dict(os.environ)
    for line in DEMO_ENV.read_text().splitlines():
        m = re.match(r"export (\w+)=(.*)", line.strip())
        if m:
            env[m[1]] = m[2]
    port = urlparse(DEMO).port
    p = subprocess.Popen([str(ROOT / ".venv/bin/python"), "-m", "digitalcrate", "serve", "--no-browser", "--port", str(port)],
                         env=env, cwd=ROOT, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    for _ in range(60):
        time.sleep(1)
        try:
            root = json.loads(urllib.request.urlopen(DEMO + "api/libroot", timeout=3).read())["root"]
            assert root == env["DIGITALCRATE_LIBRARY"], root
            return p
        except AssertionError:
            p.terminate(); raise
        except Exception:
            pass
    p.terminate()
    raise RuntimeError("the demo server didn't start")


async def record(only):
    from playwright.async_api import async_playwright
    async with async_playwright() as p:
        b = await p.chromium.launch(args=["--autoplay-policy=no-user-gesture-required", "--mute-audio"])
        for f in (SHOTS if not only else [g for g in SHOTS + [shot_sync] if g.__name__[5:] in only]):
            print(f"recording {f.__name__[5:]}")
            try:
                await f(b)
            except Exception as e:  # the others still get recorded; this one says why it failed
                print(f"  {f.__name__[5:]} FAILED: {str(e)[:300]}")
        await b.close()


# ---------------------------------------------------------------------------------------------- the cut

async def html_png(html, path, transparent=True, size=(W, H)):
    from playwright.async_api import async_playwright
    async with async_playwright() as p:
        b = await p.chromium.launch()
        pg = await (await b.new_context(viewport={"width": size[0], "height": size[1]})).new_page()
        f = WORK / "card.html"
        f.write_text(html)
        await pg.goto(f.as_uri())
        await pg.wait_for_timeout(300)
        await pg.screenshot(path=str(path), omit_background=transparent)
        await b.close()


def caption_png(text, path):
    from html import escape
    html = (ASSETS / "caption.html").read_text().replace("__TEXT__", escape(text))
    asyncio.run(html_png(html, path))


def ease(u):
    u = min(1.0, max(0.0, u))
    return u * u * (3 - 2 * u)


class Frames:
    """A clip's frames, decoded in order from a start time."""

    def __init__(self, path, t0):
        self.p = subprocess.Popen(["ffmpeg", "-loglevel", "error", "-ss", f"{max(0, t0):.3f}", "-i", str(path), "-f", "rawvideo",
                                   "-pix_fmt", "rgb24", "-"], stdout=subprocess.PIPE)
        self.last = None

    def next(self):
        b = self.p.stdout.read(W * H * 3)
        if len(b) == W * H * 3:
            self.last = np.frombuffer(b, np.uint8).reshape(H, W, 3)
        return self.last if self.last is not None else np.zeros((H, W, 3), np.uint8)

    def close(self):
        self.p.kill()


def rect_at(keys, t):
    """keys: [(t, (cx, cy, w))...] in source pixels; eased between keyframes."""
    if not keys:
        return None
    if t <= keys[0][0]:
        return keys[0][1]
    for (ta, ra), (tb, rb) in zip(keys, keys[1:]):
        if t <= tb:
            u = ease((t - ta) / max(1e-6, tb - ta))
            return tuple(a + (b - a) * u for a, b in zip(ra, rb))
    return keys[-1][1]


def crop(img, r):
    from PIL import Image
    if r is None:
        return img
    cx, cy, w = r
    w = min(W, max(320, w)); h = w * H / W
    x0 = min(max(0, cx - w / 2), W - w); y0 = min(max(0, cy - h / 2), H - h)
    if abs(w - W) < 1:
        return img
    im = Image.fromarray(img).resize((W, H), Image.LANCZOS, box=(x0, y0, x0 + w, y0 + h))
    return np.asarray(im)


def fit_box(box, pad=1.08, minw=900):
    """A 16:9 view (cx, cy, w) holding a box [x, y, w, h] (page pixels)."""
    x, y, w, h = box
    vw = max(w * pad, h * pad * W / H, minw)
    return (x + w / 2, y + h / 2, min(W, vw))


FULL = (W / 2, H / 2, W)


def loudness(x, sr=SR):
    """Integrated loudness (ITU-R BS.1770-4, gated), LUFS."""
    from scipy.signal import lfilter
    b1, a1 = [1.53512485958697, -2.69169618940638, 1.19839281085285], [1.0, -1.69065929318241, 0.73248077421585]
    b2, a2 = [1.0, -2.0, 1.0], [1.0, -1.99004745483398, 0.99007225036621]
    y = lfilter(b2, a2, lfilter(b1, a1, x, axis=0), axis=0)
    n, hop = int(0.4 * sr), int(0.1 * sr)
    z = np.array([(y[i:i + n] ** 2).mean(0).sum() for i in range(0, len(y) - n, hop)])
    lk = -0.691 + 10 * np.log10(z + 1e-12)
    z1 = z[lk > -70]
    rel = -0.691 + 10 * np.log10(z1.mean()) - 10
    z2 = z1[-0.691 + 10 * np.log10(z1 + 1e-12) > rel]
    return -0.691 + 10 * np.log10(z2.mean())


def true_peak(x):
    from scipy.signal import resample_poly
    return 20 * np.log10(np.abs(resample_poly(x, 4, 1, axis=0)).max() + 1e-12)


def limit(x, ceiling_db=-1.3, sr=SR):
    """A look-ahead peak limiter on the 4x-oversampled peaks: gain only comes down where a true peak would pass."""
    from scipy.signal import resample_poly
    from scipy.ndimage import maximum_filter1d, uniform_filter1d
    c = 10 ** (ceiling_db / 20)
    pk = np.abs(resample_poly(x, 4, 1, axis=0)).max(1).reshape(-1, 4).max(1)[:len(x)]
    pk = np.pad(pk, (0, len(x) - len(pk)))
    g = np.minimum(1.0, c / np.maximum(pk, 1e-9))
    la = int(0.004 * sr)
    g = -maximum_filter1d(-g, size=2 * la + 1)  # the lowest gain around each sample (look-ahead and hold)
    g = uniform_filter1d(g, size=la)  # smooth the attack
    rel = np.exp(-1 / (0.08 * sr))  # release
    out = np.empty_like(g); v = 1.0
    for i, gi in enumerate(g):
        v = gi if gi < v else gi + (v - gi) * rel
        out[i] = v
    return x * out[:, None]


def place(dst, src, at, gain=1.0, fin=0.0, fout=0.0):
    """Add src into dst at sample index `at`, with equal-power fades in and out (seconds)."""
    n = len(src)
    env = np.ones(n, np.float32)
    if fin > 0:
        k = min(n, int(fin * SR)); env[:k] *= np.sin(np.linspace(0, np.pi / 2, k)) ** 1
    if fout > 0:
        k = min(n, int(fout * SR)); env[n - k:] *= np.cos(np.linspace(0, np.pi / 2, k)) ** 1
    j0, j1 = max(0, at), min(len(dst), at + n)
    if j1 > j0:
        dst[j0:j1] += (src * (env * gain)[:, None])[j0 - at:j1 - at]


def clip_audio(name, t0, dur):
    a, sr = sf.read(CLIPS / f"{name}.wav", dtype="float32")
    i0 = int(t0 * SR)
    seg = a[max(0, i0):i0 + int(dur * SR)]
    if i0 < 0:
        seg = np.concatenate([np.zeros((-i0, 2), np.float32), seg])
    return np.pad(seg, ((0, int(dur * SR) - len(seg)), (0, 0)))


def bed_audio(src, pos, dur, loop_from):
    """`dur` seconds of a bed WAV from `pos`, wrapping back to `loop_from` at its end (with a short crossfade)."""
    a, sr = sf.read(src, dtype="float32")
    if sr != SR:
        from scipy.signal import resample_poly
        a = resample_poly(a, SR, sr, axis=0).astype(np.float32)
    out, at, p = np.zeros((int(dur * SR), 2), np.float32), 0, int(pos * SR)
    end = len(a) - int(0.05 * SR)
    while at < len(out):
        take = min(len(out) - at, end - p)
        x = a[p:p + take].copy()
        k = min(len(x), int(0.01 * SR))
        if at:
            x[:k] *= np.linspace(0, 1, k)[:, None]
        out[at:at + take] += x
        at += take; p = int(loop_from * SR)
    return out


def render(segs, out_mp4, out_wav):
    """segs: dicts with dur, xf (crossfade into the next), and one of clip (+src, zoom), card (a PNG) or gen (t -> frame);
    cap (a caption), overlays [(png, t0, t1)], audio ('app' with gain dB), bed ('m2'/'m3' with bed_db)."""
    from PIL import Image
    t = 0.0
    for sg in segs:
        sg["start"] = t
        t += sg["dur"] - sg.get("xf", 0)
    total = segs[-1]["start"] + segs[-1]["dur"]
    nfr = int(round(total * FPS))

    # --- sound
    mix = np.zeros((int(total * SR) + SR, 2), np.float32)
    for k, sg in enumerate(segs):
        xin = segs[k - 1].get("xf", 0) if k else 0
        if sg.get("audio") == "app":
            a = clip_audio(sg["clip"], sg["src"] - sg.get("pre", 0), sg["dur"] + sg.get("pre", 0) + sg.get("post", 0))
            place(mix, a, int((sg["start"] - sg.get("pre", 0)) * SR), 10 ** (sg.get("gain", 0) / 20),
                  fin=max(xin, sg.get("pre", 0), 0.02), fout=max(sg.get("xf", 0), sg.get("post", 0), 0.02))
    # the bed: regions of consecutive segments on one bed, each continuing where that bed left off, on its bars
    cursor = {}
    k = 0
    while k < len(segs):
        bed = segs[k].get("bed")
        if not bed:
            k += 1; continue
        j = k
        while j + 1 < len(segs) and segs[j + 1].get("bed") == bed:
            j += 1
        t0, t1 = segs[k]["start"], segs[j]["start"] + segs[j]["dur"]
        info = BEDS[bed]
        pos = cursor.get(bed, info["start"])
        pre, post = 0.35, (segs[j].get("tail", 0.6))
        a = bed_audio(BED / info["file"], max(0, pos - pre), t1 - t0 + pre + post, info["loop"])
        env = np.zeros(len(a), np.float32)
        for q in range(k, j + 1):  # each segment's own bed level, eased over half a second
            g = 10 ** (segs[q].get("bed_db", 0) / 20)
            i0 = int((segs[q]["start"] - t0 + pre) * SR)
            env[i0:] = g
        from scipy.ndimage import uniform_filter1d
        env = uniform_filter1d(env, int(0.5 * SR))
        place(mix, a * env[:, None] * 10 ** (info.get("db", 0) / 20), int((t0 - pre) * SR), 1.0, fin=pre, fout=post)
        bar = 240 / info["bpm"]
        cursor[bed] = pos + np.ceil((t1 - t0) / bar) * bar
        if cursor[bed] + 2 * bar > info["len"]:
            cursor[bed] = info["loop"]
        k = j + 1
    mix = mix[:int(total * SR)]
    sf.write(WORK / "mix_raw.wav", mix, SR, subtype="FLOAT")
    lu = loudness(mix)
    mix = mix * 10 ** ((-14 - lu) / 20)
    for _ in range(3):
        mix = limit(mix, CEIL)
        lu = loudness(mix)
        if abs(lu + 14) < 0.15:
            break
        mix = mix * 10 ** ((-14 - lu) / 20)
    mix = limit(mix, CEIL)
    print(f"  sound: {loudness(mix):.2f} LUFS, true peak {true_peak(mix):.2f} dBTP")
    sf.write(out_wav, mix, SR, subtype="PCM_24")

    # --- picture
    caps = {}
    for k, sg in enumerate(segs):
        if sg.get("cap"):
            f = WORK / f"cap_{k:02d}.png"
            caption_png(sg["cap"], f)
            im = np.asarray(Image.open(f).convert("RGBA")).astype(np.float32) / 255
            rows = np.flatnonzero(im[:, :, 3].max(1) > 0)
            caps[k] = (im[rows[0]:rows[-1] + 1], rows[0])
    ovl = {}
    for k, sg in enumerate(segs):
        for o in sg.get("overlays", []):
            im = np.asarray(Image.open(o[0]).convert("RGBA")).astype(np.float32) / 255
            ovl.setdefault(k, []).append((im, o[1], o[2]))
    cards = {}
    enc = subprocess.Popen(["ffmpeg", "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}",
                            "-r", str(FPS), "-i", "-", "-i", str(out_wav), "-c:v", "libx264", "-preset", "slow", "-crf", "16",
                            "-profile:v", "high", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k", "-movflags",
                            "+faststart", "-shortest", str(out_mp4)], stdin=subprocess.PIPE)
    dec = {}

    def comp(base, im, y0, a):
        h = im.shape[0]
        region = base[y0:y0 + h].astype(np.float32) / 255
        al = im[:, :, 3:4] * a
        base[y0:y0 + h] = ((region * (1 - al) + im[:, :, :3] * al) * 255 + 0.5).astype(np.uint8)

    def frame(k, tl):
        sg = segs[k]
        if "gen" in sg:
            img = sg["gen"](tl)
        elif "clip" in sg:
            if k not in dec:
                dec[k] = Frames(CLIPS / f"{sg['clip']}.mp4", sg["src"])
            img = crop(dec[k].next(), rect_at(sg.get("zoom", []), tl))
        elif "card" in sg:
            if k not in cards:
                cards[k] = np.asarray(Image.open(sg["card"]).convert("RGB"))
            img = cards[k]
        img = np.array(img, copy=True)
        for im, a0, a1 in ovl.get(k, []):
            a = min(ease((tl - a0) / 0.35), ease((a1 - tl) / 0.35))
            if a > 0:
                comp(img, im, 0, a)
        if k in caps:
            c0 = sg.get("cap_at", 0.5); c1 = sg.get("cap_end", sg["dur"] - sg.get("xf", 0) - 0.3)
            a = min(ease((tl - c0) / 0.4), ease((c1 - tl) / 0.4))
            if a > 0:
                comp(img, caps[k][0], caps[k][1], a)
        return img

    for f in range(nfr):
        t = f / FPS
        act = [k for k, sg in enumerate(segs) if sg["start"] <= t < sg["start"] + sg["dur"]]
        if not act:
            act = [len(segs) - 1]
        if len(act) == 1:
            img = frame(act[0], t - segs[act[0]]["start"])
        else:
            a, b2 = act[0], act[-1]
            u = ease((t - segs[b2]["start"]) / max(1e-6, segs[a].get("xf", 0)))
            fa, fb = frame(a, t - segs[a]["start"]), frame(b2, t - segs[b2]["start"])
            img = (fa.astype(np.float32) * (1 - u) + fb.astype(np.float32) * u + 0.5).astype(np.uint8)
        for k in list(dec):
            if t > segs[k]["start"] + segs[k]["dur"]:
                dec.pop(k).close()
        enc.stdin.write(np.ascontiguousarray(img).tobytes())
        if f % 300 == 0:
            print(f"  picture {t:.0f}/{total:.0f} s")
    enc.stdin.close(); enc.wait()
    return total


def waveform_gen(wav, t_audio0, span=7.0):
    """Black, and the phrase's waveform drawing in as it plays: bars to the left of the playhead, in the app's colours.
    t_audio0: where the phrase starts in the segment's time."""
    from PIL import Image, ImageDraw
    a, sr = sf.read(wav, dtype="float32")
    a = a.mean(1) if a.ndim > 1 else a
    nb, x0, x1, yc, hmax = 150, 210, W - 210, H / 2, 300
    step = span / nb
    pk = np.array([np.abs(a[int(k * step * sr):int((k + 1) * step * sr)]).max(initial=0) for k in range(nb)])
    pk = (pk / (pk.max() + 1e-9)) ** 0.8
    bw = (x1 - x0) / nb

    def gen(t):
        im = Image.new("RGB", (W, H), (8, 9, 11))
        d = ImageDraw.Draw(im)
        pos = (t - t_audio0) / step
        for k in range(nb):
            if k > pos:
                break
            fresh = min(1.0, max(0.0, pos - k) / 6)  # a bar grows in as the playhead passes it
            h = max(2, pk[k] * hmax * (0.35 + 0.65 * ease(fresh)))
            col = (224, 164, 88) if pos - k < 1.5 else (127, 176, 201)
            x = x0 + k * bw
            d.rounded_rectangle([x + 1.5, yc - h, x + bw - 1.5, yc + h], radius=2, fill=col)
        return np.asarray(im)
    return gen


def card_png(kind, path, credits=""):
    import html as H_
    icon = (ROOT / "digitalcrate/static/icon.png").as_uri()
    if kind == "title":
        html = (ASSETS / "title.html").read_text().replace("__ICON__", icon).replace(
            "__SUB__", "Mines samples from your music, finds what samples fit together, and helps you build sets to export to DAWs.")
    else:
        readme = (ROOT / "README.md").read_text()
        inst = re.search(r"^curl -fsSL .*install\.sh \| bash$", readme, re.M).group(0)
        url = re.search(r"github\.com/[\w-]+/DigitalCrate", readme).group(0)
        n = credits.count("<div")
        html = ((ASSETS / "endcard.html").read_text().replace("__ICON__", icon).replace("__URL__", H_.escape(url))
                .replace("__INSTALL__", H_.escape(inst)).replace("__CREDITS__", credits)
                .replace("__CRSIZE__", "22" if n <= 9 else "20" if n <= 12 else "17"))
    asyncio.run(html_png(html, path, transparent=False))


def files_png(path):
    """What the export wrote: its folder, listed (from the export's own answer and the disk)."""
    import html as H_
    r = json.loads((WORK / "export.json").read_text())
    dest = Path(r["dest"])
    items = []
    for f in sorted(dest.iterdir()):
        if f.name.startswith("."):
            continue
        if f.is_dir():
            n = len([x for x in f.rglob("*") if x.is_file()])
            items.append(("📁", f.name, f"{n} files"))
        else:
            items.append(("🎛" if f.suffix == ".als" else "📄", f.name, f"{f.stat().st_size / 1e3:.0f} KB"))
    rows = "".join(f'<div class="it"><span class="ic">{i}</span><span class="n">{H_.escape(n)}</span><span class="m">{m}</span></div>'
                   for i, n, m in items[:9])
    html = (ASSETS / "files.html").read_text().replace("__FOLDER__", H_.escape(dest.name)).replace("__ITEMS__", rows)
    asyncio.run(html_png(html, path))


BEDS = {  # the approved mixes, as the audition scripts rendered them (normalized to -16 LUFS)
    "m2": dict(file="m2.wav", bpm=100, start=0.0, loop=9.6, len=38.4, db=0),   # Trailer M2 · Night Jazz keys on Funk Trunk
    "m3": dict(file="m3.wav", bpm=120, start=8.0, loop=8.0, len=32.0, db=0),   # Trailer M3 · Jazz For The Soul keys on Brazilian Sunsets
}
BED_SONGS = {"m2": ["Night Jazz", "Funk Trunk"], "m3": ["Jazz For The Soul", "Brazilian Sunsets"]}
CREDITS_MD = Path("/Volumes/X9/DigitalCrateDemo/CREDITS.md")


def credits_html(used_titles):
    """One line for each track heard, in the wording CREDITS.md gives for its license."""
    import html as H_
    lines = []
    for row in CREDITS_MD.read_text().splitlines():
        cells = [c.strip() for c in row.strip().strip("|").split("|")]
        if len(cells) < 4 or cells[0] in ("Artist", "---") or set(cells[0]) <= set("-"):
            continue
        title = cells[1]
        key = re.sub(r"[^a-z0-9]", "", title.lower())
        if any(re.sub(r"[^a-z0-9]", "", u.lower()) in key for u in used_titles):
            lines.append(cells[-1])
    return "".join(f"<div>{H_.escape(x)}</div>" for x in lines), len(lines)


def heard_titles(names):
    """The songs heard in the demo clips (from the files the page fetched, and the stems of the mixes)."""
    out = set()
    for n in names:
        f = CLIPS / f"{n}.json"
        if not f.exists():
            continue
        m = json.loads(f.read_text())
        if m["base"] != DEMO:
            continue
        for path in m["heard"]:
            mm = re.search(r"_([A-Za-z0-9]+)-([A-Za-z0-9.-]+)_\d+m\d+s_[0-9a-f]{6}\.wav$", path)
            if mm:
                out.add(mm.group(2).replace("-", ""))
    return out


def push(box, dur, minw=900, amount=0.55, pad=1.08):
    """A gentle zoom over the whole segment: from part way in to the box."""
    tight = fit_box(box, pad, minw)
    mid = tuple(a + (b - a) * amount for a, b in zip(FULL, tight))
    return [(0.0, mid), (dur, tight)]


def edit():
    clips = {p.stem: json.loads(p.read_text()) for p in CLIPS.glob("*.json")}
    box = lambda c, b: clips[c]["boxes"][b]
    mk = lambda c, m: clips[c]["marks"][m]
    title, end = WORK / "title.png", WORK / "end.png"
    card_png("title", title)
    files = WORK / "files.png"
    files_png(files)
    demo = [c for c in clips if clips[c]["base"] == DEMO and c != "sync"]
    songs = heard_titles(demo) | {"SoulSyrup", "DawnFaded", "Cello", "BrazilianSunsets", "Enthusiast", "SoulSync"}
    songs |= {re.sub(" ", "", x) for v in BED_SONGS.values() for x in v}
    # file names squash titles ("NocturneOp.9No.2", "PeerGyntSuiteNo.1Op.46I.Morning"): match by the first word or two
    titles = set()
    for row in CREDITS_MD.read_text().splitlines():
        cells = [c.strip() for c in row.strip().strip("|").split("|")]
        if len(cells) >= 4 and cells[1] and cells[0] not in ("Artist",) and not set(cells[0]) <= set("-"):
            sq = re.sub(r"[^a-z0-9]", "", cells[1].lower())
            if any(re.sub(r"[^a-z0-9]", "", x.lower())[:10] in sq or sq[:10] in re.sub(r"[^a-z0-9]", "", x.lower())
                   for x in songs):
                titles.add(cells[1])
    cr, n = credits_html(titles)
    print(f"  credits: {n} tracks: {', '.join(sorted(titles))}")
    card_png("end", end, cr)
    cold_wav = next(Path(DEMO_LIB).rglob("*_5ac8d4.wav"))
    cold_on = mk("cold", "play") + 0.12  # the phrase starts (the click, then the preview's first sample)
    a, _ = sf.read(CLIPS / "cold.wav")
    hit = np.flatnonzero(np.abs(a[int(mk("cold", "play") * SR):]).max(1) > 0.02)
    cold_on = mk("cold", "play") + (hit[0] / SR if len(hit) else 0.1)
    p0 = cold_on - 0.4

    S = []  # the timeline
    S.append(dict(gen=waveform_gen(cold_wav, 0.4), dur=6.4, xf=0.5, clip="cold", src=p0, audio="app"))
    S[-1]["gen_only"] = True
    S.append(dict(clip="cold", src=p0 + 5.9, dur=4.2, xf=0.9, audio="app", post=1.0,
                  zoom=[(0, (1240, 420, 1500)), (4.2, (1240, 400, 1380))]))
    S.append(dict(card=str(title), dur=7.2, xf=0.6, bed="m2"))
    S.append(dict(clip="mining", src=0.4, dur=9.6, xf=0.5, bed="m2", cap="DigitalCrate scans music for clean moments to sample and arranges samples by type.",
                  zoom=[(0, (960, 560, 1820)), (9.6, (900, 600, 1560))], tail=0.8))
    cap_b = "Vocals, pads, chords, textures, drums. Tagged by key, tempo and mood."
    # (the second preview starts with two quiet seconds: cut past them)
    S.append(dict(clip="browse", src=mk("browse", "p0") - 0.6, dur=3.3, xf=0.25, audio="app", cap=cap_b, cap_end=99,
                  zoom=[(0, (900, 480, 1700)), (3.3, (870, 472, 1620))]))
    S.append(dict(clip="browse", src=mk("browse", "p1") + 2.1, dur=mk("browse", "p3") + 2.3 - mk("browse", "p1") - 2.1, xf=0.3,
                  audio="app", cap=cap_b, cap_at=-1, zoom=[(0, (870, 472, 1620)), (7.0, (820, 460, 1500))]))
    # (starts on the pad itself: the half second before it is the end of the loud strings preview, cut off hard)
    S.append(dict(clip="browse", src=mk("browse", "p5") - 0.05, dur=3.4, xf=0.3, audio="app", zoom=[(0, (820, 460, 1500)), (3.4, (800, 450, 1460))]))
    S.append(dict(clip="goeswell", src=mk("goeswell", "sel") + 0.4, dur=10.0, xf=0.5, audio="app",
                  cap="Helps you find samples that fit by key, tempo, and sound.", zoom=push(box("goeswell", "detail"), 10.0, 1300)))
    cap_s = "Search for samples by description."
    ps_ = mk("search", "play")  # the bed carries the typing; the result's own sound takes over when it plays
    S.append(dict(clip="search", src=2.4, dur=ps_ - 0.3 - 2.4, xf=0.0, bed="m2", bed_db=-3, tail=0.5, cap=cap_s, cap_end=99,
                  zoom=[(0, (1000, 420, 1700)), (ps_ - 2.7, (930, 450, 1560))]))
    S.append(dict(clip="search", src=ps_ - 0.3, dur=4.0, xf=0.5, audio="app", pre=0.05, post=0.5, cap=cap_s, cap_at=-1,
                  zoom=[(0, (930, 450, 1560)), (4.0, (900, 460, 1500))]))
    S.append(dict(clip="galaxy", src=0.4, dur=9.6, xf=0.5, bed="m2", zoom=push(box("galaxy", "map"), 9.6, 1200, 0.4),
                  cap="Samples are organized on a map by sound and type."))
    S.append(dict(clip="taste", src=1.6, dur=11.0, xf=0.6, bed="m2", tail=0.8, cap="Your preferences are learned to help make better sample suggestions.",
                  zoom=[(0, (1000, 540, 1800)), (6.0, (1000, 540, 1800)), (11.0, fit_box(box("taste", "detail"), 1.05, 1250))]))
    S.append(dict(clip="sketch", src=mk("sketch", "play") - 0.5, dur=17.0, xf=0.5, audio="app", pre=0.0,
                  cap="The sketchpad lets you arrange samples aligned by key and tempo.", zoom=push(box("sketch", "sk"), 17.0, 1300, 0.5)))
    S.append(dict(clip="drumlane", src=mk("drumlane", "play") + 3.5, dur=15.0, xf=0.5, audio="app",
                  cap="Drum rack construction from songs.", zoom=push(box("drumlane", "sk"), 15.0, 1300, 0.6)))
    S.append(dict(clip="chords", src=mk("chords", "chords") - 0.4, dur=8.6, xf=0.4, audio="app", cap="Chord progressions are suggested for a given sample.",
                  zoom=push(box("chords", "chords"), 8.6, 1250, 0.6)))
    S.append(dict(clip="chords", src=mk("chords", "pads") - 0.2, dur=8.4, xf=0.6, audio="app", cap="Any sample can be turned into playable pads.",
                  zoom=push(box("chords", "pads"), 8.4, 1250, 0.6)))
    bar = 3.0  # Mashup: 80 bpm; the cuts inside it fall on its bars
    pm = mk("mashup", "play")
    S.append(dict(clip="mashup", src=pm - 0.25, dur=12.25, xf=0.0, audio="app", pre=0.3,
                  cap="Stems from different songs, on one tempo and in one key.", zoom=[(0, FULL), (12.25, (946, 532, 1892))]))
    S.append(dict(clip="mashup", src=pm + 12.0, dur=12.0, xf=0.4, audio="app", cap="Find randomly selected samples that fit what's playing.",
                  zoom=[(0, (946, 532, 1892)), (12.0, (942, 528, 1884))]))
    ps = mk("snaps", "play")
    S.append(dict(clip="snaps", src=ps + 3 * bar - 0.2, dur=5 * bar, xf=0.4, audio="app",
                  cap="Snapshots allow variations in a mashup that can be played in succession.", zoom=[(0, (942, 528, 1884)), (15, FULL)]))
    S.append(dict(clip="snaps", src=ps + 10 * bar - 0.2, dur=3 * bar + 1.2, xf=0.5, audio="app",
                  cap="The play strip blends one snapshot into the next.", zoom=[(0, (960, 400, 1880)), (10.2, (960, 380, 1820))]))
    pe = mk("export", "click")
    S.append(dict(clip="export", src=pe - 0.9, dur=3.4, xf=0.3, audio="app", cap="Sets can be exported to Ableton Live sets to be further edited.",
                  cap_end=99, zoom=[(0, FULL), (3.4, (1240, 330, 1300))]))
    S.append(dict(clip="export", src=mk("export", "done") - 0.4, dur=6.0, xf=0.6, audio="app", post=0.8, cap="Sets can be exported to Ableton Live sets to be further edited.",
                  cap_at=-1, zoom=[(0, (1000, 600, 1900)), (6, (1000, 600, 1900))], overlays=[(str(files), 1.2, 6.5)]))
    mont = "Plus: Scout, Fits my track, suggested edits, the taste model."
    for k, (c, src) in enumerate([("scout", 0.9), ("fits", 1.0), ("edits", 1.2), ("tastepage", 1.0)]):
        S.append(dict(clip=c, src=src, dur=2.4, xf=0.4, bed="m3", cap=mont, cap_at=0.4 if k == 0 else -1,
                      cap_end=99 if k < 3 else 1.7, tail=0.6, zoom=[(0, (960, 540, 1920)), (2.4, (960, 540, 1800))]))
    S.append(dict(card=str(end), dur=15.0, xf=0.0, bed="m2", tail=2.5))
    total = render(S, OUT / f"{NAME}.mp4", WORK / "mix.wav")
    # the timeline, for NOTES
    rows = []
    for sg in S:
        rows.append(dict(at=round(sg["start"], 2), dur=sg["dur"], what=sg.get("clip") if not sg.get("gen_only") else "cold (waveform)",
                         card=Path(sg["card"]).stem if "card" in sg else None, src=round(sg.get("src", 0), 2), sound="app" if sg.get("audio") else sg.get("bed"),
                         caption=sg.get("cap")))
    (OUT / "shots.json").write_text(json.dumps(rows, indent=1, ensure_ascii=False))
    print(f"  {NAME}.mp4: {total:.1f} s")
    small()
    poster()
    for f in (f"{NAME}.mp4", f"{NAME}_small.mp4"):
        r = subprocess.run(["ffmpeg", "-hide_banner", "-nostats", "-i", str(OUT / f), "-af", "ebur128=peak=true", "-f", "null", "-"],
                           capture_output=True, text=True).stderr
        i, tp = re.findall(r"I:\s+(-?[\d.]+) LUFS", r)[-1], re.findall(r"Peak:\s+(-?[\d.]+) dBFS", r)[-1]
        print(f"  {f}: {i} LUFS integrated, true peak {tp} dBTP")


def small(limit_mb=9.6):
    src, out = OUT / f"{NAME}.mp4", OUT / f"{NAME}_small.mp4"
    dur = float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(src)],
                               capture_output=True, text=True).stdout)
    abr = 128
    vbr = int(limit_mb * 8e3 / dur - abr - 6)
    common = ["-vf", "scale=1280:720:flags=lanczos", "-c:v", "libx264", "-preset", "slow", "-b:v", f"{vbr}k", "-maxrate",
              f"{vbr * 3}k", "-bufsize", f"{vbr * 4}k", "-pix_fmt", "yuv420p", "-tune", "stillimage"]
    log = str(WORK / "x264pass")
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(src), *common, "-pass", "1", "-passlogfile", log, "-an",
                    "-f", "mp4", "/dev/null"], check=True)
    # (the sound from the mix itself: a second AAC encode of the first adds overshoot)
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(src), "-i", str(WORK / "mix.wav"), "-map", "0:v", "-map", "1:a",
                    *common, "-pass", "2", "-passlogfile", log, "-c:a", "aac", "-b:a", f"{abr}k", "-shortest",
                    "-movflags", "+faststart", str(out)], check=True)
    print(f"  {out.name}: {out.stat().st_size / 1e6:.2f} MB at {vbr} kb/s video")


def poster(t=None):
    shots = json.loads((OUT / "shots.json").read_text())
    if t is None:
        t = next(r["at"] for r in shots if r["what"] == "mashup") + 20.5
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-ss", f"{t:.2f}", "-i", str(OUT / f"{NAME}.mp4"), "-frames:v", "1",
                    str(OUT / "poster.png")], check=True)


if __name__ == "__main__" and STAGE in ("record", "all", "sync"):
    proc = demo_server()
    try:
        asyncio.run(record(["sync"] if STAGE == "sync" else ONLY))
    finally:
        if proc:
            proc.send_signal(signal.SIGINT); proc.wait(10)

if __name__ == "__main__" and STAGE == "small":
    small()
if __name__ == "__main__" and STAGE in ("edit", "all"):
    edit()
