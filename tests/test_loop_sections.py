"""Direct Mashup controls against a real server and one synthetic stem; no mining or model downloads."""
import json
import os
import socket
import subprocess
import sys
import time
import urllib.request

import pytest

pytestmark = pytest.mark.ui


@pytest.fixture(scope="module")
def section_site(tmp_path_factory):
    root = tmp_path_factory.mktemp("sections")
    (root / "music").mkdir()
    (root / "config.toml").write_text(f'music = "{root / "music"}"\nlibrary = "{root / "lib"}"\n')
    env = dict(os.environ, DIGITALCRATE_CONFIG=str(root / "config.toml"),
               DIGITALCRATE_LIBRARY=str(root / "lib"), DIGITALCRATE_MUSIC=str(root / "music"),
               DIGITALCRATE_NO_SCOUT="1", DIGITALCRATE_NO_DIALOG="1")
    setup = r'''
import json, numpy as np, soundfile as sf
from digitalcrate import config as C
from digitalcrate.db import connect
from digitalcrate.browser import write_browser
con = connect()
con.execute("INSERT INTO tracks(id,path,artist,title,duration,status) VALUES(1,'synthetic.wav','Test','Sections',48,'done')")
con.commit()
d = C.DATA_DIR / 'stems/t1'
d.mkdir(parents=True)
sr=44100
t=np.arange(48*sr)/sr
y=(0.1*np.sin(2*np.pi*220*t)*(1+np.floor(t/2)/24)).astype(np.float32)
sf.write(d/'drums.flac',np.stack([y,y],axis=1),sr)
sf.write(d/'bass.flac',np.stack([y,y],axis=1),sr)
meta=dict(track=1,artist='Test',title='Sections',bpm=120,pc=0,scale='major',camelot='8B',
          bars=list(range(0,49,2)),act={'drums':[1]*24,'bass':[1]*24},chroma=[[1]+[0]*11]*24,
          stems=['drums','bass'],level={'drums':-12,'bass':-12},separated=False)
(d/'meta.json').write_text(json.dumps(meta))
np.save(d/'emb.npy',np.zeros((4,512),np.float16))
write_browser({'rows':[]},[],[],[])
'''
    subprocess.run([sys.executable, "-c", setup], env=env, check=True, capture_output=True, text=True)
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    log = (root / "server.log").open("w")
    server = subprocess.Popen([sys.executable, "-m", "digitalcrate", "serve", "--port", str(port), "--no-browser"],
                              env=env, stdout=log, stderr=subprocess.STDOUT)
    base = f"http://127.0.0.1:{port}/"
    try:
        for _ in range(100):
            try:
                urllib.request.urlopen(base + "api/ping", timeout=1).close()
                break
            except OSError:
                time.sleep(.1)
        else:
            pytest.fail((root / "server.log").read_text())
        yield base
    finally:
        server.terminate()
        server.wait(timeout=10)
        log.close()


@pytest.fixture
def section_page(section_site):
    from playwright.sync_api import sync_playwright
    mix = dict(v=5, bpm=120, key="C", order=["drums"], roles={"drums":"drums"},
               master={"on":False}, glue={"on":False}, slots={"drums":dict(
                   stem="drums",track=1,bar0=0,n=2,k=1,bars=24,artist="Test",title="Sections")})
    with sync_playwright() as pw:
        browser = pw.chromium.launch(args=["--autoplay-policy=no-user-gesture-required"])
        page = browser.new_page(viewport={"width":1440,"height":1000})
        errors=[]
        page.on("pageerror",lambda e:errors.append(str(e)))
        # Set once: reload must retain the edited order, not reset to the seed.
        page.add_init_script(f"if(!localStorage.getItem('dcStems'))localStorage.setItem('dcStems',{json.dumps(json.dumps(mix))})")
        page.goto(section_site)
        page.click("#tabM")
        page.wait_for_function("CRATE.MX.slots.drums?.buf && !CRATE.MX.slots.drums._loading")
        page.wait_for_selector('[data-mxwave="drums"].has-picture')
        yield page
        browser.close()
        assert not errors, errors


def draw_section(page, start=.3, end=.5, cancel=False):
    page.click('[data-trview="song"]')
    box=page.locator('[data-mxwave="drums"]').bounding_box()
    page.keyboard.down("Meta")
    page.mouse.move(box['x']+box['width']*start,box['y']+box['height']/2)
    page.mouse.down()
    page.mouse.move(box['x']+box['width']*end,box['y']+box['height']/2,steps=8)
    if cancel:
        page.keyboard.press("Escape")
    page.mouse.up()
    page.keyboard.up("Meta")


def test_draw_repeat_follow_and_preserve_order(section_page):
    page=section_page
    draw_section(page)
    page.wait_for_function("CRATE.MX.slots.drums.cut?.length===2 && !CRATE.MX.slots.drums._loading")
    assert not page.locator('.mxsplice').count()  # Never opened the old editor.
    cut=page.evaluate('CRATE.MX.slots.drums.cut')
    assert cut[0]==[0,2] and cut[1]==[7,5]
    page.click('#mxplay')
    page.click('[data-mxsection="drums:1"]')
    span=page.evaluate('(p=>[p._s.src.loopStart,p._s.src.loopEnd,p._s.offset,p.buf.duration])(CRATE.MX.slots.drums)')
    assert span==pytest.approx([4,14,4,14],abs=.01)
    page.click('[data-mxfollow="drums"]')
    assert page.evaluate('(p=>[p._s.src.loopStart,p._s.src.loopEnd])(CRATE.MX.slots.drums)')==pytest.approx([0,14],abs=.01)
    assert page.evaluate('CRATE.MX.slots.drums.cut')==cut
    # Order chips reuse the existing reorder path, including save and undo.
    page.click('[data-mxsection="drums:1"]')
    page.locator('[data-mxsection="drums:1"]').drag_to(page.locator('[data-mxsection="drums:0"]'))
    page.wait_for_function('CRATE.MX.slots.drums.cut[0][0]===7 && !CRATE.MX.slots.drums._loading')
    assert page.evaluate('CRATE.MX.slots.drums._repeatPiece')==0
    assert page.evaluate("JSON.parse(localStorage.getItem('dcStems')).slots.drums.cut")==list(reversed(cut))
    page.reload()
    page.click('#tabM')
    page.wait_for_function('CRATE.MX.slots.drums.cut[0][0]===7 && !!CRATE.MX.slots.drums.buf')
    assert page.locator('[data-mxfollow="drums"]').get_attribute('aria-pressed')=='true'


def test_drawing_can_be_cancelled_and_undone(section_page):
    page=section_page
    draw_section(page,cancel=True)
    assert page.evaluate('CRATE.MX.slots.drums.cut || null') is None
    assert page.locator('.trnewsection').count()==0
    draw_section(page,start=.6,end=.4)  # Backward drags establish the same kind of range.
    page.wait_for_function('CRATE.MX.slots.drums.cut?.length===2 && !CRATE.MX.slots.drums._loading')
    assert page.evaluate('CRATE.MX.slots.drums.cut[1]')==[10,4]
    page.keyboard.press('Meta+z')
    page.wait_for_function('!CRATE.MX.slots.drums.cut && !CRATE.MX.slots.drums._loading')


def test_existing_splice_with_reverse_stretch_repeats_and_rest(section_page):
    page=section_page
    cut=[[0,1],[4,1,1,2,2],[None,1]]
    page.evaluate("cut=>{const m=JSON.parse(localStorage.getItem('dcStems'));Object.assign(m.slots.drums,{cut,n:6,back:true});localStorage.setItem('dcStems',JSON.stringify(m))}",cut)
    page.reload();page.click('#tabM')
    page.wait_for_function('CRATE.MX.slots.drums.buf && !CRATE.MX.slots.drums._loading')
    page.click('#mxplay');page.click('[data-mxsection="drums:0"]')
    assert page.evaluate('(p=>[p._s.src.loopStart,p._s.src.loopEnd])(CRATE.MX.slots.drums)')==pytest.approx([10,12],abs=.01)
    page.click('[data-mxfollow="drums"]')
    assert page.evaluate('CRATE.MX.slots.drums.cut')==cut
    assert page.evaluate("JSON.parse(localStorage.getItem('dcStems')).slots.drums.cut")==cut


def test_tempo_drag_fine_type_and_cancel(section_page):
    page=section_page
    box=page.locator('#mxbpm').bounding_box()
    x,y=box['x']+box['width']/2,box['y']+box['height']/2
    page.mouse.move(x,y);page.mouse.down();page.mouse.move(x,y-30,steps=5)
    assert page.evaluate('CRATE.MX.bpm')==120  # No expensive rerender while dragging.
    page.mouse.up()
    page.wait_for_function('CRATE.MX.bpm===130 && !CRATE.MX.slots.drums._loading')
    page.keyboard.down('Shift');page.mouse.move(x,y);page.mouse.down();page.mouse.move(x,y-30,steps=5);page.mouse.up();page.keyboard.up('Shift')
    assert page.evaluate('CRATE.MX.bpm')==131
    page.wait_for_function('!CRATE.MX.slots.drums._loading')
    page.fill('#mxbpm','124.5');page.dispatch_event('#mxbpm','change')
    page.wait_for_function('CRATE.MX.bpm===124.5 && !CRATE.MX.slots.drums._loading')
    page.mouse.move(x,y);page.mouse.down();page.mouse.move(x,y-15,steps=3)
    # An unrelated redraw must neither commit the preview nor lose the gesture.
    page.dispatch_event('#mxbusfx','click')  # (the Mix bus's FX dock, opened: a redraw)
    page.mouse.move(x,y-30,steps=3);page.keyboard.press('Escape');page.mouse.up()
    assert page.evaluate('CRATE.MX.bpm')==124.5
    assert page.input_value('#mxbpm')=='124.5'


def test_effects_follow_selected_track_and_keep_settings(section_page):
    page=section_page
    page.evaluate("""() => {
        const mix=JSON.parse(localStorage.getItem('dcStems'));
        mix.order.push('drums2');mix.roles.drums2='drums';
        mix.slots.drums2={...mix.slots.drums,title:'Second layer',eq:[2,0,0]};
        localStorage.setItem('dcStems',JSON.stringify(mix));
    }""")
    page.reload();page.click('#tabM')
    page.wait_for_function('CRATE.MX.slots.drums2.buf && !CRATE.MX.slots.drums2._loading')
    first=page.locator('[data-mxrow="drums"]')
    second=page.locator('[data-mxrow="drums2"]')
    page.click('[data-tredit="drums:fx"]')
    assert first.locator('[data-dev="eq"]').is_visible()
    assert not second.locator('[data-dev="eq"]').is_visible()
    assert second.locator('[data-tredit="drums2:shape"]').is_visible()
    assert page.locator('.trdock [data-dev="eq"]:visible').count()==1
    page.click('#mxplay')
    page.evaluate('window.selectedSource=CRATE.MX.slots.drums._s.src')
    second.locator('.trname').click()
    assert page.locator('.trdock').count()==0
    page.click('[data-tredit="drums2:fx"]')
    assert not first.locator('[data-dev="eq"]').is_visible()
    assert second.locator('[data-dev="eq"]').is_visible()
    assert second.locator('.trname').get_attribute('aria-pressed')=='true'
    knob=second.locator('[data-v="drums2:eq8Gain"]')
    before=float(knob.get_attribute('aria-valuenow'))
    knob.focus();page.keyboard.press('ArrowUp')
    after=float(knob.get_attribute('aria-valuenow'))
    assert after>before
    assert second.locator('[data-dev="eq"]').is_visible()
    first.locator('.trname').focus();page.keyboard.press('Enter')
    assert first.locator('[data-dev="eq"]').is_visible()
    assert not second.locator('[data-dev="eq"]').is_visible()
    second.locator('.trname').focus();page.keyboard.press('Enter')
    assert second.locator('[data-dev="eq"]').is_visible()
    assert float(knob.get_attribute('aria-valuenow'))==after
    assert page.evaluate('CRATE.MX.on && CRATE.MX.slots.drums._s.src===selectedSource')
    second.locator('[data-mxshut="drums2"]').click()
    page.wait_for_function('!CRATE.MX.slots.drums2')
    assert first.locator('[data-dev="eq"]').is_visible()


def test_follow_order_plays_next_section_on_same_audio_source(section_page):
    page=section_page
    # Distinct amplitudes expose the actual source output, independently of loop bounds.
    page.evaluate("""() => {
        const mix=JSON.parse(localStorage.getItem('dcStems'));
        Object.assign(mix.slots.drums,{cut:[[0,1],[4,1],[8,1]],n:3});
        localStorage.setItem('dcStems',JSON.stringify(mix));
    }""")
    page.reload();page.click('#tabM')
    page.wait_for_function('CRATE.MX.slots.drums.buf && !CRATE.MX.slots.drums._loading')
    page.evaluate("""() => {
        const p=CRATE.MX.slots.drums,sr=p.buf.sampleRate;
        const b=new AudioBuffer({length:Math.round(sr*1.8),sampleRate:sr,numberOfChannels:1});
        const data=b.getChannelData(0),n=data.length/3;
        data.fill(.1,0,n);data.fill(.3,n,2*n);data.fill(.6,2*n);
        p.buf=b;
    }""")
    page.click('#mxplay');page.click('[data-mxsection="drums:1"]')
    page.evaluate("""() => {
        const src=CRATE.MX.slots.drums._s.src,ctx=src.context;
        const monitor=ctx.createScriptProcessor(1024,1,1);
        window.sectionAudio={src,monitor,samples:[]};
        monitor.onaudioprocess=e=>{
            const x=e.inputBuffer.getChannelData(0);
            sectionAudio.samples.push(x.reduce((a,b)=>a+b,0)/x.length);
            e.outputBuffer.getChannelData(0).fill(0);
        };
        src.connect(monitor);monitor.connect(ctx.destination);
    }""")
    page.wait_for_function('sectionAudio.samples.length>=65')
    repeated=page.evaluate('sectionAudio.samples.slice(8)')
    assert repeated==pytest.approx([.3]*len(repeated),abs=.015)
    page.wait_for_function('''() => {const v=CRATE.MX.slots.drums._s,t=v.src.context.currentTime-v.when+v.offset;return ((t-v.loop[0])%(v.loop[1]-v.loop[0]))<.15}''')
    page.evaluate('sectionAudio.samples=[]')
    page.click('[data-mxfollow="drums"]')
    assert page.evaluate('CRATE.MX.slots.drums._s.src===sectionAudio.src')
    page.wait_for_function('sectionAudio.samples.length>=100')
    samples=page.evaluate('sectionAudio.samples')
    runs=[]
    for sample in samples:
        # Discard boundary blocks mixing two regions; collapse stable adjacent amplitudes.
        level=next((v for v in [.1,.3,.6] if abs(sample-v)<.015),None)
        if runs and runs[-1][0]==level:
            runs[-1][1]+=1
        else:
            runs.append([level,1])
    regions=[level for level,count in runs if level is not None and count>=3]
    assert regions[:4]==[.3,.6,.1,.3],regions
    page.evaluate('sectionAudio.monitor.disconnect();sectionAudio.src.disconnect(sectionAudio.monitor)')


def test_plain_waveform_gestures_preserve_sections(section_page):
    page=section_page
    draw_section(page)
    page.wait_for_function('CRATE.MX.slots.drums.cut?.length===2 && !CRATE.MX.slots.drums._loading')
    cut=page.evaluate('CRATE.MX.slots.drums.cut')
    box=page.locator('[data-mxwave="drums"]').bounding_box()
    y=box['y']+box['height']/2
    for fraction,expected in [(.35,1),(.02,0),(.9,1)]:
        page.mouse.click(box['x']+box['width']*fraction,y)
        assert page.evaluate('CRATE.MX.slots.drums.cut')==cut
        assert page.evaluate('CRATE.MX.slots.drums._repeatPiece')==expected
    for start,end in [(.35,.6),(.02,.15),(.9,.7)]:
        page.mouse.move(box['x']+box['width']*start,y);page.mouse.down()
        page.mouse.move(box['x']+box['width']*end,y,steps=6);page.mouse.up()
        assert page.evaluate('CRATE.MX.slots.drums.cut')==cut
    page.locator('[data-mxwave="drums"]').focus()
    page.keyboard.press('ArrowRight');page.keyboard.press('Shift+ArrowLeft')
    assert page.evaluate('CRATE.MX.slots.drums.cut')==cut
    assert page.evaluate("JSON.parse(localStorage.getItem('dcStems')).slots.drums.cut")==cut


def test_expanded_editor_has_stable_actions_and_readable_cards(section_page):
    page=section_page
    assert page.locator('.trsections').count()==0
    assert page.locator('.trdock').count()==0
    assert page.locator('.tractions [data-tredit]').all_text_contents()==['▸ Shape','▸ Pitch','▸ FX']
    page.click('[data-tredit="drums:fx"]')
    assert page.locator('[data-tredit="drums:pitch"]').is_enabled()
    assert page.locator('.trdock [data-v]').count()>=13
    assert page.locator('.brpop,.trpop').count()==0
    assert page.locator('.trwave').bounding_box()['height']==56
    assert page.locator('.trdock [data-dev="eq"]').bounding_box()['height']<224
    page.click('[data-eqband="drums:1"]')  # a fresh track starts flat: band 1 is a low cut, the bells (2 to 7) carry the gain
    for key in ['eq8Gain','dt','rev']:
        target=page.locator(f'[data-v="drums:{key}"]')
        assert target.is_visible() and target.bounding_box()['height']>=28
    page.click('[data-mxeqon="drums"]')
    assert page.locator('[data-mxeqon="drums"]').get_attribute('aria-pressed')=='false'
    page.click('[data-tredit="drums:shape"]')
    assert page.locator('.trdock').count()==1 and page.locator('.mxshape').count()==1
    assert page.locator('.mxshape').bounding_box()['height']==84
    page.click('[data-tredit="drums:fx"]')
    page.set_viewport_size({'width':900,'height':650})
    assert page.locator('.trfxrail').evaluate('(e)=>e.scrollWidth>e.clientWidth')
    page.locator('.trfxrail').evaluate('(e)=>e.scrollLeft=e.scrollWidth')
    assert page.locator('[data-v="drums:rev"]').is_visible()
    page.click('#mxbpm')
    assert page.locator('.trdock').count()==1
    page.keyboard.press('Escape')  # text fields retain Escape editing behavior
    page.locator('[data-tredit="drums:fx"]').focus();page.keyboard.press('Escape')
    assert page.locator('.trdock').count()==0
    assert page.locator('[data-tredit="drums:fx"]').evaluate('(e)=>e===document.activeElement')


def test_pitch_dock_discoses_suggestions_and_ignores_stale_response(section_page):
    page=section_page
    page.evaluate("""() => {
        const m=JSON.parse(localStorage.getItem('dcStems'));
        m.order.push('drums2');m.roles.drums2='drums';m.slots.drums2={...m.slots.drums};
        localStorage.setItem('dcStems',JSON.stringify(m));
    }""")
    page.reload();page.click('#tabM')
    page.wait_for_function('CRATE.MX.slots.drums2.buf && !CRATE.MX.slots.drums2._loading')
    page.evaluate("CRATE.MX.roles.drums='bass'");page.click('#mxfx')
    pending=[]
    page.route('**/api/stems/shifts',lambda route:pending.append(route))
    page.click('[data-tredit="drums:pitch"]')
    page.wait_for_function('CRATE.MX.pr?.loading')
    page.wait_for_timeout(50)
    assert pending
    assert page.locator('.mxprm [data-mxprpick]').count()==0
    assert page.locator('.mxprm [data-mxprn]').count()==1
    page.locator('[data-mxrow="drums2"] .trname').focus();page.keyboard.press('Enter')
    assert page.locator('.mxprm').count()==0
    data={'now':0,'bars':[1],'options':[{'semis':i,'fit':.8} for i in range(-12,13)]}
    with page.expect_response('**/api/stems/shifts'):
        pending.pop().fulfill(json=data)
    assert page.evaluate('CRATE.MX.pr===null')
    assert page.locator('.mxprm').count()==0
    page.unroute('**/api/stems/shifts')
    page.route('**/api/stems/shifts',lambda route:route.fulfill(json=data))
    page.click('[data-tredit="drums:pitch"]')
    page.wait_for_function('CRATE.MX.pr?.data')
    assert page.locator('.mxprm [data-mxprpick]').count()==0
    page.click('[data-mxprsuggest]')
    assert page.locator('.mxprm [data-mxprpick]').count()>=8
    page.click('[data-mxprmore]')
    assert page.locator('.mxprm [data-mxprpick]').count()==25
    page.click('[data-tredit="drums:pitch"]')
    assert page.locator('.trdock').count()==0
    assert page.locator('[data-tredit="drums:pitch"]').evaluate('(e)=>e===document.activeElement')
    page.click('[data-tredit="drums:pitch"]');page.wait_for_function('CRATE.MX.pr?.data')
    page.click('[data-tredit="drums:fx"]')
    assert page.locator('.mxprm').count()==0 and page.locator('.trdock').count()==1


def test_rack_uses_same_editor_actions_and_preserves_keyboard_focus(section_page):
    page=section_page
    page.evaluate("""() => {
        const m=JSON.parse(localStorage.getItem('dcStems'));
        m.order.push('rack1');m.roles.rack1='rack';m.slots.rack1={pads:[],n:1,title:'Empty kit'};
        localStorage.setItem('dcStems',JSON.stringify(m));
    }""")
    page.reload();page.click('#tabM')
    page.wait_for_selector('[data-mxrow="rack1"]')
    name=page.locator('[data-mxrow="rack1"] .trname')
    name.focus();page.keyboard.press('Space')
    assert name.evaluate('(e)=>e===document.activeElement')
    assert page.locator('.trdock').count()==0
    page.click('[data-tredit="rack1:fx"]')
    assert page.locator('[data-tredit="rack1:shape"]').is_disabled()
    assert page.locator('[data-tredit="rack1:pitch"]').is_enabled()
    page.click('[data-eqband="rack1:1"]')  # band 1 (index 0) is the low cut; a bell has the Gain
    assert page.locator('[data-v="rack1:eq8Gain"]').is_visible()
    fx=page.locator('[data-tredit="rack1:fx"]')
    fx.focus();page.keyboard.press('Enter')
    assert fx.evaluate('(e)=>e===document.activeElement')
    assert page.locator('.trdock').count()==0
    page.keyboard.press('Enter')
    assert page.locator('.trdock').count()==1
    page.locator('[data-mxshut="rack1"]').focus();page.keyboard.press('Enter')
    page.wait_for_function('!CRATE.MX.slots.rack1')
    assert page.locator('[data-mxrow="drums"] .trname').evaluate('(e)=>e===document.activeElement')


def test_dice_roll_joins_current_audio_phase(section_page):
    page=section_page
    page.route('**/api/stems/pick',lambda route:route.fulfill(json={'part':dict(
        track=1,stem='drums',bar0=4,n=2,k=1,bars=24,artist='Test',title='Rolled section')}))
    page.click('#mxplay')
    page.wait_for_function('CRATE.MX.slots.drums._s.src.context.currentTime-CRATE.MX.t0>.5')
    before=page.evaluate('CRATE.MX.t0')
    result=page.evaluate("""async () => {
        await CRATE.mxRoll('drums',true,1);
        const v=CRATE.MX.slots.drums._s,d=v.src.buffer.duration;
        return {t0:CRATE.MX.t0,offset:v.offset,expected:((v.when-CRATE.MX.t0)%d+d)%d};
    }""")
    assert result['t0']==before
    assert result['offset']==pytest.approx(result['expected'],abs=.001)
    assert result['offset']>.4  # The rolled buffer did not restart from zero.


def test_compact_collapse_and_unavailable_pitch_are_visible(section_page):
    page=section_page
    page.click('#mxplay')
    page.evaluate('window.compactSource=CRATE.MX.slots.drums._s.src')
    row=page.locator('[data-mxrow="drums"]')
    page.click('[data-tredit="drums:fx"]')
    page.click('[data-tredit="drums:fx"]')
    closed=row.bounding_box()['height']
    assert closed<=118
    assert page.locator('.trdock').count()==0
    row.locator('.trname').click()
    assert row.bounding_box()['height']==closed
    calls=[]
    page.route('**/api/stems/shifts',lambda route:calls.append(route))
    page.click('[data-tredit="drums:pitch"]')
    assert page.locator('[data-tredit="drums:pitch"]').get_attribute('aria-expanded')=='true'
    assert "Range pitch editing and chord suggestions aren't available for this drums track" in page.inner_text('.trdock')
    assert page.locator('.trdock input').count()==0 and not calls
    assert page.evaluate('CRATE.MX.slots.drums._s.src===compactSource')
    page.click('[data-tredit="drums:pitch"]')
    assert row.bounding_box()['height']==closed
    assert page.locator('[data-tredit="drums:pitch"]').evaluate('(e)=>e===document.activeElement')


def test_optional_eq8_migration_and_processing_order_change_actual_audio(section_page):
    page=section_page
    result=page.evaluate("""async () => {
        async function render(part){
            const ctx=new OfflineAudioContext(1,44100,44100),bus=BLEND.duckBus(ctx),c=BLEND.mkChain(ctx,ctx.destination,bus);
            const source=ctx.createOscillator();source.frequency.value=1000;source.connect(c.in);
            BLEND.applyChain(c,BLEND.mixOf(part,'vocals',{on:true,fx:true,bar:2,DT:{},duck:{on:false}}),0);
            source.start();return (await ctx.startRendering()).getChannelData(0).slice(22050);
        }
        const legacy={eq:[3,-2,-10],harm:0,dly:0,rev:0};
        const a=await render(legacy),b=await render({...legacy,eq8:BLEND.eq8(legacy)});
        const max=Math.max(...a.map((v,i)=>Math.abs(v-b[i])));
        const p={eq:[0,0,-12],harm:1,hk:null,dly:0,rev:0};
        const first=await render({...p,fxOrder:['harm','eq','spatial','duck','dly','rev']});
        const last=await render({...p,fxOrder:['eq','harm','spatial','duck','dly','rev']});
        let delta=0;for(let i=0;i<first.length;i++)delta+=(first[i]-last[i])**2;
        return {migration:max,orderDifference:Math.sqrt(delta/first.length)};
    }""")
    assert result['migration']<1e-4,result
    assert result['orderDifference']>.005,result


def test_live_order_rewires_all_devices_without_restarting_source(section_page):
    page=section_page
    page.click('#mxplay')
    page.evaluate("""() => {
        const p=CRATE.MX.slots.drums;window.orderedSource=p._s.src;
        p.fxOrder=['rev','dly','eq','harm','duck','spatial'];p.eq8=BLEND.eq8(p);
        CRATE.TR.set('drums','g0',1);CRATE.TR.set('drums','brwall',40);BREATH.kick();
    }""")
    assert page.evaluate("CRATE.MX.slots.drums._c.ordered.join(',')")=='rev,dly,eq,harm,duck,spatial'
    assert page.evaluate('CRATE.MX.slots.drums._c.eq8.length')==8
    assert page.evaluate('!!CRATE.MX.slots.drums._c._br')
    page.evaluate("""() => {
        const p=CRATE.MX.slots.drums;p.fxOrder=['spatial','duck','harm','eq','dly','rev'];
        CRATE.TR.set('drums','g0',0);BREATH.detach(p._c);BREATH.attach(p._c);CRATE.mxSave();
    }""")
    assert page.evaluate('CRATE.MX.slots.drums._s.src===orderedSource')
    saved=page.evaluate("JSON.parse(localStorage.getItem('dcStems')).slots.drums")
    assert saved['fxOrder']==['spatial','duck','harm','eq','dly','rev'] and len(saved['eq8'])==8
    page.click('#sncap')
    assert page.evaluate('CRATE.MX.snaps[0].slots.drums.fxOrder')==saved['fxOrder']
    page.reload();page.click('#tabM')
    page.wait_for_function('CRATE.MX.slots.drums.buf && !CRATE.MX.slots.drums._loading')
    page.click('#mxplay')
    assert page.evaluate('CRATE.MX.slots.drums._c.ordered')==saved['fxOrder']
    # Undo/removing the opt-in order restores the legacy route without replacing the source.
    page.evaluate("""() => {const p=CRATE.MX.slots.drums;delete p.fxOrder;CRATE.TR.set('drums','g0',0);BREATH.detach(p._c);BREATH.attach(p._c)}""")
    assert page.evaluate('CRATE.MX.slots.drums._c.ordered') is None


def test_graph_points_edit_eq_and_headers_reorder_real_stages(section_page):
    page=section_page
    page.click('#mxplay');page.evaluate('window.graphSource=CRATE.MX.slots.drums._s.src')
    page.click('[data-tredit="drums:fx"]')
    page.click('#mxfile');page.click('#mxrename');page.fill('#mxname','Graph test');page.press('#mxname','Enter')  # (the name menu: Rename…, then Save)
    page.click('#mxfile');page.click('#mxsave')
    page.wait_for_function('CRATE.MX.savedSig===CRATE.mxSig()')
    assert page.locator('[data-eqpoint]').count()==8
    assert page.locator('[data-eqband]').count()==8
    page.click('[data-eqband="drums:5"]')
    assert page.evaluate('CRATE.MX.slots.drums.eq8 || null') is None
    assert page.locator('[data-eqon="drums"]').get_attribute('aria-pressed')=='true'  # flat default: every band on
    page.click('[data-eqband="drums:7"]')
    page.locator('[data-eqpoint="drums:7"]').focus();page.keyboard.press('ArrowUp')
    assert page.evaluate('CRATE.MX.slots.drums.eq8 || null') is None
    assert page.locator('[data-eqpoint="drums:7"]').evaluate('(e)=>e===document.activeElement')
    page.evaluate('CRATE.TR.eqPaint()')
    assert page.locator('[data-eqpoint="drums:7"]').evaluate('(e)=>e===document.activeElement')
    page.click('[data-eqband="drums:1"]')
    point=page.locator('[data-eqpoint="drums:1"]')
    box=point.bounding_box();x=box['x']+box['width']/2;y=box['y']+box['height']/2
    page.mouse.move(x,y);page.mouse.down();page.mouse.move(x+30,y-12,steps=5)
    page.keyboard.press('Escape');page.mouse.up()
    assert page.evaluate('CRATE.MX.slots.drums.eq8 || null') is None
    assert 'dirty' not in (page.locator('#mxsave').get_attribute('class') or '')
    box=point.bounding_box();x=box['x']+box['width']/2;y=box['y']+box['height']/2
    page.mouse.move(x,y);page.mouse.down();page.mouse.move(x+30,y-12,steps=5);page.mouse.up()
    bands=page.evaluate('CRATE.MX.slots.drums.eq8')
    assert len(bands)==8 and bands[1]['hz']>80 and bands[1]['gain']>0 and bands[0]['type']=='highpass' and bands[7]['type']=='lowpass'
    assert page.evaluate('CRATE.MX.slots.drums.fxOrder || null') is None
    assert page.evaluate('CRATE.MX.slots.drums._s.src===graphSource')
    page.click('[data-eqband="drums:7"]')
    assert page.locator('[data-v="drums:eq8Res"]').is_visible()
    assert page.locator('[data-v="drums:eq8Gain"]').count()==0
    page.locator('[data-fxgrip="drums:rev"]').drag_to(page.locator('[data-fxgrip="drums:eq"]'))
    order=page.evaluate('CRATE.MX.slots.drums.fxOrder')
    assert order.index('rev')<order.index('eq')
    assert page.evaluate('CRATE.MX.slots.drums._c.ordered')==order
    page.locator('[data-fxgrip="drums:dly"]').focus();page.keyboard.press('Alt+ArrowLeft')
    changed=page.evaluate('CRATE.MX.slots.drums.fxOrder')
    assert changed!=order
    assert page.evaluate("JSON.parse(localStorage.getItem('dcStems')).slots.drums.fxOrder")==changed
    page.keyboard.press('Meta+z')
    page.wait_for_function('(expected)=>JSON.stringify(CRATE.MX.slots.drums.fxOrder)===JSON.stringify(expected)',arg=order)
    page.reload();page.click('#tabM')
    page.wait_for_function('CRATE.MX.slots.drums.buf && !CRATE.MX.slots.drums._loading')
    assert page.evaluate('CRATE.MX.slots.drums.fxOrder')==order
    assert page.evaluate('CRATE.MX.slots.drums.eq8')==bands


def test_mode_buttons_remember_per_track_without_automatic_opening(section_page):
    page=section_page
    page.evaluate("""() => {const m=JSON.parse(localStorage.getItem('dcStems'));m.order.push('second');m.roles.second='drums';m.slots.second={...m.slots.drums};localStorage.setItem('dcStems',JSON.stringify(m))}""")
    page.reload();page.click('#tabM');page.wait_for_function('CRATE.MX.slots.second.buf && !CRATE.MX.slots.second._loading')
    assert page.locator('.trdock').count()==0
    assert page.locator('[data-trcollapse]').count()==0
    page.locator('[data-mxrow="second"] .trname').click()
    assert page.locator('.trdock').count()==0
    page.click('[data-tredit="second:fx"]')
    assert page.locator('[data-tredit="second:fx"]').inner_text()=='▾ FX'
    page.locator('[data-mxrow="drums"] .trname').click()
    assert page.locator('.trdock').count()==0
    page.locator('[data-mxrow="second"] .trname').click()
    assert page.locator('.trdock').count()==1
    page.click('[data-tredit="second:fx"]')
    page.locator('[data-mxrow="drums"] .trname').click();page.locator('[data-mxrow="second"] .trname').click()
    assert page.locator('.trdock').count()==0
    assert page.locator('[data-tredit="second:fx"]').inner_text()=='▸ FX'


def test_pitch_range_waits_for_mode_button_and_loading_failure_stays_active(section_page):
    page=section_page
    page.evaluate("""() => {const m=JSON.parse(localStorage.getItem('dcStems'));m.roles.drums='bass';m.slots.drums.stem='bass';localStorage.setItem('dcStems',JSON.stringify(m))}""")
    page.reload();page.click('#tabM');page.wait_for_function('CRATE.TR.has("drums") && CRATE.MX.slots.drums.buf && !CRATE.MX.slots.drums._loading')
    pending=[];page.route('**/api/stems/shifts',lambda route:pending.append(route))
    page.click('[data-trview="song"]')
    box=page.locator('[data-mxwave="drums"]').bounding_box();y=box['y']+box['height']/2
    page.keyboard.down('Shift');page.mouse.move(box['x']+box['width']*.02,y);page.mouse.down()
    page.mouse.move(box['x']+box['width']*.06,y,steps=5);page.mouse.up();page.keyboard.up('Shift')
    assert page.evaluate('CRATE.TR.pitchRanges.has("drums")')
    assert page.locator('.trdock').count()==0 and not pending
    page.click('[data-tredit="drums:pitch"]')
    page.wait_for_function('CRATE.MX.pr?.loading')
    assert page.locator('[data-tredit="drums:pitch"]').get_attribute('aria-expanded')=='true'
    assert 'Selected range' in page.inner_text('.mxprm')
    page.wait_for_timeout(50);assert pending
    pending.pop().fulfill(status=500,json={'error':'test failure'})
    page.wait_for_function('CRATE.MX.pr?.err')
    assert 'test failure' in page.inner_text('.mxprm')
    assert page.locator('[data-tredit="drums:pitch"]').get_attribute('aria-expanded')=='true'


def test_full_sidechain_bus_order_has_post_chain_audio_and_bypass(section_page):
    page=section_page
    results=page.evaluate("""async () => {
        async function render(order,duckOn,eqOn){
            const ctx=new OfflineAudioContext(1,44100,44100),bus=BLEND.duckBus(ctx);
            bus.v=BLEND.vduckBus(ctx);bus.d=BLEND.gduckBus(ctx);
            const c=BLEND.mkChain(ctx,ctx.destination,bus),source=ctx.createOscillator();source.frequency.value=220;source.connect(c.in);source.connect(bus.in);
            const p={fxOrder:order,eq8:BLEND.eq8({eq:[-6,0,0]}),eqOn,harm:0,dly:0,rev:0};
            BLEND.applyChain(c,BLEND.mixOf(p,'bass',{on:true,fx:true,bar:2,DT:{},duck:{on:duckOn,db:6}}),0);
            source.start();const samples=(await ctx.startRendering()).getChannelData(0).slice(22050);
            return Math.sqrt(samples.reduce((n,v)=>n+v*v,0)/samples.length);
        }
        const a=BLEND.FX_ORDER,b=['rev','duck','eq','dly','harm','spatial'];
        return {legacy:await render(undefined,false,false),canonical:await render(a,false,false),reordered:await render(b,false,false),ducked:await render(b,true,false),filtered:await render(b,false,true)};
    }""")
    assert results['legacy']>.1 and results['canonical']>.1 and results['reordered']>.1,results
    assert results['canonical']==pytest.approx(results['legacy'],rel=.01),results
    assert results['reordered']==pytest.approx(results['legacy'],rel=.01),results
    assert 0<results['ducked']<results['reordered'],results
    assert 0<results['filtered']<results['reordered'],results


def test_optional_fx_history_partial_normalization_and_blend_bypass(section_page):
    page=section_page
    normalized=page.evaluate("BLEND.eq8({eq8:[{type:'highpass',hz:0,gain:99,q:-3,on:true}]})")
    assert normalized[0]=={'type':'highpass','hz':20,'gain':15,'q':-3,'on':True}
    assert all(b=={'type':'peaking','hz':1000,'gain':0,'q':1,'on':False} for b in normalized[1:])
    assert page.evaluate("BLEND.lerpMix({eq8:BLEND.eq8({}),eqOn:false},{eq8:BLEND.eq8({}),eqOn:true},.25).eqOn") is False
    draw_section(page);page.wait_for_function('CRATE.MX.slots.drums.cut?.length===2 && !CRATE.MX.slots.drums._loading')
    page.click('#mxplay')
    page.evaluate("""() => {const p=CRATE.MX.slots.drums;p.eq8=BLEND.eq8(p);p.fxOrder=BLEND.FX_ORDER.slice().reverse();CRATE.TR.set('drums','g0',0)}""")
    page.click('[data-mxhist="drums:-1"]')
    page.wait_for_function('CRATE.MX.slots.drums.buf && !CRATE.MX.slots.drums._loading')
    assert page.evaluate('CRATE.MX.slots.drums.eq8 || null') is None
    assert page.evaluate('CRATE.MX.slots.drums.fxOrder || null') is None
    assert page.evaluate('CRATE.MX.slots.drums._c.ordered') is None


def test_eq8_and_order_reach_layers_and_export_payload(section_page):
    page=section_page
    page.click('[data-tredit="drums:fx"]')
    page.click('[data-eqon="drums"]')
    page.locator('[data-fxgrip="drums:rev"]').focus();page.keyboard.press('Alt+ArrowLeft')
    state=page.evaluate("JSON.parse(localStorage.getItem('dcStems')).slots.drums")
    kept=[]
    def keep_layer(route):
        kept.append(json.loads(route.request.post_data));route.fulfill(json={'layers':[],'tags':[]})
    page.route('**/api/stems/layer_save',keep_layer)
    page.click('[data-mxfav="drums"]')
    page.wait_for_timeout(100)
    assert kept and kept[0]['part']['eq8']==state['eq8'] and kept[0]['part']['fxOrder']==state['fxOrder']
    sent=[]
    page.route('**/api/stems/exportas',lambda route:route.fulfill(json={'to':'/tmp/test.als'}))
    def export(route):
        sent.append(json.loads(route.request.post_data));route.fulfill(json={'als':'test.als','tracks':1,'clips':1,'sections':1,'bars':8,'effects':{'mode':'live','eq':1,'note':'Ordered insert devices; Duck export limitation'}})
    page.route('**/api/stems/export',export)
    page.click('#mxexport');page.click('#mxexgo')  # (⇩ Ableton…, then the modal's save)
    page.wait_for_function('document.getElementById("modal").hidden')
    assert sent and sent[0]['sections'][0]['slots']['drums']['eq8']==state['eq8']
    assert sent[0]['sections'][0]['slots']['drums']['fxOrder']==state['fxOrder']
    assert 'Duck export limitation' in page.inner_text('#toast')


def test_a_track_can_be_renamed_in_place_or_from_its_menu(section_page):
    page=section_page
    name=page.locator('[data-mxrow="drums"] .trname')
    assert name.inner_text().strip()=='Drums'
    name.dblclick()
    box=page.locator('[data-mxrenin="drums"]')
    assert box.evaluate('(e)=>e===document.activeElement')
    box.fill('Kick bus');page.keyboard.press('Enter')
    assert page.locator('[data-mxrenin]').count()==0
    assert page.locator('[data-mxrow="drums"] .trname').inner_text().strip()=='Kick bus'
    assert page.evaluate('CRATE.MX.names')=={'drums':'Kick bus'} and page.evaluate('CRATE.MX.roles.drums')=='drums'
    assert json.loads(page.evaluate("localStorage.getItem('dcStems')"))['names']=={'drums':'Kick bus'}
    assert 'Kick bus' in page.locator('#mxgroove').inner_text()
    assert 'Kick bus' in page.locator('[data-mxwave="drums"]').get_attribute('aria-label')
    said=page.evaluate("(()=>{const b={order:['drums'],roles:{drums:'drums'},slots:{drums:{stem:'drums',track:1,bar0:0,n:2,k:1}}};const r=BLEND.snapSummary({order:['drums'],roles:{drums:'drums'},slots:{}},b);return [r.lines.join(' '),r.kinds[0].name]})()")
    assert said==['new: Kick bus','Kick bus']                                       # the strip's rows name it too
    # Esc leaves it; leaving the field keeps it; the menu item opens the same input; empty goes back to the role's word
    page.locator('[data-mxrow="drums"] .trname').dblclick();page.locator('[data-mxrenin="drums"]').fill('nope');page.keyboard.press('Escape')
    assert page.evaluate('CRATE.MX.names.drums')=='Kick bus' and page.locator('[data-mxrenin]').count()==0
    page.click('[data-mxrow="drums"] [data-trmore]');page.click('[data-mxrename="drums"]')
    page.locator('[data-mxrenin="drums"]').fill('Loop two');page.click('#mxplay')
    assert page.evaluate('CRATE.MX.names.drums')=='Loop two'
    page.click('#mxplay')
    # kept across a deal, and across a reload
    page.click('[data-mxroll="drums"]')
    page.wait_for_function("CRATE.MX.slots.drums.buf && !CRATE.MX.slots.drums._loading")
    assert page.evaluate('CRATE.MX.names.drums')=='Loop two'
    page.reload();page.click('#tabM')
    page.wait_for_selector('[data-mxrow="drums"]')
    assert page.locator('[data-mxrow="drums"] .trname').inner_text().strip()=='Loop two'
    # empty takes the custom name away
    page.locator('[data-mxrow="drums"] .trname').dblclick();page.locator('[data-mxrenin="drums"]').fill('');page.keyboard.press('Enter')
    assert page.locator('[data-mxrow="drums"] .trname').inner_text().strip()=='Drums' and page.evaluate('CRATE.MX.names')=={}
    # the export carries the names
    page.evaluate("CRATE.MX.names.drums='For Live'")
    sent=[]
    def grab(route):
        sent.append(route.request.post_data_json)
        route.fulfill(json={'dest':'x','als':'y.als','tracks':1,'layout':'scene','sections':1,'scenes':1,'effects':'dry','areas':0})
    page.route('**/api/stems/export',grab)
    page.click('#mxexport');page.click('#mxexgo')  # (⇩ Ableton…, then the modal's save)
    for _ in range(40):
        if sent:break
        page.wait_for_timeout(100)
    assert sent and sent[0]['names']=={'drums':'For Live'}


def test_speed_doubles_or_halves_a_part_from_the_menu_and_the_keys(section_page):
    page=section_page
    page.click('[data-mxrow="drums"] [data-trmore]')
    assert page.locator('[data-mxspeed="drums"]').input_value()=='1'
    page.select_option('[data-mxspeed="drums"]','2')
    page.wait_for_function("CRATE.MX.slots.drums.speed===2 && CRATE.MX.slots.drums.k===2 && !CRATE.MX.slots.drums._loading && CRATE.MX.slots.drums.buf")
    assert "×2" in page.locator('[data-mxrow="drums"] .trsrc .sub').inner_text()
    assert json.loads(page.evaluate("localStorage.getItem('dcStems')"))['slots']['drums']['k']==2
    wave=page.locator('[data-mxwave="drums"]');wave.focus()
    page.keyboard.press('*')                                             # no further than ×2
    page.wait_for_timeout(300)
    assert page.evaluate('CRATE.MX.slots.drums.k')==2
    page.keyboard.press(':')
    page.wait_for_function("CRATE.MX.slots.drums.k===1 && !CRATE.MX.slots.drums.speed && !CRATE.MX.slots.drums._loading")
    page.locator('[data-mxwave="drums"]').focus();page.keyboard.press(':')
    page.wait_for_function("CRATE.MX.slots.drums.k===0.5 && CRATE.MX.slots.drums.speed===0.5 && !CRATE.MX.slots.drums._loading && CRATE.MX.slots.drums.buf")
    assert ":2" in page.locator('[data-mxrow="drums"] .trsrc .sub').inner_text()
    page.keyboard.press('Meta+z')                                         # undone: back to ×1
    page.wait_for_function("CRATE.MX.slots.drums.k===1")
    # a one-shot goes 12 st (tape): the pitch and the speed together, the dial still reads it
    page.click('[data-mxrow="drums"] [data-trmore]');page.click('[data-mxshot="drums"]')
    page.wait_for_function("CRATE.MX.roles.drums==='oneshot' && CRATE.MX.slots.drums.buf && !CRATE.MX.slots.drums._loading")
    page.click('[data-mxrow="drums"] [data-trmore]')
    page.select_option('[data-mxspeed="drums"]','2')
    page.wait_for_function("CRATE.MX.slots.drums.speed===2")
    assert page.evaluate('CRATE.MX.slots.drums.off')==12 and '+12' in page.locator('[data-v="drums:st"]').inner_text()
    page.locator('[data-mxrow="drums"] .trname').focus();page.keyboard.press(':');page.keyboard.press(':')
    page.wait_for_function("CRATE.MX.slots.drums.speed===0.5")
    assert page.evaluate('CRATE.MX.slots.drums.off')==-12
