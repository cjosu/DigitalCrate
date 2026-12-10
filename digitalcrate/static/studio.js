// DigitalCrate — studio features layered on Browser.html (loaded after the main script; shares its globals).
// Project mode · sound & reference search · daily crate · galaxy · sketchpad · chop pads · MIDI · vocal tuning
// · Ableton racks · YouTube scout · Ableton Link.
(function(){
if(typeof S==='undefined'||typeof F==='undefined')return;
const KEYS24=(()=>{const B=['B','F#','Db','Ab','Eb','Bb','F','C','G','D','A','E'],A=['Abm','Ebm','Bbm','Fm','Cm','Gm','Dm','Am','Em','Bm','F#m','Dbm'];
 const o=[];for(let k=0;k<12;k++){o.push([`${k+1}A`,A[k]]);o.push([`${k+1}B`,B[k]])}return o})();
const keyFromCam=c=>(KEYS24.find(([k])=>k===c)||[])[1]||'';
const camOfKey=n=>(KEYS24.find(([,k])=>k===n)||[])[0]||'';
const catColor=c=>getComputedStyle(document.documentElement).getPropertyValue('--'+AB[c]).trim()||'#888';
const sleep=ms=>new Promise(r=>setTimeout(r,ms));
// a request that never got an answer (fetch's TypeError: the connection dropped, a busy machine) is sent again, twice at
// most, a little later: else one lost request left a mixer part undealt or silent. An answer with an error is final.
async function api(path,body){let r;for(let k=0;;k++){try{r=await fetch(path,body?{method:'POST',body:JSON.stringify(body)}:undefined);break}
  catch(e){if(!(e instanceof TypeError)||k>=2)throw e;await sleep(400*3**k)}}
 const j=await r.json();if(j&&j.error)throw new Error(j.error);return j}

// ================= project mode =================
const PROJ=Object.assign({on:false,key:'',bpm:0,link:false,linkTransport:false},(()=>{try{return JSON.parse(localStorage.getItem('atlasProj')||'{}')}catch(e){return{}}})());
window.PROJ=PROJ;
const conformURL=(path,key,bpm)=>`api/conform?path=${encodeURIComponent(path)}&key=${encodeURIComponent(key||'')}&bpm=${bpm||''}`;
const purl=path=>PROJ.on&&SERVED&&(PROJ.key||PROJ.bpm)?conformURL(path,PROJ.key,PROJ.bpm):url(path);
const projTag=()=>PROJ.on&&(PROJ.key||PROJ.bpm)?` → ${[PROJ.key,PROJ.bpm?PROJ.bpm+' bpm':''].filter(Boolean).join(' · ')}`:'';
function setProj(patch,settle=300){const before=PROJ.key+'|'+PROJ.bpm;Object.assign(PROJ,patch);try{localStorage.setItem('atlasProj',JSON.stringify(PROJ))}catch(e){}
 drawProj();if(PROJ.key+'|'+PROJ.bpm!==before){skReloadSoon(settle);if(st.sel!=null&&$('pjinfo'))projInfo(st.sel)}}
const top=document.querySelector('.top');
top.insertAdjacentHTML('afterend',`<div class="projbar" id="projbar"><b>Project</b>
 key <select id="pjkey"><option value="">—</option>${KEYS24.map(([c,n])=>`<option value="${n}">${c} · ${n}</option>`).join('')}</select>
 tempo <input id="pjbpm" type="number" step="0.1" min="40" max="220" placeholder="bpm" style="width:72px">
 <label title="every preview, variation and 'play together' is pitched/stretched into the project key & tempo"><input type="checkbox" id="pjon"> play everything in the project key/tempo</label>
 <button id="pjlink" class="tbtn" title="follow Ableton Live's tempo via Link (turn on Link in Live's top bar)">🔗 Live</button>${hq('project')}
 <label class="sub" title="start/stop the sketchpad with Live's transport (Live: Link → Start Stop Sync)"><input type="checkbox" id="pjlt"> start/stop with Live</label>
 <span class="lk" id="pjlk"></span><span style="flex:1"></span><button id="skbtn" class="tbtn">🎛 sketchpad (0)</button></div>
 <div id="sbanner" class="prov sbanner" hidden></div>`);
function drawProj(){$('pjkey').value=PROJ.key||'';$('pjbpm').value=PROJ.bpm||'';$('pjon').checked=!!PROJ.on;$('pjlink').classList.toggle('on',!!PROJ.link);$('pjlt').checked=!!PROJ.linkTransport;
 $('skbtn').textContent=`🎛 sketchpad (${SK.lanes.length})`;$('skbtn').classList.toggle('on',SK.open)}
$('pjkey').onchange=e=>setProj({key:e.target.value});
$('pjbpm').onchange=e=>setProj({bpm:Math.max(0,+e.target.value||0)});
$('pjon').onchange=e=>{setProj({on:e.target.checked});if(e.target.checked&&!PROJ.key&&!PROJ.bpm)toast('set a key and/or tempo for the project');stopAll()};
$('pjlink').onclick=()=>{setProj({link:!PROJ.link});if(PROJ.link)linkPoll();else $('pjlk').textContent=''};
$('pjlt').onchange=e=>setProj({linkTransport:e.target.checked});
// playback that respects the project (overrides the main script's players)
function cancelPreview(a){a.removeAttribute('src');a.load()}
toggle=function(i,btn,{loop=true,exclusive=true}={}){
 if(players.has(i)){const a=players.get(i);a.pause();endListen(i,a);players.delete(i);
  if(a instanceof HTMLAudioElement&&a.readyState<4)cancelPreview(a);mark();return}
 if(exclusive)stopAll();
 const a=new Audio(purl(S[i][F.path]));a.loop=loop&&S[i][F.kind]!=='oneshot';a.onended=()=>{endListen(i,a);players.delete(i);mark()};
 a.play().catch(()=>{});players.set(i,a);beginListen(i,S[i][F.path]);setNP(S[i][F.path],S[i][F.id],lbl(i)+projTag(),i);mark()};
playTogether=function(ids){stopAll();const as=ids.map(i=>{const a=new Audio(purl(S[i][F.path]));a.loop=S[i][F.kind]!=='oneshot';a.volume=.8;players.set(i,a);return a});
 setNP(S[ids[ids.length-1]][F.path],S[ids[ids.length-1]][F.id],'together: '+ids.map(i=>S[i][F.artist]).join(' + ')+projTag(),ids[ids.length-1]);
 // a file that fails to load must not hold up the rest: play what loaded, name what didn't
 Promise.all(as.map(a=>new Promise(r=>{a.oncanplaythrough=()=>r(true);a.onerror=()=>r(false);a.load()}))).then(ok=>{
  if(!as.every((a,k)=>players.get(ids[k])===a))return;
  const bad=ids.filter((i,k)=>!ok[k]);bad.forEach(i=>players.delete(i));
  as.forEach((a,k)=>{if(ok[k])a.play().catch(()=>{})});mark();
  if(bad.length)toast(`couldn't load: ${bad.map(i=>S[i][F.artist]||S[i][F.id]).join(', ')}`)})};
playVar=function(k){const rows=[...document.querySelectorAll('#vars .vrow')];if(!rows.length)return;k=Math.max(0,Math.min(rows.length-1,k));vcur=k;
 const b=rows[k].querySelector('[data-vp]');stopAll();const a=new Audio(purl(b.dataset.vp));a.loop=true;a.play().catch(()=>{});players.set('v'+k,a);beginListen('v'+k,b.dataset.vp);
 if(st.sel!=null)setNP(b.dataset.vp,S[st.sel][F.id],`${S[st.sel][F.artist]} — ${S[st.sel][F.title]} · variation ${String(k).padStart(2,'0')}${projTag()}`,st.sel);
 rows.forEach((r,j)=>{r.style.background=j===k?'#1f2630':'';r.querySelector('.play').classList.toggle('playing',j===k)});rows[k].scrollIntoView({block:'nearest'})};
async function projInfo(i){const el=$('pjinfo');if(!el)return;if(!PROJ.key&&!PROJ.bpm){el.textContent='';return}
 try{const r=await api(`api/conform/info?path=${encodeURIComponent(S[i][F.path])}&key=${encodeURIComponent(PROJ.key)}&bpm=${PROJ.bpm||''}`);
  const parts=[];if(r.semis)parts.push(`${r.semis>0?'+':''}${r.semis} st`);if(Math.abs(r.time-1)>1e-3)parts.push(`stretch ×${(+r.time).toFixed(3)}`);
  el.textContent=`in your project (${[PROJ.key,PROJ.bpm&&PROJ.bpm+' bpm'].filter(Boolean).join(' · ')}): ${parts.length?parts.join(', '):'fits as is'}${r.key?' → '+r.key:''}`}catch(e){el.textContent=''}}

// ================= Link =================
const LINK={ok:false,peers:0,tempo:0,ref:null,wasPlaying:false};
let linkT=null;
async function linkPoll(){clearTimeout(linkT);if(!PROJ.link||!SERVED)return;
 try{const t0=performance.now(),r=await api('api/link'),t1=performance.now();
  if(!r.ok){$('pjlk').textContent='Link: '+r.error}else{
   Object.assign(LINK,{ok:true,peers:r.peers,tempo:r.tempo,ref:{perf:(t0+t1)/2,beat:r.beat}});
   $('pjlk').className='lk'+(r.peers?' on':'');$('pjlk').textContent=r.peers?`Live: ${r.tempo.toFixed(1)} bpm · ${r.playing?'playing':'stopped'}`:'Link on — enable Link in Live';
   if(r.peers&&Math.abs(r.tempo-(PROJ.bpm||0))>0.05)setProj({bpm:+r.tempo.toFixed(2)},1000);
   if(PROJ.linkTransport&&r.peers){if(r.playing&&!LINK.wasPlaying&&SK.lanes.length&&!SK.playing)skPlay();if(!r.playing&&LINK.wasPlaying&&(SK.playing||reloadPlay))skStop()}
   LINK.wasPlaying=!!r.playing}}catch(e){$('pjlk').textContent='Link unavailable'}
 linkT=setTimeout(linkPoll,300)}
function linkNextBar(){// AudioContext time of Live's next bar line
 if(!(PROJ.link&&LINK.ok&&LINK.peers&&LINK.ref))return AC.currentTime+0.06;
 const beatNow=LINK.ref.beat+(performance.now()-LINK.ref.perf)/1000*LINK.tempo/60,next=Math.ceil(beatNow/4+1e-4)*4;
 let t=AC.currentTime+(next-beatNow)*60/LINK.tempo-(AC.outputLatency||AC.baseLatency||0);if(t<AC.currentTime+0.03)t+=240/LINK.tempo;return t}

// ================= sound search & reference search =================
let SOUND=null;
document.getElementById('search').insertAdjacentHTML('afterend',`<button id="sndbtn" class="tbtn" title="search by what it sounds like (CLAP): e.g. “lonely female voice, distant” · add -word to push away">≈ by sound</button><button id="refbtn" class="tbtn" title="find samples that feel like a reference track (never sampled)">🎧 feels like…</button><button id="mybtn" class="tbtn" title="drop in a bounce of your own track: samples that would fit into it (key, tempo, sound)">🎚 fits my track</button>${hq('sound')}`);
let soundMode=false;
$('sndbtn').onclick=()=>{soundMode=!soundMode;$('sndbtn').classList.toggle('on',soundMode);$('search').placeholder=soundMode?'describe a sound, press Enter — e.g. “lonely female voice, distant, rainy night”':'search artist, title, mood, instrument, id…';
 if(!soundMode&&SOUND&&!SOUND.ref){SOUND=null;render()}if(soundMode&&$('search').value.trim())soundSearch($('search').value.trim());$('search').focus()};
$('search').addEventListener('keydown',e=>{if(e.key==='Enter'&&soundMode&&$('search').value.trim()){e.preventDefault();soundSearch($('search').value.trim())}});
async function soundSearch(q){if(!SERVED){toast('sound search needs the local server');return}toast(`listening for “${q}”…`);
 try{const r=await api('api/search?q='+encodeURIComponent(q));SOUND={label:`sounds like “${q}”`,score:new Map(r.results.map((x,k)=>[x.path,r.results.length-k])),at:null};
  setTab('S');st.shown=200;render()}catch(e){toast('search failed: '+e.message)}}
$('refbtn').onclick=()=>{if(!SERVED){toast('needs the local server');return}
 modal(`<h2 style="margin:0">Find samples that feel like a track</h2><div class="sub">A YouTube/SoundCloud URL, an audio file path, or “artist – title” from your library (e.g. <i>Burial – Archangel</i>). The reference is only listened to — never sampled, never added. Results come from your own library, minus cuts of the reference itself.</div>
 <input id="refIn" style="width:100%" placeholder="Burial – Archangel   ·   https://…   ·   /path/to/track.mp3"><div class="edrow"><button id="refGo" class="pill">find</button><button data-close>close</button></div><div id="refMsg" class="sub"></div>`);
 $('refIn').focus();$('refIn').onkeydown=e=>{if(e.key==='Enter')$('refGo').click()};
 $('refGo').onclick=async()=>{const t=$('refIn').value.trim();if(!t)return;$('refMsg').textContent='listening to the reference… (10–60 s; a URL has to download first)';$('refGo').disabled=true;
  try{const r=await api('api/refsearch',{target:t});SOUND={ref:true,label:`feels like ${r.reference}`,score:new Map(r.results.map((x,k)=>[x.path,r.results.length-k])),at:new Map(r.results.map(x=>[x.path,x.at]))};
   $('modal').hidden=true;setTab('S');st.shown=200;render()}catch(e){$('refMsg').textContent='error: '+e.message}finally{$('refGo')&&($('refGo').disabled=false)}}};
const _filtered=filtered;
filtered=function(){const blank=soundMode||(SOUND&&SOUND.ref);if(!blank&&(!SOUND||st.tab!=='S'&&st.tab!=='G'))return _filtered();const el=$('search'),v=el.value;if(blank)el.value='';let out;try{out=_filtered()}finally{el.value=v}
 if(!SOUND||st.tab!=='S'&&st.tab!=='G')return out;return out.filter(i=>SOUND.score.has(S[i][F.path])).sort((a,b)=>SOUND.score.get(S[b][F.path])-SOUND.score.get(S[a][F.path]))};
function drawSBanner(){const b=$('sbanner');if(!SOUND||!(st.tab==='S'||st.tab==='G')){b.hidden=true;return}b.hidden=false;
 b.innerHTML=`≈ <b>${esc(SOUND.label)}</b> — ${SOUND.mine?'best fit first':'closest first'}; your other filters still apply &nbsp;${SOUND.mine?`<button id="myproj" title="conform the sketchpad and exports to your track">use ${esc(SOUND.mine.key)} · ${SOUND.mine.bpm} bpm as the project</button> `:''}<button id="sclear">✕ clear</button>`;$('sclear').onclick=()=>{SOUND=null;if(soundMode)$('sndbtn').click();render()}}

// ================= tabs: crate · galaxy · scout =================
$('tabS').insertAdjacentHTML('afterend',`<button id="tabC" title="today's crate: 20 picks for you + wildcards">🎲 Crate</button>`);
document.querySelector('.tabs').insertAdjacentHTML('beforeend',`<button id="tabG" title="every sample on a map by sound">🌌 Galaxy</button><button id="tabY" title="scout YouTube for raw singing">🔭 Scout</button>`);
const MYTABS={C:'tabC',G:'tabG',Y:'tabY'};
function setTab(k){st.tab=k;document.querySelectorAll('.tabs button').forEach(b=>b.classList.remove('on'));const id=tabs[k]||MYTABS[k];if($(id))$(id).classList.add('on');render()}
Object.entries(MYTABS).forEach(([k,id])=>$(id).onclick=()=>setTab(k));
Object.values(tabs).forEach(id=>$(id).addEventListener('click',()=>Object.values(MYTABS).forEach(m=>$(m).classList.remove('on'))));
const _render=render;
render=function(){document.body.classList.toggle('wide',st.tab==='Y');drawSBanner();if('CGY'.includes(st.tab)&&typeof drawCats==='function')drawCats();if(st.tab==='C'){paintWheel();drawBanner();return renderCrate()}if(st.tab==='G'){paintWheel();drawBanner();return renderGalaxy()}
 if(st.tab==='Y'){paintWheel();drawBanner();return renderScout()}
 if(st.tab==='F'&&FAVVIEW==='sets'&&SERVED){paintWheel();drawBanner();return renderSets()}
 if(st.tab==='F'&&FAVVIEW==='cols'&&SERVED){paintWheel();drawBanner();return renderCollections()}
 _render();if(st.tab==='K')renderKitExtras();if(st.tab==='F'&&SERVED)$('list').insertAdjacentHTML('afterbegin',favViewBar());if(st.tab==='S'&&SOUND&&SOUND.at)annotateAt()};
function annotateAt(){document.querySelectorAll('#list .row[data-i]').forEach(r=>{const p=S[+r.dataset.i][F.path],a=SOUND.at.get(p);const m=r.querySelector('.meta');
 if(a&&m&&!m.dataset.at){m.dataset.at=1;m.insertAdjacentHTML('beforeend',` · <span style="color:var(--acc)">${SOUND.why?esc(a):'like the reference @ '+a}</span>`)}})}
// ---------- 🎚 fits my track: samples that would fit into your own song (mytrack.py). The file is only analysed.
$('mybtn').onclick=()=>{if(!SERVED){toast('needs the local server');return}
 modal(`<h2 style="margin:0">Samples that fit my track</h2><div class="sub">Drop a bounce of something you're making (WAV, AIFF, MP3…), or paste its path. Its key and tempo are detected and the library is ranked by what would fit into it: key (how far a sample has to move), tempo for loops, and sound. The file is only listened to: analysed here and deleted, never added or sent anywhere.</div>
 <div id="mydrop" class="mydrop">drop the audio file here<br><span class="sub">or</span> <input id="myfile" type="file" accept="audio/*"></div>
 <input id="myIn" style="width:100%" placeholder="/path/to/my bounce.wav"><div class="edrow"><button id="myGo" class="pill">find</button><button data-close>close</button></div><div id="myMsg" class="sub"></div>`);
 const go=async body=>{$('myMsg').textContent='listening… (10–40 s: key, tempo, and its sound against every sample)';$('myGo').disabled=true;
  try{const r=await api('api/mytrack',body);
   SOUND={mine:r,why:true,label:`fits ${r.name} · ${r.key} (${r.camelot}) · ${r.bpm} bpm${r.tempo_sure?'':' (tempo unsure)'}`,score:new Map(r.results.map((x,k)=>[x.path,r.results.length-k])),at:new Map(r.results.map(x=>[x.path,x.why]))};
   $('modal').hidden=true;setTab('S');st.shown=200;render()}catch(e){$('myMsg').textContent='error: '+e.message}finally{$('myGo')&&($('myGo').disabled=false)}};
 const send=f=>{const rd=new FileReader();rd.onload=()=>go({name:f.name,b64:rd.result});$('myMsg').textContent='reading '+f.name+'…';rd.readAsDataURL(f)};
 const dz=$('mydrop');dz.ondragover=e=>{e.preventDefault();dz.classList.add('on')};dz.ondragleave=()=>dz.classList.remove('on');
 dz.ondrop=e=>{e.preventDefault();dz.classList.remove('on');const f=e.dataTransfer.files[0];if(f)send(f)};
 $('myfile').onchange=e=>{const f=e.target.files[0];if(f)send(f)};
 $('myIn').onkeydown=e=>{if(e.key==='Enter')$('myGo').click()};$('myGo').onclick=()=>{const t=$('myIn').value.trim();if(t)go({file:t})}};
// the banner offers the track's key and tempo as the project's (so the sketchpad and exports conform to it)
document.addEventListener('click',e=>{if(!e.target.closest('#myproj')||!SOUND||!SOUND.mine)return;const r=SOUND.mine;
 setProj({key:r.key,...(PROJ.link&&LINK.peers?{}:{bpm:r.bpm})});toast(`project set to ${r.key} · ${PROJ.bpm} bpm`)},true);
// rows get a ＋ (add to sketchpad)
const _rowHTML=rowHTML;
rowHTML=function(i){return _rowHTML(i).replace('<span class="id"',`<button class="xp" data-sk="${i}" title="add to the sketchpad">＋</button><span class="id"`)};

// ---------- daily crate
function rng(seed){let a=0;for(const c of seed)a=(a*31+c.charCodeAt(0))|0;return()=>{a|=0;a=a+0x6D2B79F5|0;let t=Math.imul(a^a>>>15,1|a);t=t+Math.imul(t^t>>>7,61|t)^t;return((t^t>>>14)>>>0)/4294967296}}
// a pad's tune: semitones and cents in one number (tape-style); two sliders, whole semitones and the cents between
// (on window: the sketchpad's drum lane and the Mashup drum rack use them)
window.tuneCt=v=>{v=+v||0;return Math.round((v-Math.round(v))*100)};
window.tuneTxt=v=>{v=+v||0;const w=Math.round(v),c=tuneCt(v);return (w>0?'+':'')+w+' st'+(c?` ${c>0?'+':'−'}${Math.abs(c)} ct`:'')};
window.tuneSet=(t,v)=>{const w=Math.round(+v||0),c=tuneCt(v);return +(t.dataset.fine?w+(+t.value)/100:+t.value+c/100).toFixed(2)};
function lsj(k,d){try{return JSON.parse(localStorage.getItem(k)||'null')??d}catch(e){return d}}
// which sample types the crate draws from: [] = all (the default); remembered per browser
const crateMix=()=>lsj('atlasCrateMix',[]);
function buildCrate(force){const day=new Date().toLocaleDateString('en-CA');const saved=lsj('atlasCrate',null),mix=crateMix();
 if(!force&&saved&&saved.day===day&&saved.paths&&saved.paths.length&&String(saved.mix||[])===String(mix))return saved;
 const n=(saved&&saved.day===day?saved.n||0:0)+(force?1:0),R=rng(day+':'+n),seen=new Set(lsj('atlasCrateSeen',[]));
 const rated=new Set([...FAV.keys(),...TASTE.disliked]);
 const pool=S.map((s,i)=>i).filter(i=>{const s=S[i];return !rated.has(s[F.path])&&!seen.has(s[F.path])&&!st.excl.has(s[F.genre])&&s[F.q]>=0.45&&!s[F.path].startsWith('_Reference')&&!s[F.parent]&&(!mix.length||mix.includes(s[F.cat]))});
 const sc=i=>TASTE.score[S[i][F.path]]??(S[i][F.q]-1),ds=i=>TASTE.discover[S[i][F.path]]??R();
 const pick=(list,k,out,byT,byA)=>{for(const i of list){if(out.length>=k)break;const t=S[i][F.tid],a=S[i][F.artist];if(byT.has(t)||(byA.get(a)||0)>=2)continue;byT.add(t);byA.set(a,(byA.get(a)||0)+1);out.push(i)}return out};
 const byT=new Set(),byA=new Map();
 const you=pick(pool.slice().sort((a,b)=>sc(b)-sc(a)+(R()-.5)*0.15),14,[],byT,byA);
 const disc=pool.slice().sort((a,b)=>ds(b)-ds(a)).slice(30,900);for(let k=disc.length-1;k>0;k--){const j=Math.floor(R()*(k+1));[disc[k],disc[j]]=[disc[j],disc[k]]}
 const wild=pick(disc,6,[],byT,byA);
 const c={day,n,mix,paths:you.map(i=>S[i][F.path]),wild:wild.map(i=>S[i][F.path])};try{localStorage.setItem('atlasCrate',JSON.stringify(c));
  localStorage.setItem('atlasCrateSeen',JSON.stringify([...seen,...c.paths,...c.wild].slice(-3000)))}catch(e){}return c}
function renderCrate(){const c=buildCrate(false),all=[...c.paths,...c.wild],ids=p=>p.map(x=>byPath.get(x)).filter(x=>x!=null);
 const done=all.filter(p=>FAV.has(p)||TASTE.disliked.has(p)).length;
 $('count').textContent=`today's crate · ${done}/${all.length} rated`+(TASTE.n?` · taste model: ${TASTE.n} ratings`:'');
 const mix=crateMix(),cats=Object.keys(D.subtypes).filter(c=>S.some(s=>s[F.cat]===c));
 $('list').innerHTML=`<div class="crateprog"><i style="width:${all.length?done/all.length*100:0}%"></i></div>
 <div class="chips" style="margin:0 16px 12px;display:flex;gap:6px;flex-wrap:wrap;align-items:center"><span class="sub">In this crate:</span>
 <button data-crmix="" class="${mix.length?'':'on'}" title="every type (the default)">All</button>${cats.map(c=>`<button data-crmix="${esc(c)}" class="${mix.includes(c)?'on':''}" title="${esc(c)}"><span class="badge" style="background:${col(c)}">${AB[c]}</span>${esc(c.replace('Atmospheres','Atmos'))}</button>`).join('')}
 <span class="sub">pick one or more</span></div>
 <div class="kit"><h3><span>For you — what the taste model rates highest that you haven't heard${hq('crate')}</span><button id="crnew" title="a fresh crate">↻ new crate</button></h3>${ids(c.paths).map(rowHTML).join('')||(mix.length?'<div class="empty">No unheard samples of these types left. Add another type.</div>':'<div class="empty">rate a few samples first</div>')}</div>
 <div class="kit"><h3><span>Wildcards — outside your usual, picked to teach the model fastest</span></h3>${ids(c.wild).map(rowHTML).join('')}</div>
 <div class="hint" style="margin:0 16px 16px">★ and ✕ train the taste model; a new crate appears each day. Already-crated samples don't come back.</div>`;
 $('crnew').onclick=()=>{buildCrate(true);renderCrate()};
 $('list').querySelectorAll('[data-crmix]').forEach(b=>b.onclick=()=>{const v=b.dataset.crmix;let m=crateMix();
  m=v===''?[]:m.includes(v)?m.filter(x=>x!==v):[...m,v];try{localStorage.setItem('atlasCrateMix',JSON.stringify(m))}catch(e){}buildCrate(true);renderCrate()});mark()}

// ---------- 🧩 sets: favourites that fit together (sets.py), on the Favorites tab
let FAVVIEW=lsj('atlasFavView','list'),SETS=null;
const favViewBar=()=>`<div class="chips" style="margin:0 16px 10px;display:flex;gap:6px;align-items:center"><span class="sub">View:</span><button data-favview="list" class="${FAVVIEW==='list'?'on':''}">★ list</button><button data-favview="sets" class="${FAVVIEW==='sets'?'on':''}" title="your favourites grouped into sets that fit together, and what would complete each">🧩 sets that fit together</button><button data-favview="cols" class="${FAVVIEW==='cols'?'on':''}" title="collections: samples saved for a project you have in mind">📁 collections</button></div>`;
document.addEventListener('click',e=>{const b=e.target.closest('[data-favview]');if(!b)return;FAVVIEW=b.dataset.favview;try{localStorage.setItem('atlasFavView',JSON.stringify(FAVVIEW))}catch(err){}render()});
async function renderSets(){const L=$('list');$('count').textContent='your favourites, grouped into sets that fit together';
 const key=[...FAV.keys()].sort().join('|');
 if(!SETS||SETS.key!==key){L.innerHTML=favViewBar()+'<div class="sub" style="margin:12px 16px">grouping your favourites…</div>';
  try{SETS=await api('api/sets');SETS.key=key}catch(e){L.innerHTML=favViewBar()+`<div class="empty">couldn't group them: ${esc(e.message)}</div>`;return}}
 if(st.tab!=='F'||FAVVIEW!=='sets')return;
 const ids=ps=>ps.map(p=>byPath.get(p)).filter(i=>i!=null&&!GONE.has(i));
 L.innerHTML=favViewBar()+`<div class="hint" style="margin:0 16px 12px">Every pair in a set fits: key (and the notes actually played), tempo for loops, role and sound, scored like "goes well with". ${SETS.loose?`${SETS.loose} favourites don't fit a set strongly yet; starring more fills them in.`:''}</div>`
  +(SETS.sets.length?SETS.sets.map((s,k)=>{const m=ids(s.members),c=s.complete.filter(x=>byPath.has(x.path)&&!GONE.has(byPath.get(x.path)));
   return `<div class="kit"><h3><span>Set ${k+1} · ${esc(s.name)} <span class="sub">${m.length} samples · every pair fits ≥ ${Math.round(s.weakest*100)}%</span></span><button data-setplay="${k}">▶ play together</button> <button data-setsk="${k}" title="open the set in the sketchpad">🎛 sketch</button> <button data-setexp="${k}">⇩ export</button></h3>
   ${m.map(rowHTML).join('')}
   ${c.length?`<div class="sub" style="margin:10px 0 4px">Would complete it, from the rest of your library (fits every sample above):</div>${c.map(x=>{const i=byPath.get(x.path);return rowHTML(i).replace('<div class="meta">',`<div class="meta">${x.new_role?'<span style="color:var(--acc)">adds a new role</span> · ':''}fit ${Math.round(x.fit*100)}% · `)}).join('')}`:''}</div>`}).join('')
   :'<div class="empty">No sets yet: star a few more samples that sound good together.</div>');mark()}
document.addEventListener('click',async e=>{const b=e.target.closest('[data-setplay],[data-setsk],[data-setexp]');if(!b||!SETS)return;e.stopPropagation();
 const k=+(b.dataset.setplay??b.dataset.setsk??b.dataset.setexp),s=SETS.sets[k],m=s.members.map(p=>byPath.get(p)).filter(i=>i!=null&&!GONE.has(i));
 if(b.dataset.setplay!=null){playTogether(m);return}
 if(b.dataset.setsk!=null){skReplace(`Set ${k+1} · ${s.name}`,m);return}
 b.textContent='exporting…';try{const r=await api('api/export',{scope:'paths',paths:m.map(i=>S[i][F.path]),name:`Set ${k+1} ${s.name}`.replace(/[^\w #·-]/g,'')});b.textContent=`exported ${r.count} ✓`}catch(err){b.textContent='error'}},true);

// ---------- 📁 collections: samples saved with a project in mind (collections_.py)
let COLS=[],COLLAST=lsj('atlasColLast','');
const colsOf=p=>COLS.filter(c=>c.set.has(p)).map(c=>c.name);
async function colLoad(){if(!SERVED)return;try{COLS=(await api('api/collections')).map(c=>({...c,set:new Set(c.paths)}))}catch(e){COLS=[]}
 document.querySelectorAll('[data-col]').forEach(b=>b.classList.toggle('on',colsOf(b.dataset.colp).length>0))}
const colBtn=(i,big)=>SERVED?`<button class="${big?'':'xp '}${colsOf(S[i][F.path]).length?'on':''}" data-col="${i}" data-colp="${esc(S[i][F.path])}" title="add to a collection (a project you have in mind)">📁${big?' collection':''}</button>`:'';
async function colToggle(name,i,on){const p=S[i][F.path];
 await api(`api/collections/${on?'add':'remove'}`,{name,path:p,id:S[i][F.id]});COLLAST=name;try{localStorage.setItem('atlasColLast',JSON.stringify(name))}catch(e){}
 await colLoad();
 if(!window.ACT_QUIET)actPush(`${on?'added':'removed'} ${nameOf(p)} ${on?'to':'from'} “${name}”`,()=>colToggle(name,i,!on),!on);else return;
 if(on)toast(`added to “${name}”`)}
function colPop(b){const i=+b.dataset.col,p=S[i][F.path];let pop=$('colpop');if(!pop){pop=document.createElement('div');pop.id='colpop';pop.className='colpop';document.body.appendChild(pop)}
 const names=COLS.map(c=>c.name).sort((a,c)=>(c===COLLAST)-(a===COLLAST)),mine=new Set(colsOf(p));
 pop.innerHTML=`<div class="sub" style="margin-bottom:6px">Collections for this sample</div>${names.map(n=>`<label class="colrow"><input type="checkbox" data-colname="${esc(n)}" ${mine.has(n)?'checked':''}> ${esc(n)} <span class="sub">${COLS.find(c=>c.name===n).n}</span></label>`).join('')||'<div class="sub">none yet</div>'}
 <div style="display:flex;gap:6px;margin-top:8px"><input id="colnew" placeholder="new collection, e.g. Night drive EP" style="flex:1;min-width:0"><button id="colmk">＋</button></div>`;
 const r=b.getBoundingClientRect();pop.style.left=Math.max(8,Math.min(innerWidth-280,r.left-120))+'px';pop.style.top=(r.bottom+6+scrollY)+'px';pop.hidden=false;pop.dataset.i=i;
 pop.onchange=async e=>{const n=e.target.dataset.colname;if(n!=null)await colToggle(n,i,e.target.checked)};
 const mk=async()=>{const n=$('colnew').value.trim();if(!n)return;await colToggle(n,i,true);colPop(b)};$('colmk').onclick=mk;$('colnew').onkeydown=e=>{if(e.key==='Enter')mk()};setTimeout(()=>$('colnew').focus(),0)}
document.addEventListener('click',e=>{const b=e.target.closest('[data-col]');const pop=$('colpop');
 if(b){e.stopPropagation();e.preventDefault();if(pop&&!pop.hidden&&+pop.dataset.i===+b.dataset.col){pop.hidden=true;return}colPop(b);return}
 if(pop&&!pop.hidden&&!e.target.closest('#colpop'))pop.hidden=true},true);
// rows and the sample panel get 📁
const _rowHTMLc=rowHTML;rowHTML=function(i){return _rowHTMLc(i).replace('<span class="id"',colBtn(i)+'<span class="id"')};
const _selectC=select;select=function(i,from){_selectC(i,from);
 if(SERVED&&S[i][F.cat]==='Percussion'&&S[i][F.kind]==='loop'){const xb=document.querySelector('#detail [data-xp]');if(xb&&!$('sliceit'))xb.insertAdjacentHTML('afterend',`<button id="sliceit" title="slice this loop at its hits into pads of the sketchpad's drum lane, each on its step, so you can re-sequence it">🥁 slice into pads</button>`)}
 if(SERVED&&TASTE.loaded){const xb=document.querySelector('#detail [data-xp]');if(xb&&!$('whybtn')){xb.parentNode.insertAdjacentHTML('afterend',`<div id="whybox" class="prov" hidden></div>`);
  xb.insertAdjacentHTML('afterend',`<button id="whybtn" title="why the taste model ranks this where it does">💡 why this?</button>`);if(WHY_OPEN)whyShow(i)}}
 const SC=D.sections||{};if(SC[i]){const m=document.querySelector('#detail .meta');if(m&&!m.querySelector('.secb'))m.insertAdjacentHTML('afterbegin',`<span class="badge secb" title="where in the song it comes from (All-In-One)">from the ${esc({inst:'instrumental break'}[SC[i]]||SC[i])}</span> `)}
 if(LOOPS[i]&&S[i][F.kind]!=='loop'){const xb=document.querySelector('#detail [data-xp]'),lp=LOOPS[i];if(xb&&!$('holdit'))xb.insertAdjacentHTML('afterend',`<button id="holdit" data-i="${i}" title="play it and hold it on its seamless loop (${lp[0].toFixed(1)}–${lp[1].toFixed(1)} s) until you stop it: how it sustains in a sampler">∞ hold</button>`)}
 const CH=D.chords||{};if(CH[i]){const m=document.querySelector('#detail .meta');if(m&&!m.querySelector('.chb'))m.insertAdjacentHTML('afterbegin',`<span class="badge chb" title="its own chords (madmom's chord recognizer)">${CH[i].map(esc).join(' → ')}</span> `)}
 if(SERVED&&['Pads & Atmospheres','Strings & Orchestral','Chords & Keys','Vocal Atmospheres'].includes(S[i][F.cat])&&S[i][F.kind]!=='oneshot'){const xb=document.querySelector('#detail [data-xp]');
  if(xb&&!$('playit'))xb.insertAdjacentHTML('afterend',`<button id="playit" data-i="${i}" title="for Live: a Simpler instrument tuned to its chord (each key plays it from that note, holding on its loop), and its chords as a MIDI clip to start from">🎹 playable</button>`)}
 if(SERVED){const xb=document.querySelector('#detail [data-xp]');if(xb&&!$('reveal'))xb.insertAdjacentHTML('afterend',`<button id="reveal" title="show the file in Finder, selected: drag it from there into Live (or anywhere)">↗ Finder</button>`)}
 if(SERVED){const rv=$('reveal');if(rv&&!$('dragpad'))rv.insertAdjacentHTML('afterend',`<button id="dragpad" title="a small window that holds this sample as a real file: drag it from there straight into Live (it follows the sample you select)">⇱ to Live</button>`);dragpadFollow(i)}
 if(SERVED&&S[i][F.cat]==='Percussion'&&S[i][F.kind]!=='loop'){const xb=document.querySelector('#detail [data-xp]');if(xb&&!$('kitaround'))xb.insertAdjacentHTML('afterend',`<button id="kitaround" title="start (or add to) the sketchpad's drum lane with this hit, then find the rest of a kit that sounds like it">🥁 build a kit around this</button>`)}const xb=document.querySelector('#detail [data-xp]');if(xb&&SERVED&&!$('detail').querySelector('[data-col]'))xb.insertAdjacentHTML('afterend',colBtn(i,true))};
// the Favorites tab's 📁 view
let COLSEL=lsj('atlasColSel','');
async function renderCollections(){const L=$('list');await colLoad();if(st.tab!=='F'||FAVVIEW!=='cols')return;
 if(!COLS.some(c=>c.name===COLSEL))COLSEL=(COLS[0]||{}).name||'';const c=COLS.find(x=>x.name===COLSEL);
 $('count').textContent=`${COLS.length} collection${COLS.length===1?'':'s'}`+(SERVED?' · also in SampleLibrary/Collections':'');
 const ids=c?c.paths.map(p=>byPath.get(p)).filter(i=>i!=null&&!GONE.has(i)):[];
 L.innerHTML=favViewBar()+(COLS.length?`<div class="chips" style="margin:0 16px 12px;display:flex;gap:6px;flex-wrap:wrap">${COLS.map(x=>`<button data-colsel="${esc(x.name)}" class="${x.name===COLSEL?'on':''}">📁 ${esc(x.name)} <span class="sub">${x.n}</span></button>`).join('')}</div>`:'')
  +(c?`<div class="kit"><h3><span>📁 ${esc(c.name)} <span class="sub">${ids.length} samples</span></span><button data-colplay>▶ play together</button> <button data-colsk title="open it in the sketchpad (drum hits go to the drum lane)">🎛 sketch</button> <button data-colexp>⇩ export</button> <button data-colsets title="its samples grouped into sets that fit together">🧩 sets</button> <button data-colren>rename</button> <button data-coldel title="removes the collection, not the samples">delete</button></h3>
   <div id="colsets"></div>${ids.map(rowHTML).join('')||'<div class="empty">Empty: add samples with 📁</div>'}</div>`
  :`<div class="empty">No collections yet. Click 📁 on any sample (or press C while one plays) to save it to a collection for a project you have in mind.</div>`);mark()}
document.addEventListener('click',async e=>{const t=e.target.closest('[data-colsel],[data-colplay],[data-colsk],[data-colexp],[data-colsets],[data-colren],[data-coldel]');if(!t)return;e.stopPropagation();
 if(t.dataset.colsel!=null){COLSEL=t.dataset.colsel;try{localStorage.setItem('atlasColSel',JSON.stringify(COLSEL))}catch(err){}renderCollections();return}
 const c=COLS.find(x=>x.name===COLSEL);if(!c)return;const ids=c.paths.map(p=>byPath.get(p)).filter(i=>i!=null&&!GONE.has(i));
 if(t.dataset.colplay!=null){playTogether(ids);return}
 if(t.dataset.colsk!=null){skReplace(c.name,ids);return}
 if(t.dataset.colexp!=null){t.textContent='exporting…';try{const r=await api('api/export',{scope:'paths',paths:ids.map(i=>S[i][F.path]),name:c.name});t.textContent=`exported ${r.count} ✓`}catch(err){t.textContent='error'}return}
 if(t.dataset.colsets!=null){const box=$('colsets');box.innerHTML='<div class="sub">grouping…</div>';let r;try{r=await api('api/sets?collection='+encodeURIComponent(c.name))}catch(err){box.innerHTML='';toast(err.message);return}
  box.innerHTML=r.sets.length?r.sets.map((s,k)=>`<div class="sub" style="margin:6px 0 2px">🧩 set ${k+1} · ${esc(s.name)} · every pair fits ≥ ${Math.round(s.weakest*100)}% · ${s.members.length} samples</div>`).join('')+'<div class="sub" style="margin-bottom:8px">(the full sets view with play and sketch buttons is in 🧩 sets for favourites)</div>':`<div class="sub">${r.note||'no sets that fit tightly yet: add a few more samples'}</div>`;return}
 if(t.dataset.colren!=null){const n=window.prompt?prompt('New name',c.name):null;if(!n||n===c.name)return;try{await api('api/collections/rename',{name:c.name,new:n});COLSEL=n;renderCollections()}catch(err){toast(err.message)}return}
 if(t.dataset.coldel!=null){if(t.dataset.armed!=='1'){t.dataset.armed='1';t.textContent='delete? (samples stay)';setTimeout(()=>{t.dataset.armed='';t.textContent='delete'},3000);return}
  try{await api('api/collections/delete',{name:c.name})}catch(err){toast(err.message);return}COLSEL='';renderCollections()}},true);
colLoad();

// ---------- new samples appear while you work (live.py): no `digitalcrate build`, no reload
window.TASTE_AT=Date.now();  // when the page last asked for the taste ranking (it asks as it loads; window: for the tests)
if(typeof loadTaste==='function'){const _lt0=loadTaste;loadTaste=function(){window.TASTE_AT=Date.now();return _lt0.apply(this,arguments)}}
let LIVE_SINCE=BORN.reduce((a,b)=>Math.max(a,b||0),0);
// one look at a time: the timers skip while one is out; a forced look waits for it, then looks itself, and answers
// how many came in meanwhile (two looks at once both got the new rows, and the one second to land said none)
let LIVE_P=null,LIVE_N=0;
async function liveCheck(force){if(!SERVED||(document.hidden&&!force)||(LIVE_P&&!force))return 0;const n0=LIVE_N;
 while(LIVE_P)await LIVE_P;LIVE_P=liveLook().finally(()=>{LIVE_P=null});await LIVE_P;return LIVE_N-n0}
// the notice waits while another message is up (what you just did says so first), at most 15 s
const liveNote=(msg,k=0)=>{const t=$('toast');if(t&&!t.hidden&&k<30)return setTimeout(()=>liveNote(msg,k+1),500);toast(msg)};
async function liveLook(){let r;try{r=await api('api/live/new?since='+LIVE_SINCE)}catch(e){return}
 const add=r.samples.map((row,k)=>({row,parts:r.partners[k]||[],b:r.born[k]})).filter(x=>!BYID.has(x.row[F.id]));if(!add.length)return;LIVE_N+=add.length;
 add.forEach(x=>{const e=x.row[F.env];if(typeof e==='string'){const b=atob(e),v=new Array(b.length);for(let k=0;k<b.length;k++)v[k]=b.charCodeAt(k);x.row[F.env]=v}});  // waveforms come packed, like in the page file
 Object.assign(D.tracks,r.tracks);
 add.forEach(x=>{const j=S.push(x.row)-1;x.j=j;BYID.set(x.row[F.id],j);byPath.set(x.row[F.path],j);if(!BYTRACK.has(x.row[F.tid]))BYTRACK.set(x.row[F.tid],[]);BYTRACK.get(x.row[F.tid]).push(j);BORN[j]=x.b});
 add.forEach(x=>{P[x.j]=x.parts.map(([id,sc,h,v])=>[BYID.get(id),sc,h,v]).filter(q=>q[0]!=null)});  // second pass: partners may be other new ones
 LIVE_SINCE=Math.max(LIVE_SINCE,...add.map(x=>x.b));
 liveNote(`${add.length} new sample${add.length>1?'s':''} from your mining run · in the list now`);
 // scores for them: unless the ranking that's loading will have them, the one loaded has them already, or it came
 // in the last two minutes (the server refits for new samples every few minutes: reco/live.py SAMPLES_GAP)
 if(typeof loadTaste==='function'&&TASTE.loaded&&Date.now()-window.TASTE_AT>120000&&add.some(x=>!(x.row[F.path] in TASTE.score)))loadTaste();
 if(['S','C','R','F'].includes(st.tab)){const m=document.querySelector('main'),y=m?m.scrollTop:0;render();if(m)m.scrollTop=y}}
window.liveCheck=liveCheck;setInterval(liveCheck,60000);setTimeout(liveCheck,8000);
// the "for you" and discover rankings the page was served are logged once it has them (reco/live.py: one impression
// per ranking). A page built before this posts nothing itself: "last" is the server's most recent ranking.
if(typeof loadTaste==='function'&&!String(loadTaste).includes('api/reco/served')){
 const servedNow=()=>fetch('api/reco/served',{method:'POST',body:JSON.stringify({token:'last'})}).catch(()=>{});
 const _loadT=loadTaste;loadTaste=async function(){const r=await _loadT.apply(this,arguments);if(SERVED)servedNow();return r};
 let tries=0;const first=setInterval(()=>{if(TASTE.loaded||++tries>60){clearInterval(first);if(TASTE.loaded&&SERVED)servedNow()}},1000)}
document.addEventListener('visibilitychange',()=>{if(!document.hidden)liveCheck()});

var DRAGPAD=false,DRAGPAD_AT=null;  // the drag window is open, and the sample it holds (var: the panel can render before this line runs)
// ---------- drag samples out (into Live, Finder, anywhere that takes files) and ↗ show in Finder
let LIBROOT=null;if(SERVED)api('api/libroot').then(r=>LIBROOT=r.root).catch(()=>{});
// A page can only offer a dragged file as a download promise, which Live refuses. So each sample row has a grip at its
// left edge, and as the pointer comes onto a row the helper (dragpad.swift) lays a tiny native window exactly over that
// grip: a press there is a press on a native window, a real file drag source (smooth, and Live shows where it lands).
// A click on it (no drag) comes back here and selects the row. ⌥-drag on a row keeps the page's own drag (a file
// promise: Finder and the desktop take it).
// The page sends the grip's place on the screen (screen CSS px: the pointer's screenX - clientX is where the page's
// top left is, whatever bars the browser shows) as the pointer enters a row, one request at a time, the latest waiting;
// it hides it when the pointer leaves the rows, the list scrolls or redraws, the window moves, or the tab goes away.
const GRIP={el:null,i:null,hover:false,shown:false,off:[0,0],rect:null,win:null,busy:false,next:null,timer:null,listen:false,none:false,until:0,warned:false,ms:[]};
window.GRIP=GRIP;
function gripRect(row){const g=row&&row.querySelector('.grip');return g?g.getBoundingClientRect():null}
function gripSend(body,t0){if(GRIP.busy){GRIP.next=[body,t0];return}GRIP.busy=true;
 api('api/dragpad',body).then(r=>{if(!body.grip)return;if(r.off){GRIP.none=true;return}  // (no helper here: the tests)
  if(t0!=null){GRIP.ms.push(Math.round((performance.now()-t0)*10)/10);if(GRIP.ms.length>100)GRIP.ms.shift()}gripListen()})
 .catch(err=>{if(!body.grip)return;GRIP.shown=false;GRIP.until=performance.now()+5000;
  if(!GRIP.warned){GRIP.warned=true;toast('dragging into Live isn’t ready ('+err.message+') · ⇱ to Live, or ⌥-drag for a plain drag')}})
 .finally(()=>{GRIP.busy=false;const n=GRIP.next;GRIP.next=null;if(n)gripSend(n[0],n[1])})}
// placed from the pointer: the grip's top left less the pointer (page px), the helper adding where the pointer really
// is on the screen (Brave scrambles a page's screen coordinates against fingerprinting: the grip landed far off)
function gripPlace(row,cx,cy,t0){const r=gripRect(row);if(!r||!r.width||!r.height)return;const i=+row.dataset.i;if(!S[i])return;
 Object.assign(GRIP,{el:row,i,hover:true,shown:true,off:[cx,cy],rect:[r.left,r.top,r.width,r.height],win:[window.screenX,window.screenY]});
 gripSend({path:S[i][F.path],i,dpr:devicePixelRatio,rel:1,grip:[r.left-cx,r.top-cy,r.width,r.height]},t0);gripWatch()}
function gripHide(){const was=GRIP.shown;Object.assign(GRIP,{el:null,hover:false,shown:false});if(was)gripSend({hide:true})}
function gripOK(){return SERVED&&!GRIP.none&&performance.now()>=GRIP.until&&!document.hidden&&document.hasFocus()}
document.addEventListener('pointermove',e=>{if(e.pointerType!=='mouse'||e.buttons)return;
 const row=e.target.closest&&e.target.closest('#list .row[data-i]');
 if(!row||!gripOK()){if(GRIP.shown)gripHide();return}
 if(row===GRIP.el&&GRIP.shown&&GRIP.hover)return;  // (once a row: the helper reads where the pointer is as it lays it)
 gripPlace(row,e.clientX,e.clientY,e.timeStamp)},{passive:true});
// the pointer leaving the page: onto the native grip (it stays), or anywhere else (it goes)
document.addEventListener('pointerout',e=>{if(e.relatedTarget||!GRIP.shown||!GRIP.el)return;const r=gripRect(GRIP.el);
 if(r&&e.clientX>=r.left-2&&e.clientX<=r.right+2&&e.clientY>=r.top-2&&e.clientY<=r.bottom+2){GRIP.hover=false;return}
 gripHide()},true);
document.addEventListener('scroll',e=>{if(GRIP.shown&&(e.target===document||(e.target.contains&&e.target.contains($('list')))))gripHide()},true);
document.addEventListener('visibilitychange',()=>{if(document.hidden)gripHide()});
window.addEventListener('blur',()=>gripHide());
window.addEventListener('resize',()=>gripHide());
// while it is out: the window moved (it goes), the row moved or changed size (it follows)
function gripWatch(){if(GRIP.timer)return;GRIP.timer=setInterval(()=>{if(!GRIP.shown){clearInterval(GRIP.timer);GRIP.timer=null;return}
 if(window.screenX!==GRIP.win[0]||window.screenY!==GRIP.win[1]||!GRIP.el||!GRIP.el.isConnected){gripHide();return}
 const r=gripRect(GRIP.el),o=GRIP.rect;if(r&&(r.left!==o[0]||r.top!==o[1]||r.width!==o[2]||r.height!==o[3]))gripHide()},300)}  // (the row moved: laid again on the next move over it)
// what happened on the native grip, as it happens (one request waits at the server for it)
async function gripListen(){if(GRIP.listen)return;GRIP.listen=true;
 try{while(!document.hidden&&!GRIP.none){let r;try{r=await api('api/dragpad',{wait:25})}catch(e){await new Promise(z=>setTimeout(z,3000));continue}
  if(!r||!Array.isArray(r.events))break;r.events.forEach(gripEvent)}}finally{GRIP.listen=false}}
function gripEvent(ev){
 if(ev.ev==='click'){const row=document.querySelector(`#list .row[data-i="${ev.i}"]`);if(row)row.click();return}  // as a click on the row's edge
 if(ev.ev==='out'){GRIP.shown=false;GRIP.hover=false;return}  // (the helper took it away: the pointer left it)
 if(ev.ev==='drag'){Object.assign(GRIP,{el:null,hover:false,shown:false});
  if(!ev.taken&&/^live$|ableton/i.test(ev.app||''))toast('Live didn’t take it: drop it on a track or into the arrangement, or use ⇱ to Live')}}
document.addEventListener('dragstart',e=>{const row=e.target.closest&&e.target.closest('.row[data-i]');if(!row||!SERVED)return;const s=S[+row.dataset.i],p=s[F.path],name=p.split('/').pop();
 if(!e.altKey){e.preventDefault();toast('to drag into Live, press the grip at the row’s left edge and pull · ⌥-drag for a plain drag (Finder)');return}
 const dt=e.dataTransfer;dt.effectAllowed='copy';
 dt.setData('DownloadURL',`audio/wav:${name}:${location.origin}/${p.split('/').map(encodeURIComponent).join('/')}`);  // a file promise: Finder, the desktop, most apps
 if(LIBROOT){const abs=LIBROOT+'/'+p;dt.setData('text/uri-list','file://'+abs.split('/').map(encodeURIComponent).join('/'));dt.setData('text/plain',abs)}  // the real file, for apps that take a path
 toast('a plain drag: Finder and the desktop take it, Live doesn’t (use the grip at the row’s left edge)')});
// a file dropped anywhere on the page that isn't a place for it does nothing (the browser would open it in a tab)
window.addEventListener('dragover',e=>{if(!e.defaultPrevented&&[...(e.dataTransfer?.types||[])].includes('Files')){e.preventDefault();e.dataTransfer.dropEffect='none'}});
window.addEventListener('drop',e=>{if(!e.defaultPrevented&&[...(e.dataTransfer?.types||[])].includes('Files'))e.preventDefault()});
// rows are draggable with ⌥ (but not their buttons, sliders or text you select)
// (each row's grip is added here too: the page around this script is only written when the library is built, so rows
// drawn by an older page have none)
new MutationObserver(()=>{document.querySelectorAll('#list .row[data-i]:not([draggable])').forEach(r=>{r.setAttribute('draggable','true');if(!r.querySelector(':scope>.grip'))r.insertAdjacentHTML('afterbegin','<span class="grip" title="drag into Live (press here and pull)"></span>')});
 if(GRIP.el&&!GRIP.el.isConnected)gripHide()}).observe($('list'),{subtree:true,childList:true});  // (and a redrawn list: the grip goes)
// the drag window (dragpad.swift): a page can only offer Live a download promise, which it refuses
function dragpadFollow(i){if(!DRAGPAD||i==null||DRAGPAD_AT===i)return;DRAGPAD_AT=i;api('api/dragpad',{path:S[i][F.path]}).then(r=>{if(!r.alive)DRAGPAD=false}).catch(()=>{DRAGPAD=false})}
document.addEventListener('click',async e=>{const b=e.target.closest('#dragpad');if(!b)return;e.stopPropagation();const i=st.sel;if(i==null)return;
 toast('opening the drag window (the first time takes up to half a minute)');
 try{await api('api/dragpad',{path:S[i][F.path],open:true});DRAGPAD=true;DRAGPAD_AT=i;toast('drag it from the small window into Live · it follows the sample you select')}catch(err){toast("couldn't open the drag window: "+err.message)}},true);
document.addEventListener('click',async e=>{const b=e.target.closest('#reveal');if(!b)return;e.stopPropagation();const i=st.sel;if(i==null)return;
 try{await api('api/reveal',{path:S[i][F.path]});toast('shown in Finder: drag it from there into Live')}catch(err){toast("couldn't show it: "+err.message)}},true);

// ---------- recent actions, with undo (★, ✕, moving a sample to another category, collections, deletes)
// ⌘Z undoes the sketch when the sketchpad is open, otherwise the last action here
const ACTS=[];window.ACT_QUIET=false;
function actPush(label,undo,toastIt){ACTS.push({label,undo,t:Date.now(),done:false});if(ACTS.length>50)ACTS.shift();
 const b=$('actbtn');if(b){b.hidden=false;b.textContent='🕘 '+ACTS.filter(a=>!a.done).length}
 if(toastIt){const t=$('toast');t.innerHTML=`${esc(label)} <button id="actundo">undo</button>`;t.hidden=false;clearTimeout(toast.t);toast.t=setTimeout(()=>t.hidden=true,6000);
  const a=ACTS[ACTS.length-1];$('actundo').onclick=()=>actUndo(a)}}
window.actPush=actPush;
async function actUndo(a){if(!a||a.done)return;a.done=true;window.ACT_QUIET=true;try{await a.undo()}finally{window.ACT_QUIET=false}
 const b=$('actbtn');if(b)b.textContent='🕘 '+ACTS.filter(x=>!x.done).length;toast('undone: '+a.label);const p=$('actpop');if(p&&!p.hidden)actPop()}
const nameOf=p=>{const i=byPath.get(p);return i==null?p.split('/').pop():`${S[i][F.artist]} — ${S[i][F.sub]}`};
function actPop(){let p=$('actpop');if(!p){p=document.createElement('div');p.id='actpop';p.className='colpop';document.body.appendChild(p)}
 const r=$('actbtn').getBoundingClientRect();p.style.left=(r.left)+'px';p.style.top=(r.bottom+6+scrollY)+'px';p.style.width='330px';p.hidden=false;
 const list=ACTS.slice().reverse();
 p.innerHTML=`<div class="sub" style="margin-bottom:6px">Recent actions (newest first)</div>${list.map((a,k)=>`<div class="colrow" style="justify-content:space-between"><span style="${a.done?'opacity:.45;text-decoration:line-through':''}">${esc(a.label)} <span class="sub">${Math.max(1,Math.round((Date.now()-a.t)/60000))} min</span></span>${a.done?'':`<button data-actu="${ACTS.length-1-k}">undo</button>`}</div>`).join('')||'<div class="sub">nothing yet</div>'}`;
 p.onclick=e=>{const b=e.target.closest('[data-actu]');if(b){e.stopPropagation();actUndo(ACTS[+b.dataset.actu])}}}
document.addEventListener('click',e=>{if(e.target.closest('#actbtn')){e.stopPropagation();const p=$('actpop');if(p&&!p.hidden){p.hidden=true;return}actPop();return}
 const p=$('actpop');if(p&&!p.hidden&&!e.target.closest('#actpop'))p.hidden=true},true);
// ★ and ✕ (the page's own functions, wrapped so every way of starring is recorded)
const _toggleFavA=toggleFav;toggleFav=async function(path,id,label){const was=FAV.has(path);const r=await _toggleFavA(path,id,label);
 if(!window.ACT_QUIET)actPush(`${was?'unstarred':'starred'} ${nameOf(path)}`,()=>toggleFav(path,id,label));return r};
const _toggleDisA=toggleDislike;toggleDislike=function(path,id){const was=TASTE.disliked.has(path);const r=_toggleDisA(path,id);
 if(!window.ACT_QUIET)actPush(`${was?'un-✕':'✕'} ${nameOf(path)}`,()=>toggleDislike(path,id),!was);return r};

// ---------- the keyboard: ↑/↓ (J/K) move through the list with a preview, Enter edit, F ★, X ✕, C 📁, A sketch, / search, ? help
let KPREVIEW=lsj('atlasKPreview',true),kPreviewT=null;
const typing=e=>['INPUT','SELECT','TEXTAREA'].includes(e.target.tagName)||e.target.isContentEditable;
const padsOpen=()=>$('pads')&&!$('pads').hidden;  // the pads use the letter keys
const keyTarget=()=>st.sel!=null?st.sel:(NP&&!NP.edit&&NP.i!=null&&players.size?NP.i:null);
function kMove(d){clearTimeout(kPreviewT);const rows=[...document.querySelectorAll('#list .row[data-i]')];if(!rows.length)return;
 let k=rows.findIndex(r=>+r.dataset.i===st.sel);k=k<0?(d>0?0:rows.length-1):Math.max(0,Math.min(rows.length-1,k+d));
 const i=+rows[k].dataset.i;select(i,'list');rows[k].scrollIntoView({block:'nearest'});if(!KPREVIEW)return;
 if(PROJ.on&&SERVED&&(PROJ.key||PROJ.bpm))kPreviewT=setTimeout(()=>{if(st.sel===i)toggle(i,null,{loop:false})},120);
 else toggle(i,null,{loop:false})}
function kHelp(){let p=$('khelp');if(p){p.hidden=!p.hidden;return}p=document.createElement('div');p.id='khelp';p.className='colpop';p.style.cssText+=';left:50%;top:80px;transform:translateX(-50%);width:420px;position:fixed';
 const rows=[['↓ ↑ or J K','next / previous sample (with a preview)'],['P','preview while moving: '+(KPREVIEW?'on':'off')],['Enter','edit the selected sample'],['Space','stop · on Mashup: play / stop'],['F','★ favourite'],['X','✕ not for me'],['C','📁 add to your last collection'],['A','＋ add to the sketchpad'],['/','search'],['Esc','unselect · close'],['Backspace','back to the previous sample'],['← →','variations (when shown)'],['T','next take (when a sample has takes)'],['⌘Z  ⌘⇧Z','undo / redo (the sketch when the sketchpad is open)'],['⌘S','save the sketch · on Mashup: save the mix'],['⌘O','on Mashup: open a saved mix'],['?','this list']];
 p.innerHTML=`<div style="display:flex;justify-content:space-between;margin-bottom:6px"><b>Keyboard</b><button id="khclose">✕</button></div><div style="display:grid;grid-template-columns:110px 1fr;gap:4px 10px">${rows.map(([k,v])=>`<code>${k}</code><span>${v}</span>`).join('')}</div>`;
 document.body.appendChild(p);$('khclose').onclick=()=>p.hidden=true}
document.addEventListener('keydown',e=>{if(e.metaKey||e.ctrlKey||e.altKey||typing(e))return;
 if(padsOpen()&&/^[a-z0-9]$/i.test(e.key))return;
 const k=e.key;
 if(k==='ArrowDown'||k==='j'){e.preventDefault();kMove(1);return}
 if(k==='ArrowUp'||k==='k'){e.preventDefault();kMove(-1);return}
 if(k==='?'){e.preventDefault();kHelp();return}
 if(k==='/'){e.preventDefault();$('search').focus();return}
 if(k==='p'||k==='P'){KPREVIEW=!KPREVIEW;clearTimeout(kPreviewT);try{localStorage.setItem('atlasKPreview',JSON.stringify(KPREVIEW))}catch(err){}toast('preview while moving: '+(KPREVIEW?'on':'off'));return}
 const i=keyTarget();if(i==null)return;const s=S[i];
 if(k==='Enter'&&st.sel!=null){e.preventDefault();const b=$('edopen');if(b)b.click();return}
 if(k==='f'||k==='F'){toggleFav(s[F.path],s[F.id],`${s[F.artist]} — ${s[F.title]} · ${s[F.sub]}`);setTimeout(()=>{drawNP();mark()},60);return}
 if(k==='x'||k==='X'){toggleDislike(s[F.path],s[F.id]);return}
 if(k==='a'||k==='A'){skAdd(i);return}
 if(k==='c'||k==='C'){if(!SERVED)return;if(!COLLAST||!COLS.some(c=>c.name===COLLAST)){toast('use 📁 once to pick a collection; then C adds to it');return}
  colToggle(COLLAST,i,!colsOf(s[F.path]).includes(COLLAST))}});

// ---------- slice a drum loop into pads: one pad per hit, on the step where it falls in the original (so it plays the
// loop back, now re-sequenceable and at the sketch's tempo without stretching)
async function sliceLoop(i){const s=S[i];let r;try{r=await api('api/slices?path='+encodeURIComponent(s[F.path])+'&n=16')}catch(e){toast("couldn't slice it: "+e.message);return}
 const bpm=s[F.bpm]||PROJ.bpm||120,st=60/bpm/4,bars=Math.max(1,Math.min(2,s[F.bars]||Math.round(s[F.dur]/(st*16))||1));
 if(!PROJ.bpm){PROJ.bpm=bpm;try{localStorage.setItem('atlasProj',JSON.stringify(PROJ))}catch(e){}drawProj()}
 const old=drumLane();if(old&&old.pads.length){SK.lanes.splice(SK.lanes.indexOf(old),1);setTimeout(()=>toast('the drum lane was replaced · ⌘Z brings it back'),500)}
 const l=drumLane(true);if(!l){toast('the sketchpad holds 8 lanes');return}l.bars=bars;
 r.slices.forEach(([t0,t1],k)=>{const idx=Math.round(t0/st);if(idx>=16*bars||l.pads.length>=16)return;const steps=new Array(DSTEPS).fill(0);steps[idx]=1;
  l.pads.push({i,path:s[F.path],label:`slice ${k+1}`,start:t0,end:t1,auto:false,db:0,mute:false,steps})});
 SK.open=true;drawSK();drawProj();await drumLoad(l);drawSK();toast(`${l.pads.length} slices, each on its step · move, retune or drop them`)}
document.addEventListener('click',e=>{if(!e.target.closest('#sliceit'))return;e.stopPropagation();if(st.sel!=null)sliceLoop(st.sel)},true);

// ---------- 💡 why this? (taste.why): how the taste model got to this sample's rank, in its own numbers
let WHY_OPEN=false;
const whyName=p=>{const j=byPath.get(p);return j==null?esc(p.split('/').pop()):`<a href="#" data-go2="${j}">${esc(S[j][F.sub])} · ${esc(S[j][F.artist])} — ${esc(S[j][F.title])}</a>`};
async function whyShow(i){const box=$('whybox');if(!box)return;box.hidden=false;box.innerHTML='<span class="sub">asking the taste model…</span>';let r;
 try{r=await api('api/why?path='+encodeURIComponent(S[i][F.path]))}catch(e){box.textContent="couldn't: "+e.message;return}if(st.sel!==i||!$('whybox'))return;
 if(r.error){box.textContent=r.error;return}
 const pa=r.parts,pn=v=>`${v>=0?'+':''}${v.toFixed(1)}`;
 const up=(r.reasons||[]).filter(x=>x.pull>0),down=(r.reasons||[]).filter(x=>x.pull<0);
 const songTxt=r.song.liked||r.song.passed?`its song: you liked ${r.song.liked} and passed over ${r.song.passed} of its other samples`:"you haven't rated anything else from its song";
 box.innerHTML=`<b>${r.top<50?`In your top ${r.top<1?r.top.toFixed(1):Math.round(r.top)}%`:`In your bottom ${Math.round(100-r.top)}%`}</b> of ${S.length.toLocaleString()} samples, from ${r.n_labels.toLocaleString()} ratings and listens (${r.n_pos} liked).
  ${pa?`<div class="whybars">${[['the model',pa.model,'what it has learned from everything you rated: sound, type, quality, style'],['close to a like',pa.close,'how close it is to the single liked sample it most resembles'],['its song',pa.song,'how you rated the other samples cut from the same song']].map(([n,v,t])=>`<div title="${t}"><span>${n}</span><i style="--w:${Math.min(100,Math.abs(v)*16)}%" class="${v<0?'neg':''}"></i><span>${pn(v)}</span></div>`).join('')}</div>`:''}
  ${up.length?`<div>pulled up by <b>${up.map(x=>esc(x.what)).join(', ')}</b>${down.length?`; down by <b>${down.map(x=>esc(x.what)).join(', ')}</b>`:''}</div>`:''}
  ${(r.like=(r.like||[]).filter(x=>!GONE.has(byPath.get(x.path))).slice(0,3)).length?`<div>sounds closest to what you liked: ${r.like.map(x=>`${whyName(x.path)} <span class="sub">(${Math.round(x.sim*100)}%)</span>`).join(' · ')}</div>`:''}
  <div class="sub">${songTxt}</div>${r.note?`<div class="sub">${esc(r.note)}</div>`:''}`}
document.addEventListener('click',e=>{if(!e.target.closest('#whybtn'))return;e.stopPropagation();const b=$('whybox');
 if(b&&!b.hidden){b.hidden=true;WHY_OPEN=false;return}WHY_OPEN=true;if(st.sel!=null)whyShow(st.sel)},true);

// ---------- galaxy
let GAL=null,GV={x:0,y:0,z:1},GH=null,GTASTE=false,GHOVER=true;
async function renderGalaxy(){const L=$('list');$('count').textContent='sample galaxy';
 L.innerHTML=`<div class="galaxy" id="gal"><canvas id="galc"></canvas><div class="gl" id="gll">loading the map…</div><div class="gtip" id="gtip" hidden></div></div>`;
 if(!GAL){try{const g=await api('api/galaxy');GAL=g.xy}catch(e){$('gll').textContent='map unavailable: '+e.message;return}}
 if(st.tab!=='G')return;galSetup();galDraw()}
function galPts(){const keep=new Set(filtered()),out=[];S.forEach((s,i)=>{let p=GAL[s[F.path]];if(!p&&s[F.root]&&BYID.has(s[F.root]))p=GAL[S[BYID.get(s[F.root])][F.path]];if(p)out.push([i,p[0],p[1],keep.has(i)])});return out}
let GP=[];
function galXY(c,x,y){const W=c.clientWidth,H=c.clientHeight,m=24,s=Math.min(W,H)-2*m;return[(x-.5-GV.x)*GV.z*s+W/2,(y-.5-GV.y)*GV.z*s+H/2]}
function galSetup(){const c=$('galc'),tip=$('gtip');GP=galPts();
 $('gll').innerHTML=`${hq('galaxy')} ${GP.filter(p=>p[3]).length.toLocaleString()} samples by sound — nearby = similar · wheel zoom · drag pan · click opens<br>
 <label style="pointer-events:auto"><input type="checkbox" id="ghov" ${GHOVER?'checked':''}> hover to play</label> <label style="pointer-events:auto"><input type="checkbox" id="gtaste" ${GTASTE?'checked':''}> show taste</label>
 <span style="pointer-events:auto">${CATS.map(cn=>`<span class="badge" style="background:${col(cn)}">${AB[cn]}</span>`).join('')}</span> <span>★ = favourite (ringed)</span>`;
 $('gll').style.pointerEvents='auto';$('ghov').onchange=e=>GHOVER=e.target.checked;$('gtaste').onchange=e=>{GTASTE=e.target.checked;galDraw()};
 let drag=null,hoverT=null,last=null;
 const near=e=>{const r=c.getBoundingClientRect(),mx=e.clientX-r.left,my=e.clientY-r.top;let best=null,bd=81;
  for(const p of GP){if(!p[3])continue;const[x,y]=galXY(c,p[1],p[2]);const d=(x-mx)**2+(y-my)**2;if(d<bd){bd=d;best=p}}return best};
 c.onwheel=e=>{e.preventDefault();const r=c.getBoundingClientRect(),W=c.clientWidth,H=c.clientHeight,s=Math.min(W,H)-48,f=e.deltaY>0?0.85:1.18;
  const mx=(e.clientX-r.left-W/2)/(GV.z*s)+GV.x,my=(e.clientY-r.top-H/2)/(GV.z*s)+GV.y;GV.z=Math.max(0.8,Math.min(60,GV.z*f));
  GV.x=mx-(e.clientX-r.left-W/2)/(GV.z*s);GV.y=my-(e.clientY-r.top-H/2)/(GV.z*s);galDraw()};
 c.onmousedown=e=>{drag={x:e.clientX,y:e.clientY,gx:GV.x,gy:GV.y,moved:false}};
 c.onmouseup=()=>{setTimeout(()=>{drag=null},0)};
 c.onmousemove=e=>{if(drag&&e.buttons){const s=Math.min(c.clientWidth,c.clientHeight)-48,dx=e.clientX-drag.x,dy=e.clientY-drag.y;if(Math.abs(dx)+Math.abs(dy)>3)drag.moved=true;
   GV.x=drag.gx-dx/(GV.z*s);GV.y=drag.gy-dy/(GV.z*s);galDraw();return}
  const p=near(e);GH=p;galDraw();if(!p){tip.hidden=true;clearTimeout(hoverT);last=null;return}const i=p[0],[x,y]=galXY(c,p[1],p[2]);
  tip.hidden=false;tip.style.left=Math.min(x+12,c.clientWidth-260)+'px';tip.style.top=(y+10)+'px';
  tip.innerHTML=`<span class="badge" style="background:${col(S[i][F.cat])}">${AB[S[i][F.cat]]}</span>${esc(S[i][F.sub])} · ${S[i][F.cam]||'—'} · ${esc(S[i][F.artist])} — ${esc(S[i][F.title])}`;
  if(GHOVER&&last!==i){clearTimeout(hoverT);last=i;hoverT=setTimeout(()=>{if(GH&&GH[0]===i&&!players.has(i))toggle(i)},160)}};
 c.onmouseleave=()=>{tip.hidden=true;GH=null;galDraw()};
 c.onclick=e=>{if(drag&&drag.moved)return;const p=near(e);if(p)select(p[0],'list')};
 }
window.addEventListener('resize',()=>{if(st.tab==='G')galDraw()});
let GCOL=null,galTaste={src:null,min:0,max:1};
function galDraw(){rafOnce('gal',galPaint)}
function galPaint(){
 PERF.gal++;
 const c=$('galc');if(!c)return;
 const dpr=devicePixelRatio||1,W=c.clientWidth,H=c.clientHeight,w=Math.floor(W*dpr),h=Math.floor(H*dpr),g=c.getContext('2d');
 if(c.width!==w||c.height!==h){c.width=w;c.height=h}else g.setTransform(1,0,0,1,0,0);
 g.scale(dpr,dpr);
 g.fillStyle='#0b0d10';g.fillRect(0,0,W,H);
 if(!GCOL){GCOL={};for(const cat of CATS)GCOL[cat]=catColor(cat)}
 const src=TASTE.score;
 if(galTaste.src!==src){
  let min=0,max=1;
  for(const value of Object.values(src||{})){min=Math.min(min,value);max=Math.max(max,value)}
  galTaste={src,min,max}
 }
 const {min:tmin,max:tmax}=galTaste;
 for(const p of GP){if(p[3])continue;const[x,y]=galXY(c,p[1],p[2]);if(x<-5||y<-5||x>W+5||y>H+5)continue;g.fillStyle='rgba(255,255,255,.05)';g.fillRect(x-1,y-1,2,2)}
 const r0=Math.min(5,1.6+GV.z*0.25);
 for(const p of GP){if(!p[3])continue;const i=p[0],path=S[i][F.path];const[x,y]=galXY(c,p[1],p[2]);if(x<-5||y<-5||x>W+5||y>H+5)continue;
  const dis=TASTE.disliked.has(path);g.globalAlpha=dis?0.15:0.85;
  if(GTASTE){const v=src[path];const t=v==null?0:(v-tmin)/(tmax-tmin+1e-9);g.fillStyle=`hsl(${30+t*0},${40+t*60}%,${18+t*55}%)`}else g.fillStyle=GCOL[S[i][F.cat]];
  g.beginPath();g.arc(x,y,r0,0,7);g.fill();
  if(FAV.has(path)){g.globalAlpha=1;g.strokeStyle='#fff';g.lineWidth=1.5;g.beginPath();g.arc(x,y,r0+2.5,0,7);g.stroke()}
  if(players.has(i)||st.sel===i){g.globalAlpha=1;g.strokeStyle='#e0a458';g.lineWidth=2;g.beginPath();g.arc(x,y,r0+5,0,7);g.stroke()}}
 g.globalAlpha=1;if(GH){const[x,y]=galXY(c,GH[1],GH[2]);g.strokeStyle='#fff';g.lineWidth=1;g.beginPath();g.arc(x,y,r0+4,0,7);g.stroke()}}
setInterval(()=>{if(st.tab==='G'&&players.size)galDraw()},500);

// ---------- YouTube scout
let ytT=null,ytRes=[],ytD={},ytInbox=null,ytSig='',ytCur='',ytQ='',ytSty='',ytOpen=new Set(),ytMode=(()=>{try{return localStorage.getItem('ytMode')||'voice'}catch(e){return 'voice'}})(),
 ytStems=(()=>{try{return localStorage.getItem('ytStems')!=='0'}catch(e){return true}})();
const YTM={voice:{label:'🎤 voice',ph:'e.g. acapella cover · singing in my car · choir rehearsal',bars:['voice','band/talk']},
 pads:{label:'🌫 pads & textures',ph:'e.g. ps1 ambient soundtrack · organ drone · 70s synth soundtrack',bars:['ambient','drums/talk/voice']},
 guided:{label:'🧭 your styles',ph:'e.g. rare neo soul · modal jazz 1960s',bars:['your styles','talk/noise']}};
const ytTime=s=>Math.floor(s/60)+':'+String(Math.round(s%60)).padStart(2,'0');
const ytAgo=t=>{if(!t)return'';const d=(Date.now()-new Date(t.replace(' ','T')+'Z'))/864e5;return d<1?'today':d<2?'yesterday':Math.floor(d)+' days ago'};
async function ytLoad(){try{ytD=await api('api/ytscout')}catch(e){ytD={results:[]}}ytRes=ytD.results||[];if(!ytInbox)ytInbox=new Set();
 ytRes.forEach(r=>{if(r.auto&&!r.seen&&!ytGone(r)&&r.status!=='ingested')ytInbox.add(r.id)});const sig=ytRes.map(r=>r.id+r.status).join();const ch=sig!==ytSig;ytSig=sig;return ch}
async function renderScout(){$('count').textContent='YouTube scout';const L=$('list');
 if(!SERVED){L.innerHTML='<div class="empty">The scout needs the local server.</div>';return}
 await ytLoad();if(st.tab!=='Y')return;const d=ytD,M=YTM[ytMode],pre=(d.presets&&d.presets[ytMode])||[],lr=d.learned||{};
 L.innerHTML=`<div class="ytwrap"><div class="ythead">
 <div class="chips" style="align-items:center"><span class="sub">search for</span>${Object.entries(YTM).map(([k,m])=>`<button data-ytmode="${k}" class="${k===ytMode?'on':''}">${m.label}</button>`).join('')} ${hq('scout')}<span style="flex:1"></span>
  <label class="sub" title="once a day while the app is open, it runs a few searches by itself: more like your latest add, your best search again, and one you haven't tried"><input type="checkbox" id="ytauto" ${d.auto&&d.auto.enabled?'checked':''}> daily finds</label>
  <label class="sub" title="add source also prepares the song's stems for Mashup (songs without a steady 4/4, like most acapellas, are mined but left out of Mashup)"><input type="checkbox" id="ytstems" ${ytStems?'checked':''}> stems for Mashup</label>
  <span class="sub" title="✕ and add source teach the ranking: closer to what you added, further from what you dismissed">${lr.added||lr.dismissed?`learned from ${lr.added||0} add${lr.added===1?'':'s'} · ${lr.dismissed||0} ✕`:'✕ and add source teach the ranking'}</span></div>
 <div class="edrow"><input id="ytq" placeholder="${M.ph}" style="flex:1;min-width:200px" value="${esc(ytQ.startsWith('more like: ')?'':ytQ)}">${ytMode==='guided'?ytStyleSel(d):''}<select id="ytn" title="how many new videos to listen to"><option>10</option><option selected>15</option><option>25</option></select><button id="ytgo" class="pill">scout</button></div>
 ${ytMode==='guided'?ytGuided(d):`<div class="chips">${pre.map(p=>`<button data-ytp="${esc(p)}">${esc(p)}</button>`).join('')}</div>`}<div id="ytjobs"></div>
 <div class="edrow sub"><label><input type="checkbox" id="ytsk"> show dismissed & filtered</label><span id="ytcount"></span></div></div><div id="ytlist"></div></div>`;
 $('ytgo').onclick=()=>ytStart($('ytq').value.trim());$('ytq').onkeydown=e=>{if(e.key==='Enter')$('ytgo').click()};$('ytsk').onchange=ytDraw;if($('ytsty'))$('ytsty').onchange=e=>{ytSty=e.target.value};
 $('ytstems').onchange=e=>{ytStems=e.target.checked;try{localStorage.setItem('ytStems',ytStems?'1':'0')}catch(err){}};
 $('ytauto').onchange=e=>api('api/ytscout/auto',{enabled:e.target.checked}).then(()=>toast(e.target.checked?'daily finds on':'daily finds off')).catch(err=>toast('error: '+err.message));
 ytDraw();ytPoll();if(ytMode==='guided')ytRelated()}
async function ytRelated(){const el=$('ytrel');if(!el)return;let r=ytRelated.cache;if(!r){try{r=await api('api/related-artists')}catch(e){r={artists:[]}}ytRelated.cache=r}
 const el2=$('ytrel');if(!el2)return;const A=(r.artists||[]).slice(0,18);
 el2.innerHTML=A.length?`<div class="chips">${A.map(a=>`<button data-ytp="${esc(a.name)}" data-yts="" title="listeners of ${esc(a.because.join(', '))} play them too${a.comment?' · '+esc(a.comment):''}">${esc(a.name)} <span style="opacity:.6">← ${esc(a.because[0])}</span></button>`).join('')}</div>`:'none found';}
function ytStyleSel(d){const P=(d.profile&&d.profile.styles)||[];if(!P.length)return'';
 return `<select id="ytsty" title="what to listen for"><option value="">listen for all your styles</option>${P.map(p=>`<option value="${esc(p.full)}" ${p.full===ytSty?'selected':''}>${esc(p.name)} (${Math.round(p.share*100)}%${p.era?' · '+p.era:''})</option>`).join('')}</select>`}
function ytGuided(d){const P=(d.profile&&d.profile.styles)||[],G=d.guided||[];
 if(!P.length)return `<div class="sub">${d.profile&&d.profile.ready===false?'Your songs\' styles haven\'t been analysed yet: run <b>Tag styles</b> on the ⚙ Processing page (about an hour for the whole collection).':'Like (★) some samples first: your styles come from the songs behind the samples you like.'}</div>`;
 return `<div class="chips">${G.map(g=>`<button data-ytp="${esc(g.query)}" data-yts="${esc(g.style)}" title="listens for ${esc(g.style.split('---')[1])}">${esc(g.query)}</button>`).join('')}</div>
 <details class="sub"><summary>artists related to yours · your styles</summary><div style="display:grid;gap:8px;margin-top:6px">
 <div>Artists you don't have that listeners pair with yours (ListenBrainz); click one to scout it:<div id="ytrel" style="margin-top:4px">looking up… (about 20 s the first time)</div></div>
 <div style="line-height:1.9">Your styles, by how much more often they turn up in songs you like than in your whole collection (✕ if one isn't really yours): ${P.slice(0,12).map(p=>`<span style="white-space:nowrap;margin-right:10px"><b>${esc(p.name)}</b> ${p.lift}×<button data-hidesty="${esc(p.full)}" title="not one of my styles: leave it out of the searches" style="border:0;background:none;color:var(--mute);cursor:pointer;padding:0 0 0 5px">✕</button></span>`).join('')}</div></div></details>`}
document.addEventListener('click',async e=>{const h=e.target.closest('[data-hidesty]');if(!h)return;h.disabled=true;
 try{await api('api/styles/hide',{style:h.dataset.hidesty,hide:true});toast(h.dataset.hidesty.split('---')[1]+' left out of your styles');renderScout()}catch(err){toast('error: '+err.message)}});
const ytGone=r=>r.status==='skipped'||r.status==='filtered';
function ytRow(r){const bl=(YTM[r.mode||'voice']||YTM.voice).bars,M=r.moments||[],pk=r.picks||0;
 return `<div class="yt${ytGone(r)?' dim':''}"><div class="ymoms">${M.map((m,k)=>`<button class="play" data-ytsnip="${esc(m[1]||'')}" data-ytt="${esc(r.title||'')}" data-ytid="${esc(r.id)}" title="${['best','second','third'][k]} moment">▶ ${ytTime(m[0])}</button>`).join('')}</div>
  <div style="min-width:0"><div class="name">${r.status==='ingested'?'<span class="badge" style="background:var(--acc)">added</span> ':''}${r.status==='filtered'?'<span class="badge">filtered</span> ':''}<a href="${esc(r.url)}&t=${Math.floor(M[0]?M[0][0]:0)}s" target="_blank" rel="noopener" style="color:inherit" title="open on YouTube at the best moment">${esc(r.title||r.id)}</a></div>
  <div class="meta">${r.style?`🧭 ${esc(r.style.split('---')[1])} · `:''}${esc(r.channel||'')}${r.views!=null?' · '+Number(r.views).toLocaleString()+' views':''}${r.duration?' · '+ytTime(r.duration):''}${r.mine?` · <span style="color:var(--acc)" title="you have music by them">you have ${esc(r.mine)}</span>`:''}</div>
  <div class="bars"><span>${bl[0]}</span><i style="width:${Math.max(2,r.vocal*120)}px"></i><span>${bl[1]}</span><i style="width:${Math.max(2,r.neg*120)}px;background:#d96c6c"></i><span>your taste</span><i style="width:${Math.max(2,(r.taste||0)*120)}px;background:var(--acc)"></i>${pk?`<span title="like what you added (+) or what you dismissed (−)">your picks ${pk>0?'+':'−'}</span><i style="width:${Math.max(2,Math.min(60,Math.abs(pk)*60))}px;background:${pk>0?'#7fc98f':'#d96c6c'}"></i>`:''}</div></div>
  <div class="yact"><span class="score" title="rank among your ${YTM[r.mode||'voice'].label} finds (100 = best), including what your adds and ✕ taught it">${r.pct}</span><button data-ytmore="${esc(r.id)}" data-ytt="${esc(r.title||'')}" title="more like this: its channel's other uploads, and a search built from its title">🔭 more</button>${r.status==='ingested'?'':`<button data-ytadd="${esc(r.url)}" data-ytid="${esc(r.id)}" data-ytdur="${r.duration||0}" class="pill" title="download it and mine it into the library">add source →</button>`}<button data-ytskip="${esc(r.id)}" title="not for me (teaches the ranking)">✕</button></div></div>`}
function ytDraw(){const el=$('ytlist');if(!el)return;const sk=$('ytsk')&&$('ytsk').checked,vis=r=>sk||!ytGone(r);
 const inbox=ytRes.filter(r=>ytInbox&&ytInbox.has(r.id)&&!ytGone(r));
 const G=new Map();ytRes.filter(vis).filter(r=>!(ytInbox&&ytInbox.has(r.id))).forEach(r=>{const q=r.query||'?';if(!G.has(q))G.set(q,{q,mode:r.mode||'voice',style:r.style||'',rows:[],t:''});const g=G.get(q);g.rows.push(r);if((r.created_at||'')>g.t)g.t=r.created_at||''});
 const groups=[...G.values()].sort((a,b)=>(b.q===ytQ)-(a.q===ytQ)||b.t.localeCompare(a.t));
 const hid=ytRes.filter(ytGone).length;
 if($('ytcount'))$('ytcount').textContent=`${ytRes.length-hid} finds from ${G.size} searches${hid&&!sk?` · ${hid} dismissed or filtered (playlists, mixes, music videos)`:''}`;
 let h='';
 if(inbox.length)h+=`<div class="ygrp inbox"><div class="yghead"><b>📥 ${inbox.length} new find${inbox.length===1?'':'s'}</b><span class="sub">found by itself (daily finds)</span><span style="flex:1"></span><button data-ytseen>mark all seen</button></div>${inbox.slice(0,12).map(ytRow).join('')}</div>`;
 h+=groups.map(g=>{const open=ytOpen.has(g.q)||g.q===ytQ,shown=open?g.rows:g.rows.slice(0,4),more=g.q.startsWith('more like: ');
  return `<div class="ygrp"><div class="yghead"><b>${more?'🔭 ':''}${esc(g.q)}</b><span class="sub">${YTM[g.mode].label} · ${g.rows.length} find${g.rows.length===1?'':'s'} · ${ytAgo(g.t)}</span><span style="flex:1"></span>${more?'':`<button data-ytagain="${esc(g.q)}" data-ytm="${g.mode}" data-yts="${esc(g.style)}" title="search again: listens to the next videos down YouTube's results">dig deeper</button>`}</div>
  ${shown.map(ytRow).join('')}${g.rows.length>shown.length?`<button class="ymore" data-ytopen="${esc(g.q)}">show all ${g.rows.length}</button>`:''}</div>`}).join('');
 el.innerHTML=h||`<div class="empty">${ytPoll.wasRunning?'Listening…':'No finds yet: pick a search above, or type your own.'}</div>`;
 if(ytCur&&players.has('yt'))el.querySelectorAll('[data-ytsnip]').forEach(b=>{if(b.dataset.ytsnip===ytCur)b.classList.add('playing')})}
async function ytStart(q,mode,style){if(!q)return;if(mode&&mode!==ytMode){ytMode=mode;try{localStorage.setItem('ytMode',ytMode)}catch(e){}}
 ytQ=q;ytOpen.add(q);
 try{await api('api/ytscout',{query:q,n:+(($('ytn')||{}).value||15),mode:ytMode,style:ytMode==='guided'?(style!=null?style:($('ytsty')?$('ytsty').value:ytSty)):''});toast('scouting “'+q+'”…');ytDraw();ytPoll()}catch(e){toast('error: '+e.message)}}
async function ytPoll(){clearTimeout(ytT);if(st.tab!=='Y')return;let js=[];try{js=await api('api/jobs?kind=ytscout')}catch(e){}
 const el=$('ytjobs');if(!el)return;const run=js.filter(j=>j.running);
 el.innerHTML=js.slice(-1).map(j=>{const sms=j.tail.map(t=>t.startsWith('SUMMARY ')?JSON.parse(t.slice(8)):null).filter(Boolean),sm=sms.pop();
  const txt=sm&&!j.running?`${sm.listened} listened to · ${sm.already} already scouted${sm.filtered?` · ${sm.filtered} skipped (playlists, mixes, music videos)`:''}${sm.too_short?` · ${sm.too_short} too short`:''}${sm.failed?` · ${sm.failed} failed to download`:''}`:j.tail.slice(-2).map(esc).join('\n');
  return `<div class="prov"><b>${esc(j.target)}</b> — ${j.running?'listening…':'done'}<div class="meta" style="white-space:pre-wrap">${txt}</div></div>`}).join('');
 if(run.length||ytPoll.wasRunning){if(await ytLoad())ytDraw()}
 ytPoll.wasRunning=run.length>0;if(run.length)ytT=setTimeout(ytPoll,2500)}
const ytSeen=ids=>{if(!ids.length)return;api('api/ytscout/seen',{ids}).catch(()=>{});ytRes.forEach(r=>{if(ids.includes(r.id))r.seen=1})};
document.addEventListener('click',async e=>{const ym=e.target.closest('[data-ytmode]');if(ym){ytMode=ym.dataset.ytmode;try{localStorage.setItem('ytMode',ytMode)}catch(err){}renderScout();return}
 const p=e.target.closest('[data-ytp]');if(p){$('ytq').value=p.dataset.ytp;if(p.dataset.yts!=null&&$('ytsty')){ytSty=p.dataset.yts;$('ytsty').value=ytSty}ytStart(p.dataset.ytp);return}
 const ag=e.target.closest('[data-ytagain]');if(ag){ytStart(ag.dataset.ytagain,ag.dataset.ytm,ag.dataset.yts);return}
 const op=e.target.closest('[data-ytopen]');if(op){ytOpen.add(op.dataset.ytopen);ytDraw();return}
 if(e.target.closest('[data-ytseen]')){ytSeen(ytRes.filter(r=>r.auto&&!r.seen).map(r=>r.id).concat([...(ytInbox||[])]));ytInbox=new Set();ytDraw();return}
 const mo=e.target.closest('[data-ytmore]');if(mo){mo.disabled=true;const t=mo.dataset.ytt||mo.dataset.ytmore;
  try{await api('api/ytscout/more',{id:mo.dataset.ytmore,title:t});ytQ='more like: '+t.slice(0,60);ytOpen.add(ytQ);ytSeen([mo.dataset.ytmore]);toast('listening for more like “'+t.slice(0,50)+'”…');ytDraw();ytPoll()}catch(err){toast('error: '+err.message)}return}
 const sn=e.target.closest('[data-ytsnip]');if(sn){if(!sn.dataset.ytsnip)return;if(players.has('yt')&&sn.classList.contains('playing')){stopAll();return}stopAll();
  const a=new Audio(url(sn.dataset.ytsnip));a.play().catch(()=>{if(players.get('yt')===a){players.delete('yt');sn.classList.remove('playing');toast('that preview is missing')}});players.set('yt',a);ytCur=sn.dataset.ytsnip;a.onended=()=>{players.delete('yt');ytCur='';document.querySelectorAll('[data-ytsnip].playing').forEach(b=>b.classList.remove('playing'));drawNP()};document.querySelectorAll('[data-ytsnip]').forEach(b=>b.classList.remove('playing'));sn.classList.add('playing');
  if(sn.dataset.ytid)ytSeen([sn.dataset.ytid]);setNP(sn.dataset.ytsnip,null,'scout preview · '+sn.dataset.ytt,null);return}
 const ad=e.target.closest('[data-ytadd]');if(ad){const du=+ad.dataset.ytdur||0;if(du>1800&&!confirm(`This video is ${ytTime(du)} long: adding it downloads and mines all of it. Add it anyway?`))return;ad.disabled=true;ad.textContent='adding…';try{await api('api/ingest',{target:ad.dataset.ytadd,drums:false,mashup:ytStems});await api('api/ytscout/mark',{id:ad.dataset.ytid,status:'ingested'});
  ytRes.forEach(r=>{if(r.id===ad.dataset.ytid){r.status='ingested';r.seen=1}});ytDraw();toast('added: downloading & mining in the background (progress under ＋ add source). 🔭 more finds others like it.')}catch(err){toast('error: '+err.message)}return}
 const skp=e.target.closest('[data-ytskip]');if(skp){await api('api/ytscout/mark',{id:skp.dataset.ytskip,status:'skipped'}).catch(()=>{});ytRes.forEach(r=>{if(r.id===skp.dataset.ytskip){r.status='skipped';r.seen=1}});ytDraw()}});

// ================= sketchpad =================
const SK={lanes:[],playing:false,open:false,voices:[],timer:null,raf:0,master:null,nextBar:0,start:0,arr:'',sec:4};window.SK=SK;
const PERF={anim:0,peaks:0,skWave:0,gal:0,ir:0};
const RAFQ=new Map();
function rafOnce(key,fn){
 const pending=RAFQ.has(key);
 RAFQ.set(key,fn);
 if(!pending)requestAnimationFrame(()=>{const paint=RAFQ.get(key);RAFQ.delete(key);paint()})
}
const PEAKS=new WeakMap();  // at most eight waveform geometries per AudioBuffer
const WAVE_CANVASES=new WeakMap();
function reuseWaveCanvas(canvas,owner,attribute){
 if(!canvas)return null;
 const previous=WAVE_CANVASES.get(owner);
 if(!previous){WAVE_CANVASES.set(owner,canvas);return canvas}
 if(previous!==canvas){
  previous.setAttribute(attribute,canvas.getAttribute(attribute));
  canvas.replaceWith(previous)
 }
 return previous
}
function wavePeaks(buf,W,from,to,stride){
 W=Math.max(1,Math.floor(W));
 let cache=PEAKS.get(buf);
 if(!cache){cache=new Map();PEAKS.set(buf,cache)}
 const key=`${W}|${from}|${to}|${stride}`,cached=cache.get(key);
 if(cached)return cached;
 PERF.peaks++;
 const peaks=new Float32Array(W),data=buf.getChannelData(0),per=Math.max(1,Math.floor((to-from)/W));
 for(let x=0;x<W;x++){
  let peak=0;
  const end=Math.min(to,data.length,from+(x+1)*per);
  for(let k=from+x*per;k<end;k+=stride)peak=Math.max(peak,Math.abs(data[k]));
  peaks[x]=peak
 }
 if(cache.size>=8)cache.delete(cache.keys().next().value);
 cache.set(key,peaks);
 return peaks
}
function lruMap(max){
 const entries=new Map();
 return {
  has(key){return entries.has(key)},
  get(key){
   if(!entries.has(key))return;
   const value=entries.get(key);
   entries.delete(key);
   entries.set(key,value);
   return value
  },
  set(key,value){
   entries.delete(key);
   entries.set(key,value);
   if(entries.size>max)entries.delete(entries.keys().next().value)
  },
  delete(key){return entries.delete(key)},
  get size(){return entries.size}
 }
}
// fetch + decode once per key; a failed load (HTTP error, bad audio) is forgotten so the next try fetches again
function decodedOnce(cache,key,src,then){
 if(!cache.has(key)){let pr=fetch(src).then(r=>{if(!r.ok)throw new Error('HTTP '+r.status);return r.arrayBuffer()}).then(b=>AC.decodeAudioData(b));if(then)pr=pr.then(then);
  const p=pr.catch(e=>{if(cache.get(key)===p)cache.delete(key);throw e});cache.set(key,p)}
 return cache.get(key)}
// ---------- arrangement: sections like "AABA", each SK.sec bars; every lane plays in the sections ticked on it (all by
// default). Empty = the sketch loops as one section. Playback, bounce, stems and the Live set all go through skBar.
const secAt=bar=>SK.arr?SK.arr[Math.floor(bar/SK.sec)%SK.arr.length]:'';
const laneOn=(l,bar)=>!SK.arr||!l.secs||l.secs.includes(secAt(bar));
const secLetters=()=>[...new Set(SK.arr.split(''))].sort();
const songBars=()=>SK.arr?SK.arr.length*SK.sec:0;
function secChips(l,k){if(!SK.arr)return'';return`<span class="secs" title="the sections this lane plays in">${secLetters().map(c=>`<button class="tbtn sec${!l.secs||l.secs.includes(c)?' on':''}" data-sksec="${k}:${c}">${c}</button>`).join('')}</span>`}
const np=$('np'),dock=document.createElement('div');dock.className='dock';np.parentNode.insertBefore(dock,np);
dock.insertAdjacentHTML('beforeend','<div class="sk" id="sk" hidden></div>');dock.appendChild(np);
$('skbtn').onclick=()=>{SK.open=!SK.open;drawSK();drawProj()};
const barLen=()=>240/(PROJ.bpm||120);
// a non-loop lane repeats every N bars, on the clip's own length in whole bars, so it comes back as it ends (powers of two left every lane
// silent together for bars at a time); a slightly longer clip's tail crossfades into the next pass
const skEvery=dur=>Math.max(1,Math.min(16,Math.round(dur/barLen())));
async function skAdd(i){if(!SERVED){toast('the sketchpad needs the local server');return}
 if(S[i][F.cat]==='Percussion'&&S[i][F.kind]!=='loop')return drumAdd(i);  // drum hits become pads in the drum lane
 if(SK.lanes.length>=8){toast('the sketchpad holds 8 lanes');return}
 if(SK.lanes.some(l=>l.path===S[i][F.path])){toast('already in the sketch');return}
 const patch={};if(!PROJ.key&&S[i][F.cam])patch.key=keyFromCam(S[i][F.cam]);if(!PROJ.bpm)patch.bpm=S[i][F.bpm]||120;if(Object.keys(patch).length){Object.assign(PROJ,patch);try{localStorage.setItem('atlasProj',JSON.stringify(PROJ))}catch(e){}drawProj()}
 const loop=S[i][F.kind]==='loop';
 const lane={i,path:S[i][F.path],db:0,mute:false,solo:false,every:loop?0:skEvery(S[i][F.dur]),offset:0,buf:null,state:'loading'};
 SK.lanes.push(lane);SK.open=true;drawSK();drawProj();await skLoad(lane);drawSK();toast(`added to the sketch (${SK.lanes.length})`)}
// replace the sketch with these samples (sets, collections, kits). A newer replace (or open/clear) owns SK: an older loop stops adding.
let SKREP=0;
async function skReplace(name,ids,pre){const tok=++SKREP;if(SK.lanes.length)setTimeout(()=>toast('the sketch was replaced · ⌘Z brings it back'),400);
 skStop();SK.lanes=[];SK.name=name;SK.arr='';SK.sec=4;if(pre)pre();
 for(const i of ids){if(tok!==SKREP)return;await skAdd(i)}if(tok===SKREP)skPlay()}
function skLoad(lane){return lane.loadPromise=skLoadBuffer(lane)}
async function skLoadBuffer(lane){
 if(lane.type==='drums'){await drumLoad(lane);return}
 if(lane.ctl)lane.ctl.abort();
 const ctl=lane.ctl=new AbortController();
 lane.state='loading';
 try{
  const path=conformURL(lane.path,lane.nat?'':PROJ.key,PROJ.bpm)+(lane.src?`&src=${lane.src}`:'');
  const response=await fetch(path,{signal:ctl.signal});
  if(lane.ctl!==ctl)return;
  const ab=await response.arrayBuffer();
  if(lane.ctl!==ctl)return;
  const buf=await AC.decodeAudioData(ab);
  if(lane.ctl!==ctl)return;
  let pulse=lane.pulse;
  if(S[lane.i]&&S[lane.i][F.kind]!=='loop'&&!pulse){
   pulse=await api('api/pulse?path='+encodeURIComponent(lane.path)).catch(()=>null);
   if(lane.ctl!==ctl)return
  }
  lane.buf=buf;lane.norm=skNorm(buf);lane.pulse=pulse;lane.att=null;lane.state='ok'
 }catch(e){
  if(lane.ctl!==ctl)return;
  lane.state='error'
 }finally{
  if(lane.ctl===ctl)lane.ctl=null
 }
 if(lane.db==null)lane.db=lane.vol!=null?Math.max(-24,Math.min(6,Math.round(20*Math.log10(Math.max(lane.vol,0.01)/0.8)*2)/2)):0
}
// relative volume: every lane is levelled to the same loudness when it loads, so 0 dB on every fader = equally loud;
// the fader then moves it relative to the others
function skNorm(b){let s=0,n=0;const g=Math.pow(10,-50/20);for(let c=0;c<b.numberOfChannels;c++){const d=b.getChannelData(c);for(let k=0;k<d.length;k+=8){const v=d[k];if(Math.abs(v)>g){s+=v*v;n++}}}
 const rms=n?Math.sqrt(s/n):0.05;return Math.min(6,0.07/Math.max(rms,1e-4))}
const laneGain=l=>(l.norm||1)*Math.pow(10,(l.db||0)/20);
const dbTxt=db=>`${db>0?'+':''}${(+db).toFixed(1)} dB`;
// where the sound really starts inside a (trimmed) clip: phrases often open with a breath or silence, so the
// attack, not the file's first sample, is what gets placed on the beat
function skAttack(l){const [r0,R]=skRegion(l),key=`${r0}|${R}`;if(l.att&&l.att.key===key)return l.att.v;
 // the first attack tick in the selection (the same ticks drawn on the waveform), else the first loud sample
 const first=skStrong(l,r0,r0+R)[0];if(first!=null){const v=Math.max(0,first-r0-0.01);l.att={key,v};return v}const sr=l.buf.sampleRate,a=Math.floor(r0*sr),b=Math.min(l.buf.length,a+Math.floor(Math.min(R,4)*sr));
 let pk=0;const chs=[...Array(l.buf.numberOfChannels).keys()].map(c=>l.buf.getChannelData(c));for(const d of chs)for(let k=a;k<b;k+=2)pk=Math.max(pk,Math.abs(d[k]));
 let at=a;outer:for(let k=a;k<b;k+=2)for(const d of chs)if(Math.abs(d[k])>0.2*pk){at=k;break outer}
 const v=Math.min(1,Math.max(0,(at-a)/sr-0.01));l.att={key,v};return v}
let reloadSeq=0,reloadT=null,reloadLanes=null,reloadPlay=false;
// Playback pauses at the first change and resumes after the latest load finishes.
function skReloadSoon(ms){
 if(!SK.lanes.length)return;
 const lanes=SK.lanes,was=SK.playing||(reloadLanes===lanes&&reloadPlay);
 if(SK.playing)skStop();
 reloadPlay=was;
 reloadLanes=lanes;
 reloadSeq++;
 for(const lane of lanes){
  if(lane.ctl){lane.ctl.abort();lane.ctl=null}
  lane.state='loading'
 }
 drawSK();
 clearTimeout(reloadT);
 reloadT=setTimeout(()=>{
  reloadT=null;
  if(lanes!==SK.lanes||!lanes.length){reloadLanes=null;reloadPlay=false;return}
  skReload(reloadPlay)
 },ms)
}
async function skReload(play){
 const seq=reloadSeq,lanes=SK.lanes,was=play||SK.playing;
 if(SK.playing)skStop();
 reloadPlay=was;
 lanes.forEach(skLoad);
 let pending;
 do{
  pending=lanes.map(l=>l.loadPromise);
  await Promise.all(pending);
  if(seq!==reloadSeq)return
 }while(lanes===SK.lanes&&lanes.some((l,k)=>l.loadPromise!==pending[k]));
 const resume=reloadPlay;
 reloadLanes=null;reloadPlay=false;
 if(lanes!==SK.lanes)return;
 drawSK();
 if(resume)skPlay()
}
// a soloed drum pad solos its lane too: you hear just that pad
const laneSolo=l=>l.solo||(l.type==='drums'&&l.pads.some(p=>p.solo));
function skGains(){const solo=SK.lanes.some(laneSolo);SK.lanes.forEach(l=>{if(l.g)l.g.gain.setTargetAtTime(l.mute||(solo&&!laneSolo(l))?0:laneGain(l),AC.currentTime,0.02)})}
if(Object.keys(D.sections||{}).length&&$('secsel'))$('secsel').hidden=false;  // the section filter, once sections exist
// ---------- sustain loops (loopfind.py): where a pad, drone or held chord loops seamlessly. D.loops[i] = [start, end, crossfade]
const LOOPS=D.loops||{},HOLDBUF=lruMap(24);
function bakeLoop(buf,a,b,xf){const sr=buf.sampleRate,A=Math.round(a*sr),B=Math.round(b*sr),N=Math.round(xf*sr),out=AC.createBuffer(buf.numberOfChannels,buf.length,sr);
 for(let c=0;c<buf.numberOfChannels;c++){const d=buf.getChannelData(c).slice();if(N>0&&A-N>=0)for(let k=0;k<N;k++){const g=Math.sin(k/N*Math.PI/2)**2;d[B-N+k]=d[B-N+k]*(1-g)+d[A-N+k]*g}out.copyToChannel(d,c)}return out}
// a loop for a held sound the library has no seamless loop for (or one outside the piece that plays): made from the
// piece itself, cheaply, the same steps as loopfind.seam_loop (so a render holds a hit as the page does). The attack
// plays once and the body loops: from after the attack (a quarter of the way in at least) to before it fades below
// half its usual level, the end on a rising zero crossing, the start the rising zero crossing in the first 35% of
// that body whose 20 ms before it sounds most like the 20 ms before the end (waveform and level: the two get blended),
// a longer loop winning a tie; a crossfade of a fifth of the loop, 30 to 150 ms.
// -> {a, b, xf} in seconds of buf, or null (a piece under 60 ms: too short to loop)
function seamLoop(buf,from,len){const sr=buf.sampleRate,lo=Math.max(0,Math.round(from*sr)),hi=Math.min(buf.length,Math.round((from+len)*sr)),L=hi-lo;
 if(L<0.06*sr)return null;
 const nc=buf.numberOfChannels,x=new Float64Array(L);for(let c=0;c<nc;c++){const d=buf.getChannelData(c);for(let i=0;i<L;i++)x[i]+=d[lo+i]/nc}
 const hop=Math.max(1,Math.floor(0.01*sr)),nf=Math.floor(L/hop),env=new Float64Array(nf);
 for(let f=0;f<nf;f++){let s=0;for(let i=f*hop;i<(f+1)*hop;i++)s+=x[i]*x[i];env[f]=Math.sqrt(s/hop+1e-12)}
 let pk=0;for(let f=1;f<Math.max(1,Math.floor(nf/3));f++)if(env[f]>env[pk])pk=f;  // the attack
 let t0=Math.max((pk+3)*hop,Math.floor(L/4)),t1=L;
 const f0=Math.floor(t0/hop),body=Array.from(env.slice(f0)).sort((p,q)=>p-q),ref=body.length?body[Math.floor(body.length/2)]:0;
 for(let f=nf-1;f>=f0;f--)if(env[f]>=0.5*ref){t1=Math.min(L,(f+1)*hop);break}  // before it fades
 if(t1-t0<0.04*sr){t0=Math.floor(0.4*L);t1=L}
 const W=Math.max(16,Math.min(Math.floor(0.02*sr),Math.floor((t1-t0)/4)));
 let b=t1;for(let i=t1-1;i>Math.max(0,t1-Math.floor(0.005*sr));i--)if(x[i-1]<0&&x[i]>=0){b=i;break}
 const span=t1-t0,a0=Math.max(t0,W),a1=t0+Math.floor(0.35*span);let c=[];
 for(let a=Math.max(1,a0);a<=a1;a++)if(x[a-1]<0&&x[a]>=0)c.push(a);
 if(c.length>400)c=Array.from({length:400},(_,k)=>c[Math.round(k*(c.length-1)/399)]);
 if(!c.length)c=Array.from({length:64},(_,k)=>Math.round(a0+k*(a1-a0)/63));
 const st=(e)=>{let m=0;for(let i=e-W;i<e;i++)m+=x[i];m/=W;let n=0,q=0;for(let i=e-W;i<e;i++){n+=(x[i]-m)**2;q+=x[i]*x[i]}return {m,n:Math.sqrt(n)+1e-9,r:Math.sqrt(q/W)}};
 const B=st(b);let best=null,at=t0;
 for(const a of c){if(a-W<0||b-a<W)continue;const A=st(a);let d=0;for(let i=0;i<W;i++)d+=(x[a-W+i]-A.m)*(x[b-W+i]-B.m);
  const s=d/(A.n*B.n)-0.8*Math.abs(Math.log((A.r+1e-9)/(B.r+1e-9)))+0.1*(b-a)/span;if(best===null||s>best){best=s;at=a}}
 if(b-at<16)return null;
 return {a:(lo+at)/sr,b:(lo+b)/sr,xf:Math.min(0.15,Math.max(0.03,0.2*(b-at)/sr),at/sr,(b-at)/2/sr)}}
// a held sound's loop, baked: the library's seamless one when it lies inside the piece that plays (lp: [start, end,
// crossfade] in seconds of buf), else one made from the piece (seamLoop). Once per buffer and piece. -> {buf, a, b}
const HELD=new WeakMap();
function holdLoop(buf,from,len,lp){let m=HELD.get(buf);if(!m)HELD.set(buf,m=new Map());const key=from.toFixed(5)+'|'+len.toFixed(5)+'|'+(lp||'');
 if(m.has(key))return m.get(key);
 const L=lp&&lp[0]>=from-1e-4&&lp[1]<=from+len+1e-4&&lp[1]-lp[0]>=0.05?{a:lp[0],b:lp[1],xf:lp[2]}:seamLoop(buf,from,len);
 const h=L?{buf:bakeLoop(buf,L.a,L.b,L.xf),a:L.a,b:L.b,lib:L.a===(lp&&lp[0])}:null;
 m.set(key,h);if(m.size>6)m.delete(m.keys().next().value);return h}
// the library's loop for sample i in seconds of buf: a lane's clip, a one-shot's audio, is conformed (re-pitched /
// stretched), so its loop points scale with its length
const libLoop=(i,buf)=>{const lp=LOOPS[i];if(!lp||!buf)return null;const r=buf.duration/((S[i]||[])[F.dur]||buf.duration);return [lp[0]*r,Math.min(buf.duration,lp[1]*r),lp[2]*r]};
// a held lane: round its loop, inside the piece you trimmed it to
function laneHold(l){if(!l.hold||!l.buf)return null;const [from,len]=skRegion(l);return holdLoop(l.buf,from,len,libLoop(l.i,l.buf))}
async function holdPlay(i,btn){if(players.has('hold')){stopAll();return}stopAll();const lp=LOOPS[i],p=S[i][F.path];btn.classList.add('on');
 let buf;try{buf=await decodedOnce(HOLDBUF,p,url(p),b=>bakeLoop(b,lp[0],lp[1],lp[2]))}catch(e){btn.classList.remove('on');toast('could not load it');return}AC.resume();
 const s=AC.createBufferSource(),g=AC.createGain();s.buffer=buf;s.loop=true;s.loopStart=lp[0];s.loopEnd=lp[1];s.connect(g);g.connect(AC.destination);s.start();
 players.set('hold',{pause(){const t=AC.currentTime;g.gain.setTargetAtTime(0,t,0.12);s.stop(t+0.8);btn.classList.remove('on')},duration:NaN});
 setNP(p,i,'∞ holding on its loop · '+(S[i][F.title]||''),null)}
document.addEventListener('click',e=>{const b=e.target.closest('#holdit');if(!b)return;e.stopPropagation();holdPlay(+b.dataset.i,b)});
// a lane can be trimmed to part of its clip: trim = [from, to] as fractions of the (conformed) clip
const skRegion=l=>{const d=l.buf.duration,[a,b]=l.trim||[0,1];return [a*d,Math.max(0.01,(b-a)*d)]};
function skVoice(ctx,dest,l,t,dur,arr,xf=0){const s=ctx.createBufferSource();s.buffer=l.buf;const h=laneHold(l);if(h){s.buffer=h.buf;s.loop=true;s.loopStart=h.a;s.loopEnd=h.b}const g=ctx.createGain();s.connect(g);g.connect(dest);
 let off=skRegion(l)[0];const lead=l.every===0||!skPulse(l)?0:skAttack(l);t+=l.nudge||0;
 if(lead>0){if(t-lead>=ctx.currentTime+0.005)t-=lead;else{off+=lead;dur=Math.max(0.01,dur-lead)}}
 const fi=Math.min(Math.max(0.004,(l.fin||0)/1000),dur/2),fo=Math.min(Math.max(0.004,xf,(l.fout||0)/1000),dur/2);
 g.gain.setValueAtTime(0,t);g.gain.linearRampToValueAtTime(1,t+fi);g.gain.setValueAtTime(1,Math.max(t+fi,t+dur-fo));g.gain.linearRampToValueAtTime(0,t+dur);s.start(t,off,dur);
 if(ctx===AC){(l.on||(l.on=[])).push({t0:t,off,dur});if(l.on.length>8)l.on.shift()}  /* remembered for the playhead */if(arr){arr.push(s);s.onended=()=>{const k=arr.indexOf(s);if(k>=0)arr.splice(k,1)}}}
// bars since the lane came in (a lane ticked for a later section counts its loop from there, not from bar 0), and how
// many bars it stays on from this one (up to n): a loop longer than its section stops where the section does
function laneSince(l,bar){let b=bar;while(b>0&&laneOn(l,b-1))b--;return bar-b}
function laneAhead(l,bar,n){let k=1;while(k<n&&laneOn(l,bar+k))k++;return k}
function skBar(ctx,dest,l,bar,t,L,arr){if(!laneOn(l,bar))return;if(l.type==='drums'){drumBar(ctx,dest,l,bar,t,L,arr);return}if(!l.buf)return;const R=skRegion(l)[1],at=laneSince(l,bar);
 if(l.every===0){const n=Math.max(1,Math.round(R/L));if(at%n)return;skVoice(ctx,dest,l,t,Math.min(R,laneAhead(l,bar,n)*L),arr)}
 else{if(at%l.every)return;const cut=R>l.every*L||!!laneHold(l);skVoice(ctx,dest,l,t+l.offset*L/4,cut?l.every*L+0.15:R,arr,cut?0.15:0)}}  // a longer clip fades out under the next pass
// ---------- the drum lane: drum one-shots as pads in a step sequencer (16 steps a bar, 1 or 2 bars, velocity, swing)
// It's one lane, so mute / solo / its fader and every export (bounce, stems, Live set) treat it like any other.
const DSTEPS=32;  // steps stored per pad (2 bars); a 1-bar pattern uses the first 16
// the same kinds as drumkit.py (single hits; layered ones go by their first drum)
function drumKind(i){const t=(S[i][F.sub]||'').toLowerCase();
 return /^kick/.test(t)?'kick':/^snare/.test(t)?'snare':/rim|clap/.test(t)?'clap':/hat/.test(t)?'hat':/ride|crash|cymbal/.test(t)?'cymbal':/shaker|tamb/.test(t)?'shaker':/tom/.test(t)?'tom':'perc'}
function drumStarter(kind){const s=new Array(DSTEPS).fill(0),on=(ks,v=1)=>ks.forEach(k=>{s[k]=v;s[k+16]=v});
 if(kind==='kick'){on([0,10]);on([8],0.75)}else if(kind==='snare')on([4,12]);else if(kind==='clap')on([4,12],0.8);else if(kind==='cymbal')s[0]=0.8;else if(kind==='hat'){for(let k=0;k<DSTEPS;k+=2)s[k]=k%4?0.5:0.8}
 else if(kind==='shaker'){for(let k=0;k<DSTEPS;k++)s[k]=k%2?0.3:0.5}else if(kind==='tom')on([14],0.7);else on([6],0.6);return s}
function drumLane(make){let l=SK.lanes.find(x=>x.type==='drums');if(l||!make)return l;if(SK.lanes.length>=8)return null;
 l={type:'drums',pads:[],bars:1,swing:0,db:-4,mute:false,solo:false,state:'ok',buf:null};SK.lanes.push(l);return l}
const PADBUF=lruMap(128);  // path -> decoding promise: the slices of one loop share it
async function drumPadLoad(p){if(p.buf)return;try{
 p.buf=await decodedOnce(PADBUF,p.path,url(p.path));p.norm=skNorm(p.buf);
 if(p.start==null){p.start=padAttack(p.buf);p.auto=p.start>0.003}}catch(e){p.err=true}
 await drumTakesLoad(p)}
// alternate takes (round robin): other hits of the same drum from the same song, each starting on its own hit
async function drumTakesLoad(p){const T=p.takes||[];if(!T.length){p.tk=[];return}if(p.tk&&p.tk.length===T.length&&p.tk.every((x,k)=>x.path===T[k]))return;
 p.tk=(await Promise.all(T.map(async path=>{try{
  const buf=await decodedOnce(PADBUF,path,url(path));return {path,buf,norm:skNorm(buf),start:padAttack(buf)}}catch(e){return null}}))).filter(Boolean)}
// which recording plays this hit: the n-th hit of the pad in the song cycles main, take 2, take 3… (the same every
// pass, so playback, bounce and the exported MIDI agree)
// ⇧-click pins a step to one take; "shuffled" is a seeded shuffle bag, so it
// still plays the same every time and the export matches (drumexport.take_idx is the same function)
function takeHash(x){x=Math.imul(x^(x>>>16),0x45d9f3b)>>>0;x=Math.imul(x^(x>>>16),0x45d9f3b)>>>0;return (x^(x>>>16))>>>0}
function takePerm(b,n,s){const P=[...Array(n).keys()];for(let k=n-1;k>0;k--){const j=takeHash(b*131+k+s)%(k+1);[P[k],P[j]]=[P[j],P[k]]}return P}
function takeIdx(p,h,j,nT){const pin=p.pins&&p.pins[j];if(pin)return Math.min(pin-1,nT-1);if(p.order!=='shuffle'||nT<2)return h%nT;
 const s=(p.seed||1)*7919;if(nT===2)return takeHash(h+s)%2;  // a shuffle bag: each take once in a random order, then a new order
 const b=Math.floor(h/nT),P=takePerm(b,nT,s);if(b>0&&P[0]===takePerm(b-1,nT,s)[nT-1])[P[0],P[1]]=[P[1],P[0]];return P[h%nT]}
function drumTake(l,p,idx,bar){const T=p.tk||[];if(!T.length||bar==null)return null;const n=16*l.bars,act=[];for(let k=0;k<n;k++)if(p.steps[k])act.push(k);
 const h=Math.floor(bar/l.bars)*act.length+Math.max(0,act.indexOf(idx)),w=takeIdx(p,h,idx,T.length+1);return w?T[w-1]:null}  // pads start on the hit, not on silence before it
async function drumLoad(l){l.state='loading';await Promise.all(l.pads.map(drumPadLoad));
 l.buf=l.pads.map(p=>p.buf).filter(Boolean).sort((a,b)=>b.duration-a.duration)[0]||AC.createBuffer(1,1,44100);l.state='ok'}  // buf: so "is it loaded" checks pass
async function drumAdd(i,{quiet=false,starter=true}={}){const l=drumLane(true);if(!l){toast('the sketchpad holds 8 lanes');return}
 if(l.pads.some(p=>p.path===S[i][F.path])){if(!quiet)toast('already in the drum lane');return}if(l.pads.length>=16){toast('the drum lane holds 16 pads');return}
 if(!PROJ.bpm){PROJ.bpm=S[i][F.bpm]||120;try{localStorage.setItem('atlasProj',JSON.stringify(PROJ))}catch(e){}drawProj()}
 const kind=drumKind(i),first=!l.pads.some(p=>drumKind(p.i)===kind);  // a starter pattern for the first pad of each kind
 const pad={i,path:S[i][F.path],db:0,mute:false,steps:starter&&first?drumStarter(kind):new Array(DSTEPS).fill(0)};
 l.pads.push(pad);SK.open=true;drawSK();drawProj();await drumLoad(l);drawSK();if(!quiet)toast(`pad ${l.pads.length} in the drum lane (${kind})`)}
// 🥁 build a kit around this: the hit goes into the drum lane, then the finder looks for the rest of a kit that sounds
// like it (the hits it's missing, recorded alike)
document.addEventListener('click',async e=>{if(!e.target.closest('#kitaround'))return;e.stopPropagation();if(st.sel==null)return;
 await drumAdd(st.sel,{quiet:true});const l=drumLane();if(!l)return;if(!(l.find&&!l.find.error))drumFind(l);
 setTimeout(()=>$('sk').scrollIntoView({block:'nearest',behavior:'smooth'}),100)},true);
// offline (bounce, stems): a whole bar at once. Live playback uses drumTick, step by step, so edits are heard at once.
function drumBar(ctx,dest,l,bar,t,L,arr){const base=(bar%l.bars)*16,st=L/16,solo=l.pads.some(p=>p.solo);
 if(ctx===AC){(l.sched||(l.sched=[])).push({t,bar});if(l.sched.length>8)l.sched.shift()}
 for(let s=0;s<16;s++)l.pads.forEach(p=>{if(!p.buf||p.mute||(solo&&!p.solo))return;drumStep(ctx,dest,l,p,base+s,t+s*st+(s%2?l.swing*st:0),arr,bar)})}
// one step of one pad: velocity, humanize (timing ±12 ms, velocity ±15% at 100%), a flam (a soft grace hit 20 ms
// before), and choke groups (a hit cuts off whatever else in its group is still ringing: closed hat chokes open hat)
function drumStep(ctx,dest,l,p,idx,t,arr,bar){let v=p.steps[idx];if(!v)return null;const h=l.human||0,tk=drumTake(l,p,idx,bar);
 if(h){t+=(Math.random()*2-1)*0.012*h;v=Math.max(0.05,Math.min(1,v*(1+(Math.random()*2-1)*0.15*h)))}
 if(p.flams&&p.flams[idx])drumHit(ctx,dest,p,t-0.02,v*0.45,arr,tk);
 const src=drumHit(ctx,dest,p,t,v,arr,tk);
 if(src&&p.choke){const m=(l._choke||(l._choke=new WeakMap())),g=m.get(ctx)||{};m.set(ctx,g);const prev=g[p.choke];
  if(prev&&prev!==src&&prev._t<=t){try{prev._g.gain.cancelScheduledValues(t);prev._g.gain.setTargetAtTime(0,Math.max(t,ctx.currentTime),0.004);prev.stop(t+0.06)}catch(e){}}
  g[p.choke]=src}
 return src}
function drumTick(l){const L=barLen(),st=L/16,solo=l.pads.some(p=>p.solo);if(l.nextAbs==null)l.nextAbs=Math.max(0,Math.ceil((AC.currentTime-SK.start)/st));
 l.live=l.live||new Map();
 const look=document.hidden?1.5:0.25;  // background tabs tick about once a second: look further ahead there
 while(SK.start+l.nextAbs*st<AC.currentTime+look){const abs=l.nextAbs++,bar=Math.floor(abs/16),s=abs%16,base=(bar%l.bars)*16;
  if(s===0){(l.sched||(l.sched=[])).push({t:SK.start+bar*L,bar});if(l.sched.length>8)l.sched.shift()}
  const t=SK.start+abs*st+(s%2?l.swing*st:0);
  if(!laneOn(l,bar))continue;
  l.pads.forEach((p,r)=>{if(!p.steps[base+s]||!p.buf||p.mute||(solo&&!p.solo))return;const src=drumStep(AC,l.g,l,p,base+s,t,SK.voices,bar);if(src)l.live.set(r+':'+(base+s),{src,t})})}
 if(l.live.size>256)[...l.live.keys()].slice(0,128).forEach(k=>l.live.delete(k))}
// a step switched on inside the window drumTick has already scheduled still plays in this pass
function drumLateStep(l,r,j){if(!SK.playing||!l.g||l.nextAbs==null)return;const p=l.pads[r],st=barLen()/16,solo=l.pads.some(x=>x.solo);
 if(!p.buf||p.mute||(solo&&!p.solo))return;
 const guard=AC.currentTime+0.01,swing=(l.swing||0)*st;
 const first=Math.max(0,Math.ceil((guard-SK.start-Math.max(0,swing))/st));
 for(let abs=first;abs<l.nextAbs;abs++){const bar=Math.floor(abs/16),s=abs%16;
  if((bar%l.bars)*16+s!==j||!laneOn(l,bar))continue;
  const t=SK.start+abs*st+(s%2?swing:0);if(t<guard)continue;
  const src=drumStep(AC,l.g,l,p,j,t,SK.voices,bar);if(src)l.live.set(r+':'+j,{src,t})}}
function drumCancelStep(l,r,j){
 const key=r+':'+j,q=l.live&&l.live.get(key);
 if(q&&q.t>AC.currentTime){try{q.src.stop()}catch(e){}l.live.delete(key)}
}
function drumHit(ctx,dest,p,t,v,arr,tk){if(!p.buf)return null;
  const tt=Math.max(t,ctx.currentTime),src=ctx.createBufferSource(),g=ctx.createGain(),B=tk?tk.buf:p.buf;src.buffer=B;
  // a take keeps the pad's edits: same length from its own hit, same tune, decay and level
  // start()'s duration is in the buffer's own seconds (spanC), whatever the rate: len is how long that lasts
  const rate=padRate(p),a=tk?tk.start:(p.start||0),span=tk?(p.end?p.end-(p.start||0):B.duration-a):((p.end||B.duration)-a),
   spanC=Math.max(0.005,Math.min(span,B.duration-a)),len=spanC/rate,amp=v*((tk?tk.norm:p.norm)||1)*Math.pow(10,(p.db||0)/20);
  src.playbackRate.value=rate;src.connect(g);g.connect(dest);g.gain.setValueAtTime(amp,tt);
  if(p.decay){g.gain.setTargetAtTime(0,tt+0.005,p.decay/4.6);src.start(tt,a,Math.min(spanC,p.decay*1.5*rate))}  // -40 dB at `decay`
  else{g.gain.setValueAtTime(amp,tt+Math.max(0,len-0.004));g.gain.linearRampToValueAtTime(0,tt+len);src.start(tt,a,spanC)}
  src._g=g;src._t=tt;  // for choke groups
  if(arr){arr.push(src);src.onended=()=>{const k=arr.indexOf(src);if(k>=0)arr.splice(k,1)}}return src}
function drumLaneHTML(l,k){const n=16*l.bars;
 return `<div class="lane dlane${l.mute?' muted':''}" data-ln="${k}">
 <label class="onoff" title="turn the drum lane on or off"><input type="checkbox" data-skon="${k}" ${l.mute?'':'checked'}><span></span></label>
 <div class="lname"><div class="name">${secChips(l,k)}<span class="badge" style="background:${col('Percussion')}">${AB.Percussion}</span>Drums · ${l.pads.length} pad${l.pads.length===1?'':'s'}</div><div class="meta" title="click: on → soft → off · scroll over a step: its velocity · ⌥-click: a flam">click · scroll = velocity · ⌥ = flam</div></div>
 <div class="ctl"><select data-dbars="${k}" title="pattern length"><option value="1">1 bar</option><option value="2" ${l.bars===2?'selected':''}>2 bars</option></select>
  <label title="delays every other 16th: 0 = straight">swing <input type="range" min="0" max="0.6" step="0.05" value="${l.swing}" data-dswing="${k}" style="width:70px"></label>
  <label title="loosens timing (up to ±12 ms) and velocity (up to ±15%), so it isn't machine-tight">humanize <input type="range" min="0" max="1" step="0.05" value="${l.human||0}" data-dhuman="${k}" style="width:60px"></label>
  <button class="tbtn" data-dmidi="${k}" title="a Drum Rack of these pads (trimmed and edited as here, choke groups included) and a MIDI clip of the pattern, for Live">⇩ MIDI + rack</button>
  <button class="tbtn" data-dstart="${k}" title="a starter pattern from the pad types (kick, snare, hats…)">✨ starter</button><button class="tbtn" data-dclear="${k}">clear</button>
  <button class="tbtn${l.find?' on':''}" data-dfind="${k}" title="hits for the kinds this kit is missing, that sound like they were recorded with the pads you have">🔎 complete the kit</button></div>
 <div class="fader" title="drum lane volume · double-click for 0 dB"><input type="range" min="-24" max="6" step="0.5" value="${l.db||0}" data-skv="${k}"><output>${dbTxt(l.db||0)}</output></div>
 <button class="tbtn${l.solo?' on':''}" data-sks="${k}" title="solo">S</button><button class="tbtn" data-skx="${k}" title="remove the drum lane">✕</button>
 <div class="dgrid" data-dgrid="${k}" style="--n:${n}">${l.pads.map((p,r)=>{const s=S[p.i]||[];return `<div class="drow${p.mute?' muted':''}">
  <button class="tbtn" data-dpad="${k}:${r}" title="hear it">▶</button><button class="dlab dedit${p.open?' on':''}" data-dedit="${k}:${r}" title="${esc(s[F.artist]||'')} — ${esc(s[F.title]||'')} · click to ${p.open?'close':'open'} this pad's editor (start, end, tune, decay)"><span class="dtri">${p.open?'▾':'▸'}</span>${esc(p.label||s[F.sub]||'hit')}${p.tune||p.decay||p.end||(p.start>0.003&&!p.auto)?' ✎':''}</button>
  <div class="dsteps">${p.steps.slice(0,n).map((v,j)=>`<button class="dstep${v?' on':''}${j%4===0?' beat':''}${p.flams&&p.flams[j]?' flam':''}${p.pins&&p.pins[j]&&(p.takes||[]).length?' pin':''}" data-dstep="${k}:${r}:${j}" ${p.pins&&p.pins[j]?`data-pin="${p.pins[j]}"`:''} ${v?`style="--v:${Math.round(v*100)}%"`:''} title="${v?`velocity ${Math.round(v*100)}%${p.flams&&p.flams[j]?' · flam':''}`:'off'}"></button>`).join('')}</div>
  <button class="tbtn${(p.takes||[]).length?' on':''}" data-dtakes="${k}:${r}" title="${(p.takes||[]).length?`alternating ${p.takes.length+1} takes of this hit (round robin) · ⇧-click a step to pin it to one take · click to show or hide its takes row (hear each, pick the main one, shuffle, off)`:'alternate takes (round robin): cycle through other hits of this drum from the same song, so repeated hits sound played, not copied'}">🔁${(p.takes||[]).length?' '+(p.takes.length+1):''}</button>
  <select class="dchoke" data-dchoke="${k}:${r}" title="choke group: pads in the same group cut each other off, like a real hi-hat (a closed hat silences a ringing open hat). Put both hats in group 1; pads with no choke ring over each other"><option value="0">no choke</option>${[1,2,3].map(g=>`<option value="${g}" ${p.choke===g?'selected':''}>choke grp ${g}</option>`).join('')}</select>
  <span class="dvol" title="this pad's volume against the other pads (every pad starts equally loud at 0 dB) · double-click for 0 dB"><input type="range" min="-24" max="6" step="0.5" value="${p.db||0}" data-dpv="${k}:${r}"><output>${dbTxt(p.db||0)}</output></span>
  <span class="dsm"><button class="tbtn${p.solo?' on':''}" data-dsolo="${k}:${r}" title="solo: hear only this pad (and any other soloed pads)">S</button><button class="tbtn${p.mute?' on':''}" data-dmute="${k}:${r}" title="mute this pad">M</button></span><button class="tbtn" data-dpx="${k}:${r}" title="remove this pad">✕</button></div>${p.tkopen!==false?takesHTML(k,p,r):''}${p.open?padEditHTML(l,k,p,r):''}`}).join('')||'<div class="sub">add drum one-shots with ＋, or send a song\'s drum rack here</div>'}${drumFindHTML(l,k)}</div></div>`}
// (pre: the attributes' prefix: a Mashup drum rack shows the same finder)
function drumFindHTML(l,k,pre='df'){const f=l.find;if(!f)return'';if(f.loading&&!f.missing)return '<div class="sub dfind">listening for hits that match this kit…</div>';if(f.error)return `<div class="sub dfind">${esc(f.error)}</div>`;
 const rows=f.missing.filter(m=>f.all||!m.have);
 const pick=(m,p)=>{const i=byPath.get(p.path);if(i==null)return'';const s=S[i];const steer=f.steer[m.kind]===p.path;
  return `<span class="dfpick${steer?' steer':''}"><button class="tbtn" data-${pre}play="${esc(p.path)}" title="hear it">▶</button><span class="sub" title="${esc(s[F.artist])} — ${esc(s[F.title])} · ${esc(p.sub)}">${esc(s[F.artist]).slice(0,18)}${p.same_song?' · same song':''}</span>
   <button class="tbtn" data-${pre}steer="${k}|${m.kind}|${esc(p.path)}" title="more like this: re-rank ${esc(m.label.toLowerCase())} toward this one's sound (click again to undo)">≈</button><button class="tbtn" data-${pre}no="${k}|${m.kind}|${esc(p.path)}" title="not this one: the next slides in">✕</button><button class="tbtn" data-${pre}add="${i}" title="add it as a pad (with a starter part)">＋</button></span>`};
 return `<div class="dfind"><div class="sub" style="display:flex;gap:8px;align-items:center;flex-wrap:wrap"><span>${rows.length?'Picked to sound like the same recording (room, tape, brightness):':'Every kind is covered.'}</span>
  <label><input type="checkbox" data-${pre}all="${k}" ${f.all?'checked':''}> also kinds you have (alternatives)</label>${f.loading?'<span>…</span>':''}</div>
  ${rows.map(m=>{const vis=m.picks.filter(p=>!f.hidden.has(p.path)&&!GONE.has(byPath.get(p.path))),o=Math.min(f.off[m.kind]||0,Math.max(0,vis.length-3)),page=vis.slice(o,o+3);
  return `<div class="dfrow"><span class="dlab">${esc(m.label)}${m.have?' <span class="sub">(have)</span>':''}${m.steered?' <span class="sub">· steered</span>':''}</span><div class="dfpicks">${page.map(p=>pick(m,p)).join('')||'<span class="sub">no more</span>'}
   <span class="dfnav">${o>0?`<button class="tbtn" data-${pre}more="${k}|${m.kind}|-3" title="back">‹</button>`:''}<span class="sub">${vis.length?`${o+1}–${Math.min(o+3,vis.length)} of ${vis.length}`:''}</span>${o+3<vis.length?`<button class="tbtn" data-${pre}more="${k}|${m.kind}|3" title="three more">↻ more</button>`:''}</span></div></div>`}).join('')}</div>`}
async function drumFind(l,keep){const prev=l.find||{};l.find={...prev,loading:true,missing:keep?prev.missing:null,off:keep?prev.off||{}:{},hidden:prev.hidden||new Set(),steer:prev.steer||{},all:!!prev.all};drawSK();
 try{const r=await api('api/drumkit',{paths:l.pads.map(p=>p.path),steer:l.find.steer,everything:true});
  if(r.error)l.find={error:r.error};else{const off={...l.find.off};r.missing.forEach(m=>{if(m.steered)off[m.kind]=0});Object.assign(l.find,{missing:r.missing,loading:false,off})}}catch(e){l.find={error:"couldn't search: "+e.message}}drawSK()}
// the playing step lights up
function drumHeads(){const now=AC.currentTime;SK.lanes.forEach((l,k)=>{if(l.type!=='drums')return;const g=document.querySelector(`[data-dgrid="${k}"]`);if(!g)return;
 const L=barLen(),v=(l.sched||[]).filter(x=>now>=x.t&&now<x.t+L).pop(),cur=SK.playing&&v?(v.bar%l.bars)*16+Math.floor((now-v.t)/(L/16)):-1;
 if(g._cur===cur)return;g._cur=cur;g.querySelectorAll('.dstep.now').forEach(b=>b.classList.remove('now'));if(cur>=0)g.querySelectorAll(`[data-dstep$=":${cur}"]`).forEach(b=>b.classList.add('now'))})}
$('sk').addEventListener('click',async e=>{const t=e.target.closest('[data-dstep],[data-dpad],[data-dpx],[data-dmute],[data-dsolo],[data-dstart],[data-dclear],[data-dfind],[data-dfplay],[data-dfadd],[data-dfmore],[data-dfno],[data-dfsteer]');if(!t)return;e.stopPropagation();
 if(t.dataset.dfmore!=null){const [k,kind,d]=t.dataset.dfmore.split('|'),f=SK.lanes[+k].find;f.off[kind]=Math.max(0,(f.off[kind]||0)+(+d));drawSK();return}
 if(t.dataset.dfno!=null){const [k,,p]=t.dataset.dfno.split('|');SK.lanes[+k].find.hidden.add(p);drawSK();return}
 if(t.dataset.dfsteer!=null){const [k,kind,p]=t.dataset.dfsteer.split('|'),l=SK.lanes[+k];if(l.find.steer[kind]===p)delete l.find.steer[kind];else l.find.steer[kind]=p;drumFind(l,true);return}
 if(t.dataset.dfind!=null){const l=SK.lanes[+t.dataset.dfind];if(l.find&&!l.find.loading){l.find=null;drawSK();return}drumFind(l);return}
 if(t.dataset.dfplay!=null){stopAll();const a=new Audio(url(t.dataset.dfplay));a.play().catch(()=>{});players.set('df',a);a.onended=()=>players.delete('df');return}
 if(t.dataset.dfadd!=null){const l=drumLane();await drumAdd(+t.dataset.dfadd);if(l&&l.find)drumFind(l,true);return}
 if(t.dataset.dstep){const [k,r,j]=t.dataset.dstep.split(':').map(Number),l=SK.lanes[k],p=l.pads[r],v=p.steps[j];
  if(e.shiftKey&&(p.takes||[]).length){p.pins=p.pins||new Array(DSTEPS).fill(0);p.pins[j]=((p.pins[j]||0)+1)%(p.takes.length+2);if(!v){p.steps[j]=1;drumLateStep(l,r,j)}drawSK();return}
  if(e.altKey){p.flams=p.flams||new Array(DSTEPS).fill(0);p.flams[j]=p.flams[j]?0:1;if(!v){p.steps[j]=1;drumLateStep(l,r,j)}drawSK();return}
  p.steps[j]=!v?1:v>0.7?0.55:0;if(!v)drumLateStep(l,r,j);else if(!p.steps[j])drumCancelStep(l,r,j);
  t.classList.toggle('on',!!p.steps[j]);t.style.setProperty('--v',Math.round(p.steps[j]*100)+'%');
  return}
 if(t.dataset.dpad){const [k,r]=t.dataset.dpad.split(':').map(Number),p=SK.lanes[k].pads[r];if(!p.buf)return;AC.resume();
  const one={...SK.lanes[k],pads:[{...p,steps:[1],mute:false,solo:false}],bars:1,swing:0,sched:[],_choke:null};drumBar(AC,AC.destination,one,0,AC.currentTime+0.01,barLen(),null);return}  // (its own sched/choke: a preview must not move the playing lane's playhead)
 if(t.dataset.dmute){const [k,r]=t.dataset.dmute.split(':').map(Number),p=SK.lanes[k].pads[r];p.mute=!p.mute;drawSK();return}
 if(t.dataset.dsolo){const [k,r]=t.dataset.dsolo.split(':').map(Number),p=SK.lanes[k].pads[r];p.solo=!p.solo;skGains();drawSK();return}
 if(t.dataset.dpx){const [k,r]=t.dataset.dpx.split(':').map(Number),l=SK.lanes[k];l.pads.splice(r,1);if(!l.pads.length)SK.lanes.splice(k,1);if(!SK.lanes.length)skStop();drawSK();drawProj();return}
 const l=SK.lanes[+(t.dataset.dstart??t.dataset.dclear)];
 if(t.dataset.dclear!=null){l.pads.forEach(p=>p.steps.fill(0));drawSK();return}
 const seen=new Set();l.pads.forEach(p=>{const kd=drumKind(p.i);p.steps=seen.has(kd)?new Array(DSTEPS).fill(0):drumStarter(kd);seen.add(kd)});drawSK()},true);
$('sk').addEventListener('change',e=>{const t=e.target;if(t.dataset.dbars!=null){const l=SK.lanes[+t.dataset.dbars];l.bars=+t.value;
  if(l.bars===2)l.pads.forEach(p=>{if(!p.steps.slice(16).some(Boolean))for(let j=0;j<16;j++)p.steps[16+j]=p.steps[j]});drawSK()}},true);  // 1 → 2 bars: the second bar starts as a copy
document.addEventListener('click',async e=>{if(!e.target.closest('#racksk'))return;e.stopPropagation();
 const per={},order=['kick','snare','hat','shaker','tom','perc'],ids=[];  // a playable kit: up to 2 of each kind, 12 pads at most
 RACK.ids.forEach(i=>{const k=drumKind(i);(per[k]||(per[k]=[])).push(i)});order.forEach(k=>(per[k]||[]).slice(0,2).forEach(i=>ids.length<12&&ids.push(i)));const l=drumLane(true);if(!l){toast('the sketchpad holds 8 lanes');return}
 for(const i of ids)await drumAdd(i,{quiet:true});toast(`${ids.length} pads in the drum lane · press ▶ in the sketchpad`)},true);
$('sk').addEventListener('change',e=>{const t=e.target;if(t.dataset.dfall!=null){const l=SK.lanes[+t.dataset.dfall];l.find.all=t.checked;drawSK()}},true);
$('sk').addEventListener('change',e=>{const t=e.target;
 if(t.id==='skarr'){SK.arr=t.value.toUpperCase().replace(/[^A-H]/g,'').slice(0,16);
  SK.lanes.forEach(l=>{if(l.secs){l.secs=l.secs.split('').filter(c=>SK.arr.includes(c)).join('');if(!l.secs)l.secs=null}});drawSK()}
 else if(t.id==='sksec'){SK.sec=+t.value;drawSK()}},true);
$('sk').addEventListener('keydown',e=>{if(e.target.id==='skarr'&&e.key==='Enter')e.target.blur()},true);
$('sk').addEventListener('click',e=>{const b=e.target.closest('[data-sksec]');if(!b)return;e.stopPropagation();const [k,c]=b.dataset.sksec.split(':'),l=SK.lanes[+k];
 const cur=l.secs==null?secLetters().join(''):l.secs,next=cur.includes(c)?cur.replace(c,''):cur+c;
 l.secs=next.length===secLetters().length?null:[...next].sort().join('');drawSK()},true);
$('sk').addEventListener('wheel',e=>{const t=e.target.closest&&e.target.closest('[data-dstep]');if(!t)return;e.preventDefault();
 const [k,r,j]=t.dataset.dstep.split(':').map(Number),l=SK.lanes[k],p=l.pads[r],before=p.steps[j]||0;
 const v=Math.round(Math.max(0,Math.min(1,before+(e.deltaY<0?0.1:-0.1)))*10)/10;
 p.steps[j]=v;if(!before&&v>0)drumLateStep(l,r,j);else if(before&&!v)drumCancelStep(l,r,j);
 t.classList.toggle('on',!!v);t.style.setProperty('--v',Math.round(v*100)+'%');t.title=v?`velocity ${Math.round(v*100)}%`:'off'},{passive:false});
document.addEventListener('click',async e=>{const b=e.target.closest('#playit');if(!b)return;const i=+b.dataset.i;b.disabled=true;b.textContent='🎹 making it…';
 try{const r=await api('api/pad/playable',{path:S[i][F.path]});toast(`Playable pads/${r.adv||r.wav} · drop the .adv on a MIDI track: ${r.chords.join(' → ')||'its note'} plays on ${['C','D♭','D','E♭','E','F','F♯','G','A♭','A','B♭','B'][r.root%12]}${r.midi?'; the chords clip is next to it':''}`)}
 catch(err){toast('failed: '+err.message)}b.disabled=false;b.textContent='🎹 playable'});
document.addEventListener('click',async e=>{const b=e.target.closest('[data-dtakes]');if(!b)return;e.stopPropagation();const [k,r]=b.dataset.dtakes.split(':').map(Number),p=SK.lanes[k]&&SK.lanes[k].pads[r];if(!p)return;
 if((p.takes||[]).length){p.tkopen=p.tkopen===false;drawSK();return}
 b.disabled=true;let T=[];try{T=(await api('api/drums/takes?path='+encodeURIComponent(p.path))).takes.map(t=>t.path).filter(x=>byPath.has(x)&&!GONE.has(byPath.get(x)))}catch(err){}
 if(!T.length){b.disabled=false;toast('no other takes of this hit in its song');return}p.takes=T;p.tkopen=true;await drumTakesLoad(p);drawSK();toast(`${T.length+1} takes: hits now cycle through them`)},true);
$('sk').addEventListener('change',e=>{const t=e.target;if(t.dataset.dchoke!=null){const [k,r]=t.dataset.dchoke.split(':').map(Number);SK.lanes[k].pads[r].choke=+t.value||0}},true);
$('sk').addEventListener('input',e=>{const t=e.target;if(t.dataset.dhuman!=null)SK.lanes[+t.dataset.dhuman].human=+t.value},true);
$('sk').addEventListener('click',async e=>{const b=e.target.closest('[data-dmidi]');if(!b)return;e.stopPropagation();const l=SK.lanes[+b.dataset.dmidi];
 const name=(($('skname').value||'').trim()||SK.name||'Drums '+new Date().toISOString().slice(0,10))+' drums';b.textContent='exporting…';
 try{const r=await api('api/drums/export',{name,bpm:PROJ.bpm||120,bars:l.bars,swing:l.swing,
   pads:l.pads.map(p=>({path:p.path,label:p.label||(S[p.i]||[])[F.sub]||'',steps:p.steps.slice(0,16*l.bars),flams:(p.flams||[]).slice(0,16*l.bars),choke:p.choke||0,mute:!!p.mute,start:p.start||0,end:p.end||null,tune:p.tune||0,decay:p.decay||0,takes:(p.takes||[]).slice(),pins:(p.pins||[]).slice(0,16*l.bars),order:p.order||'cycle',seed:p.seed||1,
     db:p.db||0,norm:p.norm||1,tknorm:Object.fromEntries((p.tk||[]).filter(t=>t&&t.path).map(t=>[t.path,t.norm||1]))}))});  // (each pad's level as drumHit plays it: its fader and its normalizing)
  b.textContent='⇩ MIDI + rack';toast(`rack + MIDI clip → ${r.dest.split('/').slice(-2).join('/')} · drop the rack on a track, then the clip${r.note?` (${r.note})`:''}`)}catch(err){b.textContent='⇩ MIDI + rack';toast('export failed: '+err.message)}},true);
$('sk').addEventListener('input',e=>{const t=e.target;if(t.dataset.dswing!=null)SK.lanes[+t.dataset.dswing].swing=+t.value},true);
// ---------- editing pads inside the drum lane: start on the hit, end, tune, decay (all live, no rendering)
// where the hit really starts: the first sample above a quarter of the peak, backed up to where it rises from quiet
function padAttack(buf){const sr=buf.sampleRate,d=buf.getChannelData(0),n=Math.min(d.length,sr*3);let pk=0;for(let k=0;k<n;k++)pk=Math.max(pk,Math.abs(d[k]));
 let a=0;while(a<n&&Math.abs(d[a])<0.25*pk)a++;let b=a;const floor=0.03*pk,lim=Math.max(0,a-Math.floor(0.02*sr));while(b>lim&&Math.abs(d[b])>floor)b--;
 return Math.max(0,b/sr-0.001)}
const padRate=p=>Math.pow(2,(p.tune||0)/12);
function padWaves(){SK.lanes.forEach((l,k)=>{if(l.type!=='drums')return;l.pads.forEach((p,r)=>{
 if(!p.open||!p.buf)return;
 const c=reuseWaveCanvas(document.querySelector(`[data-dpc="${k}:${r}"]`),p,'data-dpc');
 if(c)padWave(c,p)
})})}
function padWave(c,p){const dpr=devicePixelRatio||1,W=Math.floor(c.clientWidth*dpr),H=Math.floor(56*dpr),buf=p.buf;
 if(!W||!H||!buf)return;
 const g=c.getContext('2d'),sr=buf.sampleRate;
 if(c.width!==W||c.height!==H){c.width=W;c.height=H}else g.clearRect(0,0,W,H);
 const view=Math.min(buf.duration,Math.max(0.5,(p.end||buf.duration)+0.1)),X=t=>t/view*W,s0=p.start||0,e0=p.end||buf.duration;
 const peaks=wavePeaks(buf,W,0,Math.min(buf.length,Math.floor(view*sr)),2);
 for(let x=0;x<peaks.length;x++){const m=peaks[x],t=x/W*view;g.fillStyle=t>=s0&&t<=e0?'#e0a458':'#3a4048';g.fillRect(x,H/2-m*H/2,1,Math.max(1,m*H))}
 g.fillStyle='#fff';g.fillRect(X(s0)-dpr,0,2*dpr,H);g.fillStyle='#7fb0c9';g.fillRect(X(e0)-dpr,0,2*dpr,H);c._view=view}
function padEditHTML(l,k,p,r){const ms=Math.round((p.start||0)*1000),dec=p.decay||0;
 return `<div class="dped"><canvas data-dpc="${k}:${r}" title="drag the white line to where the hit starts, the blue one to where it ends"></canvas>
 <div class="ctl"><span class="sub">start ${ms} ms${p.auto?' (moved to the hit)':''}</span><button class="tbtn" data-dpstart="${k}:${r}:hit" title="put the start on the hit again">to the hit</button><button class="tbtn" data-dpstart="${k}:${r}:0" title="play from the file's beginning">from 0</button>
  <button class="tbtn" data-dpend="${k}:${r}" title="let it ring to the end of the file">full length</button>
  <label>tune <input type="range" min="-12" max="12" step="1" value="${Math.round(p.tune||0)}" data-dptune="${k}:${r}"> <input type="range" min="-50" max="50" step="1" value="${tuneCt(p.tune)}" data-dptune="${k}:${r}" data-fine="1" title="fine: cents between semitones"><output>${tuneTxt(p.tune)}</output></label>
  <label title="shortens the tail with a natural fade">decay <input type="range" min="0" max="100" step="1" value="${decayVal(dec)}" data-dpdec="${k}:${r}"><output>${dec?dec.toFixed(2)+' s':'natural'}</output></label>
  <button class="tbtn" data-dpad="${k}:${r}">▶</button><button class="tbtn" data-dpfull="${k}:${r}" title="open it in the full editor (punch, drive, low cut…); save as new and the pad switches to your edit">↗ full editor</button></div></div>`}
function takesHTML(k,p,r){const T=p.takes||[];if(!T.length)return'';
 return `<div class="dtk"><span class="sub">takes</span>${[p.path,...T].map((x,w)=>`<span class="dtkb"><button class="tbtn" data-dtkplay="${k}:${r}:${w}" title="hear take ${w+1}">▶ ${w+1}${w?'':' main'}</button>${w?`<button class="tbtn" data-dtkmain="${k}:${r}:${w}" title="make take ${w+1} the main hit (the others stay as takes)">★</button>`:''}</span>`).join('')}
  <select data-dtkord="${k}:${r}" title="in turn: main, 2, 3, main… · shuffled: every take once in a random order, then a new order (never the same twice running), the same every play"><option value="cycle">in turn</option><option value="shuffle" ${p.order==='shuffle'?'selected':''}>shuffled</option></select>
  ${p.order==='shuffle'?`<button class="tbtn" data-dtkseed="${k}:${r}" title="a different shuffle">🎲</button>`:''}
  <button class="tbtn" data-dtkoff="${k}:${r}" title="back to one take">off</button>
  <span class="sub">⇧-click a step to pin it to a take (click again for the next one)</span>${(p.pins||[]).some(Boolean)?`<button class="tbtn" data-dtkunpin="${k}:${r}">unpin all</button>`:''}</div>`}
$('sk').addEventListener('click',async e=>{const t=e.target.closest('[data-dtkplay],[data-dtkmain],[data-dtkseed],[data-dtkunpin],[data-dtkoff]');if(!t)return;e.preventDefault();e.stopPropagation();
 const [k,r,w]=(t.dataset.dtkplay||t.dataset.dtkmain||t.dataset.dtkseed||t.dataset.dtkunpin||t.dataset.dtkoff).split(':').map(Number),l=SK.lanes[k],p=l.pads[r];
 if(t.dataset.dtkplay!=null){if(!p.buf)return;AC.resume();const one={...l,pads:[{...p,steps:[1],pins:[w+1],order:'cycle',mute:false,solo:false}],bars:1,swing:0,sched:[],_choke:null};drumBar(AC,AC.destination,one,0,AC.currentTime+0.01,barLen(),null);return}
 if(t.dataset.dtkseed!=null){p.seed=1+Math.floor(Math.random()*99999);drawSK();return}
 if(t.dataset.dtkunpin!=null){p.pins=null;drawSK();return}
 if(t.dataset.dtkoff!=null){p.takes=[];p.tk=[];p.pins=null;p.order=null;drawSK();return}
 // make take w the main hit: swap it with the main one (pins follow their recording), keep the pad's length
 const span=p.end?p.end-(p.start||0):null,nw=p.takes[w-1];p.takes[w-1]=p.path;p.path=nw;p.i=byPath.get(nw);p.buf=null;p.start=null;p.end=null;p.tk=null;
 if(p.label)p.label=null;if(p.pins)p.pins=p.pins.map(x=>x===1?w+1:x===w+1?1:x);
 await drumPadLoad(p);if(span&&p.buf)p.end=Math.min(p.buf.duration,p.start+span);drawSK();toast(`take ${w+1} is now the main hit`)},true);
$('sk').addEventListener('change',e=>{const t=e.target;if(t.dataset.dtkord==null)return;const [k,r]=t.dataset.dtkord.split(':').map(Number),p=SK.lanes[k].pads[r];
 p.order=t.value;if(p.order==='shuffle'&&!p.seed)p.seed=1+Math.floor(Math.random()*99999);drawSK()},true);
// drag the start / end lines
document.addEventListener('mousedown',e=>{const c=e.target.closest&&e.target.closest('[data-dpc]');if(!c)return;e.preventDefault();
 const [k,r]=c.dataset.dpc.split(':').map(Number),p=SK.lanes[k].pads[r],t0=()=>((e.offsetX)/c.clientWidth)*c._view;
 const at=ev=>Math.max(0,Math.min(p.buf.duration,(ev.clientX-c.getBoundingClientRect().left)/c.clientWidth*c._view));
 const which=Math.abs(t0()-(p.start||0))<=Math.abs(t0()-(p.end||p.buf.duration))?'start':'end';
 const move=ev=>{const t=at(ev);if(which==='start'){p.start=Math.min(t,(p.end||p.buf.duration)-0.01);p.auto=false}else p.end=Math.max(t,(p.start||0)+0.01);
  rafOnce('paddrag',()=>{if(c.isConnected)padWave(c,p)})};
 move(e);const up=()=>{removeEventListener('mousemove',move);removeEventListener('mouseup',up);drawSK()};addEventListener('mousemove',move);addEventListener('mouseup',up)});
$('sk').addEventListener('click',async e=>{const t=e.target.closest('[data-dedit],[data-dpstart],[data-dpend],[data-dpfull]');if(!t)return;e.stopPropagation();
 const [k,r,how]=(t.dataset.dedit||t.dataset.dpstart||t.dataset.dpend||t.dataset.dpfull).split(':'),p=SK.lanes[+k].pads[+r];
 if(t.dataset.dedit!=null){p.open=!p.open;drawSK();return}
 if(t.dataset.dpstart!=null){if(how==='hit'){p.start=padAttack(p.buf);p.auto=true}else{p.start=0;p.auto=false}drawSK();return}
 if(t.dataset.dpend!=null){p.end=null;drawSK();return}
 // the full editor: when you save as new, this pad switches to your edit
 select(p.i,'list');await openEditor(p.i);if(ED){ED.fromPad={lane:SK.lanes[+k],pad:p}};toast('edit it, then save as new: the pad switches to your edit')},true);
$('sk').addEventListener('input',e=>{const t=e.target;if(t.dataset.dpv==null)return;const [k,r]=t.dataset.dpv.split(':').map(Number),p=SK.lanes[k].pads[r];
 p.db=+t.value;t.parentNode.querySelector('output').textContent=dbTxt(p.db)},true);  // heard within a step (drumTick reads it as it schedules)
$('sk').addEventListener('dblclick',e=>{const t=e.target;if(!t.dataset||t.dataset.dpv==null)return;e.stopPropagation();const [k,r]=t.dataset.dpv.split(':').map(Number);SK.lanes[k].pads[r].db=0;drawSK()},true);
$('sk').addEventListener('input',e=>{const t=e.target;if(t.dataset.dptune==null&&t.dataset.dpdec==null)return;const [k,r]=(t.dataset.dptune||t.dataset.dpdec).split(':').map(Number),p=SK.lanes[k].pads[r],o=t.parentNode.querySelector('output');
 if(t.dataset.dptune!=null){p.tune=tuneSet(t,p.tune);o.textContent=tuneTxt(p.tune)}else{p.decay=+decayS(+t.value).toFixed(3);o.textContent=p.decay?p.decay.toFixed(2)+' s':'natural'}},true);
const _drawSKpad=drawSK;drawSK=function(){_drawSKpad();padWaves()};
const _edSavePad=edSave;edSave=async function(...a){const fp=ED&&ED.fromPad,n0=S.length;const r=await _edSavePad.apply(this,a);
 if(fp&&S.length>n0){const j=S.length-1,p=fp.pad;Object.assign(p,{i:j,path:S[j][F.path],buf:null,start:null,end:null,tune:0,decay:0});await drumLoad(fp.lane);drawSK();toast('the pad now plays your edit')}return r};
// ---------- tempo in the sketchpad: drums-only sketches change tempo live; sample lanes need re-stretching (a reload)
function skTempo(b){b=Math.max(40,Math.min(220,Math.round(b*10)/10));if(!b||b===PROJ.bpm)return;
 if(!SK.playing||SK.lanes.some(l=>l.type!=='drums')){if(SK.playing&&SK.lanes.some(l=>l.type!=='drums'))toast(`re-stretching the lanes to ${b} bpm…`);setProj({bpm:b});drawSK();return}
 const now=AC.currentTime,pos=(now-SK.start)/barLen();PROJ.bpm=b;try{localStorage.setItem('atlasProj',JSON.stringify(PROJ))}catch(e){}drawProj();
 SK.start=now-pos*barLen();SK.lanes.forEach(l=>{l.nextAbs=null;l.sched=[]});  // same place in the bar, new speed
 const inp=$('skbpm');if(inp&&document.activeElement!==inp)inp.value=Math.round(b)}
let TAPS=[];
$('sk').addEventListener('click',e=>{const t=e.target.closest('[data-skbpm],#sktap');if(!t)return;e.stopPropagation();
 if(t.id==='sktap'){const now=performance.now();TAPS=TAPS.filter(x=>now-x<2500);TAPS.push(now);
  if(TAPS.length>=3){const iv=TAPS.slice(1).map((x,k)=>x-TAPS[k]);skTempo(60000/(iv.reduce((a,c)=>a+c,0)/iv.length));const inp=$('skbpm');if(inp)inp.value=Math.round(PROJ.bpm)}
  t.textContent=TAPS.length<3?`tap ${TAPS.length}/3…`:'tap';clearTimeout(t._r);t._r=setTimeout(()=>{t.textContent='tap'},2600);return}
 skTempo((PROJ.bpm||120)+(+t.dataset.skbpm)*(e.shiftKey?5:1))},true);
$('sk').addEventListener('change',e=>{if(e.target.id==='skbpm')skTempo(+e.target.value)},true);
$('sk').addEventListener('keydown',e=>{if(e.target.id==='skbpm'&&e.key==='Enter')e.target.blur()},true);
// ---------- sketch state: one definition, used by save, bounce provenance, undo/redo, "unsaved" and the draft
function skLanesState(){return SK.lanes.map(l=>l.type==='drums'?{type:'drums',secs:l.secs||null,bars:l.bars,swing:l.swing,db:l.db||0,mute:!!l.mute,solo:!!l.solo,
  human:l.human||0,pads:l.pads.map(p=>({path:p.path,label:p.label||null,db:p.db||0,mute:!!p.mute,solo:!!p.solo,steps:p.steps.slice(),flams:(p.flams||[]).slice(),choke:p.choke||0,start:p.start,end:p.end||null,tune:p.tune||0,decay:p.decay||0,auto:!!p.auto,takes:(p.takes||[]).slice(),pins:(p.pins||[]).slice(),order:p.order||'cycle',seed:p.seed||1}))}
 :({path:l.path,secs:l.secs||null,db:l.db||0,vol:+(0.8*Math.pow(10,(l.db||0)/20)).toFixed(3),mute:!!l.mute,solo:!!l.solo,every:l.every,offset:l.offset,trim:l.trim||null,fin:l.fin||0,fout:l.fout||0,nudge:l.nudge||0,src:l.src||null,nat:!!l.nat,hold:!!l.hold}))}
const skSnap=()=>JSON.stringify({key:PROJ.key||null,bpm:PROJ.bpm||null,name:SK.name||'',arr:SK.arr||'',sec:SK.sec||4,lanes:skLanesState()});
const EMPTY_SNAP=()=>JSON.stringify({key:PROJ.key||null,bpm:PROJ.bpm||null,name:'',arr:'',sec:4,lanes:[]});
SK.saved=null;
const skDirty=()=>SK.lanes.length>0&&skSnap()!==SK.saved;
// put a remembered state back, reusing audio already loaded (only what changed is fetched again)
async function skRestore(st){const was=SK.playing||(reloadLanes===SK.lanes&&reloadPlay);if(was)skStop();
 const keyChanged=(st.key||null)!==(PROJ.key||null)||(st.bpm||null)!==(PROJ.bpm||null);
 if(keyChanged){Object.assign(PROJ,{key:st.key,bpm:st.bpm});try{localStorage.setItem('atlasProj',JSON.stringify(PROJ))}catch(e){}drawProj()}
 const old=new Map();SK.lanes.forEach(l=>{if(l.type==='drums')l.pads.forEach(p=>{if(p.buf)old.set('d|'+p.path,p)});else if(l.buf&&l.state==='ok')old.set(`${l.path}|${l.nat?1:0}|${l.src||''}`,l)});
 SK.name=st.name||'';SK.arr=st.arr||'';SK.sec=st.sec||4;
 SK.lanes=st.lanes.map(l=>{if(l.type==='drums'){return {...l,state:'loading',buf:null,pads:l.pads.map(p=>{const o=old.get('d|'+p.path);return {...p,steps:p.steps.slice(),i:byPath.get(p.path),buf:o?o.buf:null,norm:o?o.norm:null}}).filter(p=>p.i!=null)}}
  const o=keyChanged?null:old.get(`${l.path}|${l.nat?1:0}|${l.src||''}`);return {...l,i:byPath.get(l.path),buf:o?o.buf:null,norm:o?o.norm:null,pulse:o?o.pulse:null,ons:o?o.ons:null,state:o?'ok':'loading'}})
  .filter(l=>l.type==='drums'?l.pads.length:l.i!=null);
 drawSK();drawProj();await Promise.all(SK.lanes.filter(l=>l.type==='drums'||l.state!=='ok').map(skLoad));drawSK();if(was&&SK.lanes.length)skPlay()}
// undo / redo: a change is recorded once the sketch has been still for a moment, so a fader drag is one step
const UNDO={past:[],future:[],cur:null,seen:null,still:0,hold:false};
// the draft: a refresh or crash keeps your sketch (written whenever the sketch settles, undo and redo included)
const skDraft=()=>{try{localStorage.setItem('atlasSketchDraft',JSON.stringify({snap:UNDO.cur,saved:SK.saved}))}catch(e){}};
function undoTick(){if(document.hidden||UNDO.hold)return;const s=skSnap();
 if(UNDO.cur===null){UNDO.cur=s;UNDO.seen=s;return}
 if(s!==UNDO.seen){UNDO.seen=s;UNDO.still=0}else if(s!==UNDO.cur&&++UNDO.still>=1){UNDO.past.push(UNDO.cur);if(UNDO.past.length>100)UNDO.past.shift();UNDO.future=[];UNDO.cur=s;skDraft()}
 skMarkSave(s)}
async function skUndo(dir){const from=dir<0?UNDO.past:UNDO.future,to=dir<0?UNDO.future:UNDO.past;undoTick();
 if(UNDO.seen!==UNDO.cur){to.push(UNDO.cur);UNDO.cur=UNDO.seen}  // an unrecorded change in flight counts as a step
 if(!from.length){toast(dir<0?'nothing to undo':'nothing to redo');return}
 to.push(UNDO.cur);const s=from.pop();UNDO.cur=UNDO.seen=s;UNDO.hold=true;try{await skRestore(JSON.parse(s))}finally{UNDO.cur=UNDO.seen=skSnap();UNDO.hold=false}
 skDraft();SK.open=true;drawSK();toast(dir<0?`undone · ${UNDO.past.length} more to undo`:`redone`)}
function skMarkSave(s=skSnap()){const b=$('sksave');if(!b)return;const d=SK.lanes.length>0&&s!==SK.saved;b.classList.toggle('dirty',d);b.textContent=d?'save •':'save';b.title=d?'unsaved changes: save to keep this version (⌘S)':'saved (⌘S)';
 const u=$('skundo'),r=$('skredo');if(u)u.disabled=!UNDO.past.length&&UNDO.seen===UNDO.cur;if(r)r.disabled=!UNDO.future.length}
setInterval(undoTick,300);
$('sk').addEventListener('click',e=>{const t=e.target.closest('#skundo,#skredo');if(!t)return;e.stopPropagation();skUndo(t.id==='skundo'?-1:1)},true);
document.addEventListener('keydown',e=>{if(!(e.metaKey||e.ctrlKey))return;const k=e.key.toLowerCase();
 if(k==='s'&&SK.lanes.length){e.preventDefault();if(e.target.id==='skname')SK.name=e.target.value;SK.open=true;drawSK();$('sksave')&&$('sksave').click();return}  // ⌘S saves, even from the name field
 if(['INPUT','SELECT','TEXTAREA'].includes(e.target.tagName))return;  // ⌘Z in a text field undoes the typing
 if(k==='z'&&SK.open&&(SK.lanes.length||UNDO.past.length||UNDO.future.length)){e.preventDefault();skUndo(e.shiftKey?1:-1);return}
 if(k==='z'&&!e.shiftKey){const a=[...ACTS].reverse().find(x=>!x.done);if(a){e.preventDefault();actUndo(a)};return}
 if(k==='y'&&UNDO.future.length){e.preventDefault();skUndo(1);return}
 });
// your sketch from last time (a refresh, a crash): it comes back, not playing, marked unsaved if it was
setTimeout(async()=>{let d=null;try{d=JSON.parse(localStorage.getItem('atlasSketchDraft')||'null')}catch(e){}
 if(!d||!d.snap||SK.lanes.length)return;const st=JSON.parse(d.snap);if(!st.lanes||!st.lanes.length)return;
 UNDO.hold=true;try{await skRestore(st);SK.saved=d.saved||null}finally{UNDO.cur=UNDO.seen=skSnap();UNDO.hold=false}
 drawSK();toast(`your sketch from last time is back (${SK.lanes.length} lane${SK.lanes.length>1?'s':''}) · 🎛 sketchpad`)},1500);
function skPlay(){if(SK.playing||!SK.lanes.length)return;AC.resume();
 if(reloadLanes===SK.lanes){reloadPlay=true;return}
 stopAll();padsStopLoop();  // a sketch takes over from whatever was playing (clips over a running sketch still work)
SK.master=AC.createGain();SK.master.gain.value=0.9;SK.master.connect(AC.destination);
 SK.lanes.forEach(l=>{l.g=AC.createGain();l.g.connect(SK.master);if(l.type==='drums'){l.nextAbs=null;l.live=new Map();l.sched=[]}});skGains();SK.start=linkNextBar();SK.nextBar=0;SK.playing=true;SK.voices=[];skTick();cancelAnimationFrame(SK.raf);SK.raf=requestAnimationFrame(skAnim);drawSK()}
function skTick(){if(!SK.playing)return;const L=barLen(),ahead=1.2+Math.max(0,...SK.lanes.map(l=>l.buf&&l.every&&l.type!=='drums'?Math.min(8,skAttack(l)):0));
 SK.lanes.forEach(l=>{if(!l.g&&SK.master){l.g=AC.createGain();l.g.connect(SK.master);skGains()}});  // a lane added while playing joins in
 while(SK.start+SK.nextBar*L<AC.currentTime+ahead){const t=SK.start+SK.nextBar*L;SK.lanes.forEach(l=>{if(l.g&&l.type!=='drums')skBar(AC,l.g,l,SK.nextBar,t,L,SK.voices)});SK.nextBar++}
 SK.lanes.forEach(l=>{if(l.g&&l.type==='drums')drumTick(l)});  // drums: step by step, 250 ms ahead, so edits are heard at once
 SK.timer=setTimeout(skTick,25)}
function skStop(){reloadPlay=false;SK.playing=false;clearTimeout(SK.timer);const now=AC.currentTime;if(SK.master){SK.master.gain.setTargetAtTime(0,now,0.015);const m=SK.master;setTimeout(()=>{try{m.disconnect()}catch(e){}},150)}
 SK.voices.forEach(s=>{try{s.stop(now+0.08)}catch(e){}});SK.voices=[];SK.lanes.forEach(l=>l.on=[]);drawSK()}
function skAnim(){PERF.anim++;skHeads();drumHeads();if(!SK.playing){SK.raf=0;return}const el=$('skpos');if(el){const L=barLen(),t=AC.currentTime-SK.start;const b=Math.floor(t/L);el.textContent=t<0?'waiting for the bar…':`${SK.arr?`section ${secAt(b)} · `:''}bar ${(SK.arr?b%songBars():b)+1} · beat ${Math.floor(t%L/(L/4))+1}`}SK.raf=requestAnimationFrame(skAnim)}
function skWave(c,buf,trim){if(!c||!buf)return;PERF.skWave++;
 const dpr=devicePixelRatio||1,W=Math.floor(c.clientWidth*dpr),H=Math.floor(30*dpr);
 if(!W||!H)return;
 const g=c.getContext('2d');
 if(c.width!==W||c.height!==H){c.width=W;c.height=H}else g.clearRect(0,0,W,H);
 const [ta,tb]=trim||[0,1],xa=ta*W,xb=tb*W;
 const peaks=wavePeaks(buf,W,0,buf.length,4);
 for(let x=0;x<peaks.length;x++){const m=peaks[x];g.fillStyle=x>=xa&&x<=xb?'#8cc0da':'#3a4048';g.fillRect(x,H/2-m*H/2,1,Math.max(1,m*H))}
 const ln=SK.lanes[+c.dataset.skw];
 // the project's beats as this lane plays them: the attack (or a loop's start) sits on a beat, shifted by any nudge
 if(ln){const L=barLen(),bt=L/4,[r0]=skRegion(ln),pad=ln.every!==0&&!skPulse(ln),o=r0+(ln.every===0||pad?0:skAttack(ln))-(ln.nudge||0),X=p=>p/buf.duration*W;
  for(let k=Math.ceil(-o/bt);o+k*bt<=buf.duration;k++){const x=X(o+k*bt);if(x<0)continue;const bar=((k%4)+4)%4===0;g.fillStyle=bar?'rgba(224,164,88,.7)':'rgba(224,164,88,.22)';g.fillRect(x,0,(bar?1.5:1)*dpr,H)}
  const strong=new Set(skStrong(ln,0,buf.duration));g.fillStyle='rgba(255,255,255,.6)';skOnsets(ln).forEach(p=>{const h=strong.has(p)?9:4;g.fillRect(X(p)-0.5*dpr,H-h*dpr,(strong.has(p)?1.5:1)*dpr,h*dpr)});
  if(!pad){const xo=X(o<0?o+Math.ceil(-o/bt)*bt:o);g.fillStyle='#e0a458';g.beginPath();g.moveTo(xo-4*dpr,0);g.lineTo(xo+4*dpr,0);g.lineTo(xo,6*dpr);g.fill()}}  // ▼ = the point on the beat
 if(trim){g.fillStyle='rgba(224,164,88,.12)';g.fillRect(xa,0,xb-xa,H);g.fillStyle='#e0a458';[xa,xb].forEach(x=>{g.fillRect(x-dpr,0,2*dpr,H);g.fillRect(x-3*dpr,H/2-6*dpr,6*dpr,12*dpr)})}
 const l=SK.lanes[+c.dataset.skw];if(l&&(l.fin||l.fout)){const px=ms=>ms/1000/buf.duration*W;g.strokeStyle='#ffffff';g.lineWidth=1.2*dpr;g.beginPath();
  if(l.fin){g.moveTo(xa,H-2*dpr);g.lineTo(Math.min(xb,xa+px(l.fin)),2*dpr)}if(l.fout){g.moveTo(Math.max(xa,xb-px(l.fout)),2*dpr);g.lineTo(xb,H-2*dpr)}g.stroke()}
 const copy=c._base||(c._base=document.createElement('canvas')),base=copy.getContext('2d');
 if(copy.width!==W||copy.height!==H){copy.width=W;copy.height=H}else base.clearRect(0,0,W,H);
 base.drawImage(c,0,0)}
// playhead: a white line on each lane's waveform at the point that's sounding, like the editor's
// attacks inside a clip (spectral-flux-ish on a coarse energy envelope), cached per buffer
function skOnsets(l){if(l.ons&&l.ons.buf===l.buf)return l.ons.v;const b=l.buf,sr=b.sampleRate,hop=256,n=Math.floor(b.length/hop),e=new Float32Array(n);
 const chs=[...Array(b.numberOfChannels).keys()].map(c=>b.getChannelData(c));
 for(let i=0;i<n;i++){let s=0;for(const d of chs)for(let k=i*hop;k<(i+1)*hop;k++)s+=d[k]*d[k];e[i]=10*Math.log10(1e-12+s/(hop*chs.length))}
 // rise in level (dB) over ~20 ms against the level just before; ignore anything far below the clip's peak,
 // where small noise wobbles look like big jumps on a log scale
 let pk=-200;for(let i=0;i<n;i++)pk=Math.max(pk,e[i]);const floor=pk-30,w=Math.max(1,Math.round(0.02*sr/hop)),gap=Math.round(0.09*sr/hop);
 const f=new Float32Array(n);for(let i=w;i<n;i++){let pre=-200;for(let k=i-w;k<i;k++)pre=Math.max(pre,e[k]);f[i]=e[i]>floor?Math.max(0,e[i]-pre):0}
 const v=[],lv=[];let last=-1e9;const lvAt=i=>{let m=-200;for(let k=i;k<Math.min(n,i+Math.round(0.08*sr/hop));k++)m=Math.max(m,e[k]);return m};
 for(let i=w;i<n-1;i++)if(f[i]>=4&&f[i]>=f[i-1]&&f[i]>=f[i+1]){if(i-last>gap){v.push(i*hop/sr);lv.push(lvAt(i));last=i}
  else if(f[i]>f[Math.round(v[v.length-1]*sr/hop)]){v[v.length-1]=i*hop/sr;lv[lv.length-1]=lvAt(i);last=i}}
 // a long clip cut from inside a song starts with a short fade-in, which reads as an "attack" at 0: drop it
 if(b.duration>4&&v.length&&v[0]<0.06){v.shift();lv.shift()}
 l.ons={buf:b,v,lv};return v}
// the attacks that matter: within 10 dB of the loudest attack in the range
function skStrong(l,a,b){skOnsets(l);const {v,lv}=l.ons;let mx=-200;v.forEach((p,k)=>{if(p>=a&&p<=b)mx=Math.max(mx,lv[k])});return v.filter((p,k)=>p>=a&&p<=b&&lv[k]>=mx-10)}
// re-align: try putting each attack near the start of the selection on the beat (and small shifts around it),
// keep the placement where the most of the clip's attacks fall on the project's 8th-note grid
function skAlign(l){if(l.every!==0&&!skPulse(l)){l.nudge=0;return 'no steady pulse in this selection: it plays from its start, like a pad'}
 const [r0,R]=skRegion(l),e8=barLen()/8,o0=r0+(l.every===0?0:skAttack(l));
 const ons=skOnsets(l).filter(p=>p>=r0&&p<=r0+R);if(ons.length<4){l.nudge=0;return 'too few attacks to find a pulse: first attack put on the beat'}
 const hit=c=>ons.reduce((s,p)=>{const ph=(((p-c)/e8)%1+1)%1,d=Math.min(ph,1-ph)*e8;return s+Math.exp(-((d/0.025)**2))},0);
 const cands=ons.filter(p=>p<=r0+Math.min(R,barLen()*2));let best=o0,bs=hit(o0);
 for(const c of cands)for(let dl=-0.04;dl<=0.0401;dl+=0.01){const s=hit(c+dl);if(s>bs+1e-9){bs=s;best=c+dl}}
 // what random placement would score, to tell a real pulse from noise
 let rnd=0;for(let k=0;k<16;k++)rnd+=hit(o0+k*e8/16);rnd/=16;
 const on=ons.filter(p=>{const ph=(((p-best)/e8)%1+1)%1;return Math.min(ph,1-ph)*e8<0.035}).length;
 if(bs<rnd*1.5){l.nudge=0;return `no clear pulse in this selection (${on} of ${ons.length} attacks near the grid, about what chance gives): first attack put on the beat`}
 // any whole number of 8ths fits the grid equally well: apply only the smallest shift, so the clip stays where it was
 let dlt=best-o0;dlt-=Math.round(dlt/e8)*e8;
 l.nudge=-dlt;return `aligned: ${on} of ${ons.length} attacks on the grid${Math.abs(l.nudge)>0.001?` (moved ${Math.round(l.nudge*1000)} ms)`:''}`}
// does this lane have a steady pulse? Measured on the server with Essentia's beat tracker (confidence >= 2.5 and
// steady beats). No pulse = a pad or texture: it plays from the start of its selection, nothing to line up.
function skPulse(l){return l.pulse&&l.pulse.ok?l.pulse:null}
function skHeads(){const now=AC.currentTime,dpr=devicePixelRatio||1;SK.lanes.forEach((l,k)=>{const c=document.querySelector(`[data-skw="${k}"]`);if(!c||!c._base||!l.buf)return;
 const g=c.getContext('2d');g.clearRect(0,0,c.width,c.height);g.drawImage(c._base,0,0);
 const v=(l.on||[]).filter(v=>now>=v.t0&&now<v.t0+v.dur).pop();if(!v||!SK.playing)return;
 const x=(v.off+(now-v.t0))/l.buf.duration*c.width;g.fillStyle='#fff';g.fillRect(x-dpr,0,2*dpr,c.height);g.fillStyle='rgba(255,255,255,.15)';g.fillRect(x-6*dpr,0,5*dpr,c.height)})}
function drawSK(){const el=$('sk');if(typeof drawNP==='function')drawNP();
 if(!SK.open){el.classList.toggle('skmini',SK.playing);el.hidden=!SK.playing;  // hidden but playing: a small bar to stop it or bring it back
  if(SK.playing)el.innerHTML=`<div class="skminibar">🎛 <b>sketch playing</b><span class="sub">samples you play are heard over it</span><span id="skpos" class="sub"></span><span style="flex:1"></span><button id="skplay" class="pill">■ stop</button><button id="skshow">▴ show</button></div>`;
  return}
 el.classList.remove('skmini');el.hidden=false;
 el.innerHTML=`<h3><button id="skhide" title="hide the sketchpad (it keeps playing; the 🎛 sketchpad button brings it back)">▾ hide</button> 🎛 Sketchpad${hq('sketch')} <span class="skbpm" title="the sketch's tempo (the project tempo): − / + (shift: ±5), type it, or tap the beat"><button class="tbtn" data-skbpm="-1">−</button><input id="skbpm" type="number" min="40" max="220" step="1" value="${Math.round(PROJ.bpm||120)}"><button class="tbtn" data-skbpm="1">+</button> bpm <button class="tbtn" id="sktap">tap</button></span> <span class="sub">${esc(PROJ.key||'no key')} — every lane conformed to the project${PROJ.link&&LINK.peers?' · starts on Live\'s next bar':''}</span>
 <button id="skplay" class="${SK.playing?'pill':''}">${SK.playing?'■ stop':'▶ play'}</button><span id="skpos" class="sub"></span><span style="flex:1"></span>
 <span class="skarr" title="arrangement: sections in order (e.g. AABA), each the length chosen; tick the letters on each lane for the sections it plays in. Empty = loop everything"><input id="skarr" placeholder="arrange: AABA" maxlength="16" value="${esc(SK.arr||'')}" style="width:96px"> × <select id="sksec">${[1,2,4,8].map(n=>`<option value="${n}" ${SK.sec===n?'selected':''}>${n} bar${n>1?'s':''}</option>`).join('')}</select></span>
 <button class="tbtn" id="skundo" title="undo (⌘Z)">↶</button><button class="tbtn" id="skredo" title="redo (⌘⇧Z)">↷</button>
 <input id="skname" placeholder="sketch name" style="width:130px" value="${esc(SK.name||'')}"><button id="sksave" class="${skDirty()?'dirty':''}" title="${skDirty()?'unsaved changes: save to keep this version (⌘S)':'saved (⌘S)'}">${skDirty()?'save •':'save'}</button><select id="skbars" title="bounce / stems / Live set length">${songBars()?`<option value="${songBars()}" selected>song · ${songBars()} bars</option>`:''}<option value="4">4 bars</option><option value="8" ${songBars()?'':'selected'}>8 bars</option><option value="16">16 bars</option></select><button id="skbounce" title="render the mix as a new sample (favourited, with provenance)">⤓ bounce</button>
 <button id="skstems" title="each lane as its own WAV, all the same length from bar 1, in the sketch's key and tempo: drop them into Live and they line up">⇩ stems</button><button id="skals" title="a Live set: one audio track per lane, a clip wherever it plays, at the sketch's tempo (muted lanes come in as muted tracks). Opens in Live.">⇩ Live set</button><button id="skexp" title="export conformed copies + a Drum Rack to Ableton">⇩ Ableton</button><button id="skclear">clear</button></h3>
 ${SK.lanes.map((l,k)=>{if(l.type==='drums')return drumLaneHTML(l,k);const s=S[l.i]||[];const loop=s[F.kind]==='loop';const pu=l.state==='ok'&&!loop?skPulse(l):null;
  const tbars=l.trim&&l.buf&&barLen()?(l.trim[1]-l.trim[0])*l.buf.duration/barLen():0,tb=Math.round(tbars);
  const tags=[l.trim?`✂ ${tb>=1&&Math.abs(tbars-tb)<0.004?`${tb} bar${tb>1?'s':''}`:Math.round((l.trim[1]-l.trim[0])*100)+'%'}`:'',l.nat?'orig key':'',loop?'loop':`every ${l.every} · +${l.offset}`,l.hold?'∞ held':'',
   loop||l.state!=='ok'?'':l.src?`tempo-matched to ${PROJ.bpm}`:pu?`pulse ≈ ${pu.bpm} bpm`:'no pulse'].filter(Boolean).join(' · ');
  const fit=!loop&&l.state==='ok'&&pu&&!l.src;
  return`<div class="lane${l.mute?' muted':''}" data-ln="${k}">
  <label class="onoff" title="turn this lane on or off"><input type="checkbox" data-skon="${k}" ${l.mute?'':'checked'}><span></span></label>
  <div class="lname" title="${esc(s[F.artist]||'')} — ${esc(s[F.title]||'')} · ${esc(s[F.sub]||'')} ${s[F.cam]||''}"><div class="name">${secChips(l,k)}<span class="badge" style="background:${col(s[F.cat])}">${AB[s[F.cat]]}</span>${esc(s[F.artist]||'')}</div><div class="meta">${esc(s[F.title]||'')} · ${tags}</div></div>
  <div class="lwave"><div class="lbtns">${fit?`<button class="tbtn realign fitb" data-skfit="${k}" title="the clip has a steady pulse of about ${pu.bpm} bpm: stretch it onto ${PROJ.bpm} bpm so every attack stays on the grid">⟷ match tempo</button>`:''}${l.src?`<button class="tbtn realign fitb" data-skunfit="${k}" title="back to the clip's own tempo">⟷ undo match</button>`:''}${l.trim||l.nudge?`<button class="tbtn realign" data-skalign="${k}" title="put the first strong attack of the selection on the beat (clears any nudge)">↺ re-align</button>`:''}</div>${l.state==='ok'?`<canvas data-skw="${k}"></canvas>`:`<span class="sub">${l.state==='loading'?'conforming…':'failed to load'}</span>`}</div>
  <div class="fader" title="volume relative to the other lanes (all start equally loud at 0 dB) · double-click for 0 dB"><input type="range" min="-24" max="6" step="0.5" value="${l.db||0}" data-skv="${k}"><output>${dbTxt(l.db||0)}</output></div>
  <button class="tbtn${l.solo?' on':''}" data-sks="${k}" title="solo">S</button><button class="tbtn${l.more?' on':''}" data-skmore="${k}" title="timing, key, fades, open, remove">⋯</button>
  ${l.more?`<div class="lmore">${loop?'<span class="sub">loop: locked to the bar</span>':`<label class="sub">repeat <select data-ske="${k}">${Array.from({length:16},(_,j)=>j+1).map(n=>`<option value="${n}" ${l.every===n?'selected':''}>every ${n} bar${n>1?'s':''}</option>`).join('')}</select></label>
   <label class="sub">start <select data-sko="${k}">${Array.from({length:32},(_,b)=>b/2).map(b=>`<option value="${b}" ${l.offset===b?'selected':''}>+${b} beat${b===1?'':'s'}</option>`).join('')}</select></label>`}
   ${!loop?`<button class="tbtn${l.hold?' on':''}" data-skhold="${k}" title="hold: sustain the clip for the whole repeat length, so a short pad becomes a bed: round its seamless loop where the library found one, else round a crossfaded loop of the part you use">∞ hold</button>`:''}
   ${s[F.cat]!=='Percussion'&&s[F.cam]?`<button class="tbtn${l.nat?' on':''}" data-sknat="${k}" title="keep this lane's own key instead of moving it to the project key">orig key (${s[F.cam]})</button>`:''}
   <span class="sub" title="slide this lane in time (or ⌥-drag its waveform)">nudge <button class="tbtn" data-sknudge="${k}" data-d="-1">◀</button><output>${Math.round((l.nudge||0)*1000)} ms</output><button class="tbtn" data-sknudge="${k}" data-d="1">▶</button></span>
   <label class="sub" title="fade in at every repeat">fade in <input type="range" min="0" max="2000" step="10" value="${l.fin||0}" data-skfi="${k}" style="width:80px"> <output>${l.fin||0} ms</output></label>
   <label class="sub" title="fade out at the end of every repeat">fade out <input type="range" min="0" max="2000" step="10" value="${l.fout||0}" data-skfo="${k}" style="width:80px"> <output>${l.fout||0} ms</output></label>
   ${l.trim?'<span class="sub">trimmed: double-click the waveform for the whole clip</span>':'<span class="sub">drag on the waveform to use part of the clip</span>'}
   <span style="flex:1"></span><button data-go="${l.i}" title="open in the sample panel">open →</button><button data-skx="${k}" title="remove from the sketch">remove ✕</button></div>`:''}</div>`}).join('')||'<div class="sub">Empty — press ＋ on any sample (list, detail panel, “goes well with”) to add it.</div>'}
 <div class="hint">Amber lines = the project's bars and beats as each lane plays; white ticks = the clip's own attacks. Drag a waveform to use part of it · ⌥-drag to slide it in time (⌥⇧ for fine) · ↺ re-align puts the first attack back on the beat.</div>`;
 skWaves()}
function skWaves(){const el=$('sk');SK.lanes.forEach((l,k)=>{
 const c=reuseWaveCanvas(el.querySelector(`[data-skw="${k}"]`),l,'data-skw');
 skWave(c,l.buf,l.trim)
})}
window.addEventListener('resize',()=>{
 if(SK.open)rafOnce('skresize',()=>{if(SK.open){skWaves();padWaves()}})
});
// trim a lane: drag on its waveform to pick a part, grab an edge to move just that edge, double-click for the whole clip
(function(){let drag=null;const sk=$('sk'),frac=(c,e)=>Math.max(0,Math.min(1,(e.clientX-c.getBoundingClientRect().left)/c.clientWidth));
 sk.addEventListener('mousedown',e=>{const c=e.target.closest('[data-skw]');if(!c)return;e.preventDefault();const l=SK.lanes[+c.dataset.skw];if(!l||!l.buf)return;
  if(e.altKey){drag={c,l,nudgeFrom:e.clientX,n0:l.nudge||0};return}  // ⌥-drag slides the lane in time (+shift: 10x finer)
  const f=frac(c,e),[a,b]=l.trim||[0,1],px=7/c.clientWidth;
  const nearA=Math.abs(f-a)<=px,nearB=Math.abs(f-b)<=px;
  if(nearA||nearB)drag={c,l,anchor:nearA&&(!nearB||Math.abs(f-a)<Math.abs(f-b))?b:a};  // move one edge, keep the other
  else{drag={c,l,anchor:f};l.trim=[f,f]}});
 window.addEventListener('mousemove',e=>{
  if(drag){const {c,l,nudgeFrom,n0,anchor}=drag,duration=l.buf.duration;
   if(nudgeFrom!=null)l.nudge=Math.max(-2,Math.min(2,n0+(e.clientX-nudgeFrom)/c.clientWidth*duration*(e.shiftKey?0.1:1)));
   else{let f=frac(c,e);
    // the length sticks at whole bars (1, 2, 3…) of the project when the edge comes within 8 px of one; ⌥ moves freely
    const bar=barLen();if(bar&&!e.altKey){const len=Math.abs(f-anchor)*duration,n=Math.round(len/bar),tol=Math.min(0.2*bar,8/c.clientWidth*duration);
     if(n>=1&&Math.abs(len-n*bar)<=tol){const ff=anchor+Math.sign(f-anchor)*n*bar/duration;if(ff>=-1e-6&&ff<=1+1e-6)f=Math.max(0,Math.min(1,ff))}}
    l.trim=[Math.min(anchor,f),Math.max(anchor,f)]}
   rafOnce('skdrag',()=>{if(c.isConnected)skWave(c,l.buf,l.trim)});return}
  const c=e.target.closest&&e.target.closest('[data-skw]');if(c){const l=SK.lanes[+c.dataset.skw];const f=frac(c,e),[a,b]=(l&&l.trim)||[0,1],px=7/c.clientWidth;c.style.cursor=l&&l.trim&&(Math.abs(f-a)<=px||Math.abs(f-b)<=px)?'ew-resize':'crosshair'}});
 window.addEventListener('mouseup',()=>{if(!drag)return;if(drag.nudgeFrom!=null){drag=null;drawSK();return}const l=drag.l;if(l.trim&&l.trim[1]-l.trim[0]<0.01)l.trim=null;if(l.trim&&l.trim[0]<0.002&&l.trim[1]>0.998)l.trim=null;drag=null;drawSK()});
 sk.addEventListener('dblclick',e=>{const c=e.target.closest('[data-skw]');if(!c)return;SK.lanes[+c.dataset.skw].trim=null;drawSK()})})();
$('sk').addEventListener('click',async e=>{const t=e.target;
 if(t.id==='skplay'){SK.playing?skStop():skPlay();return}if(t.id==='skhide'){SK.open=false;drawSK();drawProj();return}
 if(t.id==='skshow'){SK.open=true;drawSK();drawProj();return}
 if(t.id==='skclear'){SKREP++;skStop();SK.lanes=[];SK.name='';drawSK();drawProj();toast('cleared · ⌘Z brings it back');return}
 if(t.dataset.sks!=null){const l=SK.lanes[+t.dataset.sks];l.solo=!l.solo;skGains();drawSK();return}
 if(t.dataset.skfit!=null){const l=SK.lanes[+t.dataset.skfit],pu=skPulse(l);if(!pu)return;l.src=pu.bpm;l.nudge=0;toast('stretching…');drawSK();await skLoad(l);const r=skAlign(l);drawSK();toast(`tempo-matched (${pu.bpm} → ${PROJ.bpm} bpm) · ${r}`);return}
 if(t.dataset.skunfit!=null){const l=SK.lanes[+t.dataset.skunfit];l.src=null;l.nudge=0;drawSK();await skLoad(l);drawSK();return}
 if(t.dataset.skalign!=null){const l=SK.lanes[+t.dataset.skalign];if(!l.buf)return;const r=skAlign(l);drawSK();toast(r);return}
 if(t.dataset.sknudge!=null){const l=SK.lanes[+t.dataset.sknudge],step=e.shiftKey?barLen()/16:0.01;l.nudge=Math.max(-2,Math.min(2,(l.nudge||0)+(+t.dataset.d)*step));drawSK();return}
 if(t.dataset.skmore!=null){const l=SK.lanes[+t.dataset.skmore];l.more=!l.more;drawSK();return}
 if(t.dataset.skhold!=null){const l=SK.lanes[+t.dataset.skhold];l.hold=!l.hold;if(l.hold&&l.every<2)l.every=4;drawSK();if(SK.playing){skStop();skPlay()}return}
 if(t.dataset.sknat!=null){const l=SK.lanes[+t.dataset.sknat];l.nat=!l.nat;drawSK();await skLoad(l);drawSK();return}
 if(t.dataset.skx!=null){SK.lanes.splice(+t.dataset.skx,1);if(!SK.lanes.length)skStop();drawSK();drawProj();return}
 if(t.dataset.go!=null){select(+t.dataset.go,'list');return}
 if(t.id==='sksave'){const name=($('skname').value||'').trim()||`Sketch ${new Date().toLocaleString()}`;SK.name=name;
  await api('api/sketch/save',{name,state:{key:PROJ.key,bpm:PROJ.bpm,arr:SK.arr||'',sec:SK.sec||4,lanes:skLanesState()}}).then(()=>{SK.saved=skSnap();skDraft();skMarkSave();toast(`“${name}” saved · find it in the Kits tab`)}).catch(err=>toast('error: '+err.message));return}
 if(t.id==='skexp'){const name=($('skname').value||'').trim()||'Sketch '+new Date().toISOString().slice(0,10);toast('exporting conformed copies + Drum Rack…');
  api('api/export',{scope:'paths',paths:SK.lanes.flatMap(l=>l.type==='drums'?l.pads.map(p=>p.path):[l.path]),name,
   pad_edits:Object.fromEntries(SK.lanes.filter(l=>l.type==='drums').flatMap(l=>l.pads.map(p=>[p.path,{start:p.start||0,end:p.end||null,tune:p.tune||0,decay:p.decay||0}]))),key:PROJ.key,bpm:PROJ.bpm,rack:true,reveal:true}).then(r=>toast(`exported ${r.count} files + rack → ${name}${r.note?` (${r.note})`:''}`)).catch(err=>toast('error: '+err.message));return}
 if(t.id==='skbounce'){skBounce(+$('skbars').value);return}
 if(t.id==='skstems'){skStems(+$('skbars').value);return}if(t.id==='skals'){skStems(+$('skbars').value,true);return}});
// aligned stems: render every audible lane alone over the same N bars, so each file starts on bar 1 and they all line up
async function skStems(bars,als){if(!SK.lanes.length||SK.lanes.some(l=>!l.buf)){toast('wait for every lane to load');return}
 const L=barLen(),sr=44100,solo=SK.lanes.some(laneSolo),name=($('skname').value||'').trim()||SK.name||'Sketch '+new Date().toISOString().slice(0,10);
 const off=l=>l.mute||(solo&&!laneSolo(l));
 // stems: only what you hear; a Live set: every lane, the silent ones as muted tracks you can bring back
 const lanes=als?SK.lanes:SK.lanes.filter(l=>!off(l));if(!lanes.length){toast('every lane is muted');return}toast(`rendering ${lanes.length} ${als?'tracks':'stems'}…`);
 try{const stems=[];
  for(const l of lanes){const ctx=new OfflineAudioContext(2,Math.ceil(bars*L*sr),sr),g=ctx.createGain();g.gain.value=laneGain(l);g.connect(ctx.destination);
   for(let b=0;b<bars;b++)skBar(ctx,g,l,b,b*L,L,null);const s=l.type==='drums'?null:S[l.i];
   stems.push({label:s?`${AB[s[F.cat]]} ${s[F.artist]} - ${s[F.title]}`:`DRUMS ${l.pads.length} pads`,wav:await wavB64(await ctx.startRendering()),mute:off(l),category:s?s[F.cat]:'Percussion',drums:!s||s[F.cat]==='Percussion'})}
  const r=await api('api/stems',{name,key:PROJ.key,bpm:PROJ.bpm,stems,als:!!als,bars});
  toast(als?`Live set “${r.als.split('/').pop()}” written · opening it in Live`:`${r.files.length} stems → ${r.dest.split('/').slice(-2).join('/')} · set Live to ${PROJ.bpm} bpm, ⌘-drag them in to get one track each`)}catch(e){toast((als?'Live set':'stems')+' failed: '+e.message)}}
$('sk').addEventListener('input',e=>{const t=e.target;
 if(t.dataset.skfi!=null||t.dataset.skfo!=null){const l=SK.lanes[+(t.dataset.skfi??t.dataset.skfo)];l[t.dataset.skfi!=null?'fin':'fout']=+t.value;
  const o=t.parentNode.querySelector('output');if(o)o.textContent=t.value+' ms';const k=SK.lanes.indexOf(l);skWave(document.querySelector(`[data-skw="${k}"]`),l.buf,l.trim);return}if(t.dataset.skv!=null){const l=SK.lanes[+t.dataset.skv];l.db=+t.value;skGains();const o=t.parentNode.querySelector('output');if(o)o.textContent=dbTxt(l.db)}});
$('sk').addEventListener('dblclick',e=>{const t=e.target;if(t.dataset&&t.dataset.skv!=null){const l=SK.lanes[+t.dataset.skv];l.db=0;skGains();drawSK()}});
$('sk').addEventListener('change',e=>{const t=e.target;if(t.dataset.skon!=null){const l=SK.lanes[+t.dataset.skon];l.mute=!t.checked;skGains();drawSK();return}if(t.dataset.ske!=null){SK.lanes[+t.dataset.ske].every=+t.value;drawSK();return}if(t.dataset.sko!=null){SK.lanes[+t.dataset.sko].offset=+t.value;drawSK();return}if(t.id==='skname')SK.name=t.value});
$('sk').addEventListener('input',e=>{if(e.target.id==='skname')SK.name=e.target.value},true);
async function skBounce(bars){if(!SK.lanes.length||SK.lanes.some(l=>!l.buf)){toast('wait for every lane to load');return}
 const L=barLen(),sr=44100,len=bars*L;
 const ctx=new OfflineAudioContext(2,Math.ceil((len)*sr),sr),solo=SK.lanes.some(laneSolo);
 SK.lanes.forEach(l=>{if(l.mute||(solo&&!laneSolo(l)))return;const g=ctx.createGain();g.gain.value=laneGain(l);g.connect(ctx.destination);for(let b=0;b<bars;b++)skBar(ctx,g,l,b,b*L,L,null)});
 toast('bouncing…');const buf=await ctx.startRendering();const p0=SK.lanes[0].pads&&SK.lanes[0].pads[0]||{},first=SK.lanes.find(l=>l.path)||{path:p0.path,i:p0.i};
 try{const r=await api('api/bounce',{parent:first.path,wav:await wavB64(buf),kind:'loop',bpm:PROJ.bpm,bars,key:PROJ.key,prefix:'Sketch',name:($('skname').value||'').trim(),
   tag:`sketch ${SK.lanes.length} layers`,ops:{key:PROJ.key,bpm:PROJ.bpm,lanes:skLanesState()}});
  const j=addRow(first.i,r.row);toast('bounced → new sample (★ favourited)');select(j,'go')}catch(e){toast('bounce failed: '+e.message)}}
function addRow(i,n){const row=S[i].slice();Object.assign(row,{[F.id]:n.id,[F.path]:n.path,[F.cat]:n.category,[F.sub]:n.subtype,[F.kind]:n.kind,[F.cam]:n.cam,[F.key]:n.key,[F.bpm]:n.bpm,[F.dur]:n.dur,
 [F.env]:n.env,[F.note]:n.note,[F.bars]:n.bars,[F.start]:n.start,[F.parent]:n.parent,[F.root]:n.root,[F.ops]:n.ops});
 const j=S.push(row)-1;P.push(n.partners?n.partners.map(([id,sc,h,v])=>[BYID.get(id),sc,h,v]).filter(x=>x[0]!=null):P[i]);BYID.set(n.id,j);byPath.set(n.path,j);(BYTRACK.get(row[F.tid])||[]).push(j);
 FAV.set(n.path,{path:n.path,sample_id:n.id,label:n.ops,added_at:new Date().toISOString()});return j}
function wavBytes(buf){const n=buf.length,ch=2,sr=buf.sampleRate,b=new ArrayBuffer(44+n*ch*2),v=new DataView(b),w=(o,s)=>{for(let k=0;k<s.length;k++)v.setUint8(o+k,s.charCodeAt(k))};
 w(0,'RIFF');v.setUint32(4,36+n*ch*2,true);w(8,'WAVE');w(12,'fmt ');v.setUint32(16,16,true);v.setUint16(20,1,true);v.setUint16(22,ch,true);v.setUint32(24,sr,true);v.setUint32(28,sr*ch*2,true);v.setUint16(32,ch*2,true);v.setUint16(34,16,true);w(36,'data');v.setUint32(40,n*ch*2,true);
 const left=buf.getChannelData(0),right=buf.numberOfChannels>1?buf.getChannelData(1):left;
 const pcm=new Int16Array(b,44,n*ch);
 for(let k=0;k<n;k++){
  pcm[k*ch]=Math.max(-1,Math.min(1,left[k]))*32767;
  pcm[k*ch+1]=Math.max(-1,Math.min(1,right[k]))*32767
 }
 return new Uint8Array(b)
}
async function wavB64(buf){
 const blob=new Blob([wavBytes(buf)]);
 return new Promise((resolve,reject)=>{
  const reader=new FileReader();
  reader.onload=()=>resolve(reader.result.slice(reader.result.indexOf(',')+1));
  reader.onerror=()=>reject(reader.error);
  reader.readAsDataURL(blob)
 })
}
// sketches + kit racks in the Kits tab
let KITX=0;  // render sequence: only the newest render inserts "Your sketches"
async function renderKitExtras(){const L=$('list'),tok=++KITX;
 L.querySelectorAll('[data-kitexp]').forEach(b=>{const k=D.kits.findIndex(x=>x.name===b.dataset.kitexp);b.insertAdjacentHTML('afterend',` <button data-kitrack="${k}" title="export + Ableton Drum Rack">⇩ rack</button> <button data-kitsk="${k}" title="load into the sketchpad">🎛 sketch</button>`)});
 if(!SERVED)return;let sk=[];try{sk=await api('api/sketches')}catch(e){}if(tok!==KITX||st.tab!=='K'||!sk.length)return;
 L.insertAdjacentHTML('afterbegin',`<div class="kit"><h3><span>Your sketches${hq('kits')}</span></h3>${sk.map(x=>{const s=JSON.parse(x.state);return`<div class="prow"><button class="play" data-skopen="${esc(x.name)}">▶</button><div style="min-width:0"><div class="name"><a href="#" data-skload="${esc(x.name)}" title="open in the sketchpad without playing">${esc(x.name)}</a></div><div class="meta">${esc(s.key||'')} · ${s.bpm||'—'} bpm · ${s.lanes.length} lanes · ${esc(x.updated_at?new Date(x.updated_at.replace(' ','T')+'Z').toLocaleString():'')}</div></div><button data-skdel="${esc(x.name)}">✕</button></div>`}).join('')}</div>`);
 L.querySelectorAll('[data-skopen]').forEach(b=>b.onclick=()=>{const x=sk.find(z=>z.name===b.dataset.skopen);skOpen(x.name,JSON.parse(x.state))});
 L.querySelectorAll('[data-skload]').forEach(b=>b.onclick=e=>{e.preventDefault();const x=sk.find(z=>z.name===b.dataset.skload);skOpen(x.name,JSON.parse(x.state),false)});
 L.querySelectorAll('[data-skdel]').forEach(b=>b.onclick=async()=>{try{await api('api/sketch/delete',{name:b.dataset.skdel})}catch(e){toast(e.message);return}render()})}
async function skOpen(name,s,play=true){SKREP++;skStop();Object.assign(PROJ,{key:s.key,bpm:s.bpm});try{localStorage.setItem('atlasProj',JSON.stringify(PROJ))}catch(e){}drawProj();
 UNDO.hold=true;SK.name=name;SK.arr=s.arr||'';SK.sec=s.sec||4;SK.lanes=s.lanes.map(l=>l.type==='drums'?{...l,state:'loading',buf:null,pads:l.pads.map(p=>({...p,i:byPath.get(p.path),buf:null})).filter(p=>p.i!=null)}:({...l,i:byPath.get(l.path),buf:null,state:'loading'})).filter(l=>l.type==='drums'?l.pads.length:l.i!=null);
 SK.saved=skSnap();UNDO.hold=false;
 const miss=s.lanes.length-SK.lanes.length;if(miss)toast(`${miss} lane${miss>1?'s are':' is'} newer than this page: run "digitalcrate build" and reload to hear the whole sketch`);SK.open=true;drawSK();drawProj();await Promise.all(SK.lanes.map(skLoad));drawSK();if(play)skPlay()}
document.addEventListener('click',async e=>{const kr=e.target.closest('[data-kitrack]');if(kr){e.stopPropagation();const k=D.kits[+kr.dataset.kitrack];kr.textContent='building…';
  try{const r=await api('api/export',{scope:'paths',paths:kitMembers(k).map(i=>S[i][F.path]),name:k.name,rack:true,reveal:true});kr.textContent=`rack ✓ (${r.count})`;if(r.note)toast(r.note)}catch(err){kr.textContent='error'}return}
 const ks=e.target.closest('[data-kitsk]');if(ks){e.stopPropagation();const k=D.kits[+ks.dataset.kitsk];
  skReplace(k.name,kitMembers(k),()=>{
  // a kit was built around one key and tempo (they're in its name): use those, not whatever the project was last set to
  const m=k.name.match(/_(\d{1,2}[AB])-[^_]*_(\d+)bpm/);if(m){PROJ.key=keyFromCam(m[1].replace(/^0/,''));if(!(PROJ.link&&LINK.peers))PROJ.bpm=+m[2];
   try{localStorage.setItem('atlasProj',JSON.stringify(PROJ))}catch(err){}drawProj();toast(`sketch set to ${PROJ.key} · ${PROJ.bpm} bpm, from the kit`)}});return}
 const a=e.target.closest('[data-sk]');if(a){e.stopPropagation();e.preventDefault();skAdd(+a.dataset.sk)}},true);

// ================= detail panel: ＋ sketch · pads · MIDI · project info =================
const _select=select;
select=function(i,from){if(CH.play&&CH.i!==i)chStop();_select(i,from);augment(i)};
function augment(i){const eo=$('edopen');if(!eo)return;eo.parentNode.style.flexWrap='wrap';
 eo.insertAdjacentHTML('afterend',` <button data-sk="${i}" title="add to the sketchpad">＋ sketch</button><button id="padsopen" title="play its syllables / notes from the keyboard, record a pattern">🎹 pads</button>${S[i][F.cat]!=='Percussion'&&S[i][F.cam]?'<button id="midiopen" title="notes & chords → MIDI">♪ MIDI</button>':''}${S[i][F.cat]!=='Percussion'&&!String(S[i][F.path]).startsWith('_Reference')?'<button id="chordsopen" title="chord progressions that suit this sample, played on a synth pad">🎼 chords</button>':''}`);
 eo.parentNode.insertAdjacentHTML('afterend','<div class="sub" id="pjinfo" style="margin:-4px 0 8px"></div>');
 $('editor').insertAdjacentHTML('afterend','<div class="ed" id="pads" hidden></div><div class="ed" id="midibox" hidden></div><div class="ed" id="chordbox" hidden></div>');
 document.querySelectorAll('#detail [data-pair]').forEach(b=>b.insertAdjacentHTML('beforebegin',`<button data-sk="${b.dataset.pair}" title="add to the sketchpad">＋</button><button data-savepair="${b.dataset.pair}" title="save this pair as a sketch (Kits tab), ready to open or export as aligned stems">💾</button>`));
 if(PROJ.key||PROJ.bpm)projInfo(i);if(PADS.i!==i)padsClose()}
$('detail').addEventListener('click',async e=>{const sp=e.target.closest('[data-savepair]');if(sp){e.stopPropagation();const j=+sp.dataset.savepair;
  try{const r=await api('api/pair/save',{src:S[st.sel][F.path],partner:S[j][F.path]});sp.textContent='✓';toast(`saved “${r.name}” · open it from the Kits tab`)}catch(err){toast('error: '+err.message)}return}
 if(e.target.id==='padsopen'){openPads(st.sel);return}if(e.target.id==='midiopen'){openMidi(st.sel);return}if(e.target.id==='chordsopen'){openChords(st.sel);return}});

// ---------- MIDI
// ================= chords: progressions that suit a sample, heard on a synth pad =================
// pad voices: each note = a few detuned oscillators through a lowpass, slow attack, long release, into a shared reverb
const PADV={warm:{osc:[['sawtooth',-7],['sawtooth',7]],cut:900,q:0.7,att:0.6,rel:1.6,gain:0.16},
 glass:{osc:[['triangle',0],['sine',1200]],cut:4200,q:0.4,att:0.35,rel:2.2,gain:0.2},
 strings:{osc:[['sawtooth',-12],['sawtooth',0],['sawtooth',12]],cut:2300,q:0.6,att:0.9,rel:1.8,gain:0.11,vib:5},
 rhodes:{osc:[['sine',0],['triangle',1200]],cut:3000,q:0.5,att:0.01,rel:1.2,gain:0.24,decay:1.6}};
const REVERB_IR=new Map();
function padReverb(ctx){
 const sr=ctx.sampleRate;
 let impulse=REVERB_IR.get(sr);
 if(!impulse){
  const n=Math.floor(sr*3);
  impulse=ctx.createBuffer(2,n,sr);
  for(let c=0;c<2;c++){
   const samples=impulse.getChannelData(c);
   for(let k=0;k<n;k++)samples[k]=(Math.random()*2-1)*Math.pow(1-k/n,3)
  }
  REVERB_IR.set(sr,impulse);
  PERF.ir++
 }
 const convolver=ctx.createConvolver();
 convolver.buffer=impulse;
 return convolver
}
function padChord(ctx,dest,notes,t,dur,kind){const v=PADV[kind]||PADV.warm;
 notes.forEach((n,ni)=>{const f=440*Math.pow(2,(n-69)/12),g=ctx.createGain(),lp=ctx.createBiquadFilter();lp.type='lowpass';lp.frequency.value=v.cut*(ni===0?0.6:1);lp.Q.value=v.q;
  const lvl=v.gain*(ni===0?0.8:1)/Math.sqrt(notes.length);g.gain.setValueAtTime(0,t);g.gain.linearRampToValueAtTime(lvl,t+v.att);
  if(v.decay)g.gain.setTargetAtTime(lvl*0.35,t+v.att,v.decay/3);g.gain.setValueAtTime(v.decay?lvl*0.35:lvl,t+dur);g.gain.linearRampToValueAtTime(0,t+dur+v.rel);
  lp.connect(g);g.connect(dest);
  let vibrato=null;
  if(v.vib){
   const lfo=ctx.createOscillator();
   vibrato=ctx.createGain();
   lfo.frequency.value=v.vib;vibrato.gain.value=4;lfo.connect(vibrato);
   lfo.start(t);lfo.stop(t+dur+v.rel)
  }
  v.osc.forEach(([type,cents])=>{const o=ctx.createOscillator();o.type=type;o.frequency.value=f;o.detune.value=cents;
   if(vibrato)vibrato.connect(o.detune);
   o.connect(lp);o.start(t);o.stop(t+dur+v.rel+0.05)})})}
const chLen=(r,o)=>r.follows?r.total:o.chords.length*r.step;           // one pass of the progression
const chAt=(r,c,k)=>r.follows?[c.t,c.d]:[k*r.step,r.step];             // a chord's start and length in that pass
function padProgression(ctx,dest,opt,step,t0,kind,reps=1,r=CH.res){const L=chLen(r,opt);for(let n=0;n<reps;n++)opt.chords.forEach((c,k)=>{const [a,d]=chAt(r,c,k);padChord(ctx,dest,c.notes,t0+n*L+a,d,kind)})}
// ---- basslines under the chords: patterns built from each chord's root, 3rd and 5th on the beat grid
const BASSES={off:'no bass',held:'held roots',root5:'root & fifth',pulse:'8th-note pulse',sync:'syncopated (R&B)',walk:'walking (jazz)'};
function bassAuto(r,s){if(r.follows&&!r.loop)return 'held';  // changes off any steady beat: hold the roots
 if(/jazz/i.test(s[F.genre]||''))return 'walk';return {soulful:'sync',dark:'pulse',ethereal:'held'}[r.style]||'root5'}
function chTones(c){const root=c.notes[0]%12,nm=c.name.replace(/^[A-G][b#♭♯]?/,'');
 const dim=/dim|°|ø|m7b5/.test(nm),aug=/aug|\+/.test(nm),minor=dim||/^m(?!aj)/.test(nm);
 return {root,third:root+(minor?3:4),fifth:root+(dim?6:aug?8:7)}}
// near the last note, in the bass register (E1–G2 for roots)
const bassNear=(pc,prev)=>{let best=null;for(let n=28;n<=50;n++)if(((n-pc)%12+12)%12===0&&(best===null||Math.abs(n-prev)<Math.abs(best-prev)))best=n;return best};
function bassLine(r,o,style){if(!style||style==='off')return [];const beat=60/r.tempo,out=[];let prev=36;
 const cs=o.chords.map((c,k)=>{const [a,d]=chAt(r,c,k);return {c,a,d,t:chTones(c)}});
 cs.forEach((x,k)=>{const nx=cs[(k+1)%cs.length],R=bassNear(x.t.root,prev);prev=R;const F5=R+((x.t.fifth-x.t.root+12)%12),T3=R+((x.t.third-x.t.root+12)%12);
  const beats=[];for(let b=Math.ceil(x.a/beat-1e-6);b*beat<x.a+x.d-1e-6;b++)beats.push(b*beat);if(beats.length&&beats[0]-x.a<beat*0.25)beats[0]=x.a;else beats.unshift(x.a);  // the chord change always gets its root, even off the grid
  const end=x.a+x.d,add=(n,t,d,v=1)=>{if(t<end-1e-4)out.push({n,t,d:Math.min(d,end-t),v})};
  const bar=b=>Math.round(b/beat)%4;
  if(style==='held')add(R,x.a,x.d,0.9);
  else if(style==='root5')beats.forEach(t=>{const p=bar(t);if(p===0||t===x.a)add(R,t,beat*1.9);else if(p===2)add(F5,t,beat*1.9,0.85)});
  else if(style==='pulse')beats.forEach(t=>{add(R,t,beat*0.45,bar(t)===0?1:0.8);add(bar(t)===3?R+12:R,t+beat/2,beat*0.4,0.7)});
  else if(style==='sync')beats.forEach(t=>{const p=bar(t);if(p===0||t===x.a)add(R,t,beat*1.3);if(p===1)add(R,t+beat/2,beat*0.4,0.75);if(p===2)add(R+12,t+beat/2,beat*0.35,0.7);if(p===3)add(F5,t+beat/2,beat*0.45,0.8)});
  else if(style==='walk'){const nR=bassNear(nx.t.root,R),tones=[R,T3,F5,R+12,F5,T3];
   beats.forEach((t,j)=>{let n;if(j===0)n=R;else if(j===beats.length-1)n=nR+(nR>=R?-1:1);else n=tones[j%tones.length];add(n,t,beat*0.9,j===0?1:0.85)})}});
 return out}
function bassNote(ctx,dest,n,t,d,v=1){const f=440*Math.pow(2,(n-69)/12),g=ctx.createGain(),lp=ctx.createBiquadFilter();lp.type='lowpass';lp.Q.value=2;
 lp.frequency.setValueAtTime(900,t);lp.frequency.exponentialRampToValueAtTime(260,t+0.25);
 const lvl=0.32*v;g.gain.setValueAtTime(0,t);g.gain.linearRampToValueAtTime(lvl,t+0.006);g.gain.setTargetAtTime(lvl*0.7,t+0.006,0.12);
 g.gain.setValueAtTime(lvl*0.7,t+Math.max(0.01,d-0.04));g.gain.linearRampToValueAtTime(0,t+d+0.06);lp.connect(g);g.connect(dest);
 [['sawtooth',0,0.5],['sine',0,1],['sine',-1200,0.6]].forEach(([type,cents,amp])=>{const o=ctx.createOscillator(),og=ctx.createGain();og.gain.value=amp;o.type=type;o.frequency.value=f;o.detune.value=cents;o.connect(og);og.connect(lp);o.start(t);o.stop(t+d+0.1)})}
function bassProgression(ctx,dest,r,o,t0,style){bassLine(r,o,style).forEach(b=>bassNote(ctx,dest,b.n,t0+b.t,b.d,b.v))}
const CH={i:null,res:null,bpc:1,pad:null,lvl:0.8,play:null,bass:null,blvl:0.8};window.CH=CH;window.bassLine=(r,o,st)=>bassLine(r,o,st);window.chAt=chAt;window.BASSES=BASSES;
async function openChords(i,keep){const box=$('chordbox');if(!keep){if(!box.hidden&&CH.i===i){chStop();box.hidden=true;return}}box.hidden=false;CH.i=i;
 box.innerHTML='<div class="sub">listening to the notes and working out chords…</div>';
 const s=S[i],bpm=s[F.kind]==='loop'?'':(PROJ.bpm||90);
 try{const r=await api(`api/chords?path=${encodeURIComponent(s[F.path])}&bpc=${CH.bpc}${bpm?'&bpm='+bpm:''}`);if(st.sel!==i)return;CH.res=r;CH.pad=CH.pad||r.timbre;if(!CH.bassPicked)CH.bass=bassAuto(r,s);drawChords()}
 catch(e){box.innerHTML='<div class="sub">chords failed: '+esc(e.message)+'</div>'}}
function drawChords(){const r=CH.res,box=$('chordbox');if(!r)return;
 box.innerHTML=`<div class="edrow"><b>🎼 ${esc(r.key)}</b>${hq('chords')}<span class="sub">${esc(r.style)} flavour (${r.moods.map(esc).join(', ')}) · ${r.follows?`follows the sample's own changes: ${r.own.map(esc).join(' → ')}`:`${r.steps} chords × ${r.bars_per_chord} bar at ${r.tempo} bpm${r.loop?'':' (project tempo)'}`}</span></div>
 <div class="edrow sub"><label ${r.follows?'hidden':''}>chord every <select id="chbpc"><option value="1" ${CH.bpc===1?'selected':''}>1 bar</option><option value="2" ${CH.bpc===2?'selected':''}>2 bars</option></select></label>
  <label>pad <select id="chpad">${r.pads.map(p=>`<option ${p===CH.pad?'selected':''}>${p}</option>`).join('')}</select></label>
  <label>pad level <input type="range" id="chlvl" min="0" max="1.5" step="0.05" value="${CH.lvl}" style="width:80px"></label><label>bass <select id="chbass">${Object.entries(BASSES).map(([k,v])=>`<option value="${k}" ${k===CH.bass?'selected':''}>${v}${k===bassAuto(r,S[CH.i])?' ✓':''}</option>`).join('')}</select></label><label ${CH.bass==='off'?'hidden':''} id="chblw">bass level <input type="range" id="chblvl" min="0" max="1.5" step="0.05" value="${CH.blvl}" style="width:70px"></label><button id="chstop">■ stop</button></div>
 ${r.options.map((o,k)=>`<div class="chopt"><button class="play" data-chplay="${k}" title="the sample with this progression">▶</button>${o.label?`<span class="chlab">${esc(o.label)}</span>`:''}
  <div class="chs">${o.chords.map((c,ci)=>`<span class="chd" data-chone="${k}:${ci}" title="fit ${c.fit} · click to hear this chord"><b>${esc(c.name)}</b><i>${esc(c.roman)}</i></span>`).join('')}</div>
  <span class="sub" title="how well the chords' notes match what the sample plays">${Math.round(o.fit*100)}%</span>
  <div class="chbtn"><button data-chmidi="${k}" title="the chords as a MIDI clip, in your Ableton User Library/Chords">⇩ MIDI</button><button data-chsk="${k}" title="render the pad as a new sample and put it in the sketchpad with this sample">＋ sketch</button></div></div>`).join('')||'<div class="sub">no confident suggestions for this one</div>'}
 <div class="kbd" id="chkeys"></div>
 <div class="hint">Click a chord to hear it alone. ${r.follows?"This sample has chords of its own, so suggestions change where it does: “follows” enriches its chords in another register, “reharmonized” swaps in chords that still contain what it plays;":"Chords follow the sample's key and what it plays in each bar;"} the flavour comes from its mood. Voiced ${r.register[0]<55?'below':'above'} the sample's own register so they don't mask it.</div>`;
 chKeys([]);
 $('chbpc').onchange=e=>{CH.bpc=+e.target.value;chStop();openChords(CH.i,true)};$('chpad').onchange=e=>{CH.pad=e.target.value;if(CH.play)chPlay(CH.play.k)};
 $('chlvl').oninput=e=>{CH.lvl=+e.target.value;if(CH.play)CH.play.pg.gain.value=CH.lvl};$('chbass').onchange=e=>{CH.bass=e.target.value;CH.bassPicked=true;$('chblw').hidden=CH.bass==='off';if(CH.play)chPlay(CH.play.k)};$('chblvl').oninput=e=>{CH.blvl=+e.target.value;if(CH.play&&CH.play.bg)CH.play.bg.gain.value=CH.blvl};$('chstop').onclick=chStop}
// a piano keyboard over the register the chords use; lit keys = the chord sounding now (bass in a darker colour)
function chKeys(notes,label){const el=$('chkeys');if(!el||!CH.res)return;const lo=Math.min(36,...notes.map(n=>n-(n%12))),hi=Math.max(84,...notes.map(n=>n+1));
 const blk=n=>[1,3,6,8,10].includes(n%12),wh=[];for(let n=lo;n<=hi;n++)if(!blk(n))wh.push(n);const W=100/wh.length,on=new Set(notes),bass=notes.length?Math.min(...notes):null;
 let h=wh.map((n,k)=>`<i class="w${on.has(n)?(n===bass?' bs':' on'):''}" style="left:${k*W}%;width:${W}%">${n%12===0?`<em>C${n/12-1}</em>`:''}</i>`).join('');
 for(let n=lo;n<=hi;n++)if(blk(n)){const k=wh.filter(x=>x<n).length;h+=`<i class="b${on.has(n)?(n===bass?' bs':' on'):''}" style="left:${k*W-W*0.32}%;width:${W*0.64}%"></i>`}
 el.innerHTML=`<div class="kl">${label?esc(label):'&nbsp;'}</div><div class="kk">${h}</div>`}
function chMark(k,ci){document.querySelectorAll('[data-chone]').forEach(x=>x.classList.toggle('now',x.dataset.chone===`${k}:${ci}`));const c=CH.res&&CH.res.options[k]&&CH.res.options[k].chords[ci];
 const b=c&&CH.bass&&CH.bass!=='off'?bassLine(CH.res,CH.res.options[k],CH.bass).find(x=>Math.abs(x.t-chAt(CH.res,c,ci)[0])<1e-3):null;
 chKeys(c?(b?[b.n,...c.notes]:c.notes):[],c?`${c.name} · ${c.roman}${b?' · bass '+NOTE_NAMES[b.n%12]+(Math.floor(b.n/12)-1):''}`:'')}
const NOTE_NAMES=['C','C♯','D','E♭','E','F','F♯','G','A♭','A','B♭','B'];
const CHBUF=lruMap(8);
let chPlaySeq=0;
function chStop(){chPlaySeq++;if(!CH.play)return;const p=CH.play;CH.play=null;clearTimeout(p.timer);cancelAnimationFrame(p.raf);chMark(-1,-1);const now=AC.currentTime;p.master.gain.setTargetAtTime(0,now,0.05);setTimeout(()=>{try{p.master.disconnect()}catch(e){}},400);
 try{p.src.stop(now+0.2)}catch(e){}document.querySelectorAll('[data-chplay]').forEach(b=>b.classList.remove('playing'))}
// anything else starting to play (a sample, play-together, a variation, the sketch, the stop button) stops the chords too
const _stopAllChords=stopAll;stopAll=function(){
 clearTimeout(kPreviewT);
 const pending=[...players.values()].filter(a=>a instanceof HTMLAudioElement&&a.readyState<4);
 _stopAllChords.apply(this,arguments);
 pending.forEach(cancelPreview);
 chStop()
};
async function chPlay(k){stopAll();skStop();AC.resume();const seq=chPlaySeq,i=CH.i,r=CH.res,o=r.options[k],path=S[i][F.path];
 let buf;
 try{buf=await decodedOnce(CHBUF,path,url(path))}catch(e){return}
 if(seq!==chPlaySeq||st.sel!==i)return;
 const L=chLen(r,o),master=AC.createGain();master.connect(AC.destination);const pg=AC.createGain();pg.gain.value=CH.lvl;const rv=padReverb(AC),wet=AC.createGain();wet.gain.value=0.35;
 pg.connect(master);pg.connect(rv);rv.connect(wet);wet.connect(master);
 const src=AC.createBufferSource();src.buffer=buf;src.loop=true;src.loopEnd=Math.min(buf.duration,L);const sg=AC.createGain();sg.gain.value=Math.min(4,skNorm(buf))*0.8;src.connect(sg);sg.connect(master);
 const bg=AC.createGain();bg.gain.value=CH.blvl;bg.connect(master);
 const t0=AC.currentTime+0.1;src.start(t0);CH.play={k,master,pg,bg,src,timer:null};
 const sched=n=>{if(!CH.play||CH.play.k!==k)return;padProgression(AC,pg,o,r.step,t0+n*L,CH.pad);bassProgression(AC,bg,r,o,t0+n*L,CH.bass);CH.play.timer=setTimeout(()=>sched(n+1),Math.max(50,(t0+(n+1)*L-AC.currentTime-1)*1000))};sched(0);
 let last=-1;const follow=()=>{if(!CH.play||CH.play.k!==k)return;const t=AC.currentTime-t0,tl=t<0?0:t%L;
  let ci=0;o.chords.forEach((c,j)=>{if(chAt(r,c,j)[0]<=tl+1e-6)ci=j});if(ci!==last){last=ci;chMark(k,ci)}CH.play.raf=requestAnimationFrame(follow)};follow();
 document.querySelectorAll('[data-chplay]').forEach(b=>b.classList.toggle('playing',+b.dataset.chplay===k))}
document.addEventListener('click',async e=>{const one=e.target.closest('[data-chone]');if(one){const [k,ci]=one.dataset.chone.split(':').map(Number),r=CH.res,c=r.options[k].chords[ci];
  chStop();stopAll();AC.resume();const pg=AC.createGain();pg.gain.value=CH.lvl;const rv=padReverb(AC),wet=AC.createGain();wet.gain.value=0.35;pg.connect(AC.destination);pg.connect(rv);rv.connect(wet);wet.connect(AC.destination);
  const duration=Math.min(2.5,chAt(r,c,ci)[1]),kind=CH.pad;
  padChord(AC,pg,c.notes,AC.currentTime+0.02,duration,kind);
  setTimeout(()=>{try{pg.disconnect();rv.disconnect();wet.disconnect()}catch(e){}},(duration+(PADV[kind]||PADV.warm).rel+3.5)*1000);
  chMark(k,ci);return}
 const p=e.target.closest('[data-chplay]');if(p){if(CH.play&&CH.play.k===+p.dataset.chplay)chStop();else chPlay(+p.dataset.chplay);return}
 const m=e.target.closest('[data-chmidi]');if(m){const r=CH.res,o=r.options[+m.dataset.chmidi],s=S[CH.i];
  try{await api('api/chords/midi',{name:`${s[F.artist]} - ${s[F.title]} - ${o.chords.map(c=>c.name).join(' ')}`,chords:o.chords.map(c=>c.notes),times:o.chords.map((c,j)=>chAt(r,c,j)),step:r.step,tempo:r.tempo,bass:bassLine(r,o,CH.bass).map(b=>[b.n,b.t,b.d,Math.round(70+40*b.v-30)])});m.textContent='✓ MIDI';toast(CH.bass&&CH.bass!=='off'?'MIDI clip saved (chords + bass tracks) to your Ableton User Library › Chords':'MIDI clip saved to your Ableton User Library › Chords')}catch(err){toast('error: '+err.message)}return}
 const sk=e.target.closest('[data-chsk]');if(sk){const r=CH.res,o=r.options[+sk.dataset.chsk],i=CH.i,s=S[i];sk.textContent='rendering…';
  // render offline, folding the release/reverb tail past the loop end back onto its start so the loop is seamless
  const L=chLen(r,o),render=async(build,verb)=>{const sr=44100,ctx=new OfflineAudioContext(2,Math.ceil((L+3)*sr),sr),g=ctx.createGain();g.connect(ctx.destination);
   if(verb){const rv=padReverb(ctx),wet=ctx.createGain();wet.gain.value=0.35;g.connect(rv);rv.connect(wet);wet.connect(ctx.destination)}build(ctx,g);
   const full=await ctx.startRendering(),n=Math.round(L*sr),out=new AudioBuffer({numberOfChannels:2,length:n,sampleRate:sr});
   for(let c=0;c<2;c++){const a=full.getChannelData(c),b=out.getChannelData(c);b.set(a.subarray(0,n));for(let k=n;k<a.length;k++)b[(k-n)%n]+=a[k]}return out};
  // stored as new loops (key + tempo + provenance): the pad in Chords & Keys, the bass in Bass & Sub; then all lanes go in the sketch
  const meta={parent:s[F.path],kind:r.follows?'free':'loop',bpm:r.follows?null:r.tempo,bars:r.follows?null:o.chords.length*r.bars_per_chord,key:r.key},names=o.chords.map(c=>c.name);
  try{const pad=await render((ctx,g)=>padProgression(ctx,g,o,r.step,0,CH.pad),true);
   const res=await api('api/bounce',{...meta,wav:await wavB64(pad),prefix:'Chords',category:'Chords & Keys',name:names.join(' '),tag:`chords ${CH.pad}`,ops:{chords:names,pad:CH.pad,from:s[F.id]}});
   const j=addRow(i,res.row);if(!SK.lanes.some(l=>l.path===s[F.path]))await skAdd(i);await skAdd(j);
   if(CH.bass&&CH.bass!=='off'){const bs=await render((ctx,g)=>bassProgression(ctx,g,r,o,0,CH.bass),false);
    const rb=await api('api/bounce',{...meta,wav:await wavB64(bs),prefix:'Bass',category:'Bass & Sub',name:'bass '+names.join(' '),tag:`bass ${CH.bass}`,ops:{chords:names,bass:CH.bass,from:s[F.id]}});
    await skAdd(addRow(i,rb.row))}
   sk.textContent='✓ in sketch';toast(CH.bass&&CH.bass!=='off'?'chord pad and bassline saved (★) and added to the sketchpad with the sample':'chord pad saved (★) and added to the sketchpad with the sample')}
  catch(err){sk.textContent='＋ sketch';toast('error: '+err.message)}}});
async function openMidi(i){const box=$('midibox');if(!box.hidden){box.hidden=true;return}box.hidden=false;box.innerHTML='<div class="sub">transcribing notes & chords (basic-pitch)…</div>';
 try{const s=S[i],r=await api(`api/midi?path=${encodeURIComponent(s[F.path])}${s[F.kind]==='loop'&&s[F.bpm]?'&bpm='+s[F.bpm]:''}`);if(st.sel!==i)return;
  const name=s[F.path].split('/').pop().replace(/\.wav$/,'')+'.mid';
  box.innerHTML=`<div class="edrow"><b>♪ ${r.notes.length} notes</b><span class="sub">${r.chords.length?r.chords.length+' chords (below)':'no clear chords'}</span><a href="${url(r.midi)}" download="${esc(name)}"><button>⇩ .mid</button></a><span class="sub">drag the downloaded file into a MIDI track</span></div>
  <canvas class="roll" id="roll"></canvas><div>${r.chords.map(c=>`<span class="chord" title="${c[0].toFixed(1)}–${c[1].toFixed(1)} s">${esc(c[2])}</span>`).join('')}</div>`;
  drawRoll($('roll'),r)}catch(e){box.innerHTML='<div class="sub">MIDI failed: '+esc(e.message)+'</div>'}}
function drawRoll(c,r){const dpr=devicePixelRatio||1,W=c.clientWidth*dpr,H=150*dpr;c.width=W;c.height=H;const g=c.getContext('2d');g.fillStyle='#101317';g.fillRect(0,0,W,H);
 if(!r.notes.length)return;const lo=Math.min(...r.notes.map(n=>n[2]))-2,hi=Math.max(...r.notes.map(n=>n[2]))+2,rh=H/(hi-lo+1),X=t=>t/r.dur*W;
 for(let p=lo;p<=hi;p++){if([1,3,6,8,10].includes(p%12)){g.fillStyle='rgba(255,255,255,.03)';g.fillRect(0,H-(p-lo+1)*rh,W,rh)}if(p%12===0){g.fillStyle='rgba(255,255,255,.25)';g.font=`${9*dpr}px sans-serif`;g.fillText('C'+(p/12-1),2,H-(p-lo)*rh-2)}}
 r.notes.forEach(([s,e,p,v])=>{g.fillStyle=`rgba(224,164,88,${0.35+v/127*0.65})`;g.fillRect(X(s),H-(p-lo+1)*rh+1,Math.max(2,X(e)-X(s)),Math.max(2,rh-2))})}

// ---------- vocal tuning in the editor
const _openEditor=openEditor;
openEditor=async function(i){await _openEditor(i);const box=$('editor');if(!box||box.hidden||!$('edprev')||$('edtune'))return;
 const row=$('edprev').closest('.edrow'),d=document.createElement('div');d.className='edgrid';d.id='edtune';const own=S[i][F.key];
 d.innerHTML=`<span>Tune to${hq('tune')}</span><select id="tnkey"><option value="">off</option>${PROJ.key?`<option value="${esc(PROJ.key)}">project · ${esc(PROJ.key)}</option>`:''}${own?`<option value="${esc(own)}">its own key · ${esc(own)}</option>`:''}${KEYS24.map(([c,n])=>`<option value="${n}">${c} ${n}</option>`).join('')}</select><span id="tnrep" class="sub"></span>
 <span>Strength</span><input type="range" id="tnstr" min="0" max="1" step="0.05" value="0.8"><span id="tnstrv">80%</span>
 <span>Glide</span><input type="range" id="tnspd" min="0" max="300" step="5" value="60"><span id="tnspdv">60 ms</span>
 <span>Detune</span><input type="range" id="tndet" min="-50" max="50" step="1" value="0"><span id="tndetv">0 ¢</span>
 <span>Drift</span><input type="range" id="tndri" min="0" max="40" step="1" value="0"><span id="tndriv">0 ¢</span>`;
 row.parentNode.insertBefore(d,row);
 const lab={tnstr:v=>Math.round(v*100)+'%',tnspd:v=>v+' ms'+(v<15?' (hard: audible on every engine)':v>150?' (natural)':''),tndet:v=>(v>0?'+':'')+v+' ¢',tndri:v=>v+' ¢'};
 Object.entries(lab).forEach(([id,f])=>{$(id).addEventListener('input',()=>$(id+'v').textContent=f(+$(id).value));$(id).addEventListener('change',()=>edChanged())});
 $('tnkey').addEventListener('change',async()=>{edChanged();const k=$('tnkey').value;$('tnrep').textContent='';if(!k)return;$('tnrep').textContent='measuring…';
  try{const r=await api(`api/tune/report?path=${encodeURIComponent(S[i][F.path])}&key=${encodeURIComponent(k)}`);
   $('tnrep').textContent=r.voiced?`${Math.round(r.in_key*100)}% of its notes are in ${k} · sits ${r.cents>0?'+':''}${r.cents}¢ · wobble ±${r.spread}¢`:'no clear pitch found'}catch(e){$('tnrep').textContent=''}})};
const _edParams=edParams;
edParams=function(){const p=_edParams();if($('tnkey')){p.tune_key=$('tnkey').value||null;p.tune_strength=+$('tnstr').value;p.tune_speed=+$('tnspd').value;p.tune_detune=+$('tndet').value;p.tune_drift=+$('tndri').value}return p};

// ---------- your plugins (AU/VST3 via Pedalboard) in the editor
let FXLIST=null;
const _openEditorFx=openEditor;
openEditor=async function(i){await _openEditorFx(i);const box=$('editor');if(!box||box.hidden||!$('edprev')||$('edfx')||!SERVED)return;
 if(!FXLIST){try{FXLIST=await api('api/plugins')}catch(e){FXLIST=[]}}if(!FXLIST.length||$('edfx'))return;
 const row=$('edprev').closest('.edrow'),d=document.createElement('div');d.className='edgrid';d.id='edfx';
 d.innerHTML=`<span>Plugin</span><select id="fxp"><option value="">none</option>${FXLIST.map(x=>`<option value="${esc(x.path)}">${esc(x.name)} (${x.format})</option>`).join('')}</select><span id="fxmsg" class="sub">your own effects</span>
 <span class="fxt" hidden>Tail</span><input class="fxt" hidden type="range" id="fxtail" min="0" max="12" step="0.5" value="4"><span class="fxt" hidden id="fxtailv">4 s to ring out</span><div id="fxctl" style="grid-column:1/-1;display:grid;grid-template-columns:auto 1fr auto;gap:4px 8px;align-items:center"></div>`;
 row.parentNode.insertBefore(d,row);
 $('fxtail').addEventListener('input',()=>$('fxtailv').textContent=$('fxtail').value+' s to ring out');$('fxtail').addEventListener('change',()=>edChanged());
 $('fxp').addEventListener('change',async()=>{const path=$('fxp').value,c=$('fxctl');c.innerHTML='';document.querySelectorAll('.fxt').forEach(e=>e.hidden=!path);if(!path){edChanged();return}
  $('fxmsg').textContent='loading…';let ps=[];try{ps=await api('api/plugins/params?path='+encodeURIComponent(path))}catch(e){$('fxmsg').textContent='couldn\'t load: '+e.message;return}
  if(ps.error){$('fxmsg').textContent=ps.error;return}$('fxmsg').textContent=ps.length+' controls';
  c.innerHTML=ps.slice(0,16).map(p=>p.kind==='choice'?`<span>${esc(p.name)}</span><select data-fx="${esc(p.key)}">${p.choices.map(o=>`<option ${o===p.value?'selected':''}>${esc(o)}</option>`).join('')}</select><span></span>`
   :p.kind==='bool'?`<span>${esc(p.name)}</span><input type="checkbox" data-fx="${esc(p.key)}" ${p.value?'checked':''}><span></span>`
   :`<span>${esc(p.name)}</span><input type="range" data-fx="${esc(p.key)}" min="${p.min}" max="${p.max}" step="${p.step}" value="${p.value}"><span data-fxv="${esc(p.key)}">${+(+p.value).toFixed(2)} ${esc(p.label||'')}</span>`).join('');
  c.querySelectorAll('[data-fx]').forEach(el=>{el.addEventListener('change',()=>el.dataset.touched=1);el.addEventListener('input',()=>{el.dataset.touched=1;const v=c.querySelector(`[data-fxv="${el.dataset.fx}"]`);if(v)v.textContent=(+(+el.value).toFixed(2))+' '+(v.textContent.split(' ').slice(1).join(' '))});el.addEventListener('change',()=>edChanged())});
  edChanged()})};
const _edParamsFx=edParams;
edParams=function(){const p=_edParamsFx();if($('fxp')&&$('fxp').value){const pr={};$('fxctl').querySelectorAll('[data-fx][data-touched]').forEach(el=>{pr[el.dataset.fx]=el.type==='checkbox'?el.checked:el.tagName==='SELECT'?el.value:+el.value});
 p.plugins=[{path:$('fxp').value,params:pr}];p.tail=+$('fxtail').value}return p};

// ---------- ✨ edit suggestions, judged by your taste model (suggest.py)
let SG=null;
const _openEditorSg=openEditor;
openEditor=async function(i){await _openEditorSg(i);const box=$('editor');if(!box||box.hidden||!$('edprev')||$('edsg')||!SERVED)return;
 const row=$('edprev').closest('.edrow'),d=document.createElement('div');d.id='edsg';d.style.margin='6px 0';
 d.innerHTML=`<div class="edrow"><button id="sgbtn" title="try a dozen edits that suit this kind of sound and let your taste model pick">✨ suggest edits</button>${hq('suggest')}<span class="sub" id="sgmsg"></span></div><div id="sglist"></div>`;
 row.parentNode.insertBefore(d,row);$('sgbtn').onclick=()=>sgRun(i);
 // start working on them now, in the background, so ✨ answers at once
 for(let t=0;t<40&&!(ED&&ED.sel);t++)await new Promise(r=>setTimeout(r,100));if(ED&&ED.sel&&$('edsg'))api('api/suggest/prefetch',sgBody(i)).catch(()=>{})};
const sgBody=i=>({path:S[i][F.path],project_key:PROJ.key||'',start:ED&&ED.sel?ED.sel[0]:0,end:ED&&ED.sel?ED.sel[1]:null});
const SGREASONS=['too much','too subtle','sounds processed','wrong mood'];
const sgRate=(body)=>api('api/suggest/rate',body).catch(()=>{});
const sgFb=(x,action)=>SG&&api('api/suggest/feedback',{path:S[SG.i][F.path],id:S[SG.i][F.id],move:x.id,family:x.family,arm:x.arm,material:x.material,action}).catch(()=>{});
async function sgRun(i){const s=S[i];$('sgbtn').disabled=true;$('sglist').innerHTML='';$('sgmsg').textContent='trying a dozen edits on the selection… (a few seconds)';
 let r;try{r=await api('api/suggest',sgBody(i))}
 catch(e){if($('sglist')&&ED&&ED.i===i){$('sgbtn').disabled=false;$('sgmsg').textContent="couldn't: "+e.message}return}
 if(!$('sglist')||!ED||ED.i!==i)return;  // the editor was closed or moved to another sample meanwhile
 $('sgbtn').disabled=false;if(r.error){$('sgmsg').textContent=r.error;return}
 SG={i,r,run:Date.now()};const up=r.suggestions.filter(x=>x.arm==='critic'&&x.delta>0).length;
 $('sgmsg').textContent=`tried ${r.tried} · `+(up?`${up} it thinks you'd like more than the original`:'it rates the original highest, so these are the ones it minds least');
 $('sglist').innerHTML=r.suggestions.map((x,k)=>`<div class="prow" data-sgk="${k}"><button class="play" data-sgplay="${k}">▶</button><div style="min-width:0">
  <div class="name">${x.arm==='wildcard'?'<span class="badge" style="background:#5b6370" title="picked at random from the rest, to check the model">wildcard</span> ':''}${esc(x.label)}</div>
  <div class="meta">${x.delta>=0?'+':''}${x.delta.toFixed(2)} taste · ${Math.round(x.close*100)}% like the original</div></div>
  <div style="display:flex;gap:6px"><button data-sgup="${k}" title="I like this edit">👍</button><button data-sgdown="${k}" title="I don't like this edit">👎</button><button data-sguse="${k}" title="set the editor to this edit, then adjust anything">use</button></div>
  <div class="sgwhy" data-sgwhy="${k}" hidden style="grid-column:1/-1">${SGREASONS.map(w=>`<button data-sgreason="${k}" data-r="${w}">${w}</button>`).join(' ')}<span class="sub"> why? (optional)</span></div></div>`).join('');
 const L=r.learning||{};$('sgmsg').textContent+=L.ratings?` · learning from ${L.ratings} rating${L.ratings>1?'s':''}`+(L.model_on?(L.model_auc!=null?` (its edit model predicts your 👍/👎 ${Math.round(L.model_auc*100)}% of the time)`:' (edit model on)'):''):' · rate them 👍/👎 to teach it'}
async function sgApply(x){const p=x.params,set=(id,v)=>{const el=$(id);if(!el)return;if(el.type==='checkbox')el.checked=!!v;else el.value=v;el.dispatchEvent(new Event('input'))};
 set('edst',p.stretch||1);set('edpi',p.semis||0);set('edfm',false);set('edtape',!!p.tape||(!!$('eddrum')&&!p.semis));
 if($('eddrum')){set('edpunch',Math.round((p.punch||0)*100));set('eddecay',decayVal(p.decay||0));set('eddrive',Math.round((p.drive||0)*100));set('edlow',p.lowcut||0)}set('edrev',!!p.reverse);set('edtone',toneVal(p.tone||20000));
 if($('tnkey')){const k=p.tune_key||'';if(k&&![...$('tnkey').options].some(o=>o.value===k))$('tnkey').insertAdjacentHTML('beforeend',`<option value="${esc(k)}">${esc(k)}</option>`);
  $('tnkey').value=k;set('tnstr',p.tune_strength??0.8);set('tnspd',p.tune_speed??60);set('tndet',0);set('tndri',0)}
 if($('fxp')){const pl=(p.plugins||[])[0];if(($('fxp').value||'')!==(pl?pl.path:'')){$('fxp').value=pl?pl.path:'';$('fxp').dispatchEvent(new Event('change'))}
  if(pl){for(let t=0;t<50&&!$('fxctl').querySelector('[data-fx]');t++)await new Promise(r=>setTimeout(r,100));
   Object.entries(pl.params||{}).forEach(([k,v])=>{const el=$('fxctl').querySelector(`[data-fx="${CSS.escape(k)}"]`);if(!el)return;if(el.type==='checkbox')el.checked=!!v;else el.value=v;el.dataset.touched=1;el.dispatchEvent(new Event('input'))});
   if(p.tail!=null){$('fxtail').value=p.tail;$('fxtail').dispatchEvent(new Event('input'))}}}
 ED.sugg=x;edChanged();$('edmsg').textContent=`set to “${x.label}” · adjust anything, then ▶ preview edit or save as new`}
document.addEventListener('click',async e=>{const b=e.target.closest('[data-sgplay],[data-sguse],[data-sgno],[data-sgup],[data-sgdown],[data-sgreason]');if(!b||!SG)return;e.stopPropagation();
 const k=+(b.dataset.sgplay??b.dataset.sguse??b.dataset.sgno??b.dataset.sgup??b.dataset.sgdown??b.dataset.sgreason),x=SG.r.suggestions[k];
 const base={path:S[SG.i][F.path],move:x.id,family:x.family,material:x.material,arm:x.arm,params:x.params,source:'suggestion'};
 if(b.dataset.sgup!=null||b.dataset.sgdown!=null){const up=b.dataset.sgup!=null,row=b.closest('[data-sgk]');
  row.querySelector('[data-sgup]').classList.toggle('on',up);row.querySelector('[data-sgdown]').classList.toggle('on',!up);
  row.querySelector('[data-sgwhy]').hidden=up;sgRate({...base,rating:up?1:-1});return}
 if(b.dataset.sgreason!=null){b.parentNode.querySelectorAll('[data-sgreason]').forEach(z=>z.classList.toggle('on',z===b));sgRate({...base,rating:-1,reason:b.dataset.r});return}
 if(b.dataset.sgplay!=null){const key=`sg${SG.run}_${k}`,was=players.has(key);stopAll();if(was)return;  // ids per set of suggestions: slots repeat across samples
  const a=new Audio(x.url);a.loop=true;a.play().catch(()=>{});players.set(key,a);b.classList.add('playing');
  NP={path:S[SG.i][F.path],id:S[SG.i][F.id],label:`✨ edit: ${x.label} — ${lbl(SG.i)}`,i:SG.i,edit:true};drawNP();sgFb(x,'play');return}
 if(b.dataset.sguse!=null){stopAll();await sgApply(x);sgFb(x,'apply');document.querySelectorAll('[data-sgk]').forEach(r=>r.style.background=+r.dataset.sgk===k?'#1f2630':'');return}
 sgFb(x,'dismiss');b.closest('[data-sgk]').remove()},true);
// rate your own edit (whatever the editor is set to): the same ratings teach the suggestions
const _openEditorRate=openEditor;
openEditor=async function(i){await _openEditorRate(i);const box=$('editor');if(!box||box.hidden||!$('edprev')||$('edrate')||!SERVED)return;
 const d=document.createElement('div');d.id='edrate';d.className='edrow sub';
 d.innerHTML=`<span>rate this edit:</span><button id="edup" title="I like this edit">👍</button><button id="eddown" title="I don't like this edit">👎</button><span id="edwhy" hidden>${SGREASONS.map(w=>`<button data-edr="${w}">${w}</button>`).join(' ')}</span><span id="edrmsg"></span>`;
 $('edprev').closest('.edrow').after(d);
 const send=async(rating,reason)=>{$('edrmsg').textContent='listening…';const p=edParams();
  try{await api('api/suggest/rate',{path:S[i][F.path],rating,reason:reason||null,params:p,move:ED.sugg&&!edMoved(p,ED.sugg.params)?ED.sugg.id:null,
   family:ED.sugg&&!edMoved(p,ED.sugg.params)?ED.sugg.family:null,arm:ED.sugg&&!edMoved(p,ED.sugg.params)?ED.sugg.arm:null,source:'editor'});
   $('edrmsg').textContent=reason?' noted: '+reason:' noted: it learns from this'}catch(err){$('edrmsg').textContent=' couldn\'t save the rating'}};
 $('edup').onclick=()=>{$('edup').classList.add('on');$('eddown').classList.remove('on');$('edwhy').hidden=true;send(1)};
 $('eddown').onclick=()=>{$('eddown').classList.add('on');$('edup').classList.remove('on');$('edwhy').hidden=false;send(-1)};
 $('edwhy').onclick=e=>{const r=e.target.dataset.edr;if(!r)return;$('edwhy').querySelectorAll('button').forEach(z=>z.classList.toggle('on',z===e.target));send(-1,r)}};
// has the edit been changed since a suggestion set it? (then it's your edit, not the suggestion)
const edNz=(k,v)=>{if(v==null||v===false||v==='')v={stretch:1,semis:0,tone:20000}[k]??'';return v===true?'on':typeof v==='number'?Math.round(v*100)/100:String(v)};
const edMoved=(p,q)=>['stretch','semis','tape','reverse','tune_key'].some(k=>edNz(k,p[k])!==edNz(k,q[k]))||Math.abs(Math.log((p.tone||20000)/(q.tone||20000)))>0.05;
const _edSaveSg=edSave;
edSave=async function(...a){const x=ED&&ED.sugg;const r=await _edSaveSg.apply(this,a);if(x)sgFb(x,'save');return r};

// ---------- chop pads
const PADKEYS='1234qwerasdfzxcv'.split('');
const PADS={i:null,buf:null,sl:[],voice:null,events:[],rec:false,loop:null,start:0,len:0,timer:null,clickG:null};
function padsClose(){padsStopLoop();PADS.i=null;const b=$('pads');if(b)b.hidden=true}
function mergeSlices(b,n,minLen){let s=[];for(let k=0;k<b.length-1;k++)if(b[k+1]>b[k])s.push([b[k],b[k+1]]);
 while(s.length>1&&(s.length>n||s.some(x=>x[1]-x[0]<minLen))){let k=0;s.forEach((x,j)=>{if(x[1]-x[0]<s[k][1]-s[k][0])k=j});
  const j=k===s.length-1?k-1:k===0?1:((s[k-1][1]-s[k-1][0])<(s[k+1][1]-s[k+1][0])?k-1:k+1);const a=Math.min(j,k),c=Math.max(j,k);s.splice(a,2,[s[a][0],s[c][1]])}return s}
const padBpm=()=>PROJ.bpm||(PADS.i!=null&&S[PADS.i][F.bpm])||120;
async function openPads(i){const box=$('pads');if(!box.hidden&&PADS.i===i){padsClose();return}box.hidden=false;PADS.i=i;padsStopLoop();PADS.events=[];
 box.innerHTML='<div class="sub">slicing at syllables / notes…</div>';
 const gone=()=>PADS.i!==i||st.sel!==i;  // pads were closed or moved to another sample while this one loaded
 try{const path=S[i][F.path],conf=PROJ.on&&(PROJ.key||PROJ.bpm);const res=await fetch(conf?conformURL(path,PROJ.key,PROJ.bpm):url(path));
  const info=JSON.parse(res.headers.get('X-Conform')||'{}'),tr=+(info.length||info.time||1);const buf=await AC.decodeAudioData(await res.arrayBuffer());if(gone())return;
  const on=await api('api/onsets?path='+encodeURIComponent(path));if(gone())return;
  PADS.buf=buf;PADS.sl=mergeSlices([0,...on.onsets.map(t=>t*tr),buf.duration],16,0.08)}catch(e){if(!gone())box.innerHTML='<div class="sub">pads failed: '+esc(e.message)+'</div>';return}
 const env=([a,b])=>{const d=PADS.buf.getChannelData(0),sr=PADS.buf.sampleRate,i0=Math.floor(a*sr),i1=Math.floor(b*sr),n=24,st2=Math.max(1,Math.floor((i1-i0)/n)),v=[];
  for(let k=0;k<n;k++){let m=0;for(let j=i0+k*st2;j<Math.min(i1,i0+(k+1)*st2);j+=4)m=Math.max(m,Math.abs(d[j]));v.push(m)}const mx=Math.max(...v,1e-6);return v.map(x=>Math.round(x/mx*99))};
 box.innerHTML=`<div class="edrow"><b>🎹 pads</b>${hq('pads')}<span class="sub">keys 1–4 · Q–R · A–F · Z–V (or click) · ${PADS.sl.length} slices${PROJ.on&&(PROJ.key||PROJ.bpm)?' · in the project key/tempo':''}</span></div>
 <div class="sub" style="margin:-2px 0 4px">your sample cut into syllables or notes: tap keys to replay them in a new rhythm, record a pattern, or save the slices as a Drum Rack</div>
 <div class="grid16">${PADS.sl.map((sl,k)=>`<div class="pad" data-pad="${k}"><b>${PADKEYS[k].toUpperCase()}</b>${wave(env(sl),110,16,'#7d8592')}<span>${sl[0].toFixed(2)}s · ${(sl[1]-sl[0]).toFixed(2)}</span></div>`).join('')}</div>
 <div class="edrow sub"><label><input type="checkbox" id="pdmono" checked> one voice at a time (choke)</label>
 quantise <select id="pdq"><option value="0">off</option><option value="2">1/8</option><option value="4" selected>1/16</option><option value="8">1/32</option></select>
 <select id="pdbars"><option value="1">1 bar</option><option value="2" selected>2 bars</option><option value="4">4 bars</option></select> at ${padBpm()} bpm</div>
 <div class="edrow"><button id="pdrec">● record</button><button id="pdplay">▶ pattern</button><button id="pdclr">clear</button><span class="sub" id="pdmsg">record loops the bar(s) with a click; play pads to overdub</span></div>
 <div class="edrow"><input id="pdname" placeholder="name (optional)" style="flex:1;min-width:110px"><button id="pdsave" class="pill">save pattern as new sample</button><button id="pdrack" title="every slice as its own pad in an Ableton Drum Rack">⇩ chops → Drum Rack</button></div>`;
 box.querySelectorAll('[data-pad]').forEach(p=>p.onmousedown=e=>{e.preventDefault();padHit(+p.dataset.pad)});
 $('pdrec').onclick=()=>{if(PADS.rec){PADS.rec=false;$('pdrec').textContent='● record';$('pdmsg').textContent=`${PADS.events.length} hits — looping`;return}padsStartLoop(true)};
 $('pdplay').onclick=()=>{if(PADS.loop){padsStopLoop();return}if(!PADS.events.length){toast('record a pattern first');return}padsStartLoop(false)};
 $('pdclr').onclick=()=>{PADS.events=[];$('pdmsg').textContent='cleared'};
 $('pdsave').onclick=padsSave;
 $('pdrack').onclick=async()=>{$('pdrack').textContent='building…';try{const r=await api('api/export',{scope:'paths',paths:[S[i][F.path]],name:xpName(),chop:true,reveal:true});$('pdrack').textContent='rack ✓';toast(`Drum Rack of chops → ${xpName()}${r.note?` (${r.note})`:''}`)}catch(e){$('pdrack').textContent='error'}}}
function padVoice(ctx,dest,k,t){const[a,b]=PADS.sl[k],s=ctx.createBufferSource();s.buffer=PADS.buf;const g=ctx.createGain();s.connect(g);g.connect(dest);const d=b-a,f=Math.min(0.004,d/4);
 g.gain.setValueAtTime(0,t);g.gain.linearRampToValueAtTime(1,t+f);g.gain.setValueAtTime(1,t+d-f);g.gain.linearRampToValueAtTime(0,t+d);s.start(t,a,d);return{s,g}}
function padHit(k){if(PADS.i==null||!PADS.sl[k])return;AC.resume();const now=AC.currentTime;let t=now;
 if(PADS.loop){const pos=(now-PADS.start)%PADS.len,q=+$('pdq').value,step=q?60/padBpm()/q:0;let qp=step?Math.round(pos/step)*step:pos;qp=qp%PADS.len;
  if(PADS.rec)PADS.events.push([qp,k]);}
 if($('pdmono')&&$('pdmono').checked&&PADS.voice){try{PADS.voice.g.gain.cancelScheduledValues(t);PADS.voice.g.gain.setTargetAtTime(0,t,0.006);PADS.voice.s.stop(t+0.05)}catch(e){}}
 PADS.voice=padVoice(AC,AC.destination,k,t);const el=document.querySelector(`[data-pad="${k}"]`);if(el){el.classList.add('hit');setTimeout(()=>el.classList.remove('hit'),120)}}
function padsStartLoop(rec){padsStopLoop();AC.resume();PADS.len=+$('pdbars').value*240/padBpm();PADS.start=AC.currentTime+0.1;PADS.rec=rec;PADS.loop={next:0,voices:[]};
 if(rec){$('pdrec').textContent='■ stop recording';$('pdmsg').textContent='recording — play the pads'}$('pdplay').textContent='■ stop';padsTick()}
function padsTick(){const Lp=PADS.loop;if(!Lp)return;const beat=60/padBpm();
 while(PADS.start+Lp.next*PADS.len<AC.currentTime+0.4){const t0=PADS.start+Lp.next*PADS.len;
  PADS.events.forEach(([p,k])=>{const t=t0+p;if(t>AC.currentTime+0.005){
   const v=padVoice(AC,AC.destination,k,t);
   Lp.voices.push(v);
   v.s.onended=()=>{const k=Lp.voices.indexOf(v);if(k>=0)Lp.voices.splice(k,1)}
  }});
  if(PADS.rec)for(let b=0;b<PADS.len/beat-1e-6;b++){const o=AC.createOscillator(),g=AC.createGain();o.frequency.value=b%4?1000:1600;o.connect(g);g.connect(AC.destination);const t=t0+b*beat;g.gain.setValueAtTime(0.12,t);g.gain.exponentialRampToValueAtTime(0.0001,t+0.04);o.start(t);o.stop(t+0.05)}
  Lp.next++}PADS.timer=setTimeout(padsTick,80)}
function padsStopLoop(){clearTimeout(PADS.timer);if(PADS.loop){PADS.loop.voices.forEach(v=>{try{v.s.stop()}catch(e){}})}PADS.loop=null;PADS.rec=false;if($('pdrec')){$('pdrec').textContent='● record';$('pdplay').textContent='▶ pattern'}}
async function padsSave(){if(!PADS.events.length){toast('record a pattern first');return}const bars=+$('pdbars').value,len=bars*240/padBpm(),sr=44100;
 const ctx=new OfflineAudioContext(2,Math.ceil(len*sr),sr),mono=$('pdmono').checked,ev=PADS.events.slice().sort((a,b)=>a[0]-b[0]);
 ev.forEach(([p,k],j)=>{const v=padVoice(ctx,ctx.destination,k,p);if(mono&&ev[j+1]){const t=ev[j+1][0];if(t<p+PADS.sl[k][1]-PADS.sl[k][0]){v.g.gain.cancelScheduledValues(t);v.g.gain.setValueAtTime(1,Math.max(p,t-0.006));v.g.gain.linearRampToValueAtTime(0,t);}}});
 $('pdmsg').textContent='rendering…';const buf=await ctx.startRendering();const i=PADS.i;
 try{const conf=PROJ.on&&PROJ.key;const r=await api('api/bounce',{parent:S[i][F.path],wav:await wavB64(buf),kind:'loop',bpm:padBpm(),bars,key:conf?PROJ.key:'',prefix:'Pads',name:$('pdname').value.trim(),
  tag:`pads ${ev.length} hits`,ops:{pattern:ev,slices:PADS.sl,bpm:padBpm(),conformed:!!conf}});padsStopLoop();const j=addRow(i,r.row);toast('pattern saved as a new sample (★)');select(j,'go')}
 catch(e){$('pdmsg').textContent='save failed: '+e.message}}
window.addEventListener('keydown',e=>{if(PADS.i==null||$('pads').hidden||e.metaKey||e.ctrlKey||e.altKey)return;if(['INPUT','SELECT','TEXTAREA'].includes(e.target.tagName))return;
 const k=PADKEYS.indexOf(e.key.toLowerCase());if(k<0||k>=PADS.sl.length)return;e.preventDefault();e.stopImmediatePropagation();if(!e.repeat)padHit(k)},true);

// ================= export dialog: racks, conform, MIDI =================
$('expbtn').onclick=()=>{if(!SERVED){toast('needs the local server');return}
 const scope=st.tab==='F'?'favorites':'list',ids=st.tab==='F'?[...FAV.keys()]:filtered().slice(0,500).map(i=>S[i][F.path]);
 modal(`<h2 style="margin:0">Export to Ableton</h2><div class="sub">${ids.length} ${scope==='favorites'?'favourites':'samples from the current list'}${scope!=='favorites'&&filtered().length>500?' (first 500)':''} → <code>User Library/Samples/DigitalCrate/&lt;name&gt;/&lt;category&gt;/&lt;subtype&gt;/</code> with an _info.csv.</div>
 <input id="expName" placeholder="export name (e.g. Night session)" style="width:100%">
 <label class="sub"><input type="checkbox" id="expRack"> also build an Ableton <b>Drum Rack</b> (.adg) with every sample on a pad (the first 92)</label>
 <label class="sub"><input type="checkbox" id="expConf" ${PROJ.key||PROJ.bpm?'':'disabled'}> conform copies to the project (${esc(PROJ.key||'no key')} · ${PROJ.bpm||'no tempo'})</label>
 <label class="sub"><input type="checkbox" id="expMidi"> add a .mid of the notes next to each tonal sample (slower)</label>
 <div class="edrow"><button id="expGo" class="pill">export</button><button data-close>close</button></div><div id="expMsg" class="sub"></div>`);
 $('expGo').onclick=async()=>{$('expMsg').textContent='copying…';const conf=$('expConf').checked;
  const body=Object.assign(scope==='favorites'?{scope}:{scope:'paths',paths:ids},{name:$('expName').value,rack:$('expRack').checked,midi:$('expMidi').checked,key:conf?PROJ.key:'',bpm:conf?PROJ.bpm:''});
  try{const r=await api('api/export',body);$('expMsg').textContent=`exported ${r.count} files${r.extra&&r.extra.length?` + ${r.extra.length} extras (racks / MIDI)`:''} to ${r.dest} (opened in Finder)${r.note?` · ${r.note}`:''}`}catch(e){$('expMsg').textContent='error: '+e.message}}};

// ================= stop everything =================
$('stop').onclick=()=>{stopAll();skStop();padsStopLoop()};

window.CRATE={api,conformURL,barLen,takeIdx,takeHash,padWave,padAttack,drumFindHTML,laneSolo,setTab,skAdd,skStop,drawSK,openPads,openMidi,PROJ,skBar,drumAdd,sliceLoop,skSnap,LOOPS,laneHold,holdLoop,libLoop,seamLoop,drumTake,perf:PERF,skPlay,skLoad,setProj,wavBytes,wavB64,lruMap,padReverb,drumHit};  // hooks for tools/screenshots.py and the console
drawProj();if(PROJ.link)linkPoll();render();
})();

// ================= MIDI controller (Web MIDI: Chrome, Edge, Firefox — Safari doesn't support it) =================
// Any controller works: open 🎹, press "learn" next to an action, then the pad, key or button you want for it.
// Pads/keys also play the chop pads when those are open (the first learned "pad 1" note and the 15 above it).
const MIDI_NOTES=['C','C♯','D','E♭','E','F','F♯','G','A♭','A','B♭','B'];
const MIDI_ACTIONS=[['play','play / stop the selected sample'],['next','next sample (and play it)'],['prev','previous sample (and play it)'],
 ['star','★ favourite'],['nope','✕ not for me (and go to the next)'],['pad1','chop pad 1 (pads 2–16 follow on the next notes)']];
const MIDI={map:(()=>{try{return JSON.parse(localStorage.getItem('midiMap')||'null')}catch(e){return null}})()||{play:'n:36',next:'n:37',prev:'n:38',star:'n:39',nope:'n:40',pad1:'n:44'},
 learn:null,inputs:[],status:'',last:''};
function midiSave(){try{localStorage.setItem('midiMap',JSON.stringify(MIDI.map))}catch(e){}}
function midiRows(){return [...document.querySelectorAll('#list .row')]}
function midiStep(d){const rows=midiRows();if(!rows.length)return;let k=rows.findIndex(r=>r.classList.contains('sel'));k=k<0?0:Math.max(0,Math.min(rows.length-1,k+d));
 const i=+rows[k].dataset.i;select(i,'list');rows[k].scrollIntoView({block:'nearest'});stopAll();const b=rows[k].querySelector('[data-play]');if(b)b.click()}
function midiDo(a,k){const i=st.sel;
 if(a==='next')return midiStep(1);if(a==='prev')return midiStep(-1);
 if(a==='play'){if(players.size){stopAll();return}if(i==null){midiStep(0);return}const b=document.querySelector(`#list .row[data-i="${i}"] [data-play]`)||document.querySelector(`[data-play="${i}"]`);if(b)b.click();return}
 if(i==null)return;const s=S[i];
 if(a==='star'){const on=!FAV.has(s[F.path]);toggleFav(s[F.path],s[F.id],lbl(i));toast(on?'★ favourite':'☆ removed');return}
 if(a==='nope'){toggleDislike(s[F.path],s[F.id]);midiStep(1);return}
 if(a==='pad'&&typeof padHit==='function'&&PADS.i!=null&&!$('pads').hidden)padHit(k)}
function midiMsg(e){const [st0,d1,d2]=e.data,type=st0&0xf0;let id=null;
 if(type===0x90&&d2>0)id='n:'+d1;else if(type===0xB0&&d2>=64)id='cc:'+d1;if(!id)return;MIDI.last=id;
 if(MIDI.learn){MIDI.map[MIDI.learn]=id;Object.keys(MIDI.map).forEach(k=>{if(k!==MIDI.learn&&MIDI.map[k]===id)delete MIDI.map[k]});MIDI.learn=null;midiSave();midiPanel();return}
 const a=Object.keys(MIDI.map).find(k=>MIDI.map[k]===id&&k!=='pad1');if(a){midiDo(a);return}
 const p=MIDI.map.pad1;if(p&&p[0]==='n'&&id[0]==='n'){const k=+id.slice(2)-+p.slice(2);if(k>=0&&k<16)midiDo('pad',k)}}
async function midiInit(){if(!navigator.requestMIDIAccess){MIDI.status='this browser has no Web MIDI (use Chrome, Edge or Firefox)';return}
 try{const acc=await navigator.requestMIDIAccess();const hook=()=>{MIDI.inputs=[...acc.inputs.values()];MIDI.inputs.forEach(inp=>inp.onmidimessage=midiMsg);
  MIDI.status=MIDI.inputs.length?MIDI.inputs.map(x=>x.name).join(', '):'no controller connected';midiBtn();if(!$('modal').hidden&&$('midipanel'))midiPanel()};
  acc.onstatechange=hook;hook()}catch(e){MIDI.status='MIDI not allowed: '+e.message}midiBtn()}
function midiBtn(){let b=$('midibtn');if(!b){b=document.createElement('button');b.id='midibtn';b.onclick=()=>{midiPanel();if(!MIDI.inputs.length&&!MIDI.status)midiInit()};$('expbtn').after(b)}
 b.textContent=MIDI.inputs.length?'🎹 '+MIDI.inputs.length:'🎹';b.title='MIDI controller: '+(MIDI.status||'click to connect')}
function midiPanel(){const nm=id=>!id?'—':id[0]==='n'?`note ${id.slice(2)} (${MIDI_NOTES[+id.slice(2)%12]}${Math.floor(+id.slice(2)/12)-1})`:`CC ${id.slice(3)}`;
 // the audio buffer (this Mac's setting, from the next reload): stable gives a heavy mix time to render, low latency makes pads and keys answer quicker
 const buf=(()=>{try{return localStorage.getItem('dcAudioBuf')==='low'?'low':'stable'}catch(e){return 'stable'}})(),bufNow=typeof AUDIO_LOW!=='undefined'&&AUDIO_LOW?'low':'stable';
 modal(`<div id="midipanel"><h2 style="margin:0">🎹 MIDI controller and audio</h2>
 <div class="midibuf" title="the audio buffer: stable (bigger: a heavy mix has time to render, played a little later) or low latency (pads and keys answer quicker). From the next reload"><span>audio buffer</span><span class="seg">${[['stable','🛡 stable'],['low','⚡ low latency']].map(([v,l])=>`<button data-audiobuf="${v}" class="${buf===v?'on':''}" aria-pressed="${buf===v}">${l}</button>`).join('')}</span><span class="sub">${buf!==bufNow?'↻ from the next reload':'from the next reload'}</span></div>
 <div class="sub">${esc(MIDI.status||'connecting…')}</div>
 <div class="sub" style="margin:6px 0">Press <b>learn</b>, then the pad, key or button to use. Buttons that send CC work too (pressed = value ≥ 64).${MIDI.last?` Last received: ${esc(nm(MIDI.last))}.`:''}</div>
 <div style="display:grid;grid-template-columns:1fr auto auto;gap:6px 10px;align-items:center">${MIDI_ACTIONS.map(([k,l])=>`<span>${esc(l)}</span><span class="sub">${esc(nm(MIDI.map[k]))}</span><button data-midilearn="${k}">${MIDI.learn===k?'press it now…':'learn'}</button>`).join('')}</div>
 <div style="margin-top:10px;display:flex;gap:8px"><button id="midireset">reset to defaults</button><button onclick="$('modal').hidden=true">done</button></div></div>`);
 $('midireset').onclick=()=>{MIDI.map={play:'n:36',next:'n:37',prev:'n:38',star:'n:39',nope:'n:40',pad1:'n:44'};midiSave();midiPanel()}}
document.addEventListener('click',e=>{const b=e.target.closest?.('[data-audiobuf]');if(!b)return;const v=b.dataset.audiobuf,now=typeof AUDIO_LOW!=='undefined'&&AUDIO_LOW?'low':'stable';
 try{localStorage.setItem('dcAudioBuf',v)}catch(err){}midiPanel();toast(v===now?`back to the buffer playing now (${v==='low'?'low latency':'stable'})`:`the ${v==='low'?'low latency':'stable'} audio buffer is used once you reload the page`)});
document.addEventListener('click',e=>{const b=e.target.closest('[data-midilearn]');if(!b)return;MIDI.learn=MIDI.learn===b.dataset.midilearn?null:b.dataset.midilearn;midiPanel();if(!MIDI.inputs.length)midiInit()});
midiBtn();if(navigator.requestMIDIAccess&&navigator.permissions)navigator.permissions.query({name:'midi'}).then(r=>{if(r.state==='granted')midiInit()}).catch(()=>{});
// ---------- the tab you were on survives a refresh
{const _rTab=render;render=function(...a){try{localStorage.setItem('dcTab',st.tab)}catch(e){}return _rTab.apply(this,a)};
 let t=null;try{t=localStorage.getItem('dcTab')}catch(e){}
 if(t&&t!=='S'&&/^[A-Z]$/.test(t)&&$('tab'+t))window.CRATE.setTab(t)}
// ---------- playback progress: a thin bar along the now-playing strip, and a playhead over the sample's waveform
// (its row and the sample panel). One animation loop, only while something plays.
{const NS='http://www.w3.org/2000/svg';let raf=0;const marked=new Set();
 const head=svg=>{if(svg._ph)return svg._ph;const W=+svg.getAttribute('width'),H=+svg.getAttribute('height');
  const sh=document.createElementNS(NS,'rect'),ln=document.createElementNS(NS,'rect');sh.setAttribute('class','phs');ln.setAttribute('class','phl');
  sh.setAttribute('height',H);ln.setAttribute('height',H);ln.setAttribute('width',1.5);svg.append(sh,ln);return svg._ph={sh,ln,W}};
 const clear=()=>{marked.forEach(svg=>{if(svg._ph){svg._ph.sh.remove();svg._ph.ln.remove();svg._ph=null}});marked.clear();const b=$('npbar');if(b)b.style.width='0'};
 function tick(){raf=0;let any=false;const seen=new Set();
  players.forEach((a,i)=>{if(typeof i!=='number'||!a||!(a.duration>0)||!isFinite(a.duration))return;any=true;const p=Math.min(1,a.currentTime/a.duration);
   document.querySelectorAll(`.row[data-i="${i}"] svg.wave${st.sel===i?',#detail svg.wave':''}`).forEach(svg=>{const h=head(svg),x=p*h.W;
    h.sh.setAttribute('width',x);h.ln.setAttribute('x',Math.max(0,x-0.75));seen.add(svg);marked.add(svg)});
   if(NP&&NP.i===i){const np=$('np');if(np&&!np.hidden){let b=$('npbar');if(!b){np.insertAdjacentHTML('afterbegin','<div id="npbar"></div>');b=$('npbar')}b.style.width=(p*100).toFixed(2)+'%'}}});
  marked.forEach(svg=>{if(!seen.has(svg)&&svg._ph){svg._ph.sh.remove();svg._ph.ln.remove();svg._ph=null;marked.delete(svg)}});
  if(players.size)raf=requestAnimationFrame(tick);else clear()}  // keeps going while anything plays (length known or not yet)
 const _drawNPp=drawNP;drawNP=function(...a){const r=_drawNPp.apply(this,a);if(!raf)raf=requestAnimationFrame(tick);return r};
 window.CRATE.progressTick=()=>tick()}
// ---------- search: typing from another tab shows the results; a sample's id always finds it, whatever the filters
{  // BYID is the app's live index of sample ids: it also knows samples that arrived after the page loaded
 $('search').addEventListener('input',()=>{if($('search').value.trim()&&!$('sndbtn').classList.contains('on')&&st.tab!=='S'&&st.tab!=='G')window.CRATE.setTab('S')});
 const _fId=filtered;filtered=function(...a){const q=$('search').value.trim().toLowerCase();
  if(!$('sndbtn').classList.contains('on')&&/^[0-9a-z]{6,16}$/.test(q)&&BYID.has(q)&&!GONE.has(BYID.get(q)))return [BYID.get(q)];return _fId.apply(this,a)}}
// ---------- separation grain: a "grainy" tag on rows and in the sample panel (they also rank lower by quality)
{const GR=new Set(D.grainy||[]),TIP='watery, flickering artifacts from stem separation (louder vocals or drums were pulled out of the same frequencies): it ranks lower';
 const _rowG=rowHTML;rowHTML=function(i){const h=_rowG(i);if(!GR.has(i))return h;const a=h.indexOf('<div class="name">'),b=h.indexOf('</div>',a);
  return a<0||b<0?h:h.slice(0,b)+`<span class="tag grainy" title="${TIP}">grainy</span>`+h.slice(b)};
 const _selG=select;select=function(i,from){_selG(i,from);if(!GR.has(i))return;const m=document.querySelector('#detail .meta');
  if(m&&!m.querySelector('.grb'))m.insertAdjacentHTML('afterbegin',`<span class="badge grb" title="${TIP}">grainy</span> `)};
 window.CRATE.GRAINY=GR}
// ---------- where a play came from (crate pick or wildcard, the list under a sort, search, galaxy…), sent with its
// events so the Taste page can show which sources your stars come from: the direct test of the recommendations
{const SRC=new Map(),SORTS={div:'list · diverse',you:'list · for you',vibe:"list · today's vibe",disc:'list · discover',q:'list · best quality',rnd:'list · random'};
 const here=el=>{if(el&&el.closest('#detail'))return 'sample panel (goes well with, edits)';
  if(st.tab==='C'){const k=el&&el.closest('.kit');if(k){const ks=[...document.querySelectorAll('#list .kit')];return ks.indexOf(k)===0?'crate · for you':'crate · wildcards'}return 'crate'}
  if(st.tab==='G')return 'galaxy';if(st.tab==='K')return 'kits';if(st.tab==='F')return 'favourites';if(st.tab==='A')return 'artists';if(st.tab==='Y')return 'scout';
  if(st.tab==='S'){const snd=$('sndbtn')&&$('sndbtn').classList.contains('on');if(snd||(typeof SOUND!=='undefined'&&SOUND))return 'sound search';
   if($('search').value.trim())return 'search';const v=$('sort').value;return SORTS[v]||('list · '+v)}
  return 'tab '+st.tab};
 document.addEventListener('click',e=>{const b=e.target.closest('[data-play]');if(!b)return;const i=+b.dataset.play;if(S[i])SRC.set(S[i][F.path],here(b))},true);
 const _selSrc=select;select=function(i,from){if(S[i]&&!SRC.has(S[i][F.path]))SRC.set(S[i][F.path],here(document.querySelector(`#list .row[data-i="${i}"]`)));return _selSrc(i,from)};  // arrow keys
 const _sendSrc=sendEvent;sendEvent=function(path,type,value,id,ctx){if(!SERVED)return;
  const src=SRC.get(path)||here(null);fetch('api/event',{method:'POST',body:JSON.stringify({path,type,value,id,context:Object.assign({src},ctx||{})})}).catch(()=>{});scheduleRefit()};
 window.CRATE.playSource=p=>SRC.get(p)}
// ---------- alternate takes: samples that are the same thing again in their song (the same drum hit, the same sung
// words, the same chord). A 🔁 tag on rows plays through them; the sample panel lists them; T steps to the next one.
{const TG=new Map();(D.takes||[]).forEach(g=>g.forEach(i=>TG.set(i,g)));
 // the groups also come from the server by sample id, so samples newer than the page file (mined since the last
 // build, arriving while you work) have their takes too; asked again whenever samples have arrived
 let tkN=-1;async function takesRefresh(){if(!SERVED||tkN===S.length)return;const n=S.length;let r;try{r=await (await fetch('api/takes')).json()}catch(e){return}
  tkN=n;TG.clear();(r.groups||[]).forEach(ids=>{const g=ids.map(id=>BYID.get(id)).filter(i=>i!=null);if(g.length>1)g.forEach(i=>TG.set(i,g))});
  if(st.tab==='S'||st.tab==='C'){const m=document.querySelector('main'),y=m?m.scrollTop:0;render();if(m)m.scrollTop=y}}
 takesRefresh();setInterval(takesRefresh,5000);
 const live=i=>(TG.get(i)||[]).filter(j=>S[j]&&!GONE.has(j)&&!TASTE.disliked.has(S[j][F.path]));
 const at=j=>{const t=S[j][F.start]||0;return `${Math.floor(t/60)}:${String(Math.floor(t%60)).padStart(2,'0')}`};
 let seq=0;
 // play every take once, back to back, starting at `from`; stopping (or playing anything else) ends it
 function playTakes(i,from){const g=live(i);if(g.length<2)return;const my=++seq;let k=Math.max(0,g.indexOf(from??g[0]));stopAll();
  const next=()=>{if(my!==seq||k>=g.length)return;const j=g[k++];toggle(j,null,{loop:false});const a=players.get(j);if(!a)return;
   const prev=a.onended;a.onended=()=>{if(prev)prev();if(my===seq)setTimeout(next,160)}};next()}
 const TIP='other takes of this in the same song (the same hit, words or chord again): click to play through them all';
 const _rowT=rowHTML;rowHTML=function(i){const h=_rowT(i),n=live(i).length;if(n<2)return h;const a=h.indexOf('<div class="name">'),b=h.indexOf('</div>',a);
  return a<0||b<0?h:h.slice(0,b)+`<span class="tag takes" data-takes="${i}" title="${TIP}">🔁 ${n} takes</span>`+h.slice(b)};
 document.addEventListener('click',e=>{const t=e.target.closest('[data-takes]');if(t){e.stopPropagation();e.preventDefault();playTakes(+t.dataset.takes);return}
  const all=e.target.closest('#tkall');if(all){e.stopPropagation();playTakes(+all.dataset.i)}},true);
 const _selT=select;select=function(i,from){_selT(i,from);const g=live(i);if(g.length<2)return;const m=document.querySelector('#detail .meta');if(!m||$('tkbox'))return;
  m.insertAdjacentHTML('afterend',`<div class="prov" id="tkbox"><b>🔁 ${g.length} takes</b> <span class="sub">the same thing again in this song</span>
   <button id="tkall" data-i="${i}" title="play every take once, back to back">▶ play all</button> <span class="sub">T: next take</span>
   ${g.map(j=>`<div class="prow${j===i?' cur':''}"><button class="play" data-play="${j}">▶</button><div class="name">@ ${at(j)} · ${S[j][F.dur]}s${S[j][F.cam]?' · '+S[j][F.cam]:''}${(typeof WORDS!=='undefined'&&WORDS[j])?` · <span class="sub">“${esc(String(WORDS[j]).slice(0,40))}”</span>`:''}${j===i?' · <span class="sub">this one</span>':''}</div><div style="display:flex;gap:6px">${star(S[j][F.path],S[j][F.id],lbl(j))}${j===i?'':`<button data-go="${j}" title="open this take">→</button>`}</div></div>`).join('')}</div>`);mark()};
 document.addEventListener('keydown',e=>{if(e.key!=='t'&&e.key!=='T')return;if(e.metaKey||e.ctrlKey||e.altKey)return;const el=document.activeElement;if(el&&/^(INPUT|TEXTAREA|SELECT)$/.test(el.tagName))return;
  if(st.sel==null)return;const g=live(st.sel);if(g.length<2){toast('no other takes of this one');return}e.preventDefault();seq++;
  const j=g[(g.indexOf(st.sel)+1)%g.length];stopAll();select(j,'go');toggle(j,null,{loop:false})});
 window.CRATE.takesOf=live;window.CRATE.playTakes=playTakes}
// ---------- 📸 stem blends: the stem mixer's low-end duck, its snapshots, and the view that plays two of them side by
// side (docs/plans/blend.md). This block comes before the stem mixer's own: that one builds its chains with
// BLEND.mkChain, sets them with BLEND.applyChain, and hands over its own functions with BLEND.init(hooks) before the
// tab is first drawn.
(function () {
  const BL = {};
  BL.MAX_SNAPS = 16;
  BL.BARS = [2, 4, 8, 16];                                                     // a transition's length
  BL.WINS = { all: [0, 1], first: [0, 0.5], second: [0.5, 1], cut: [0.5, 0.5] };  // when in it a layer changes
  BL.STYLES = ['filter', 'xfade'];
  BL.DUCK = { fc: 120, keyLp: 100, smooth: 20, scale: 13, db: 3, max: 12 };
  // At 0.08 RMS the test vocal drops Tops by 3.0 / 12.0 dB. At 12 dB, Other drops about 8 dB near
  // 250 and 500 Hz and less than 1.5 dB at 60 Hz, 4 kHz and 8 kHz. Between phrases both recover.
  BL.VDUCK = { hp: 150, smooth: 6, scale: 18, fc: 10, bands: [250, 500, 1000, 2000, 4000, 8000],
    q: 1.92, bscale: 46, db: 3, max: 12 };
  // A 125 Hz test kick takes 2.1 dB off Other at the default amount. At 12 dB it takes 7.3 dB off in
  // the 16–40 ms window, 12.7 dB during the hit, and 0.1 dB in the 60–100 ms after it ends.
  BL.GDUCK = { smooth: 30, bands: [125, ...BL.VDUCK.bands], q: 1.92, bscale: 12, db: 2, max: 12 };
  BL.DUCKED = { bass: 'lows', tops: 'vocals', other: 'vocals' };
  BL.Q = -3.0103;      // Web Audio's lowpass / highpass Q is in dB: this is Butterworth (no resonance)
  BL.FX_ORDER = ['spatial','harm','eq','duck','dly','rev'];
  BL.fxOrder = order => [...new Set([...(Array.isArray(order)?order:[]).filter(x=>BL.FX_ORDER.includes(x)),...BL.FX_ORDER])];
  BL.fxFields = p => ({...(Array.isArray(p?.eq8)?{eq8:p.eq8.map(b=>({...b}))}:{}),...(Array.isArray(p?.fxOrder)?{fxOrder:BL.fxOrder(p.fxOrder)}:{}),...(BL.rvbClean(p?.rvb)?{rvb:BL.rvbClean(p.rvb)}:{}),...(p?.wob&&typeof p.wob==='object'?{wob:{...p.wob}}:{}),...(BL.tenvOn(p)?{tenv:BL.tenvOf(p)}:{})});   // (rvb: BL.rvbClean, below)
  // Warble (Other tracks, p.wob {on, len, amt}): the loop's speed swung up and down on a sine, one cycle every len bars,
  // amt cents each way at its fastest and slowest; the swing averages out every cycle, so the loop stays on the bar
  BL.WOB = { lens: [0.25, 0.5, 1, 2, 4, 8], len: 1, amt: 25, max: 100 };
  BL.wobOf = p => ({ on: !!p?.wob?.on, len: BL.WOB.lens.includes(+p?.wob?.len) ? +p.wob.len : BL.WOB.len, amt: Math.max(0, Math.min(BL.WOB.max, Math.round(+(p?.wob?.amt ?? BL.WOB.amt)) || 0)) });
  // Transients (stem tracks, p.tenv 0..100, Live's Transient Envelope): each sound fades out after its hit, the
  // sooner the lower; 100 (or none) leaves the loop as it is, 0 leaves clicks on the hits
  BL.tenvOf = p => { const v = p?.tenv == null ? NaN : Math.round(+p.tenv); return Number.isFinite(v) ? Math.max(0, Math.min(100, v)) : 100; };
  BL.tenvOn = p => BL.tenvOf(p) < 100;
  BL.eq8 = p => {
    const gain=p.eq||[0,0,0],hz=BL.eqLowpassHz(gain[2],22050),lp=hz<18000;
    // a track that never had an EQ setting starts flat: a low cut at 20 Hz, six bells at 0 dB, a high cut at 20 kHz, all on
    // (nothing you can hear until a point moves); a track with the old three-band EQ keeps its sound through the legacy bands
    const fresh=!gain.some(v=>v)&&!lp,flat=[{type:'highpass',hz:20,gain:0,q:BL.Q,on:true},...[80,200,500,1200,3000,8000].map(hz=>({type:'peaking',hz,gain:0,q:1,on:true})),{type:'lowpass',hz:20000,gain:0,q:BL.Q,on:true}];
    const legacy=fresh?flat:[{type:'lowshelf',hz:200,gain:gain[0]||0,q:1,on:true},{type:'peaking',hz:1000,gain:gain[1]||0,q:.8,on:true},{type:'highshelf',hz:5000,gain:gain[2]||0,q:1,on:true},...Array.from({length:2},()=>({type:'lowpass',hz:lp?hz:20000,gain:0,q:BL.Q,on:lp})),...[250,2500,10000].map(hz=>({type:'peaking',hz,gain:0,q:1,on:false}))];
    const number=(v,d)=>v==null||typeof v==='string'&&!v.trim()||!['number','string','boolean'].includes(typeof v)||!Number.isFinite(+v)?d:+v;
    return Array.from({length:8},(_,i)=>{
      const raw=p.eq8?.[i],b=Array.isArray(p.eq8)?(raw&&typeof raw==='object'&&!Array.isArray(raw)?raw:{on:false}):legacy[i],type=['peaking','lowshelf','highshelf','lowpass','highpass'].includes(b.type)?b.type:'peaking',pass=type==='lowpass'||type==='highpass';
      return {type,hz:Math.max(20,Math.min(20000,number(b.hz,1000))),gain:Math.max(-15,Math.min(15,number(b.gain,0))),q:Math.max(pass?-12:.1,Math.min(pass?24:18,number(b.q,1))),on:b.on!==false};
    });
  };
  BL.STAGES = 2;       // biquads per filter: 2 = 24 dB / octave
  BL.EDGE = 0.05;      // the share of a filter handoff, at each end, over which the part's gain opens or closes
  BL.clamp01 = x => Math.max(0, Math.min(1, x));

  // ---------------------------------------------------------------- the maths

  // where a layer is (0 = the left snapshot's part, 1 = the right one's) when the master is at m
  BL.layerPos = (m, win) => {
    const [a, b] = BL.WINS[win] || BL.WINS.all;
    return a === b ? (m >= a ? 1 : 0) : BL.clamp01((m - a) / (b - a));
  };

  // a layer at position p: the gains of its outgoing (a) and incoming (b) part, the outgoing part's highpass and
  // the incoming part's lowpass, in Hz. 0 and nyq park a filter: at those cutoffs a biquad passes everything.
  BL.blendAt = (style, p, nyq) => {
    if (p <= 0) return { ga: 1, gb: 0, hp: 0, lp: nyq };
    if (p >= 1) return { ga: 0, gb: 1, hp: 0, lp: nyq };
    if (style === 'xfade') return { ga: Math.cos(p * Math.PI / 2), gb: Math.sin(p * Math.PI / 2), hp: 0, lp: nyq };
    const fc = 20 * Math.pow(1000, p);
    return { ga: Math.min(1, (1 - p) / BL.EDGE), gb: Math.min(1, p / BL.EDGE), hp: fc, lp: fc };
  };

  // ---------------------------------------------------------------- the audio graph

  // a short ramp: unlike setTargetAtTime it ends, so a filter goes back to cheap processing afterwards
  BL.ramp = (param, v, t) => {
    param.cancelScheduledValues(t);
    param.setValueAtTime(param.value, t);
    param.linearRampToValueAtTime(v, t + 0.03);
  };

  // one side of a blend: highpass -> lowpass -> gain
  BL.mkXf = ctx => {
    const mk = (type, f0) => Array.from({ length: BL.STAGES }, () => {
      const f = ctx.createBiquadFilter(); f.type = type; f.frequency.value = f0; f.Q.value = BL.Q; return f;
    });
    const h = mk('highpass', 0), l = mk('lowpass', ctx.sampleRate / 2), g = ctx.createGain(), all = [...h, ...l, g];
    all.forEach((n, i) => { if (i) all[i - 1].connect(n); });
    return { in: all[0], out: g, h, l, g };
  };
  BL.setXf = (x, o, t) => {   // o: {gain, hp, lp}
    x.g.gain.setTargetAtTime(o.gain, t, 0.02);
    x.h.forEach(f => BL.ramp(f.frequency, o.hp, t));
    x.l.forEach(f => BL.ramp(f.frequency, o.lp, t));
  };

  // Rectify, smooth and scale the key, then clamp its level to 0..1.
  const duckEnv = (ctx, input, type, frequency, q, smooth, scale) => {
    const filter = ctx.createBiquadFilter(), rect = ctx.createWaveShaper(),
      ksm = ctx.createBiquadFilter(), ksc = ctx.createGain(), lim = ctx.createWaveShaper();
    filter.type = type; filter.frequency.value = frequency; filter.Q.value = q;
    ksm.type = 'lowpass'; ksm.frequency.value = smooth; ksm.Q.value = -6.0206;   // critically damped
    rect.curve = new Float32Array([1, 0, 1]);   // |x|
    lim.curve = new Float32Array([0, 0, 1]);    // 0..1, and never above 1
    ksc.gain.value = scale;
    input.connect(filter).connect(rect).connect(ksm).connect(ksc).connect(lim);
    return lim;
  };

  BL.duckBus = ctx => {
    const input = ctx.createGain(), { keyLp, smooth, scale } = BL.DUCK;
    return { in: input, env: duckEnv(ctx, input, 'lowpass', keyLp, BL.Q, smooth, scale) };
  };
  BL.vduckBus = ctx => {
    const input = ctx.createGain(), { hp, smooth, scale, bands, q, bscale } = BL.VDUCK;
    return { in: input, env: duckEnv(ctx, input, 'highpass', hp, BL.Q, smooth, scale),
      bands: bands.map(f => duckEnv(ctx, input, 'bandpass', f, q, smooth, bscale)) };
  };
  BL.gduckBus = ctx => {
    const input = ctx.createGain(), { bands, q, smooth, bscale } = BL.GDUCK;
    return { in: input, bands: bands.map(f => duckEnv(ctx, input, 'bandpass', f, q, smooth, bscale)) };
  };

  BL.GLUE = { set: { threshold: -18, knee: 12, ratio: 2, attack: 0.03, release: 0.25 }, fade: 0.01 };
  const MASTER_SET={
   bottom:{type:'highpass',frequency:30,Q:0.707},
   top:{type:'highshelf',frequency:12000,gain:-1.5},
   glue:BL.GLUE.set,
   limiter:{threshold:-3,knee:0,ratio:20,attack:0.001,release:0.1}
  };
  const masterProbes=new Map();
  function masterProbe(set){
   const key=JSON.stringify(set);
   if(masterProbes.has(key))return masterProbes.get(key);
   const rate=48000,amount=0.001,ctx=new OfflineAudioContext(1,rate,rate);
   const tone=new OscillatorNode(ctx,{frequency:1000}),level=new GainNode(ctx,{gain:amount});
   tone.connect(level).connect(new DynamicsCompressorNode(ctx,set)).connect(ctx.destination);
   tone.start();
   const probe=ctx.startRendering().then(buffer=>{
    const data=buffer.getChannelData(0),half=data.length/2;
    let sum=0;
    for(let i=half;i<data.length;i++)sum+=data[i]*data[i];
    return Math.sqrt(sum/half)/(amount/Math.SQRT2);
   });
   masterProbes.set(key,probe);
   return probe;
  }
  async function masterChain(ctx){
   const {bottom,top,glue:glueSet,limiter:limiterSet}=MASTER_SET;
   const [glueMakeup,limiterMakeup]=await Promise.all([masterProbe(glueSet),masterProbe(limiterSet)]);
   // Web Audio takes highpass Q in dB. MASTER_SET stores the linear Q factor.
   const input=new BiquadFilterNode(ctx,{...bottom,Q:20*Math.log10(bottom.Q)});
   const shelf=new BiquadFilterNode(ctx,top),glue=new DynamicsCompressorNode(ctx,glueSet);
   const trim=new GainNode(ctx,{gain:1/glueMakeup}),limiter=new DynamicsCompressorNode(ctx,limiterSet);
   const out=new GainNode(ctx,{gain:1/limiterMakeup});
   input.connect(shelf).connect(glue).connect(trim).connect(limiter).connect(out);
   return {in:input,out,glue};
  }
  const MASTER_LEVEL=0.9;

  // Keep the direct path live during calibration and use the latest switch position for a pending swap.
  BL.mxRoute = MX => {
    const { master, mast } = MX;
    if (!master) return;
    const ctx = master.context, dest = ctx.destination;
    if (!mast) { master.connect(dest); return; }
    const target = () => mast.on && mast.chain ? mast.chain.in : dest;
    if (!mast.routed) {
      mast.routed = dest;
      master.connect(dest);
      masterChain(ctx).then(chain => {
        chain.out.connect(dest);
        mast.chain = chain;
        mast.built++;
        BL.mxRoute(MX);
      }, () => {}); // A failed calibration leaves the direct route live.
      return;
    }
    if (mast.swapping || target() === mast.routed) return;
    mast.swapping = true;
    const gain = master.gain, t = ctx.currentTime, level = gain.value;
    gain.cancelScheduledValues(t);
    gain.setValueAtTime(level, t);
    gain.linearRampToValueAtTime(0, t + 0.01);
    setTimeout(() => {
      const next = target(), now = ctx.currentTime;
      gain.cancelScheduledValues(now);
      gain.setValueAtTime(0, now);
      if (next !== mast.routed) {
        master.disconnect(mast.routed);
        master.connect(next);
        mast.routed = next;
      }
      gain.linearRampToValueAtTime(MASTER_LEVEL, now + 0.01);
      mast.swapping = false;
    }, 15);
  };

  window.CRATE.masterProbe = masterProbe;
  window.CRATE.masterChain = masterChain;

  BL.drumGroup = (ctx, out, probe = masterProbe) => {
    const { set, fade } = BL.GLUE;
    const delay = Math.floor(0.006 * ctx.sampleRate) / ctx.sampleRate;
    const input = ctx.createGain(), comp = new DynamicsCompressorNode(ctx, set),
      wet = new GainNode(ctx, { gain: 0 }), dry = ctx.createGain(),
      hold = new DelayNode(ctx, { delayTime: delay }), rest = new DelayNode(ctx, { delayTime: delay });
    input.connect(comp).connect(wet).connect(out);
    input.connect(hold).connect(dry).connect(out);
    rest.connect(out);
    const g = { in: input, comp, wet, dry, rest, out, on: true };
    let makeup, from = 0, to = 0, start = 0;
    g.set = (on, t = ctx.currentTime) => {
      g.on = on;
      const next = on ? 1 : 0;
      if (!makeup || next === to) return;
      // Pick up an interrupted crossfade at its current position.
      const mix = from + (to - from) * BL.clamp01((t - start) / fade);
      const interrupting = from !== to && t > start && t <= start + fade;
      for (const [param, value, target] of [[wet.gain, mix / makeup, next / makeup], [dry.gain, 1 - mix, 1 - next]]) {
        param.cancelScheduledValues(t);
        if (interrupting) param.linearRampToValueAtTime(value, t);
        else param.setValueAtTime(value, t);
        param.linearRampToValueAtTime(target, t + fade);
      }
      from = mix; to = next; start = t;
    };
    g.ready = Promise.resolve().then(() => probe(set)).then(value => {
      if (Number.isFinite(value) && value > 0) {
        makeup = Math.max(1, value);
        g.set(g.on);
      }
      return g;
    }, () => g);
    return g;
  };

  // the mixer's output and the duck bus, made once (MX.master, MX.bus)
  BL.out = (MX, ctx) => {
    if (!MX.master) {
      MX.master = ctx.createGain(); MX.master.gain.value = MASTER_LEVEL; BL.mxRoute(MX);
      MX.bus = BL.duckBus(ctx);
      MX.bus.v = BL.vduckBus(ctx);
      MX.bus.d = BL.gduckBus(ctx);
      MX.bus.g = BL.drumGroup(ctx, MX.master);
      MX.bus.g.set(MX.glue?.on !== false);
      MX.bus.rev = BL.reverb(ctx, MX.bus.g.rest, MX.reverb);   // every chain made on this bus gets a send to it
    }
    return MX;
  };

  // ---------------------------------------------------------------- reverb
  // One reverb for the whole mixer, as on a desk: each slot sends some of itself to it, so the parts share a space.
  // It is a convolution with an impulse response made here: stereo (left and right are different noise, so it is
  // wide), highs dying away faster than lows (as in a real room), a short pre-delay so the dry sound stays in front,
  // a few early reflections, and a soft onset. Lows are kept out of it (they turn to mud), and the tail is toned down
  // a little. type: room (small, 0.7 s) · plate (dense and bright, 1.8 s) · hall (large, 3.2 s); decay overrides.
  BL.REVERBS = { room: { decay: 0.7, pre: 0.008, bright: 0.75, er: 5 }, plate: { decay: 1.8, pre: 0.012, bright: 0.9, er: 0 },
    hall: { decay: 3.2, pre: 0.028, bright: 0.6, er: 8 } };
  // (one buffer per room, decay, extra pre-delay and sample rate, shared by every convolver that plays it: building a
  // long hall is a few hundred thousand draws, and a track's own reverb should not build what another already has)
  BL.IRS = new Map();
  BL.makeIR = (ctx, type, decay, extra = 0) => {
    const key = [ctx.sampleRate, type, +decay || 0, +extra || 0].join('|'), had = BL.IRS.get(key);
    if (had) { BL.IRS.delete(key); BL.IRS.set(key, had); return had; }
    const buf = BL.buildIR(ctx, type, decay, extra);
    BL.IRS.set(key, buf); if (BL.IRS.size > 12) BL.IRS.delete(BL.IRS.keys().next().value);
    return buf;
  };
  // extra: a track's own pre-delay, ms, on top of the room's (the response starts that much later: silence first)
  BL.buildIR = (ctx, type, decay, extra = 0) => {
    const R = BL.REVERBS[type] || BL.REVERBS.plate, T = Math.max(0.2, Math.min(8, +decay || R.decay)), sr = ctx.sampleRate,
      off = Math.floor(Math.max(0, +extra || 0) * sr / 1000), n0 = Math.ceil((T * 1.25 + R.pre) * sr), n = n0 + off,
      buf = ctx.createBuffer(2, n, sr), pre = Math.floor(R.pre * sr);
    let seed = 1234567;
    const rnd = () => { seed = (seed * 1664525 + 1013904223) >>> 0; return seed / 4294967296; };   // the same room every time
    const gauss = () => { let u = 0; for (let k = 0; k < 4; k++) u += rnd(); return (u - 2) * 1.2; };
    for (let ch = 0; ch < 2; ch++) {
      const d = buf.getChannelData(ch); let lp = 0, lp2 = 0;
      // three bands of noise, each with its own decay: lows ring 15% longer, highs half as long (less for a bright plate)
      const kL = Math.exp(-2 * Math.PI * 350 / sr), kH = Math.exp(-2 * Math.PI * 3500 / sr);
      const tL = T * 1.15, tM = T, tH = T * (0.35 + 0.45 * R.bright), att = Math.floor(0.012 * sr);
      for (let i = pre; i < n0; i++) {
        const t = (i - pre) / sr, x = gauss();
        lp = kL * lp + (1 - kL) * x; lp2 = kH * lp2 + (1 - kH) * x;
        const low = lp, high = x - lp2, mid = lp2 - lp;
        const e = b => Math.pow(10, -3 * t / b);                                   // -60 dB at each band's decay time
        d[off + i] = (low * e(tL) * 1.6 + mid * e(tM) + high * e(tH) * R.bright) * Math.min(1, (i - pre) / att);
      }
      for (let k = 0; k < R.er; k++) {                                              // early reflections: a few discrete echoes
        const at = pre + Math.floor((0.004 + rnd() * 0.05) * sr * (type === 'hall' ? 1.6 : 1));
        if (at < n0) d[off + at] += (rnd() < 0.5 ? -1 : 1) * (0.9 - k * 0.08);
      }
    }
    let e = 0; for (let ch = 0; ch < 2; ch++) { const d = buf.getChannelData(ch); for (let i = 0; i < n; i++) e += d[i] * d[i]; }
    const g = 1 / Math.sqrt(e / 2 + 1e-12);                                         // the same loudness whatever its length
    for (let ch = 0; ch < 2; ch++) { const d = buf.getChannelData(ch); for (let i = 0; i < n; i++) d[i] *= g; }
    return buf;
  };
  BL.reverb = (ctx, out, set) => {
    const inp = ctx.createGain(), hp = ctx.createBiquadFilter(), cv = ctx.createConvolver(), lp = ctx.createBiquadFilter(), wet = ctx.createGain();
    hp.type = 'highpass'; hp.frequency.value = 180; lp.type = 'lowpass'; lp.frequency.value = BL.REV_HC; wet.gain.value = 0.9; cv.normalize = false;
    inp.connect(hp); hp.connect(cv); cv.connect(lp); lp.connect(wet); wet.connect(out);
    const r = { in: inp, cv, out, wet, set: (type, decay, pre = 0) => {
      if (r.buf && r.type === type && r.decay === decay && r.pre === pre) return;
      cv.buffer = r.buf = BL.makeIR(ctx, type, decay, pre); r.type = type; r.decay = decay; r.pre = pre; } };
    r.set((set && set.type) || 'plate', set && set.decay, (set && set.pre) || 0);
    return r;
  };
  // (every chain made on the bus re-reads the mixer's reverb: a track that follows it, all or in part, moves with it)
  BL.setReverb = (MX, type, decay) => { MX.reverb = { type, decay: decay || BL.REVERBS[type].decay }; if (MX.bus && MX.bus.rev) MX.bus.rev.set(type, MX.reverb.decay); MX.bus?.chains?.forEach(c => c.revRoute()); };

  // A track's own reverb (p.rvb, in the Reverb card): any of its room (type), decay (s), pre-delay (ms, added to the
  // room's own) and high cut (Hz, a 12 dB an octave low-pass on what it sends, darker than the reverb's own 9 kHz);
  // what is left unset is the mixer's (type and decay) or nothing (pre-delay 0, no high cut). A room picked without a
  // decay takes that room's own, as the mixer's menu does. Cost: the tracks that send to one setting share one
  // convolver, the mixer's own when they set nothing that changes the response (a high cut alone is a filter on the
  // track's send), so the render pays one more convolver per distinct room, decay and pre-delay, and none for a track
  // that sends nothing. studio.js and digitalcrate/mix/core.py (rvb_clean, rvb_res) keep the same rules.
  BL.REV_HC = 9000;   // Hz: the reverb's own low-pass, and a track's high cut when it has none
  BL.RVB = { decay: [0.3, 6], pre: [0, 200], hc: [1000, BL.REV_HC] };
  BL.rvbClean = v => {
    if (!v || typeof v !== 'object' || Array.isArray(v)) return undefined;
    const num = (x, [lo, hi]) => x == null || x === '' || typeof x === 'boolean' || !Number.isFinite(+x) ? null : Math.max(lo, Math.min(hi, +x)), o = {};
    const d = num(v.decay, BL.RVB.decay), hc = num(v.hc, BL.RVB.hc), pre = num(v.pre, BL.RVB.pre);
    if (d != null) o.decay = Math.round(d * 10) / 10;
    if (hc != null && Math.round(hc) < BL.REV_HC) o.hc = Math.round(hc);
    if (pre != null && Math.round(pre) > 0) o.pre = Math.round(pre);
    if (typeof v.type === 'string' && Object.hasOwn(BL.REVERBS, v.type)) o.type = v.type;
    return Object.keys(o).length ? o : undefined;
  };
  // what a track's reverb is, given the mixer's {type, decay}: {type, decay, pre, hc} (pre 0 and hc REV_HC when unset)
  BL.rvbRes = (v, base) => {
    const r = BL.rvbClean(v) || {}, bt = Object.hasOwn(BL.REVERBS, base?.type) ? base.type : 'plate', type = r.type || bt;
    const decay = r.decay ?? (r.type ? BL.REVERBS[r.type].decay : (+base?.decay || BL.REVERBS[bt].decay));
    return { type, decay: +decay, pre: r.pre || 0, hc: r.hc || BL.REV_HC };
  };
  // the shared reverbs beside the mixer's (bus.revs: one per room, decay and pre-delay some track sends to). Held by
  // the chains that send to it; let go by the last, it is taken out once its tail has rung out.
  BL.revPool = (bus, set) => {
    const key = [set.type, set.decay, set.pre].join('|'), revs = bus.revs || (bus.revs = new Map());
    let r = revs.get(key);
    if (!r) { r = BL.reverb(bus.rev.in.context, bus.rev.out, set); r.pool = key; r.users = 0; revs.set(key, r); }
    return r;
  };
  BL.revHold = (bus, r) => { if (!r?.pool) return; r.users++; clearTimeout(r.dropT); r.dropT = null; };
  BL.revLet = (bus, r) => {
    if (!r?.pool || --r.users > 0) return;
    const ctx = r.in.context, gone = () => { if (r.users > 0) return; r.in.disconnect(); r.wet.disconnect(); bus.revs?.delete(r.pool); };
    if (!(ctx instanceof AudioContext)) return;   // (offline: no timers run alongside; it is all thrown away after)
    clearTimeout(r.dropT); r.dropT = setTimeout(gone, 1000 * (r.decay * 1.25 + r.pre / 1000 + 1));
  };

  BL.HARM = { drive: { gain: 0.35 }, oct: { gain: 1.35, lp: 100, hp: 50, top: 240 } };
  const harmonicsPath = (ctx, kind = 'drive') => {
    if (kind === 'oct') {
      const { lp, hp, top } = BL.HARM.oct;
      const filter = (type, frequency) => {
        const f = ctx.createBiquadFilter(); f.type = type; f.frequency.value = frequency; f.Q.value = BL.Q; return f;
      };
      const shaper = ctx.createWaveShaper(), gain = ctx.createGain();
      shaper.curve = new Float32Array([1, 0, 1]); // full-wave rectification doubles the bass frequency
      gain.gain.value = 0;
      const nodes = [filter('lowpass', lp), filter('lowpass', lp), shaper,
        filter('highpass', hp), filter('highpass', hp), filter('lowpass', top), gain];
      nodes.forEach((node, i) => { if (i) nodes[i - 1].connect(node); });
      return { in: nodes[0], out: gain, nodes };
    }
    const drive = ctx.createGain(), shaper = ctx.createWaveShaper(), hp = ctx.createBiquadFilter(),
      hp2 = ctx.createBiquadFilter(), gain = ctx.createGain(), curve = new Float32Array(1024);
    for (let k = 0; k < curve.length; k++) curve[k] = Math.tanh(3 * (k / 511.5 - 1));
    shaper.curve = curve;
    shaper.oversample = '4x';
    drive.gain.value = 6;
    gain.gain.value = 0;
    hp.type = hp2.type = 'highpass';
    hp.frequency.value = hp2.frequency.value = 110;
    drive.connect(shaper);
    shaper.connect(hp);
    hp.connect(hp2);
    hp2.connect(gain);
    return { in: drive, out: gain, nodes: [drive, shaper, hp, hp2, gain] };
  };
  const harmMeasures = new WeakMap();
  BL.harmMeasure = (buf, kind = 'drive') => {
    let byKind = harmMeasures.get(buf);
    if (!byKind) {
      byKind = new Map();
      harmMeasures.set(buf, byKind);
    }
    if (!byKind.has(kind)) {
      const measure = (async () => {
        const ctx = new OfflineAudioContext(buf.numberOfChannels, buf.length, buf.sampleRate);
        const src = ctx.createBufferSource(), path = harmonicsPath(ctx, kind);
        src.buffer = buf;
        src.connect(path.in);
        path.out.gain.value = BL.HARM[kind].gain;
        path.out.connect(ctx.destination);
        src.start();
        const wet = await ctx.startRendering();
        const dry = [], harm = [];
        for (let ch = 0; ch < buf.numberOfChannels; ch++) {
          dry.push(buf.getChannelData(ch));
          harm.push(wet.getChannelData(ch));
        }
        let dd = 0, hh = 0, dh = 0;
        for (let i = 0; i < buf.length; i++) {
          let d = 0, h = 0;
          for (let ch = 0; ch < dry.length; ch++) {
            d += dry[ch][i];
            h += harm[ch][i];
          }
          dd += d * d;
          hh += h * h;
          dh += d * h;
        }
        return dd ? { r2: hh / dd, c: dh / dd } : { r2: 0, c: 0 };
      })();
      byKind.set(kind, measure.catch(() => null));
    }
    return byKind.get(kind);
  };
  BL.harmKind = p => p.hk === 'oct' ? 'oct' : 'drive';
  BL.harmAmt = p => BL.clamp01(Number(p.harm) || 0);
  BL.harmComp = (p, hc) => {
    if (!hc || p.hup) return 1;
    const a = BL.harmAmt(p);
    const ratio = 1 + 2 * a * hc.c + a * a * hc.r2;
    return ratio > 0 ? 1 / Math.sqrt(ratio) : 1;
  };
  BL.legacyHarmDb = (p, hc) => p.hup ? -20 * Math.log10(BL.harmComp({ harm: p.harm }, hc)) : 0;

  // The high knob's cut past EQ_LP.from dB also rolls the top off: two Butterworth low-passes after the shelf (24 dB an
  // octave, hlp), the cutoff gliding on a log scale from EQ_LP.top Hz there to EQ_LP.hz at -12 (a third of an octave
  // per half dB). The shelf alone made a cut part quieter, not darker. At or above EQ_LP.off Hz the pair is parked at
  // Nyquist, where Web Audio's low-pass is exactly 1: at -6 dB and above the EQ is what it was. (mixfx.eq_lowpass_hz)
  BL.EQ_LP = { from: -6, top: 20000, hz: 1200, off: 18000 };
  BL.eqLowpassHz = (hi, nyq) => {
    const g = Math.max(-12, Number(hi) || 0), { from, top, hz, off } = BL.EQ_LP;
    if (g >= from) return nyq;
    const f = top * Math.pow(hz / top, (from - g) / (from + 12));
    return f >= off ? nyq : Math.min(f, nyq);
  };

  // EQ and the bass duck, then the vocal and drum dips, volume and output. The key taps follow the volume.
  // Harmonics add overtones to help the bass carry on small speakers. The wet paths are the soft clipper (hg) and the octave (hgo),
  // taken before the EQ and added back before it too, so the EQ shapes them with the part: a cut takes the clipper's treble off.
  // (Fed from after the EQ instead, the clipper made new treble from what the cut left: a 440 Hz tone's overtones above
  // 2 kHz were 0.1 dB down at hi -12.)
  BL.mkChain = (ctx, out, bus) => {
    const group = bus.g?.out === out ? bus.g : null, dest = group ? group.rest : out;
    const lo = ctx.createBiquadFilter(), mid = ctx.createBiquadFilter(), hi = ctx.createBiquadFilter(),
      duck = ctx.createBiquadFilter(), dk = ctx.createGain(), vol = ctx.createGain(), key = ctx.createGain(),
      send = ctx.createGain(), dl = ctx.createDelay(2), fb = ctx.createGain(), lp = ctx.createBiquadFilter();
    lo.type = 'lowshelf'; lo.frequency.value = 200; mid.type = 'peaking'; mid.frequency.value = 1000; mid.Q.value = 0.8;
    hi.type = 'highshelf'; hi.frequency.value = 5000; lp.type = 'lowpass'; lp.frequency.value = 4500; fb.gain.value = 0.35;
    duck.type = 'lowshelf'; duck.frequency.value = BL.DUCK.fc; duck.gain.value = 0; dk.gain.value = 0; key.gain.value = 0;
    const { fc, bands, q } = BL.VDUCK, vbus = bus.v, gbus = bus.d;
    const vkey = ctx.createGain(), gkey = ctx.createGain(), vduck = ctx.createBiquadFilter(), vdk = ctx.createGain();
    vduck.type = 'highshelf'; vduck.frequency.value = fc; vdk.gain.value = 0;
    const peak = (frequency, q) => {
      const filter = ctx.createBiquadFilter();
      filter.type = 'peaking'; filter.frequency.value = frequency; filter.Q.value = q;
      return filter;
    };
    const vb = bands.map(f => peak(f, q)), glow = peak(BL.GDUCK.bands[0], BL.GDUCK.q);
    const bandFilters = [glow, ...vb];
    const amount = () => new GainNode(ctx, { gain: 0 });
    const vbk = vb.map(amount), gbk = bandFilters.map(amount);
    const inp = ctx.createGain(), core = ctx.createGain(), harmonics = harmonicsPath(ctx), octave = harmonicsPath(ctx, 'oct');   // (core: after the breath stage, when it has one)
    const hg = harmonics.out, hgo = octave.out;
    const hlp = ctx.createBiquadFilter(), hlp2 = ctx.createBiquadFilter();   // the high knob's low-pass (EQ_LP), parked open
    for (const f of [hlp, hlp2]) { f.type = 'lowpass'; f.frequency.value = ctx.sampleRate / 2; f.Q.value = BL.Q; }
    const vin = vbus || gbus ? ctx.createGain() : vol;
    inp.connect(core); core.connect(lo);   // (a harmonics path is wired in only while it is up: BL.harmWire)
    lo.connect(mid); mid.connect(hi); hi.connect(hlp); hlp.connect(hlp2); hlp2.connect(duck); duck.connect(vin); vol.connect(dest);
    if (vin !== vol) vin.connect(vol);
    if (vbus) vol.connect(vkey);
    if (gbus) vol.connect(gkey);
    send.gain.value = 0;
    // (the delay's loop is wired only while the delay is on, BL.dlyLoop: a loop with a delay in it is rendered every block)
    vol.connect(key); key.connect(bus.in); bus.env.connect(dk);
    const rsend = ctx.createGain(); rsend.gain.value = 0;
    if (bus.rev) vol.connect(rsend);   // (and on to a reverb: c.revRoute, below)
    const c = { in: inp, core, out, dest, group,busRev:bus.rev, grouped: false, lo, mid, hi, hlp, hlp2, duck, dk, key, vol, send, dl, fb, lp, hg, hgo, rsend, ducked: false,
      hin: { drive: harmonics.in, oct: octave.in }, hout: { drive: hg, oct: hgo }, hon: { drive: false, oct: false }, hoff: {}, idle: false, idleT: null, sink: null, live: true,
      dlyOn: false, dlyTimer: null,
      vkey, vduck, vdk, vb, vbk, vducked: false, vbanded: false, gkey, glow, gbk, gbanded: false };
    // (what the volume feeds; with an FX order the delay and reverb are inserts before it, fed from their ports)
    c.vouts = () => [c.dest, key, ...(vbus ? [vkey] : []), ...(gbus ? [gkey] : []), ...(c.ordered ? [] : [...(bus.rev ? [rsend] : []), ...(c.dlyOn ? [send] : [])])];
    const tops = { filters: [vduck], amounts: [vdk], levels: [vbus?.env] };
    if (!vbus) tops.levels = null;
    const voice = { filters: vb, amounts: vbk, levels: vbus?.bands };
    const drums = { filters: bandFilters, amounts: gbk, levels: gbus?.bands };
    const other = gbus ? bandFilters : vb;
    let path = null, vkeyed = false, gkeyed = false;
    const wirePath = (filters, method) => {
      const nodes = [vin, ...(filters || []), c._duckOutput||vol];
      nodes.slice(0, -1).forEach((node, i) => node[method](nodes[i + 1]));
    };
    const wireAmounts = ({ amounts, levels, filters }, method) => amounts.forEach((node, i) => {
      levels[i][method](node);
      node[method](filters[i].gain);
    });
    const setDuck = (bank, flag, db, t, timeConstant) => {
      const on = !!bank.levels && db > 0;
      if (on) bank.amounts.forEach(node => node.gain.setTargetAtTime(-db, t, timeConstant));
      if (on !== c[flag]) wireAmounts(bank, on ? 'connect' : 'disconnect');
      c[flag] = on;
    };
    c.applyDucks = (s, t, timeConstant) => {
      if (vin === vol) return;
      if (vbus && !!s.vkey !== vkeyed) {
        if (s.vkey) vkey.connect(vbus.in); else vkey.disconnect(vbus.in);
        vkeyed = !!s.vkey;
      }
      if (gbus && !!s.gkey !== gkeyed) {
        if (s.gkey) gkey.connect(gbus.in); else gkey.disconnect(gbus.in);
        gkeyed = !!s.gkey;
      }
      setDuck(tops, 'vducked', s.vduck, t, timeConstant);
      setDuck(voice, 'vbanded', s.vband, t, timeConstant);
      setDuck(drums, 'gbanded', s.gband, t, timeConstant);
      const next = c.vducked ? tops.filters : c.vbanded || c.gbanded ? other : null;
      if (next !== path) {
        wirePath(path, 'disconnect');
        wirePath(next, 'connect');
        path = next;
      }
    };
    // Disconnect the shared envelope inputs and the delay feedback loop when a chain is retired.
    c.drop = () => {
      clearTimeout(c.dlyTimer);
      Object.values(c.hoff).forEach(clearTimeout); clearTimeout(c.idleT); c.idleT = null; c.live = false;
      if (c.sink) c.sink.disconnect();
      c.dlyTimer = null;
      c.dlyOn = false;
      bus.env.disconnect(dk);
      if (c.vducked) wireAmounts(tops, 'disconnect');
      if (c.vbanded) wireAmounts(voice, 'disconnect');
      if (c.gbanded) wireAmounts(drums, 'disconnect');
      if (vin !== vol) vin.disconnect();
      if (c._br && window.BREATH) window.BREATH.detach(c);
      [inp, core, ...harmonics.nodes, ...octave.nodes, lo, mid, hi, hlp, hlp2, duck, dk, vol, key, send, c.dl, fb, lp, rsend,
        vkey, vduck, vdk, ...vb, ...vbk, gkey, glow, ...gbk]
        .forEach(n => n.disconnect());
      c.vducked = c.vbanded = c.gbanded = false; c.hon = { drive: false, oct: false };
    };
    let links=[],eqInput=lo,eqOutput=hlp2;
    const disconnect=(a,b)=>{try{a.disconnect(b)}catch(e){}};
    // where the reverb send goes: with an FX order, the chain's own reverb (set to the track's reverb or the mixer's);
    // else the mixer's, or the shared one for the track's own room, decay and pre-delay (BL.revPool) while it sends
    // anything; its high cut, when it has one, a low-pass on the way (c.rvb: the track's settings, c.rvSend: it sends)
    c.rvb=null;c.rvSend=false;c.revTo=null;c.hcOn=false;c.hcf=null;
    c.revRoute=()=>{
      const base=c.busRev?{type:c.busRev.type,decay:c.busRev.decay}:null,def=BL.rvbRes(null,base),own=c.rvSend&&c.rvb?BL.rvbRes(c.rvb,base):null;
      let to=null;
      if(c.ordered){to=c.orderedRev;const w=own||def;to.set(w.type,w.decay,w.pre)}
      else if(bus.rev)to=own&&(own.type!==def.type||own.decay!==def.decay||own.pre!==def.pre)?BL.revPool(bus,own):bus.rev;
      const want=!!own&&own.hc<BL.REV_HC;
      if(want){if(!c.hcf){c.hcf=ctx.createBiquadFilter();c.hcf.type='lowpass';c.hcf.Q.value=BL.Q}
        if(c.hcOn)c.hcf.frequency.setTargetAtTime(own.hc,ctx.currentTime,.02);else c.hcf.frequency.value=own.hc}
      if(to===c.revTo&&want===c.hcOn)return;
      if(c.revTo){if(c.hcOn){disconnect(rsend,c.hcf);disconnect(c.hcf,c.revTo.in)}else disconnect(rsend,c.revTo.in);BL.revLet(bus,c.revTo)}
      if(to){if(want){rsend.connect(c.hcf);c.hcf.connect(to.in)}else rsend.connect(to.in);BL.revHold(bus,to)}
      c.revTo=to;c.hcOn=want;
    };
    (bus.chains||(bus.chains=new Set())).add(c);c.revRoute();
    // (an idle chain's input stays on its sink: BL.idleWire wires it to c.head, the first stage, when it wakes)
    const link=(a,b)=>{if(a===inp)c.head=b;if(!(a===inp&&c.idle))a.connect(b);links.push([a,b])};
    // the dry core and the harmonics paths wired in now (BL.harmWire), and where they go: the EQ, or the harmonics port
    const harmOuts=()=>[core,...['drive','oct'].filter(k=>c.hon[k]).map(k=>c.hout[k])];
    c.hdest=()=>c.ordered?c.ports.harmOut:eqInput;
    const clearLinks=()=>{links.forEach(([a,b])=>disconnect(a,b));links=[]};
    const makePorts=()=>{
      if(c.ports)return c.ports;
      const port=()=>ctx.createGain();
      const P=c.ports={spIn:port(),spOut:port(),harmOut:port(),duckOut:port(),delayIn:port(),delayOut:port(),revIn:port(),revOut:port()};
      P.spIn.connect(P.spOut);P.delayIn.connect(P.delayOut);P.revIn.connect(P.revOut);
      c.orderedRev=BL.reverb(ctx,P.revOut,bus.rev?{type:bus.rev.type,decay:bus.rev.decay}:null);
      return P;
    };
    c.setEq8 = (bands,t) => {
      const want=!!bands;
      if(want&&!c.eq8){c.eq8=Array.from({length:8},()=>ctx.createBiquadFilter());c.eq8.slice(0,-1).forEach((f,i)=>f.connect(c.eq8[i+1]))}
      if(want)c.eq8.forEach((f,i)=>{const b=bands[i];f.type=b.on?b.type:'peaking';f.frequency.setTargetAtTime(Math.min(ctx.sampleRate/2,b.hz),t,.02);f.gain.setTargetAtTime(b.on?b.gain:0,t,.02);f.Q.setTargetAtTime(b.on?b.q:1,t,.02)});
      const input=want?c.eq8[0]:lo,output=want?c.eq8[7]:hlp2;
      if(input===eqInput)return;
      if(!c.ordered){harmOuts().forEach(n=>{disconnect(n,eqInput);n.connect(input)});disconnect(eqOutput,duck);output.connect(duck)}
      eqInput=input;eqOutput=output;
      if(c.ordered)c.setOrder(c.ordered,true);
    };
    c.setOrder = (order,force=false) => {
      const next=Array.isArray(order)?BL.fxOrder(order):null;
      if(!force&&JSON.stringify(next)===JSON.stringify(c.ordered||null))return;
      const P=makePorts(),was=!!c.ordered;
      clearLinks();clearTimeout(c.dlyTimer);c.dlyTimer=null;
      disconnect(was?P.delayIn:vol,send);disconnect(lp,was?P.delayOut:c.dest);c.dlyOn=false;BL.dlyLoop(c,false);
      if(!was&&next){
        harmOuts().forEach(n=>disconnect(n,eqInput));disconnect(eqOutput,duck);if(vin===vol)disconnect(duck,vin);
        if(vin!==vol){wirePath(path,'disconnect');c._duckOutput=P.duckOut;wirePath(path,'connect')}else duck.connect(P.duckOut);
        harmOuts().forEach(n=>n.connect(P.harmOut));
        disconnect(vol,rsend);P.revIn.connect(rsend);
        if(c._br){disconnect(inp,c._br.in);disconnect(c._br.out,core);disconnect(P.spIn,P.spOut);P.spIn.connect(c._br.in);c._br.out.connect(P.spOut)}else disconnect(inp,core);
      }
      if(was&&!next){
        harmOuts().forEach(n=>{disconnect(n,P.harmOut);n.connect(eqInput)});eqOutput.connect(duck);if(vin===vol)duck.connect(vin);
        if(vin!==vol){wirePath(path,'disconnect');c._duckOutput=null;wirePath(path,'connect')}else disconnect(duck,P.duckOut);
        disconnect(P.revIn,rsend);if(!c.idle)vol.connect(rsend);
        if(c._br){disconnect(P.spIn,c._br.in);disconnect(c._br.out,P.spOut);P.spIn.connect(P.spOut);if(!c.idle)inp.connect(c._br.in);c._br.out.connect(core)}else if(!c.idle)inp.connect(core);
        c.head=null;
      }
      c.ordered=next;c.revRoute();
      if(next){
        const stages={spatial:[P.spIn,P.spOut],harm:[core,P.harmOut],eq:[eqInput,eqOutput],duck:[duck,P.duckOut],dly:[P.delayIn,P.delayOut],rev:[P.revIn,P.revOut]};
        let from=inp;for(const key of next){const [a,b]=stages[key];link(from,a);from=b}link(from,vol);
      }
    };
    const drop=c.drop;c.drop=()=>{drop();clearLinks();if(c.revTo)BL.revLet(bus,c.revTo);c.revTo=null;c.hcf?.disconnect();bus.chains?.delete(c);c.eq8?.forEach(n=>n.disconnect());if(c.ports)Object.values(c.ports).forEach(n=>n.disconnect());c.orderedRev?.in.disconnect()};
    return c;
  };

  // s: {gain (linear), eq: [lo, mid, hi] dB, send, delay (s), key (feeds the bus), duck (dB taken off the lows, 0 = off)}
  BL.applyChain = (c, s, t) => {
    const T = 0.02, oct = s.hk === 'oct', harm = s.harm || 0;
    c.rvb=BL.rvbClean(s.rvb)||null;c.rvSend=(s.rev||0)>0;
    c.setEq8(s.eq8,t);c.setOrder(s.fxOrder);c.revRoute();
    BL.idleWire(c, s.gain > 0, t);
    if (c.group && !!s.grouped !== c.grouped) {
      const dest = s.grouped ? c.group.in : c.group.rest;
      for (const node of [...(c.idle ? [] : [c.vol]), ...(c.dlyOn && !c.ordered ? [c.lp] : [])]) {   // (an idle chain's volume feeds nothing)
        node.disconnect(c.dest);
        node.connect(dest);
      }
      c.dest = dest;
      c.grouped = !!s.grouped;
    }
    c.vol.gain.setTargetAtTime(s.gain, t, T);
    c.lo.gain.setTargetAtTime(s.eq[0], t, T); c.mid.gain.setTargetAtTime(s.eq[1], t, T); c.hi.gain.setTargetAtTime(s.eq[2], t, T);
    const lpHz = BL.eqLowpassHz(s.eq[2], c.hlp.context.sampleRate / 2);
    c.hlp.frequency.setTargetAtTime(lpHz, t, T); c.hlp2.frequency.setTargetAtTime(lpHz, t, T);
    c.send.gain.setTargetAtTime(s.send, t, T); c.dl.delayTime.setTargetAtTime(Math.min(1.9, s.delay), t, T);
    if (s.send > 0) {
      if (c.dlyTimer !== null) { clearTimeout(c.dlyTimer); c.dlyTimer = null; }
      // (in an FX order the delay is an insert: its port feeds it, before the volume; else the volume does, unless idle)
      if (!c.dlyOn) { BL.dlyLoop(c, true, Math.min(1.9, s.delay)); if (c.ordered) c.ports.delayIn.connect(c.send); else if (!c.idle) c.vol.connect(c.send); c.lp.connect(c.ordered ? c.ports.delayOut : c.dest); c.dlyOn = true; }
    } else if (c.dlyOn && c.dlyTimer === null) {
      c.dlyTimer = setTimeout(() => {
        try { if (c.ordered) c.ports.delayIn.disconnect(c.send); else if (!c.idle) c.vol.disconnect(c.send); } catch (e) {}
        try { c.lp.disconnect(c.ordered ? c.ports.delayOut : c.dest); } catch (e) {}
        BL.dlyLoop(c, false);
        c.dlyOn = false;
        c.dlyTimer = null;
      }, 4000);
    }
    c.fb.gain.setTargetAtTime(s.fb ?? 0.35, t, T);
    c.hg.gain.setTargetAtTime(oct ? 0 : BL.HARM.drive.gain * harm, t, T);
    c.hgo.gain.setTargetAtTime(oct ? BL.HARM.oct.gain * harm : 0, t, T);
    BL.harmWire(c, 'drive', !oct && harm > 0); BL.harmWire(c, 'oct', oct && harm > 0);
    c.rsend.gain.setTargetAtTime(s.rev || 0, t, T);
    c.key.gain.setTargetAtTime(s.key ? 1 : 0, t, T);
    c.dk.gain.setTargetAtTime(-s.duck, t, T);
    const want = s.duck > 0;
    if (want !== c.ducked) { if (want) c.dk.connect(c.duck.gain); else c.dk.disconnect(c.duck.gain); c.ducked = want; }
    c.applyDucks(s, t, T);
  };

  // A harmonics path (a 4x oversampled shaper and its filters) costs as much as the rest of the chain: it is wired in
  // only while its gain is up, and once that has glided to 0 (silent, it adds exactly nothing) it is taken out again
  // (left in, fed silence, its nodes would still be visited every block)
  BL.harmWire = (c, kind, on) => {
    if (on) { clearTimeout(c.hoff[kind]); c.hoff[kind] = null; if (!c.hon[kind]) { c.core.connect(c.hin[kind]); c.hout[kind].connect(c.hdest()); c.hon[kind] = true; } return; }
    if (c.hon[kind] && !c.hoff[kind]) c.hoff[kind] = setTimeout(() => { c.hoff[kind] = null; try { c.core.disconnect(c.hin[kind]); c.hout[kind].disconnect(c.hdest()); } catch (e) { } c.hon[kind] = false; }, 500);
  };

  // The delay's feedback loop, wired only while the delay is on: a loop with a delay in it is rendered every block
  // whether it is heard or not. Off, it is taken apart once the delay has rung out (4 s after its send went to 0, its
  // output already cut); on again, a new delay line, empty (not what was left in the old one), at its time.
  BL.dlyLoop = (c, on, time) => {
    if (on === !!c.loop) return;
    if (on) {
      const dl = c.dl = c.lp.context.createDelay(2); dl.delayTime.value = time || 0;
      c.send.connect(dl); dl.connect(c.lp); c.lp.connect(c.fb); c.fb.connect(dl);
    } else for (const f of [() => c.send.disconnect(c.dl), () => c.lp.disconnect(c.fb), () => c.fb.disconnect(), () => c.dl.disconnect()]) try { f(); } catch (e) { }
    c.loop = on;
  };

  // A muted chain (its volume at 0: nothing of it reaches the mix or a send, all of them after the volume) idles: once
  // the volume has glided to nothing, its input feeds a silent sink and its volume feeds nothing, so its breath stage,
  // hall, EQ and the rest drop out of the render (a node merely silent still costs its visit each block; a big mix
  // has hundreds). Its source plays on through the sink, in time; a delay already ringing rings out. Unmuted, it is
  // all wired back as the volume starts to rise from 0 (no click; a hall goes on from the tail it had when it went
  // idle). Only on a live context: offline, no timers run alongside.
  BL.feed = c => c.ordered ? c.head : c._br ? c._br.in : c.core;   // (in an FX order, its first stage)
  BL.idleWire = (c, on, t) => {
    const ctx = c.in.context;
    if (!(ctx instanceof AudioContext)) return;
    if (on) {
      clearTimeout(c.idleT); c.idleT = null;
      if (!c.idle) return;
      c.idle = false; try { c.in.disconnect(c.sink); } catch (e) { }
      c.in.connect(BL.feed(c)); c.vouts().forEach(n => c.vol.connect(n));
      return;
    }
    if (c.idle || c.idleT) return;
    c.idleT = setTimeout(() => {
      c.idleT = null; if (c.idle || !c.live) return;
      if (!c.sink) { c.sink = ctx.createGain(); c.sink.gain.value = 0; c.sink.connect(ctx.destination); }
      c.idle = true; try { c.in.disconnect(BL.feed(c)); } catch (e) { }
      c.in.connect(c.sink); c.vol.disconnect();
    }, 1000 * Math.max(0, t - ctx.currentTime) + 500);
  };

  // a part's mix settings as applyChain takes them. stem: what its slot plays.
  // o: {on (audible: not muted, not soloed out), fx, bar (seconds), hc (measure for the part's harmonics kind),
  // DT (note value -> share of a bar), duck: {on, db, ddb} | undefined}
  BL.duckDb = d => d && d.db != null ? Math.max(0, Math.min(BL.DUCK.max, +d.db)) : BL.DUCK.db;
  BL.gduckDb = d => d?.ddb != null ? Math.max(0, Math.min(BL.GDUCK.max, +d.ddb)) : BL.GDUCK.db;
  BL.mixOf = (p, stem, o) => ({
    ...(p.fxOrder?{fxOrder:BL.fxOrder(p.fxOrder)}:{}),...(p.eq8?{eq8:BL.eq8(p).map(b=>({...b,on:b.on&&o.fx&&p.eqOn!==false}))}:{}),...(BL.rvbClean(p.rvb)?{rvb:BL.rvbClean(p.rvb)}:{}),
    gain: o.on ? Math.pow(10, (p.db || 0) / 20) * (o.fx ? BL.harmComp(p, o.hc) : 1) : 0,
    eq: o.fx && p.eqOn !== false ? (p.eq || [0, 0, 0]) : [0, 0, 0],
    send: o.fx && p.dlyOn !== false ? (p.dly || 0) : 0,
    fb: p.fb ?? 0.35,
    harm: o.fx ? BL.harmAmt(p) : 0,
    hk: BL.harmKind(p),
    rev: o.fx && p.revOn !== false ? (p.rev || 0) : 0,
    delay: o.bar * (o.DT[p.dt || '1/8'] || 1 / 8),
    grouped: stem === 'drums' || stem === 'tops' || stem === 'rack' || stem === 'skip',
    gkey: stem === 'drums' || stem === 'tops',
    key: stem === 'drums',
    duck: stem === 'bass' && !(o.duck && o.duck.on === false) ? BL.duckDb(o.duck) : 0,
    vkey: stem === 'vocals',
    vduck: stem === 'tops' && o.duck?.on !== false ? BL.duckDb(o.duck) : 0,
    vband: stem === 'other' && o.duck?.on !== false ? BL.duckDb(o.duck) : 0,
    gband: stem === 'other' && o.duck?.on !== false ? BL.gduckDb(o.duck) : 0,
  });

  // ---------------------------------------------------------------- saved state

  // trans[i] sits between snaps[i] and snaps[i + 1]: keep one per neighbouring pair, each well-formed
  BL.fixTrans = MX => {
    const n = Math.max(0, MX.snaps.length - 1);
    MX.trans = Array.from({ length: n }, (_, i) => {
      const t = MX.trans[i] || {};
      return { bars: BL.BARS.includes(t.bars) ? t.bars : 8, layers: t.layers && typeof t.layers === 'object' ? t.layers : {} };
    });
  };
  // auto's hold in the play strip: how many bars each snapshot is held before its transition (saved with the mix)
  BL.HOLDS = [4, 8, 16];
  BL.holdOf = x => BL.HOLDS.includes(+x) ? +x : 8;
  // saved state -> MX: the duck settings, the snapshots, their transitions and auto's hold (older saves have none of them)
  BL.adopt = (MX, sv) => {
    sv = sv || {};
    MX.autoHold = BL.holdOf(sv.autoHold);
    MX.duck = sv.duck && typeof sv.duck === 'object' ? sv.duck : {};
    MX.snaps = Array.isArray(sv.snaps) ? sv.snaps.slice(0, BL.MAX_SNAPS) : [];
    MX.trans = Array.isArray(sv.trans) ? sv.trans : [];
    BL.fixTrans(MX);
    MX.snapSel = null;
  };

  // ---------------------------------------------------------------- the mixer's side: the duck control

  let H = null;   // the mixer's own functions (studio.js): {MX, STEMS, ICON, PITCHED, DT, MAXT, role, state, save, mixNow, draw, sync, play, apply, ev, barLenM}
  BL.duckOf = id => H.MX.duck[id] || (H.MX.duck[id] = { on: true, db: BL.DUCK.db });
  // ---------------------------------------------------------------- snapshots

  // a snapshot's letter, A to P (one per place, MAX_SNAPS of them)
  BL.letter = i => String.fromCharCode(65 + i);
  BL.LETTERS = Array.from({ length: BL.MAX_SNAPS }, (_, i) => BL.letter(i)).join('');
  // its name, when it has one (double-click its chip, or ✎ rename): saved with it as `name`, none when cleared
  BL.NAME_MAX = 24;
  BL.nameOf = s => s && typeof s.name === 'string' ? s.name.trim().slice(0, BL.NAME_MAX) : '';
  // how a snapshot is called in words (toasts, tooltips): its letter, and its name when it has one
  BL.said = i => { const nm = BL.nameOf(H.MX.snaps[i]); return nm ? `${BL.LETTERS[i]} “${nm}”` : BL.LETTERS[i]; };
  // its short label (the play strip, the Live set's scenes and locators): its name when it has one, else its letter
  BL.short = i => BL.nameOf(H.MX.snaps[i]) || BL.LETTERS[i];
  // the mixer as it is now, written into snapshot i: it keeps its name
  BL.writeSnap = i => { const MX = H.MX, nm = BL.nameOf(MX.snaps[i]), s = BL.snapNow(); if (nm) s.name = nm; MX.snaps[i] = s; };
  // renaming: {i, v} while a chip's name is being typed (kept across redraws)
  BL.ren = null;
  BL.renStart = i => {
    const MX = H.MX; if (!MX.snaps[i]) return;
    if (PB.on) { toast('close the play strip to rename a snapshot'); return; }
    BL.ren = { i, v: BL.nameOf(MX.snaps[i]) }; H.draw();
    const x = document.getElementById('snname'); if (x) { x.focus(); x.select(); }
  };
  BL.rename = (i, v) => {
    const MX = H.MX, s = MX.snaps[i]; BL.ren = null;
    if (s) { const nm = String(v || '').trim().slice(0, BL.NAME_MAX); if (nm) s.name = nm; else delete s.name; H.save(); }
    H.draw();
  };
  // the kinds of track, in the order the strip lists them, and their names there
  BL.KINDS = ['rack', 'skip', 'drums', 'tops', 'bass', 'other', 'vocals', 'vox', 'oneshot', 'pad'];
  BL.KINDNAME = { rack: 'rack', skip: 'step slicer', drums: 'drums', tops: 'tops', bass: 'bass', other: 'other', vocals: 'vocals', vox: 'vox', oneshot: 'one-shot', pad: 'pad' };
  BL.STEMVAR = { skip: '--PERC', drums: '--PERC', tops: '--MEL', bass: '--BASS', vocals: '--VOX', other: '--KEYS', pad: '--PAD', rack: '--PERC', oneshot: '--VOX', vox: '--VOX' };
  const copy = x => JSON.parse(JSON.stringify(x));

  // a part that sounds: there, holding a song (or a drum rack with something to play), not muted
  // a drum rack (a kit of pads with a step grid, no song part): it plays when a pad has a sample and steps and isn't muted
  BL.isRack = p => !!p && p.track == null && Array.isArray(p.pads);
  // a Step Slicer (drum layers and a step sequence hopping between them, no song part): it plays when a step holds a loop
  BL.isSkip = p => !!p && p.track == null && Array.isArray(p.loops);
  BL.skipPlays = p => BL.isSkip(p) && (p.seq || []).some(j => j >= 0 && j < p.loops.length && !!p.loops[j]);
  BL.skipSig = p => JSON.stringify([p.from || 'drums', p.n || 1, p.res || 16, (p.loops || []).map(l => [l.track, l.bar0, l.k || 1, l.semis || 0, ...(l.order ? [l.order] : []), ]), p.seq || [], ...(p.from === 'vocals' && p.pitch ? [['pitch', p.pitch, p.pseed || 1, p.formant || 'keep']] : [])]);
  BL.rackPlays = p => BL.isRack(p) && p.pads.some(x => x && x.sample && (x.steps || []).length && !x.mute);
  // what a rack plays (the pattern, its pads and their settings, swing and humanize): the same means the same loop
  BL.rackSig = p => JSON.stringify([p.n || 1, p.every || 1, p.swing || 0, p.human || 0, p.seed || 1,
    p.pads.map(x => [x.sample, x.steps || [], x.vel || {}, x.db || 0, !!x.mute, ...BL.rackMore(x)])]);
  // a one-shot, vocal one-shot or pad track (a library sample on a step pattern, no song part): it plays when it has steps
  BL.isShot = p => !!p && p.track == null && !Array.isArray(p.pads) && !!p.sample;
  BL.shotPlays = p => BL.isShot(p) && (p.steps || []).length > 0;
  BL.audible = p => !!p && p.mute !== true && (p.track != null || BL.rackPlays(p) || BL.shotPlays(p) || BL.skipPlays(p));
  // the same audio: volume, EQ, delay and lock do not count. A one-shot track is the same only when all it sets is
  // (its pattern, piece, pitch and pitch areas, and its level and effects too: any of them is a transition)
  BL.sameAudio = (a, b) => BL.isShot(a) || BL.isShot(b) ? BL.audible(a) && BL.audible(b) && BL.isShot(a) && BL.isShot(b) &&
    a.stem === b.stem && BL.partSig(a) === BL.partSig(b) :
    BL.isSkip(a) || BL.isSkip(b) ? BL.audible(a) && BL.audible(b) && BL.isSkip(a) && BL.isSkip(b) && BL.skipSig(a) === BL.skipSig(b) :
    BL.isRack(a) || BL.isRack(b) ? BL.audible(a) && BL.audible(b) && BL.isRack(a) && BL.isRack(b) && BL.rackSig(a) === BL.rackSig(b) :
    BL.audible(a) && BL.audible(b) && a.stem === b.stem && a.track === b.track &&
    a.bar0 === b.bar0 && a.n === b.n && (a.k || 1) === (b.k || 1) && !!a.legacyLoop === !!b.legacyLoop &&
    (a.cond || 0) === (b.cond || 0) && TRACKS.tuneSig(a) === TRACKS.tuneSig(b) && TRACKS.semis(a.off || 0, a) === TRACKS.semis(b.off || 0, b) &&
    JSON.stringify(a.cut || null) === JSON.stringify(b.cut || null) && (a.xf || 0) === (b.xf || 0) &&
    TRACKS.prKey(a.pr) === TRACKS.prKey(b.pr) && (a.fadein || 0) === (b.fadein || 0) && (a.fadeout || 0) === (b.fadeout || 0) && !!a.back === !!b.back && BL.tenvOf(a) === BL.tenvOf(b);

  // one row per slot of two snapshots: [{id, stem, a, b, kind}], kind one of same, change, enter, exit, empty
  BL.diffSnaps = (A, B) => {
    const ids = [...(A.order || [])];
    (B.order || []).forEach(id => { if (!ids.includes(id)) ids.push(id); });
    return ids.map(id => {
      const pa = (A.slots || {})[id], pb = (B.slots || {})[id];
      const a = BL.audible(pa) ? pa : null, b = BL.audible(pb) ? pb : null;
      const kind = a && b ? (BL.sameAudio(a, b) ? 'same' : 'change') : b ? 'enter' : a ? 'exit' : 'empty';
      const stem = (b && b.stem) || (a && a.stem) || (B.roles || {})[id] || (A.roles || {})[id] || id;
      return { id, stem, a, b, kind, name: BL.tname(id, '') };
    });
  };

  // what differs from snapshot A to B, by kind of track in BL.KINDS order: kinds [{stem, n}] (every track that
  // changed, came in or went out) and lines for a tooltip ("new: pad · gone: vox 2 · changed: one-shot 12")
  BL.snapSummary = (A, B) => {
    const rows = BL.diffSnaps(A || {}, B || {}).filter(r => r.kind !== 'same' && r.kind !== 'empty');
    const rank = st => { const i = BL.KINDS.indexOf(st); return i < 0 ? BL.KINDS.length : i; };
    const group = rs => {
      const m = new Map();
      rs.forEach(r => { const key = r.name ? 'n:' + r.name : 's:' + r.stem, e = m.get(key) || { stem: r.stem, n: 0, ...(r.name ? { name: r.name } : {}) }; e.n++; m.set(key, e); });
      return [...m.values()].sort((a, b) => rank(a.stem) - rank(b.stem) || String(a.name || a.stem).localeCompare(String(b.name || b.stem)));
    };
    const say = g => g.map(k => `${k.name || BL.KINDNAME[k.stem] || k.stem}${k.n > 1 ? ' ' + k.n : ''}`).join(', ');
    const lines = [['new', 'enter'], ['gone', 'exit'], ['changed', 'change']]
      .map(([w, kind]) => { const g = group(rows.filter(r => r.kind === kind)); return g.length ? `${w}: ${say(g)}` : ''; }).filter(Boolean);
    return { kinds: group(rows), lines };
  };

  // the mixer as it is now, in the shape save() writes
  BL.snapNow = () => {
    const sv = H.mixNow();  // (copied through JSON: a snapshot must not share arrays with the live mixer)
    return JSON.parse(JSON.stringify({ order: sv.order || [], roles: sv.roles || {}, slots: sv.slots || {}, duck: sv.duck || {} }));
  };

  // a rack pad's settings past the first ones (only those set: a rack from before them compares the same)
  BL.rackMore = x => ['label', 'flam', 'tune', 'start', 'end', 'decay', 'choke', 'takes', 'pins', 'order', 'seed']
    .filter(k => x[k] != null && x[k] !== '' && x[k] !== 0 && !(typeof x[k] === 'object' && !Object.keys(x[k]).length)).map(k => [k, x[k]]);
  // has the mixer moved on from the selected snapshot? (what you set: parts, bars, pitch, volume, mute, EQ, delay, duck)
  BL.snapSig = s => JSON.stringify([(s.order || []).map(id => {
    const p = (s.slots || {})[id];
    return [(s.roles || {})[id] || id, BL.partSig(p, true)];
  }), BL.duckSig(s)]);
  // one slot's part, as snapSig counts it (raw: as an array, for snapSig; else as text)
  BL.partSig = (p, raw) => {
    const x = p && (p.track != null || p.sample || p.pads || p.loops) ?
      [p.track, p.sample || (p.pads ? ['rack', p.pads.map(x => [x.sample, x.steps, x.vel || {}, x.db || 0, !!x.mute, ...BL.rackMore(x)]), ...(p.swing || p.human ? ['groove', p.swing || 0, p.human || 0, p.seed || 1] : [])] : p.loops ? ['skip', BL.skipSig(p)] : undefined), p.steps, p.every, p.trim || null, p.warp || 0, p.fin || 0, p.fout || 0, p.bar0, p.n, p.k || 1, p.off || 0, p.ct || 0, p.db || 0, !!p.mute,
        p.eq || [0, 0, 0], p.dly || 0, p.dt || '1/8', p.fb ?? 0.35, p.eqOn !== false, p.dlyOn !== false,
        p.rev || 0, p.revOn !== false, BL.harmAmt(p), !!p.legacyLoop, ...(p.eq8?['eq8',p.eq8]:[]),...(p.fxOrder?['fxOrder',p.fxOrder]:[]), ...(BL.rvbClean(p.rvb) ? ['rvb', BL.rvbClean(p.rvb)] : []), ...(p.cond ? [p.cond] : []), ...(TRACKS.tuneOn(p) ? ['tune', TRACKS.tuneSig(p)] : []), ...(p.hk === 'oct' ? ['oct'] : []),
        ...(p.back || p.hold || (p.gate && Object.keys(p.gate).length) ? ['shot', !!p.back, p.gate || {}, !!p.hold] : []),
        ...(p.cut && p.cut.length ? ['cut', p.cut, p.xf || 0] : []), ...(p.pr && p.pr.length ? ['pr', p.pr] : []),
        ...(p.fadein || p.fadeout ? ['fade', p.fadein || 0, p.fadeout || 0] : []), ...(p.alignOff ? ['alignOff'] : []),
        ...(BL.tenvOn(p) ? ['tenv', BL.tenvOf(p)] : []), ...(p.wob?.on ? ['wob', BL.wobOf(p).len, BL.wobOf(p).amt] : [])] : null;
    return raw ? x : JSON.stringify(x);
  };
  // Include the default setting for tracks that have never had their Duck control touched.
  BL.duckSig = (s, roles = Object.keys(BL.DUCKED), drums = true) => (s.order || []).flatMap(id => {
    const role = s.roles?.[id] || s.slots?.[id]?.stem || id;
    if (!roles.includes(role)) return [];
    const d = s.duck?.[id], entry = [id, d?.on !== false, BL.duckDb(d)];
    if (drums && role === 'other') entry.push(BL.gduckDb(d));
    return [entry];
  });
  BL.changed = () => { const MX = H.MX, i = MX.snapSel; return i != null && !!MX.snaps[i] && BL.snapSig(BL.snapNow()) !== BL.snapSig(MX.snaps[i]); };
  // The snapshot you are on keeps your work: what you changed in the mixer is written into it when you move on (to
  // another snapshot, the play strip, a save or an export). It used to be dropped unless ↻ was clicked first.
  // Clicking the snapshot you are on again is how to throw the changes away (with an undo).
  BL.findSel = () => { const MX = H.MX; if (!(MX.snaps || []).length) return null;
    const now = BL.snapSig(BL.snapNow()), i = MX.snaps.findIndex(x => BL.snapSig(x) === now); return i < 0 ? null : i; };
  // put a kept state (a snapshot, or what was in the mixer) into the mixer; sel: the snapshot it is, or null
  // live: playing carries on (H.liveCarry hands the old loops over on the bar line) instead of everything stopping first
  BL.put = async (st, sel, live) => { const MX = H.MX, old = MX.slots;
    if (!live) MX.order.forEach(H.retire);
    MX.order = copy(st.order); MX.roles = copy(st.roles); MX.slots = copy(st.slots); MX.duck = copy(st.duck || {});
    if (live) H.liveCarry(old);
    MX.info = null; MX.snapSel = sel;
    H.save();  // (stored at once, not after the renders: a reload meanwhile keeps it)
    await H.sync();
    MX.order.forEach(H.apply);
  };
  // what was in the mixer when you went to a snapshot, and is in none of them: kept aside (a chip in the strip brings
  // it back), so going to a snapshot never loses work
  BL.unloose = async () => { const MX = H.MX, st = MX.loose; if (!st) return;
    if (BL.keep()) toast(`your changes are kept in snapshot ${BL.said(MX.snapSel)}`);
    const was = MX.on; if (was) H.play(false);
    MX.loose = null; await BL.put(st, null);
    if (was) H.play(true); H.save(); H.draw();
  };
  BL.keep = () => { const i = H.MX.snapSel; if (!BL.changed()) return false; BL.writeSnap(i); return true; };
  // (sliders don't redraw the strip: the note follows them)
  BL.markSnap = () => { const b = document.getElementById('snrep'), n = document.getElementById('snnote'); if (!b) return;
    const d = BL.changed(), L = BL.LETTERS[H.MX.snapSel];
    b.classList.toggle('dirty', d); b.textContent = `↻ replace ${L}${d ? ' •' : ''}`;
    if (n) n.textContent = d ? `changed since ${L}: kept in ${L} when you move on · 📸 makes it a new snapshot instead · click ${L} again to drop the changes` : ''; };

  BL.capture = async () => {
    const MX = H.MX;
    if (MX.snaps.length >= BL.MAX_SNAPS) { toast(`${BL.MAX_SNAPS} snapshots at most: delete one first`); return false; }
    if (!MX.order.some(id => BL.audible(MX.slots[id]))) { toast('nothing to snapshot yet: 🎲 a part first'); return false; }
    if (MX.key === '' && MX.info && MX.info.key) MX.key = MX.info.key;   // the auto key is frozen
    const prev = MX.snaps[MX.snaps.length - 1], snap = BL.snapNow();
    MX.snaps.push(snap); BL.fixTrans(MX); MX.snapSel = MX.snaps.length - 1;
    const ids = prev ? BL.diffSnaps(prev, snap).filter(r => r.kind === 'change' || r.kind === 'enter').map(r => r.id)
      : snap.order.filter(id => BL.audible(snap.slots[id]));
    ids.forEach(id => H.ev('snap', id));
    H.save(); H.draw();
    return true;
  };

  // bring a snapshot back into the mixer, as opening a saved combination does
  BL.recall = async i => {
    const MX = H.MX; if (!MX.snaps[i]) return;
    if (i === MX.snapSel && !BL.changed() && MX.snapNext == null) return;   // (already there, nothing queued: nothing to bring back)
    if (i !== MX.snapSel && BL.keep()) toast(`your changes are kept in snapshot ${BL.said(MX.snapSel)}`);
    // while playing: what plays carries on until the snapshot is ready, then it comes in on the next bar line
    let live = false;
    if (MX.on && H.liveQueue) {
      const from = MX.snapSel;
      const go = await H.liveQueue(MX.snaps[i], i);
      if (go === false || !MX.snaps[i]) return;
      // (moved on meanwhile, to another snapshot or a new one: the late switch would undo that, so it is dropped)
      if (MX.snapSel !== from) { if (MX.snapNext === i) MX.snapNext = null; H.draw(); return; }
      live = go === true;
    }
    const s = MX.snaps[i];
    // what's in the mixer now is replaced: if it isn't kept in any snapshot, it would be gone, so it can be undone
    const before = BL.snapNow(), sigB = BL.snapSig(before),
      lost = before.order.some(id => { const p = before.slots[id] || {}; return p.track != null || !!p.sample || BL.isRack(p); }) && !MX.snaps.some(x => BL.snapSig(x) === sigB);
    const was = MX.on && !live; if (was) H.play(false);
    const put = BL.put;
    if (lost) MX.loose = before;
    await put(s, i, live);
    if (was) H.play(true);
    H.save(); H.draw();
    if (lost) {
      const t = document.getElementById('toast');
      t.innerHTML = `snapshot ${esc(BL.said(i))} is in the mixer; what was there wasn't in any snapshot: it is kept under “✎ not in a snapshot” <button id="snundo">undo</button>`;
      t.hidden = false; clearTimeout(toast.t); toast.t = setTimeout(() => { t.hidden = true; }, 15000);
      document.getElementById('snundo').onclick = async () => {
        t.hidden = true; const on = MX.on; if (on) H.play(false);
        MX.loose = null; await put(before, null); if (on) H.play(true); H.save(); H.draw();
      };
    }
  };

  BL.replace = i => { const MX = H.MX; if (!MX.snaps[i]) return; BL.writeSnap(i); H.save(); H.draw(); };

  // a new order of the snapshots: a transition stays with the two snapshots it joins when they are still neighbors,
  // in that order; a new pair of neighbors starts afresh (as after a delete)
  const retrans = (MX, before) => {
    const kept = new Map(before.slice(0, -1).map((s, k) => [s, { next: before[k + 1], tr: MX.trans[k] }]));
    MX.trans = MX.snaps.slice(0, -1).map((s, k) => { const o = kept.get(s); return o && o.next === MX.snaps[k + 1] && o.tr ? o.tr : { bars: 8, layers: {} }; });
    BL.fixTrans(MX);
  };
  // the Spatial FX clear points (snapshot letters) follow their snapshots to their new letters; a deleted one's go
  const reclear = (MX, before) => {
    const b = MX.breath; if (!b || !Array.isArray(b.clear)) return;
    const L = BL.LETTERS, at = x => { const j = MX.snaps.indexOf(before[L.indexOf(x)]); return j < 0 ? null : L[j]; };
    b.clear = [...new Set(b.clear.map(at).filter(x => x != null))].sort();
  };
  // move snapshot `from` to position `to` (the selected one stays selected, wherever it goes)
  BL.move = (from, to) => {
    const MX = H.MX, n = MX.snaps.length; if (!MX.snaps[from] || to < 0 || to >= n || to === from) return;
    if (PB.on) { toast('close the play strip to change the order'); return; }
    BL.keep(); BL.ren = null;
    const before = MX.snaps.slice(), sel = MX.snaps[MX.snapSel], [s] = MX.snaps.splice(from, 1);
    MX.snaps.splice(to, 0, s); retrans(MX, before); reclear(MX, before);
    if (sel) MX.snapSel = MX.snaps.indexOf(sel);
    H.save(); H.draw();
  };
  // a copy of snapshot i right after it, to build on: it becomes the one in the mixer
  BL.duplicate = async i => {
    const MX = H.MX; if (!MX.snaps[i]) return;
    if (MX.snaps.length >= BL.MAX_SNAPS) { toast(`${BL.MAX_SNAPS} snapshots at most: delete one first`); return; }
    if (PB.on) { toast('close the play strip first'); return; }
    if (i === MX.snapSel) BL.keep();   // (what you changed on it goes with the copy too)
    const before = MX.snaps.slice(), copy = JSON.parse(JSON.stringify(MX.snaps[i])), onward = MX.trans[i];
    delete copy.name;   // (the copy is a new snapshot: its letter until you name it)
    BL.ren = null;
    MX.snaps.splice(i + 1, 0, copy); retrans(MX, before); reclear(MX, before);
    if (onward && MX.trans[i + 1]) MX.trans[i + 1] = onward;   // (the way on from the original is now the way on from its copy)
    if (MX.snapSel != null && MX.snapSel > i) MX.snapSel += 1;
    if (MX.snapSel === i) { MX.snapSel = i + 1; H.save(); H.draw(); }   // (the mixer already holds it)
    else await BL.recall(i + 1);
    toast(`snapshot ${BL.LETTERS[i + 1]} is a copy of ${BL.said(i)}: what you change now is kept in ${BL.LETTERS[i + 1]}`);
  };

  BL.remove = i => {
    const MX = H.MX; if (!MX.snaps[i]) return;
    BL.ren = null;
    const before = MX.snaps.slice();
    MX.snaps.splice(i, 1);
    MX.trans.splice(Math.min(i, MX.trans.length - 1), 1);
    const t = i > 0 && i < MX.snaps.length && MX.trans[i - 1];
    if (t && t.layers) {   // its two neighbours are a new pair: the blend out of the one before carries on, its layers of their tracks
      const ids = new Set([i - 1, i].flatMap(k => Object.keys(MX.snaps[k].slots || {})));
      t.layers = Object.fromEntries(Object.entries(t.layers).filter(([id]) => ids.has(id)));
    }
    BL.fixTrans(MX); reclear(MX, before); MX.snapSel = null; H.save(); H.draw();
  };

  // ---------------------------------------------------------------- copying a track to other snapshots

  // A track added while on one snapshot is in that one only: the others' order has no place for its id, so recalling
  // them leaves it out (the strip sees it come in or go out). "Copy to snapshots…" on the track writes it, as it plays
  // now, into the snapshots picked. Its Spatial FX knobs are the mix's (by track id), so they come with it.
  BL.hasPart = p => !!p && (p.track != null || !!p.sample || Array.isArray(p.pads));
  // a track's number (MX.num, kept for the life of the mix: studio.js renum) as a small badge; '' when it has none
  // a song's own swing, as the facts line says it (null: not measured, nothing)
  // the bass part's phase alignment (p.align, measured by the server against the drums): its facts text and its signature
  BL.alignOn = p => !!(p && !p.alignOff && p.align && ((+p.align.ms || 0) || p.align.pol < 0));
  BL.alignText = p => { if (!BL.alignOn(p)) return ''; const ms = +p.align.ms || 0, inv = p.align.pol < 0;
    return ` · aligned${ms ? ` ${ms > 0 ? '+' : '\u2212'}${Math.abs(ms).toFixed(1)} ms` : ''}${inv ? ', inverted' : ''}`; };
  BL.alignSig = p => BL.alignOn(p) ? `|a${+p.align.ms || 0}/${p.align.pol < 0 ? -1 : 1}` : '';
  BL.swingText = sw => sw == null || !Number.isFinite(+sw) ? '' : Math.round(sw * 100) === 0 ? ' · straight' : ` · swing ${Math.round(sw * 100)}%`;
  // a track's own name (MX.names[id], the track's, kept across deals), else what the caller says it plays
  BL.tname = (id, fallback) => { const n = ((H && H.MX && H.MX.names) || {})[id]; return typeof n === 'string' && n.trim() ? n.trim() : fallback; };
  BL.tnum = id => { const n = ((H && H.MX.num) || {})[id]; return n ? `<span class="tkno" data-tkno="${n}" title="track ${n}: its number for the life of the mix (the Live set's track names start with it)">${n}</span>` : ''; };
  // where id goes in a snapshot's order: after the nearest track above it in ref (the mixer's order) that the snapshot
  // has, else before the nearest one below it, else at the end
  BL.placeIn = (order, id, ref) => {
    if (order.includes(id)) return order.slice();
    const k = ref.indexOf(id), out = order.slice();
    for (let j = k - 1; j >= 0; j--) { const at = out.indexOf(ref[j]); if (at >= 0) { out.splice(at + 1, 0, id); return out; } }
    for (let j = k + 1; j < ref.length; j++) { const at = out.indexOf(ref[j]); if (at >= 0) { out.splice(at, 0, id); return out; } }
    out.push(id); return out;
  };
  // track id as it is in src (the shape snapNow gives) written into snapshot s: its part and every setting, its role
  // and duck, in its place in the order. A snapshot that has a part in that track already is left as it is unless
  // over. -> 'added', 'replaced', 'kept' or 'full' (max tracks there already), null when src has nothing there
  BL.copyInto = (s, src, id, over, max) => {
    const p = (src.slots || {})[id]; if (!BL.hasPart(p)) return null;
    s.order = s.order || []; s.roles = s.roles || {}; s.slots = s.slots || {};
    const had = BL.hasPart(s.slots[id]);
    if (had && !over) return 'kept';
    if (!s.order.includes(id) && s.order.length >= (max || Infinity)) return 'full';
    s.order = BL.placeIn(s.order, id, src.order || []);
    s.roles[id] = (src.roles || {})[id] || p.stem || id;
    s.slots[id] = copy(p);
    const d = (src.duck || {})[id];
    if (d) s.duck = { ...(s.duck || {}), [id]: copy(d) }; else if (s.duck) delete s.duck[id];
    return had ? 'replaced' : 'added';
  };
  // the picker under the track: {id, pick: [snapshot index], over}. Not saved. The snapshot you are on can't be picked:
  // the mixer is it, and the track is kept in it when you move on, as any change is
  BL.cp = null;
  BL.cpOpen = id => {
    const MX = H.MX;
    if (BL.cp && BL.cp.id === id) { BL.cp = null; H.draw(); return; }
    if (PB.on) { toast('close the play strip first'); return; }
    if (!(MX.snaps || []).some((s, k) => k !== MX.snapSel)) { toast('no other snapshot to copy it to: 📸 one first'); return; }
    BL.cp = { id, pick: [], over: false }; H.draw();
  };
  // the quick choices: every snapshot, the ones after or before the one you are on, none
  BL.cpQuick = w => {
    const c = BL.cp, MX = H.MX, sel = MX.snapSel; if (!c) return;
    const all = MX.snaps.map((s, k) => k).filter(k => k !== sel);
    c.pick = w === 'all' ? all : w === 'after' && sel != null ? all.filter(k => k > sel) : w === 'before' && sel != null ? all.filter(k => k < sel) : [];
    H.draw();
  };
  BL.cpToggle = i => {
    const c = BL.cp; if (!c || i === H.MX.snapSel || !H.MX.snaps[i]) return;
    c.pick = c.pick.includes(i) ? c.pick.filter(k => k !== i) : [...c.pick, i].sort((a, b) => a - b);
    H.draw();
  };
  BL.cpHTML = id => {
    const c = BL.cp, MX = H.MX; if (!c || c.id !== id || !BL.hasPart(MX.slots[id])) return '';
    const sel = MX.snapSel, L = BL.LETTERS, name = BL.tname(id, (TRACKS.name(H.role(id)) || 'track').toLowerCase());
    const chip = (s, i) => {
      const here = i === sel, has = BL.hasPart((s.slots || {})[id]), nm = BL.nameOf(s), on = c.pick.includes(i);
      const tip = here ? `${BL.said(i)} is the snapshot you are on: the track is kept in it when you move on` :
        `${on ? 'picked' : 'pick'} ${BL.said(i)}${has ? ` · it has this track already (${c.over ? 'overwritten' : 'left as it is'})` : ''}`;
      return `<button type="button" class="snchip${on ? ' on' : ''}" data-sncpi="${i}" aria-pressed="${on}" ${here ? 'disabled' : ''} title="${esc(tip)}"><b>${L[i]}</b>${nm ? `<span class="snname">${esc(nm)}</span>` : ''}${here ? '<span class="sub">here</span>' : has ? '<span class="sub">has it</span>' : ''}</button>`;
    };
    const q = (w, label, ok = true) => `<button type="button" class="tbtn" data-sncpq="${w}" ${ok ? '' : 'disabled'}>${label}</button>`;
    const n = c.pick.filter(k => k !== sel && MX.snaps[k]).length, after = sel != null && sel < MX.snaps.length - 1, before = sel != null && sel > 0;
    return `<div class="mxfind sncp" data-sncpfor="${id}"><button type="button" class="tbtn mxfindx" data-sncpx="1" title="close (Esc)">✕</button>
      <b>${BL.tnum(id)}Copy this ${esc(name)} track to snapshots</b><span class="sub">as it plays now: its part, level, EQ, effects, steps, trim and pitch areas</span>
      <span class="sncpq">${q('all', 'all')}${sel != null ? q('after', `after ${L[sel]}`, after) + q('before', `before ${L[sel]}`, before) : ''}${q('none', 'none')}</span>
      <span class="snchips">${MX.snaps.map(chip).join('')}</span>
      <label class="sub" title="a picked snapshot that has a part in this track already">where it is already <select data-sncpover="1" aria-label="Snapshots that have this track already">
        <option value="keep" ${c.over ? '' : 'selected'}>leave it as it is</option><option value="over" ${c.over ? 'selected' : ''}>overwrite it with this</option></select></label>
      <button type="button" class="pill" data-sncpgo="1" ${n ? '' : 'disabled'}>copy to ${n || 'no'} snapshot${n === 1 ? '' : 's'}</button></div>`;
  };
  // the copy: one change to the mix (an undo step, and the mix shows as changed). The snapshot you are on is not
  // written: what you changed in the mixer stays a change, kept in it when you move on (or dropped by clicking it).
  BL.cpGo = () => {
    const c = BL.cp, MX = H.MX; if (!c) return null;
    if (PB.on) { toast('close the play strip first'); return null; }
    const src = BL.snapNow(), id = c.id;
    if (!BL.hasPart(src.slots[id])) { BL.cp = null; H.draw(); toast('this track is empty: nothing to copy'); return null; }
    const res = { added: [], replaced: [], kept: [], full: [] };
    c.pick.filter(k => k !== MX.snapSel && MX.snaps[k]).forEach(k => { const r = BL.copyInto(MX.snaps[k], src, id, c.over, H.MAXT); if (r) res[r].push(k); });
    BL.cp = null;
    const say = ks => ks.map(k => BL.LETTERS[k]).join(', '), did = res.added.length + res.replaced.length;
    if (did) H.save();
    H.draw();
    toast([res.added.length ? `copied to ${say(res.added)}` : '', res.replaced.length ? `overwritten in ${say(res.replaced)}` : '',
      res.kept.length ? `${say(res.kept)} had it already: left as ${res.kept.length > 1 ? 'they were' : 'it was'}` : '',
      res.full.length ? `${say(res.full)} full (${H.MAXT} tracks): not copied` : ''].filter(Boolean).join(' · ') + (did ? ' · ⌘Z undoes it' : ''));
    return res;
  };

  // the strip above the slots
  BL.stripHTML = () => {
    const MX = H.MX, n = MX.snaps.length, sel = MX.snapSel, L = BL.LETTERS;
    const sums = MX.snaps.map((s, i) => i ? BL.snapSummary(MX.snaps[i - 1], s) : null), sum = i => sums[i];
    const label = i => {
      if (!i) return '<span class="sub">start</span>';
      const g = sum(i).kinds;
      return g.length ? g.map(k => `<span class="snk"><span class="sndot" style="--c:var(${BL.STEMVAR[k.stem] || '--mute'})"></span>${k.name ? esc(k.name) : BL.KINDNAME[k.stem] || esc(k.stem)}${k.n > 1 ? `<i>${k.n}</i>` : ''}</span>`).join('') : '<span class="sub">same</span>';
    };
    const tip = i => `bring snapshot ${BL.said(i)} back into the mixer · double-click to rename it` + (i ? `\n${sum(i).lines.join('\n') || `the same as ${BL.said(i - 1)}`}` : '');
    // a named chip shows its name in place of what changed (that stays in its tooltip), so 16 of them still fit
    const chip = i => { const nm = BL.nameOf(MX.snaps[i]);
      if (BL.ren && BL.ren.i === i) {
        setTimeout(() => { const x = document.getElementById('snname'); if (x && document.activeElement !== x) { x.focus(); x.setSelectionRange(x.value.length, x.value.length); } }, 0);
        return `<span class="snchip on snren"><b>${L[i]}</b><input id="snname" data-snname="${i}" maxlength="${BL.NAME_MAX}" value="${esc(BL.ren.v)}" placeholder="name (empty: just ${L[i]})" aria-label="Snapshot ${L[i]} name" title="Enter keeps the name, Esc leaves it as it was"></span>`;
      }
      return `<button class="snchip${sel === i ? ' on' : ''}${MX.snapNext === i ? ' next' : ''}${nm ? ' named' : ''}" draggable="true" data-sn="${i}" title="${esc(tip(i))}"><b>${L[i]}</b>${nm ? `<span class="snname">${esc(nm)}</span>` : label(i)}</button>`; };
    return `<div class="snbar" id="snbar"><span class="snlab">snapshots</span><span class="snchips">${MX.snaps.map((s, i) =>
      `<span class="sncell">${i ? '<span class="snsep">›</span>' : ''}${chip(i)}</span>`).join('')}
     ${MX.loose ? `<span class="snsep">·</span><button class="snchip loose" id="snloose" title="what was in the mixer when you went to a snapshot, and isn't in any of them: click to bring it back (📸 then makes it a snapshot)"><b>✎</b>not in a snapshot</button>` : ''}</span>
     ${sel != null && sel < n ? `<button class="tbtn" id="snrep" title="write what is playing now over snapshot ${esc(BL.said(sel))}">↻ replace ${L[sel]}</button><button class="tbtn" id="snren" title="name snapshot ${L[sel]} (or double-click its chip): the name shows on its chip, in the play strip and in the Live set">✎ rename</button><button class="tbtn" id="sndup" title="a copy of snapshot ${L[sel]} right after it, to build on" ${n >= BL.MAX_SNAPS ? 'disabled' : ''}>⧉ duplicate</button><button class="tbtn" id="snleft" title="move snapshot ${L[sel]} one place earlier (or drag a snapshot to its place)" ${sel ? '' : 'disabled'}>◂</button><button class="tbtn" id="snright" title="move snapshot ${L[sel]} one place later" ${sel < n - 1 ? '' : 'disabled'}>▸</button><button class="tbtn" id="sndel" title="delete snapshot ${L[sel]}">🗑</button>` : ''}
     <button class="tbtn" id="sncap" title="keep every slot as it is now, as the next snapshot">📸 snapshot</button><span class="sub" id="snnote"></span><span style="flex:1"></span>
     ${n ? '<span class="sub">tempo and key belong to the strip</span>' : ''}<button class="pill" id="snplay" title="play the snapshots side by side and move from one to the next" ${n < 2 ? 'disabled' : ''}>▶ play strip</button></div>`;
  };

  // ---------------------------------------------------------------- transitions (pure: they never write to MX)

  // the settings of the transition between snaps[i] and snaps[i + 1], for every layer that differs. A layer with no
  // setting here takes the nearest earlier transition's stored one for that slot, else filter handoff over it all.
  BL.transFor = (MX, i, rows) => {
    rows = rows || BL.diffSnaps(MX.snaps[i], MX.snaps[i + 1]);
    const tr = MX.trans || [], own = tr[i] || {}, layers = {};
    for (const r of rows) {
      if (r.kind !== 'change' && r.kind !== 'enter' && r.kind !== 'exit') continue;
      let found = null;
      for (let j = i; j >= 0 && !found; j--) { const e = ((tr[j] || {}).layers || {})[r.id]; if (e && typeof e === 'object') found = e; }
      layers[r.id] = found ? { style: BL.STYLES.includes(found.style) ? found.style : 'filter', win: BL.WINS[found.win] ? found.win : 'all' }
        : { style: 'filter', win: 'all' };
    }
    return { bars: BL.BARS.includes(own.bars) ? own.bars : 8, layers };
  };

  // where a row is for the master at m: a row that does not differ follows the master; a layer ridden by hand
  // stays where the hand left it
  BL.rowPos = (row, m, T, hand) => {
    if (row.kind === 'same' || row.kind === 'empty') return m;
    const h = (hand || {})[row.id];
    if (h !== null && h !== undefined) return h;
    return BL.layerPos(m, ((T.layers || {})[row.id] || {}).win);
  };

  // the mix of a layer that stays, at m: volume, EQ and delay glide; the delay's note value flips halfway
  BL.lerpMix = (a, b, m, hc) => {
    const L = (x, y) => x + (y - x) * m, eq = p => p.eqOn === false ? [0, 0, 0] : (p.eq || [0, 0, 0]),
      dly = p => p.dlyOn === false ? 0 : (p.dly || 0), rv = p => p.revOn === false ? 0 : (p.rev || 0), ea = eq(a), eb = eq(b);
    return { ...BL.fxFields(m<.5?a:b),db: L((a.db || 0) + BL.legacyHarmDb(a, hc), (b.db || 0) + BL.legacyHarmDb(b, hc)), eq: [0, 1, 2].map(k => L(ea[k] || 0, eb[k] || 0)), dly: L(dly(a), dly(b)), rev: L(rv(a), rv(b)), revOn: true,
      hk: (m < 0.5 ? a : b).hk, dt: (m < 0.5 ? a.dt : b.dt) || '1/8', fb: L(a.fb ?? 0.35, b.fb ?? 0.35), harm: L(BL.harmAmt(a), BL.harmAmt(b)), eqOn: (m<.5?a:b).eq8?(m<.5?a:b).eqOn!==false:true, dlyOn: true, mute: false };
  };

  // ---------------------------------------------------------------- playing the strip

  // two snapshots side by side: snaps[i] on the left, snaps[i + 1] on the right, and the sound moving between them
  const PB = {
    on: false, playing: false, ready: false, nextReady: true,
    i: 0, m: 0, hand: {}, auto: false,
    rows: [], T: null, info: [{}, {}], missing: {}, t0: 0,
    cache: new Map(),   // buffer key -> Promise<AudioBuffer>
    voices: new Map(),  // the voices playing (two can play one slot's same audio, on its two sides)
    seq: 0,             // which load is the current one
  };

  // auto's hold is the mix's (MX.autoHold, saved with it); setHold changes it
  Object.defineProperty(PB, 'hold', { get: () => (H && H.MX.autoHold) || 8, enumerable: true });
  const PITCHED_STEMS = new Set(['bass', 'vocals', 'other']);
  const fmtDb = x => (x < 0 ? '−' : '') + Math.abs(Math.round(x * 10) / 10);

  // what the server says about one snapshot's audible parts: their shift, source tempo and key
  const infoOf = async snap => {
    const MX = H.MX, slots = {};
    (snap.order || []).forEach(id => {
      const p = (snap.slots || {})[id];
      if (BL.audible(p) && !BL.isRack(p) && !BL.isShot(p)) slots[id] = { stem: p.stem, track: p.track, bar0: p.bar0, n: p.n, k: p.k || 1, off: p.off || 0 };
    });
    if (!Object.keys(slots).length) return { slots: {} };
    try { return await window.CRATE.api('api/stems/info', { state: { bpm: MX.bpm, key: MX.key || null, groove: MX.groove || '', slots } }); }
    catch (e) { return null; }   // no answer at all: not the same as "this song is no longer prepared"
  };
  const semisOf = (info, id) => (((info || {}).slots || {})[id] || {}).semis || 0;
  // (the server knows nothing of a rack's or a one-shot track's song: it is there when its loop renders)
  const known = (info, id, p) => BL.isRack(p) || BL.isShot(p) || !!((info.slots || {})[id]);
  // the key a one-shot track is shifted to: the mixer's, else the one the snapshot's song parts set (as the mixer)
  const keyFor = info => H.MX.key || (info || {}).key || '';
  // what a one-shot track's loop is rendered from (its level and effects are the chain's)
  const shotSig = (p, key) => JSON.stringify([p.sample, p.steps || [], p.every || 1, p.n || 1, p.trim || null, p.warp || 0, p.fin || 0, p.fout || 0,
    p.off || 0, p.ct || 0, !!p.back, !!p.hold, p.gate || {}, p.pr || [], key || '']);
  // the mixer's groove profile, as a request carries it and as a short signature (a spliced part keeps its own timing)
  const gProf = p => { const g = H.MX.info && H.MX.info.groove; return g && g.prof && !(p.cut && p.cut.length) ? g.prof : undefined; };
  const gSig = prof => prof ? '|g' + prof.reduce((h, x) => (h * 31 + Math.round(x * 1000)) | 0, 7).toString(36) : '';
  const keyOf0 = (p, semis, tk) => BL.isSkip(p) ? ['skip', BL.skipSig(p), H.MX.bpm, ...(p.from === 'vocals' && p.pitch ? [tk] : [])].join('|') : BL.isRack(p) ? ['rack', BL.rackSig(p), H.MX.bpm].join('|') : BL.isShot(p) ? ['shot', shotSig(p, tk), H.MX.bpm].join('|') : [p.track, p.stem, p.bar0, p.n, p.k || 1, H.MX.bpm, TRACKS.semis(semis, p), !!p.legacyLoop, !!p.kit, p.cond || 0, TRACKS.tuneKey(p, tk),
    JSON.stringify(p.cut && p.cut.length ? p.cut : null), p.cut && p.cut.length && p.xf || 0, TRACKS.prKey(p.pr), TRACKS.fades(p).join(','), TRACKS.back(p), BL.tenvOf(p)].join('|');
  const keyOf = (p, semis, tk) => keyOf0(p, semis, tk) + (BL.isShot(p) ? '' : gSig(gProf(p)) + BL.alignSig(p));
  // a bass part's loop shifted circularly by its alignment (later by ms) and flipped by its polarity, as the mixer plays it
  const alignBuf = (b, p) => {
    if (!BL.alignOn(p)) return b;
    const n = b.length, sh = ((Math.round((+p.align.ms || 0) * b.sampleRate / 1000) % n) + n) % n, pol = p.align.pol < 0 ? -1 : 1, o = AC.createBuffer(b.numberOfChannels, n, b.sampleRate);
    for (let c = 0; c < b.numberOfChannels; c++) { const x = b.getChannelData(c), y = o.getChannelData(c); for (let i = 0; i < n; i++) y[(i + sh) % n] = x[i] * pol; }
    return o;
  };
  // a part's audio at the mixer's tempo, rendered by the server once and shared
  const bufferOf = (key, p, semis, tk) => {
    if (!PB.cache.has(key)) {
      const pr = (async () => {
        // a drum rack: its pattern rendered as one loop (stems.rack_loop, as the Live set's audio form has it); a
        // one-shot, vocal one-shot or pad track: its pattern as one loop in the key (stems.oneshot_loop, pitch areas in)
        const r = BL.isSkip(p) ? await window.CRATE.api('api/stems/skiploop', { bpm: H.MX.bpm, skip: { groove: gProf(p), from: p.from || 'drums', n: p.n || 1, res: p.res || 16, seq: p.seq || [], ...(p.pitch ? { pitch: p.pitch, pseed: p.pseed || 1, formant: p.formant, key: tk || null } : {}), loops: (p.loops || []).map(l => ({ track: l.track, bar0: l.bar0, n: p.n || 1, k: l.k || 1, semis: l.semis || 0, ...(l.order ? { order: l.order } : {}) })) } })
          : BL.isRack(p) ? await window.CRATE.api('api/stems/rackloop', { bpm: H.MX.bpm, rack: { groove: gProf(p), n: p.n || 1, every: p.every || 1, swing: p.swing || 0, human: p.human || 0, seed: p.seed || 1, pads: p.pads } })
          : BL.isShot(p) ? await window.CRATE.api('api/stems/shotloop', { bpm: H.MX.bpm, key: tk || null, slot: { sample: p.sample, steps: p.steps || [], every: p.every || 1, n: p.n || 1,
            trim: p.trim || null, warp: p.warp || 0, fin: p.fin || 0, fout: p.fout || 0, off: p.off || 0, ct: p.ct || 0, back: !!p.back, hold: !!p.hold, gate: p.gate || {}, pr: p.pr || [] } })
          : await window.CRATE.api('api/stems/render', { track: p.track, stem: p.stem, bar0: p.bar0, n: p.n, k: p.k || 1, bpm: H.MX.bpm, semis: TRACKS.semis(semis, p), legacy: !!p.legacyLoop, cond: p.cond, tune: TRACKS.tuneReq(p, tk), cut: p.cut && p.cut.length ? p.cut : undefined, xf: p.xf || undefined, pr: p.pr && p.pr.length ? p.pr : undefined, groove: gProf(p) });
        const ab = await (await fetch(url(r.url))).arrayBuffer();
        return BL.isRack(p) || BL.isShot(p) || BL.isSkip(p) ? await AC.decodeAudioData(ab) : alignBuf(TRACKS.faded(await AC.decodeAudioData(ab), p), p);   // (backwards and faded, as the mixer plays it; a bass part shifted and flipped by its alignment)
      })();
      pr.catch(() => { if (PB.cache.get(key) === pr) PB.cache.delete(key); });   // a failure is tried again next time
      PB.cache.set(key, pr);
    }
    return PB.cache.get(key);
  };

  const startVoice = v => {
    if (v.src || !v.buf) return;
    const when = AC.currentTime + 0.03, src = AC.createBufferSource(), g = AC.createGain(), d = v.buf.duration;
    src.buffer = v.buf; src.loop = true; src.connect(g); g.connect(v.xf.in);
    g.gain.setValueAtTime(0, when); g.gain.linearRampToValueAtTime(1, when + 0.012);
    src.start(when, (((when - PB.t0) % d) + d) % d);
    v.src = src; v.g = g; v.t = when;
  };
  const stopVoice = (v, t) => {
    if (!v.src) return;
    t = t || AC.currentTime;
    try { v.g.gain.setTargetAtTime(0, t, 0.006); v.src.stop(t + 0.05); } catch (e) { }
    v.src = null; v.g = null;
  };
  const dropVoice = v => {
    stopVoice(v);
    setTimeout(() => { try { v.chain.drop(); v.xf.out.disconnect(); } catch (e) { } }, 150);   // after the fade
  };
  // a part's harmonics measure: a one-shot track's drive has none (the mixer plays it without level compensation)
  const measureOf = (p, buf, kind) => BL.isShot(p) && kind === 'drive' ? Promise.resolve(null) : BL.harmMeasure(buf, kind);
  const newVoice = (id, b) => {
    const { key, buf, measures } = b;
    const MX = H.MX; BL.out(MX, AC);
    const xf = BL.mkXf(AC), chain = BL.mkChain(AC, MX.master, MX.bus);
    xf.out.connect(chain.in);
    return { id, key, buf, measures, xf, chain, src: null, g: null, t: 0, set: null, part: b.part, semis: b.semis };
  };

  // make snaps[i] and snaps[i + 1] the pair that plays. true: loaded; false: the server did not answer, and the
  // pair that was playing is left as it was; null: a newer load or a close took over.
  PB.load = async i => {
    const MX = H.MX, my = ++PB.seq;
    PB.ready = false;
    if (MX.snaps.slice(i, i + 2).some(s => Object.values(s.slots || {}).some(p => p?.kit))) {
      await H.refreshSongs();
      if (my !== PB.seq) return null;
    }
    if (H.split()) {
      await H.sync();
      if (my !== PB.seq) return null;
    }
    const A = MX.snaps[i], B = MX.snaps[i + 1];
    if (!A || !B) return null;
    const info = await Promise.all([infoOf(A), infoOf(B)]);
    if (my !== PB.seq) return null;
    if (!info[0] || !info[1]) {
      toast(`could not load ${BL.said(i)} and ${BL.said(i + 1)}: the server did not answer, try again`);
      PB.ready = PB.rows.length > 0 && !!PB.T;   // what was playing still is
      return false;
    }
    PB.info = info; PB.missing = {};
    const sides = [copy(A), copy(B)], tag = ['a', 'b'];
    const drop = (s, id) => { PB.missing[tag[s] + ':' + id] = true; delete sides[s].slots[id]; };
    // a part whose song is no longer prepared gets no answer from the server
    sides.forEach((snap, s) => Object.keys(snap.slots || {}).forEach(id => {
      if (BL.audible(snap.slots[id]) && !known(info[s], id, snap.slots[id])) drop(s, id);
    }));
    // every part's audio; a part whose render fails counts as missing too
    const want = [];
    BL.diffSnaps(sides[0], sides[1]).forEach(r => {
      if (r.a) want.push({ s: 0, id: r.id, p: r.a, semis: semisOf(info[0], r.id), same: r.kind === 'same' });   // a layer that stays: one voice
      if (r.b && r.kind !== 'same') want.push({ s: 1, id: r.id, p: r.b, semis: semisOf(info[1], r.id) });
    });
    want.forEach(w => { w.tk = keyFor(info[w.s]); w.key = keyOf(w.p, w.semis, w.tk); });
    const got = await Promise.allSettled(want.map(async w => {
      const buf = await bufferOf(w.key, w.p, w.semis, w.tk);
      const parts = w.same ? [w.p, sides[1].slots[w.id]] : [w.p];
      const kinds = new Set(parts.map(BL.harmKind));
      if (parts.some(p => p.hup)) kinds.add('drive');
      const measures = {};
      await Promise.all([...kinds].map(async kind => { measures[kind] = await measureOf(w.p, buf, kind); }));
      return { key: w.key, buf, measures, part: w.p, semis: w.semis };
    }));
    if (my !== PB.seq) return null;
    const bufs = {};
    want.forEach((w, k) => {
      if (got[k].status === 'fulfilled') bufs[w.s + ':' + w.id] = got[k].value;
      else { drop(w.s, w.id); if (w.same) drop(1, w.id); }
    });
    PB.rows = BL.diffSnaps(sides[0], sides[1]);
    PB.T = BL.transFor(MX, i, PB.rows);
    // voices: keep the ones still needed (they keep playing), drop the rest, make the missing ones. Both sides of a
    // layer can play the same audio (a one-shot track whose level or effects change): two voices then. The side that
    // is heard where the master now is takes the voice that is loudest now, so what is sounding carries on.
    const old = new Map(), keep = new Map();
    PB.voices.forEach(v => { const k = v.id + '|' + v.key; old.set(k, [...(old.get(k) || []), v]); });
    const voiceFor = (id, b) => {
      const pool = old.get(id + '|' + b.key) || [];
      let v = null;
      if (pool.length) {
        const g = x => (x.set ? x.set.gain : 0);
        v = pool.reduce((m, x) => g(x) > g(m) ? x : m);
        pool.splice(pool.indexOf(v), 1);
        Object.assign(v.measures, b.measures);
        v.part = b.part; v.semis = b.semis;
      } else v = newVoice(id, b);
      keep.set(v, true);
      return v;
    };
    const first = PB.m >= 0.5 ? 'b' : 'a';
    for (const r of PB.rows) {
      r.va = r.vb = null;
      if (r.kind === 'empty') continue;
      const ba = bufs['0:' + r.id], bb = r.kind === 'same' ? ba : bufs['1:' + r.id];
      if (r.kind === 'same') { if (r.a && ba) r.va = r.vb = voiceFor(r.id, ba); continue; }
      const sideA = () => { if (r.a && ba) r.va = voiceFor(r.id, ba); }, sideB = () => { if (r.b && bb) r.vb = voiceFor(r.id, bb); };
      if (first === 'b') { sideB(); sideA(); } else { sideA(); sideB(); }
    }
    old.forEach(pool => pool.forEach(dropVoice));
    PB.voices = new Map([...keep.keys()].map((v, k) => [k, v]));
    PB.used.set(i, new Set(want.filter(w => w.s === 0).map(w => w.key)));
    PB.used.set(i + 1, new Set(want.filter(w => w.s === 1 || w.same).map(w => w.key)));
    prune();
    PB.nextReady = !MX.snaps[i + 2];
    PB.ready = true;
    applyPB();
    if (window.BREATH) BREATH.kick();   // (a new voice's breath stage in place before it starts)
    if (PB.playing) PB.voices.forEach(startVoice);
    H.draw();
    PB.prefetch();
    return true;
  };

  // apply the whole state: every voice's blend filter and chain
  const applyPB = () => {
    if (!PB.ready || !PB.T) return;
    const t = AC.currentTime, nyq = AC.sampleRate / 2, MX = H.MX, A = MX.snaps[PB.i] || {}, B = MX.snaps[PB.i + 1] || {};
    const o = { on: true, fx: MX.fx !== false, bar: H.barLenM(), DT: H.DT };
    for (const r of PB.rows) {
      if (r.kind === 'empty') continue;
      const set = (v, x, part, duck) => {
        v.set = x;
        BL.setXf(v.xf, x, t);
        BL.applyChain(v.chain, BL.mixOf(part, part.stem || r.stem, { ...o, duck, hc: v.measures[BL.harmKind(part)] }), t);
      };
      if (r.kind === 'same') { if (r.va) set(r.va, { gain: 1, hp: 0, lp: nyq }, BL.lerpMix(r.a, r.b, PB.m, o.fx ? r.va.measures.drive : null), ((PB.m < 0.5 ? A : B).duck || {})[r.id]); continue; }
      const b = BL.blendAt(PB.T.layers[r.id].style, PB.pos(r.id), nyq);
      if (r.va) set(r.va, { gain: b.ga, hp: b.hp, lp: nyq }, r.a, (A.duck || {})[r.id]);
      if (r.vb) set(r.vb, { gain: b.gb, hp: 0, lp: b.lp }, r.b, (B.duck || {})[r.id]);
    }
  };

  PB.pos = id => { const r = PB.rows.find(x => x.id === id); return r && PB.T ? BL.rowPos(r, PB.m, PB.T, PB.hand) : null; };
  const differs = r => r.kind === 'change' || r.kind === 'enter' || r.kind === 'exit';
  PB.atEnd = side => PB.rows.filter(differs).every(r => PB.pos(r.id) === side);
  PB.voice = (id, side) => { const r = PB.rows.find(x => x.id === id); return (r && (side === 'a' ? r.va : r.vb)) || null; };

  PB.play = on => {
    if (on) {
      if (PB.playing) return;
      AC.resume(); PB.t0 = AC.currentTime + 0.05; PB.playing = true;
      PB.voices.forEach(startVoice);
    } else {
      PB.playing = false;
      PB.voices.forEach(v => stopVoice(v));
    }
  };

  PB.setMaster = m => { PB.m = BL.clamp01(m); applyPB(); PB.paint(); };
  PB.setHand = (id, p) => { PB.hand[id] = BL.clamp01(p); applyPB(); PB.paint(); };
  // a layer's entry in its transition is always the complete {style, win}
  const setLayer = (id, k, v) => {
    const MX = H.MX, tr = MX.trans[PB.i]; if (!tr || !PB.T || !PB.T.layers[id]) return;
    tr.layers[id] = { ...PB.T.layers[id], [k]: v };
    H.save(); PB.T = BL.transFor(MX, PB.i, PB.rows); applyPB(); H.draw();
  };
  PB.setStyle = (id, style) => setLayer(id, 'style', style);
  PB.setWin = (id, win) => setLayer(id, 'win', win);
  PB.setBars = n => {
    const MX = H.MX, tr = MX.trans[PB.i]; if (!tr || !BL.BARS.includes(n)) return;
    tr.bars = n; H.save(); PB.T = BL.transFor(MX, PB.i, PB.rows);
    // auto moving: the new length changes its speed from where the master is, not its position
    if (PB.auto && PB.ph && PB.ph.kind === 'move') PB.ph = { kind: 'move', from: AC.currentTime, m0: PB.m };
    applyPB(); H.draw();
  };

  PB.open = async i => {
    const MX = H.MX;
    if (MX.on) H.play(false);
    PB.on = true; PB.i = i; PB.m = 0; PB.hand = {};
    H.draw();
    await PB.load(i);
    if (!PB.on || PB.i !== i) return;
    PB.play(true); H.draw();
  };
  PB.close = () => {
    if (PB.auto) PB.setAuto(false);   // no timer outlives the view
    PB.seq++;
    PB.play(false);
    PB.voices.forEach(dropVoice); PB.voices = new Map(); PB.rows = []; PB.T = null; PB.ready = false;
    PB.cache.clear(); PB.used.clear(); PB.nextReady = true;
    PB.on = false; PB.auto = false;
    H.draw();
  };

  // where each side stands, for its label: [left, right]
  const sideWords = () => {
    const e0 = PB.atEnd(0), e1 = PB.atEnd(1);
    if (e0 && e1) return PB.m < 0.5 ? ['playing', 'next'] : ['silent', 'playing'];
    if (e0) return ['playing', 'next'];
    if (e1) return ['silent', 'playing'];
    return ['going out', 'coming in'];
  };
  // ▶ only fully on the right with the next snapshot loaded; ◀ only fully on the left
  const canNext = () => PB.ready && !!H.MX.snaps[PB.i + 2] && PB.nextReady && PB.atEnd(1);
  const canPrev = () => PB.ready && PB.i > 0 && PB.atEnd(0);
  // the arrows: [enabled, class, text] for ▶ and ◀
  const arrows = () => {
    const MX = H.MX, LT = BL.LETTERS, i = PB.i, more = !!MX.snaps[i + 2], n = canNext();
    return {
      next: [n, n ? 'pill' : 'tbtn', more ? `${esc(BL.short(i + 1))} · ${esc(BL.short(i + 2))} ▶` : `${esc(BL.short(i + 1))} is last`],
      prev: [canPrev(), 'tbtn', i > 0 ? `◀ ${esc(BL.short(i - 1))} · ${esc(BL.short(i))}` : '◀'],
    };
  };

  // move the view on (dir 1: the right snapshot goes left, the next comes in) or back (dir -1). The snapshot that
  // stays keeps its voices, so it never stops sounding.
  PB.advance = async dir => {
    if (dir === 1 ? !canNext() : !canPrev()) return false;
    const was = { i: PB.i, m: PB.m, hand: PB.hand };
    PB.i += dir; PB.m = dir === 1 ? 0 : 1; PB.hand = {};
    const r = await PB.load(PB.i);
    if (r === false) {   // the pair that was playing still is: stay on it
      Object.assign(PB, was); applyPB(); H.draw();
      return false;
    }
    return r === true;
  };

  // the buffer keys each snapshot uses, as last loaded: index -> Set
  PB.used = new Map();
  // load the snapshot after the pair while the pair plays
  PB.prefetch = async () => {
    const MX = H.MX, i = PB.i, my = PB.seq, C = MX.snaps[i + 2];
    PB.nextReady = !C;
    if (!C) return;
    const info = await infoOf(C);
    if (my !== PB.seq || PB.i !== i) return;
    if (!info) { PB.nextReady = true; PB.paint(); return; }   // ▶ asks again, and says so if it still cannot load
    const keys = new Set(), work = [];
    (C.order || []).forEach(id => {
      const p = (C.slots || {})[id];
      if (!BL.audible(p) || !known(info, id, p)) return;   // the server does not answer for a song no longer prepared
      const semis = semisOf(info, id), tk = keyFor(info), key = keyOf(p, semis, tk);
      keys.add(key); work.push(bufferOf(key, p, semis, tk).then(buf => measureOf(p, buf, BL.harmKind(p))));
    });
    PB.used.set(i + 2, keys);
    await Promise.allSettled(work);   // a failed render counts as loaded: that part will show as missing
    if (my !== PB.seq || PB.i !== i) return;
    PB.nextReady = true; PB.paint();
  };
  // keep only the audio of the snapshots around the pair
  const prune = () => {
    const keep = new Set();
    for (let j = PB.i - 1; j <= PB.i + 2; j++) (PB.used.get(j) || []).forEach(k => keep.add(k));
    [...PB.used.keys()].forEach(j => { if (j < PB.i - 1 || j > PB.i + 2) PB.used.delete(j); });
    [...PB.cache.keys()].forEach(k => { if (!keep.has(k)) PB.cache.delete(k); });
  };
  const setArrow = (el, [on, cls, txt]) => { if (!el) return; el.disabled = !on; el.className = cls; el.textContent = txt; };

  // ---------------------------------------------------------------- auto: hold, move across, move on, again

  PB.ph = null;   // null, or {kind: 'hold' | 'move', from (audio-clock time on a bar line), m0}
  let autoTimer = 0, ticking = false;
  const barL = () => H.barLenM();
  const nextBar = () => PB.t0 + Math.ceil((AC.currentTime - PB.t0) / barL() - 1e-6) * barL();
  const moveMaster = m => { PB.m = BL.clamp01(m); applyPB(); };   // auto's own setter: it does not switch auto off
  const moveDur = ph => (1 - ph.m0) * PB.T.bars * barL();

  const tick = async () => {
    if (ticking || !PB.auto || !PB.ph || !PB.ready || !PB.T) return;   // while a pair loads, wait
    ticking = true;
    try {
      const L = barL(), now = AC.currentTime, ph = PB.ph;
      if (ph.kind === 'hold') {
        if (now >= ph.from + PB.hold * L) PB.ph = { kind: 'move', from: ph.from + PB.hold * L, m0: 0 };
      } else {
        const dur = moveDur(ph), x = dur > 0 ? (now - ph.from) / dur : (now >= ph.from ? 1 : 0);
        if (x < 1) { if (x >= 0) moveMaster(ph.m0 + (1 - ph.m0) * x); }
        else {
          moveMaster(1);
          if (!H.MX.snaps[PB.i + 2]) PB.setAuto(false);   // the last snapshot: it stays
          else if (PB.nextReady) {
            if (await PB.advance(1)) {
              // hold from where the move ended, or, after a long wait for the next snapshot, from the next bar line:
              // the hold and the transition are never skipped
              const end = ph.from + dur;
              if (PB.auto) PB.ph = { kind: 'hold', from: AC.currentTime - end > barL() / 2 ? nextBar() : end };
            } else if (PB.auto) PB.setAuto(false);   // the server did not answer (load said so): stop where it stands
          }
          // not loaded yet: try again next tick
        }
      }
      PB.paint();
    } finally { ticking = false; }
  };

  PB.setAuto = async on => {
    clearInterval(autoTimer); autoTimer = 0;
    if (!on) { PB.auto = false; PB.ph = null; PB.paint(); return; }   // in place: a slider being grabbed stays
    if (!PB.playing) PB.play(true);
    PB.hand = {}; PB.auto = true;
    if (PB.m >= 1) {
      if (!H.MX.snaps[PB.i + 2]) PB.auto = false;
      else PB.ph = { kind: 'move', from: nextBar(), m0: 1 };   // moves on at the next bar line, once the next is loaded
    } else PB.ph = PB.m <= 0 ? { kind: 'hold', from: nextBar() } : { kind: 'move', from: nextBar(), m0: PB.m };
    if (PB.auto) autoTimer = setInterval(tick, 25);
    H.draw();
  };
  PB.setHold = bars => { H.MX.autoHold = +bars > 0 ? +bars : 8; H.save(); PB.paint(); };

  // the status line: where auto is
  const statText = () => {
    const ph = PB.ph; if (!PB.auto || !ph || !PB.T) return '';
    const L = barL(), now = AC.currentTime, LT = BL.LETTERS, cl = (b, n) => Math.max(1, Math.min(n, b));
    if (ph.kind === 'hold') return `holding ${esc(BL.short(PB.i))} · bar ${cl(Math.floor((now - ph.from) / L) + 1, PB.hold)} of ${PB.hold}`;
    const n = PB.T.bars;
    return `moving to ${esc(BL.short(PB.i + 1))} · bar ${cl(Math.floor(ph.m0 * n + (now - ph.from) / L) + 1, n)} of ${n}`;
  };

  // update the open view in place: never redraw while a slider is being dragged
  PB.paint = () => {
    if (!$('pb')) return;
    const fill = (el, p) => { el.value = Math.round(p * 100); el.style.setProperty('--a', 0); el.style.setProperty('--b', p.toFixed(4)); };
    document.querySelectorAll('#pb [data-pbpos]').forEach(el => { const p = PB.pos(el.dataset.pbpos); if (p != null) fill(el, p); });
    const m = $('pbm'); if (m) fill(m, PB.m);
    PB.rows.forEach(r => {
      const p = PB.pos(r.id), d = differs(r);
      const a = document.querySelector(`#pb [data-pbside="a"][data-pbslot="${r.id}"]`), b = document.querySelector(`#pb [data-pbside="b"][data-pbslot="${r.id}"]`);
      if (a) a.classList.toggle('off', d && p === 1);
      if (b) b.classList.toggle('off', d && p === 0);
    });
    const w = sideWords(), sides = document.querySelectorAll('#pb .pbside .sub'), lets = document.querySelectorAll('#pb .pbletter');
    if (sides[0]) sides[0].textContent = w[0];
    if (sides[1]) sides[1].textContent = w[1];
    if (lets[0]) lets[0].classList.toggle('idle', w[0] === 'silent');
    if (lets[1]) lets[1].classList.toggle('idle', w[1] === 'next');
    const ar = arrows(); setArrow($('pbnext'), ar.next); setArrow($('pbprev'), ar.prev);
    const s = $('pbstat'); if (s) s.textContent = statText();
    const au = $('pbauto'); if (au) { au.textContent = `auto ${PB.auto ? 'on' : 'off'}`; au.classList.toggle('on', PB.auto); }
  };

  // one slot's card: the part, its bars and where it comes from, and its waveform
  const cardHTML = (r, side) => {
    const MX = H.MX, s = side === 'a' ? 0 : 1, p = r[side], ICON = H.ICON || {};
    const snap = MX.snaps[PB.i + s] || {}, info = (PB.info[s] || {}).slots || {};
    const head = `<div class="pbslot" data-pbside="${side}" data-pbslot="${esc(r.id)}">`;
    if (!p) {
      const there = (snap.slots || {})[r.id], word = PB.missing[side + ':' + r.id] ? 'missing' : there && (there.track != null || there.sample || BL.isRack(there)) && there.mute ? 'muted' : 'empty';
      return `${head}<div class="mxname">${BL.tnum(r.id)}${ICON[r.stem] || ''} ${esc(BL.tname(r.id, r.stem))}</div><div class="mxsrc"><span class="sub">${word}</span></div></div>`;
    }
    const I = info[r.id] || {}, sm = I.semis || 0, last = p.bar0 + Math.max(1, Math.round(p.n * (p.k || 1)));
    const nh = (p.steps || []).length, nb = p.n || 1, shotLine = () => `${nh} hit${nh > 1 ? 's' : ''} · ${nb} bar${nb > 1 ? 's' : ''}${(p.every || 1) > 1 ? ` every ${p.every}` : ''}${p.hold ? ' · held' : ''}${(p.pr || []).length ? ` · ${p.pr.length} pitch area${p.pr.length > 1 ? 's' : ''}` : ''}`;
    const line = BL.isShot(p) ? shotLine() : BL.isRack(p) ? `${p.pads.filter(x => x && x.sample && !x.mute).length} pads · ${p.n || 1} bar${(p.n || 1) > 1 ? 's' : ''}${(p.every || 1) > 1 ? ` every ${p.every}` : ''}` : `bars ${p.bar0 + 1}–${last}${I.src_bpm != null ? ` · from ${I.src_bpm} bpm` : ''}${PITCHED_STEMS.has(p.stem) && I.key ? ` · ${I.key}${sm ? ` ${sm > 0 ? '+' : ''}${sm} st` : ''}` : ''}${BL.swingText(I.swing)}${BL.alignText(p)}`;
    return `${head}<div class="mxname">${BL.tnum(r.id)}${ICON[p.stem] || ''} ${esc(BL.tname(r.id, p.stem))}</div>
     <div class="mxsrc" title="${esc(p.artist || '')} — ${esc(p.title || '')}"><b>${esc(p.artist || '')}</b> — ${esc(p.title || '')}<br><span class="sub">${line}</span></div>
     <div class="mxwave" data-pbwave="${side}:${esc(r.id)}"><canvas></canvas><i></i></div></div>`;
  };
  // the column between: a layer's style, when it changes, and its own slider
  const midHTML = r => {
    if (r.kind === 'same') {
      const da = r.a.db || 0, db = r.b.db || 0;
      return `<div class="pbsame">same in both${da !== db ? `<br><span class="sub">volume glides ${fmtDb(da)} → ${fmtDb(db)} dB</span>` : ''}</div>`;
    }
    if (r.kind === 'empty') return '<div class="pbsame">empty in both</div>';
    const L = PB.T.layers[r.id], T = PB.T.bars, h = T / 2, id = esc(r.id), p = PB.pos(r.id);
    const opt = (v, txt, cur) => `<option value="${v}"${v === cur ? ' selected' : ''}>${txt}</option>`;
    const win = PB.hand[r.id] != null ? '<span class="tag hot">by hand</span>'
      : `<select data-pbwin="${id}">${opt('all', `bars 1–${T}`, L.win)}${opt('first', `bars 1–${h}`, L.win)}${opt('second', `bars ${h + 1}–${T}`, L.win)}${opt('cut', `cut at bar ${h + 1}`, L.win)}</select>`;
    return `<div class="pbx"><div class="pbxrow"><select data-pbstyle="${id}">${opt('filter', 'filter handoff', L.style)}${opt('xfade', 'crossfade', L.style)}</select>${win}</div>
     <label class="pbab"><span>A</span><input type="range" min="0" max="100" step="1" value="${Math.round(p * 100)}" data-pbpos="${id}"><span>B</span></label></div>`;
  };

  const waveCol = stem => getComputedStyle(document.documentElement).getPropertyValue(BL.STEMVAR[stem] || '').trim() || '#8cc0da';
  const pbWaves = () => document.querySelectorAll('#pb [data-pbwave]').forEach(box => {
    const [side, id] = box.dataset.pbwave.split(':'), v = PB.voice(id, side), r = PB.rows.find(x => x.id === id);
    if (!v || !v.buf || !r) return;
    const part = r[side] || r.a || r.b, c = box.querySelector('canvas'), dpr = devicePixelRatio || 1;
    const W = Math.round(box.clientWidth * dpr), Hh = Math.round(34 * dpr); if (!W) return;
    c.width = W; c.height = Hh;
    const g = c.getContext('2d'), d = v.buf.getChannelData(0), step = d.length / W, m = new Float32Array(W);
    let pk = 0;
    for (let x = 0; x < W; x++) { let q = 0; for (let k = Math.floor(x * step), e = Math.min(d.length, Math.floor((x + 1) * step)); k < e; k += 3) q = Math.max(q, Math.abs(d[k])); m[x] = q; pk = Math.max(pk, q); }
    g.fillStyle = waveCol(part.stem);
    for (let x = 0; x < W; x++) { const hh = Math.max(1, m[x] / (pk || 1) * Hh); g.fillRect(x, (Hh - hh) / 2, 1, hh); }
    g.fillStyle = 'rgba(255,255,255,.28)';
    const nb = BL.isRack(part) || BL.isShot(part) ? Math.max(1, Math.round(v.buf.duration / H.barLenM())) : part.n;
    for (let b = 1; b < nb; b++) g.fillRect(Math.round(b / nb * W), 0, 1, Hh);   // bar lines
  });
  let pbRaf = 0;
  const pbHeads = () => {
    pbRaf = 0;
    if (!PB.on || !PB.playing || st.tab !== 'M') return;
    document.querySelectorAll('#pb [data-pbwave]').forEach(box => {
      const [side, id] = box.dataset.pbwave.split(':'), v = PB.voice(id, side), el = box.querySelector('i');
      if (!v || !v.buf || !el) return;
      const d = v.buf.duration, x = ((AC.currentTime - PB.t0) % d + d) % d / d;
      el.style.left = (x * 100).toFixed(2) + '%'; el.style.display = 'block';
    });
    pbRaf = requestAnimationFrame(pbHeads);
  };

  // the playback view, in place of the mixer while it is open
  BL.pbDraw = L => {
    if (!PB.on) return false;
    const MX = H.MX, LT = BL.LETTERS, i = PB.i;
    const key = MX.key || (PB.info[0] || {}).key || 'auto';
    const chips = MX.snaps.map((s, k) => { const nm = BL.nameOf(s);
      return `${k ? '<span class="snsep">›</span>' : ''}<button class="snchip${k === i || k === i + 1 ? ' on' : ''}" data-pbsn="${k}"${nm ? ` title="${esc(BL.said(k))}"` : ''}><b>${LT[k]}</b>${nm ? `<span class="snname">${esc(nm)}</span>` : ''}</button>`; }).join('');
    const pbName = k => { const nm = BL.nameOf(MX.snaps[k]); return nm ? `<span class="pbname">${esc(nm)}</span>` : ''; };
    const hold = BL.HOLDS.map(n => `<option value="${n}"${n === PB.hold ? ' selected' : ''}>${n} bars</option>`).join('');
    const ready = PB.ready && PB.T, w = ready ? sideWords() : ['going out', 'coming in'], ar = arrows();
    const btn = (id, [on, cls, txt]) => `<button class="${cls}" id="${id}"${on ? '' : ' disabled'}>${txt}</button>`;
    let rows = '';
    if (ready) {
      rows = PB.rows.map(r => `<div class="pb3" data-pbrow="${esc(r.id)}">${cardHTML(r, 'a')}${midHTML(r)}${cardHTML(r, 'b')}</div>`).join('');
      const bars = [2, 4, 8, 16].map(n => `<option value="${n}"${n === PB.T.bars ? ' selected' : ''}>${n} bars</option>`).join('');
      rows += `<div class="pb3">
       <div class="sub" style="align-self:center;text-align:right">moves every layer at once</div>
       <div class="pbx pbmaster"><div class="pbxrow" style="justify-content:space-between"><b>master</b>
         <label class="sub">over <select id="pbbars" style="flex:none">${bars}</select></label></div>
        <label class="pbab"><span>A</span><input type="range" id="pbm" min="0" max="100" step="1" value="${Math.round(PB.m * 100)}"><span>B</span></label></div>
       <div class="sub" id="pbstat" style="align-self:center">${statText()}</div>
      </div>`;
    }
    L.innerHTML = `<div class="mx" id="pb">
     <div class="mxtop pbhead">
      <button id="pbback">◂ mixer</button><span class="snlab">playing the strip</span>${chips}
      <button id="pbplay" class="${PB.playing ? 'on' : ''}">${PB.playing ? '■ stop' : '▶ play'}</button><span class="sub">${MX.bpm} bpm · ${esc(key)}</span><span style="flex:1"></span>
      <button id="pbauto" class="${PB.auto ? 'on' : ''}">auto ${PB.auto ? 'on' : 'off'}</button>
      <label class="sub">hold <select id="pbhold">${hold}</select></label>
     </div>
     <div class="pbscroll"><div class="pbgrid">
      <div class="pb3" style="margin-bottom:6px">
       <div class="pbside">${btn('pbprev', ar.prev)}<b class="pbletter${w[0] === 'silent' ? ' idle' : ''}">${LT[i]}</b>${pbName(i)}<span class="sub">${w[0]}</span></div>
       <div class="snlab" style="text-align:center;align-self:center">transition</div>
       <div class="pbside r"><span class="sub">${w[1]}</span>${pbName(i + 1)}<b class="pbletter${w[1] === 'next' ? ' idle' : ''}">${LT[i + 1]}</b>${btn('pbnext', ar.next)}</div>
      </div>
      ${rows}
     </div></div>
    </div>`;
    if (ready) { PB.paint(); pbWaves(); }
    if (PB.playing && !pbRaf) pbRaf = requestAnimationFrame(pbHeads);
    return true;
  };

  BL.init = hooks => {
    H = BL.H = hooks;
    if (!H.MX.duck || !H.MX.snaps) BL.adopt(H.MX, {});
    const L = $('list');
    // drag a snapshot onto another's place: before it when dropped on its left half, after it on its right
    let snDrag = null;
    L.addEventListener('dragstart', e => { const c = st.tab === 'M' && e.target.closest?.('[data-sn]'); if (!c) return; snDrag = +c.dataset.sn; e.dataTransfer.effectAllowed = 'move'; e.dataTransfer.setData('text/plain', 'snapshot'); });
    const snSide = (c, e) => { const r = c.getBoundingClientRect(); return e.clientX < r.left + r.width / 2 ? 0 : 1; };
    L.addEventListener('dragover', e => { const c = snDrag != null && e.target.closest?.('[data-sn]'); if (!c) return; e.preventDefault();
      document.querySelectorAll('.snchip.dropbefore,.snchip.dropafter').forEach(x => x.classList.remove('dropbefore', 'dropafter'));
      c.classList.add(snSide(c, e) ? 'dropafter' : 'dropbefore'); });
    L.addEventListener('drop', e => { const c = snDrag != null && e.target.closest?.('[data-sn]'); if (!c) return; e.preventDefault();
      const from = snDrag, at = +c.dataset.sn + snSide(c, e); snDrag = null; BL.move(from, at > from ? at - 1 : at); });
    L.addEventListener('dragend', () => { snDrag = null; document.querySelectorAll('.snchip.dropbefore,.snchip.dropafter').forEach(x => x.classList.remove('dropbefore', 'dropafter')); });
    L.addEventListener('click', e => {
      if (st.tab !== 'M') return;
      const t = e.target.closest('button'); if (!t) return;
      const ds = t.dataset;
      const MX = H.MX;
      if (ds.mxduckon) { const d = BL.duckOf(ds.mxduckon); d.on = d.on === false; H.apply(ds.mxduckon); H.save(); H.draw(); return; }
      if (t.id === 'sncap') { BL.capture(); return; }
      // copy a track to other snapshots: the ⋯ menu's item opens the picker under the track
      if (ds.mxcpsnap) { BL.cpOpen(ds.mxcpsnap); return; }
      if (ds.sncpx) { BL.cp = null; H.draw(); return; }
      if (ds.sncpq) { BL.cpQuick(ds.sncpq); return; }
      if (ds.sncpi != null) { BL.cpToggle(+ds.sncpi); return; }
      if (ds.sncpgo) { BL.cpGo(); return; }
      if (ds.sn != null) {   // a click brings it back, a double-click renames it
        const i = +ds.sn; clearTimeout(BL.snClick);
        if (e.detail > 1) { BL.renStart(i); return; }
        // (clicking the one you are on drops its changes: wait to see it is not the first click of a double-click)
        if (i === MX.snapSel && BL.changed()) { BL.snClick = setTimeout(() => BL.recall(i), 350); return; }
        BL.recall(i); return;
      }
      if (t.id === 'snren') { BL.renStart(MX.snapSel); return; }
      if (t.id === 'snloose' || t.closest('#snloose')) { BL.unloose(); return; }
      if (t.id === 'snrep') { BL.replace(MX.snapSel); return; }
      if (t.id === 'sndel') { BL.remove(MX.snapSel); return; }
      if (t.id === 'sndup') { BL.duplicate(MX.snapSel); return; }
      if (t.id === 'snleft') { BL.move(MX.snapSel, MX.snapSel - 1); return; }
      if (t.id === 'snright') { BL.move(MX.snapSel, MX.snapSel + 1); return; }
      if (t.id === 'snplay') { if (BL.keep()) H.save(); PB.open(0); return; }
      if (t.id === 'pbback') { PB.close(); return; }
      if (t.id === 'pbplay') { if (PB.playing && PB.auto) PB.setAuto(false); PB.play(!PB.playing); H.draw(); return; }
      if (t.id === 'pbauto') { PB.setAuto(!PB.auto); return; }
      // a hand switches auto off where it stands, then does what it does
      if (t.id === 'pbnext') { if (PB.auto) PB.setAuto(false); PB.advance(1); return; }
      if (t.id === 'pbprev') { if (PB.auto) PB.setAuto(false); PB.advance(-1); return; }
    });
    L.addEventListener('input', e => {
      if (st.tab !== 'M') return;
      const t = e.target, ds = t.dataset || {};
      // read the hand's value first: switching auto off repaints the sliders
      if (t.id === 'pbm') { const v = +t.value / 100; if (PB.auto) PB.setAuto(false); PB.setMaster(v); return; }
      if (ds.pbpos) { const v = +t.value / 100; if (PB.auto) PB.setAuto(false); PB.setHand(ds.pbpos, v); return; }
      if (t.id === 'snname' && BL.ren) BL.ren.v = t.value;
    });
    // a snapshot's name: Enter keeps it, Esc leaves it as it was, clicking elsewhere keeps it
    L.addEventListener('keydown', e => {
      if (e.key === 'Escape' && BL.cp && e.target.closest?.('.sncp')) { e.preventDefault(); BL.cp = null; H.draw(); return; }
      if (e.target.id !== 'snname' || !BL.ren) return;
      if (e.key === 'Enter') { e.preventDefault(); BL.rename(BL.ren.i, e.target.value); }
      else if (e.key === 'Escape') { e.preventDefault(); BL.ren = null; H.draw(); }
    });
    L.addEventListener('focusout', e => { if (e.target.id === 'snname' && BL.ren && e.target.isConnected) BL.rename(BL.ren.i, e.target.value); });
    L.addEventListener('change', e => {
      if (st.tab !== 'M') return;
      const t = e.target, ds = t.dataset || {};
      if (ds.pbpos) { H.draw(); return; }   // the "by hand" tag appears
      if (ds.pbstyle) { PB.setStyle(ds.pbstyle, t.value); return; }
      if (ds.pbwin) { PB.setWin(ds.pbwin, t.value); return; }
      if (t.id === 'pbbars') { PB.setBars(+t.value); return; }
      if (t.id === 'pbhold') { PB.setHold(+t.value); return; }
      if (ds.sncpover && BL.cp) { BL.cp.over = t.value === 'over'; H.draw(); return; }
    });
    window.CRATE.PB = BL.pb = PB;
  };

  window.BLEND = BL;
})();
// ---------- end of stem blends
// ---------- 🌫 breath, shown as Spatial FX (its movement: spatial modulation, "Modulate"): slow obscuring effects on
// the mashup's tracks (docs/plans/spatial-fx.md; the code, the data and saved mixes keep the name breath). Each track
// has its own knobs, set by hand like its reverb or delay: Hall, Distance, Wall, Width, Vowel and Shadow, all
// neutral until set (the sound as it is). Breathing is optional, for the whole mix: one conductor moves every track's knobs slowly
// between dry and where they are set, a few tracks at a time. mix/breath.py is the same maths for the Live set: the
// two agree number for number.
// A track with a knob set gets a breath stage between its chain's input and its EQ (BLEND.mkChain's core): the
// distance shelf, the wall's low-pass and body, the vowel peaks, the dry and (only while Hall is up) the dark hall,
// then width and balance, then the level. A tick every 200 ms sets every stage from its knobs (and the curves at the
// clock while the mix breathes: the mixer's since ▶ play, the strip's where its run is), always gliding, and starts or
// stops each track's shadow. A track with nothing set has no stage; one turned back to neutral loses it at once.
(function () {
  const BL = window.BLEND, BR = {};
  BR.FX = ['sub', 'wall', 'vowel', 'space', 'shadow'];   // the curves: sub moves Hall and Distance together
  // a track's knobs: key, its neutral value, the curve that breathes it, its name and what it does
  BR.KNOBS = ['hall', 'dist', 'wall', 'width', 'vowel', 'shadow'];
  BR.NEUTRAL = { hall: 0, dist: 0, wall: 0, width: 1, vowel: 0, shadow: 0 };
  BR.CURVE = { hall: 'sub', dist: 'sub', wall: 'wall', width: 'space', vowel: 'vowel', shadow: 'shadow' };
  BR.NAME = { hall: 'Hall', dist: 'Distance', wall: 'Wall', width: 'Width', vowel: 'Vowel', shadow: 'Shadow' };
  BR.TIP = {
    hall: 'how much of the track sits under a long dark hall (its consonants smear, it goes far back)',
    dist: 'further away: the highs above 1 kHz down (to -9 dB) and the level a little (to -2.5 dB)',
    wall: 'a gentle low-pass, as if through a wall: from above hearing down to 1.5 kHz at 60%, never below 1.1 kHz',
    width: 'narrower toward mono (100% is the track as it is); while the mix modulates its place in the stereo field wanders a little too',
    vowel: 'soft formant peaks of a vowel (it drifts between vowels while the mix modulates); on a voice with vibrato it can bring the vibrato forward',
    shadow: 'a copy of the part stretched into a wordless wash, under it (stem tracks)',
  };
  BR.ROLE_FX = { vocals: ['sub', 'wall', 'space', 'shadow'], vox: ['sub', 'wall', 'space'], other: ['sub', 'space'], pad: ['sub', 'space'],
    oneshot: ['sub', 'space'], tops: ['sub'], bass: ['sub'], drums: ['sub'], rack: ['sub'] };   // (an older mix's effects by kind)
  BR.ROLE_W = { vocals: 1.0, vox: 0.85, other: 0.6, pad: 0.6, oneshot: 0.6, tops: 0.4 };
  BR.ANCHORS = ['bass', 'drums', 'rack', 'skip'];
  const K = BR.K = { DT: 1, RATE: 0.02, INTRO_DRY: 8, INTRO: 60, CLEAR_IN: 45, CLEAR_OUT: 60, BUDGET: 1.25, BUDGET_N: 7, BUDGET_P: 0.8, BUDGET_MAX: 5, DEPTH: 0.8, SWING: 1, ANCHOR: 0.12,
    HORIZON: 3600, SUB_WET: 0.6, SUB_SHELF: -9, SUB_LEVEL: -2.5, WALL_TOP: 30000, WALL_HZ: 1500, WALL_AT: 0.6, WALL_FLOOR: 1100,
    WALL_BODY: 1, WALL_LEVEL: -1, WALL_Q: 0.6, BODY_HZ: 350, BODY_Q: 0.8, SHELF_HZ: 1000, VOWEL_DB: [4.5, 3.5, 2.5], VOWEL_Q: 2,
    SPACE_NARROW: 0.5, SPACE_BAL: 0.35, SHADOW_GAIN: 0.5,
    // the modulation's controls (mix/breath.py, the same limits): the rate, a track's speed and priority, the density, sync
    RATE_MIN: 0.0025, RATE_MAX: 0.08, SPEED_MIN: 0.25, SPEED_MAX: 4, PRIO_MIN: 0.25, PRIO_MAX: 4, DENSITY_MIN: 0.5, DENSITY_MAX: 3,
    SYNC_MAX_BARS: 512, SYNC_MIN: 30, SYNC_REF: 240 };
  BR.SYNC_BARS = [8, 16, 32, 64, 128];   // the cycles offered
  BR.RATES = [0.005, 0.01, 0.02, 0.03, 0.04, 0.06, 0.08];   // the mix's rates offered (a second)
  BR.TIMES = [0.25, 0.5, 0.75, 1, 1.5, 2, 3, 4];   // a track's speed and priority offered (times)
  BR.VOWELS = [[300, 870, 2240], [570, 840, 2410], [730, 1090, 2440], [530, 1840, 2480], [270, 2290, 3010]];   // u o a e i

  // ---------------------------------------------------------------- the conductor (mix/breath.py, the same maths)
  const fnv = s => { let h = 0x811c9dc5; for (let i = 0; i < s.length; i++) { h ^= s.charCodeAt(i); h = Math.imul(h, 0x01000193) >>> 0; } return h; };
  BR.rng = (...keys) => {
    let a = fnv(keys.join('|'));
    return () => { a |= 0; a = a + 0x6D2B79F5 | 0; let t = Math.imul(a ^ a >>> 15, 1 | a); t = t + Math.imul(t ^ t >>> 7, 61 | t) ^ t; return ((t ^ t >>> 14) >>> 0) / 4294967296; };
  };
  // three slow sines (mix/breath._osc): pc, the track's pace ([speed, cycle s, bar s]): free, the periods divided by its
  // speed; synced, the cycle times mult, its half and quarter, each starting on a bar line (the same draws either way)
  const osc = (r, n, lo, hi, offset = 0, pc = [1, null, null], mult = 1) => {
    let P = [0, 1, 2].map(() => lo + (hi - lo) * r()).sort((a, b) => b - a), ph;
    const u = [0, 1, 2].map(() => r()), amp = [1, 0.6, 0.4], [sp, cyc, bar] = pc;
    if (cyc) { P = [cyc * mult, cyc * mult / 2, cyc * mult / 4]; ph = u.map((x, j) => -2 * Math.PI * Math.floor(x * (P[j] / bar)) * bar / P[j]); }
    else ph = u.map(x => 2 * Math.PI * x);
    ph[0] += offset;
    const out = new Float64Array(n);
    for (let i = 0; i < n; i++) {
      const t = i * K.DT, tt = cyc ? t : t * sp;
      let s = 0;
      for (let j = 0; j < 3; j++) s += amp[j] * Math.sin(2 * Math.PI * tt / P[j] + ph[j]);
      out[i] = s / 2;
    }
    return out;
  };
  const smooth = x => { x = Math.max(0, Math.min(1, x)); return x * x * (3 - 2 * x); };
  const slew = (x, step) => { const y = new Float64Array(x.length); let v = 0; for (let i = 0; i < x.length; i++) { v = Math.min(v + step, Math.max(v - step, x[i])); y[i] = v; } return y; };
  BR.trackFx = (role, own) => { const fx = Array.isArray(own) ? own : (BR.ROLE_FX[role] || []); return BR.FX.filter(f => fx.includes(f)); };
  // v as a number in lo..hi; d when it is not a finite number (mix/breath._num)
  BR.num = (v, d, lo, hi) => { const x = v == null || v === '' ? NaN : Number(v); return Number.isFinite(x) ? Math.max(lo, Math.min(hi, x)) : d; };
  // the mix's breath, completed (mix/breath.config): v 2, knobs per track; v 1, a mix saved before the knobs (no "v":
  // on switched each kind's effects on, moved by the conductor; depth scaled them), kept as it was saved
  BR.config = c => {
    c = c && typeof c === 'object' ? c : {};
    const v = !Object.keys(c).length || c.v === 2 ? 2 : 1, s = parseInt(c.seed || 1, 10), sync = typeof c.sync === 'boolean' ? 0 : BR.num(c.sync, 0, 0, K.SYNC_MAX_BARS);
    return { v, on: c.on === true, depth: BR.num(c.depth, v === 2 ? K.SWING : K.DEPTH, 0, 1), seed: Number.isFinite(s) ? s : 1,
      clear: Array.isArray(c.clear) ? c.clear.filter(x => typeof x === 'string') : null,
      tracks: c.tracks && typeof c.tracks === 'object' ? c.tracks : {},
      rate: BR.num(c.rate, K.RATE, K.RATE_MIN, K.RATE_MAX), sync: sync >= 1 ? Math.floor(sync + 0.5) : null,
      density: BR.num(c.density, 1, K.DENSITY_MIN, K.DENSITY_MAX) };
  };
  BR.swing = cfg => { const c = BR.config(cfg); return c.v === 2 ? c.depth : 1; };   // how far below the knobs it breathes
  // a track's knobs (mix/breath.track): an older mix's breath, on, maps to the knobs at the depth its effects reached
  BR.track = (cfg, sid, role) => {
    const c = BR.config(cfg), own = c.tracks[sid] && typeof c.tracks[sid] === 'object' ? c.tracks[sid] : {};
    if (c.v === 2) {
      const k = {}; for (const n of BR.KNOBS) k[n] = BR.num(own[n], BR.NEUTRAL[n], 0, 1); k.breathe = own.breathe !== false;
      k.amount = BR.num(own.amount, 1, 0, 1); k.speed = BR.num(own.speed, 1, K.SPEED_MIN, K.SPEED_MAX); k.prio = BR.num(own.prio, 1, K.PRIO_MIN, K.PRIO_MAX);
      k.hold = Array.isArray(own.hold) ? BR.KNOBS.filter(n => own.hold.includes(n)) : [];
      return k;
    }
    const k = { ...BR.NEUTRAL, breathe: true, amount: 1, speed: 1, prio: 1, hold: [] };
    if (!c.on) return k;
    const fx = BR.trackFx(role, own.fx), q = c.depth * BR.num(own.depth, 1, 0, 1) * (BR.ANCHORS.includes(role) ? K.ANCHOR : 1);
    if (fx.includes('sub')) { k.hall = K.SUB_WET * q; k.dist = q; }
    if (fx.includes('wall')) k.wall = q;
    if (fx.includes('space')) k.width = 1 - K.SPACE_NARROW * q;
    if (fx.includes('vowel')) k.vowel = q;
    if (fx.includes('shadow')) k.shadow = q;
    k.fx = fx;
    return k;
  };
  // the curves a track's knobs ride: those of the knobs set away from neutral (mix/breath.moving)
  BR.moving = k => { if (k.fx) return k.fx.slice(); const on = new Set(BR.KNOBS.filter(n => Math.abs(k[n] - BR.NEUTRAL[n]) > 1e-9).map(n => BR.CURVE[n])); return BR.FX.filter(f => on.has(f)); };
  // the curves it rides while the mix modulates: less those whose every set knob is held (mix/breath.riding)
  BR.riding = k => { if (k.fx) return k.fx.slice(); const hold = k.hold || [], on = new Set(BR.KNOBS.filter(n => Math.abs(k[n] - BR.NEUTRAL[n]) > 1e-9 && !hold.includes(n)).map(n => BR.CURVE[n])); return BR.FX.filter(f => on.has(f)); };
  // how fast a track's curves move (mix/breath.pace): [speed, cycle s or null, bar s or null]
  BR.pace = (cfg, k, bpm) => {
    const c = BR.config(cfg), sp = k.speed ?? 1;
    if (c.sync && bpm > 0) {
      const bar = 240 / bpm; let cyc = Math.max(1, Math.floor(c.sync / sp + 0.5)) * bar;
      while (cyc < K.SYNC_MIN) cyc *= 2;
      return [Math.max(K.RATE_MIN, Math.min(K.RATE_MAX, K.RATE * K.SYNC_REF / cyc)) / K.RATE, cyc, bar];
    }
    return [Math.max(K.RATE_MIN, Math.min(K.RATE_MAX, c.rate * sp)) / K.RATE, null, null];
  };
  BR.envelope = (t, clears) => {
    let e = smooth((t - K.INTRO_DRY) / K.INTRO);
    for (const [c, dry] of clears || []) e *= t < c ? 1 - smooth((t - (c - K.CLEAR_IN)) / K.CLEAR_IN) : t < c + dry ? 0 : smooth((t - c - dry) / K.CLEAR_OUT);
    return e;
  };
  // how much "deep" n budgeted breathing tracks share (mix/breath.budget): BUDGET up to BUDGET_N, then growing slower than n
  BR.budget = (n, density = 1) => Math.min(K.BUDGET_MAX, K.BUDGET * Math.max(1, n / K.BUDGET_N) ** K.BUDGET_P) * density;
  // every breathing track's curves on the 1 s grid, 0 (dry) .. 1 (at its knobs): {n, cur: {slot: {curve: Float64Array, vowel_pos, y1, y2}}}
  BR.conduct = (cfg, tracks, horizon = K.HORIZON, clears = [], bpm = null) => {
    const c = BR.config(cfg), n = Math.ceil(Math.max(1, horizon) / K.DT) + 1, seed = c.seed, cur = {};
    if (!c.on) return { n, cur };
    const env = new Float64Array(n);
    for (let i = 0; i < n; i++) env[i] = BR.envelope(i * K.DT, clears);
    const rows = [];
    for (const [sid, role] of tracks) {
      const k = BR.track(c, sid, role), fx = k.breathe ? BR.riding(k) : [];
      if (!fx.length) continue;
      const pc = BR.pace(c, k, bpm);
      if (BR.ANCHORS.includes(role)) { rows.push({ sid, fx, a: null, pc }); continue; }
      const x = osc(BR.rng(seed, sid, 'desire'), n, 90, 280, 0, pc), w = (BR.ROLE_W[role] ?? 0.5) * k.prio, a = new Float64Array(n);
      for (let i = 0; i < n; i++) a[i] = smooth((x[i] + 0.3) / 0.9) * w;
      rows.push({ sid, fx, a, pc });
    }
    if (!rows.length) return { n, cur };
    const base = BR.budget(rows.filter(r => r.a).length), share = base * c.density;
    const total = new Float64Array(n), scale = new Float64Array(n), whole = new Float64Array(n);
    for (const r of rows) if (r.a) for (let i = 0; i < n; i++) total[i] += r.a[i];
    for (let i = 0; i < n; i++) { scale[i] = share / Math.max(share, total[i]); whole[i] = Math.min(1, total[i] * scale[i] / base); }
    for (const { sid, fx, a, pc } of rows) {
      const o = {};
      if (!a) {   // an anchor: as the whole mix breathes (slewed as an older mix's ANCHOR share of it was; slower, never faster)
        const lv = new Float64Array(n);
        for (let i = 0; i < n; i++) lv[i] = env[i] * whole[i];
        const b = slew(lv, K.RATE * Math.min(1, pc[0]) * K.DT / K.ANCHOR);
        for (const f of fx) o[f] = b;
      } else {
        fx.forEach((f, j) => {
          const y = osc(BR.rng(seed, sid, f), n, 90, 240, 2 * Math.PI * j / fx.length, pc), w = new Float64Array(n);
          for (let i = 0; i < n; i++) w[i] = Math.min(1, env[i] * a[i] * scale[i] * (0.15 + 0.85 * smooth((y[i] + 1) / 2)));
          o[f] = slew(w, K.RATE * pc[0] * K.DT);
        });
      }
      o.vowel_pos = osc(BR.rng(seed, sid, 'vowel_pos'), n, 200, 400, 0, pc, 2).map(v => 2 + 2 * v);
      o.y1 = osc(BR.rng(seed, sid, 'y1'), n, 70, 200, 0, pc, 2);
      o.y2 = osc(BR.rng(seed, sid, 'y2'), n, 70, 200, 0, pc, 2);
      cur[sid] = o;
    }
    return { n, cur };
  };
  BR.vowel = pos => {
    pos = Math.max(0, Math.min(4, pos));
    const i = Math.min(Math.floor(pos), 3), f = pos - i;
    return [0, 1, 2].map(k => Math.exp(Math.log(BR.VOWELS[i][k]) * (1 - f) + Math.log(BR.VOWELS[i + 1][k]) * f));
  };
  BR.wallHz = q => Math.max(K.WALL_FLOOR, K.WALL_TOP * Math.pow(K.WALL_HZ / K.WALL_TOP, q / K.WALL_AT));
  // a track's settings at time t (s) (mix/breath.params): its knobs k held (o null: the vowel at "a", no wander), or
  // moved by its curves o, read between grid points, between (1 - depth) of the knobs and the knobs. q: the curves now
  BR.paramsAt = (k, o, t, depth = K.SWING) => {
    const at = arr => { if (!arr) return 0; const x = Math.max(0, Math.min(arr.length - 1, t / K.DT)), i = Math.min(Math.floor(x), arr.length - 2); if (i < 0) return arr[0]; const f = x - i; return arr[i] * (1 - f) + arr[i + 1] * f; };
    const q = {}, hold = k.hold || [], amount = k.amount ?? 1, d = depth * amount;   // (the track's amount: its share of the swing)
    if (o) for (const f of BR.FX) if (o[f]) q[f] = at(o[f]);
    const m = f => f in q ? 1 - d * (1 - q[f]) : 1, mk = n => hold.includes(n) ? 1 : m(BR.CURVE[n]);   // (a held knob: where it is set)
    const pos = o && !hold.includes('vowel') ? at(o.vowel_pos) : 2, wd = o && !hold.includes('width'), y1 = wd ? at(o.y1) : 1, y2 = wd ? at(o.y2) : 0;
    const dist = k.dist * mk('dist'), wq = k.wall * mk('wall'), vq = k.vowel * mk('vowel'), nq = (1 - k.width) / K.SPACE_NARROW * mk('width');
    // the meter: how much of its knobs is on now (1: at them; 1 - depth x amount at the bottom of its swing)
    const lvl = Object.keys(q).length ? Math.max(...Object.values(q).map(v => 1 - d * (1 - v))) : 1;
    return { q, amount, lvl, sub_wet: k.hall * mk('hall'), shelf_db: K.SUB_SHELF * dist, level_db: K.SUB_LEVEL * dist + K.WALL_LEVEL * wq,
      lp_hz: BR.wallHz(wq), body_db: K.WALL_BODY * wq, f: BR.vowel(pos), g: K.VOWEL_DB.map(d => d * vq),
      width: Math.max(0, 1 - K.SPACE_NARROW * nq * (0.6 + 0.4 * y1)), balance: K.SPACE_BAL * nq * y2, shadow: K.SHADOW_GAIN * k.shadow * mk('shadow') };
  };

  // ---------------------------------------------------------------- the dark hall (mix/breath.hall_ir, the same arithmetic)
  const HALL = { pre: 0.030, length: 6.5, onset: 0.09, bands: [[250, 6.0], [1000, 5.0], [3000, 3.2], [null, 1.6]], lp: 5500, hp: 90 };
  BR.hallData = sr => {
    const pre = Math.floor(HALL.pre * sr), n = Math.ceil((HALL.pre + HALL.length) * sr), m = n - pre, out = [new Float64Array(n), new Float64Array(n)];
    const kk = f => Math.exp(-2 * Math.PI * f / sr), k1 = kk(250), k2 = kk(1000), k3 = kk(3000), klp = kk(HALL.lp), khp = kk(HALL.hp);
    const one = (x, k) => { const y = new Float64Array(x.length); let v = 0; for (let i = 0; i < x.length; i++) { v = (1 - k) * x[i] + k * v; y[i] = v; } return y; };
    for (let ch = 0; ch < 2; ch++) {
      let s = (7654321 + 99991 * ch) >>> 0;
      const x = new Float64Array(m);
      for (let i = 0; i < m; i++) { let u = 0; for (let j = 0; j < 4; j++) { s = (Math.imul(s, 1664525) + 1013904223) >>> 0; u += s / 4294967296; } x[i] = (u - 2) * 1.2; }
      const l1 = one(x, k1), l2 = one(x, k2), l3 = one(x, k3);
      let y = new Float64Array(m);
      for (let i = 0; i < m; i++) {
        const t = i / sr, d = rt => Math.pow(10, -3 * t / rt);
        y[i] = (l1[i] * d(6.0) + (l2[i] - l1[i]) * d(5.0) + (l3[i] - l2[i]) * d(3.2) + (x[i] - l3[i]) * d(1.6)) * (1 - Math.exp(-t / HALL.onset));
      }
      y = one(one(y, klp), klp);
      for (let r = 0; r < 2; r++) { const l = one(y, khp); for (let i = 0; i < m; i++) y[i] -= l[i]; }
      const f = Math.floor(0.5 * sr);
      for (let i = 0; i < f; i++) y[m - f + i] *= Math.cos(Math.PI / 2 * i / (f - 1));
      out[ch].set(y, pre);
    }
    let e = 0; for (const d of out) for (let i = 0; i < n; i++) e += d[i] * d[i];
    const g = 1 / Math.sqrt(e / 2);
    for (const d of out) for (let i = 0; i < n; i++) d[i] *= g;
    return out;
  };
  const halls = new WeakMap();
  BR.hallIR = ctx => {
    if (!halls.has(ctx)) {
      const d = BR.hallData(ctx.sampleRate), b = ctx.createBuffer(2, d[0].length, ctx.sampleRate);
      d.forEach((x, ch) => b.getChannelData(ch).set(x));
      halls.set(ctx, b);
    }
    return halls.get(ctx);
  };

  // ---------------------------------------------------------------- a chain's breath stage
  BR.QDB = q => 20 * Math.log10(q);   // (Web Audio's lowpass Q is in dB)
  // (the filters stay a-rate: stepped once a block, a gliding cutoff leaves a faint zipper; a held knob is not
  // automated at all once it is there, see setStage)
  BR.stage = ctx => {
    const g = v => { const n = ctx.createGain(); n.gain.value = v; return n; };
    const bq = (type, f, q, gain = 0) => { const n = ctx.createBiquadFilter(); n.type = type; n.frequency.value = f; n.Q.value = q; n.gain.value = gain; return n; };
    const inp = g(1); inp.channelCount = 2; inp.channelCountMode = 'explicit'; inp.channelInterpretation = 'speakers';
    const nyq = ctx.sampleRate / 2, shelf = bq('highshelf', K.SHELF_HZ, 0.7071), body = bq('peaking', K.BODY_HZ, K.BODY_Q),
      lp = bq('lowpass', nyq, BR.QDB(K.WALL_Q)), v = BR.VOWELS[2].map(f => bq('peaking', f, K.VOWEL_Q));
    const pre = [inp, shelf, body, lp, ...v];
    pre.forEach((n, i) => { if (i) pre[i - 1].connect(n); });
    const dry = g(1), wet = g(0), mix = g(1), split = ctx.createChannelSplitter(2), merge = ctx.createChannelMerger(2),
      LL = g(1), RL = g(0), LR = g(0), RR = g(1), lvl = g(1);
    v[2].connect(dry); dry.connect(mix); wet.connect(mix);
    mix.connect(split); split.connect(LL, 0); split.connect(RL, 1); split.connect(LR, 0); split.connect(RR, 1);
    LL.connect(merge, 0, 0); RL.connect(merge, 0, 0); LR.connect(merge, 0, 1); RR.connect(merge, 0, 1); merge.connect(lvl);
    const all = [...pre, dry, wet, mix, split, merge, LL, RL, LR, RR, lvl];
    return { ctx, in: inp, out: lvl, shelf, body, lp, v, dry, wet, cv: null, cvOff: 0, LL, RL, LR, RR, lvl, all, nyq, last: new Map() };
  };
  // the hall: a convolver only while Hall is up (one per track is the price of the hall going through the track's own
  // EQ and sends, as in Live); taken out once its share has glided to nothing
  const HALL_OFF = 1.5;   // s at none before the convolver goes
  let built = 0, ticking = false;   // halls made this tick: one a tick (a mix loading with many gets them a beat apart)
  const hall = (s, want, t) => {
    if (want && !s.cv && (!ticking || built < 1)) {
      const cv = s.ctx.createConvolver(); cv.normalize = false; cv.buffer = BR.hallIR(s.ctx);
      s.v[2].connect(cv); cv.connect(s.wet); s.cv = cv; built++;
    }
    if (want) s.cvOff = 0;
    else if (s.cv && !s.cvOff) s.cvOff = t;
    else if (s.cv && t - s.cvOff > HALL_OFF) { try { s.v[2].disconnect(s.cv); s.cv.disconnect(); } catch (e) { } s.cv = null; s.cvOff = 0; }
    return !!s.cv;
  };
  // a finite number in lo..hi, else d: no setting can reach a filter or a gain as NaN, Infinity or past its range
  const fin = (x, d, lo, hi) => Number.isFinite(x) ? Math.max(lo, Math.min(hi, x)) : d;
  BR.NEUTRAL_P = { sub_wet: 0, shelf_db: 0, level_db: 0, lp_hz: Infinity, body_db: 0, f: BR.VOWELS[2], g: [0, 0, 0], width: 1, balance: 0, shadow: 0 };
  // set a stage to these settings (null: neutral, which passes the sound as it is), gliding with time constant tc;
  // a parameter is told again only when its target moves (a held knob stops being automated once it is there)
  BR.setStage = (s, P, t, tc) => {
    P = P || BR.NEUTRAL_P;
    const go = (param, v) => { const was = s.last.get(param); if (was !== undefined && Math.abs(was - v) <= 1e-6 * Math.max(1, Math.abs(v))) return; s.last.set(param, v); param.setTargetAtTime(v, t, tc); };
    const top = s.nyq * 0.98, f = Array.isArray(P.f) ? P.f : BR.VOWELS[2], gs = Array.isArray(P.g) ? P.g : [0, 0, 0];
    go(s.shelf.gain, fin(P.shelf_db, 0, -24, 24)); go(s.body.gain, fin(P.body_db, 0, -24, 24));
    go(s.lp.frequency, P.lp_hz === Infinity ? s.nyq : fin(P.lp_hz, s.nyq, 20, s.nyq));
    s.v.forEach((n, k) => { go(n.frequency, fin(f[k], BR.VOWELS[2][k], 20, top)); go(n.gain, fin(gs[k], 0, -24, 24)); });
    let th = fin(P.sub_wet, 0, 0, 1) * Math.PI / 2;
    if (!hall(s, th > 1e-4, t)) th = 0;   // (no hall yet: the dry stays whole until it is there)
    const w = fin(P.width, 1, 0, 1), bal = fin(P.balance, 0, -1, 1);
    go(s.dry.gain, Math.cos(th)); go(s.wet.gain, Math.sin(th));
    const a = (1 + w) / 2, b = (1 - w) / 2, gl = Math.min(1, 1 - bal), gr = Math.min(1, 1 + bal);
    go(s.LL.gain, gl * a); go(s.RL.gain, gl * b); go(s.LR.gain, gr * b); go(s.RR.gain, gr * a);
    go(s.lvl.gain, Math.pow(10, fin(P.level_db, 0, -60, 12) / 20));
  };
  const attach = c => {
    if (c._br) return c._br;
    const s = BR.stage(c.in.context);
    const a=c.ordered?c.ports.spIn:c.in,b=c.ordered?c.ports.spOut:c.core;
    try { a.disconnect(b); } catch (e) { }
    if (a !== c.in || !c.idle) a.connect(s.in);   // (an idle chain's input stays on its sink: BLEND.idleWire)
    s.out.connect(b);
    c._br = s; s.idle = 0; s.fresh = true;   // (set at once the first time: it goes in before or as its part starts)
    return s;
  };
  const detach = c => {
    const s = c._br; if (!s) return;
    const a=c.ordered?c.ports.spIn:c.in,b=c.ordered?c.ports.spOut:c.core;
    try { a.disconnect(s.in); } catch (e) { }
    try { s.out.disconnect(b); } catch (e) { }
    if (a !== c.in || !c.idle) a.connect(b);
    [...s.all, ...(s.cv ? [s.cv] : [])].forEach(n => { try { n.disconnect(); } catch (e) { } });
    s.cv = null; c._br = null;
  };
  BR.detach = detach;
  BR.attach = attach;

  // ---------------------------------------------------------------- the clocks
  // the strip's run as auto plays it (mix/strip.py strip_plan): where each snapshot's hold starts, in beats
  BR.runStarts = MX => {
    const hold = BL.holdOf(MX.autoHold), out = []; let t = 0;
    (MX.snaps || []).forEach((s, i) => { out.push(t); t += hold * 4 + (i < MX.snaps.length - 1 ? ((MX.trans[i] || {}).bars || 8) * 4 : 0); });
    return { starts: out, hold, end: out.length ? out[out.length - 1] + hold * 4 : 0 };
  };
  // the clear points of the run: [(second, dry seconds)]; none set: the last snapshot (mix/breath.clear_points)
  BR.clears = (cfg, MX) => {
    const { starts, hold } = BR.runStarts(MX), L = BL.LETTERS, sec = 60 / MX.bpm, n = starts.length;
    const want = cfg.clear !== null ? cfg.clear : n > 1 ? [L[n - 1]] : [];
    return starts.map((s, i) => [i, s]).filter(([i]) => i > 0 && want.includes(L[i])).map(([, s]) => [s * sec, hold * 4 * sec]);
  };
  // every slot that plays in any snapshot, in order of first appearance, with its role (mix/breath.run_tracks)
  BR.runTracks = MX => {
    const seen = new Map();
    for (const s of MX.snaps || []) for (const id of s.order || Object.keys(s.slots || {})) {
      const p = (s.slots || {})[id];
      if (!seen.has(id) && p) seen.set(id, (s.roles || {})[id] || p.stem || id);
    }
    return [...seen];
  };
  const run = { R: 0, last: 0, open: false };
  // where the strip's run is, in seconds: exact while auto plays (it holds and moves on the audio clock); by hand the
  // master scrubs the transition, and a held snapshot's time runs on while it plays, up to its hold
  BR.runTime = () => {
    const H = BL.H, MX = H.MX, PB = BL.pb, now = AC.currentTime, { starts, hold } = BR.runStarts(MX), beat = 60 / MX.bpm;
    if (!run.open) { run.open = true; run.R = starts[PB.i] || 0; run.last = now; }
    const dt = PB.playing ? (now - run.last) / beat : 0; run.last = now;
    const i = PB.i, bars = ((MX.trans[i] || {}).bars || 8) * 4, s0 = starts[i] || 0;
    if (PB.auto && PB.ph && PB.ph.kind === 'hold') run.R = s0 + Math.max(0, Math.min(hold * 4, (now - PB.ph.from) / beat));
    else if (PB.m > 0 && PB.m < 1 || PB.auto && PB.ph) run.R = s0 + hold * 4 + PB.m * bars;
    else { const b = PB.m >= 1 ? (starts[i + 1] ?? s0 + hold * 4 + bars) : s0; run.R = Math.max(b, Math.min(b + hold * 4, run.R + dt)); }
    return run.R * beat;
  };
  BR.softUntil = 0;   // a setting just changed: everything glides in (not set at once) until then
  BR.skip = 0;   // the mixer's clock, moved on by "+1 min" (to hear further in without waiting; not saved)

  // ---------------------------------------------------------------- the curves, as the page needs them
  let memo = { key: null, val: null };
  const curvesFor = (cfg, tracks, horizon, clears, bpm) => {
    const key = JSON.stringify([cfg, tracks, Math.ceil(horizon), clears, bpm]);
    if (memo.key !== key) memo = { key, val: BR.conduct(cfg, tracks, horizon, clears, bpm) };
    return memo.val;
  };
  // what plays now: [{key, id, role, chain, part, semis, shadowIn}], the clock and, while the mix breathes, the curves.
  // fx: the mixer's effects on (dry: every stage neutral); on: the mix breathes
  const playing = () => {
    const H = BL.H; if (!H) return null;
    const MX = H.MX, PB = BL.pb, cfg = BR.config(MX.breath), fx = MX.fx !== false, on = cfg.on && fx, swing = BR.swing(cfg);
    if (PB && PB.on) {
      const tracks = BR.runTracks(MX), { end } = BR.runStarts(MX), t = BR.runTime();
      const owners = PB.playing ? [...PB.voices.values()].map(v => ({ key: v, id: v.id, role: tracks.find(x => x[0] === v.id)?.[1] || v.part?.stem || v.id, chain: v.chain, part: v.part, semis: v.semis, shadowIn: v.xf.in })) : [];
      return { cfg, fx, on, swing, t, owners, curves: on ? curvesFor(cfg, tracks, end * 60 / MX.bpm + 60, BR.clears(cfg, MX), MX.bpm) : null };
    }
    run.open = false;
    const tracks = MX.order.filter(id => MX.slots[id]).map(id => [id, H.role(id)]);
    const t = (MX.on && Number.isFinite(MX.t0) ? Math.max(0, AC.currentTime - MX.t0) : 0) + BR.skip;
    const owners = MX.on ? tracks.filter(([id]) => MX.slots[id]._c).map(([id, role]) => ({ key: 'm:' + id, id, role, chain: MX.slots[id]._c, part: MX.slots[id], semis: (window.CRATE.TR || {}).semis ? window.CRATE.TR.semis(MX.slots[id].semis || 0, MX.slots[id]) : 0, shadowIn: MX.slots[id]._c.in })) : [];
    return { cfg, fx, on, swing, t, owners, curves: on ? curvesFor(cfg, tracks, K.HORIZON, [], MX.bpm) : null };
  };

  // ---------------------------------------------------------------- shadows
  const shadows = new Map();     // owner key -> {req, src, g}
  const shadowBufs = new Map();  // request -> Promise<AudioBuffer> (the last few)
  const shadowReq = (o) => {
    const p = o.part;
    if (!p || p.track == null || BL.isRack(p) || BL.isShot(p)) return null;
    return { track: p.track, stem: o.role, bar0: p.bar0, n: p.n, k: p.k || 1, bpm: BL.H.MX.bpm, semis: o.semis || 0, legacy: !!p.legacyLoop,
      cond: p.cond, tune: window.TRACKS.tuneReq(p, BL.H.MX.key || (BL.H.MX.info || {}).key), cut: p.cut && p.cut.length ? p.cut : undefined, xf: p.xf || undefined, pr: p.pr && p.pr.length ? p.pr : undefined };
  };
  BR.shadowBuf = req => {
    const k = JSON.stringify(req);
    if (!shadowBufs.has(k)) {
      const pr = (async () => { const r = await window.CRATE.api('api/stems/shadow', req); return AC.decodeAudioData(await (await fetch(url(r.url))).arrayBuffer()); })();
      pr.catch(() => shadowBufs.delete(k));
      shadowBufs.set(k, pr);
      while (shadowBufs.size > 6) shadowBufs.delete(shadowBufs.keys().next().value);
    }
    return shadowBufs.get(k);
  };
  const stopShadow = key => {
    const s = shadows.get(key); if (!s) return;
    shadows.delete(key);
    if (s.src) { const t = AC.currentTime; try { s.g.gain.cancelScheduledValues(t); s.g.gain.setTargetAtTime(0, t, 0.3); s.src.stop(t + 2); } catch (e) { } setTimeout(() => { try { s.g.disconnect(); } catch (e) { } }, 2500); }
  };
  const runShadow = (o, gain, t) => {
    const req = shadowReq(o), rk = JSON.stringify(req);
    let s = shadows.get(o.key);
    if (s && s.rk !== rk) { stopShadow(o.key); s = null; }
    if (!req) return;
    if (!s) {
      s = { rk, src: null, g: null, gain };
      shadows.set(o.key, s);
      BR.shadowBuf(req).then(buf => {
        if (shadows.get(o.key) !== s) return;
        const now = AC.currentTime, src = AC.createBufferSource(), g = AC.createGain(), d = buf.duration;
        src.buffer = buf; src.loop = true; g.gain.value = 0; src.connect(g); g.connect(o.shadowIn);
        src.start(now + 0.05, ((t % d) + d) % d);
        s.src = src; s.g = g;
        g.gain.setTargetAtTime(s.gain, now + 0.05, 1.5);
      }).catch(() => { if (shadows.get(o.key) === s) s.failed = true; });
      return;
    }
    s.gain = gain;
    if (s.g) s.g.gain.setTargetAtTime(gain, AC.currentTime, 0.4);
  };

  // ---------------------------------------------------------------- the tick
  let lastT = null;
  const SETTLE = 1.5;   // s a stage takes to glide back to neutral before it comes out
  BR.now = null;   // what the tick last set: {t, tracks: {slot: params}} (the readout and the tests read it)
  BR.tick = () => {
    const S = playing(); if (!S) return;
    const now = AC.currentTime, seen = new Set(), state = { t: S.t, tracks: {} };
    built = 0; ticking = true;
    try { tickOwners(S, now, seen, state); } finally { ticking = false; }
    [...shadows.keys()].forEach(k => { if (!seen.has(k)) stopShadow(k); });
    BR.now = state;
    BR.paint(S);
  };
  const tickOwners = (S, now, seen, state) => {
    // a jump in the clock (the master dragged, +1 min) glides over a second or so, not at once
    const tc = lastT != null && Math.abs(S.t - lastT) > 2 ? 1.2 : 0.25;
    lastT = S.t;
    for (const o of S.owners) {
      const c = o.chain; if (!c || !c.core) continue;
      const k = BR.track(S.cfg, o.id, o.role);
      if (!S.fx || !BR.moving(k).length) {   // nothing set (or the mixer dry): neutral, then out
        const s = c._br;
        if (s) { if (!s.idle) { s.idle = now; BR.setStage(s, null, now, 0.25); } else if (now - s.idle > SETTLE) detach(c); }
        continue;
      }
      const cur = S.on && S.curves ? S.curves.cur[o.id] || null : null, P = BR.paramsAt(k, cur, S.t, S.swing), s = attach(c);
      s.idle = 0;
      BR.setStage(s, P, now, s.fresh && now > BR.softUntil ? 0.005 : Math.max(tc, now < BR.softUntil ? 1.2 : 0));
      s.fresh = false;
      state.tracks[o.id] = P;
      if (P.shadow > 0.001 || shadows.has(o.key)) { seen.add(o.key); runShadow(o, P.shadow, S.t); }
    }
  };
  setInterval(() => { try { BR.tick(); } catch (e) { console.error('breath', e); } }, 200);
  BR.kick = () => { try { BR.tick(); } catch (e) { console.error('breath', e); } };

  // ---------------------------------------------------------------- the controls
  const H = () => BL.H;
  // an older mix's breath as knobs (v 2), the first time anything of it is changed: the knobs at the depth its
  // effects reached, breathing as it was, the swing at 100% (its depth is in the knobs). It sounds the same
  BR.upgrade = (MX, b) => {
    const c = BR.config(b), out = { v: 2, on: c.on };
    if (!b || !Object.keys(b).length) return out;
    if (b.seed != null) out.seed = c.seed;
    if (c.clear) out.clear = c.clear;
    const run = new Map(BR.runTracks(MX)), ids = [...new Set([...MX.order.filter(id => MX.slots[id]), ...run.keys()])], tracks = {};
    for (const id of ids) {
      const k = BR.track(c, id, MX.slots[id] ? H().role(id) : run.get(id)), t = {};
      for (const n of BR.KNOBS) if (Math.abs(k[n] - BR.NEUTRAL[n]) > 1e-9) t[n] = k[n];
      if (Object.keys(t).length) tracks[id] = t;
    }
    if (Object.keys(tracks).length) out.tracks = tracks;
    return out;
  };
  const cfgOf = MX => (MX.breath && typeof MX.breath === 'object' && MX.breath.v === 2 ? MX.breath : (MX.breath = BR.upgrade(MX, MX.breath)));
  // a knob of a track, 0..1 (the knobs of TR.P's br* numbers)
  BR.get = (id, n) => BR.track(H().MX.breath, id, H().role(id))[n];
  // a track's modulation settings: their defaults (absent when at them) and ranges
  BR.MOD = { amount: [1, 0, 1], speed: [1, K.SPEED_MIN, K.SPEED_MAX], prio: [1, K.PRIO_MIN, K.PRIO_MAX] };
  BR.put = (id, n, v) => {
    const MX = H().MX, b = cfgOf(MX), tr = (b.tracks = b.tracks || {}), t = (tr[id] = tr[id] || {});
    if (n === 'breathe') { if (v === false) t.breathe = false; else delete t.breathe; }
    else if (n === 'hold') { const h = BR.KNOBS.filter(x => Array.isArray(v) && v.includes(x)); if (h.length) t.hold = h; else delete t.hold; }
    else if (BR.MOD[n]) { const [d, lo, hi] = BR.MOD[n]; v = BR.num(v, d, lo, hi); if (Math.abs(v - d) < 1e-9) delete t[n]; else t[n] = v; }
    else { v = BR.num(v, BR.NEUTRAL[n], 0, 1); if (Math.abs(v - BR.NEUTRAL[n]) < 1e-9) delete t[n]; else t[n] = v; }
    if (!Object.keys(t).length) delete tr[id];
    if (!Object.keys(tr).length) delete b.tracks;
    const btn = document.querySelector(`[data-mxbr="${CSS.escape(id)}"]`);
    if (btn) { const on = BR.setOn(id).length > 0; btn.setAttribute('aria-pressed', on); btn.closest('.brdev').classList.toggle('mxoff', !on); }
    queueMicrotask(BR.kick);   // (heard at once: the next tick sets it)
  };
  BR.setOn = id => { const k = BR.track(H().MX.breath, id, H().role(id)); return BR.KNOBS.filter(n => Math.abs(k[n] - BR.NEUTRAL[n]) > 1e-9); };
  BR.say = (n, v) => n === 'wall' ? (v ? `${(BR.wallHz(v) / 1000).toFixed(BR.wallHz(v) < 10000 ? 1 : 0)} kHz` : 'off') : `${Math.round(v * 100)}%`;
  // saved with the mix only once something of it was set (an older mix, or one never touched, saves as before)
  BR.saved = MX => MX.breath && (MX.breath.on || MX.breath.seed || MX.breath.depth != null || MX.breath.clear || MX.breath.rate != null || MX.breath.sync != null || MX.breath.density != null || Object.keys(MX.breath.tracks || {}).length) ? MX.breath : undefined;
  BR.adopt = (MX, b) => { MX.breath = b && typeof b === 'object' ? JSON.parse(JSON.stringify(b)) : undefined; };
  BR.sigPart = MX => { const b = BR.saved(MX); return b ? { breath: b } : {}; };
  BR.exportCfg = MX => BR.saved(MX);   // (the server maps an older mix's as the page does: mix/breath.track)
  const pct = v => Math.round(v * 100);
  // the modulation's pace, as the top bar's choice: "r:<rate>" (free) or "s:<bars>" (with the bars)
  BR.rateSay = r => `${+(r * 100).toFixed(2)} %/s`;
  BR.paceTip = c => `how fast the modulation moves (${c.sync ? `with the bars: ${c.sync}-bar cycles` : `free: ${BR.rateSay(c.rate)}`}). Free: the most any knob moves in a second (2 %/s, a full swing in about a minute, is the default; 8 %/s at the most, so it always glides). With the bars: its slow swells last a cycle of whole bars and start on bar lines, so it repeats with the music (a cycle under ${K.SYNC_MIN} s is doubled)`;
  BR.densTip = v => `how many tracks go deep at once: ${pct(v)}%. 100% is a few at a time (one, now and then two); lower, one at a time and not as deep; higher, many together`;
  const paceHTML = c => {
    const rates = [...new Set([...BR.RATES, c.rate])].sort((a, b) => a - b), bars = [...new Set([...BR.SYNC_BARS, ...(c.sync ? [c.sync] : [])])].sort((a, b) => a - b);
    const opt = (v, label, on) => `<option value="${v}"${on ? ' selected' : ''}>${label}</option>`;
    return `<select id="brpace" aria-label="Modulation speed" title="${BR.paceTip(c)}">
      <optgroup label="free">${rates.map(r => opt('r:' + r, BR.rateSay(r), !c.sync && Math.abs(r - c.rate) < 1e-12)).join('')}</optgroup>
      <optgroup label="with the bars">${bars.map(n => opt('s:' + n, `${n} bars`, c.sync === n)).join('')}</optgroup></select>`;
  };
  BR.topHTML = () => {
    const MX = H().MX, c = BR.config(MX.breath), L = BL.LETTERS, n = (MX.snaps || []).length, sw = pct(BR.swing(c));
    const clear = c.clear !== null ? c.clear : n > 1 ? [L[n - 1]] : [];
    return `<span class="mxbr${c.on ? ' on' : ''}" title="spatial modulation: every track's Spatial FX knobs (Hall, Distance, Wall, Width, Vowel, Shadow: on each track's Spatial FX) move slowly between dry and where you set them, a few tracks at a time, starting dry. Off, they stay where you set them">
      <button id="bron" class="${c.on ? 'on' : ''}" aria-pressed="${c.on}">Modulate ${c.on ? 'on' : 'off'}</button>${c.on ? `
      <input type="range" id="brdepth" min="0" max="100" step="5" value="${sw}" aria-label="Modulation depth" title="how far below your settings it modulates: ${sw}% (100%: down to dry)">
      ${paceHTML(c)}
      <input type="range" id="brdens" min="${pct(K.DENSITY_MIN)}" max="${pct(K.DENSITY_MAX)}" step="25" value="${pct(c.density)}" aria-label="Modulation density" title="${BR.densTip(c.density)}">
      <button id="brseed" class="tbtn" title="other weather: the same knobs, modulating at other times (weather ${c.seed})">🎲</button>
      ${n > 1 ? `<span class="brclear" title="clear at: dry by the time the strip reaches these snapshots, and through their hold">${MX.snaps.map((_, i) => i ? `<button class="tbtn${clear.includes(L[i]) ? ' on' : ''}" data-brclear="${L[i]}" title="clear at ${esc(BL.said(i))}">${L[i]}</button>` : '').join('')}</span>` : ''}
      <button id="brskip" class="tbtn" title="move the mixer's modulation on a minute (it starts dry: to hear it without waiting)">+1 min</button>
      <output id="brnow"></output>` : ''}</span>`;
  };
  // a track's Breath: lit when a knob is set, a meter of how far it breathes now; its menu has the knobs, each a
  // number like the track's reverb or delay, and whether the track breathes with the mix
  BR.trackHTML = id => {
    const MX = H().MX, TR = window.TRACKS, p = MX.slots[id], k = BR.track(MX.breath, id, H().role(id)), set = BR.setOn(id), open = true;
    const stem = p && p.track != null && !BL.isRack(p) && !BL.isShot(p);
    const knobs = BR.KNOBS.filter(n => n !== 'shadow' || stem || set.includes('shadow'));
    // its modulation (while the mix modulates, or once something of it is set): how far, how fast, its priority, which knobs move
    const own = (BR.config(MX.breath).tracks || {})[id] || {}, modSet = ['amount', 'speed', 'prio', 'hold'].some(n => own[n] != null);
    const mod = BR.config(MX.breath).on || modSet ? `<div class="brmod${k.breathe ? '' : ' mxoff'}" data-brmod="${id}"><span class="brmodh" title="how this track moves when the mix modulates">Modulation</span>
      ${['amt', 'spd', 'prio'].map(x => `<div class="trdev" data-dev="br${x}">${TR.num(id, 'br' + x, { amt: 'amount', spd: 'speed', prio: 'priority' }[x])}</div>`).join('')}
      <div class="brmoves" title="which knobs move when the mix modulates; one switched off stays where you set it while the others move">${knobs.map(n => `<button type="button" class="tbtn${set.includes(n) ? '' : ' unset'}" data-brhold="${id}" data-brknob="${n}" aria-pressed="${!k.hold.includes(n)}" title="${BR.NAME[n]} ${k.hold.includes(n) ? 'stays where you set it' : 'moves'} when the mix modulates${set.includes(n) ? '' : ' (not set: nothing to move yet)'}">${BR.NAME[n]}</button>`).join('')}</div></div>` : '';
    const no = (MX.num || {})[id], pop = open ? `<div class="brcontrols">
      ${knobs.map(n => `<div class="trdev${set.includes(n) ? '' : ' mxoff'}" data-dev="br${n}">${TR.num(id, 'br' + n, BR.NAME[n])}</div>`).join('')}
      ${mod?`<details class="bradvanced" ${MX.brAdvanced?'open':''}><summary>Modulation</summary>${mod}</details>`:''}
      <div class="brrow"><button type="button" class="trtoggle" data-brbreathe="${id}" aria-pressed="${k.breathe}" title="when the mix modulates, this track's knobs move with it; off, they stay where you set them">Modulates</button>
      <button type="button" class="tbtn" data-brdef="${id}" title="every Spatial FX knob back to neutral (the track as it is) and its modulation settings back to their defaults">reset</button></div></div>` : '';
    const say = set.length ? set.map(n => `${BR.NAME[n]} ${BR.say(n, k[n])}`).join(', ') : 'nothing set';
    return `<div class="trdev brdev${set.length?'':' mxoff'}" data-dev="breath"><b>Spatial FX${BR.config(MX.breath).on?`<i class="brmeter" data-brm="${id}"></i>`:''}</b>${pop}</div>`;

  };
  document.addEventListener('toggle',e=>{if(e.target.matches?.('.bradvanced')&&H())H().MX.brAdvanced=e.target.open},true);
  BR.paint = S => {
    const out = document.getElementById('brnow'), tracks = (BR.now || {}).tracks || {}, deep = P => Math.max(0, ...Object.values(P.q)) * (P.amount ?? 1);   // (how deep the conductor has it, times its amount)
    const now = Object.entries(tracks).map(([id, P]) => [id, deep(P)]).filter(([, v]) => v > 0.05).sort((a, b) => b[1] - a[1]);
    if (out) out.title = out.textContent = !S.on ? '' : !S.owners.length ? 'stopped' : !Object.keys(tracks).length ? 'no knobs set' : now.length ? now.slice(0, 2).map(([id, v]) => `${(H().MX.num || {})[id] ? H().MX.num[id] + ' ' : ''}${BL.tname(id, H().role(id) === id ? id : (BL.KINDNAME[H().role(id)] || id))} ${pct(v)}%`).join(' · ') : 'dry';
    document.querySelectorAll('[data-brm]').forEach(el => { const P = tracks[el.dataset.brm]; el.style.setProperty('--v', P && Object.keys(P.q).length ? P.lvl.toFixed(3) : 0); });   // (how much of its knobs is on: its amount and the depth counted)
  };
  const changed = (redraw = true) => { BR.softUntil = AC.currentTime + 3; H().save(); if (redraw) H().draw(); BR.kick(); };
  document.addEventListener('click', e => {
    if (typeof st === 'undefined' || st.tab !== 'M' || !H()) return;
    const t = e.target.closest && e.target.closest('button'); if (!t) return;
    const MX = H().MX, ds = t.dataset;
    if (t.id === 'bron') { const b = cfgOf(MX); b.on = !b.on; if (b.on && b.seed == null) b.seed = 1; changed(); return; }
    if (t.id === 'brseed') { const b = cfgOf(MX); b.seed = (BR.config(b).seed % 997) + 1; changed(); return; }
    if (t.id === 'brskip') { BR.skip += 60; BR.kick(); return; }
    if (ds.brclear) {
      const b = cfgOf(MX), n = (MX.snaps || []).length, cur = BR.config(b).clear ?? (n > 1 ? [BL.LETTERS[n - 1]] : []);
      b.clear = cur.includes(ds.brclear) ? cur.filter(x => x !== ds.brclear) : [...cur, ds.brclear].sort();
      changed(); return;
    }

    if (ds.brbreathe) { BR.put(ds.brbreathe, 'breathe', !BR.get(ds.brbreathe, 'breathe')); changed(); return; }
    if (ds.brhold) { const h = BR.get(ds.brhold, 'hold'), n = ds.brknob; BR.put(ds.brhold, 'hold', h.includes(n) ? h.filter(x => x !== n) : [...h, n]); changed(); return; }
    if (ds.brdef) { const b = cfgOf(MX); if (b.tracks) { delete b.tracks[ds.brdef]; if (!Object.keys(b.tracks).length) delete b.tracks; } changed(); return; }
  });
  document.addEventListener('change', e => {
    if (typeof st === 'undefined' || st.tab !== 'M' || !H()) return;
    const t = e.target, MX = H().MX;
    if (t.id === 'brdepth') { cfgOf(MX).depth = +t.value / 100; changed(); }
    if (t.id === 'brdens') { const b = cfgOf(MX), v = BR.num(+t.value / 100, 1, K.DENSITY_MIN, K.DENSITY_MAX); if (Math.abs(v - 1) < 1e-9) delete b.density; else b.density = v; changed(); }
    if (t.id === 'brpace') {
      const b = cfgOf(MX), [kind, x] = t.value.split(':');
      if (kind === 's') b.sync = +x;
      else { delete b.sync; const r = BR.num(+x, K.RATE, K.RATE_MIN, K.RATE_MAX); if (Math.abs(r - K.RATE) < 1e-12) delete b.rate; else b.rate = r; }
      changed();
    }
  });
  document.addEventListener('input', e => {
    const t = e.target;
    if (t && t.id === 'brdepth') t.title = `how far below your settings it modulates: ${t.value}% (100%: down to dry)`;
    if (t && t.id === 'brdens') t.title = BR.densTip(+t.value / 100);
  });
  window.BREATH = BR;
})();
// ---------- end of breath
// ---------- Mashup tracks: loop, waveform and controls
(() => {
  const TR = {};
  const clamp = (x, lo, hi) => Math.max(lo, Math.min(hi, x));
  const step = k => k === 2 ? 2 : 1;
  const nOf = (s, k) => s / k;
  // a loop's place in its song moves in whole bars, or in half or quarter bars with the track's snap at ½ or ¼ (p.half:
  // the menu; true or 0.5 = ½, 0.25 = ¼); its length stays whole mixer bars. A part bar is that far between its bar
  // lines (stems.render: bar0 12.5, 12.25)
  const halves = x => Math.round(x * 4) / 4;
  TR.snapOf = p => p?.half ? (p.half === 0.25 ? 0.25 : 0.5) : 1;

  TR.MAXN = 16;
  TR.srcBars = (n, k = 1) => Math.max(1, Math.round(n * k));
  TR.floorBar = (bars, t) => {
    let lo = 0, hi = bars.length - 1;
    while (hi - lo > 1) {
      const mid = Math.floor((lo + hi) / 2);
      if (bars[mid] <= t) lo = mid;
      else hi = mid;
    }
    return lo;
  };
  TR.nearLine = (bars, t) => {
    const i = TR.floorBar(bars, t);
    return t - bars[i] < bars[i + 1] - t ? i : i + 1;
  };
  const snapped = (length, available, k) => {
    const stride = step(k);
    const limit = Math.min(TR.MAXN * k, Math.floor(available / stride) * stride);
    return clamp(Math.round(length / stride) * stride, Math.min(stride, available), limit || available);
  };
  TR.resizeEnd = (p, line, nb) => {
    const k = p.k || 1, bar0 = clamp(p.bar0, 0, nb - 1);
    const s = snapped(line - bar0, nb - bar0, k);
    return { bar0, n: Math.max(1, nOf(s, k)) };
  };
  TR.resizeStart = (p, line, nb) => {
    const k = p.k || 1, end = Math.min(nb, p.bar0 + TR.srcBars(p.n, k));
    const s = snapped(end - line, end, k);
    return { bar0: end - s, n: Math.max(1, nOf(s, k)) };
  };
  TR.moveTo = (p, bar, nb) => {
    const k = p.k || 1;
    const n = clamp(p.n, 1, Math.min(TR.MAXN, Math.floor(nb / k)));
    return { bar0: clamp(halves(bar), 0, nb - TR.srcBars(n, k)), n };
  };
  TR.nudge = (p, d, nb) => TR.moveTo(p, p.bar0 + d * step(p.k) * TR.snapOf(p), nb);
  TR.grow = (p, d, nb) => TR.resizeEnd(p, p.bar0 + TR.srcBars(p.n, p.k) + d * step(p.k), nb);
  TR.hit = (xa, xb, px) => {
    const a = Math.abs(px - xa), b = Math.abs(px - xb);
    if (b <= 7 && b <= a) return 'end';
    if (a <= 7) return 'start';
    return px > xa && px < xb ? 'move' : 'out';
  };
  TR.pan = (v0, v1, dt, dur) => {
    const w = Math.min(v1 - v0, dur), a = clamp(v0 + dt, 0, dur - w);
    return [a, a + w];
  };
  TR.zoom = (v0, v1, at, f, dur, minSpan) => {
    const w = v1 - v0, span = clamp(w * f, Math.min(minSpan, dur), dur);
    const a = v0 + at * (w - span);
    return TR.pan(a, a + span, 0, dur);
  };
  TR.loopView = (a, b, barLen, dur) => {
    const pad = Math.max(barLen * 2, b - a);
    return [Math.max(0, a - pad), Math.min(dur, b + pad)];
  };
  TR.barsText = p => {
    if (p.cut && p.cut.length) {
      const total = p.cut.reduce((t, c) => t + TR.pieceBars(c), 0) / (p.k || 1);
      return `${p.cut.length} piece${p.cut.length === 1 ? '' : 's'} · ${Number(total.toFixed(2))} bar${total === 1 ? '' : 's'}`;
    }
    const s = Math.min(TR.srcBars(p.n, p.k), (p.bars || Infinity) - p.bar0);
    const bars = s === 1 ? `bar ${p.bar0 + 1}` : `bars ${p.bar0 + 1}–${p.bar0 + s}`;
    return `${bars} · ${p.n} bar${p.n === 1 ? '' : 's'}`;
  };
  TR.semis = (keySemis, p) => keySemis + (p.ct || 0) / 100;
  // Tune on a Vocals track (rendered by the server: mix/render.py _tuned): p.tune {amt: Strength 0..1, spd: Glide in ms,
  // off: switched off, its settings kept}; tuneSig: what it does, '' when nothing; tuneReq: as a render request carries
  // it, with the key it pulls to (the mixer's); tuneKey: the same as text (a stem one-shot's name: stems.tune_key)
  TR.tuneOn = p => !!(p && p.tune && !p.tune.off && p.tune.amt > 0);
  TR.tuneSig = p => TR.tuneOn(p) ? `${p.tune.amt}/${p.tune.spd || 0}` : '';
  TR.tuneReq = (p, key) => TR.tuneOn(p) && key ? { amt: p.tune.amt, spd: p.tune.spd || 0, key } : undefined;
  TR.tuneKey = (p, key) => { const t = TR.tuneReq(p, key); return t ? `${t.amt}-${t.spd}-${t.key}` : ''; };
  // pitch areas of a one-shot, pad or pitched stem track: [[a, b, semis], ...] in 16th steps of one pass of its cycle
  // or of its loop as it plays (L steps: TR.prLen; a splice's pieces one after the other), sorted, not overlapping (a
  // later area wins), equal neighbours merged, 0 dropped (stems.clean_pr). prSet is pure.
  // A one-shot or pad track's areas can begin and end on a quarter of a step (a 64th note); a stem's are on whole steps.
  // An area's shift is to a cent (2.25: up 2 st 25 ct; whole semitones stay whole numbers).
  TR.prClean = (pr, L) => {
    L = Math.max(0, L | 0);
    const rows = (pr || []).map(([a, b, s]) => [Math.round(+a * 4) / 4, Math.round(+b * 4) / 4, Math.max(-12, Math.min(12, Math.round((+s || 0) * 100) / 100))]);
    const q = rows.some(([a, b]) => a % 1 || b % 1) ? 4 : 1, at = new Array(L * q).fill(0), out = [];
    rows.forEach(([a, b, s]) => { for (let i = Math.max(0, Math.round(a * q)); i < Math.min(L * q, Math.round(b * q)); i++) at[i] = s; });
    at.forEach((s, i) => { const l = out[out.length - 1]; if (l && l[1] === i && l[2] === s) l[1] = i + 1; else if (s) out.push([i, i + 1, s]); });
    return q === 1 ? out : out.map(([a, b, s]) => [a / q, b / q, s]);
  };
  TR.prFine = pr => (pr || []).some(([a, b]) => a % 1 || b % 1);
  TR.prSet = (pr, a, b, semis, L) => TR.prClean([...(pr || []), [a, b, semis]], L);
  TR.prAt = (pr, step) => { for (const [a, b, s] of pr || []) if (step >= a && step < b) return s; return 0; };
  TR.prKey = pr => (pr || []).map(([a, b, s]) => `${a}-${b}${s > 0 ? '+' : ''}${s}`).join(',');
  TR.prS = s => `${s > 0 ? '+' : ''}${s}`;  // (an area's shift, short: +3, +2.25)
  TR.prLen = (p, os) => os || !(p.cut && p.cut.length) ? 16 * (p.n || 1) : Math.round(16 * p.cut.reduce((t, c) => t + TR.pieceBars(c), 0) / (p.k || 1));

  let H;
  const field = (name, min, max, step, def, unit, after = 'apply') => ({
    min, max, step, def, unit, after,
    get: p => p[name] ?? def,
    put: (p, id, v) => { p[name] = v; },
  });
  TR.P = {
    st: field('off', -24, 24, 1, 0, 'st', 'sync'),  // (±12 is the dial's own range: a sample track's Speed ×2 or :2 adds or takes 12 more)
    ct: field('ct', -100, 100, 1, 0, 'ct', 'sync'),  // (dealt up to a semitone either way: tune_ct keeps a song's named notes on the others')
  };
  const signed = v => (v > 0 ? '+' : '') + v;
  const notes = ['1/4', '1/8', '3/16', '1/16'];
  TR.fmt = (key, v) => {
    switch (TR.P[key].unit) {
      case 'hz': return Math.round(v)+' Hz';
      case 's': return v.toFixed(1) + ' s';
      case 'ms': return Math.round(v) + ' ms';
      case 'hc': return v >= BLEND.REV_HC ? 'off' : (v / 1000).toFixed(1) + ' kHz';   // (a track's reverb high cut)
      case 'st': return signed(v) + ' st';
      case 'ct': return signed(v) + ' ct';
      case 'db': return (v > 0 ? '+' : '') + v.toFixed(1) + ' dB';
      case 'cut': return v.toFixed(1) + ' dB';
      case 'pct': return v + ' %';
      case 'ms': return v + ' ms';
      case 'wall': return v ? BREATH.say('wall', v / 100) : 'off';   // (Breath's wall: where its low-pass is)
      case 'x': return BREATH.TIMES[v] + '×';   // (a Spatial FX track's speed or priority: one of the times offered)
      case 'note': return notes[v];
      case 'bars': { const b = BLEND.WOB.lens[v]; return b < 1 ? `1/${1 / b} bar` : `${b} bar${b > 1 ? 's' : ''}`; }   // (Warble's length)
      case 'env': return v >= 100 ? 'off' : String(v);   // (Transients: 100 leaves the loop as it is)
      default: return String(v);
    }
  };
  const numberLabel = { st: 'semitones', ct: 'cents' };
  const paintNumber = (el, key, v) => {
    const text = TR.fmt(key, v);
    el.querySelector('output').textContent = text;
    el.style.cssText = level(key, v);
    el.setAttribute('aria-valuenow', v);
    el.setAttribute('aria-valuetext', text);
    if (key === 'harm') el.closest('.trdev').classList.toggle('mxoff', H.MX.fx === false || v === 0);
    if (key.startsWith('br')) el.closest('.trdev')?.classList.toggle('mxoff', v === TR.P[key].def);
    if (key === 'tenv') el.closest('.trdev')?.classList.toggle('mxoff', v >= 100);
  };
  // where a value sits in its range, as a thin line under the number (from the middle for ± values)
  const level = (key, v) => {
    const spec = TR.P[key], f = clamp((v - spec.min) / (spec.max - spec.min), 0, 1) * 100;
    if (spec.unit === 'note') return '';
    const z = spec.min < 0 ? clamp(-spec.min / (spec.max - spec.min), 0, 1) * 100 : 0;
    return `--a:${Math.min(z, f).toFixed(1)}%;--w:${Math.abs(f - z).toFixed(1)}%`;
  };
  TR.num = (id, key, label) => {
    const p = H.part(id), spec = TR.P[key], v = spec.get(p, id), text = TR.fmt(key, v);
    const name = numberLabel[key] || label;
    return `<span class="trnum" tabindex="0" role="spinbutton" aria-label="${name}" aria-valuemin="${spec.min}" aria-valuemax="${spec.max}" aria-valuenow="${v}" aria-valuetext="${text}" data-v="${id}:${key}" style="${level(key, v)}" title="${name}${spec.tip ? ` · ${spec.tip}` : ''} · drag up or right for more (hold ⇧ for fine) · click to type a value · ↑ ↓ step · double-click to reset">${label ? `<span>${label}</span>` : ''}<output>${text}</output></span>`;
  };
  TR.refresh = (root = document) => {
    root.querySelectorAll('[data-v]').forEach(el => {
      const [id, key] = el.dataset.v.split(':'), p = H.part(id);
      if (p && TR.P[key]) paintNumber(el, key, TR.P[key].get(p, id));
    });
  };
  const stepped = (spec, v) => clamp(Math.round(v / spec.step) * spec.step, spec.min, spec.max);
  TR.set = (id, key, value) => {
    const p = H.part(id), spec = TR.P[key];
    if (!p || !spec || !Number.isFinite(value)) return;
    const v = stepped(spec, value);
    if (spec.after !== 'apply' && v === spec.get(p, id)) return;
    spec.put(p, id, v);
    let pending;
    if (spec.after === 'sync') {
      H.pitch(id);
      if (!H.isOS(id) || p.warp) {
        p._loading = true;
        pending = H.sync();
      } else pending = H.refreshShot(id);
    } else if (spec.after === 'fade') H.fade(id);   // (the loop cut again, as a fade is: heard on release)
    else H.apply(id);
    if(key.startsWith('eq8'))H.checkpoint();H.save();
    H.mark();
    TR.refresh();TR.eqPaint?.();
    return pending;
  };
  TR.init = hooks => {
    H = hooks;
    const list = $('list');
    menus(list);TR.eqControls(list);
    loopControls(list);
    viewControls(list);
    let drag, typeT;
    const number = e => e.target.closest('[data-v]');
    // type a value into a number: Enter or leaving the field sets it, Esc leaves it as it was
    const type = (id, key) => {
      const el = list.querySelector(`[data-v="${CSS.escape(id + ':' + key)}"]`), p = H.part(id), spec = TR.P[key];
      if (!el || !p || el.querySelector('input')) return;
      const out = el.querySelector('output'), box = document.createElement('input');
      box.type = 'text'; box.inputMode = 'decimal'; box.className = 'trtype'; box.value = String(spec.get(p, id));
      box.setAttribute('aria-label', el.getAttribute('aria-label'));
      out.hidden = true; el.appendChild(box); box.focus(); box.select();
      let done = false;
      const close = commit => {
        if (done) return;
        done = true;
        const v = parseFloat(box.value.replace(',', '.').replace(/[^0-9.+-]/g, ''));
        box.remove(); out.hidden = false;
        if (commit && Number.isFinite(v) && H.part(id) === p) TR.set(id, key, v);
      };
      box.addEventListener('keydown', e => {
        e.stopPropagation();
        if (e.key === 'Enter') close(true);
        else if (e.key === 'Escape') close(false);
      });
      box.addEventListener('blur', () => close(true));
    };
    list.addEventListener('pointerdown', e => {
      const el = number(e);
      if (!el || e.button !== 0 || e.target.closest('input')) return;
      const [id, key] = el.dataset.v.split(':'), spec = TR.P[key], p = H.part(id);
      if (!p || !spec) return;
      e.preventDefault();
      el.focus({ preventScroll: true });
      const v = spec.get(p, id);
      drag = { el, id, key, spec, p,eqOriginal:p.eq8?.map(b=>({...b})), pointer: e.pointerId, x: e.clientX, y: e.clientY, raw: v, start: v, v, moved: false, far: 0 };
    });
    window.addEventListener('pointermove', e => {
      if (!drag || e.pointerId !== drag.pointer) return;
      const d = drag, dy = (d.y - e.clientY) + (e.clientX - d.x);   // up or right: more
      d.y = e.clientY; d.x = e.clientX;
      if (!dy) return;
      d.far += Math.abs(dy);
      if (d.far < 3) return;                                          // a click, not a drag
      d.moved = true;
      // the whole range takes 220 px (never finer than a step every 3 px); ⇧ is five times finer
      const span = Math.max(220, 3 * (d.spec.max - d.spec.min) / d.spec.step) * (e.shiftKey ? 5 : 1);
      d.raw = clamp(d.raw + dy * (d.spec.max - d.spec.min) / span, d.spec.min, d.spec.max);
      const v = stepped(d.spec, d.raw);
      if (d.v === v) return;
      d.v = v;
      if (d.spec.after === 'apply' && H.part(d.id) === d.p) {
        d.spec.put(d.p, d.id, v);
        H.apply(d.id);
      }
      paintNumber(d.el, d.key, v);
    });
    const finish = e => {
      if (!drag || e.pointerId !== drag.pointer) return;
      const d = drag;
      drag = null;
      if (e.type === 'pointerup' && d.moved && H.part(d.id) === d.p) TR.set(d.id, d.key, d.v);
      else if (e.type === 'pointerup' && !d.moved && !['note', 'x', 'bars'].includes(d.spec.unit)) {
        // a click: type the value (a moment later, so a double-click still resets)
        clearTimeout(typeT);
        typeT = setTimeout(() => type(d.id, d.key), 280);
      } else {
        if (d.moved && d.spec.after === 'apply' && H.part(d.id) === d.p) {
          d.spec.put(d.p, d.id, d.start);
          H.apply(d.id);
        }
        TR.refresh();
      }
    };
    window.addEventListener('keydown',e=>{
      if(e.key!=='Escape'||!drag)return;
      const d=drag;drag=null;
      if(d.moved&&d.spec.after==='apply'&&H.part(d.id)===d.p){d.spec.put(d.p,d.id,d.start);H.apply(d.id)}
      if(d.key.startsWith('eq8')){if(d.eqOriginal)d.p.eq8=d.eqOriginal;else delete d.p.eq8;H.apply(d.id)}clearTimeout(typeT);TR.refresh();TR.eqPaint();e.preventDefault();
    },true);
    window.addEventListener('pointerup', finish);
    window.addEventListener('pointercancel', finish);
    list.addEventListener('keydown', e => {
      const el = number(e);
      if (!el || (e.key !== 'ArrowUp' && e.key !== 'ArrowDown')) return;
      const [id, key] = el.dataset.v.split(':'), spec = TR.P[key], p = H.part(id);
      e.preventDefault();
      e.stopPropagation();
      if (p && spec) TR.set(id, key, spec.get(p, id) + spec.step * (e.key === 'ArrowUp' ? 1 : -1));
    });
    list.addEventListener('dblclick', e => {
      const el = number(e);
      if (!el) return;
      clearTimeout(typeT);
      const [id, key] = el.dataset.v.split(':'), spec = TR.P[key], p = H.part(id);
      if (spec.reset) { if (p) { spec.reset(p, id); H.apply(id); H.checkpoint(); H.save(); H.mark(); TR.refresh(); } return; }
      TR.set(id, key, spec.def);
    });
    // the track's reverb room: the mixer's, or one of its own (which takes that room's decay, as the mixer's menu does)
    list.addEventListener('change', e => {
      const sel = e.target.closest?.('[data-rvtype]'); if (!sel) return;
      const id = sel.dataset.rvtype, p = H.part(id); if (!p) return;
      const r = { ...p.rvb }; delete r.decay; if (sel.value) r.type = sel.value; else delete r.type;
      const c = BLEND.rvbClean(r); if (c) p.rvb = c; else delete p.rvb;
      H.apply(id); H.checkpoint(); H.save(); H.mark(); H.draw();
    });
  };

  const percent = (name, scale, max = 100, def = 0) => ({
    ...field(name, 0, max, 1, def, 'pct'),
    get: p => Math.round((p[name] ?? def * scale) / scale),
    put: (p, id, v) => { p[name] = v * scale; },
  });
  const eqBand = i => ({
    ...field('eq', -12, 12, 0.5, 0, 'db'),
    get: p => p.eq?.[i] ?? 0,
    put: (p, id, v) => { (p.eq ||= [0, 0, 0])[i] = v; },
  });
  const rvbPut = (p, key, v) => { const r = BLEND.rvbClean({ ...p.rvb, [key]: v }); if (r) p.rvb = r; else delete p.rvb; };
  const rvbField = (key, [min, max], step, unit, after = 'apply') => ({
    min, max, step, unit, after, def: key === 'decay' ? 0 : key === 'hc' ? BLEND.REV_HC : 0,
    get: p => BLEND.rvbRes(p.rvb, H.MX.reverb)[key],
    put: (p, id, v) => rvbPut(p, key, v),
  });
  Object.assign(TR.P, {
    g0: eqBand(0),
    g1: eqBand(1),
    g2: { ...eqBand(2), tip: 'a high shelf at 5 kHz; past -6 dB a cut also rolls off the top like a low-pass, down to about 1.2 kHz at -12' },
    dt: {
      ...field('dt', 0, 3, 1, 1, 'note'),
      get: p => Math.max(0, notes.indexOf(p.dt || '1/8')),
      put: (p, id, v) => { p.dt = notes[v]; },
    },
    fb: percent('fb', 0.01, 90, 35),
    dly: percent('dly', 0.008),
    rev: percent('rev', 0.01),
    harm: { ...percent('harm', 0.01), get: p => Math.round(BLEND.harmAmt(p) * 100) },
    // the track's own reverb (p.rvb: BLEND.rvbClean); unset, the mixer's. Decay and pre-delay make a new response, so a
    // drag is heard when it lets go; the high cut is a filter, heard as it moves
    rvdecay: { ...rvbField('decay', BLEND.RVB.decay, 0.1, 's', 'release'), reset: p => rvbPut(p, 'decay', null),
      tip: 'how long the reverb rings; unset, the mixer\'s (or the room\'s own when one is picked here). Double-click: the mixer\'s again' },
    rvpre: { ...rvbField('pre', BLEND.RVB.pre, 5, 'ms', 'release'), tip: 'a gap before the reverb starts, on top of the room\'s own: the dry sound stays in front' },
    rvhc: { ...rvbField('hc', BLEND.RVB.hc, 100, 'hc'), tip: 'darkens what this track sends to the reverb (a 12 dB an octave low-pass); off at 9 kHz, the reverb\'s own' },
    duck: {
      ...field('duck', 0, BLEND.DUCK.max, 0.5, BLEND.DUCK.db, 'cut'),
      get: (p, id) => BLEND.duckDb(H.MX.duck[id]),
      put: (p, id, v) => { BLEND.duckOf(id).db = v; },
    },
    tamt: {
      ...field('tamt', 0, 100, 1, 100, 'pct', 'sync'),
      get: p => Math.round((p.tune?.amt ?? 1) * 100),
      put: (p, id, v) => { (p.tune ||= { amt: 1, spd: 0, off: true }).amt = v / 100; },  // (set while Tune is off: it stays off)
      tip: 'how far each note is pulled to the key: 100 % all the way. Renders the part again when you let go',
    },
    tspd: {
      ...field('tspd', 0, 300, 5, 0, 'ms', 'sync'),
      get: p => p.tune?.spd ?? 0,
      put: (p, id, v) => { (p.tune ||= { amt: 1, spd: 0, off: true }).spd = v; },
      tip: 'how slowly a note is pulled, within a note: 0 is the hard, stepped sound; 50 to 150 ms keeps the voice\'s own movement. Renders the part again when you let go',
    },
    gduck: {
      ...field('gduck', 0, BLEND.GDUCK.max, 0.5, BLEND.GDUCK.db, 'cut'),
      get: (p, id) => BLEND.gduckDb(H.MX.duck[id]),
      put: (p, id, v) => { BLEND.duckOf(id).ddb = v; },
    },
    wlen: {
      ...field('wlen', 0, BLEND.WOB.lens.length - 1, 1, BLEND.WOB.lens.indexOf(BLEND.WOB.len), 'bars'),
      get: p => BLEND.WOB.lens.indexOf(BLEND.wobOf(p).len),
      put: (p, id, v) => { p.wob = { ...BLEND.wobOf(p), len: BLEND.WOB.lens[v] }; },   // (set while Warble is off: it stays off)
      tip: 'how long one wobble takes, down and up again: ¼ bar is a fast vibrato, 8 bars a slow tape drift',
    },
    wamt: {
      ...field('wamt', 0, BLEND.WOB.max, 1, BLEND.WOB.amt, 'ct'),
      get: p => BLEND.wobOf(p).amt,
      put: (p, id, v) => { p.wob = { ...BLEND.wobOf(p), amt: v }; },
      tip: 'how far the pitch bends each way, in cents: 10 to 30 is a worn tape, 100 a semitone',
    },
    tenv: {
      ...field('tenv', 0, 100, 1, 100, 'env', 'fade'),
      get: p => BLEND.tenvOf(p),
      put: (p, id, v) => { if (v >= 100) delete p.tenv; else p.tenv = v; },
      tip: 'Live\'s Transient Envelope: each sound fades out after its hit, the sooner the lower. 100 leaves the loop as it is; 0 leaves clicks on the hits. Heard when you let go',
    },
  });
  // Breath's knobs (in its menu on each track): 0..100 % of each, kept in the mix's breath, not on the part
  // (BREATH.get/put: they are the mix's, as the duck's are, and an older mix's are mapped to them)
  if (window.BREATH) for (const n of BREATH.KNOBS) TR.P['br' + n] = {
    ...field('br' + n, 0, 100, 1, Math.round(BREATH.NEUTRAL[n] * 100), n === 'wall' ? 'wall' : 'pct'), tip: BREATH.TIP[n],
    get: (p, id) => Math.round(BREATH.get(id, n) * 100),
    put: (p, id, v) => BREATH.put(id, n, v / 100),
  };
  // its modulation (the menu's Modulation part): amount 0..100 %, speed and priority one of BREATH.TIMES
  if (window.BREATH) {
    const near = v => BREATH.TIMES.reduce((b, x, i) => Math.abs(Math.log(x / v)) < Math.abs(Math.log(BREATH.TIMES[b] / v)) ? i : b, 0);
    const times = (key, n, tip) => ({ ...field(key, 0, BREATH.TIMES.length - 1, 1, BREATH.TIMES.indexOf(1), 'x'), tip,
      get: (p, id) => near(BREATH.get(id, n)), put: (p, id, v) => BREATH.put(id, n, BREATH.TIMES[v]) });
    TR.P.bramt = { ...field('bramt', 0, 100, 1, 100, 'pct'),
      tip: 'how far this track swings when the mix modulates: 100% all the way between your settings and the bottom of the mix\'s depth (dry at 100% depth); 50% half as far; 0% it stays where you set it',
      get: (p, id) => Math.round(BREATH.get(id, 'amount') * 100), put: (p, id, v) => BREATH.put(id, 'amount', v / 100) };
    TR.P.brspd = times('brspd', 'speed', 'how fast this track moves beside the rest of the mix: 2× twice as fast, 0.5× half as fast (with the bars: its cycle is the mix\'s divided by this, in whole bars). Never faster than 8 % a second');
    TR.P.brprio = times('brprio', 'prio', 'how strongly this track asks for its turn to go deep: higher, it goes deep more often and the others make way; lower, it holds back');
  }
  TR.eqBands=new Map();
  const selectedBand=id=>TR.eqBands.get(id)||0;
  const bandOf=(p,id)=>BLEND.eq8(p)[selectedBand(id)];
  const editBand=(p,id,key,value)=>{const bands=BLEND.eq8(p);bands[selectedBand(id)][key]=value;p.eq8=bands};
  for(const [key,prop,min,max,step,unit,def] of [['eq8Hz','hz',20,20000,1,'hz',1000],['eq8Gain','gain',-15,15,.5,'db',0],['eq8Q','q',.1,18,.1,'',1],['eq8Res','q',-12,24,.1,'db',BLEND.Q]])TR.P[key]={min,max,step,unit,def,after:'apply',get:(p,id)=>bandOf(p,id)[prop],put:(p,id,v)=>editBand(p,id,prop,v)};
  TR.eqHTML=id=>{
    const p=H.part(id),bands=BLEND.eq8(p),i=selectedBand(id),b=bands[i],cut=['lowpass','highpass'].includes(b.type),shelf=b.type.endsWith('shelf');
    return `<svg class="eq8graph" data-eqgraph="${id}" viewBox="0 0 430 104" aria-label="Eight band EQ response"></svg><div class="eq8bands">${bands.map((b,i)=>`<button type="button" class="tbtn${b.on?' enabled':''}${i===selectedBand(id)?' selected':''}" data-eqband="${id}:${i}" aria-pressed="${i===selectedBand(id)}" title="Select band ${i+1}${b.on?'':' (off)'}">${i+1}</button>`).join('')}</div><div class="eq8fields">${TR.num(id,'eq8Hz','Frequency')}${cut?'<span class="eq8unavailable" title="Cut filters use frequency and resonance">Gain —</span>':TR.num(id,'eq8Gain','Gain')}${shelf?'<span class="eq8unavailable" title="Shelf filters do not use Q">Q —</span>':TR.num(id,cut?'eq8Res':'eq8Q',cut?'Resonance':'Q')}<label class="eq8type">Type<select data-eqtype="${id}" aria-label="Band type">${[['peaking','Bell'],['lowshelf','Low shelf'],['highshelf','High shelf'],['highpass','Low cut'],['lowpass','High cut']].map(([v,l])=>`<option value="${v}" ${v===b.type?'selected':''}>${l}</option>`).join('')}</select></label><button type="button" class="tbtn eq8on" data-eqon="${id}" aria-pressed="${b.on}">On</button></div>`;
  };
  let eqPreview;
  TR.eqPaint=()=>document.querySelectorAll('[data-eqgraph]').forEach(svg=>{
    const focused=document.activeElement?.getAttribute('data-eqpoint'),id=svg.dataset.eqgraph,p=H.part(id);if(!p)return;
    const bands=BLEND.eq8(p),width=430,height=104,left=28,right=421,top=8,bottom=84,nyq=Math.min(20000,H.AC.sampleRate/2),span=Math.log(nyq/20),x=hz=>left+Math.log(Math.max(20,hz)/20)/span*(right-left),y=db=>top+(15-db)/30*(bottom-top);
    if(!eqPreview)eqPreview=Array.from({length:8},()=>H.AC.createBiquadFilter());
    const n=260,freq=new Float32Array(n),response=new Float32Array(n).fill(1),mag=new Float32Array(n),phase=new Float32Array(n);
    for(let j=0;j<n;j++)freq[j]=20*Math.exp(j/(n-1)*span);
    bands.forEach((b,i)=>{const f=eqPreview[i];f.type=b.on?b.type:'peaking';f.frequency.value=Math.min(nyq,b.hz);f.gain.value=b.on?b.gain:0;f.Q.value=b.on?b.q:1;f.getFrequencyResponse(freq,mag,phase);for(let j=0;j<n;j++)response[j]*=mag[j]});
    const path=Array.from(response,(v,j)=>`${j?'L':'M'}${(left+j/(n-1)*(right-left)).toFixed(2)},${y(Math.max(-15,Math.min(15,20*Math.log10(Math.max(1e-8,v))))).toFixed(2)}`).join('');
    svg.innerHTML=`${[-12,0,12].map(db=>`<path class="eq8grid" d="M${left},${y(db)}H${right}"/><text x="2" y="${y(db)+3}">${db>0?'+':''}${db}</text>`).join('')}${[20,100,1000,10000,20000].filter(hz=>hz<=nyq).map(hz=>`<path class="eq8grid" d="M${x(hz)},${top}V${bottom}"/><text x="${Math.min(409,x(hz))}" y="100" text-anchor="middle">${hz>=1000?hz/1000+'k':hz}</text>`).join('')}<path class="eq8curve${p.eqOn===false||H.MX.fx===false?' bypassed':''}" d="${path}"/>${bands.map((b,i)=>{const cut=['lowpass','highpass'].includes(b.type),cx=x(Math.min(nyq,b.hz)),cy=y(cut?0:b.gain);return `<g class="eq8point${b.on?' enabled':''}${i===selectedBand(id)?' selected':''}" tabindex="0" role="button" data-eqpoint="${id}:${i}" aria-label="Band ${i+1}, ${Math.round(b.hz)} hertz, ${cut?'cut':b.gain+' decibels'}, ${b.on?'on':'off'}"><circle cx="${cx}" cy="${cy}" r="8"/><text x="${cx}" y="${cy+3}" text-anchor="middle">${i+1}</text></g>`}).join('')}`;
    if(focused)svg.querySelector(`[data-eqpoint="${CSS.escape(focused)}"]`)?.focus({preventScroll:true});
  });
  TR.reorderFX=(id,key,to)=>{
    const p=H.part(id),order=BLEND.fxOrder(p.fxOrder),from=order.indexOf(key);to=clamp(to,0,order.length-1);if(from===to)return;
    order.splice(to,0,order.splice(from,1)[0]);p.fxOrder=order;H.apply(id);H.checkpoint();H.save();H.mark();H.draw();
    const status=document.querySelector('.fxannounce');if(status)status.textContent=`${key} moved to position ${to+1}`;
  };
  TR.eqControls=list=>{
    let gesture,device;
    list.addEventListener('click',e=>{
      const pick=e.target.closest('[data-eqband]'),power=e.target.closest('[data-eqon]');
      if(pick){const [id,index]=pick.dataset.eqband.split(':');TR.eqBands.set(id,+index);H.draw();return}
      if(power){const id=power.dataset.eqon,p=H.part(id);editBand(p,id,'on',!bandOf(p,id).on);H.apply(id);H.save();H.mark();H.draw()}
    });
    list.addEventListener('change',e=>{if(!e.target.matches('[data-eqtype]'))return;const id=e.target.dataset.eqtype,p=H.part(id),bands=BLEND.eq8(p),b=bands[selectedBand(id)];b.type=e.target.value;b.q=['lowpass','highpass'].includes(b.type)?BLEND.Q:Math.max(.1,b.q);p.eq8=bands;H.apply(id);H.save();H.mark();H.draw()});
    list.addEventListener('pointerdown',e=>{
      const point=e.target.closest('[data-eqpoint]');if(!point||e.button!==0)return;
      const [id,index]=point.dataset.eqpoint.split(':'),p=H.part(id),b=BLEND.eq8(p)[+index],r=point.closest('svg').getBoundingClientRect();
      e.preventDefault();e.stopPropagation();TR.eqBands.set(id,+index);H.draw();list.setPointerCapture(e.pointerId);
      gesture={id,p,index:+index,ptr:e.pointerId,x:e.clientX,y:e.clientY,dx:0,dy:0,hz:b.hz,gain:b.gain,cut:['lowpass','highpass'].includes(b.type),width:r.width*393/430,height:r.height*76/104,original:p.eq8?.map(b=>({...b})),moved:false};
    });
    window.addEventListener('pointermove',e=>{
      const g=gesture;if(!g||e.pointerId!==g.ptr)return;const dx=e.clientX-g.x,dy=e.clientY-g.y;g.x=e.clientX;g.y=e.clientY;g.dx+=dx*(e.shiftKey?.2:1);g.dy+=dy*(e.shiftKey?.2:1);g.moved ||= Math.abs(g.dx)+Math.abs(g.dy)>3;if(!g.moved)return;
      const bands=BLEND.eq8(g.p),b=bands[g.index];b.hz=clamp(g.hz*Math.exp(g.dx/g.width*Math.log(Math.min(20000,H.AC.sampleRate/2)/20)),20,Math.min(20000,H.AC.sampleRate/2));if(!g.cut)b.gain=clamp(g.gain-g.dy/g.height*30,-15,15);g.p.eq8=bands;H.apply(g.id);H.mark();TR.refresh();TR.eqPaint();
    });
    const finish=(e,cancel=false)=>{const g=gesture;if(!g||e.pointerId!=null&&e.pointerId!==g.ptr)return;gesture=null;if(cancel||e.type==='pointercancel'){if(g.original)g.p.eq8=g.original;else delete g.p.eq8;H.apply(g.id);H.mark()}else if(g.moved){H.checkpoint();H.save();H.mark()}TR.refresh();TR.eqPaint()};
    window.addEventListener('pointerup',finish);window.addEventListener('pointercancel',e=>finish(e,true));
    window.addEventListener('keydown',e=>{if(e.key==='Escape'&&gesture){e.preventDefault();finish(e,true)}if(e.key==='Escape'&&device){device=null;document.querySelectorAll('.fxdrop,.fxdragging,.trordernotice').forEach(el=>el.classList.contains('trordernotice')?el.remove():el.classList.remove('fxdrop','fxdragging'))}},true);
    list.addEventListener('keydown',e=>{
      const grip=e.target.closest('[data-fxgrip]');if(grip&&e.altKey&&['ArrowLeft','ArrowRight'].includes(e.key)){e.preventDefault();const [id,key]=grip.dataset.fxgrip.split(':'),order=BLEND.fxOrder(H.part(id).fxOrder);TR.reorderFX(id,key,order.indexOf(key)+(e.key==='ArrowLeft'?-1:1));return}
      const point=e.target.closest('[data-eqpoint]');if(!point||!['Enter',' ','ArrowLeft','ArrowRight','ArrowUp','ArrowDown'].includes(e.key))return;e.preventDefault();const [id,index]=point.dataset.eqpoint.split(':');TR.eqBands.set(id,+index);if(['Enter',' '].includes(e.key)){H.draw();return}const p=H.part(id),bands=BLEND.eq8(p),b=bands[+index];if(['lowpass','highpass'].includes(b.type)&&['ArrowUp','ArrowDown'].includes(e.key)){H.draw();return}if(e.key==='ArrowLeft'||e.key==='ArrowRight')b.hz=clamp(b.hz*2**((e.key==='ArrowRight'?1:-1)/(e.shiftKey?120:12)),20,20000);else if(!['lowpass','highpass'].includes(b.type))b.gain=clamp(b.gain+(e.key==='ArrowUp'?1:-1)*(e.shiftKey?.1:.5),-15,15);p.eq8=bands;H.apply(id);H.save();H.mark();H.draw();
    });
    list.addEventListener('dragstart',e=>{const grip=e.target.closest('[data-fxgrip]');if(!grip)return;e.stopPropagation();const [id,key]=grip.dataset.fxgrip.split(':');device={id,key};e.dataTransfer.setData('text/plain',key);e.dataTransfer.effectAllowed='move';grip.closest('[data-fxcard]').classList.add('fxdragging');if(!H.part(id).fxOrder)grip.closest('.trdock').insertAdjacentHTML('afterbegin','<span class="trordernotice">Reordering puts Delay and Reverb into the track’s effect chain.</span>')});
    list.addEventListener('dragover',e=>{if(!device)return;const card=e.target.closest('[data-fxcard]');if(!card||card.dataset.fxcard.split(':')[0]!==device.id)return;e.preventDefault();document.querySelectorAll('.fxdrop').forEach(el=>el.classList.remove('fxdrop'));card.classList.add('fxdrop');const rail=card.closest('.trfxrail'),r=rail.getBoundingClientRect();if(e.clientX<r.left+24)rail.scrollLeft-=20;if(e.clientX>r.right-24)rail.scrollLeft+=20});
    list.addEventListener('drop',e=>{if(!device)return;const d=device;device=null;const card=e.target.closest('[data-fxcard]');if(!card)return;e.preventDefault();e.stopPropagation();const [id,key]=card.dataset.fxcard.split(':');if(id===d.id)TR.reorderFX(id,d.key,BLEND.fxOrder(H.part(id).fxOrder).indexOf(key))});
    list.addEventListener('dragend',()=>{device=null;document.querySelectorAll('.fxdrop,.fxdragging,.trordernotice').forEach(el=>el.classList.contains('trordernotice')?el.remove():el.classList.remove('fxdrop','fxdragging'))});
  };
  TR.selected = null;
  TR.mode = 'fx';TR.editorOpen=false;TR.views=new Map();TR.pitchRanges=new Map();
  TR.select = (id, mode = null, toggle = false) => {
    if(!H.MX.order.includes(id)||!H.MX.slots[id])return;
    const switching=TR.selected!==id;
    if(!switching&&mode==null)return;
    if(switching){if(TR.selected)TR.views.set(TR.selected,{mode:TR.mode,open:TR.editorOpen});const view=TR.views.get(id)||{mode:'fx',open:false};TR.selected=id;TR.mode=view.mode;TR.editorOpen=view.open;H.MX.pr=null;}
    if(mode!=null){const same=TR.mode===mode;TR.editorOpen=toggle&&same?(!TR.editorOpen||switching):true;TR.mode=mode;}
    TR.views.set(id,{mode:TR.mode,open:TR.editorOpen});
    if(TR.mode!=='pitch'||!TR.editorOpen)H.MX.pr=null;
    H.MX.trimOpen=TR.editorOpen&&TR.mode==='shape'?id:null;
    if(TR.mode==='pitch'&&TR.editorOpen&&!H.MX.pr)H.openPitch(id);else H.draw();
  };
  TR.actions = id => {
    const p=H.part(id),shape=H.isOS(id)||p.track!=null;
    return `<div class="tractions" aria-label="Track editor">${[['shape','Shape',shape],['pitch','Pitch',true],['fx','FX',true]].map(([mode,label,ok])=>`<button type="button" class="tbtn${TR.selected===id&&TR.mode===mode&&TR.editorOpen?' on':''}" data-tredit="${id}:${mode}" aria-expanded="${TR.selected===id&&TR.mode===mode&&TR.editorOpen}" aria-controls="treditor" ${ok?'':'disabled'} title="${mode==='pitch'?'Shift notes higher or lower without changing tempo':ok?label+' editor':label+' is not available for this track'}">${TR.selected===id&&TR.mode===mode&&TR.editorOpen?'▾':'▸'} ${label}</button>`).join('')}</div>`;
  };
  TR.collapse = () => {const id=TR.selected,mode=TR.mode;TR.editorOpen=false;TR.views.set(id,{mode,open:false});H.MX.pr=null;H.MX.trimOpen=null;H.draw();document.querySelector(`[data-tredit="${CSS.escape(id+':'+mode)}"]`)?.focus({preventScroll:true})};
  TR.dock = id => TR.selected===id&&TR.editorOpen?`<section class="trdock trdock-${TR.mode}" id="treditor" aria-label="${TR.label(id)} ${TR.mode} editor">${H.editorHTML(id,TR.mode)}</section>`:'';
  document.addEventListener('click', e => {
    if(st.tab!=='M'||e.target.closest?.('.trdock,.tractions,[data-mxsolo],[data-mxmute],[data-mxdb]'))return;   // (mixing a track leaves the selection where it is)
    const row=e.target.closest?.('[data-mxrow]');
    if(row&&TR.selected!==row.dataset.mxrow)TR.select(row.dataset.mxrow);
  });
  window.addEventListener('keydown',e=>{
    if(st.tab!=='M')return;
    const name=e.target.closest?.('.trname[role="button"]');
    if(name&&['Enter',' '].includes(e.key)){e.preventDefault();e.stopImmediatePropagation();if(TR.selected!==name.closest('[data-mxrow]').dataset.mxrow)TR.select(name.closest('[data-mxrow]').dataset.mxrow);return}
  },true);
  window.addEventListener('keydown',e=>{
    if(st.tab!=='M'||e.defaultPrevented)return;
    if(e.key==='Escape'&&TR.editorOpen&&!e.target.closest?.('input.trtype')){
      if(e.target.closest?.('input,textarea'))return;
      e.preventDefault();e.stopImmediatePropagation();TR.collapse();
    }
  });
  TR.fxHTML = id => {
    const p = H.part(id), fx = H.MX.fx !== false;
    const cards={};
    const device = (key, body, on = true) => cards[key]=`<div class="trdev${on?'':' mxoff'}" data-dev="${key}">${body}</div>`;
    const toggle = (key, label, on, title = `${label} on / off`) => `<button type="button" class="trtoggle" data-mx${key}="${id}" aria-pressed="${on}" title="${title}">${label}</button>`;
    const num = (key, label) => TR.num(id, key, label);
    const eq = device('eq', toggle('eqon', 'EQ Eight', p.eqOn !== false) + TR.eqHTML(id), fx && p.eqOn !== false);
    const dly = device('dly', toggle('dlyon', 'Delay', p.dlyOn !== false) +
      num('dt', 'Time') + num('fb', 'Feedback') + num('dly', 'Amount'), fx && p.dlyOn !== false);
    const mine = BLEND.rvbClean(p.rvb) || {}, mx = H.MX.reverb || {};
    const room = `<label class="rvtype">Room<select data-rvtype="${id}" aria-label="Reverb room" title="the room this track's reverb plays: the mixer's (set at the top), or one of its own">${[['', `mixer's (${mx.type || 'plate'})`], ...Object.keys(BLEND.REVERBS).map(k => [k, k])].map(([v, t]) => `<option value="${v}"${(mine.type || '') === v ? ' selected' : ''}>${t}</option>`).join('')}</select></label>`;
    const rev = device('rev', toggle('revon', 'Reverb', p.revOn !== false) +
      num('rev', 'Amount') + room + num('rvdecay', 'Decay') + num('rvpre', 'Pre-delay') + num('rvhc', 'High cut'), fx && p.revOn !== false);
    const octave = toggle('hk', 'Octave', p.hk === 'oct',
      'Add the octave above the lows. Switch off for the driven sound and higher overtones that carry on small speakers.');
    let tail;
    if (H.isOS(id)) {
      const harmOn = BLEND.harmAmt(p) > 0;
      const expanded = H.MX.trimOpen === id;
      tail = device('harm', toggle('harm', 'Harmonics', harmOn) + octave, fx && harmOn);
    } else {
      tail = device('harm', '<span class="trfxlabel">Harmonics</span>' + num('harm', 'amount') + octave, fx && BLEND.harmAmt(p) > 0);
      const role = H.role(id);
      if (role === 'bass') {
        const even = !!p.cond;
        tail += device('even', toggle('even', 'Even', even,
          'Hold stray peaks, ease heavy sub and match loudness by ear. Renders the bass again.'), even);
      }
      if (role === 'other' || role === 'vocals') {
        const clean = p.cond || 0;
        tail += device('clean', toggle('clean', p._cleaning ? 'Cleaning…' : clean === 2 ? 'Clean+' : 'Clean', !!clean,
          'take out drum hits that leaked into this part; it can soften the part\'s own attacks. Click again for a stronger pass, once more for off. Renders the part again.'), !!clean);
      }
      if (role === 'vocals') {
        const on = TR.tuneOn(p);
        tail += device('tune', toggle('tune', p._tuning ? 'Tuning…' : 'Tune', on,
          'pull the singing to the mixer\'s key, note by note (its timing stays on the bar). Renders the part again.') +
          num('tamt', 'Strength') + num('tspd', 'Glide'), on);
      }
      if (role === 'other' && p.track != null) {
        const on = BLEND.wobOf(p).on;
        tail += device('wob', toggle('wob', 'Warble', on,
          'swing the pitch up and down, like a worn tape or a slow vibrato; the loop stays on the bar') +
          num('wlen', 'Length') + num('wamt', 'Amount'), fx && on);
      }
      if (p.track != null && !p.sample) tail += device('tenv', '<span class="trfxlabel">Transients</span>' + num('tenv', 'Envelope'), BLEND.tenvOn(p));
      const duckLabel = BLEND.DUCKED[role];
      if (duckLabel) {
        const on = H.MX.duck[id]?.on !== false;
        tail += device('duck', toggle('duckon', 'Duck', on) + num('duck', duckLabel) +
          (role === 'other' ? num('gduck', 'drums') : ''), on);
      }
    }
    const grip=(key,body)=>body.replace(/(<div[^>]*data-dev="[^"]+"[^>]*>)/,`$1<button type="button" draggable="true" class="fxgrip" data-fxgrip="${id}:${key}" aria-label="Move ${key} effect" title="Drag to change effect order${p.fxOrder?'':'; reordering puts Delay and Reverb into the track’s effect chain'}">⠿</button>`).replace('data-dev=',`data-fxcard="${id}:${key}" data-dev=`);
    const realtime={spatial:window.BREATH?BREATH.trackHTML(id):'',harm:cards.harm||'',eq,duck:cards.duck||'',dly,rev};
    const group=(name,body)=>body?`<div class="trfxgroup"><div class="trgrouplabel">${name}</div><div class="trcards">${body}</div></div>`:'';
    const order=BLEND.fxOrder(p.fxOrder),render=keys=>keys.map(key=>realtime[key]?grip(key,realtime[key]):'').join('');
    return `${fx?'':'<div class="trfxstatus">Effects bypassed globally · individual settings retained</div>'}<span class="fxannounce" role="status" aria-live="polite"></span><div class="trfxrail">${group('Source',(cards.even||'')+(cards.clean||'')+(cards.tune||'')+(cards.tenv||'')+(cards.wob||''))}${p.fxOrder?group('Effect order',render(order)):group('Processing',render(['spatial','harm','eq','duck']))+group('Sends',render(['dly','rev']))}</div>`;

  };

  // the die: a solid face in the button's colour, five pips cut out of it
  TR.DIE = '<svg class="die" viewBox="0 0 20 20" width="16" height="16" aria-hidden="true"><rect x="1.5" y="1.5" width="17" height="17" rx="4.2" fill="currentColor"/><g fill="#12151a"><circle cx="6.2" cy="6.2" r="1.7"/><circle cx="13.8" cy="6.2" r="1.7"/><circle cx="10" cy="10" r="1.7"/><circle cx="6.2" cy="13.8" r="1.7"/><circle cx="13.8" cy="13.8" r="1.7"/></g></svg>';
  TR.name = role => ({ drums: 'Drums', tops: 'Tops', bass: 'Bass', vocals: 'Vocals', other: 'Other', oneshot: 'One-shot', vox: 'Vocal shot', pad: 'Pad', rack: 'Drum rack', skip: 'Step Slicer' })[role];
  // a track's name: its own (MX.names, set by double-clicking it or ⋯ Rename…), else the word for what it plays
  TR.label = id => { const n = H.MX.names && H.MX.names[id]; return typeof n === 'string' && n.trim() ? n.trim() : TR.name(H.role(id)); };
  // speed: ×2 or :2 of the sound as dealt (p.speed 0.5, 1 or 2); every kind but a drum rack (its pads have tune)
  TR.SPEEDS = [0.5, 1, 2];
  TR.speedOf = p => TR.SPEEDS.includes(p?.speed) ? p.speed : 1;
  TR.speedText = s => s === 2 ? '×2' : s === 0.5 ? ':2' : '×1';
  TR.speedMenu = id => {
    const p = H.part(id), has = p && (p.track != null || p.sample || Array.isArray(p.loops));
    if (!has || H.role(id) === 'rack') return '';
    return `<label title="how fast it plays: ×2 doubles it, :2 halves it (a part and a slicer's layers play the song twice as fast or slow; a one-shot, vocal one-shot or pad goes an octave up or down, tape-style) · * and : with the track focused">Speed <select data-mxspeed="${id}" aria-label="Speed">${[[0.5, ':2'], [1, '×1'], [2, '×2']].map(([v, l]) => `<option value="${v}" ${TR.speedOf(p) === v ? 'selected' : ''}>${l}</option>`).join('')}</select></label>`;
  };
  let menuId = null;
  TR.isOpen = id => menuId === id;
  TR.more = (id, roles, back) => {
    const p = H.part(id), filled = p && (p.track != null || p.sample), os = H.isOS(id);
    const item = (key, label, attrs = '') => `<button type="button" data-mx${key}="${id}" ${attrs}>${label}</button>`;
    return `<button type="button" class="tbtn" data-trmore="${id}" aria-label="Track options" aria-expanded="${TR.isOpen(id)}" title="track options">⋯</button>
      <div class="trmenu">
        ${item('rename', 'Rename…')}
        ${item('find', os ? 'Choose a sample' : 'Choose the song')}
        ${item('best', 'Best fits…')}
        ${filled && p.sample && (H.role(id) === 'oneshot' || H.role(id) === 'vox') && !String(p.sample).startsWith('stem:') ? item('same', 'More from this song…') : ''}
        ${filled && !os ? item('alt', 'Other takes') : ''}
        ${filled && !os ? item('shot', 'Play it as a one-shot') : ''}
        ${filled && !os ? item('splice', 'Splice pieces…') : ''}
        ${filled && !os ? loopMenu(id, p) : ''}
        ${filled ? item('lock', 'Keep on “all”', `aria-pressed="${!!p.lock}"`) : ''}
        ${filled && !os && p.track != null && H.role(id) === 'bass' ? item('align', 'Align to the drums', `aria-pressed="${p.alignOff !== true}" title="shift and flip this bass a few milliseconds so its lows add to the kick's instead of cancelling"`) : ''}
        ${filled ? item('dup', 'Duplicate') : ''}
        ${filled && (H.MX.snaps || []).some((s, k) => k !== H.MX.snapSel) ? item('cpsnap', 'Copy to snapshots…', `aria-expanded="${!!(BLEND.cp && BLEND.cp.id === id)}"`) : ''}
        ${filled ? item('del', 'Empty this track') : ''}
        ${!filled && back ? `<button type="button" data-mxhist="${id}:0">Bring back last part</button>` : ''}
        <label>Plays <select data-mxrole="${id}" aria-label="What this track plays">${roles.map(r => `<option value="${r}" ${r === H.role(id) ? 'selected' : ''}>${TR.name(r)}</option>`).join('')}</select></label>
        ${TR.speedMenu(id)}
        ${H.MX.order.length > 1 ? item('rm', 'Remove the track') : ''}
      </div>`;
  };
  // a stem track's snap (how its loop moves along the song: whole bars or half bars; its fades are in Shape)
  const loopMenu = (id, p) => `<label title="how the loop moves along the song: by dragging it, ← →, or a click on the gray (its length stays whole bars)">Snap <select data-trsnap="${id}" aria-label="Move the loop in">${[[1, '1 bar'], [0.5, '½ bar'], [0.25, '¼ bar']].map(([v, l]) => `<option value="${v}" ${TR.snapOf(p) === v ? 'selected' : ''}>${l}</option>`).join('')}</select></label>`;
  // a fade slider in Shape moved (the same fields as the handles): the waveform and the readouts follow at once
  const setFade = fd => {
    const [id, w] = fd.dataset.trfade.split(':'), p = H.part(id), v = parseFloat(String(fd.value).replace(',', '.'));
    if (!p) return false;
    const L = TR.loopBeats(p), other = TR.fades(p)[w === 'in' ? 1 : 0];
    p[w === 'in' ? 'fadein' : 'fadeout'] = Number.isFinite(v) ? clamp(Math.round(v * 1000) / 1000, 0, L - other) : 0;
    TR.paintWave(id);
    TR.shapeSync(id);
    return true;
  };
  const menuOpen = (row, on) => {
    menuId = on ? row.dataset.mxrow : null;
    row.classList.toggle('open', on);
    row.querySelector('[data-trmore]').setAttribute('aria-expanded', on);
  };
  TR.closeMenu = () => {
    const open = document.querySelector('.trk.open');
    if (open) menuOpen(open, false);
    else menuId = null;
  };
  TR.retainFocus = list => {
    const el = document.activeElement;
    const attr = ['data-v', 'data-mxwave', 'data-trmore', 'data-tredit', 'data-mxtrdrag', 'data-eqband', 'data-eqpoint', 'data-fxgrip', 'data-sklane', 'data-skmel', 'data-mxrenin'].find(name => el?.hasAttribute(name));
    if (!attr || !list.contains(el)) return () => {};
    const value = CSS.escape(el.getAttribute(attr));
    return () => list.querySelector(`[${attr}="${value}"]`)?.focus({ preventScroll: true });
  };
  const menus = list => {
    const close = row => { if (row) menuOpen(row, false); };
    list.addEventListener('click', e => {
      const more = e.target.closest('[data-trmore]'), open = list.querySelector('.trk.open');
      if (more) {
        const row = more.closest('.trk'), show = row !== open;
        close(open);
        if (show) menuOpen(row, true);
      } else if (e.target.closest('.trmenu button')) close(open);
    });
    list.addEventListener('change', e => {
      if (e.target.matches('[data-mxrole]')) TR.closeMenu();
      const sn = e.target.closest('[data-trsnap]'), fd = e.target.closest('[data-trfade]');
      if (sn) {
        const p = H.part(sn.dataset.trsnap);
        if (!p) return;
        if (sn.value === '0.5') p.half = true; else if (sn.value === '0.25') p.half = 0.25; else delete p.half;
        H.save();
      } else if (fd && setFade(fd)) H.fade(fd.dataset.trfade.split(':')[0]);
    });
    list.addEventListener('input', e => { const fd = e.target.closest('[data-trfade]'); if (fd) setFade(fd); });   // (heard on release)
    document.addEventListener('pointerdown', e => {
      const open = list.querySelector('.trk.open');
      if (!open || e.target.closest('.trmenu, [data-trmore]')) return;
      close(open);
    });
    list.addEventListener('keydown', e => {
      const open = list.querySelector('.trk.open');
      if (!open || e.key !== 'Escape') return;
      e.preventDefault();
      e.stopPropagation();
      close(open);
      open.querySelector('[data-trmore]').focus();
    });
  };

  const pictures = new Map();
  const pictureKey = (track, stem) => track + ':' + stem;
  TR.load = (track, stem) => {
    const key = pictureKey(track, stem);
    if (!pictures.has(key)) {
      const entry = { song: null };
      entry.pending = (async () => {
        try {
          const { url: path, rate, n, dur, bars } = await window.CRATE.api('api/stems/peaks', { track, stem });
          const response = await fetch(url(path));
          if (!response.ok) return null;
          const pk = new Uint8Array(await response.arrayBuffer());
          if (!pk.length || pk.length !== n || !(rate > 0) || !(dur > 0) || !Array.isArray(bars) || bars.length < 2) return null;
          return entry.song = { pk, rate, dur, bars };
        } catch (e) {
          return null;
        }
      })().then(song => {
        if (!song) pictures.delete(key);
        return song;
      });
      pictures.set(key, entry);
    }
    return pictures.get(key).pending;
  };
  TR.song = (track, stem) => pictures.get(pictureKey(track, stem))?.song || null;
  const slotSong = id => TR.song(H.part(id)?.track, H.role(id));
  TR.has = id => !!slotSong(id);
  TR.PIECE = ['#e0a458', '#7cc4e8', '#c79be0', '#9fd08a', '#ee8f7f', '#d8d06a'];   // a splice's pieces, in play order
  const barT = (bars, x) => { const i = clamp(Math.floor(x), 0, bars.length - 2); return bars[i] + (x - i) * (bars[i + 1] - bars[i]); };
  // where each piece comes from in the song (null for a rest)
  const cutTimes = (bars, cut) => (cut || []).map(c => c[0] == null ? null : [barT(bars, c[0]), barT(bars, Math.min(c[0] + c[1], bars.length - 1))]);
  TR.pieceBars = c => c[1] * (c[3] || 1) * (c[4] || 1);   // how long a piece plays: its bars, stretched, times its repeats
  // each piece's grip tab in the view ({x, y, w, h} in px, null for a rest or a piece out of view): at its left edge (kept in
  // view while the piece is), a row lower when it would cover an earlier piece's tab (pieces of the same bars)
  TR.pieceTabs = (pieces, w) => {
    const placed = [];
    return pieces.map((q, i) => {
      if (!q || q[1] <= 0 || q[0] >= w) return null;
      const tw = 20 + 6 * String(i + 1).length, x = q[0] < 0 ? Math.min(0, q[1] - tw) : q[0];
      let row = 0;
      while (row < 2 && placed.some(t => t.row === row && x < t.x + t.w + 2 && t.x < x + tw + 2)) row++;
      const t = { x, y: row * 16, w: tw, h: 14, row };
      placed.push(t);
      return t;
    });
  };
  // the stretch of the song a part takes up: its loop, or from its first piece to its last
  const spanTimes = (bars, p) => {
    const t = cutTimes(bars, p.cut).filter(Boolean);
    return t.length ? [Math.min(...t.map(q => q[0])), Math.max(...t.map(q => q[1]))] : loopTimes(bars, p);
  };
  const loopTimes = (bars, p) => {
    const from = clamp(p.bar0, 0, bars.length - 2);
    const to = Math.min(bars.length - 1, from + TR.srcBars(p.n, p.k));
    return [barT(bars, from), barT(bars, to)];   // (a half bar: halfway between its bar lines)
  };
  const surface = canvas => {
    const dpr = window.devicePixelRatio || 1, w = canvas.clientWidth, h = canvas.clientHeight;
    canvas.width = Math.round(w * dpr);
    canvas.height = Math.round(h * dpr);
    const g = canvas.getContext('2d');
    g.scale(dpr, dpr);
    return { g, w, h, dpr };
  };
  TR.drawWave = (canvas, o) => {
    const { g, w, h, dpr } = surface(canvas), { pk, rate, bars, v0, v1, col, busy } = o;
    if (!w || !h || v1 <= v0) return;
    canvas.parentElement.classList.toggle('busy', !!busy);
    const xAt = t => (t - v0) * w / (v1 - v0);
    // a splice: its pieces lit (each numbered in the order it plays), not one loop
    const pieces = cutTimes(bars, o.cut).map(q => q && [xAt(q[0]), xAt(q[1])]);
    const tint = x => { for (let i = pieces.length - 1; i >= 0; i--) if (pieces[i] && x >= pieces[i][0] && x < pieces[i][1]) return TR.PIECE[i % TR.PIECE.length]; return null; };
    const lit = x => pieces.length ? tint(x) : x >= xa && x < xb ? col : null;
    const [a, b] = loopTimes(bars, o), xa = pieces.length ? -9 : xAt(a), xb = pieces.length ? -9 : xAt(b);
    canvas.parentElement.style.setProperty('--loop-left', xa + 'px');
    canvas.parentElement.style.setProperty('--loop-right', (xb - 2) + 'px');
    g.fillStyle = '#1a1f27';
    g.fillRect(xa, 0, xb - xa, h);
    g.font = '10px ui-monospace, Menlo, monospace';
    for (let i = TR.floorBar(bars, v0); i < bars.length && bars[i] <= v1; i++) {
      const x = xAt(bars[i]), gap = xAt(bars[i + 1]) - x;
      if (gap >= 5) {
        g.fillStyle = 'rgba(255,255,255,.07)';
        g.fillRect(x, 0, 1, h);
      }
      if (gap >= 34) {
        g.fillStyle = '#a4adba';
        g.fillText(String(i + 1), x + 4, h - 4);
      }
    }
    for (let px = 0; px < canvas.width; px++) {
      const x = px / dpr, t = v0 + x / w * (v1 - v0);
      const lo = clamp(Math.floor(t * rate), 0, pk.length - 1);
      const hi = Math.min(pk.length, Math.max(lo + 1, Math.ceil((t + (v1 - v0) / canvas.width) * rate)));
      let peak = 0;
      for (let i = lo; i < hi; i++) peak = Math.max(peak, pk[i]);
      const height = Math.max(1, peak / 255 * (h - 6));
      g.fillStyle = lit(x) || '#39404b';
      g.fillRect(x, (h - height) / 2, 1 / dpr, height);
    }
    const tabs = TR.pieceTabs(pieces, w);
    pieces.forEach((q, i) => {   // each piece in its color, with its grip tab (its number and ⠿) on top (also when it is a sliver)
      if (!q) return;
      const c = TR.PIECE[i % TR.PIECE.length], wd = Math.max(2, q[1] - q[0]), t = tabs[i];
      g.fillStyle = 'rgba(255,255,255,.06)';
      g.fillRect(q[0], 0, wd, h);
      g.fillStyle = c;
      g.fillRect(q[0], 0, wd, 3);
      g.fillRect(q[0], 0, 1.5, h);
      g.fillRect(q[0] + wd - 1.5, 0, 1.5, h);
      if (!t) return;
      g.fillRect(t.x, t.y, t.w, t.h);
      if (i === o.pick) { g.strokeStyle = '#fff'; g.lineWidth = 1.5; g.strokeRect(t.x + 0.75, t.y + 0.75, t.w - 1.5, t.h - 1.5); }
      g.fillStyle = '#111'; g.font = 'bold 10px ui-monospace, Menlo, monospace'; g.fillText(String(i + 1), t.x + 4, t.y + 11);
      for (let r = 0; r < 3; r++) for (let k = 0; k < 2; k++) g.fillRect(t.x + t.w - 9 + k * 3, t.y + 3.5 + r * 3, 1.5, 1.5);   // the grip
      if (o.cut[i][2] && q[1] - t.x >= t.w + 16) { g.fillStyle = c; g.fillText('◀', t.x + t.w + 4, t.y + 11); }   // played backwards
    });
    (o.bands || []).forEach(({ spans, label, sel }) => {   // pitch areas along the bottom (the one being chosen: all of it)
      spans.forEach(([f0, f1], i) => {
        const x0 = f0 * w, wd = Math.max(2, (f1 - f0) * w), top = sel ? 0 : h - 13;
        g.globalAlpha = sel ? 0.16 : 0.4; g.fillStyle = sel ? '#fff' : col; g.fillRect(x0, top, wd, h - top);
        g.globalAlpha = 1; g.fillStyle = sel ? '#fff' : col; g.fillRect(x0, top, wd, 1);
        if (!sel && !i && label && g.measureText(label).width + 6 <= wd) {
          g.fillStyle = '#e8ecf2'; g.font = '10px ui-monospace, Menlo, monospace'; g.fillText(label, x0 + 3, h - 3);
        }
      });
    });
    g.fillStyle = col;
    g.fillRect(xa, 0, xb - xa, 3);
    g.fillRect(xa, 0, 2, h);
    g.fillRect(xb - 2, 0, 2, h);
    if (xb - xa >= 26) {
      g.fillRect(xa, 0, 9, 11);
      g.fillRect(xb - 9, 0, 9, 11);
    }
    if (o.fades && xb - xa >= 26) {   // the fades, as a DAW draws a clip's: the line the level follows, the cut-off part
      const [fi, fo] = o.fades, wi = fi * (xb - xa), wo = fo * (xb - xa);   // dimmed, a white handle at each top corner
      g.fillStyle = 'rgba(8,10,14,.55)';
      if (wi) { g.beginPath(); g.moveTo(xa, 0); g.lineTo(xa + wi, 0); g.lineTo(xa, h); g.closePath(); g.fill(); }
      if (wo) { g.beginPath(); g.moveTo(xb, 0); g.lineTo(xb - wo, 0); g.lineTo(xb, h); g.closePath(); g.fill(); }
      g.strokeStyle = '#fff'; g.lineWidth = 1.25;
      g.beginPath();
      if (wi) { g.moveTo(xa, h); g.lineTo(xa + wi, 0); }
      if (wo) { g.moveTo(xb - wo, 0); g.lineTo(xb, h); }
      g.stroke();
      [Math.max(xa + wi, xa + 4), Math.min(xb - wo, xb - 4)].forEach(cx => {
        g.fillStyle = '#fff'; g.fillRect(cx - 3, 0, 6, 6);
        g.strokeStyle = '#11141a'; g.lineWidth = 1; g.strokeRect(cx - 2.5, 0.5, 5, 5);
      });
    }
    if (o.back) {   // the whole loop backwards (Shape): a tag over the middle of what plays
      const xs = pieces.length ? pieces.filter(Boolean).flat() : [xa, xb], l = Math.max(0, Math.min(...xs)), r = Math.min(w, Math.max(...xs));
      g.font = 'bold 10px ui-monospace, Menlo, monospace';
      const t = r - l >= 90 ? '◀ reversed' : '◀', tw = g.measureText(t).width + 8, x = clamp((l + r - tw) / 2, 0, Math.max(0, w - tw));
      const y = pieces.length ? 30 : 13;   // (a splice: below its pieces' tabs, two rows of them)
      g.fillStyle = '#11141a'; g.fillRect(x, y, tw, 14);
      g.fillStyle = col; g.fillText(t, x + 4, y + 11);
    }
  };
  const fallbackWave = (canvas, buffer, col) => {
    const { g, w, h } = surface(canvas), audio = buffer.getChannelData(0);
    const peaks = new Float32Array(w), step = audio.length / w;
    let max = 0;
    for (let x = 0; x < w; x++) {
      const end = Math.floor((x + 1) * step);
      for (let i = Math.floor(x * step); i < end; i += 3) peaks[x] = Math.max(peaks[x], Math.abs(audio[i]));
      max = Math.max(max, peaks[x]);
    }
    g.fillStyle = col;
    for (let x = 0; x < w; x++) {
      const amp = Math.max(1, peaks[x] / (max || 1) * h);
      g.fillRect(x, (h - amp) / 2, 1, amp);
    }
  };
  // the song's peaks with the loop's window drawn from the part's rendered buffer (what plays there), at the song's
  // rate and at the level the song's picture has in that window; null when the window is too small to matter
  const loopPeaks = (song, p) => {
    const [a, b] = loopTimes(song.bars, p), i0 = Math.max(0, Math.floor(a * song.rate)), i1 = Math.min(song.pk.length, Math.ceil(b * song.rate));
    if (i1 - i0 < 2) return null;
    const pk = song.pk.slice(), d = p.buf.getChannelData(0), per = d.length / (i1 - i0), out = new Float32Array(i1 - i0);
    let top = 0, was = 0;
    for (let i = 0; i < out.length; i++) {
      let m = 0;
      for (let j = Math.floor(i * per), e = Math.min(d.length, Math.floor((i + 1) * per)); j < e; j += 2) { const v = Math.abs(d[j]); if (v > m) m = v; }
      out[i] = m; if (m > top) top = m;
    }
    for (let i = i0; i < i1; i++) if (pk[i] > was) was = pk[i];
    for (let i = 0; i < out.length; i++) pk[i0 + i] = Math.min(255, Math.round(out[i] / (top || 1) * (was || 255)));
    return pk;
  };
  const waveBox = id => document.querySelector(`.trwave[data-mxwave="${id}"]`);
  TR.barAt = (id, clientX, half) => {
    const p = H.part(id), box = waveBox(id), song = slotSong(id);
    if (!p || !box || !song || !p._v) return null;
    const r = box.getBoundingClientRect(), t = p._v[0] + (clientX - r.left) / r.width * (p._v[1] - p._v[0]);
    const i = clamp(TR.floorBar(song.bars, t), 0, song.bars.length - 2);
    return i + (half && t >= (song.bars[i] + song.bars[i + 1]) / 2 ? 0.5 : 0);
  };
  // Splice pieces use half-bar boundaries; the ordinary loop's finer movement grid stays as it is.
  TR.sectionAt = (id, clientX) => {
    const p = H.part(id), box = waveBox(id), song = slotSong(id);
    if (!p || !box || !song || !p._v) return null;
    const r = box.getBoundingClientRect(), t = p._v[0] + (clientX - r.left) / r.width * (p._v[1] - p._v[0]);
    const i = clamp(TR.floorBar(song.bars, t), 0, song.bars.length - 2);
    const q = TR.snapOf(p) === 1 ? 1 : 0.5;
    return clamp(Math.round((i + (t - song.bars[i]) / (song.bars[i + 1] - song.bars[i])) / q) * q, 0, song.bars.length - 1);
  };
  TR.paintWave = id => {
    const p = H.part(id), box = waveBox(id);
    if (!p || !box) return;
    const canvas = box.querySelector('canvas'), col = getComputedStyle(box).getPropertyValue('--trcol').trim();
    const song = slotSong(id);
    box.classList.toggle('has-picture', !!song);
    if (song) {
      ensureView(id, song);
      const [v0, v1] = p._v;
      p._prx = p._d || p._cutDrag || !H.prOK(id, p) ? [] : (p.pr || []).map(([a, b, s], k) => {
        const x = (H.prLabels(id) || []).find(y => y.a === a && y.b === b && y.semis === s) || {};
        return { k, spans: prSpans(song, p, p._v, a, b), label: x.chord ? `${x.chord}${x.deg ? ' ' + x.deg : ''} ${TR.prS(s)}` : tuneTxt(s) };
      });
      const sel = p._prsel ? [{ spans: prSpans(song, p, p._v, ...p._prsel), sel: true }] : [];
      // (backwards: the fade in lies over the loop's end in the song, where what you hear starts)
      const L = TR.loopBeats(p), fades = p.cut && p.cut.length && !p._d ? null : sides(p).map(b => b / L);
      // under a groove the loop's window shows what plays (the warped render), not the song's own timing
      const pk = p.buf && !p._d && !(p.cut && p.cut.length) && !TR.back(p) && H.MX?.info?.groove?.prof ? loopPeaks(song, p) : null;
      TR.drawWave(canvas, { ...song, ...(pk ? { pk } : {}), bar0: p._d?.bar0 ?? p.bar0, n: p._d?.n ?? p.n, k: p.k, v0, v1, col, busy: p._busy,
        cut: p._d ? null : p._cutDrag?.cut || p.cut, pick: p._cutDrag ? p._cutDrag.i : p._sectionPick, bands: [...p._prx, ...sel], fades, back: TR.back(p) });
    } else if (p.buf) {
      fallbackWave(canvas, p.buf, col);
    }
  };
  TR.playhead = (id, phase) => {
    const song = slotSong(id), p = H.part(id);
    if (!song || !p._v) return phase;
    if (TR.back(p)) phase = 1 - phase;   // backwards: the line runs back through the song
    return phaseAt(song, p._playingLoop?.track === p.track ? p._playingLoop : p, p._v, phase);
  };
  // where a moment of the loop as it plays (phase 0..1) is in the view (0..1 across it); -1 in a rest of a splice
  const phaseAt = (song, playing, [v0, v1], phase) => {
    const cut = playing.cut || [], pieces = cutTimes(song.bars, cut);
    if (pieces.length) {   // a splice: through each piece in turn (again for a repeat, slower for a stretch, backwards)
      const bar = song.bars[1] - song.bars[0];
      const dur = cut.map((c, i) => (pieces[i] ? pieces[i][1] - pieces[i][0] : c[1] * bar) * (c[3] || 1) * (c[4] || 1));
      let at = phase * dur.reduce((t, d) => t + d, 0);
      for (let i = 0; i < cut.length; i++) {
        if (at <= dur[i]) {
          if (!pieces[i]) return -1;   // a rest: nothing of the song plays
          const one = dur[i] / (cut[i][4] || 1);
          let f = at >= dur[i] ? 1 : (at % one) / one;
          if (cut[i][2]) f = 1 - f;
          return (pieces[i][0] + f * (pieces[i][1] - pieces[i][0]) - v0) / (v1 - v0);
        }
        at -= dur[i];
      }
    }
    const [a, b] = loopTimes(song.bars, playing);
    return (a + phase * (b - a) - v0) / (v1 - v0);
  };

  // the steps [a, b) of a part's loop as it plays, in the view: [[from, to], ...] (a splice: wherever its pieces play them)
  const prSpans = (song, p, v, a, b) => {
    const L = TR.prLen(p), at = f => phaseAt(song, p, v, f / L);
    if (!(p.cut && p.cut.length)) return [[at(a), at(b)]];
    const out = [];
    for (let s = a; s < b; s++) {
      const u = at(s + 0.01), z = at(s + 0.99);
      if (u === -1 || z === -1) continue;
      const pad = (z - u) / 98, x0 = Math.min(u, z) - Math.abs(pad), x1 = Math.max(u, z) + Math.abs(pad), l = out[out.length - 1];
      if (l && Math.abs(l[1] - x0) < 1e-4) l[1] = x1; else if (l && Math.abs(l[0] - x1) < 1e-4) l[0] = x0; else out.push([x0, x1]);
    }
    return out;
  };
  TR.setLoop = async (id, bar0, n) => {
    const p = H.part(id), song = slotSong(id);
    const nb = song ? song.bars.length - 1 : p?.bars;
    if (!nb || H.isOS(id) || !Number.isFinite(bar0) || !Number.isFinite(n)) return;
    const next = TR.moveTo({ ...p, n: Math.round(n) }, halves(bar0), nb);
    if (next.bar0 === p.bar0 && next.n === p.n) return;
    const request = {};
    p._loopRequest = request;
    p._busy = false;
    const timer = setTimeout(() => {
      if (H.part(id) !== p || p._loopRequest !== request || !p._loading) return;
      p._busy = true;
      TR.paintWave(id);
    }, 150);
    try {
      const pending = H.loop(id, next.bar0, next.n);
      const label = waveBox(id)?.closest('.trk').querySelector('.trbars');
      if (label) label.textContent = TR.barsText(p);
      TR.paintWave(id);
      await pending;
    } finally {
      clearTimeout(timer);
      if (p._loopRequest === request) {
        delete p._loopRequest;
        p._busy = false;
        TR.paintWave(id);
      }
    }
  };
  const geometry = box => {
    const id = box.dataset.mxwave, p = H.part(id), song = slotSong(id);
    if (!song || !p._v) return null;
    const [v0, v1] = p._v, rect = box.getBoundingClientRect(), [a, b] = loopTimes(song.bars, p);
    const pxPerSecond = rect.width / (v1 - v0);
    const xAt = t => rect.left + (t - v0) * pxPerSecond;
    const tAt = x => v0 + (x - rect.left) / pxPerSecond;
    return { id, p, song, xAt, tAt, hit: x => TR.hit(xAt(a), xAt(b), x) };
  };
  const lineAt = (bars, t) => {
    const i = TR.floorBar(bars, t);
    return i + clamp((t - bars[i]) / (bars[i + 1] - bars[i]), 0, 1);
  };
  const cursors = { start: 'ew-resize', end: 'ew-resize', move: 'grab', out: 'pointer', fin: 'col-resize', fout: 'col-resize' };
  // the bar (or, snapping to ½, the half bar) the pointer is in
  const snapAt = (p, bars, t) => { const q = TR.snapOf(p); return q < 1 ? Math.floor(lineAt(bars, t) / q) * q : TR.floorBar(bars, t); };
  // a track's fade in and out (p.fadein, p.fadeout: beats of its loop as it plays), never more than the loop together
  TR.loopBeats = p => TR.prLen(p) / 4;
  TR.fades = p => {
    const L = TR.loopBeats(p), fi = clamp(+p?.fadein || 0, 0, L);
    return [fi, clamp(+p?.fadeout || 0, 0, L - fi)];
  };
  TR.fadeText = b => `${Number(b.toFixed(3))} beat${b === 1 ? '' : 's'}`;
  // a stem part played backwards as a whole (p.back, Shape): after its splice, pitch areas and crossfades, before its fades
  TR.back = p => !!p?.back && p.track != null && !p.sample;
  // the fades at the loop's left and right in the song: [in, out], backwards [out, in]
  const sides = p => { const f = TR.fades(p); return TR.back(p) ? [f[1], f[0]] : f; };
  // the loop as the mixer plays it: backwards when so (the mirror of the render, as stems.render's back), then faded
  // in and out (a straight line in level, as stems.fade_loop and the Live set's Utility), every pass; the part's own
  // buffer when it has neither. Kept beside the buffer until a fade or the direction changes
  const fadedOf = new WeakMap();
  // the hits in a loop (sample indices, in the order heard; backwards, of the loop reversed), as Live's transient
  // markers: where the high end (the first difference) jumps 6 dB over the two hops before it (256 samples a hop,
  // round the loop's end), not in the quiet (45 dB under its loudest hop), 50 ms apart at least (the stronger kept);
  // each placed 1 ms before its first sample over a quarter of its peak. Kept beside the buffer
  const hitsOf = new WeakMap();
  TR.hits = (buf, back) => {
    const k = back ? 'b' : 'f', had = hitsOf.get(buf) || {};
    if (had[k]) return had[k];
    const n = buf.length, sr = buf.sampleRate, ch = buf.numberOfChannels, hop = 256, F = Math.ceil(n / hop), d = new Float32Array(n);
    for (let c = 0; c < ch; c++) { const x = buf.getChannelData(c); for (let i = 0; i < n; i++) d[i] += x[back ? n - 1 - i : i] / ch; }
    const end = d[n - 1];
    for (let i = n - 1; i > 0; i--) d[i] -= d[i - 1];
    d[0] -= end;
    const E = new Float32Array(F); let top = -Infinity;
    for (let f = 0; f < F; f++) {
      let s = 1e-12; const a = f * hop, b = Math.min(n, a + hop);
      for (let i = a; i < b; i++) s += d[i] * d[i];
      E[f] = 10 * Math.log10(s / (b - a)); top = Math.max(top, E[f]);
    }
    const N = Float32Array.from(E, (e, f) => e - Math.max(E[(f + F - 1) % F], E[(f + F - 2) % F])), gap = Math.ceil(0.05 * sr / hop);
    let peaks = [];
    for (let f = 0; f < F; f++) {
      if (N[f] < 6 || E[f] < top - 45 || N[f] < N[(f + F - 1) % F] || N[f] < N[(f + 1) % F]) continue;
      const q = peaks[peaks.length - 1];
      if (q != null && f - q < gap) { if (N[f] > N[q]) peaks[peaks.length - 1] = f; } else peaks.push(f);
    }
    if (peaks.length > 1 && peaks[0] + F - peaks[peaks.length - 1] < gap) peaks = N[peaks[0]] >= N[peaks[peaks.length - 1]] ? peaks.slice(0, -1) : peaks.slice(1);
    const pre = Math.round(0.001 * sr), hits = peaks.map(f => {
      const a = Math.max(0, (f - 1) * hop), b = Math.min(n, (f + 1) * hop);
      let m = 0; for (let i = a; i < b; i++) m = Math.max(m, Math.abs(d[i]));
      let i = a; while (i < b && Math.abs(d[i]) < m / 4) i++;
      return (i - pre + n) % n;
    }).sort((x, y) => x - y);
    hitsOf.set(buf, { ...had, [k]: hits });
    return hits;
  };
  // Transients' fade after each hit, as a gain a sample (BL.tenvOf: 0..99): 1 ms up to full from wherever the last
  // fade had got to, then down by e every TR.tenvTau seconds; before the first hit, the last one's fade, a loop on.
  // A loop with no hits is left as it is
  TR.tenvTau = v => 0.003 * 2 ** (v / 10);   // (0: 3 ms, clicks; 50: 0.1 s; 90: 1.5 s)
  TR.tenvGain = (buf, back, v) => {
    const n = buf.length, sr = buf.sampleRate, hits = TR.hits(buf, back), g = new Float32Array(n).fill(1);
    if (!hits.length) return g;
    const A = Math.max(1, Math.round(0.001 * sr)), K = 1 / (TR.tenvTau(v) * sr), fade = t => Math.exp(-Math.max(0, t - A) * K);
    let last = hits[hits.length - 1] - n, from = 1, next = 0;
    for (let i = 0; i < n; i++) {
      if (next < hits.length && i >= hits[next]) { from = i ? g[i - 1] : fade(i - last); last = hits[next++]; }
      const t = i - last;
      g[i] = t < A ? from + (1 - from) * t / A : fade(t);
    }
    return g;
  };
  TR.faded = (buf, p) => {
    const [fi, fo] = TR.fades(p), back = TR.back(p), tenv = BLEND.tenvOf(p);
    if (!buf || !(fi || fo || back || tenv < 100)) return buf;
    const key = `${fi}|${fo}|${TR.loopBeats(p)}|${back}|${tenv}`, had = fadedOf.get(buf);
    if (had?.key === key) return had.out;
    const n = buf.length, beat = n / TR.loopBeats(p), a = Math.round(fi * beat), b = Math.round(fo * beat);
    const out = new AudioBuffer({ length: n, numberOfChannels: buf.numberOfChannels, sampleRate: buf.sampleRate });
    const env = tenv < 100 ? TR.tenvGain(buf, back, tenv) : null;
    for (let c = 0; c < buf.numberOfChannels; c++) {
      const x = buf.getChannelData(c).slice();
      if (back) x.reverse();
      if (env) for (let i = 0; i < n; i++) x[i] *= env[i];
      for (let i = 0; i < a; i++) x[i] *= i / a;
      for (let i = 0; i < b; i++) x[n - 1 - i] *= (i + 1) / b;
      out.copyToChannel(x, c);
    }
    fadedOf.set(buf, { key, out });
    return out;
  };
  // a stem track's Shape (the button after its effects): fade in and out in beats, the same fields as the handles at
  // the loop's top corners, and the whole loop backwards; its picture is the loop as you hear it
  TR.shapeHTML = id => {
    const p = H.part(id), L = TR.loopBeats(p), f = TR.fades(p), back = TR.back(p), cut = p.cut && p.cut.length;
    const slider = (w, i) => `<span class="mxlab"${i ? ' style="margin-left:10px"' : ''}>fade ${w}</span><input type="range" min="0" max="${L}" step="0.25" value="${f[i]}" data-trfade="${id}:${w}" aria-label="Fade ${w}, beats" style="width:150px"><output data-trfadeo="${id}:${w}">${TR.fadeText(f[i])}</output>`;
    return `<div class="mxtrimbox"><canvas class="mxshape" data-mxshape="${id}"></canvas>
      <div class="mxtrimbar">${slider('in', 0)}${slider('out', 1)}
      <button class="tbtn mxtg${back ? ' on' : ''}" data-mxback="${id}" aria-pressed="${back}" style="margin-left:14px" title="play the whole loop backwards${cut ? ': the last piece first, each one mirrored (a piece already backwards plays forwards)' : ''}; the fades stay at the start and end of what you hear">◀ reverse</button>
      <button class="tbtn" data-mxshear="${id}" title="hear the loop once, as it plays">▶ hear it</button>
      <span style="flex:1"></span><span class="sub">in beats · the handles at the loop's top corners set the same fades${back ? ' (reversed: the fade in sits at the loop\'s right end in the song)' : ''}</span></div></div>`;
  };
  // the panel's sliders, readouts and picture after a fade changed elsewhere (a handle dragged)
  TR.shapeSync = id => {
    const p = H.part(id);
    if (!p) return;
    TR.fades(p).forEach((v, i) => {
      const k = CSS.escape(id + ':' + ['in', 'out'][i]), el = document.querySelector(`input[data-trfade="${k}"]`), o = document.querySelector(`[data-trfadeo="${k}"]`);
      if (el && +el.value !== v) el.value = v;
      if (o) o.textContent = TR.fadeText(v);
    });
    TR.shapeDraw(id);
  };
  // the loop as you hear it, start to end: backwards, faded (the line), a splice's pieces in their colors
  TR.shapeDraw = id => {
    const p = H.part(id), c = document.querySelector(`canvas[data-mxshape="${CSS.escape(id)}"]`);
    if (!p || !c) return;
    const { g, w, h } = surface(c);
    if (!w || !h) return;
    const row = document.querySelector(`[data-mxrow="${CSS.escape(id)}"]`), col = (row && getComputedStyle(row).getPropertyValue('--trcol').trim()) || '#9fb0c8';
    const L = TR.loopBeats(p), [fi, fo] = TR.fades(p), back = TR.back(p), spans = [];
    g.fillStyle = '#0d1015'; g.fillRect(0, 0, w, h);
    for (let b = 0; b < L; b++) { g.fillStyle = b % 4 ? 'rgba(255,255,255,.05)' : 'rgba(255,255,255,.14)'; g.fillRect(b / L * w, 0, 1, h); }
    if (p.cut && p.cut.length) {
      const T = p.cut.reduce((t, x) => t + TR.pieceBars(x), 0);
      let at = 0;
      p.cut.forEach((x, i) => { let a = at / T, b = (at += TR.pieceBars(x)) / T; if (back) [a, b] = [1 - b, 1 - a]; spans.push([a, b, TR.PIECE[i % TR.PIECE.length]]); });
    }
    const tint = f => { for (const [a, b, k] of spans) if (f >= a && f < b) return k; return col; };
    const buf = p.buf && TR.faded(p.buf, p);
    if (buf) {
      const d = buf.getChannelData(0), per = d.length / w, step = Math.max(1, Math.floor(per / 40)), m = new Float32Array(Math.ceil(w));
      let pk = 0;
      for (let x = 0; x < m.length; x++) { let v = 0; for (let k = Math.floor(x * per), e = Math.min(d.length, Math.floor((x + 1) * per)); k < e; k += step) v = Math.max(v, Math.abs(d[k])); m[x] = v; pk = Math.max(pk, v); }
      for (let x = 0; x < m.length; x++) { const hh = Math.max(1, m[x] / (pk || 1) * (h - 8)); g.fillStyle = tint(x / w); g.fillRect(x, (h - hh) / 2, 1, hh); }
    }
    g.strokeStyle = '#fff'; g.lineWidth = 1.25; g.beginPath();
    if (fi) { g.moveTo(0, h); g.lineTo(fi / L * w, 0); }
    if (fo) { g.moveTo(w - fo / L * w, 0); g.lineTo(w, h); }
    g.stroke();
    g.font = '10px ui-monospace, Menlo, monospace'; g.fillStyle = '#a4adba';
    for (let b = 0; b < L; b += 4) g.fillText(String(b / 4 + 1), b / L * w + 4, h - 4);
    if (back) { g.fillStyle = col; g.fillText('◀ reversed', 6, 12); }
  };
  // the fade handle under the pointer: the small squares at the top corners of the loop, moved in by its fades
  const fadeAt = (g, clientX, clientY) => {
    const r = waveBox(g.id)?.getBoundingClientRect();
    if (!r || clientY > r.top + 12 || (g.p.cut && g.p.cut.length)) return null;
    const [a, b] = loopTimes(g.song.bars, g.p), [fl, fr] = sides(g.p), L = TR.loopBeats(g.p);
    const xi = g.xAt(a + fl / L * (b - a)), xo = g.xAt(b - fr / L * (b - a));
    const di = Math.abs(clientX - Math.max(xi, g.xAt(a) + 4)), dout = Math.abs(clientX - Math.min(xo, g.xAt(b) - 4));
    if (Math.min(di, dout) > 8) return null;
    return (di <= dout) !== TR.back(g.p) ? 'fin' : 'fout';   // (backwards: the left one is the fade out)
  };
  // how many beats of a spliced loop play the song where the pointer is (two pieces of the same bars: 2)
  const beatsAt = (g, clientX) => {
    const r = waveBox(g.id)?.getBoundingClientRect(), L = TR.prLen(g.p);
    if (!r || !r.width || !(g.p.cut && g.p.cut.length)) return 0;
    const f = (clientX - r.left) / r.width;
    let n = 0;
    for (let s = 0; s < L; s += 4) if (prSpans(g.song, g.p, g.p._v, s, Math.min(L, s + 4)).some(([x0, x1]) => f >= x0 && f < x1)) n++;
    return n;
  };
  // pitch areas on a bass, vocals or other track: the beat (4 steps of the loop as it plays) under the pointer, or null
  // off the loop (inside: snapped to it, when `inside`); the area whose band (along the bottom) is under it
  const beatAt = (g, clientX, inside) => {
    const r = waveBox(g.id)?.getBoundingClientRect(), L = TR.prLen(g.p);
    if (!r || !r.width) return null;
    const f = (clientX - r.left) / r.width;
    if (!(g.p.cut && g.p.cut.length)) {
      const [a, b] = loopTimes(g.song.bars, g.p), ph = (g.tAt(clientX) - a) / (b - a);
      if (!inside && (ph < 0 || ph >= 1)) return null;
      return Math.min(L - 1, Math.max(0, Math.floor(ph * L / 4) * 4));
    }
    for (let s = 0; s < L; s += 4) if (prSpans(g.song, g.p, g.p._v, s, Math.min(L, s + 4)).some(([x0, x1]) => f >= x0 && f < x1)) return s;
    return null;
  };
  const bandAt = (g, clientX, clientY) => {
    const r = waveBox(g.id)?.getBoundingClientRect();
    if (!r || clientY < r.bottom - 14) return null;
    const f = (clientX - r.left) / r.width, b = (g.p._prx || []).find(x => x.spans.some(([x0, x1]) => f >= x0 && f < x1));
    return b ? b.k : null;
  };
  // the splice piece whose grip tab is under the pointer (or the top edge of a piece, just under the tabs), or null
  const tabAt = (g, clientX, clientY) => {
    const r = waveBox(g.id)?.getBoundingClientRect();
    if (!r || !(g.p.cut && g.p.cut.length)) return null;
    const x = clientX - r.left, y = clientY - r.top, pieces = cutTimes(g.song.bars, g.p.cut).map(q => q && [g.xAt(q[0]) - r.left, g.xAt(q[1]) - r.left]);
    const tabs = TR.pieceTabs(pieces, r.width);
    for (let i = tabs.length - 1; i >= 0; i--) { const t = tabs[i]; if (t && x >= t.x - 2 && x <= t.x + t.w + 2 && y >= t.y - 2 && y <= t.y + t.h + 2) return i; }
    if (y > 16) return null;
    for (let i = pieces.length - 1; i >= 0; i--) if (pieces[i] && x >= pieces[i][0] && x < pieces[i][1]) return i;
    return null;
  };
  const barNo = b => String(b + 1);   // (a half bar: 12.5, the middle of bar 12, as the splice panel writes it)
  // a piece moved to another place in the song: bar b (its length, and so the pitch areas on its steps, kept)
  const pieceText = (i, b, was) => `section ${i + 1} → bar ${barNo(b)}${b === was ? '' : ` (${b > was ? '+' : ''}${b - was})`}`;
  const loopControls = list => {
    let drag;
    const grabbing = on => document.documentElement.classList.toggle('trgrabbing', on);
    const unpiece = d => {   // a piece drag over: its preview gone (what setCut stores is drawn instead)
      delete d.p._cutDrag;
      grabbing(false);
      const tip = waveBox(d.id)?.querySelector('.trtip');
      if (tip) tip.hidden = true;
      TR.paintWave(d.id);
    };
    list.addEventListener('pointerdown', e => {
      const box = e.target.closest('.trwave');
      if (!box || e.button !== 0 || e.target.closest('button')) return;
      const g = geometry(box);
      if (!g) return;
      const { p, song, tAt } = g, x = e.clientX;
      if (e.shiftKey && !e.altKey && H.prOK(g.id, p) && beatsAt(g, x) > 1) {   // two pieces play these bars: which one is meant can't be told here
        e.preventDefault(); toast('these bars play more than once in the splice: Shift-drag on the strip in the Splice panel to choose which'); return;
      }
      const s0 = e.shiftKey && !e.altKey && H.prOK(g.id, p) ? beatAt(g, x) : null;
      const fade = s0 == null ? fadeAt(g, x, e.clientY) : null;   // a fade handle, at the loop's top corners
      const grip = s0 == null && p.cut?.length ? tabAt(g, x, e.clientY) : null;   // a splice piece's grip tab: moving the piece
      const mode = s0 != null ? 'area' : grip != null ? 'piece' : p.cut?.length ? 'section' : fade || g.hit(x);   // Shift inside the loop: choosing a pitch area
      e.preventDefault();
      box.focus({ preventScroll: true });
      list.setPointerCapture(e.pointerId);
      drag = {
        ...g, x, mode, pointer: e.pointerId, moved: false, s0, s1: s0, band: H.prOK(g.id, p) ? bandAt(g, x, e.clientY) : null,
        loop: { bar0: p.bar0, n: p.n, k: p.k, half: p.half }, view: p._v.slice(),
        offset: snapAt(p, song.bars, tAt(x)) - p.bar0, fades: [p.fadein, p.fadeout],
        piece: grip, line: lineAt(song.bars, tAt(x)),
      };
      if (mode === 'piece') grabbing(true);
    });
    window.addEventListener('pointermove', e => {
      const x = e.clientX;
      if (!drag) {
        const box = e.target.closest?.('.trwave');
        const g = box && geometry(box);
        if (g) box.style.cursor = g.p.cut?.length ? (tabAt(g, x, e.clientY) != null ? 'grab' : 'pointer') : cursors[fadeAt(g, x, e.clientY) || g.hit(x)];
        return;
      }
      const d = drag;
      if (e.pointerId !== d.pointer || H.part(d.id) !== d.p) return;
      if (d.mode === 'piece') {   // a piece follows the pointer, by its own grid: whole bars, or half bars when it was made on one (⇧: half bars)
        d.moved ||= Math.abs(x - d.x) > 3;
        if (!d.moved) return;
        const c = d.p.cut[d.piece], bars = d.song.bars, nb = Math.min(bars.length - 1, d.p.bars || 9999);
        const q = e.shiftKey || TR.snapOf(d.p) !== 1 || c[0] % 1 ? 0.5 : 1;
        const b = clamp(Math.round((c[0] + lineAt(bars, d.tAt(x)) - d.line) / q) * q, 0, Math.max(0, nb - c[1]));
        if (d.p._cutDrag?.cut[d.piece][0] !== b) {
          const cut = d.p.cut.map(z => z.slice());
          cut[d.piece][0] = b;
          d.p._cutDrag = { cut, i: d.piece };
          TR.paintWave(d.id);
        }
        const box = waveBox(d.id), tip = box?.querySelector('.trtip');
        if (!tip) return;
        tip.textContent = pieceText(d.piece, b, c[0]); tip.hidden = false;
        tip.style.left = clamp(d.xAt(barT(bars, b)) - box.getBoundingClientRect().left, 0, Math.max(0, box.clientWidth - tip.offsetWidth)) + 'px';
        return;
      }
      if (d.mode === 'section') {   // off a tab: a click picks the section, a drag pans
        d.moved ||= Math.abs(x - d.x) > 3;
        const [v0, v1] = d.view;
        if (d.moved && v1 - v0 < d.song.dur) TR.view(d.id, ...TR.pan(v0, v1, d.tAt(d.x) - d.tAt(x), d.song.dur));
        return;
      }
      if (d.mode === 'fin' || d.mode === 'fout') {   // a fade: in quarter beats (⇧: sixteenths of one)
        d.moved ||= Math.abs(x - d.x) > 2;
        if (!d.moved) return;
        const [a, b] = loopTimes(d.song.bars, d.p), L = TR.loopBeats(d.p), q = e.shiftKey ? 16 : 4;
        const f = (d.tAt(x) - a) / (b - a), v = Math.round(((d.mode === 'fin') !== TR.back(d.p) ? f : 1 - f) * L * q) / q;
        const other = TR.fades(d.p)[d.mode === 'fin' ? 1 : 0];
        d.p[d.mode === 'fin' ? 'fadein' : 'fadeout'] = clamp(v, 0, L - other);
        TR.paintWave(d.id);
        TR.shapeSync(d.id);
        const box = waveBox(d.id), tip = box?.querySelector('.trtip');
        if (!tip) return;
        tip.textContent = `fade ${d.mode === 'fin' ? 'in' : 'out'} ${TR.fadeText(TR.fades(d.p)[d.mode === 'fin' ? 0 : 1])}`; tip.hidden = false;
        tip.style.left = clamp(x - box.getBoundingClientRect().left, 0, Math.max(0, box.clientWidth - tip.offsetWidth)) + 'px';
        return;
      }
      if (d.mode === 'area') {   // a drag once it reaches another beat
        const s = beatAt(d, x, true);
        if (s == null || (s === d.s0 && !d.moved)) return;
        d.s1 = s; d.moved = true;
        const a = Math.min(d.s0, s), b = Math.max(d.s0, s) + 4, box = waveBox(d.id), tip = box?.querySelector('.trtip');
        d.p._prsel = [a, Math.min(TR.prLen(d.p), b)];
        TR.paintWave(d.id);
        if (!tip) return;
        tip.textContent = H.barTxt(a, b); tip.hidden = false;
        tip.style.left = clamp(x - box.getBoundingClientRect().left, 0, Math.max(0, box.clientWidth - tip.offsetWidth)) + 'px';
        return;
      }
      d.moved ||= Math.abs(x - d.x) > 3;
      if (!d.moved) return;
      if (d.mode === 'out') {
        const [v0, v1] = d.view;
        if (v1 - v0 < d.song.dur) TR.view(d.id, ...TR.pan(v0, v1, d.tAt(d.x) - d.tAt(x), d.song.dur));
        return;
      }
      const bars = d.song.bars, nb = bars.length - 1, t = d.tAt(x);
      if (d.mode === 'move') d.p._d = TR.moveTo(d.loop, snapAt(d.p, bars, t) - d.offset, nb);
      else {
        const resize = d.mode === 'start' ? TR.resizeStart : TR.resizeEnd;
        d.p._d = resize(d.loop, lineAt(bars, t), nb);
      }
      TR.paintWave(d.id);
      const box = waveBox(d.id), tip = box?.querySelector('.trtip');
      if (!tip) return;
      const p = d.p._d, [a, b] = loopTimes(bars, { ...d.loop, ...p }), at = d.mode === 'end' ? b : a;
      tip.textContent = d.mode === 'move' ? TR.barsText({ ...d.loop, ...p }).split(' · ')[0] : `${p.n} bar${p.n === 1 ? '' : 's'}`;
      tip.hidden = false;
      tip.style.left = clamp(d.xAt(at) - box.getBoundingClientRect().left, 0, Math.max(0, box.clientWidth - tip.offsetWidth)) + 'px';
    });
    const finish = e => {
      if (!drag || e.pointerId !== drag.pointer) return;
      const d = drag, p = d.p, bars = d.song.bars;
      drag = null;
      if (d.mode === 'fin' || d.mode === 'fout') {   // a fade set: heard at once, kept (an undo step)
        const tip = waveBox(d.id)?.querySelector('.trtip');
        if (tip) tip.hidden = true;
        if (e.type !== 'pointerup') [p.fadein, p.fadeout] = d.fades;
        TR.paintWave(d.id);
        TR.shapeSync(d.id);
        if (e.type === 'pointerup' && d.moved && H.part(d.id) === p) H.fade(d.id);
        return;
      }
      const band = e.type === 'pointerup' && !d.moved && d.band != null ? (p.pr || [])[d.band] : null;
      if (d.mode === 'area' || band) {   // an area chosen (Shift-click: one beat), or a click on an area's band: its menu
        delete p._prsel;
        const tip = waveBox(d.id)?.querySelector('.trtip');
        if (tip) tip.hidden = true;
        TR.paintWave(d.id);
        if (e.type !== 'pointerup' || H.part(d.id) !== p) return;
        if (band) H.area(d.id, band[0], band[1]);
        else H.area(d.id, Math.min(d.s0, d.s1), Math.min(TR.prLen(p), Math.max(d.s0, d.s1) + 4));
        return;
      }
      if (d.mode === 'piece') {   // let go: kept where it is (one undo step); a click on the tab picks that piece
        const to = p._cutDrag;
        unpiece(d);
        if (e.type !== 'pointerup' || H.part(d.id) !== p) return;
        if (!d.moved) { H.selectSection(d.id, d.piece); return; }
        if (to && to.cut[d.piece][0] !== p.cut[d.piece][0]) { p._sectionPick = d.piece; H.checkpoint(); H.moveSection(d.id, to.cut, d.piece); }
        return;
      }
      if (d.mode === 'section') {
        if (e.type === 'pointerup' && !d.moved && H.part(d.id) === p) {
          const t = d.tAt(e.clientX), spans = cutTimes(bars, p.cut);
          let index = -1, nearest = Infinity;
          spans.forEach((span, i) => {
            if (!span) return;
            const distance = Math.max(span[0] - t, t - span[1], 0);
            if (distance < nearest) { index = i; nearest = distance; }
          });
          if (index >= 0) H.selectSection(d.id, index);
        }
        return;
      }
      let next = p._d;
      delete p._d;
      if (H.part(d.id) !== p) return;
      const tip = waveBox(d.id)?.querySelector('.trtip');
      if (tip) tip.hidden = true;
      if (e.type === 'pointerup' && !d.moved && d.mode === 'out') {
        next = TR.moveTo(d.loop, snapAt(p, bars, d.tAt(e.clientX)), bars.length - 1);
      }
      if (e.type === 'pointerup' && next) TR.setLoop(d.id, next.bar0, next.n);
      TR.paintWave(d.id);
      if(e.type==='pointerup')TR.select(d.id);
    };
    window.addEventListener('pointerup', finish);
    window.addEventListener('pointercancel', finish);
    window.addEventListener('keydown', e => {   // Esc: a piece being moved goes back
      if (e.key !== 'Escape' || drag?.mode !== 'piece') return;
      e.preventDefault(); e.stopImmediatePropagation();
      const d = drag;
      drag = null;
      unpiece(d);
    }, true);
    list.addEventListener('keydown', e => {
      if (!e.target.matches('.trwave') || !['ArrowLeft', 'ArrowRight'].includes(e.key)) return;
      const g = geometry(e.target);
      if (!g) return;
      e.preventDefault();
      e.stopPropagation();
      if (g.p.cut?.length && e.altKey) {   // ⌥← ⌥→: the picked section moves a step of its grid (⌥⇧: half a bar)
        const i = g.p._sectionPick ?? 0, c = g.p.cut[i];
        if (!c || c[0] == null) return;
        const q = e.shiftKey || TR.snapOf(g.p) !== 1 || c[0] % 1 ? 0.5 : 1, nb = Math.min(g.song.bars.length - 1, g.p.bars || 9999);
        const b = clamp(c[0] + (e.key === 'ArrowLeft' ? -q : q), 0, Math.max(0, nb - c[1]));
        if (b === c[0] || g.p._loading) return;
        const cut = g.p.cut.map(z => z.slice());
        cut[i][0] = b;
        g.p._sectionPick = i;
        H.checkpoint();   // (each nudge its own undo step)
        H.moveSection(g.id, cut, i);
        const tip = e.target.querySelector('.trtip');
        if (tip) { tip.textContent = pieceText(i, b, c[0]); tip.hidden = false; tip.style.left = clamp(g.xAt(barT(g.song.bars, b)) - e.target.getBoundingClientRect().left, 0, Math.max(0, e.target.clientWidth - tip.offsetWidth)) + 'px'; clearTimeout(tip._t); tip._t = setTimeout(() => { tip.hidden = true; }, 900); }
        return;
      }
      if (g.p.cut?.length) {
        const current = g.p._sectionPick ?? 0, step = e.key === 'ArrowLeft' ? -1 : 1;
        H.selectSection(g.id, (current + step + g.p.cut.length) % g.p.cut.length);return;
      }
      const edit = e.shiftKey ? TR.grow : TR.nudge, d = e.key === 'ArrowLeft' ? -1 : 1;
      const next = edit(g.p, d, g.song.bars.length - 1);
      TR.setLoop(g.id, next.bar0, next.n);
    });
  };

  const firstBar = song => song.bars[1] - song.bars[0];
  // the view tracks open in: Loops unless you chose Whole song; your last choice is remembered (also after going to the
  // play strip and back, or a reload)
  const viewPreset = () => {
    if (!H.MX._viewPreset) {
      let saved = null;
      try { saved = localStorage.getItem('dcStemsView'); } catch (e) {}
      H.MX._viewPreset = saved === 'song' ? 'song' : 'loop';
    }
    return H.MX._viewPreset;
  };
  const ensureView = (id, song) => {
    const p = H.part(id), key = pictureKey(p.track, H.role(id));
    if (p._viewKey === key && !p._preset) return;
    const preset = p._preset || (!p._v ? viewPreset() : null);
    const [a, b] = spanTimes(song.bars, p);
    if (preset === 'loop') {
      p._v = TR.loopView(a, b, firstBar(song), song.dur);
      p._viewMode = 'loop';
    } else if (preset === 'song' || p._viewMode === 'song') {
      p._v = [0, song.dur];
      p._viewMode = 'song';
    } else {
      const half = (p._v[1] - p._v[0]) / 2, mid = (a + b) / 2;
      p._v = TR.pan(mid - half, mid + half, 0, song.dur);
      p._viewMode = 'custom';
    }
    delete p._preset;
    p._viewKey = key;
  };
  const viewActive = mode => {
    const tracks = H.MX.order.filter(id => H.part(id)?.track != null);
    if (!tracks.length) return mode === (viewPreset());
    return tracks.every(id => {
      const p = H.part(id);
      return (p._preset || p._viewMode || viewPreset()) === mode;
    });
  };
  const paintViewSwitch = () => {
    document.querySelectorAll('#trview button').forEach(b => {
      const on = viewActive(b.dataset.trview);
      b.setAttribute('aria-pressed', on);
    });
  };
  TR.view = (id, v0, v1) => {
    const p = H.part(id), song = slotSong(id);
    if (!song || !(v1 > v0)) return;
    ensureView(id, song);
    p._v = TR.pan(v0, v1, 0, song.dur);
    p._viewMode = p._v[0] === 0 && p._v[1] === song.dur ? 'song' : 'custom';
    TR.paintWave(id);
    paintViewSwitch();
  };
  const presetView = (id, mode) => {
    const p = H.part(id);
    if (p?.track == null) return;
    p._preset = mode;
    TR.paintWave(id);
  };
  const viewButton = (attr, mode, label, pressed = '') =>
    `<button type="button" class="tbtn" data-${attr}="${mode}" ${pressed}>${label}</button>`;
  TR.viewSwitch = () => `<span class="seg" id="trview" aria-label="Track views">
    ${viewButton('trview', 'song', 'Whole song', `aria-pressed="${viewActive('song')}"`)}
    ${viewButton('trview', 'loop', 'Loops', `aria-pressed="${viewActive('loop')}"`)}
    </span>`;
  TR.zoomButtons = `<span class="trzoom" aria-label="Waveform view">
    ${viewButton('trz', 'loop', 'Loop')}${viewButton('trz', 'song', 'Whole song')}
    </span>`;
  const viewControls = list => {
    list.addEventListener('click', e => {
      const global = e.target.closest('[data-trview]'), local = e.target.closest('[data-trz]');
      if (global) {
        H.MX._viewPreset = global.dataset.trview;
        try { localStorage.setItem('dcStemsView', H.MX._viewPreset); } catch (e) {}
        H.MX.order.forEach(id => presetView(id, H.MX._viewPreset));
      } else if (local) presetView(local.closest('.trwave').dataset.mxwave, local.dataset.trz);
      else return;
      paintViewSwitch();
    });
    list.addEventListener('wheel', e => {
      const box = e.target.closest('.trwave'), g = box && geometry(box);
      if (!g) return;
      const [v0, v1] = g.p._v, span = v1 - v0, dur = g.song.dur;
      let next;
      if (e.ctrlKey || e.metaKey) {
        const at = clamp((g.tAt(e.clientX) - v0) / span, 0, 1);
        next = TR.zoom(v0, v1, at, Math.exp(e.deltaY * 0.01), dur, 2 * firstBar(g.song));
      } else if (Math.abs(e.deltaX) > Math.abs(e.deltaY)) {
        next = TR.pan(v0, v1, e.deltaX * span / box.clientWidth, dur);
      } else return;
      e.preventDefault();
      TR.view(g.id, ...next);
    }, { passive: false });
  };

  window.TRACKS = TR;
})();
// ---------- 🎛 Mashup (the stem mixer; the tab was called Stems): drums, bass, vocals and "other" from different songs, on one tempo and key
// (digitalcrate/stems.py, docs/plans/stems.md). Parts are rendered by the server to exactly n bars at the tempo and
// looped here on one bar clock; volume, EQ and delay are live Web Audio.
{let apiBusy=0,apiLast=0;  // requests you are waiting on: the look-ahead (prefetch) stays out of their way, since the server does one thing at a time well
 const preApi=(...args)=>window.CRATE.api(...args),api=(...args)=>{apiBusy++;return window.CRATE.api(...args).finally(()=>{apiBusy--;apiLast=performance.now()})},TR=window.TRACKS,PROJ=window.PROJ||{};  // (this file's main part is one closure; what's appended after it gets its helpers from CRATE)
 const STEMS=['drums','tops','bass','vocals','other'],ROLES=[...STEMS,'oneshot','vox','pad','rack','skip'],ICON={drums:'🥁',tops:'🥢',bass:'🎸',vocals:'🎤',other:'🎹',oneshot:'✦',vox:'✧',pad:'☁',rack:'#',skip:'⏭'},PITCHED=new Set(['bass','vocals','other']);
 const F_=F;  // the library's sample fields (F is also a local name in places below)
 // (a pad track is a one-shot track that holds its sample: the same machinery, its own dice and search)
 const MAXT=48;  // tracks in a mashup
 const CLEANED=new Set(['other','vocals']);  // tracks with a Clean switch (its setting is the track's: a new part keeps it)
 HELP.fx=['Effects in the Live set','<b>effects as Live devices</b> (the default): the audio is exported without the effects, and Live\'s own devices are set to match, fitted to the mixer by measuring them in Live. On each track that uses them: EQ Eight, Delay, Hybrid Reverb (playing the mixer\'s own impulse response), and for harmonics a rack that plays the part beside a Saturator (the driven sound) or a Roar (the octave). A track with its own reverb (room, decay, pre-delay, high cut) gets a response file of its own in its Hybrid Reverb; its pre-delay and high cut are in that file, not yet checked against Live by a bounce. With GLUE on, Drums, Tops and drum racks go into a group track with a Compressor; with MASTER on, the Main track gets an EQ Eight and two Compressors and its fader sits at -0.9 dB. You can change all of it in Live. It is close, not identical: the delay\'s echoes are a little duller around 4 to 5 kHz, and the compressors let go at their own pace.<br><br>Each track\'s devices are set from the first snapshot it plays in. A later snapshot\'s levels and mutes carry; its own EQ, delay, reverb and harmonics don\'t, and the message after the export says how many snapshots that leaves out. <b>as the strip plays</b> puts such a part on a second track set its way, except a layer that stays into the next snapshot (it keeps its first settings). Spatial FX are devices too: held at the knobs in scenes, automated over the run in the arrangement and as the strip plays.<br><br><b>effects rendered</b>: fixed audio with the loop tails wrapped. Untouched legacy routing renders EQ, delay and reverb. Reordered chains also render harmonics in their chosen position. Active ordered Spatial FX or Duck is rejected explicitly rather than omitted; bypass those stages or use Live devices. Glue and master are not rendered. Each snapshot keeps its own settings.<br><br><b>dry</b>: no effects.<br><br>Not exported in any mode: the ducks (Live\'s devices can\'t follow the drums the way the mixer does) and Warble. The blends between snapshots are in the set only when it is laid out <b>as the strip plays</b>.'];  // (the ? beside the export's effects select)
 HELP.layout=['Where the clips go in the Live set','<b>scenes</b> (the default): each snapshot is a row of Session View; launch a row to recall it.<br><br><b>arrangement</b>: the snapshots end to end in the Arrangement, each as long as you choose, with a hard cut between them.<br><br><b>both</b>: the two together.<br><br><b>as the strip plays</b>: the play strip on auto, once through, as one continuous Arrangement: each snapshot held for the strip\'s hold, each transition over its own bars, every layer with its own style and bars, ending on the last snapshot after its hold. A part\'s clip runs where it sounds, so clips overlap where a blend does (a slot gets a second track for that). The blends are automation you can edit: each track\'s <b>Blend</b> Utility (its Gain: the crossfade, a cut, a level that glides) and, for a filter handoff, its <b>Blend filter</b> EQ Eight (the cutoffs). Both come before the track\'s effects, so reverb and delay ring on after a part has gone. A locator at each snapshot and each transition, the loop brace over the whole run.<br><br>Each snapshot is also a scene in Session View, to launch while you tinker: its parts on the tracks they play on in the run, at the snapshot\'s own levels. The blends and Spatial FX are automation in the Arrangement only, and a scene\'s clips may still play through it as it stands at the playhead, so a track can come in silent or filtered: move its Blend Gain and Live leaves that automation off until you press Back to Arrangement. Shown when there are two snapshots or more.'];  // (the ? beside the export's layout select)
 HELP.racks=['Drum racks in the Live set','<b>racks as Drum Racks</b> (the default): each drum rack track becomes a MIDI track with Live\'s Drum Rack, a pad for each of your pads and takes playing its sample as set here (as far as Live\'s Drum Sampler can), and each snapshot\'s pattern a MIDI clip with swing, humanize and flams in the notes\' timing, where the mixer plays them. You can edit the notes and pads in Live; the swing is fixed in the notes.<br><br><b>racks as Drum Racks, groove editable</b>: the same, but the notes sit on the grid and the swing is a groove in the set\'s Groove Pool, named after it ("DigitalCrate swing 25%"), so in Live the groove\'s Timing sets the swing (100% as here, 0% straight) and its Random the humanize. Live\'s randomness is its own, not the same nudges as here, set to the same spread as your humanize. A rack swung more than 50% can\'t be a groove in Live: its swing stays in its notes.<br><br><b>racks as audio</b>: the pattern rendered here as a looping audio clip, exactly as the mixer plays it, with nothing to edit in Live. The safe choice if Live refuses the set.<br><br>With <b>effects rendered</b>, racks are always audio. Shown only when the mashup has a drum rack.'];  // (the ? beside the export's racks select)
 const exHasRack=()=>MX.order.some(id=>role(id)==='rack'&&MX.slots[id])||(MX.snaps||[]).some(sn=>sn&&Object.entries(sn.slots||{}).some(([id,q])=>q&&(q.stem==='rack'||(sn.roles||{})[id]==='rack'))),
  exRkSaid=x=>x?` · ${x.tracks>1?`${x.tracks} drum racks`:'drum rack'} ${x.form==='midi'?'as Drum Racks with MIDI':x.form==='groove'?`as Drum Racks with MIDI${x.grooves?` and ${x.grooves} groove${x.grooves>1?'s':''}`:''}`:'as audio'}${x.note?` (${String(x.note).replace(/^as audio: /,'')})`:''}`:'';
 // the layout the export uses: "as the strip plays" needs two snapshots (with fewer, the arrangement)
 const exLay=()=>{const l=['session','arrangement','both','strip'].includes(MX.exLay)?MX.exLay:'session';return l==='strip'&&(MX.snaps||[]).length<2?'arrangement':l};
 const exFx=()=>['rendered','live','dry'].includes(MX.exFx)?MX.exFx:'live',
  exFxSaid=e=>{if(!e||typeof e!=='object'||e.mode==='dry')return 'dry'+(e&&e.note?` (${String(e.note).replace(/^none: /,'')})`:'');const l=['eq','delay','reverb'].filter(k=>e[k]).map(k=>`${k==='eq'?'EQ':k} on ${e[k]}`).join(', ');const x=e.extras||{},more=[x.harmonics?`harmonics on ${x.harmonics}`:'',x.duck?`duck on ${x.duck}`:'',x.glue?'glue':'',x.master?'master':''].filter(Boolean).join(', '),all=[l,more].filter(Boolean).join(', ');return (e.note?e.note+' · ':'')+(all?`${all} ${e.mode==='live'?'as Live devices':'rendered in'}`:'no effects in use')+(e.not_carried?` · ${e.not_carried} snapshot${e.not_carried>1?'s\'':'\'s'} own effect settings not carried: Live devices are set from each track\'s first snapshot; use effects rendered to keep them`:'')};
 HELP.areas=['Pitch areas in the Live set','<b>areas rendered</b> (the default): each pitch area is shifted here and written into the part\'s audio, so it sounds exactly as in the mixer. In Live the clip plays its file untouched and shows no pitch envelope; the areas can\'t be changed there.<br><br><b>areas editable</b>: the audio is exported without the areas, and each one becomes a step in the clip\'s Transposition envelope (Clip View → Envelopes → Clip → Transposition). You can move, resize or retune the steps in Live. Live\'s Complex Pro warping does the shifting, so it sounds different from the mixer, usually less clean.<br><br>Shown only when the mashup has a pitch area.'];  // (the ? beside the export's areas select)
 const isPad=id=>role(id)==='pad',isVox=id=>role(id)==='vox',isOS=id=>role(id)==='oneshot'||role(id)==='vox'||role(id)==='pad',  // (vox: a one-shot track dealt voices only)
 has=p=>!!p&&(p.track!=null||!!p.sample||Array.isArray(p.pads)||Array.isArray(p.loops));  // a one-shot slot plays a library sample at steps of a cycle; has: the slot holds something
 const KEYS=['C','C#','D','D#','E','F','F#','G','G#','A','A#','B'].flatMap(k=>[k,k+'m']);
 // slots have ids; MX.roles[id] is the stem a slot plays (several slots can play one stem); MX.slots[id] is its part
 const MX={bpm:PROJ.bpm||100,key:'',groove:'',reverb:{type:'plate',decay:1.8},mast:{on:true,chain:null,built:0},glue:{on:true},slots:{},order:STEMS.slice(),roles:Object.fromEntries(STEMS.map(x=>[x,x])),on:false,t0:0,n:null,info:null,rated:0,recent:{},master:null,names:{}};
 const role=id=>MX.roles[id]||id;
 function label(id){return TR.label(id)}
 try{MX.recent=JSON.parse(localStorage.getItem('dcStemsRecent')||'{}')||{}}catch(e){MX.recent={}}
 try{MX.favOnly=localStorage.getItem('dcMxFavOnly')==='1'}catch(e){MX.favOnly=false}  // ♥ next to 🎲 all: the dice deals from your favorites only (this browser's, not the mix's)
 function adopt(sv){const ids=sv.order&&sv.order.length?sv.order:[...new Set([...STEMS,...Object.keys(sv.slots||{})])];MX.order=ids;MX.roles=Object.fromEntries(ids.map(id=>[id,(sv.roles||{})[id]||((sv.slots||{})[id]||{}).stem||(STEMS.includes(id)?id:'other')]))}
 // undo: every saved change of the mixer is a step (a drag is one step); ⌘Z / ⌘⇧Z walk them
 const UN={u:[],r:[],cur:null,t:0,busy:false};
 function undoNote(J){if(UN.busy)return;const o=JSON.parse(J);delete o.savedSig;delete o.snapsOf;delete o.name;const k=JSON.stringify(o),bare=x=>x.replace(/,"imp":\d+/g,'').replace(/,"align":\{[^}]*\}/g,'');
  if(UN.cur===null){UN.cur=k;return}if(k===UN.cur)return;if(bare(k)===bare(UN.cur)){UN.cur=k;return}const now=performance.now();  // (a deal's record id arriving is not a step)
  if(now-UN.t>600||!UN.u.length){UN.u.push(UN.cur);if(UN.u.length>100)UN.u.shift()}UN.t=now;UN.cur=k;UN.r=[]}
 // track numbers: each track (an id in the mixer or any snapshot) gets the next one when it first appears and keeps it
 // for the life of the mix (MX.num {id: n}, MX.numNext); a removed track's stays its own, never given again. Not in
 // sig(): an older mix numbered as it opens isn't a change
 function renum(){const N=MX.num=MX.num&&typeof MX.num==='object'?MX.num:{};let nx=Math.max(MX.numNext|0,1,...Object.values(N).map(n=>(n|0)+1));
  for(const m of [MX,...(MX.snaps||[]),MX.loose])for(const id of (m&&m.order)||[])if(!(N[id]>0))N[id]=nx++;
  MX.numNext=nx}
 // the mixer as save() writes it (fields left unset are undefined, so JSON drops them)
 const mixNow=()=>(renum(),{v:5,num:MX.num,numNext:MX.numNext,sel:MX.snapSel??undefined,loose:MX.loose||undefined,bpm:MX.bpm,key:MX.key,groove:MX.groove||'',names:MX.names&&Object.keys(MX.names).length?MX.names:undefined,name:MX.name||'',savedSig:MX.savedSig||null,snapsOf:MX.snapsOf||null,fx:MX.fx!==false,reverb:MX.reverb,master:{on:MX.mast.on},glue:{on:MX.glue.on},duck:MX.duck||{},snaps:MX.snaps||[],trans:MX.trans||[],autoHold:MX.autoHold||8,breath:BREATH.saved(MX),order:MX.order,roles:MX.roles,slots:Object.fromEntries(MX.order.filter(s=>MX.slots[s]).map(s=>{const p=MX.slots[s];
   return [s,{stem:role(s),track:p.track,bar0:p.bar0,n:p.n,k:p.k||1,cut:p.cut&&p.cut.length?p.cut.map(c=>c.slice()):undefined,xf:p.cut&&p.cut.length&&p.xf||undefined,off:p.off||0,ct:p.ct||0,bars:p.bars,why:p.why,artist:p.artist,title:p.title,pads:rackPads(p),loops:skipLoops(p),from:p.loops?skFrom(p.from):undefined,seq:p.loops?(p.seq||[]).slice():undefined,res:p.loops?p.res||16:undefined,run:p.loops?skRun(p.run):undefined,density:p.loops?skDens(p.density):undefined,...(p.loops?skMelody(p):{}),swing:p.pads&&p.swing||undefined,human:p.pads&&p.human||undefined,seed:p.pads&&p.seed||undefined,tall:p.pads&&p.tall||undefined,wide:p.pads&&p.wide||undefined,sample:p.sample,sid:p.sid,sub:p.sub,cat:p.cat,dur:p.dur,key:p.key,semis:p.semis,steps:p.steps,every:p.every,trim:p.trim||null,warp:p.warp||0,fin:p.fin||0,fout:p.fout||0,back:p.back||undefined,hold:p.hold||undefined,gate:p.gate&&Object.keys(p.gate).length?{...p.gate}:undefined,pr:p.pr&&p.pr.length?p.pr.map(x=>x.slice()):undefined,fit:p.fit,db:p.db||0,mute:!!p.mute,lock:!!p.lock,...BLEND.fxFields(p),eq:p.eq||[0,0,0],dly:p.dly||0,dt:p.dt||'1/8',fb:p.fb??0.35,eqOn:p.eqOn!==false,dlyOn:p.dlyOn!==false,rev:p.rev||0,revOn:p.revOn!==false,harm:p.harm==null?null:BLEND.harmAmt(p),hup:p.hup||undefined,legacyLoop:p.legacyLoop||undefined,kit:p.kit||undefined,hk:p.hk==='oct'?'oct':undefined,cond:p.cond||undefined,tune:p.tune?{...p.tune}:undefined,fadein:p.fadein||undefined,fadeout:p.fadeout||undefined,half:p.half||undefined,speed:p.speed||undefined,imp:p.imp||undefined,alignOff:p.alignOff||undefined,align:BLEND.alignOn(p)?{ms:+p.align.ms||0,pol:p.align.pol<0?-1:1}:undefined}]}))});
 // persist + record an undo step; returns the JSON (callers that send the mix use it, not a re-read of localStorage)
 let saveWarned=false;
 const save=()=>{let J;try{J=JSON.stringify(mixNow())}catch(e){console.warn('mixer save',e);return null}
  try{localStorage.setItem('dcStems',J)}catch(e){console.warn('mixer save',e);if(!saveWarned){saveWarned=true;toast("the browser wouldn't store the mixer (storage full?): Save in the name menu (⌘S) still works")}}
  undoNote(J);return J};
 const sig=(v=5,legacyShape=false)=>JSON.stringify({bpm:MX.bpm,key:MX.key||'',...(MX.groove?{groove:MX.groove}:{}),...(Object.keys(MX.names||{}).length?{names:MX.names}:{}),fx:MX.fx!==false,reverb:[MX.reverb.type,MX.reverb.decay],duck:BLEND.duckSig(MX,v<4?['bass']:undefined,v>=5),...(MX.mast.on?{}:{master:{on:false}}),...(MX.glue.on?{}:{glue:{on:false}}),
  snaps:MX.snaps||[],trans:MX.trans||[],...((MX.autoHold||8)!==8?{autoHold:MX.autoHold}:{}),...BREATH.sigPart(MX),slots:MX.order.map(id=>{
   const p=MX.slots[id];
   if(!has(p))return [role(id),null];
   const part=[p.track,p.sample||(p.pads?JSON.stringify(rackPads(p)):p.loops?JSON.stringify([skFrom(p.from),skipLoops(p),p.seq||[],p.res||16,skRun(p.run),skDens(p.density),skMelody(p)]):undefined),p.steps,p.every,p.trim||null,p.bar0,p.n,p.k||1,p.off||0,p.db||0,!!p.mute,
    p.eq||[0,0,0],p.dly||0,p.dt||'1/8',p.eqOn!==false,p.dlyOn!==false,p.rev||0,p.revOn!==false];
   const shape=[p.warp||0,p.fin||0,p.fout||0];
   if(legacyShape)part.splice(5,0,...shape);
   if(v>=2){
    part.push(p.ct||0,p.fb??0.35,BLEND.harmAmt(p),!!p.legacyLoop);
    if(shape.some(Boolean))part.push(...shape);
    if(p.cond)part.push(p.cond);
    if(TR.tuneOn(p))part.push('tune',TR.tuneSig(p));
    if(p.hk==='oct')part.push('oct');
    if(p.fadein||p.fadeout)part.push('fade',p.fadein||0,p.fadeout||0);
    if(p.tenv!=null)part.push('tenv',p.tenv);
    if(p.wob)part.push('wob',BLEND.wobOf(p));
    if(p.back||p.hold||(p.gate&&Object.keys(p.gate).length))part.push('shot',!!p.back,p.gate||{},!!p.hold);
    if(p.cut&&p.cut.length)part.push('cut',p.cut,p.xf||0);
    if(p.pr&&p.pr.length)part.push('pr',p.pr);
    if(p.alignOff)part.push('alignOff');
    if(p.eq8||p.fxOrder||BLEND.rvbClean(p.rvb))part.push('fx',BLEND.fxFields(p));
    if(p.pads&&(p.swing||p.human))part.push('groove',p.swing||0,p.human||0,p.seed||1);
   }
   return [role(id),part];
  })});
 function restore(sv){
  const {order,roles,slots,snaps,trans,duck}=sv;
  MX.names=Object.fromEntries(Object.entries(sv.names&&typeof sv.names==='object'?sv.names:{}).filter(([id,n])=>typeof n==='string'&&n.trim()).map(([id,n])=>[id,n.trim().slice(0,32)]));MX.rename=null;
  MX.loose=sv.loose||null;MX._selWant=sv.sel??null;
  MX.mast.on=sv.master?.on!==false;BLEND.mxRoute(MX);
  MX.glue.on=sv.glue?.on!==false;MX.bus?.g?.set(MX.glue.on);
  MX.slots=slots||{};
  adopt({order,roles,slots});
  BLEND.adopt(MX,{snaps,trans,duck,autoHold:sv.autoHold});
  BREATH.adopt(MX,sv.breath);
  MX.num=sv.num&&typeof sv.num==='object'?{...sv.num}:{};MX.numNext=sv.numNext|0;renum();  // (an older mix: numbered in the order its tracks appear)
  const v=sv.v||1;
  if(v>=5)return;
  const clean=MX.savedSig&&(MX.savedSig===sig(v)||(v<2&&MX.savedSig===sig(1,true)));
  for(const mix of [MX,...MX.snaps]){
   // Before v4, a Duck setting belonged to Bass even if its slot was later reassigned.
   if(v<4)for(const id of Object.keys(mix.duck||{})){
    const r=mix.roles?.[id]||mix.slots?.[id]?.stem||id;
    if(r==='other'||r==='tops')delete mix.duck[id];
   }
   if(v>=3)continue;
   Object.entries(mix.slots||{}).forEach(([id,p])=>{
    if(p?.track==null)return;
    if((mix.roles?.[id]||p.stem||id)==='drums')p.kit=true;
    if(v>=2)return;
    // Older renders left out the last bar of a full-song loop and rounded half bars to even.
    const k=p.k||1,roundsUp=k===0.5&&p.n>1&&p.n%4===1;
    if(!p.bars||TR.srcBars(p.n,k)>=p.bars||roundsUp)p.legacyLoop=true;
    if(p.harm==null)p.hup='auto';  // wait to see whether the old mixer would have enabled harmonics
    else{
     p.harm=BLEND.harmAmt(p);
     if(p.harm)p.hup=true;
    }
   });
  }
  if(clean)MX.savedSig=sig();
 }
 // Give each migrated kit its own Tops row in the mixer and across the strip, even where the row is empty.
 function splitKits(){
  const songs=new Set((MX.songs||[]).filter(song=>song.tops).map(song=>song.track));
  const mixes=[MX,...MX.snaps], splits=[];
  for(const mix of mixes){
   for(const id of mix.order||[]){
    const p=mix.slots?.[id];
    if(p?.kit&&(mix.roles?.[id]||p.stem||id)==='drums'&&songs.has(p.track))splits.push({mix,id,p});
   }
  }
  if(!splits.length)return false;
  const clean=MX.savedSig===sig();
  const used=new Set(mixes.flatMap(mix=>mix.order||[])),companions=new Map();
  for(const id of new Set(splits.map(split=>split.id))){
   const base=id+'~tops';
   let tops=base;
   if(mixes.some(mix=>has(mix.slots?.[base])||(mix.roles?.[base]&&mix.roles[base]!=='tops'))){
    let suffix=2;
    while(used.has(base+'~'+suffix))suffix++;
    tops=base+'~'+suffix;
   }
   used.add(tops);
   companions.set(id,tops);
  }
  const fields=['track','bar0','n','k','off','ct','legacyLoop','artist','title','bars','db','mute','lock',
   'eq','eq8','fxOrder','eqOn','dly','dt','fb','dlyOn','rev','revOn','rvb','hk','fadein','fadeout','tenv','back','half'];
  for(const {mix,id,p} of splits){
   const tops=companions.get(id);
   mix.slots[tops]={stem:'tops'};
   for(const field of fields)if(p[field]!==undefined)mix.slots[tops][field]=['eq','fxOrder'].includes(field)?p[field].slice():field==='eq8'?p.eq8.map(b=>({...b})):field==='rvb'?{...p.rvb}:p[field];
   delete p.kit;
   delete p._key;
  }
  for(const [id,tops] of companions){
   for(const mix of mixes){
    if(mix.order.includes(tops))continue;
    const at=mix.order.indexOf(id);
    mix.order.splice(at<0?mix.order.length:at+1,0,tops);
    mix.roles[tops]='tops';
   }
  }
  if(clean)MX.savedSig=sig();
  return true;
 }
 try{
  const sv=JSON.parse(localStorage.getItem('dcStems')||'null');
  if(sv){
   MX.bpm=sv.bpm||MX.bpm;MX.key=sv.key||'';MX.groove=sv.groove||'';MX.name=sv.name||'';MX.savedSig=sv.savedSig||null;
   MX.snapsOf=sv.snapsOf||null;MX.fx=sv.fx!==false;
   if(sv.reverb)MX.reverb=sv.reverb;
   restore(sv);
  }
  const o=JSON.parse(localStorage.getItem('dcStemsOpened')||'null');  // (none stored yet: a mix saved or opened before counts as open)
  if(o){MX.opened=o.name||null;MX.openedAt=o.at||null}else if(sv&&sv.savedSig&&sv.name)MX.opened=sv.name;
 }catch(e){}
 const dirty=()=>MX.savedSig?sig()!==MX.savedSig:MX.order.some(id=>has(MX.slots[id]));
 function markSave(){
  const b=$('mxsave');if(!b)return;
  const d=dirty(),saving=!!MX._saving;
  b.classList.toggle('dirty',d);
  b.disabled=saving;
  const l=b.querySelector('span');if(l)l.textContent=saving?'Saving…':'Save';
  b.title=saving?'saving this combination':d?'unsaved changes: save to keep this combination (it also counts as a strong 👍)':'saved';
  // (the name in the bar: a dot while there are unsaved changes)
  const f=$('mxfile');if(f){f.classList.toggle('dirty',d);const dot=f.querySelector('.mxfiledot');if(dot)dot.hidden=!d}
  BLEND.markSnap();
 }
 const state0=()=>({bpm:MX.bpm,key:MX.key||null,groove:MX.groove||'',slots:Object.fromEntries(MX.order.filter(s=>MX.slots[s]&&!MX.slots[s].pads&&!MX.slots[s].loops).map(s=>[s,{stem:role(s),track:MX.slots[s].track,bar0:MX.slots[s].bar0,n:MX.slots[s].n,k:MX.slots[s].k||1,off:MX.slots[s].off||0,ct:MX.slots[s].ct||undefined,sample:MX.slots[s].sample||undefined,semis:MX.slots[s].sample?MX.slots[s].semis||0:undefined,steps:MX.slots[s].sample?MX.slots[s].steps:undefined,every:MX.slots[s].sample?MX.slots[s].every||1:undefined,hold:MX.slots[s].sample&&MX.slots[s].hold||undefined,trim:MX.slots[s].sample&&MX.slots[s].trim||undefined,pr:MX.slots[s].pr&&MX.slots[s].pr.length?MX.slots[s].pr:undefined,cut:MX.slots[s].cut&&MX.slots[s].cut.length?MX.slots[s].cut:undefined,xf:MX.slots[s].cut&&MX.slots[s].cut.length&&MX.slots[s].xf||undefined,back:TR.back(MX.slots[s])||undefined,mute:MX.slots[s].mute||undefined,solo:MX.slots[s].solo||undefined}]))});  // (a one-shot or pad track's sample and hits: its notes count as harmony for the others; only what you hear counts: mute, solo; a splice is scored on its pieces)
 const state=()=>{const o=state0();MX.order.forEach(id=>{const p=MX.slots[id];if(p&&p.loops)p.loops.forEach((l,i)=>{o.slots[id+'~'+i]={stem:skStem(skFrom(p.from)),track:l.track,bar0:l.bar0,n:p.n||1,k:l.k||1,off:0,mute:p.mute||undefined,solo:p.solo||undefined}})});return o};  // (a Step Slicer's layers: parts of their own, as the server counts what plays)
 const barLenM=()=>240/MX.bpm,DT={'1/4':1/4,'1/8':1/8,'3/16':3/16,'1/16':1/16};
 // audio: source -> low shelf -> mid -> high shelf (and its low-pass past -6 dB) -> harmonics -> volume -> out, and volume -> send -> delay (with feedback) -> out
 function chain(stem){const p=MX.slots[stem];if(p._c)return p._c;BLEND.out(MX,AC);p._c=BLEND.mkChain(AC,MX.master,MX.bus);if(window.BREATH)queueMicrotask(BREATH.kick);return p._c}  // (breath: its stage in before the part starts)
 function apply(stem){const p=MX.slots[stem];if(!p||!p._c)return;const solo=MX.order.some(s=>MX.slots[s]&&MX.slots[s].solo);
  BLEND.applyChain(p._c,BLEND.mixOf(p,role(stem),{on:!p.mute&&(!solo||p.solo),fx:MX.fx!==false,bar:barLenM(),DT,hc:p._hc,duck:(MX.duck||{})[stem]}),AC.currentTime);wobSync(stem)}
 function initHarm(id){
  const p=MX.slots[id];
  if(!p.buf||isOS(id))return;
  const auto=p.sub>=0.85&&p.harm==null, undecided=p.hup==='auto';
  const legacy=p._legacyHc||(p.hk!=='oct'&&p._hc);
  const upgrade=(undecided?auto:p.hup)&&legacy&&MX.fx!==false;
  if(!auto&&!upgrade&&!undecided)return;
  const clean=MX.savedSig&&!dirty(), snap=MX.snaps[MX.snapSel], saved=snap?.slots[id];
  const same=saved&&BLEND.snapSig({order:[id],slots:{[id]:p}})===BLEND.snapSig({order:[id],slots:{[id]:saved}});
  const adjust=part=>{
   if(auto)part.harm=1;
   if(upgrade){part.db=Math.min(6,(part.db||0)+BLEND.legacyHarmDb(part,legacy));delete part.hup}
   else if(part.hup==='auto'){
    if(auto)part.hup=true;
    else delete part.hup;
   }
  };
  adjust(p);
  if(same&&(!upgrade||saved.hup))adjust(saved);
  if(clean)MX.savedSig=sig();
 }
 // Repeat-one is a local audition of the existing rendered splice. The full order remains the saved/exported part.
 function sectionSpan(p,index){const cut=p._playingLoop?.cut||p.cut;if(!cut?.length||!Number.isInteger(index)||!cut[index]||!p.buf)return null;
  const total=cut.reduce((n,c)=>n+TR.pieceBars(c),0),start=cut.slice(0,index).reduce((n,c)=>n+TR.pieceBars(c),0)/total,end=start+TR.pieceBars(cut[index])/total;
  return (TR.back(p)?[1-end,1-start]:[start,end]).map(f=>f*p.buf.duration)}
 // a section repeated with a crossfade (p.xf): rendered on its own, its end fading into its own start (as the whole
 // splice's last piece does), not a slice of the whole one, whose start holds the piece before it fading out. Until it
 // has come the slice plays; then the section starts again on it. null: none (no crossfade, a rest, or still coming)
 function soloSection(id,p){const i=p._repeatPiece,cut=p._playingLoop?.cut||p.cut;if(!Number.isInteger(i)||!p.xf||!cut?.[i]||cut[i][0]==null||p.track==null||!p._key)return null;
  const T=cut.reduce((n,c)=>n+TR.pieceBars(c),0),k=p.k||1,a=Math.round(16*cut.slice(0,i).reduce((n,c)=>n+TR.pieceBars(c),0)/k),b=a+Math.round(16*TR.pieceBars(cut[i])/k);
  const pr=(p.pr||[]).map(([x,y,s])=>[Math.max(x,a)-a,Math.min(y,b)-a,s]).filter(([x,y])=>y>x),key=p._key+'|solo|'+JSON.stringify(cut[i])+'|'+T;
  if(p._solo?.key===key)return p._solo.buf;if(p._soloWant===key)return null;p._soloWant=key;
  const rq={track:p.track,stem:role(id),bar0:p.bar0,n:p.n,k,bpm:MX.bpm,semis:TR.semis(p.semis,p),cond:p.cond,tune:TR.tuneReq(p,MX.key),cut:[cut[i]],xf:p.xf,pr:pr.length?pr:undefined};
  api('api/stems/render',rq).then(r=>decode(url(r.url))).then(buf=>{if(MX.slots[id]!==p||p._soloWant!==key)return;p._solo={key,buf};if(MX.on&&p._repeatPiece===i&&p._s)startSrc(id)}).catch(()=>{if(p._soloWant===key)delete p._soloWant});
  return null}
 function sourcePosition(p,time=AC.currentTime){const v=p._s;if(!v)return 0;if(!v.loop)return ((time-MX.t0)%p.buf.duration+p.buf.duration)%p.buf.duration;const t=Math.max(0,time-v.when)+v.offset,[a,b]=v.loop;
  const at=t<b?t:a+(t-b)%(b-a);return v.map?v.map[0]+at/(b-a)*(v.map[1]-v.map[0]):at}  // (a section on its own: where that is in the whole)
 function repeatSection(id,index){const p=MX.slots[id];if(!p||p._loading||!sectionSpan(p,index))return;
  TR.select(id);p._repeatPiece=index;p._sectionPick=index;p._sectionJump=true;if(MX.on)startSrc(id);draw()}
 function followSections(id){const p=MX.slots[id];if(!p)return;delete p._repeatPiece;delete p._sectionJump;
  if(p._s?.map){if(MX.on)startSrc(id)}else if(p._s){const v=p._s,at=AC.currentTime,pos=sourcePosition(p,at);v.src.loopStart=0;v.src.loopEnd=v.src.buffer.duration;v.loop=[0,v.src.buffer.duration];v.offset=pos;v.when=at}
  draw()}
 function startSrc(stem){const p=MX.slots[stem];if(!p||!p.buf||!MX.on||isOS(stem))return;const c=chain(stem),when=Math.max(AC.currentTime+0.03,MX.t0);stopSrc(stem,when);  // (the clock's start can lie ahead: play, or a snapshot switched to on a bar line)
  
  const src=AC.createBufferSource(),g=AC.createGain(),al=BLEND.alignOn(p)&&role(stem)==='bass'?p.align:null,pol=al&&al.pol<0?-1:1,solo=soloSection(stem,p),map=solo&&sectionSpan(p,p._repeatPiece);
  src.buffer=solo?TR.faded(solo,{...p,fadein:0,fadeout:0}):TR.faded(p.buf,p);src.loop=true;src.connect(g);g.connect(c.in);g.gain.setValueAtTime(0,when);g.gain.linearRampToValueAtTime(pol,when+0.012);  // (a section on its own: backwards and with its Transients as the whole is, not with the whole's fades)
  const d=p.buf.duration,span=solo?[0,solo.duration]:sectionSpan(p,p._repeatPiece),loop=span||[0,d],len=loop[1]-loop[0];
  let offset=p._sectionJump&&span?span[0]:loop[0]+(((when-MX.t0)%len)+len)%len;delete p._sectionJump;
  if(al&&al.ms)offset=loop[0]+((offset-loop[0]-al.ms/1000)%len+len)%len;  // (the bass later by ms: its loop starts that much earlier, circularly; inverted, g fades in to -1)
  const wb=wobStart(src,when,stem);if(wb)offset=loop[0]+((offset-loop[0]+wb.shift)%len+len)%len;
  src.loopStart=loop[0];src.loopEnd=loop[1];src.start(when,offset);p._s={src,g,when,offset,loop,map,w:wb&&wb.w};apply(stem)}  // joins at the right place in the bar
 function stopSrc(stem,when){const p=MX.slots[stem];if(p&&p._sk)skipStop(p,when);if(!p||!p._s)return;const t=when||AC.currentTime;try{p._s.g.gain.setTargetAtTime(0,t,0.006);p._s.src.stop(t+0.05);p._s.w?.o.stop(t+0.05)}catch(e){}p._s=null}
 // Warble (BLEND.wobOf, Other tracks): the source's speed 1 + d·cos(2π(t − t0)/L), L the length in seconds and 1 + d the
 // Amount's cents as a ratio. Over a cycle it averages 1, so the loop is never more than d·L/2π off its place in the bar,
 // and it joins that much along, so it swings around its place rather than behind it. The Amount changed while it plays:
 // where the loop has got to, against where the new depth would have it, is paid back over one cycle (a few cents)
 function wobWant(stem){const p=MX.slots[stem],w=BLEND.wobOf(p);return role(stem)==='other'&&p.track!=null&&w.on&&w.amt>0&&MX.fx!==false?{d:2**(w.amt/1200)-1,L:w.len*barLenM()}:{d:0,L:0}}
 function wobStart(src,when,stem){const w=wobWant(stem);if(!w.d)return null;
  const om=2*Math.PI/w.L,th=om*(when-MX.t0),o=AC.createOscillator(),dg=AC.createGain();
  o.setPeriodicWave(AC.createPeriodicWave(new Float32Array([0,Math.cos(th)]),new Float32Array([0,-Math.sin(th)]),{disableNormalization:true}));  // (cos, in phase with the bar clock from `when`)
  o.frequency.value=1/w.L;dg.gain.value=w.d;o.connect(dg);dg.connect(src.playbackRate);o.start(when);
  const shift=w.d/om*Math.sin(th);return {shift,w:{o,dg,d:w.d,L:w.L,om,t0:MX.t0,tp:when,ep:shift,rc:0,re:when}}}
 function wobErr(x,t){return x.ep+x.d/x.om*(Math.sin(x.om*(t-x.t0))-Math.sin(x.om*(x.tp-x.t0)))+x.rc*(Math.min(Math.max(t,x.tp),x.re)-x.tp)}  // (seconds ahead of its place)
 function wobSync(stem){const p=MX.slots[stem],v=p&&p._s;if(!v||!MX.on)return;const w=wobWant(stem),x=v.w;
  if(!x&&!w.d)return;
  if(x&&Math.abs(x.d-w.d)<1e-9&&(!w.d||x.L===w.L))return;
  if(!x||(w.d&&w.L!==x.L)||x.t0!==MX.t0){startSrc(stem);return}  // (on, or a new length or tempo: it joins again)
  const t1=Math.max(AC.currentTime+0.01,v.when),e1=wobErr(x,t1),rc=-(e1-w.d/x.om*Math.sin(x.om*(t1-x.t0)))/x.L,r=v.src.playbackRate;
  x.dg.gain.cancelScheduledValues(t1);x.dg.gain.setValueAtTime(w.d,t1);r.cancelScheduledValues(t1);r.setValueAtTime(1+rc,t1);r.setValueAtTime(1,t1+x.L);
  Object.assign(x,{d:w.d,tp:t1,ep:e1,rc,re:t1+x.L})}
 function retire(id){
  const c=MX.slots[id]?._c;
  stopSrc(id);
  // Release the duck buses after the source fade while the delay tail rings out.
  if(c){setTimeout(()=>c.applyDucks({}),150);dropLater(c)}
 }
 // tear a retired chain down once its delay/reverb tail has rung out (left wired, every old chain keeps rendering);
 // not one a slot still uses
 function dropLater(c,ms=4000){setTimeout(()=>{if(Object.values(MX.slots).some(q=>q&&q._c===c))return;try{c.drop()}catch(e){}},ms)}
 // one-shots: hits scheduled a little ahead on the mixer's bar clock (16 steps a bar), each through its slot's chain
 let osT=null;const osLive=new Set();
 // one hit of a one-shot: the piece you trimmed it to (the whole sample otherwise), 3 ms in and out so a cut never clicks
 const osTrim=p=>{const t=p.trim;return t&&t[1]-t[0]>0.005?t:[0,1]};
 // what a hit plays: {buf, from, len (s of buffer), rate, out (s it sounds)}. Warped: the server stretched your piece to
 // the length you chose, pitch kept, so it plays whole at normal speed. Else your trimmed piece, at your pitch offset.
 const REVERSED=new WeakMap();  // a buffer played backwards, made once
 const reversed=buf=>{let r=REVERSED.get(buf);if(!r){r=AC.createBuffer(buf.numberOfChannels,buf.length,buf.sampleRate);for(let c=0;c<buf.numberOfChannels;c++)r.copyToChannel(buf.getChannelData(c).slice().reverse(),c);REVERSED.set(buf,r)}return r};
 // (frac: the share of the piece a hit plays, from its start: a step can play half or a quarter; r: the semitones of
 // the pitch area it plays in, on top: tape-style, or warped, its own render once that has come, until then faster)
 const osPlay=(p,dry=p.buf,warped=p.wbuf,frac=1,r=0,tape=false)=>{let q;const wr=r&&warped&&!tape?p.wbufs?.[r]?.buf:null,ar=r&&!warped&&!tape?p.abufs?.[r]?.buf:null;
  if(wr)q={buf:wr,from:0,len:wr.duration,rate:1,out:wr.duration};
  else if(ar){const rate=2**(TR.semis(p.off||0,p)/12);q={buf:ar,from:0,len:ar.duration,rate,out:ar.duration/rate}}  // (an area's own render of your piece: shifted, as long as before)
  else if(warped){const rate=2**(r/12);q={buf:warped,from:0,len:warped.duration,rate,out:warped.duration/rate}}
  else{const rate=2**((TR.semis(p.off||0,p)+r)/12),[a,b]=osTrim(p),d=dry.duration;q={buf:dry,from:a*d,len:(b-a)*d,rate,out:(b-a)*d/rate}}
  if(p.back){q.from=Math.max(0,q.buf.duration-q.from-q.len);q.buf=reversed(q.buf)}  // (never below 0: rounding left it a hair negative for a piece ending at the sample's end, and starting there throws)
  if(frac<1){q.len*=frac;q.out*=frac}
  return q};
 // held: the hit lasts `hold` seconds (until the next hit), going round a loop in the piece it plays (trimmed, warped
 // or reversed as it is), and fading out there: the sample's seamless loop if the library found one inside the piece
 // (not for a warped or reversed one: their own is made), else a crossfaded loop of the piece's body, after its
 // attack (CRATE.holdLoop, baked once). Only a piece too short to loop (under 60 ms) plays to its end and stops.
 const osLoop=p=>{if(!p.buf)return null;const q=osPlay(p,p.buf,p.wbuf,1,0,true),i=!p.warp&&!p.back&&typeof byPath!=='undefined'?byPath.get(p.sample):null;
  return window.CRATE.holdLoop(q.buf,q.from,q.len,i==null?null:window.CRATE.libLoop(i,q.buf))};
 // (o: a piece of a held hit split where a pitch area begins or ends: r its semitones, adv the seconds of the buffer
 // played before it, fi / fo its own fades in seconds)
 function osHit(id,p,when,frac=1,hold=0,o={}){const h=hold>0?osLoop(p):null,q=osPlay(p,p.buf,p.wbuf,frac,o.r||0,!!h);  // (held round its loop: an area shifts it tape-style)
  if(hold>0){if(h){q.buf=h.buf;q.loop=[h.a,h.b];q.out=hold;q.len=undefined}else q.out=Math.min(q.out,hold)}
  if(o.adv){if(q.loop){const [a,b]=q.loop;let f=q.from+o.adv;if(f>=b)f=a+(f-a)%(b-a);q.from=f}  // (round its seamless loop, where it has got to)
   else{const left=q.len-o.adv;if(left<=0.005)return null;q.from+=o.adv;q.len=left;q.out=Math.min(left/q.rate,hold>0?hold:Infinity)}}
  if(o.cap)q.out=Math.min(q.out,o.cap);  // (a sound ringing into an area: this piece stops where the pitch changes)
  const fi=Math.min(q.out/2,Math.max(0.003,o.fi??(p.fin||0)/1000)),fo=Math.min(q.out/2,Math.max(0.003,o.fo??(p.fout||0)/1000));
  const src=AC.createBufferSource(),g=AC.createGain();src.buffer=q.buf;src.playbackRate.value=q.rate;src.connect(g);g.connect(p._c.in);
  g.gain.setValueAtTime(0,when);g.gain.linearRampToValueAtTime(1,when+fi);g.gain.setValueAtTime(1,when+q.out-fo);g.gain.linearRampToValueAtTime(0,when+q.out);
  if(q.loop){src.loop=true;src.loopStart=q.loop[0];src.loopEnd=q.loop[1];src.start(when,q.from);src.stop(when+q.out+0.02)}
  else if(q.len===undefined||q.out<q.len/q.rate-1e-4){src.start(when,q.from);src.stop(when+q.out+0.02)}
  else src.start(when,q.from,q.len);
  src.onended=()=>osLive.delete(src);return src}
 // a hit at step k starts at the pitch of the area it starts in, and is split wherever an area begins or ends while it
 // sounds (held or just ringing), so an area shifts the part of the sound that lies under it (on the
 // steps of the mixer's clock, so "every 2nd / 4th" holds split too), each piece going on from where the sample had got
 // to, at its own pitch, the joins crossfaded over 25 ms (tape-style: a piece shifted up also runs faster).
 const PRXF=0.025;
 function osHits(id,p,k,when,frac,hold,st,cyc){const r0=TR.prAt(p.pr,k%cyc);
  if(!(p.pr||[]).length)return [osHit(id,p,when,frac,hold,{r:r0})];
  const held=hold>0,n=held?Math.round(hold/st):Math.ceil(osPlay(p,p.buf,p.wbuf,frac,0).len/0.5/st)+1,cuts=[];  // (not held: as far as it can ring, an octave down)
  const dj=TR.prFine(p.pr)?0.25:1;  // (an area on quarter steps: looked for that finely)
  for(let j=dj,r=r0;j<n;j+=dj){const x=TR.prAt(p.pr,(k+j)%cyc);if(x!==r){cuts.push([j,x]);r=x}}
  if(!cuts.length)return [osHit(id,p,when,frac,hold,{r:r0})];
  const out=[],end=held?MX.t0+k*st+hold:Infinity;let t=when,r=r0,adv=0;
  for(let i=0;i<=cuts.length;i++){const last=i===cuts.length,t1=last?end:MX.t0+(k+cuts[i][0])*st,dur=t1-t;
   if(dur>0.003){const o={r,adv,fi:i?PRXF:undefined,fo:last?undefined:PRXF};if(!held&&!last)o.cap=dur+PRXF;
    const s=osHit(id,p,t,frac,held?dur+(last?0:PRXF):0,o);if(!s)break;out.push(s);adv+=dur*osPlay(p,p.buf,p.wbuf,1,r,held&&!!osLoop(p)).rate}
   if(!last){t=Math.max(t,t1);r=cuts[i][1]}}
  return out}
 function osTick(){if(!MX.on)return;const now=AC.currentTime,st=barLenM()/16;rackTick(now,st);skipTick(now);
  MX.order.forEach(id=>{const p=MX.slots[id];if(!isOS(id)||!p||!p.buf||!(p.steps||[]).length)return;
   if(!p._c){chain(id);apply(id)}const cyc=(p.n||1)*16;let k=p._next!=null?p._next:Math.ceil((now-MX.t0)/st-1e-6);
   for(;MX.t0+k*st<now+0.25;k++){if(k<0||Math.floor(k/cyc)%(p.every||1)||!p.steps.includes(k%cyc))continue;
    let hold=0;if(p.hold){const s0=k%cyc,later=p.steps.filter(x=>x>s0)[0];hold=((later!=null?later:(p.every||1)>1?cyc:Math.min(...p.steps)+cyc)-s0)*st}  // (held to the next hit; the last one to the first again, or, on a track that rests every other time round, to the end of its turn)
    try{osHits(id,p,k,Math.max(now,MX.t0+k*st),(p.gate||{})[k%cyc]||1,hold,st,cyc).forEach(s=>{if(s)osLive.add(s)})}catch(e){console.error('one-shot',id,e)}}  // one track's failed hit must not stop the others (or be retried forever)
   p._next=k})}
 function play(on){heard();MX.on=on;stopBtn();clearInterval(osT);osLive.forEach(x=>{try{x.stop()}catch(e){}});osLive.clear();
  if(on){AC.resume();MX.t0=AC.currentTime+0.05;MX.order.forEach(id=>{if(MX.slots[id])MX.slots[id]._next=null});MX.order.forEach(startSrc);osT=setInterval(osTick,50);osTick()}else MX.order.forEach(s=>stopSrc(s));draw()}  // (draw starts the play lines)
 // the audio buffer setting (stable or low); audioNow, what the page's context was made with (AUDIO_LOW)
 const audioNow=()=>{try{return AUDIO_LOW?'low':'stable'}catch(e){return 'low'}};  // (a page from before the setting: made low)
 const audioBuf=()=>{try{return localStorage.getItem('dcAudioBuf')==='low'?'low':'stable'}catch(e){return audioNow()}};
 // the audio falling behind: rendering the graph takes longer than playing it (a mix too heavy for this computer). The
 // browser then plays gaps or silence while the page plays on, so say so once a mix. Measured as the audio clock against
 // the wall clock over 4 s: behind by 2% three times running, or 15% once.
 const LAG={c:null,w:0,n:0,said:null};
 setInterval(()=>{const pb=BLEND.pb,on=AC.state==='running'&&!document.hidden&&(MX.on||!!(pb&&pb.playing)),c=AC.currentTime,w=performance.now()/1000;
  if(!on||LAG.c==null){LAG.c=on?c:null;LAG.w=w;LAG.n=0;return}
  const dw=w-LAG.w,lag=dw>0?1-(c-LAG.c)/dw:0;LAG.c=c;LAG.w=w;LAG.n=lag>0.02?LAG.n+1:0;
  const key=MX.opened||MX.name||'';if(LAG.said===key||!(LAG.n>=3||lag>0.15))return;LAG.said=key;LAG.lag=lag;
  const t=$('toast');t.textContent=`⚠ this mix is too heavy to play in real time on this computer: the audio runs ${Math.round(lag*100)}% slow, so it can stutter or go silent (reload the page if it stays silent). Spatial FX's Hall is the heaviest part${audioNow()==='low'?audioBuf()==='low'?'. A bigger audio buffer gives it time.':'. The stable audio buffer is used once you reload the page.':''}`;
  // (on the low latency buffer: a button to switch to the stable one, from the next reload; also in 🎹 MIDI controller and audio)
  if(audioNow()==='low'&&audioBuf()==='low'){t.insertAdjacentHTML('beforeend',' <button id="mxbufstable" title="the audio buffer: stable is bigger, so a heavy mix has time to render (played a little later). From the next reload">use the stable buffer from the next reload</button>');
   $('mxbufstable').onclick=()=>{try{localStorage.setItem('dcAudioBuf','stable')}catch(e){}toast('the stable audio buffer is used once you reload the page')}}
  t.hidden=false;clearTimeout(toast.t);toast.t=setTimeout(()=>t.hidden=true,12000)},4000);
 // Ask for the current parts in parallel. Only the latest sync may swap audio into a slot.
 const cutKey=p=>p&&p.cut&&p.cut.length?p.cut.map(c=>(c[0]==null?'_':c[0])+'+'+c[1]+(c[2]?'r':'')+(c[3]&&c[3]!==1?'s'+c[3]:'')+(c[4]>1?'x'+c[4]:'')).join(',')+(p.xf?'~'+p.xf:''):'';
 // the groove a render is warped to (the server's target: info.groove.prof), as the request carries it and as a short signature for the keys; none until info says
 // (a spliced part keeps its own timing: it carries none)
 const gProf=(p,i=MX.info)=>p&&p.cut&&p.cut.length?undefined:i&&i.groove&&i.groove.prof||undefined;
 const gSig=prof=>prof?'|g'+prof.reduce((h,x)=>(h*31+Math.round(x*1000))|0,7).toString(36):'';
 const renderKey=(p,bpm,semis,i)=>[p.track,p.bar0,p.n,p.k||1,bpm,semis,!!p.legacyLoop,p.cond||0,cutKey(p)].join('|')+(TR.tuneOn(p)?'|t'+TR.tuneKey(p,MX.key||(i||{}).key):'')+(p.pr&&p.pr.length?'|p'+TR.prKey(p.pr):'')+gSig(gProf(p,i));
 let syncing=null,syncId=0;
 // decoded audio is kept by its address (the last 32): going back to a snapshot, or to a part you had, doesn't fetch and
 // decode it again, and a snapshot can be made ready before it is switched to
 const decoded=new Map();
 function decode(path){
  const had=decoded.get(path);
  if(had){decoded.delete(path);decoded.set(path,had);return had}
  const job=decodeNow(path);
  decoded.set(path,job);job.catch(()=>{if(decoded.get(path)===job)decoded.delete(path)});
  if(decoded.size>32)decoded.delete(decoded.keys().next().value);
  return job;
 }
 async function decodeNow(path){
  const response=await fetch(path);
  if(!response.ok)throw new Error(`audio request failed (${response.status})`);
  return AC.decodeAudioData(await response.arrayBuffer());
 }
 const shotMeasures=new WeakMap();
 const sameInput=(a,b)=>a.buf===b.buf&&a.from===b.from&&a.len===b.len&&a.rate===b.rate;
 function measureInput(input,kind){
  const {buf,from,len,rate,out}=input;
  if(from===undefined)return BLEND.harmMeasure(buf,kind);
  if(kind==='drive')return null;  // driven one-shots historically play without level compensation
  if(from===0&&len===buf.duration&&rate===1)return BLEND.harmMeasure(buf,kind);
  const cached=shotMeasures.get(buf);
  if(cached&&sameInput(input,cached.input))return cached.measure;
  // Measure the same piece at the same playback rate as the hit, before its effects.
  const measure=(async()=>{
   const ctx=new OfflineAudioContext(buf.numberOfChannels,Math.max(1,Math.ceil(out*buf.sampleRate)),buf.sampleRate);
   const source=ctx.createBufferSource();
   source.buffer=buf;source.playbackRate.value=rate;source.connect(ctx.destination);source.start(0,from,len);
   return BLEND.harmMeasure(await ctx.startRendering(),kind);
  })().catch(()=>null);
  shotMeasures.set(buf,{input,measure});
  return measure;
 }
 async function acceptAudio(audio,kindOf,owns,accept){
  // A switch, render, pitch or trim edit can finish while a measurement is pending.
  while(owns()){
   const input=audio(),kind=kindOf(),hc=await measureInput(input,kind);
   if(!owns())return;
   if(kind!==kindOf()||!sameInput(input,audio()))continue;
   accept(hc);return;
  }
 }
 function refreshShot(id){
  const p=MX.slots[id];if(!p?.buf)return;
  if(p.warp||(p.pr||[]).length)return sync();  // (a warp, or pitch areas: rendered again for the new piece)
  if(p.hk!=='oct')return;
  return acceptAudio(()=>osPlay(p),()=>BLEND.harmKind(p),()=>MX.slots[id]===p&&!!p.buf,hc=>{
   p._hc=hc;apply(id);
  });
 }
 async function syncShot(id,p,dry,dryKey,key,bpm,owns){
  const accept=(warped,warpKey)=>acceptAudio(()=>osPlay(p,dry,warped),()=>BLEND.harmKind(p),owns,hc=>{
   p.buf=dry;p._key=dryKey;p.wbuf=warped;p._wkey=warpKey;p._hc=hc;
   if(MX.on)chain(id);
   apply(id);
  });
  if(!p.warp){
   delete p._warpRequest;p.wbufs=null;
   shiftAreas(p,dry,key,bpm,owns);  // (in the background: the pitch areas' own renders)
   await accept(null,null);
   return;
  }
  warpAreas(p,key,bpm,owns);  // (in the background: the pitch areas' own renders)
  const trim=osTrim(p),semis=TR.semis(p.off||0,p);
  const body={sample:p.sample,key:key||null,trim,beats:p.warp,bpm,semis};
  const want=[p.sample,key,...trim.map(t=>t.toFixed(5)),p.warp,bpm,semis].join('|');
  if(p._wkey===want&&p.wbuf){await accept(p.wbuf,want);return}
  p._loading=true;hint(id);
  const load=async()=>{
   const r=await api('api/stems/oswarp',body);
   return decode(url(r.url));
  };
  const request=p._warpRequest?.key===want?p._warpRequest:{key:want,pending:load()};
  p._warpRequest=request;
  try{
   const buf=await request.pending;
   await accept(buf,want);
  }catch(e){
   if(owns()){p.warp=0;toast('warp: '+e.message);await accept(null,null)}
  }finally{
   if(owns()&&p._warpRequest===request){delete p._warpRequest;p._loading=false}
  }
 }
 // a warped track's pitch areas: one render a distinct shift (the server keeps them), in p.wbufs[semis]; until one has
 // come, its hits play the track's own render faster or slower (osPlay)
 // a track that isn't warped: an area's shift is rendered too, of the piece you trimmed it to at its own length (the
 // warp render with nothing to stretch), in p.abufs[semis], so the area changes the pitch and not the timing; until it
 // has come, the area plays tape-style (faster or slower)
 async function shiftAreas(p,dry,key,bpm,owns){const rs=[...new Set((p.pr||[]).map(x=>x[2]))],trim=osTrim(p);
  if(!rs.length||!dry){p.abufs=null;return}
  const W=p.abufs||(p.abufs={}),beats=(trim[1]-trim[0])*dry.duration*bpm/60,want=r=>[p.sample,key,...trim.map(t=>t.toFixed(5)),bpm,r].join('|');
  Object.keys(W).forEach(r=>{if(!rs.includes(+r)||W[r].want!==want(+r))delete W[r]});
  // (superseded: no more renders of the old part; one already asked for is kept when it comes, as it is the render its
  // want names: dropped, its place would stay empty and the area play tape-style for good)
  for(const r of rs){if(!owns())return;if(W[r])continue;const w=W[r]={want:want(r),buf:null};
   try{const x=await api('api/stems/oswarp',{sample:p.sample,key:key||null,trim,beats,bpm,semis:r});const buf=await decode(url(x.url));if(W[r]===w)w.buf=buf}
   catch(e){if(W[r]===w)delete W[r]}}}
 async function warpAreas(p,key,bpm,owns){const rs=[...new Set((p.pr||[]).map(x=>x[2]))],W=p.wbufs||(p.wbufs={}),trim=osTrim(p);
  const want=r=>[p.sample,key,...trim.map(t=>t.toFixed(5)),p.warp,bpm,TR.semis(p.off||0,p)+r].join('|');
  Object.keys(W).forEach(r=>{if(!rs.includes(+r)||W[r].want!==want(+r))delete W[r]});
  for(const r of rs){if(!owns())return;if(W[r])continue;const w=W[r]={want:want(r),buf:null};
   try{const x=await api('api/stems/oswarp',{sample:p.sample,key:key||null,trim,beats:p.warp,bpm,semis:TR.semis(p.off||0,p)+r});const buf=await decode(url(x.url));if(W[r]===w)w.buf=buf}
   catch(e){if(W[r]===w)delete W[r]}}}
 async function syncPart(id,info,bpm,current){
  const p=MX.slots[id],kind=role(id),os=isOS(id);
  if(!has(p))return;
  if(p.pads)return syncRack(id,p,current);if(p.loops)return syncSkip(id,p,current,info);  // (a drum rack: its pads' samples, as they are)
  const owns=()=>current()&&MX.slots[id]===p&&role(id)===kind,conformKey=MX.key||info.key||'';
  let want,load;
  if(os){
   if(String(p.sample).startsWith('stem:')){  // a stem part turned into a one-shot: rendered at the tempo, as it was shifted then
    const [,track,stem,bar0,n,k,semis,cond,legacy,pieces,tune]=p.sample.split(':');
    want=p.sample+'|'+bpm;
    load=async()=>{const r=await api('api/stems/render',{track:+track,stem,bar0:+bar0,n:+n,k:+k,bpm,semis:+semis,legacy:legacy==='1',cond:+cond||undefined,cut:pieces||undefined,tune:tune||undefined});return {buf:await decode(url(r.url))}};  // (a spliced part's pieces, as text: they play as they did)
   }else{
   want=p.sample+'|'+conformKey;
   load=async()=>({buf:await decode(conformKey?window.CRATE.conformURL(p.sample,conformKey,''):url(p.sample))});
   }
  }else{
   const {track,bar0,n,cond}=p,k=p.k||1,legacy=!!p.legacyLoop;
   TR.load(track,kind).then(song=>{
    if(song&&MX.slots[id]===p&&p.track===track&&role(id)===kind)TR.paintWave(id);
   });
   p.semis=info.slots?.[id]?.semis||0;
   const semis=TR.semis(p.semis,p);
   want=renderKey(p,bpm,semis,info);
   load=async()=>{
    const r=await api('api/stems/render',{track,stem:kind,bar0,n,k,bpm,semis,legacy,cond,tune:TR.tuneReq(p,MX.key||info.key),cut:p.cut&&p.cut.length?p.cut:undefined,xf:p.xf||undefined,pr:p.pr&&p.pr.length?p.pr:undefined,groove:gProf(p,info)});
    const buf=await decode(url(r.url));
    return {buf,sub:r.sub||0,whole:r.whole};
   };
  }
  if(p._key===want&&p.buf){
   p._loading=false;p.err=null;
   if(os)await syncShot(id,p,p.buf,want,conformKey,bpm,owns);
   return;
  }
  p._loading=true;
  hint(id);
  const key=kind+'|'+want;
  const request=p._request?.key===key?p._request:{key,pending:load()};
  p._request=request;
  try{
   const {buf,sub,whole}=await request.pending;
   if(!owns())return;
   if(kind==='drums'){
    if(whole===false&&p.kit)return true;
    if(whole&&!p.kit){
     p.kit=true;
     const previous=MX.hist[id]?.[MX.hpos[id]];
     if(sameHistoryPart(previous,snap(id,p)))previous.kit=true;
    }
   }
   p.err=null;
   if(os)await syncShot(id,p,buf,want,conformKey,bpm,owns);
   else{
    const legacy=p.hup?await BLEND.harmMeasure(buf,'drive'):null;
    await acceptAudio(()=>({buf}),()=>BLEND.harmKind(p),owns,hc=>{
     p.buf=buf;p._key=want;p._hc=hc;p._legacyHc=legacy;
     p._playingLoop={track:p.track,bar0:p.bar0,n:p.n,k:p.k,cut:p.cut||null};
     p.sub=sub;initHarm(id);startSrc(id);
    });
   }
  }catch(e){
   if(owns())p.err=e.message;
  }finally{
   if(p._request===request&&owns()){delete p._request;p._loading=false}
  }
 }
 // kick/bass phase alignment (docs/guide.md, Mixing and effects): each bass stem part is measured against the first drums stem
 // part (the server's api/stems/align, from the two render requests), again whenever either render key changes; p.align =
 // {ms, pol, corr} is applied by startSrc (a circular start offset and a polarity gain) and rides in the mix's slots for the strip and export
 const alignReq=(id,p,bpm)=>({track:p.track,stem:role(id),bar0:p.bar0,n:p.n,k:p.k||1,bpm,semis:TR.semis(p.semis||0,p),legacy:!!p.legacyLoop,cond:p.cond,cut:p.cut&&p.cut.length?p.cut:undefined,xf:p.xf||undefined,pr:p.pr&&p.pr.length?p.pr:undefined,groove:gProf(p,MX.info)});
 let alignTok=0;
 async function alignAll(){
  const tok=++alignTok,bpm=MX.bpm,stemPart=id=>{const p=MX.slots[id];return p&&!isOS(id)&&!p.pads&&!p.loops&&p.track!=null};
  const dId=MX.order.find(id=>role(id)==='drums'&&stemPart(id)),dp=dId&&MX.slots[dId];
  for(const id of MX.order){
   const p=MX.slots[id];if(!p||role(id)!=='bass'||!stemPart(id))continue;
   if(!dp||p.alignOff){if(p.align||p._alignKey){p.align=null;p._alignKey=null;if(MX.on&&p._s)startSrc(id);save();draw()}continue}
   if(!p.buf||!p._key||!dp.buf||!dp._key)continue;
   const key=p._key+'~'+dp._key;if(p._alignKey===key)continue;
   try{
    const r=await api('api/stems/align',{kick:alignReq(dId,dp,bpm),bass:alignReq(id,p,bpm),bpm});
    if(tok!==alignTok||MX.slots[id]!==p||MX.slots[dId]!==dp)continue;
    const was=BLEND.alignSig(p);p.align={ms:+r.ms||0,pol:r.pol<0?-1:1,corr:r.corr};p._alignKey=key;
    if(MX.on&&p._s&&BLEND.alignSig(p)!==was)startSrc(id);
    save();draw();
   }catch(e){}
  }
 }
 function sync(retry){
  grooveFix();
  if(!retry)MX._syncTry=0;  // (each new sync gets its own retries; only the timer's own retry spends them)
  splitKits();
  const token=++syncId,want=state(),current=()=>token===syncId;
  const task=(async()=>{let failed=false;
   try{
    const info=await api('api/stems/info',{state:want});
    if(!current())return;
    MX.info=info;refits(want);
    const stale=await Promise.all(MX.order.map(id=>syncPart(id,info,want.bpm,current)));
    if(current())alignAll();
    if(current()&&stale.some(Boolean)){
     await refreshSongs();
     if(current()&&splitKits()){sync();return}
    }
   }catch(e){
    if(!current())return;
    MX.order.forEach(id=>{if(MX.slots[id])MX.slots[id]._loading=false});
    toast('mashup: '+e.message);failed=true;
   }
   if(current()){save();draw();prefetchSoon();
    // a sync that failed (the server busy, a dropped connection) or left a part without its audio is tried again, a
    // few times, further apart each time: else the part stayed silent until the next edit. Any newer sync takes over.
    const short=failed||MX.order.some(id=>{const p=MX.slots[id];return has(p)&&!p.pads&&(!p.buf||p.err)});
    if(!short)MX._syncTry=0;else if((MX._syncTry||0)<3){const k=MX._syncTry=(MX._syncTry||0)+1;setTimeout(()=>{if(current())sync(true)},800*2**k)}}
  })();
  syncing=task.then(()=>{if(!current())return syncing});
  return syncing;
 }
 // the one-shot and pad tracks' fit to each bar and their shift to the key, as things are now (one request for them all;
 // nothing is dealt or logged): kept beside the part (p._live), not saved, so it never makes an undo step
 let fitsId=0;
 function refits(want){if(!MX.order.some(id=>isOS(id)&&MX.slots[id]&&MX.slots[id].sample&&!String(MX.slots[id].sample).startsWith('stem:')))return;
  const tok=++fitsId;want=want||state();
  api('api/stems/fits',{state:want}).then(r=>{if(tok!==fitsId)return;let moved=false;
   Object.entries(r.fits||{}).forEach(([id,f])=>{const p=MX.slots[id],w=want.slots[id];if(!p||!w||p.sample!==w.sample)return;const live={sample:p.sample,n:f.n,fit:f.fit,semis:f.semis,pr:f.pr};
    if(JSON.stringify(live)!==JSON.stringify(p._live)){p._live=live;moved=true}});
   if(moved)draw()}).catch(()=>{})}  // (redrawn only when something shown changed: a redraw under a drag or a click loses it)
 async function setLoop(id,bar0,n){
  const p=MX.slots[id];
  delete p._repeatPiece;delete p._sectionPick;delete p._sectionJump;
  if(!(MX.hist[id]||[]).length)hpush(id);
  Object.assign(p,{bar0,n,cut:null,xf:0,alt:null,legacyLoop:false,_loading:true});prFit(id);
  hpush(id);
  save();
  markSave();
  await sync();
 }
 const hint=stem=>{const el=document.querySelector(`[data-mxrow="${stem}"] .mxsrc .sub`);if(el)el.textContent='rendering…'};
 // what you do with a part teaches the recommender: thrown out within 6 s = a weak no, kept 30 s+ = a weak yes
 function leaving(stem){const p=MX.slots[stem];if(!p||!p.since||!MX.on)return;const secs=(performance.now()-p.since)/1000;
  if(isOS(stem)){if(p.sample&&!String(p.sample).startsWith('stem:')&&secs>30&&typeof sendEvent==='function')sendEvent(p.sample,'listen',1,p.sid);return}
  if(secs<6)ev('reroll',stem);else if(secs>30)ev('kept',stem)}
 function ev(kind,stem){if(kind==='snap'&&stem)out('snapped',stem);api('api/stems/event',{kind,stem:stem||null,state:state()}).then(r=>{MX.rated=r.rated;const el=$('mxrated');if(el)el.textContent=ratedTxt()}).catch(()=>{})}
 // what became of each dealt part (stems.outcomes; the verbs are in reco/log.py), tied to the deal's record (p.imp, the
 // impression the server wrote when it dealt the part) and with the seconds it was heard in that slot: playing, not
 // muted, not soloed away, on the audio clock (a sleeping machine hears nothing). Sent in batches; dropped if it fails.
 MX.dw={};let oqT=0;const OQ=[],HEARD=[30,60,120,300,600];
 const dwKey=(id,p)=>id+'|'+(p.imp||[p.track,p.sample].join(':'));
 function heard(){const t=AC.currentTime,dt=MX._dwT==null?0:t-MX._dwT;MX._dwT=t;if(!(dt>0)||!MX.on||!MX.dw)return;const solo=MX.order.some(s=>MX.slots[s]&&MX.slots[s].solo);
  MX.order.forEach(id=>{const p=MX.slots[id];if(!has(p)||!p.buf||p.mute||(solo&&!p.solo))return;const k=dwKey(id,p),d=MX.dw[k]||(MX.dw[k]={s:0,k:0});d.s+=dt})}
 const oRec=(a,id,p,x)=>{const d=MX.dw[dwKey(id,p)],R=p.stem||role(id);return Object.assign({imp:p.imp||null,slot:id,role:R,part:p.sample?{sample:p.sample}:{track:p.track,stem:R,bar0:p.bar0,n:p.n,k:p.k||1},action:a,secs:Math.round((d?d.s:0)*10)/10},x||{})};
 function out(a,id,x,p){p=p||MX.slots[id];if(!has(p)||p.pads||p.loops)return;heard();OQ.push(oRec(a,id,p,x));clearTimeout(oqT);oqT=setTimeout(oFlush,400)}
 function oFlush(beacon){clearTimeout(oqT);if(!OQ.length)return;const o=OQ.splice(0);
  if(beacon===true&&navigator.sendBeacon){try{navigator.sendBeacon('api/stems/outcome',new Blob([JSON.stringify({out:o})],{type:'application/json'}))}catch(e){}return}api('api/stems/outcome',{out:o}).catch(()=>{})}
 setInterval(()=>{heard();MX.order.forEach(id=>{const p=MX.slots[id],d=has(p)&&MX.dw[dwKey(id,p)];if(d)while(d.k<HEARD.length&&d.s>=HEARD[d.k])out('heard',id,{value:HEARD[d.k++]})})},1000);
 document.addEventListener('visibilitychange',()=>{if(document.visibilityState==='hidden')oFlush(true)});  // (what is queued goes out even if the page is closing)
 const ratedTxt=()=>MX.rated>=12?`recommendations learned from ${MX.rated} ratings`:`learning: ${MX.rated}/12 ratings before it adapts (👍 👎, what you keep and what you throw out)`;
 // each slot remembers the parts it has held: ↶ goes back to one you liked after trying something else, ↷ forward again
 const snap=(id,p)=>({...BLEND.fxFields(p),stem:role(id),track:p.track,bar0:p.bar0,n:p.n,k:p.k||1,cut:p.cut&&p.cut.length?p.cut.map(c=>c.slice()):undefined,xf:p.cut&&p.cut.length&&p.xf||undefined,off:p.off||0,ct:p.ct||0,legacyLoop:!!p.legacyLoop,kit:p.kit||undefined,hk:p.hk==='oct'?'oct':undefined,cond:p.cond||undefined,tune:p.tune?{...p.tune}:undefined,artist:p.artist,title:p.title,bars:p.bars,why:p.why,alt:p.alt||null,pads:rackPads(p),loops:skipLoops(p),from:p.loops?skFrom(p.from):undefined,seq:p.loops?(p.seq||[]).slice():undefined,res:p.loops?p.res||16:undefined,run:p.loops?skRun(p.run):undefined,density:p.loops?skDens(p.density):undefined,...(p.loops?skMelody(p):{}),swing:p.pads&&p.swing||undefined,human:p.pads&&p.human||undefined,seed:p.pads&&p.seed||undefined,tall:p.pads&&p.tall||undefined,wide:p.pads&&p.wide||undefined,sample:p.sample,sid:p.sid,sub:p.sub,cat:p.cat,dur:p.dur,key:p.key,steps:(p.steps||[]).slice(),every:p.every,trim:p.trim?p.trim.slice():null,warp:p.warp||0,fin:p.fin||0,fout:p.fout||0,back:p.back||undefined,hold:p.hold||undefined,gate:p.gate&&Object.keys(p.gate).length?{...p.gate}:undefined,pr:p.pr&&p.pr.length?p.pr.map(x=>x.slice()):undefined,fadein:p.fadein||undefined,fadeout:p.fadeout||undefined,fit:p.fit,imp:p.imp,speed:p.speed||undefined});  // (a stem part's Shape too: its fades and direction)
 MX.hist={};MX.hpos={};
 const sameHistoryPart=(a,b)=>a&&a.stem===b.stem&&a.track===b.track&&a.sample===b.sample&&
  a.bar0===b.bar0&&a.n===b.n&&a.k===b.k&&a.legacyLoop===b.legacyLoop&&(!a.pads||JSON.stringify(a.pads)===JSON.stringify(b.pads))&&(!a.loops||JSON.stringify([a.from,a.loops,a.seq,a.res,a.n,a.pitch,a.pseed,a.formant])===JSON.stringify([b.from,b.loops,b.seq,b.res,b.n,b.pitch,b.pseed,b.formant]));
 // (a stem part's Shape edit, its direction or a fade, is a step too)
 function hpush(id){const p=MX.slots[id];if(!has(p))return;const H=MX.hist[id]||(MX.hist[id]=[]),at=MX.hpos[id]??-1,sn=snap(id,p);
  if(sameHistoryPart(H[at],sn)&&(H[at].cond||0)===(sn.cond||0)&&TR.tuneSig(H[at])===TR.tuneSig(sn)&&H[at].hk===sn.hk&&!!H[at].back===!!sn.back&&(H[at].fadein||0)===(sn.fadein||0)&&(H[at].fadeout||0)===(sn.fadeout||0))return;H.length=at+1;H.push(sn);if(H.length>40)H.shift();MX.hpos[id]=H.length-1}
 async function hgo(id,d){const H=MX.hist[id]||[],at=(MX.hpos[id]??-1)+d;if(at<0||at>=H.length)return;out('replaced',id,{by:'history'});const p=MX.slots[id]||(MX.slots[id]={db:-2});
  MX.hpos[id]=at;delete p._hkRequest;delete p.hk;delete p.eq8;delete p.fxOrder;delete p.rvb;delete p.tenv;delete p.wob;delete p._viewKey;Object.assign(p,H[at],{since:performance.now(),harm:null,hup:undefined,buf:null,_hc:null,_key:null,_next:null,wbuf:null,_wkey:null,_warpRequest:null});if(MX.roles[id]!==H[at].stem&&H[at].stem)MX.roles[id]=H[at].stem;out('restored',id,{by:'history'});await sync()}
 // 🎲 without the wait: once the mixer settles, each unlocked stem slot's next part is picked, rendered and decoded in
 // the background. A click then swaps it in at once, if nothing it was chosen against has changed since (the other
 // slots' parts, the tempo, the key); otherwise the click asks the server as before.
 MX.pre={};
 const ctxSig=id=>JSON.stringify([role(id),MX.bpm,MX.key,(MX.slots[id]||{}).n,TR.back(MX.slots[id]),MX.order.filter(x=>x!==id&&MX.slots[x]&&MX.slots[x].track!=null).map(x=>{const p=MX.slots[x];return [x,p.track,p.bar0,p.n,p.k||1,p.off||0,p.ct||0,cutKey(p),!!p.mute,TR.prKey(p.pr),TR.back(p)]}),MX.order.filter(x=>MX.slots[x]&&MX.slots[x].solo),!!MX.favOnly]);  // (only what you hear is fitted to; favorites only: dealt from those)
 async function prefetch(id){const p=MX.slots[id];if(isOS(id)||!p||p.track==null||p.lock)return;
  const stem=role(id),bpm=MX.bpm,sig=ctxSig(id),cur=MX.pre[id];if(cur&&cur.sig===sig)return;
  const tok=MX.pre[id]={sig,ready:false};
  try{const r=await preApi('api/stems/pick',{stem,slot:id,state:state(),avoid:(MX.recent[id]||[]).filter(Number.isInteger).slice(-60),n:p.n,deal:'pre',fav:!!MX.favOnly});if(!r.part||MX.pre[id]!==tok)return;
   const q=r.part;if(CLEANED.has(stem)&&p.cond)q.cond=p.cond;if(stem==='vocals'&&p.tune)q.tune={...p.tune};
   const rr=await preApi('api/stems/render',{track:q.track,stem,bar0:q.bar0,n:q.n,k:q.k||1,bpm,semis:TR.semis(q.semis||0,q),cond:q.cond,tune:TR.tuneReq(q,MX.key||MX.info?.key),groove:gProf(q)});
   if(rr.whole)q.kit=true;
   const buf=await decode(url(rr.url)),hc=await BLEND.harmMeasure(buf,'oct');
   if(MX.pre[id]===tok)Object.assign(tok,{part:q,buf,hc,sub:rr.sub||0,ready:true})}catch(e){if(MX.pre[id]===tok)delete MX.pre[id]}}
 // the next part for each track's die, fetched ahead, one track at a time and only while nothing you asked for is
 // running or has just finished (a pick takes the server a second or more, and your click would wait behind it)
 let preT=0,preGen=0;const PRE_IDLE=1200,preIdle=()=>!apiBusy&&performance.now()-apiLast>=PRE_IDLE;
 const prefetchSoon=()=>{clearTimeout(preT);const g=++preGen;preT=setTimeout(async()=>{if(st.tab!=='M')return;
  for(const id of MX.order){while(!preIdle()){await new Promise(r=>setTimeout(r,250));if(g!==preGen||st.tab!=='M')return}if(g!==preGen)return;await prefetch(id)}},350)};
 // via: how it was asked for (dice, all, down, new, find, best, role, add): the deal's record says so; with: {list, rank} of a best-fits pick
 async function roll(stem,quiet,track,via,with_){if(role(stem)==='rack')return rackRoll(stem,quiet,via);if(role(stem)==='skip')return skipRoll(stem,quiet,via);via=via||(track==null?'dice':'find');const old=MX.slots[stem];if(old&&old.lock&&track==null)return;leaving(stem);
  const rec=MX.recent[stem]||(MX.recent[stem]=[]);
  const pre=track==null&&!isOS(stem)?MX.pre[stem]:null,hit=pre&&pre.ready&&TR.speedOf(old)===1&&pre.sig===ctxSig(stem)&&(!CLEANED.has(role(stem))||(pre.part.cond||0)===((old||{}).cond||0))&&TR.tuneSig(pre.part)===(role(stem)==='vocals'?TR.tuneSig(old):'')?pre:null;delete MX.pre[stem];  // (fetched ahead before Clean or Tune was switched: not that audio)
  let r;try{r=hit?{part:hit.part}:isOS(stem)?await api('api/stems/oneshot',Object.assign({state:state(),kind:isPad(stem)?'pad':isVox(stem)?'vox':undefined,n:old&&old.sample?old.n:isPad(stem)?4:1,avoid:osRecent(stem),slot:stem,deal:via,fav:track==null&&!!MX.favOnly},with_||{},track==null?{}:{path:track})):await api('api/stems/pick',Object.assign({stem:role(stem),slot:stem,state:state(),avoid:rec.filter(Number.isInteger).slice(-60),n:old?old.n:null,track:track==null?null:track,deal:via,fav:track==null&&!!MX.favOnly},with_||{}))}catch(e){toast('mashup: '+e.message);return}
  if(!r.part){if(!quiet)toast(r.favs!=null?favMiss(stem,r.favs):isOS(stem)?'no one-shot found: the library has no short samples that fit':`no ${role(stem)} part fits this tempo${PITCHED.has(role(stem))?' and key':''}: try another tempo, or prepare more songs`);return r.favs!=null?'fav':false}
  if(CLEANED.has(role(stem))&&old&&old.cond&&r.part.track!=null)r.part.cond=old.cond;  // Clean is the track's: the new part is cleaned too
  if(role(stem)==='vocals'&&old&&old.tune&&r.part.track!=null)r.part.tune={...old.tune};  // Tune too: the new part is tuned the same way
  if(has(old))out('replaced',stem,{by:via});const pre_=r.part.pre;delete r.part.pre;
  if(has(old)&&!(MX.hist[stem]||[]).length)hpush(stem);  // what was there before the first roll can be gone back to as well
  stopSrc(stem);const keep=old?{db:old.db,mute:old.mute,solo:old.solo,...BLEND.fxFields(old),eq:old.eq,dly:old.dly,dt:old.dt,fb:old.fb,eqOn:old.eqOn,dlyOn:old.dlyOn,rev:old.rev,revOn:old.revOn,fadein:old.fadein,fadeout:old.fadeout,back:isOS(stem)?undefined:old.back,half:old.half,alignOff:old.alignOff,_c:old._c,_v:old._v,_viewMode:old._viewMode,_preset:old._preset}  /* (harmonics follow the part: a new one decides again) */:{db:role(stem)==='vocals'?0:-2};
  if(isOS(stem)&&old&&old.sample){r.part.n=old.n;r.part.every=old.every;if((old.steps||[]).length)r.part.steps=old.steps.slice()}  // a new sound (the die, a best fit, one you chose): where you placed its hits stays
  MX.slots[stem]=Object.assign(keep,r.part,{hk:'oct',ct:r.part.ct||0,since:performance.now(),buf:null,_key:null,_next:null});spDeal(stem,old);if(MX.pr&&MX.pr.id===stem)MX.pr=null;rec.push(isOS(stem)?r.part.sample:r.part.track);if(rec.length>80)rec.splice(0,rec.length-80);try{localStorage.setItem('dcStemsRecent',JSON.stringify(MX.recent))}catch(e){}hpush(stem);
  if(pre_){const np=MX.slots[stem];api('api/stems/dealt',{pre:pre_,via}).then(x=>{if(x&&x.imp&&!np.imp)np.imp=x.imp}).catch(()=>{})}  // a prefetched deal is recorded once it plays (its id is kept with the next save)
  if(hit){const p=MX.slots[stem];p.buf=hit.buf;p.sub=hit.sub;p._hc=hit.hc;initHarm(stem);p._key=renderKey(p,MX.bpm,TR.semis(p.semis||0,p));p._playingLoop={track:p.track,bar0:p.bar0,n:p.n,k:p.k};startSrc(stem);draw()}  // it's playing already; sync only confirms
  await sync()}
 // the samples dealt lately on every one-shot, vocal-shot and pad track (this one's last: the newest), so the dice
 // leaves their songs out wherever they were dealt (stems._song_draw)
 const osRecent=id=>{const mine=(MX.recent[id]||[]).slice(-60);return Object.entries(MX.recent).filter(([k,v])=>k!==id&&Array.isArray(v)).flatMap(([,v])=>v.filter(x=>typeof x==='string').slice(-40)).slice(-140).concat(mine)};
 async function rollAll(via){const pr={drums:0,skip:0.5,tops:1,rack:1.5,other:2,bass:3,vocals:4,oneshot:5,vox:5,pad:6},miss=[];  // 'other' before bass and vocals: it sets the key they fit to
  for(const s of MX.order.slice().sort((a,b)=>(pr[role(a)]??7)-(pr[role(b)]??7)))  // (a drum rack too: new sounds, your pattern stays with each kind; "Keep on all" keeps it)
  if(!(MX.slots[s]&&MX.slots[s].lock)&&await roll(s,true,undefined,via||'all')==='fav')miss.push(s);
  if(miss.length)toast(`favorites only: no favorite fits ${miss.map(s=>TR.label(s)).join(', ')} (${miss.length>1?'they keep their parts':'it keeps its part'}); turn ♥ off to deal from the whole library`);
  if(!MX.on&&MX.order.some(s=>has(MX.slots[s])))play(true)}
 // what the toast says when favorites only finds nothing for a track (favs: how many favorites there are of its kind)
 const favMiss=(id,favs)=>!favs?`favorites only: you have no favorite ${isOS(id)?'samples':'songs'} yet (♥ samples in the library, or ♥ a track here to keep it in Layers); turn ♥ off to deal from the whole library`
  :isOS(id)?`favorites only: none of your favorite samples fits this ${isPad(id)?'pad':isVox(id)?'vocal one-shot':'one-shot'} track (it wants a short ${isVox(id)?'vocal ':isPad(id)?'pad or string ':''}sample)`
  :`favorites only: nothing from your favorite songs fits ${label(id)} at this tempo${PITCHED.has(role(id))?' and key':''}`;
 const why=p=>{const w=p.why;if(!w)return'';return `\n\nwhy this part: active ${Math.round(w.active*100)}% · stretched ${Math.round((Math.exp(-w.stretch)-1)*100)}% · shifted ${-w.shift} st · fits the harmony ${Math.round(w.fit*100)}% · harmony still ${Math.round((w.still??0.5)*100)}%${w.sound?` · like your liked sounds ${w.sound>0?'+':''}${w.sound.toFixed(2)}`:''}`};
 // every prepared song, with a button per stem to put it in a slot
 function songsHTML(){const L=(MX.songs||[]).slice().sort((a,b)=>(a.artist+a.title).localeCompare(b.artist+b.title));
  return `<div class="mxsl2">${L.map(x=>`<div class="mxsong"><span class="mxsn" title="${esc(x.artist)} — ${esc(x.title)}"><b>${esc(x.artist)}</b> — ${esc(x.title)}</span><span class="sub">${Math.round(x.bpm)} bpm · ${x.key} · ${x.bars} bars</span><span>${STEMS.map(k=>x.stems.includes(k)?`<button class="tbtn" data-mxput="${k}:${x.track}" title="put its ${k} in a ${k} slot (its best-fitting bars)">${ICON[k]}</button>`:`<button class="tbtn" disabled title="no ${k} to speak of in this song">${ICON[k]}</button>`).join('')}</span></div>`).join('')||'<span class="sub">none yet: run “digitalcrate stems”</span>'}</div>`}
 // pitch areas: an area of a one-shot or pad track's cycle (Shift-drag across its steps, or drag along its bar numbers),
 // or of a bass, vocals or other track's loop (Shift-drag along its waveform inside the loop), moved to another chord of
 // the key. Bands show them on the track (ASCII names: the row's text has no signs); the menu lists what the area can go
 // to, best fit first, below the track (where the flat sign can show). A stem track's areas are rendered by the server.
 const prOK=(id,p)=>!!p&&(isOS(id)?!!p.sample&&p.cat!=='Percussion'&&!(String(p.sample).startsWith('stem:')&&['drums','tops'].includes(String(p.sample).split(':')[2])):p.track!=null&&PITCHED.has(role(id)));
 const prLen=(id,p)=>TR.prLen(p,isOS(id));
 const prName=x=>x.chord?`${x.chord}${x.deg?' '+x.deg:''}`:tuneTxt(x.semis);
 const signs=t=>String(t||'').replace(/^([A-G])b/,'$1♭').replace(/^([A-G])#/,'$1♯').replace(/^b(?=[1-7IViv])/,'♭').replace(/^#(?=[1-7IViv])/,'♯');
 // where an area runs: its first and last beat ("bar 1.3 to 1.4"); on quarter steps, the points it begins and ends at,
 // as bar.beat.sixteenth and how far into that sixteenth ("bar 1.3.1½ to 1.3.2¼")
 const prPt=s=>`${Math.floor(s/16)+1}.${Math.floor(s%16/4)+1}.${Math.floor(s%4)+1}${['','¼','½','¾'][Math.round(s%1*4)]||''}`;
 const barTxt=(a,b)=>{if(a%1||b%1)return `bar ${prPt(a)} to ${prPt(b)}`;const at=s=>`${Math.floor(s/16)+1}.${Math.floor(s%16/4)+1}`;return `bar ${at(a)} to ${at(b-1)}`};
 function prBands(id,p,live){if(!prOK(id,p)||!(p.pr||[]).length)return'';const L=16*(p.n||1),named=(live&&live.pr)||[];
  return p.pr.map(([a,b,s],k)=>{const x=named.find(y=>y.a===a&&y.b===b&&y.semis===s)||{semis:s};
   return `<span class="mxprb" data-mxprband="${id}:${k}" style="left:${(a/L*100).toFixed(3)}%;width:${((b-a)/L*100).toFixed(3)}%" title="${barTxt(a,b)}: ${tuneTxt(s)}${x.chord?' · plays '+x.chord:''} · click to change it">${esc(prName(x))}${x.chord?` ${TR.prS(s)}`:''}</span>`}).join('')}
 function prHTML(id){const M=MX.pr;if(!M||M.id!==id)return'';if(M.melody)return mdHTML(id);if(M.unsupported)return `<div class="mxfind mxprm"><b>Pitch</b><span class="trpitchpurpose">Range pitch editing and chord suggestions aren't available for this ${TR.name(role(id)).toLowerCase()} track.</span><span>Use the semitone and cents controls in the track header to tune the whole track. Range editing is available on Bass, Other, Vocals and supported sample tracks.</span></div>`;const D=M.data,st_=v=>`${v>0?'+':''}${v} st`,pc=v=>v==null?'':` · ${Math.round(v*100)}%`,os=isOS(id);
  const b0=Math.floor(M.a/16)+1,b1=Math.max(b0,Math.ceil(M.b/16)),head=`${M.a===0&&M.b===prLen(id,MX.slots[id])?'Whole loop':'Selected range'} · ${b1>b0?`bars ${b0}–${b1}`:`bar ${b0}`}  <span class="sub">(${barTxt(M.a,M.b)})</span>`;
  const over=(MX.slots[id]?.pr||[]).some(([a,b])=>a<M.b&&b>M.a);
  return `<div class="mxfind mxprm" aria-label="Pitch"><b>${head}${D&&D.chord?` · plays ${D.chords?D.chords.map(c=>esc(signs(c))).join(' then '):esc(signs(D.chord))}`:''}</b>
   <span class="trpitchpurpose">Shift notes higher or lower; tempo stays the same.</span>
   <span class="sub">${M.loading?'looking…':M.err?esc(M.err):''}</span>
   <span class="mxlab">Semitones</span><input type="number" class="mxwarpn" data-mxprn="${id}" min="-12" max="12" step="1" value="${M.free!=null?esc(M.free):D?Math.round(D.now):0}" title="any shift, in semitones (-12 to 12): Enter or apply sets it"><span class="mxlab">Cents</span><input type="number" class="mxwarpn" data-mxprc="${id}" min="-50" max="50" step="1" value="${M.freeCt!=null?esc(M.freeCt):D?tuneCt(D.now):0}" title="fine: cents between semitones (-50 to 50), on top of the semitones: Enter or apply sets it"><button class="tbtn" data-mxprfree="1">apply</button>${D&&D.now%1?` <span class="sub">now ${esc(tuneTxt(D.now))}</span>`:''}
   <button type="button" class="tbtn" data-mxprsuggest="1" aria-expanded="${!!M.suggest}">Suggested shifts</button>
   <div class="trsuggestions" ${M.suggest?'':'hidden'}><span class="sub" style="flex-basis:100%">Suggestions for fitting this range to the mix.</span>   ${M.suggest&&D?prShown(M,D).map(o=>`<button class="tbtn${o.semis===D.now?' on':''}" data-mxprpick="${o.semis}" title="${st_(o.semis)} from where it plays without the area${o.fit!=null?` · fits the other tracks ${Math.round(o.fit*100)}% over bar${D.bars.length===1?'':'s'} ${D.bars.join(', ')}`:''}">${o.chord?esc(signs(o.chord))+(o.deg?' · '+esc(signs(o.deg)):''):st_(o.semis)}${o.semis?'':' (as it is)'} <span class="sub">${o.chord?st_(o.semis):''}${pc(o.fit)}</span></button>`).join('')+(D.options.length>PR_TOP?`<button class="tbtn" data-mxprmore="1" aria-expanded="${!!M.more}" title="${M.more?'only the best fits':'every shift, -12 to +12 semitones, best fit first'}">${M.more?'fewer':`all ${D.options.length}`}</button>`:''):''}
</div>
   ${over?'<button class="tbtn" data-mxprclr="1" title="this area back to the track\'s own pitch">clear</button>':''}
   ${os?`<span class="mxprfine" title="move the area's start or end by a quarter of a step (a 64th note); an area already set moves with it"><span class="mxlab">start</span><button class="tbtn" data-mxprnudge="a:-1" aria-label="start earlier">◂</button><output>${prPt(M.a)}</output><button class="tbtn" data-mxprnudge="a:1" aria-label="start later">▸</button><span class="mxlab">end</span><button class="tbtn" data-mxprnudge="b:-1" aria-label="end earlier">◂</button><output>${prPt(M.b)}</output><button class="tbtn" data-mxprnudge="b:1" aria-label="end later">▸</button></span>`:''}
   <span class="sub mxprhint" hidden>${os?'For a part of the track only: drag across the waveform or the bar numbers under the steps (or Shift-drag across the steps). Hold ⌥ while dragging for quarter steps; start and end above move by a quarter step.':'For a part of the loop only: Shift-drag along the waveform inside the loop (Shift-click: one beat). Click a band to change it.'}</span></div>`}
 // the choices shown: the best PR_TOP, and where it plays now and as it is wherever they rank; every shift with "all"
 const PR_TOP=8;
 const prShown=(M,D)=>M.more?D.options:D.options.filter((o,k)=>k<PR_TOP||o.semis===0||o.semis===Math.round(D.now));
 async function prOpen(id,a,b,explicit=false){TR.pitchRanges.set(id,[a,b]);if(!explicit){TR.select(id);if(TR.mode!=='pitch'||!TR.editorOpen)return;}const p=MX.slots[id];if(mdOK(id,p)){MX.pr={id,melody:true};draw();return;}if(!prOK(id,p)){MX.pr={id,unsupported:true};draw();return;}TR.selected=id;TR.mode='pitch';TR.editorOpen=true;TR.views.set(id,{mode:'pitch',open:true});MX.trimOpen=null;MX.best=null;MX.find=null;if(MX.trimOpen===id)MX.trimOpen=null;const M=MX.pr={id,a,b,loading:true};draw();
  try{M.data=await api('api/stems/shifts',{state:state(),slot:id,a,b})}catch(e){M.err='no options: '+e.message}
  if(MX.pr===M){M.loading=false;draw()}}
 // a loop moved, resized or spliced: its areas stay on the same steps, cut to its new length (their menu closes)
 function prFit(id){const p=MX.slots[id];if(MX.pr&&MX.pr.id===id)MX.pr=null;if(!p||!p.pr)return;p.pr=TR.prClean(p.pr,prLen(id,p));if(!p.pr.length)delete p.pr}
 function prApply(semis){const M=MX.pr,p=M&&MX.slots[M.id];if(!p)return;const id=M.id;  // (to a cent: a chord's whole semitones set its cents back to 0)
  p.pr=TR.prSet(p.pr,M.a,M.b,Math.max(-12,Math.min(12,Math.round(semis*100)/100||0)),prLen(id,p));if(!p.pr.length)delete p.pr;
  const entry=MX.hist[id]?.[MX.hpos[id]];if(sameHistoryPart(entry,snap(id,p)))entry.pr=snap(id,p).pr;  // (↶ ↷ keep it with the part)
  M.free=M.freeCt=null;const now=TR.prAt(p.pr,M.a);toast(`${barTxt(M.a,M.b)}: ${now?tuneTxt(now):'at the track\'s own pitch'}${now?' · rendering…':''}`);
  if(M.data)M.data.now=TR.prAt(p.pr,M.a);save();markSave();draw();sync()}  // (a stem track: rendered again; sync asks for the fits)
 // a free shift field being typed in stays the same element through a redraw (a render landing redraws the menu): its
 // focus, caret and text go on. A redraw that shows another number there (a shift just set) brings the new field.
 function prKeep(L){const a=document.activeElement;if(!a||!L.contains(a)||!a.matches('[data-mxprn],[data-mxprc]'))return ()=>{};
  return ()=>{const k=a.dataset.mxprn!=null?'mxprn':'mxprc',b=L.querySelector(`[data-${k}="${CSS.escape(a.dataset[k])}"]`);if(!b)return;
   if(b.value===a.value)b.replaceWith(a);(a.isConnected?a:b).focus({preventScroll:true})}}
 // the free shift: its semitones and the cents on top
 function prFree(){const v=k=>+(document.querySelector(`[data-${k}]`)?.value)||0;prApply(v('mxprn')+v('mxprc')/100)}
 // the menu's area moved at one end by a quarter of a step (one-shot and pad tracks). An area set exactly there moves
 // with it (its shift kept); otherwise only the selection moves, for the next pick.
 function prNudge(which,d){const M=MX.pr,p=M&&MX.slots[M.id];if(!p||!isOS(M.id))return;const id=M.id,L=prLen(id,p);let a=M.a,b=M.b;
  if(which==='a')a=Math.max(0,Math.min(b-0.25,a+d*0.25));else b=Math.min(L,Math.max(a+0.25,b+d*0.25));
  if(a===M.a&&b===M.b)return;
  const cur=(p.pr||[]).find(x=>x[0]===M.a&&x[1]===M.b);
  if(cur){p.pr=TR.prSet(TR.prSet(p.pr,M.a,M.b,0,L),a,b,cur[2],L);if(!p.pr.length)delete p.pr;
   const entry=MX.hist[id]?.[MX.hpos[id]];if(sameHistoryPart(entry,snap(id,p)))entry.pr=snap(id,p).pr;
   p._next=null;save();markSave();refits()}
  M.a=a;M.b=b;draw()}
 // the best fits for a track, in order (the dice draws; this lists): click one to put it in
 function bestHTML(id){const B=MX.best;if(!B||B.id!==id)return'';const pc=v=>v==null?'':` <span class="sub">${Math.round(v*100)}%</span>`;
  return `<div class="mxfind mxbest"><button class="tbtn mxfindx" data-mxbestx="1" title="close (Esc)">✕</button><b>${B.loading?'looking…':B.parts.length?(B.song?`${B.parts.length} more from this song, best fit first`:`The ${B.parts.length} that fit best`):B.song?'nothing else was cut from this song':'nothing fits here'}</b>
   ${B.parts.length&&B.parts[0].fitp==null?'<span class="sub">(drums have no harmony: these are the best overall)</span>':'<span class="sub">by how well their notes sit on what the other tracks play</span>'}
   <select data-mxbestn="${id}" title="how many to list">${[8,12,20,40].map(v=>`<option value="${v}" ${v===(MX.bestN||12)?'selected':''}>top ${v}</option>`).join('')}</select>
   ${B.parts.map((p,k)=>`<button class="tbtn" data-mxbestpick="${id}:${k}" title="${p.sample?esc(p.sub||'')+' · '+p.dur+' s':'bars '+(p.bar0+1)+'–'+(p.bar0+TR.srcBars(p.n,p.k||1))}${p.semis?' · '+(p.semis>0?'+':'')+p.semis+' st':''}">${k+1}. ${B.song?esc(p.sub||p.cat||'')+' · '+p.dur+' s'+(p.key?' · '+esc(p.key):''):esc(p.artist)+' — '+esc(p.title)}${pc(p.fitp)}</button>`).join('')}</div>`}
 async function bestLoad(id,song){MX.best={id,parts:[],loading:true,song:song||null};draw();  // song: a sample's path: the rest of its song
  try{const r=await api('api/stems/best',{role:role(id),slot:id,state:state(),top:MX.bestN||12,deal:'list',song:song||undefined});if(MX.best&&MX.best.id===id)MX.best={id,parts:r.parts||[],imp:r.imp,song:song||null}}catch(e){MX.best=null;toast('mashup: '+e.message)}draw()}
 function findHTML(stem){const F=MX.find;if(!F||F.stem!==stem)return'';
  if(isOS(stem)){const q=(F.q||'').toLowerCase().trim(),lim=2*barLenM()+0.05,out=[];
   const padT=isPad(stem),PADC=['Pads & Atmospheres','Strings & Orchestral','Vocal Atmospheres'];
   for(let i=0;i<S.length&&out.length<16;i++){const x=S[i];if(x[F_.parent]||GONE.has(i)||TASTE.disliked.has(x[F_.path]))continue;
    if(padT){if(!PADC.includes(x[F_.cat])||x[F_.dur]<1.5)continue}else{if(x[F_.dur]>lim)continue;if(isVox(stem)?!(x[F_.cat]==='Vocals'||x[F_.cat]==='Vocal Atmospheres'):x[F_.kind]!=='oneshot'&&!(x[F_.cat]==='Vocals'||x[F_.cat]==='Vocal Atmospheres'))continue}
    if(q&&!(`${x[F_.artist]} ${x[F_.title]} ${x[F_.sub]} ${x[F_.cat]} ${x[F_.id]} ${(x[F_.tags]||[]).join(' ')} ${(typeof WORDS!=='undefined'&&WORDS[i])||''}`.toLowerCase().includes(q)))continue;out.push(i)}
   return `<div class="mxfind"><button class="tbtn mxfindx" data-mxfindx="1" title="close the search (Esc)">✕</button><input id="mxq" placeholder="${padT?"search your library's pads, strings and vocal beds (artist, title, mood…)":"search your library's one-shots, drum hits and short vocals (artist, title, words, mood…)"}" value="${esc(F.q||'')}" style="width:340px">${out.map(i=>`<button class="tbtn" data-mxospick="${stem}:${i}" title="${esc(S[i][F_.sub])} · ${S[i][F_.dur]} s${S[i][F_.cam]?' · '+S[i][F_.cam]:''}">${esc(S[i][F_.artist])} — ${esc(S[i][F_.title])} <span class="sub">${esc(S[i][F_.sub])} · ${S[i][F_.dur]}s</span></button>`).join('')||'<span class="sub">nothing short enough matches</span>'}</div>`}const q=(F.q||'').toLowerCase(),rows=(MX.songs||[]).filter(x=>x.stems.includes(role(stem))&&(!q||(x.artist+' '+x.title).toLowerCase().includes(q))).slice(0,14);
  return `<div class="mxfind"><button class="tbtn mxfindx" data-mxfindx="1" title="close the search (Esc)">✕</button><input id="mxq" placeholder="search the ${MX.songs?MX.songs.length:''} prepared songs…" value="${esc(F.q||'')}">${rows.map(x=>`<button class="tbtn" data-mxsong="${stem}:${x.track}" title="${x.bpm} bpm · ${x.key}">${esc(x.artist)} — ${esc(x.title)} <span class="sub">${Math.round(x.bpm)} · ${x.key}</span></button>`).join('')||'<span class="sub">no prepared song matches</span>'}</div>`}
  // the whole sample, small, with the piece that plays lit: drag across it to choose the piece, drag an edge to move it
 function osTrimDraw(stem,p){if(!p.buf)return;const [a,b]=osTrim(p),D=p.buf.duration,d=p.buf.getChannelData(0);
  document.querySelectorAll(`canvas[data-mxtrim="${stem}"]`).forEach(c=>{const dpr=devicePixelRatio||1,W=Math.round(c.clientWidth*dpr),H=Math.round(c.clientHeight*dpr);if(!W||!H)return;c.width=W;c.height=H;
   const g=c.getContext('2d'),st3=d.length/W,big=c.classList.contains('big');let pk=0;const m=new Float32Array(W);
   for(let x=0;x<W;x++){let v=0;for(let k=Math.floor(x*st3),e=Math.min(d.length,Math.floor((x+1)*st3));k<e;k+=(st3>40?2:1))v=Math.max(v,Math.abs(d[k]));m[x]=v;pk=Math.max(pk,v)}
   g.fillStyle='rgba(110,180,255,.16)';g.fillRect(a*W,0,(b-a)*W,H);  // blue: the trim view is a tool, not the track's own waveform (which is in the track's colour)
   for(let x=0;x<W;x++){const h=Math.max(1,m[x]/(pk||1)*(H-(big?16:2))),inS=x>=a*W&&x<=b*W;g.fillStyle=inS?'#9ccfff':'#46536a';g.fillRect(x,(H-(big?12*dpr:0)-h)/2,1,h)}
   if(big){g.font=`${9.5*dpr}px ui-monospace,Menlo,monospace`;g.textBaseline='bottom';const stp=[0.01,0.02,0.05,0.1,0.2,0.5,1,2].find(q=>q/D*W>=60*dpr)||5;  // a time axis
    for(let t=0;t<=D+1e-9;t+=stp){const x=Math.round(t/D*W);g.fillStyle='rgba(255,255,255,.2)';g.fillRect(x,H-12*dpr,1,12*dpr);g.fillStyle='#8a93a0';g.fillText(t.toFixed(stp<0.1?2:1)+' s',x+3*dpr,H)}}
   if(big&&(p.fin||p.fout)){const fx=ms=>ms/1000/D*W*(p.warp&&p.wbuf?(b-a)*D/p.wbuf.duration:2**(TR.semis(p.off||0,p)/12)),hb=H-12*dpr;g.strokeStyle='#fff';g.lineWidth=1.5*dpr;g.beginPath();  // your fades, as they fall on the piece
     if(p.fin){g.moveTo(a*W,hb);g.lineTo(Math.min(b*W,a*W+fx(p.fin)),2)}if(p.fout){g.moveTo(Math.max(a*W,b*W-fx(p.fout)),2);g.lineTo(b*W,hb)}g.stroke()}
   g.fillStyle='#6eb4ff';[a,b].forEach((t,k)=>{const x=Math.min(W-2*dpr,Math.max(0,t*W-dpr));g.fillRect(x,0,2*dpr,H);if(big)g.fillRect(k?x-5*dpr:x,0,7*dpr,10*dpr)})});
  document.querySelectorAll(`[data-mxtrimlen="${stem}"]`).forEach(o=>o.textContent=((b-a)*D).toFixed(2)+' s');
  const tx=document.querySelector(`[data-mxtrimtxt="${stem}"]`);if(tx)tx.textContent=`start ${(a*D).toFixed(3)} s · end ${(b*D).toFixed(3)} s · length ${((b-a)*D).toFixed(3)} s`}
 // the large trim view, under the slot: the same gestures on five times the width, nudges of 5 ms, and exact times
 // a splice: the part as pieces of its song, one after the other (whole bars unless you ask for halves)
 // A piece is [bar, bars, backwards, stretch, repeats] (the last three only when they aren't 0, 1, 1); bar null: a rest.
 const cutOf=p=>p.cut&&p.cut.length?p.cut.map(c=>c.slice()):[[p.bar0,TR.srcBars(p.n||4,p.k||1)]];
 const cutTotal=cut=>cut.reduce((t,c)=>t+TR.pieceBars(c),0);
 async function setCut(id,cut,moved){const p=MX.slots[id];if(!p||p.track==null)return;const nb=p.bars||9999;  // (moved: a piece's index whose bars changed, its place in the order kept)
  const held=p.cut?.[p._repeatPiece],picked=p.cut?.[p._sectionPick];
  cut=cut.map(c=>{let [b,l,r,st,reps]=c;l=Math.max(0.5,Math.round(l*2)/2);st=[0.5,1,2].includes(+st)?+st:1;reps=Math.max(1,Math.min(16,Math.round(+reps||1)));
   if(b==null)return reps>1?[null,Math.min(16,l),0,1,reps]:[null,Math.min(16,l)];
   b=Math.max(0,Math.min(nb-0.5,Math.round(b*2)/2));l=Math.min(nb-b,l);
   return reps>1?[b,l,r?1:0,st,reps]:st!==1?[b,l,r?1:0,st]:r?[b,l,1]:[b,l]});
  if(!cut.some(c=>c[0]!=null))return;if(!(MX.hist[id]||[]).length)hpush(id);
  const find=c=>c?cut.findIndex(x=>JSON.stringify(x)===JSON.stringify(c)):-1;
  if(held){const i=p._repeatPiece===moved?moved:find(held);if(i>=0)p._repeatPiece=i;else delete p._repeatPiece}
  if(picked){const i=p._sectionPick===moved?moved:find(picked);if(i>=0)p._sectionPick=i;else delete p._sectionPick}
  Object.assign(p,{cut,bar0:Math.floor(cut.find(c=>c[0]!=null)[0]),n:Math.max(1,Math.round(cutTotal(cut)/(p.k||1))),alt:null,legacyLoop:false,_loading:true});prFit(id);
  if(p._viewMode!=='song'&&p._viewMode!=='custom')p._preset='loop';  // the Loops view frames all the pieces
  hpush(id);save();markSave();draw();await sync()}
 function sectionsHTML(id,p){const cut=cutOf(p);if(cut.length<=1)return'';const held=Number.isInteger(p._repeatPiece),disabled=p._loading?'disabled':'';
  const label=i=>String(i+1); // Same numbers as the existing splice editor and source waveform.
  return `<div class="trsections" aria-label="Loop sections">
   <span class="trsectionorder" aria-label="Playback order">${cut.map((c,i)=>`<button type="button" class="tbtn trsection${held&&p._repeatPiece===i?' on':''}" data-mxsection="${id}:${i}" data-mxpci="${id}:${i}" draggable="true" ${disabled} title="${c[0]==null?'rest':`bar ${c[0]+1} · ${c[1]} bars`}: click to repeat this section; drag to change its order" aria-label="Repeat section ${label(i)}" aria-pressed="${held&&p._repeatPiece===i}" style="--pc:${TR.PIECE[i%TR.PIECE.length]}">${label(i)}</button>`).join('<span aria-hidden="true">›</span>')}</span>
   ${cut.length>1?`<span class="trsectionmodes" aria-label="Section playback"><button type="button" class="tbtn${held?' on':''}" data-mxrepeat="${id}" aria-pressed="${held}" ${disabled} title="Audition the selected section repeatedly; saved mixes and export keep the full order">Repeat loop</button><button type="button" class="tbtn${!held?' on':''}" data-mxfollow="${id}" aria-pressed="${!held}" title="Finish this section, then play the following sections in order">Follow order</button></span>`:''}</div>`}
 function spliceHTML(id){const p=MX.slots[id];if(MX.splice!==id||!p||p.track==null||isOS(id))return'';
  const cut=cutOf(p),T=cutTotal(cut),total=T/(p.k||1),lens=[0.5,1,1.5,2,3,4,6,8],col=i=>TR.PIECE[i%TR.PIECE.length];
  const bl=(b,l)=>l===1?`bar ${b+1}`:Number.isInteger(l)&&Number.isInteger(b)?`bars ${b+1}–${b+l}`:`bar ${b+1} · ${l===0.5?'½ bar':l+' bars'}`;
  const name=([b,l,r,st,reps])=>(b==null?`rest · ${l===0.5?'½ bar':l+(l===1?' bar':' bars')}`:bl(b,l)+(r?' ◀ backwards':'')+(st===2?' · 2× long':st===0.5?' · ½× long':''))+(reps>1?' ×'+reps:'');
  const lenSel=(l,i)=>`<select data-mxpcl="${id}:${i}" title="how long this piece is">${[...new Set([...lens,l])].sort((x,y)=>x-y).map(v=>`<option value="${v}" ${v===l?'selected':''}>${v===0.5?'½ bar':v+(v===1?' bar':' bars')}</option>`).join('')}</select>`;
  const repSel=(n,i)=>`<select data-mxpcn="${id}:${i}" title="how many times this piece plays before the next one: a loop within the loop">${[...new Set([1,2,3,4,6,8,n||1])].sort((x,y)=>x-y).map(v=>`<option value="${v}" ${v===(n||1)?'selected':''}>×${v}</option>`).join('')}</select>`;
  let at=0;
  return `<div class="mxtrimbox mxsplice" data-mxsplicebox="${id}">
   <div class="mxpctop"><span class="mxlab">what plays, left to right (the song above shows where each piece comes from, in the same color) · drag a block to change the order</span>${TR.back(p)?'<span class="mxlab" title="Shape: the whole loop plays backwards, after the splice">◀ reversed in Shape: heard right to left, each piece mirrored</span>':''}
    <span class="mxpclen" data-mxpclen="${id}"><b>${Number(total.toFixed(2))} bar${total===1?'':'s'}</b> ${(()=>{const o=MX.order.filter(x=>x!==id&&MX.slots[x]&&MX.slots[x].buf&&!isOS(x)).map(x=>+(MX.slots[x].buf.duration/barLenM()).toFixed(2));if(!o.length)return'';
      const u=[...new Set(o)].sort((a,b)=>a-b),fits=u.every(v=>Number.isInteger(total/v)||Number.isInteger(v/total));
      return `<span class="${fits?'ok':'off'}">${fits?'lines up with':'does not line up with'} the other tracks (${u.join(', ')} bar${u.length===1&&u[0]===1?'':'s'})</span>`})()}</span></div>
   <div class="mxpcstrip" data-mxpcstrip="${id}" draggable="true"><canvas></canvas><i></i>${cut.map((c,i)=>{const x=at/T*100,w=TR.pieceBars(c)/T*100;at+=TR.pieceBars(c);return `<span draggable="true" data-mxpci="${id}:${i}" class="${c[0]==null?'rest':''}" data-mxpchi="${i}" style="left:${x.toFixed(2)}%;width:${w.toFixed(2)}%;--pc:${col(i)}" title="drag to change the order · Shift-drag across the strip: a pitch area"><b>${i+1}</b> ${name(c)}</span>`}).join('')}${stripBands(id,p)}</div>
   <div class="mxpcruler">${total<=48?Array.from({length:Math.ceil(total)},(_,b)=>`<span style="left:${(b/total*100).toFixed(2)}%">${b+1}</span>`).join(''):''}</div>
   <div class="mxpcs"><div class="mxpch"><span></span><span>from</span><span>length</span><span>speed</span><span>plays</span><span></span><span></span></div>
   ${cut.map(([b,l,rv,st,reps],i)=>`<div class="mxpc" data-mxpci="${id}:${i}" style="--pc:${col(i)}"><i draggable="true" title="drag to change the order"><u>⋮⋮</u>${i+1}</i>
    ${b==null?`<span class="mxlab">rest (silence)</span>`:`<span><span class="mxlab">bar</span> <input type="number" min="1" max="${p.bars||9999}" step="0.5" value="${b+1}" data-mxpcb="${id}:${i}" title="the song's bar this piece starts at · 12.5 is the middle of bar 12 (the arrows step by half a bar)"></span>`}
    ${lenSel(l,i)}
    ${b==null?'<span></span>':`<select data-mxpcs="${id}:${i}" title="stretch this piece: twice as long (half speed) or half as long (double speed), its pitch kept">${[[0.5,'½× long'],[1,'as it is'],[2,'2× long']].map(([v,t])=>`<option value="${v}" ${v===(st||1)?'selected':''}>${t}</option>`).join('')}</select>`}
    ${repSel(reps,i)}
    ${b==null?'<span></span>':`<button class="tbtn mxtg${rv?' on':''}" data-mxpcrev="${id}:${i}" title="play this piece backwards">backwards</button>`}
    <span class="mxpcend"><button class="tbtn" data-mxpcup="${id}:${i}" title="move this piece earlier in the order" ${i?'':'disabled'}>↑</button><button class="tbtn" data-mxpcx="${id}:${i}" title="take this piece out" ${cut.length>1?'':'disabled'}>✕</button></span></div>`).join('')}</div>
   <div class="mxtrimbar"><button class="tbtn" data-mxpcadd="${id}" title="another piece: the bar after the last one (then set its bar, or ⌥-click the waveform)">＋ piece</button><button class="tbtn" data-mxpcrest="${id}" title="a rest: a bar of silence between pieces">＋ rest</button>
   <span class="mxlab" style="margin-left:10px" title="crossfade at every join, and where the loop comes round: each piece runs on a moment into its song, fading out under the next one as it fades in. 0 is a clean cut">crossfade</span><input type="range" min="0" max="400" step="5" value="${p.xf||0}" data-mxpcxf="${id}" style="width:110px" title="crossfade at every join, and where the loop comes round. 0 is a clean cut"><output>${p.xf||0} ms</output>
   <span style="flex:1"></span><span class="sub">${Number(total.toFixed(2))} bar${total===1?'':'s'} in all${total%1?' · not a whole number of bars: it will drift against the other tracks':''}</span>
   ${p.cut&&p.cut.length?`<button class="tbtn" data-mxpcoff="${id}" title="back to one stretch of the song, from the first piece">one stretch again</button>`:''}<button class="tbtn" data-mxsplice="${id}">done</button></div>
   <div class="sub" style="margin-top:6px">The pieces play one after the other. <b>⌥-click</b> the waveform to add the bar under the pointer (<b>⌥⇧</b> for a half bar); each piece has its number and color there.</div></div>`}
 // the spliced part's own waveform, cut at the joins and tinted piece by piece
 // pitch areas on the strip of what plays (the loop as it plays, piece after piece): the one place where two pieces of
 // the same bars can be told apart. Shift-drag across it chooses an area, snapped to beats; a band opens its menu
 function stripBands(id,p){if(!prOK(id,p)||!(p.pr||[]).length)return'';const L=prLen(id,p);
  return p.pr.map(([a,b,sm],k)=>`<b class="mxprb mxpcpr" data-mxpcband="${id}:${k}" style="left:${(a/L*100).toFixed(3)}%;width:${((b-a)/L*100).toFixed(3)}%" title="${barTxt(a,b)}: ${tuneTxt(sm)} · click to change it">${TR.prS(sm)}</b>`).join('')}
 function spliceDraw(id){const box=document.querySelector(`[data-mxpcstrip="${CSS.escape(id||'')}"]`),p=MX.slots[id];if(!box||!p)return;const c=box.querySelector('canvas'),dpr=devicePixelRatio||1,W=Math.round(c.clientWidth*dpr),H=Math.round(c.clientHeight*dpr);if(!W||!H)return;
  c.width=W;c.height=H;const g=c.getContext('2d'),cut=cutOf(p),T=cutTotal(cut),key=(p._key||'').replace(/\|p[^|]*$/,''),fresh=p.buf&&!p._loading&&key&&key.endsWith('|'+cutKey(p))&&cutKey(p);  // (a part with pitch areas: its key ends with them)
  let at=0;cut.forEach((pc,i)=>{const l=TR.pieceBars(pc),x0=Math.round(at/T*W),x1=Math.round((at+l)/T*W);at+=l;g.fillStyle='rgba(255,255,255,.04)';g.fillRect(x0,0,x1-x0,H);
   if(fresh||(!cutKey(p)&&p.buf)){const d=p.buf.getChannelData(0),per=d.length/W;g.fillStyle=TR.PIECE[i%TR.PIECE.length];
    for(let x=x0;x<x1;x++){let m=0;for(let k=Math.floor(x*per),e=Math.min(d.length,Math.floor((x+1)*per));k<e;k+=Math.max(1,Math.floor(per/40)))m=Math.max(m,Math.abs(d[k]));const h=Math.max(1,m*(H-18)*2.2);g.fillRect(x,18+(H-18-Math.min(H-18,h))/2,1,Math.min(H-18,h))}}
   g.fillStyle='#0b0d10';g.fillRect(x1-1,0,2,H)});xfDraw(g,p,cut,T,W,H,dpr)}
 // the crossfades at the joins, as Live draws them: the shared span shaded, the outgoing piece's level falling and the
 // next one's rising (equal power, as stems.render). Each piece runs on xf past its end, under the next one's first xf
 // (and the last one's into the start, where the loop comes round); never more than half the shortest piece
 function xfDraw(g,p,cut,T,W,H,dpr){const ms=p._xfLive??p.xf??0;if(!ms||!cut.length||!barLenM())return;
  const X=Math.min(ms/1000/barLenM(),Math.min(...cut.map(c=>TR.pieceBars(c)))/2)/T*W,top=18,bot=H-2*dpr;if(X<0.5)return;
  let at=0;cut.forEach(c=>{const x=at/T*W;at+=TR.pieceBars(c);
   g.fillStyle='rgba(255,255,255,.12)';g.fillRect(x,top,X,bot-top);
   const curve=up=>{g.beginPath();for(let k=0;k<=24;k++){const f=k/24,v=up?Math.sin(f*Math.PI/2):Math.cos(f*Math.PI/2),xx=x+f*X,yy=bot-v*(bot-top);k?g.lineTo(xx,yy):g.moveTo(xx,yy)}g.stroke()};
   g.lineWidth=1.2*dpr;g.strokeStyle='rgba(255,255,255,.9)';curve(true);g.setLineDash([3*dpr,2*dpr]);curve(false);g.setLineDash([])})}
 function trimHTML(stem){const p=MX.slots[stem];if(MX.trimOpen!==stem||!p)return'';if(!isOS(stem))return p.track!=null?TR.shapeHTML(stem):'';
  const nb=(w,d,l)=>`<button class="tbtn" data-mxnudge="${stem}:${w}:${d}" title="${w?'end':'start'} ${d<0?'earlier':'later'} by 5 ms (shift-click: 1 ms)">${l}</button>`;
  return `<div class="mxtrimbox"><canvas class="mxtrim big" data-mxtrim="${stem}"></canvas>
   <div class="mxtrimbar"><span class="mxlab">start</span>${nb(0,-1,'◀')}${nb(0,1,'▶')}<span class="mxlab" style="margin-left:10px">end</span>${nb(1,-1,'◀')}${nb(1,1,'▶')}
    <button class="tbtn" data-mxaud="${stem}" title="hear the piece once">▶ hear it</button><button class="tbtn" data-mxtrimall="${stem}">whole sample</button>
    <span class="sub" data-mxtrimtxt="${stem}"></span><span style="flex:1"></span><span class="sub">drag to select · drag an edge to adjust · hold shift for fine</span></div>
   <div class="mxtrimbar"><span class="mxlab">fade in</span><input type="range" min="0" max="400" step="5" value="${p.fin||0}" data-mxfade="${stem}:fin" style="width:120px"><output>${p.fin||0} ms</output>
    <span class="mxlab" style="margin-left:10px">fade out</span><input type="range" min="0" max="2000" step="10" value="${p.fout||0}" data-mxfade="${stem}:fout" style="width:160px"><output>${p.fout||0} ms</output>
    <button class="tbtn mxtg${p.hold?' on':''}" data-mxhold="${stem}" style="margin-left:14px" title="hold: each hit lasts until the next one (with one hit, the whole cycle), going round the sample's seamless loop where the library found one, else round a crossfaded loop of the piece after its attack. This is what makes a pad track a pad">∞ hold</button>
    <button class="tbtn mxtg${p.back?' on':''}" data-mxback="${stem}" style="margin-left:14px" title="play the piece backwards">◀ reverse</button>
    <span class="mxlab" style="margin-left:16px" title="stretch the piece to an exact length at the mashup's tempo, keeping its pitch (your pitch offset then keeps the length too)">warp</span>
    <select data-mxwarp="${stem}" title="stretch the piece to an exact length at the mashup's tempo, keeping its pitch">${[[0,'off: its own length'],[1,'fit ¼ bar'],[2,'fit ½ bar'],[4,'fit 1 bar'],[8,'fit 2 bars']].map(([v,l])=>`<option value="${v}" ${(p.warp||0)===v?'selected':''}>${l}</option>`).join('')}${p.warp&&![1,2,4,8].includes(p.warp)?`<option value="${p.warp}" selected>fit ${p.warp} beats</option>`:''}</select>
    <span class="mxlab" title="any length, in beats: a 16th note is 0.25, a dotted 8th 0.75, a bar 4. Arrow keys step by a 16th; type for anything finer (1.1, 2.33…)">or</span><input type="number" class="mxwarpn" data-mxwarpn="${stem}" min="0.1" max="32" step="0.25" value="${p.warp||''}" placeholder="${p.buf?((osTrim(p)[1]-osTrim(p)[0])*p.buf.duration/(60/MX.bpm)).toFixed(2):''}" title="any length, in beats: a 16th note is 0.25, a dotted 8th 0.75, a bar 4. Arrow keys step by a 16th; type for anything finer (1.1, 2.33…)"><span class="mxlab">beats</span>
    <span class="sub">${p.warp&&p.wbuf?`stretched ${(p.wbuf.duration/((osTrim(p)[1]-osTrim(p)[0])*p.buf.duration)).toFixed(2)}× to ${p.wbuf.duration.toFixed(2)} s`:''}</span></div></div>`}
 function osWave(stem,p,box){const c=box.querySelector('canvas.mxosw');if(!c)return;const dpr=devicePixelRatio||1,W=Math.round(c.clientWidth*dpr),H=Math.round(c.clientHeight*dpr);c.width=W;c.height=H;
   const g=c.getContext('2d'),q=osPlay(p),d=q.buf.getChannelData(0),n=p.n||1,cyc=n*barLenM(),len=q.out,wpx=Math.max(3,len/cyc*W),i0=Math.floor(q.from/q.buf.duration*q.buf.length),step=q.len/q.buf.duration*q.buf.length/wpx;
   let pk=0;const m=new Float32Array(Math.ceil(wpx));for(let x=0;x<m.length;x++){let v=0;for(let k=i0+Math.floor(x*step),e=Math.min(d.length,i0+Math.floor((x+1)*step));k<e;k+=2)v=Math.max(v,Math.abs(d[k]));m[x]=v;pk=Math.max(pk,v)}
   osTrimDraw(stem,p);
   (p.steps||[]).forEach(s=>{const r=TR.prAt(p.pr,s),w=r?Math.max(3,osPlay(p,p.buf,p.wbuf,1,r).out/cyc*W):wpx,x0=Math.round(s/(n*16)*W);  // (in a pitch area: at its speed)
    g.fillStyle='rgba(255,255,255,.10)';g.fillRect(x0,0,Math.min(w,W-x0),H);  // how long it sounds
    g.fillStyle='#e0a458';g.fillRect(x0,0,Math.max(1,Math.round(dpr)),H);  // where the hit lands, under its step
    g.fillStyle='rgba(255,236,200,.9)';for(let x=0;x<w&&x0+x<W;x++){const v=m[Math.min(m.length-1,Math.floor(x*m.length/w))],h=Math.max(1,v/(pk||1)*(H-4));g.fillRect(x0+x,(H-h)/2,1,h)}
    if(x0+w>W){g.fillStyle='rgba(255,255,255,.06)';g.fillRect(0,0,x0+w-W,H)}})}  // a hit near the end rings into the next time round
 function waves(){MX.order.forEach(id=>{
  if(!isOS(id)){TR.paintWave(id);if(MX.trimOpen===id)TR.shapeDraw(id);return}
  const p=MX.slots[id],box=document.querySelector(`[data-mxwave="${id}"]`);
  if(p?.buf&&box)osWave(id,p,box);
 })}
 window.addEventListener('resize',()=>{if(st.tab==='M')waves()});
 function mxMeter(){
  // (the Mix bus: its Glue and Master cards' readouts, and the same in its line while the dock is shut)
  const el=$('mxgr'),line=document.querySelectorAll('[data-busgr]');if(!el&&!line.length)return;
  const playing=st.tab==='M'&&MX.on,chain=MX.mast.chain,text=playing&&MX.mast.on&&chain?`${chain.glue.reduction.toFixed(1)} dB`:'';
  if(el&&el.textContent!==text)el.textContent=text;
  const gl=$('mxglgr'),group=MX.bus?.g;
  const drums=playing&&MX.glue.on&&group?.wet.gain.value>0&&MX.order.some(id=>['drums','tops','rack','skip'].includes(role(id))&&has(MX.slots[id]));
  const reduction=drums?`${group.comp.reduction.toFixed(1)} dB`:'';
  if(gl&&gl.textContent!==reduction)gl.textContent=reduction;
  line.forEach(b=>{const g=b.dataset.busgr==='glue',v=(g?reduction:text)||((g?MX.glue.on:MX.mast.on)?'on':'off');if(b.textContent!==v)b.textContent=v});
 }
 let phRaf=0;function playheads(){phRaf=0;if(MX.mast.on||MX.glue.on)mxMeter();if(!MX.on||st.tab!=='M')return;MX.order.forEach(id=>{
  if(role(id)==='rack'||role(id)==='skip'){rackPlayhead(id);return}
  const p=MX.slots[id],el=document.querySelector(`[data-mxwave="${id}"] i`);if(!p?.buf||!el)return;
  // a one-shot's grid is one pass of its cycle: the playhead crosses it every pass, faint on the passes "every 2nd / 4th" sits out
  const os=isOS(id),d=os?(p.n||1)*barLenM():p.buf.duration,el2=AC.currentTime-MX.t0;
  const phase=os?((el2%d)+d)%d/d:sourcePosition(p)/d,x=os?phase:TR.playhead(id,phase);
  el.style.left=(x*100).toFixed(2)+'%';el.style.display=x<0||x>1?'none':'block';
  el.style.opacity=os&&(p.every||1)>1&&Math.floor(el2/d)%(p.every||1)?'.25':'';
  if(MX.splice===id){const sl=document.querySelector('.mxpcstrip i');if(sl)sl.style.left=((TR.back(p)?1-phase:phase)*100).toFixed(2)+'%'}
 });phRaf=requestAnimationFrame(playheads)}
 // a rack's play line, in its lane and in each pad's row of its Edit grid: one pass of its cycle (n bars), faint on the
 // passes "every 2nd / 4th" sits out, as a one-shot's
 function rackPlayhead(id){const p=MX.slots[id],L=document.querySelectorAll(`[data-rkph="${CSS.escape(id)}"]`);if(!p||!L.length)return;
  const d=(p.n||1)*barLenM(),t=AC.currentTime-MX.t0,x=((t%d)+d)%d/d,rest=(p.every||1)>1&&Math.floor(t/d)%(p.every||1);
  L.forEach(e=>{e.style.setProperty('--x',x.toFixed(4));e.style.display=t<0?'none':'block';e.style.opacity=rest?'.25':''})}
 // open a saved combination (also: back to it as saved, dropping what you changed since)
 function clearAll(){MX.loose=null;MX.order.forEach(retire);MX.slots={};MX.snaps=[];MX.trans=[];MX.autoHold=8;MX.snapSel=null;MX.snapsOf=null;MX.duck={};MX.info=null;MX.name='';MX.savedSig=null;MX.num={};MX.numNext=1;MX.names={};MX.rename=null;setOpened(null)}
 // the saved mix that is open (opened or last saved here) and its updated_at then: ↺ and 🗑 act on it (not on the name being typed),
 // and a save asks before it replaces another saved mix or one saved again elsewhere since
 function setOpened(name,at){MX.opened=name||null;MX.openedAt=name&&at||null;try{localStorage.setItem('dcStemsOpened',JSON.stringify({name:MX.opened,at:MX.openedAt}))}catch(e){}}
 async function openSaved(m){
  if(!m.state){  // the menu has names only: the state comes now, readied to open (stems.mixes)
   let r;try{r=await api('api/stems/saved',{name:m.name})}catch(e){toast('couldn’t open it: '+e.message);return}
   if(!r.mixes||!r.mixes.length){toast('no saved copy of this one');return}
   m=r.mixes[0]}
  MX.order.forEach(id=>out('left',id,{by:'open'}));
  if(MX.on)play(false);
  MX.order.forEach(retire);
  const sv=JSON.parse(JSON.stringify(m.state));
  MX.bpm=sv.bpm||MX.bpm;MX.key=sv.key||'';MX.groove=sv.groove||'';MX.fx=sv.fx!==false;
  if(sv.reverb)BLEND.setReverb(MX,sv.reverb.type,sv.reverb.decay);
  MX.savedSig=null;restore(sv);MX.name=m.name;setOpened(m.name,m.updated_at);MX.snapsOf=MX.snaps.length?m.name:null;MX.info=null;
  MX.savedSig=sig();await sync();MX.order.forEach(apply);resolveSel();play(true);
 }
 async function refreshSaved(){try{MX.saved=(await api('api/stems/saved',{})).mixes}catch(e){MX.saved=[]}}
 // the saved mixes' opener: a button with the open one's name, and a panel to find one by typing. Versions of a mix
 // ("name (dub)", "name 2") make one family row that opens to them; saves without a name ("Mix <date>") one dimmed
 // family. Newest edit first. The panel lives outside the mixer, so the mixer's redraws don't interrupt typing.
 const MXO_UNNAMED=/^Mix \d{1,4}[\/.\-]/;  // (💾 with no name typed: “Mix ” and the date and time)
 function mxoFamily(name){const s=String(name).trim();if(MXO_UNNAMED.test(s))return [' unnamed','unnamed saves'];
  let b=s,m=b.match(/^(.+?)\s*\([^()]*\)$/);if(m)b=m[1];  // “name (gas 2)”
  m=b.match(/^(.*[^\d\s])\s?\d{1,3}$/);if(m&&/\p{L}/u.test(m[1]))b=m[1];  // “name2”, “name 3”
  b=b.trim()||s;return [b.toLowerCase(),b]}
 const mxoAt=m=>(m&&m.updated_at)||'';
 function mxoAgo(s){const d=s?new Date(String(s).replace(' ','T')+'Z'):null;if(!d||isNaN(d))return '';const m=(Date.now()-d)/60000;  // (stored in UTC)
  if(m<1)return 'just now';if(m<60)return Math.floor(m)+' min ago';if(m<1440)return Math.floor(m/60)+' h ago';if(m<2880)return 'yesterday';if(m<10080)return Math.floor(m/1440)+' days ago';
  return d.toLocaleDateString(undefined,d.getFullYear()===new Date().getFullYear()?{month:'short',day:'numeric'}:{month:'short',day:'numeric',year:'numeric'})}
 function mxoWhen(s){const d=s?new Date(String(s).replace(' ','T')+'Z'):null;return d&&!isNaN(d)?d.toLocaleString():''}
 function mxoGroups(){const F=new Map();
  [...(MX.saved||[])].sort((a,b)=>mxoAt(b)<mxoAt(a)?-1:mxoAt(b)>mxoAt(a)?1:0).forEach(m=>{const [k,label]=mxoFamily(m.name);let f=F.get(k);
   if(!f)F.set(k,f={key:k,label,unnamed:k===' unnamed',list:[]});f.list.push(m)});
  return [...F.values()]}  // (families in the order of their newest version)
 // the rows shown, top to bottom: a search lists every match flat, newest first
 function mxoRows(){const O=MX.ob,q=O.q.trim().toLowerCase().split(/\s+/).filter(Boolean),R=[];
  if(q.length){(MX.saved||[]).filter(m=>q.every(w=>m.name.toLowerCase().includes(w))).sort((a,b)=>mxoAt(b)<mxoAt(a)?-1:mxoAt(b)>mxoAt(a)?1:0)
   .forEach(m=>R.push({m,dim:MXO_UNNAMED.test(m.name)}));return R}
  mxoGroups().forEach(f=>{if(f.list.length===1&&!f.unnamed){R.push({m:f.list[0]});return}
   const open=O.open.has(f.key);R.push({f,open});if(open)f.list.forEach(m=>R.push({m,in:f.key,dim:f.unnamed}))});return R}
 function mxoRow(r,i){const O=MX.ob,act=i===O.act?' act':'';
  if(r.f){const f=r.f,cur=f.list.some(m=>m.name===MX.opened);
   return `<div class="mxorow fam${r.open?' open':''}${f.unnamed?' dim':''}${cur?' cur':''}${act}" role="option" aria-expanded="${r.open}" data-mxofam="${esc(f.key)}" data-i="${i}" title="${f.list.length} versions · click to ${r.open?'close':'show'} them">
    <span class="mxonm"><span class="mxotw">${r.open?'▾':'▸'}</span>${esc(f.label)} <span class="mxocount">${f.list.length}</span>${cur?' <span class="mxodot" title="the open one is in here">●</span>':''}</span><span class="mxometa">${mxoAgo(mxoAt(f.list[0]))}</span></div>`}
  const m=r.m,cur=m.name===MX.opened,n=m.tracks,s=m.snaps;
  const what=[n!=null?`${n} track${n===1?'':'s'}`:'',s?`${s} snapshot${s===1?'':'s'}`:''].filter(Boolean).join(' · ');
  return `<div class="mxorow${r.in?' in':''}${r.dim?' dim':''}${cur?' cur':''}${act}" role="option" aria-selected="${cur}" data-mxo="${esc(m.name)}" data-i="${i}" title="${esc(m.name)}${cur?' (open now)':''}\nlast saved ${esc(mxoWhen(mxoAt(m)))}">
   <span class="mxonm">${cur?'<span class="mxodot">●</span> ':''}${esc(m.name)}</span><span class="mxometa">${what?what+' · ':''}${mxoAgo(mxoAt(m))}</span></div>`}
 function mxoList(){const el=$('mxopen');if(!el)return;const O=MX.ob,R=mxoRows();O.act=Math.max(0,Math.min(O.act,R.length-1));
  el.querySelector('.mxowarn').hidden=!dirty();
  el.querySelector('.mxocnt').textContent=`${(MX.saved||[]).length} saved`;
  const list=el.querySelector('.mxolist');
  list.innerHTML=R.length?R.map(mxoRow).join(''):`<div class="mxoempty">${O.q.trim()?'No saved mix matches.':'No saved mixes yet.'}</div>`;
  const a=list.querySelector('.act');if(a)a.scrollIntoView({block:'nearest'})}
 function mxoPlace(){const el=$('mxopen');if(!el)return;const b=$('mxfile');if(!b||st.tab!=='M'){mxoClose(false);return}  // (under the mix's name, whose menu has Open…)
  const r=b.getBoundingClientRect(),w=Math.min(400,innerWidth-16);el.style.width=w+'px';
  el.style.left=Math.max(8,Math.min(innerWidth-w-8,r.right-w))+'px';el.style.top=(r.bottom+4)+'px';el.style.maxHeight=Math.max(160,innerHeight-r.bottom-16)+'px'}
 function mxoClose(refocus=true){const el=$('mxopen');if(el)el.remove();MX.ob=null;const b=$('mxload');if(b)b.setAttribute('aria-expanded','false');if(refocus)$('mxfile')?.focus()}
 function mxoOpen(){if($('mxopen'))return;
  const fam=MX.opened?mxoFamily(MX.opened)[0]:null;MX.ob={q:'',act:0,open:new Set(fam?[fam]:[])};  // the open one's family starts open
  const el=document.createElement('div');el.id='mxopen';el.className='mxopen';el.setAttribute('role','dialog');el.setAttribute('aria-label','Open a saved mix');
  el.innerHTML=`<div class="mxohead"><input id="mxoq" type="search" placeholder="search saved mixes" aria-label="Search saved mixes" autocomplete="off" spellcheck="false"><span class="mxocnt sub"></span></div>
   <div class="mxowarn" hidden>Unsaved changes here are lost when you open another (Save first to keep them).</div><div class="mxolist" role="listbox"></div>
   <div class="mxofoot sub">↑↓ Enter: open · → ←: versions · Esc: close</div>`;
  document.body.appendChild(el);mxoPlace();mxoList();const b=$('mxload');if(b)b.setAttribute('aria-expanded','true');
  const q=el.querySelector('#mxoq');q.focus();
  refreshSaved().then(()=>{if(MX.ob&&$('mxopen'))mxoList()});  // (saved from another window since: listed too)
  q.addEventListener('input',()=>{MX.ob.q=q.value;MX.ob.act=0;mxoList()});
  el.addEventListener('keydown',e=>{const O=MX.ob;if(!O)return;const R=mxoRows(),r=R[O.act];
   if(e.key==='Escape'){e.preventDefault();e.stopPropagation();if(O.q){O.q='';q.value='';O.act=0;mxoList()}else mxoClose();return}
   if(e.key==='ArrowDown'||e.key==='ArrowUp'){e.preventDefault();O.act=Math.max(0,Math.min(R.length-1,O.act+(e.key==='ArrowDown'?1:-1)));mxoList();return}
   if(e.key==='ArrowRight'&&r&&r.f&&!r.open&&q.selectionStart===q.value.length){e.preventDefault();O.open.add(r.f.key);mxoList();return}
   if(e.key==='ArrowLeft'&&r&&(r.f&&r.open||r.in)&&q.selectionStart===0){e.preventDefault();const k=r.f?r.f.key:r.in;O.open.delete(k);
    O.act=Math.max(0,mxoRows().findIndex(x=>x.f&&x.f.key===k));mxoList();return}
   if(e.key==='Enter'){e.preventDefault();if(r)mxoPick(r)}});
  el.addEventListener('click',e=>{const row=e.target.closest('.mxorow');if(!row||!MX.ob)return;const R=mxoRows(),r=R[+row.dataset.i];if(!r)return;MX.ob.act=+row.dataset.i;mxoPick(r)})}
 async function mxoPick(r){const O=MX.ob;
  if(r.f){if(r.open)O.open.delete(r.f.key);else O.open.add(r.f.key);mxoList();const q=$('mxoq');if(q)q.focus();return}
  mxoClose();await openSaved(r.m)}  // (the open one too: back to it as saved, as ↺ revert)
 document.addEventListener('pointerdown',e=>{const el=$('mxopen');if(!el||!e.target.closest)return;if(!el.contains(e.target)&&!e.target.closest('#mxload'))mxoClose(false)},true);
 document.addEventListener('scroll',e=>{const el=$('mxopen');if(el&&!el.contains(e.target))mxoPlace()},true);
 window.addEventListener('resize',mxoPlace);
 async function refreshSongs(){try{const r=await api('api/stems/library',{});MX.songs=r.songs;MX.n=r.n;MX.rated=r.rated}catch(e){}}
 const dbv=v=>(v>0?'+':'')+(+v||0).toFixed(1)+' dB';
 // (replacing the list blurs a focused field, whose change handler may ask for another draw: that one waits its turn)
 let drawing=false,drawAgain=false;
 function draw(){if(drawing){drawAgain=true;return}drawing=true;const pcs=document.querySelector('.mxpcs'),pcTop=pcs?pcs.scrollTop:0,rail=document.querySelector('.trfxrail'),railLeft=rail?.scrollLeft||0;  // the piece list keeps its place: a change redraws it
  try{drawNow()}finally{drawing=false}
  if(railLeft){const rail=document.querySelector('.trfxrail');if(rail)rail.scrollLeft=railLeft}if(MX.ob)mxoPlace();  // (the opener stays under its button, which was just drawn again)
  if(MX.rename&&!document.activeElement?.matches?.('[data-mxrenin]')){const ri=L.querySelector('[data-mxrenin]');if(ri){ri.focus();ri.select()}}
  if(pcTop){const el=document.querySelector('.mxpcs');if(el)el.scrollTop=pcTop}if(drawAgain){drawAgain=false;draw()}
  if(MX.splice)requestAnimationFrame(()=>spliceDraw(MX.splice));if(MX.trimOpen&&!isOS(MX.trimOpen))requestAnimationFrame(()=>TR.shapeDraw(MX.trimOpen));if(MX.rkPe)rkWaves();if(MX._rkbFocus)rkRefocus()}
 // the Master Groove select's options: each filled stem part and Step Slicer (its first layer) by number and stem, the song in the title, then none, then straight; the default ('') shows as the track the server says it follows (info.groove.from), or none
 function grooveOpts(I){const g=I.groove,from=g&&g.from||null,vals=MX.order.filter(id=>{const p=MX.slots[id];return p&&!p.pads&&!isOS(id)&&has(p)}).map(id=>MX.slots[id].loops?id+'~0':id),pick=MX.groove||(from?vals.find(v=>v===from)||vals.find(v=>v.split('~')[0]===from.split('~')[0])||'':'none'),o=(v,t,ti)=>`<option value="${esc(v)}" ${pick===v?'selected':''}${ti?` title="${esc(ti)}"`:''}>${esc(t)}</option>`;
  return MX.order.filter(id=>{const p=MX.slots[id];return p&&!p.pads&&!isOS(id)&&has(p)}).map(id=>{const p=MX.slots[id];return o(p.loops?id+'~0':id,`${MX.num&&MX.num[id]?MX.num[id]+' ':''}${BLEND.tname(id,role(id)==='skip'?'step slicer':role(id))}`,`${p.artist||''} — ${p.title||''}`)}).join('')+o('none','none')+o('straight','straight')}
 // a Master Groove naming a track that is gone goes back to the default
 function grooveFix(){const m=MX.groove;if(m&&m!=='none'&&m!=='straight'){const id=m.split('~')[0],p=MX.slots[id];if(!p||!MX.order.includes(id)||!has(p))MX.groove=''}}
 function drawNow(){const L=$('list');if(st.tab!=='M'||!L)return;grooveFix();renum();lyLoad();lyVis();if(BLEND.pbDraw(L))return;const I=MX.info||{},fit=I.fit,restoreFocus=TR.retainFocus(L),keepPr=prKeep(L),ren=document.activeElement?.id==='mxname'?[document.activeElement.selectionStart,document.activeElement.selectionEnd]:null;
  if(MX.n===0){L.innerHTML=`<div class="empty">No songs are prepared for Mashup yet.<br>Run <code>digitalcrate stems</code> (about 2 minutes a song): it separates the sources of your favorites plus some random songs.</div>`;return}
  if(!MX.order.includes(TR.selected)||!MX.slots[TR.selected]){TR.selected=MX.order.find(id=>has(MX.slots[id]))||MX.order[0]||null;const view=TR.views.get(TR.selected)||{mode:'fx',open:false};TR.mode=view.mode;TR.editorOpen=view.open;}
  if(TR.mode==='pitch'&&!MX.pr||TR.mode==='shape'&&MX.trimOpen!==TR.selected)TR.editorOpen=false;
  const row=id=>{
   const p=MX.slots[id],R=role(id),os=isOS(id),filled=has(p),color=R==='skip'?BLEND.STEMVAR[skStem(skFrom(p&&p.from))]:BLEND.STEMVAR[R]||'--VOX';
   const name=`${BLEND.tnum(id)}${MX.rename&&MX.rename.id===id?`<input class="trname trnamein" data-mxrenin="${id}" maxlength="32" value="${esc(MX.rename.val)}" placeholder="${esc(TR.name(R))}" aria-label="Track name" title="Enter: keep it · Esc: leave it · empty: back to ${esc(TR.name(R))}">`:`<div class="trname" role="button" tabindex="0" aria-pressed="${TR.selected===id}" draggable="true" data-mxtrdrag="${id}" title="Select this track to edit effects · drag to move it up or down · double-click to rename it">${esc(label(id))}</div>`}`;
   const die=`<button class="tbtn trdie" data-mxroll="${id}" aria-label="New part" title="pull a part that fits" ${p?.lock?'disabled':''}>${TR.DIE}</button>`;
   const more=R==='rack'||R==='skip'?rackMore(id):TR.more(id,ROLES,(MX.hist[id]||[]).length);
   const shut=MX.order.length>1?`<button class="tbtn trx" data-mxshut="${id}" aria-label="Remove the track" title="remove this track">×</button>`:'';
   const open=`<div class="trk${TR.selected===id?' selected':''}${p?.mute?' muted':''}${TR.isOpen(id)?' open':''}" data-mxrow="${id}" style="--trcol:var(${color})">`;
   const find=findHTML(id);
   if(!filled)return `${open}<div class="trh">${name}<span class="trgroup trsm" aria-hidden="true" style="visibility:hidden"><button class="tbtn" tabindex="-1" disabled>S</button><button class="tbtn" tabindex="-1" disabled>M</button></span><span class="trgroup trpick">${die}</span><div class="trsrc sub">empty</div>${more}${shut}</div></div>${bestHTML(id)}${find}`;
   if(R==='rack')return rackRow(id,p,{open,name,die,more,shut});if(R==='skip')return skipRow(id,p,{open,name,die,more,shut});

   const live=p._live&&p._live.sample===p.sample&&p._live.n===(p.n||1)?p._live:null;  // (as things are now: refits)
   const n=p.n||1,k=p.k||1,on=new Set(p.steps||[]),fit=(live?live.fit:p.fit)||[],i=I.slots?.[id];
   const shift=TR.semis(p.semis||0,p);
   const shiftText=shift?` ${shift>0?'+':''}${Number(shift.toFixed(2))} st`:'';
   const length=os&&p.buf?osPlay(p).out.toFixed(2):(p.dur||'?');
   const osShift=os?Number(TR.semis((live?live.semis:p.semis||0)+(p.off||0),p).toFixed(2)):0;  // what plays: the shift to the key now, your semitones and cents
   const sampleText=`${esc(p.sub||'one-shot')} · ${length} s${p.key?` · ${p.key}${osShift?` ${osShift>0?'+':''}${osShift} st`:''}`:''} · ${on.size} hit${on.size===1?'':'s'}${TR.speedOf(p)!==1?` · ${TR.speedText(TR.speedOf(p))}`:''}`;
   const sp=TR.speedOf(p),dealt=k/sp,rateText=dealt===2||dealt===0.5||sp!==1?` (${[dealt===2?'half-time':dealt===0.5?'double-time':'',sp!==1?TR.speedText(sp):''].filter(Boolean).join(' · ')})`:'';  // (how the song was dealt, then the track's own speed: one phrase)
   const takeText=p.alt?` · take ${p.alt[0]}/${p.alt[1]}`:'';
   const subText=p.sub>=0.85?` · sub-bass${p.harm?' (+harmonics)':': silent on small speakers'}`:'';
   const songText=i?`from ${i.src_bpm} bpm${rateText}${takeText}${subText} · ${i.key}${shiftText}${BLEND.swingText(i.swing)}${BLEND.alignText(p)}`:'';
   const sub=p.err?'failed: '+esc(p.err):p._loading?(os?'loading…':'rendering…'):os?sampleText:songText;
   const src=`<div class="mxsrc trsrc" title="${esc(p.artist||'')} — ${esc(p.title||'')}${sub?' · '+sub:''}${why(p)}\n\nclick: the samples cut from this song · ⌥-click: the song's file in Finder"><span class="mxsrcgo" data-mxsrcgo="${id}"><b>${esc(p.artist||'')}</b> — ${esc(p.title||'')}</span> <span class="sub">${sub}</span></div>`;
   const cycle=`<select data-mxlen="${id}" title="cycle length">${[1,2,4,8,16].map(l=>`<option value="${l}" ${n===l?'selected':''}>${l} bar${l===1?'':'s'}</option>`).join('')}</select>
    <select data-mxevery="${id}" title="how often it plays">${[[1,'every time'],[2,'every 2nd'],[4,'every 4th']].map(([v,l])=>`<option value="${v}" ${(p.every||1)===v?'selected':''}>${l}</option>`).join('')}</select>`;
   const history=`<button class="tbtn" data-mxhist="${id}:-1" title="back to the previous part" ${(MX.hpos[id]??-1)>0?'':'disabled'}>↶</button>
    <button class="tbtn" data-mxhist="${id}:1" title="forward again" ${(MX.hpos[id]??-1)<(MX.hist[id]||[]).length-1?'':'disabled'}>↷</button>`;
   const rate=rateHTML(id,p);  // the heart (a favorite: kept in Layers, liked for the recommendations) and the thumb (a dislike)
   const audition=os?`<button class="tbtn" data-mxaud="${id}" title="hear it once">▶</button>`:'';
   const sm=`<span class="trgroup trsm"><button class="tbtn${p.solo?' on':''}" data-mxsolo="${id}" title="solo (⌘-click to add)">S</button><button class="tbtn${p.mute?' on':''}" data-mxmute="${id}" title="mute">M</button></span>`;
   const mix=`<input type="range" min="-24" max="6" step="0.5" value="${p.db||0}" data-mxdb="${id}" aria-label="Volume" title="${dbv(p.db)} · double-click for 0 dB">`;
   const part=os?`<div class="mxwave mxsteps" data-mxwave="${id}" style="--n:${n*16};--b:${n}"><div class="mxsg">${Array.from({length:n*16},(_,j)=>`<button class="mxst${on.has(j)?' on':''}${on.has(j)&&(p.gate||{})[j]===0.5?' g2':on.has(j)&&(p.gate||{})[j]===0.25?' g4':''}${j%16===0?' bar':j%4===0?' beat':''}" data-mxstep="${id}:${j}" title="bar ${Math.floor(j/16)+1}, beat ${Math.floor(j%16/4)+1}${j%4?' + '+(j%4)+'/16':''}${on.has(j)?' · plays '+({0.5:'the first half',0.25:'the first quarter'}[(p.gate||{})[j]]||'all')+' of the piece · ⇧-click: half, a quarter, all':''}"></button>`).join('')}</div>
    <canvas class="mxosw"></canvas><div class="mxsax">${Array.from({length:n},(_,j)=>`<span style="--f:${fit[j]!=null?Math.max(0,Math.min(1,(fit[j]-0.5)*2)).toFixed(2):0}" title="${fit[j]!=null?`fits this bar's harmony ${Math.round(fit[j]*100)}%`:''}">${j+1}</span>`).join('')}</div><i></i>${prBands(id,p,live)}</div>`
    :`<div class="mxwave trwave" data-mxwave="${id}" tabindex="0" aria-label="${esc(label(id))} waveform" title="Cmd/Ctrl-drag to add a loop section${p.cut?.length?' · drag a section by its numbered tab to move it in the song (⌥← ⌥→ nudge the picked one)':''}"><canvas></canvas><i></i><span class="trtip" hidden></span>${TR.zoomButtons}</div>`;
   return `${open}<div class="trh">${name}${sm}<span class="trgroup trpick">${die}${audition}${history}</span>${src}${rate}<div class="trbars">${os?cycle:TR.barsText(p)}</div>
    <span class="trgroup">${TR.num(id,'st')}${TR.num(id,'ct')}</span><span class="trgroup">${mix}</span>${more}${shut}</div>
    ${!os?sectionsHTML(id,p):''}${part}${TR.actions(id)}${TR.dock(id)}</div>${spliceHTML(id)}${BLEND.cpHTML(id)}${bestHTML(id)}${find}`;
  };
  // the bar, one row: Layers · what the parts are fitted to · dealing and judging · the mix's name menu · export. The mix's
  // effects are the Mix bus row at the foot of the tracks; the export's options open with ⇩ Ableton…
  L.innerHTML=`<div class="mx"><div class="mxtop">
    <button id="mxlayersbtn" class="${lyS().open?'on':''}" title="your favorite track parts (the heart on a track keeps one): put one in, tag, rename">Layers${lyS().list&&lyS().list.length?` <span class="sub">${lyS().list.length}</span>`:''}</button>
    <span class="mxgrp"><button id="mxplay" class="${MX.on?'on':''}">${MX.on?'■ stop':'▶ play'}</button>
    <label>tempo <input id="mxbpm" type="number" min="50" max="200" step="0.1" value="${MX.bpm}" style="width:64px" aria-label="Tempo" title="Drag up or right for more; hold Shift for fine adjustment. Click to type. Tempo updates on release."> bpm</label>
    <label>key <select id="mxkey"><option value="">auto${!MX.key&&I.key?` (${I.key})`:''}</option>${KEYS.map(k=>`<option ${MX.key===k?'selected':''}>${k}</option>`).join('')}</select></label>
    <label title="the Master Groove, the feel the parts are warped to: it starts on the highest track whose song has a groove; none leaves every part its own feel, straight puts every hit on the grid, or pick a track to follow">groove <select id="mxgroove" aria-label="Master Groove">${grooveOpts(I)}</select></label></span>
    <span class="mxgrp"><button id="mxall" title="a new part in every unlocked slot, chosen to fit together">${TR.DIE} all</button><button id="mxfavonly" class="${MX.favOnly?'on':''}" aria-pressed="${!!MX.favOnly}" title="${MX.favOnly?'favorites only is on: every die deals from your favorites alone (click to deal from the whole library again)':'favorites only: every die deals from your favorites alone: samples you hearted in the library, track parts you kept in Layers, and their songs'}">♥ favorites</button>
    <span class="mxrate"><button id="mxup" title="this combination works: teaches the recommendations">👍</button><button id="mxdown" title="this doesn't work: teaches the recommendations, and deals a new one">👎</button></span>
    <span class="mxfit" title="harmony fit: how well the pitched parts' notes agree, bar by bar, after shifting to the key (100% = the same notes)">${fit==null?'':`fits <b style="color:${fit>=0.8?'var(--ok,#8fc98f)':fit>=0.65?'var(--acc)':'#d96c6c'}">${Math.round(fit*100)}%</b>`}</span></span>
    ${mxFileHTML()}
    <button id="mxexport" title="a Live set of this mashup: its layout and effects, then where to save it">⇩ Ableton…</button></div>
   ${MX.ask?`<div class="mxask">The ${MX.snaps.length===1?'snapshot':MX.snaps.length+' snapshots'} above came with “${esc(MX.snapsOf)}”. Save “${esc(MX.ask)}” <button id="mxdropsn">without them</button> <button id="mxkeepsn">with them</button> <button id="mxaskno">cancel</button></div>`:''}
   ${BLEND.stripHTML()}
   <div class="mxlisthead">${TR.viewSwitch()}</div>
   ${MX.order.map(row).join('')}
   ${busHTML()}
   ${MX.order.length<MAXT?`<div class="mxadd"><select id="mxaddrole">${ROLES.map(x=>`<option value="${x}">${ICON[x]} ${x==='oneshot'?'one-shot':x==='vox'?'vocal one-shot':x==='rack'?'drum rack':x==='skip'?'Step Slicer':x}</option>`).join('')}</select><button id="mxadd" title="another track (up to ${MAXT}): a second vocal, two drum layers, a pad under the keys…">＋ add slot</button>${MX.beats===undefined?(rkBeatsLoad(),''):(MX.beats||[]).length?`<select id="mxaddbeat" aria-label="A drum rack from a saved beat" title="a drum rack track playing a beat you saved: its pads and its pattern"><option value="">drum rack from a saved beat…</option>${MX.beats.map(g=>`<optgroup label="${esc(g.kit_name||'A kit')} · ${g.samples.length} pads">${g.beats.map(b=>`<option value="${esc(b.name)}">${esc(b.name)}</option>`).join('')}</optgroup>`).join('')}</select>`:''}</div>`:''}
   <div class="sub" style="margin-top:10px"><span id="mxrated">${ratedTxt()}</span> · stems follow the tempo and the Master Groove, pitched parts follow the key</div>
   <details class="mxsongs" id="mxsongs" ${MX.showSongs?'open':''}><summary>${MX.n==null?'':MX.n+' '}songs prepared for Mashup</summary>${songsHTML()}</details></div>`;
  const dt=$('mxsongs');if(dt)dt.ontoggle=async()=>{MX.showSongs=dt.open;if(dt.open){await refreshSongs();const el=dt.querySelector('.mxsl2');if(el)el.outerHTML=songsHTML();const sm=dt.querySelector('summary');if(sm)sm.textContent=`${MX.n} songs prepared for Mashup`}};
  markSave();mxMeter();waves();TR.eqPaint();skipWaves();restoreFocus();keepPr();if(MX.on&&!phRaf)phRaf=requestAnimationFrame(playheads);if(MX.find&&$('mxq')){const q=$('mxq');q.focus();q.setSelectionRange(q.value.length,q.value.length)}
  if(ren&&$('mxname')){const n=$('mxname');n.focus();n.setSelectionRange(ren[0],ren[1])}}
 // the mix's name menu (as Live's title bar and File menu): the name, a dot while there are unsaved changes, and a menu
 // of what is done to the mix as a whole. The menu is in the page while shut (hidden), so ⌘S and the save state work.
 // New, Clear all slots and Delete ask “sure?” first; the menu stays open between the two clicks.
 const mxAsk=k=>!!MX[k]&&Date.now()-MX[k]<4000;
 function mxFileHTML(){
  const nm=(MX.name||'').trim(),open=!!MX.fileMenu&&!MX._renaming,saved=!!(MX.opened&&(MX.saved||[]).some(m=>m.name===MX.opened)),d=dirty();
  const item=(id,label,o={})=>`<button id="${id}" type="button" role="menuitem" class="${o.cls||''}" ${o.off?'disabled':''} title="${o.title||''}"><span>${label}</span>${o.key?`<kbd>${o.key}</kbd>`:''}</button>`;
  const head=MX._renaming?`<input id="mxname" class="mxfilein" placeholder="name this mix" value="${esc(MX.name||'')}" aria-label="Mix name" title="Enter: keep it · Esc: leave it" autocomplete="off" spellcheck="false">`
   :`<button id="mxfile" class="mxfilebtn${d?' dirty':''}" aria-haspopup="menu" aria-expanded="${open}" title="this mix${saved?` (“${esc(MX.opened)}”)`:''}: save, rename, open, new…"><span class="mxfilenm${nm?'':' none'}">${esc(nm||'untitled mix')}</span><span class="mxfiledot" title="unsaved changes" ${d?'':'hidden'}>●</span><span class="mxfilev">▾</span></button>`;
  return `<span class="mxfile">${head}<div class="mxfilemenu" role="menu" aria-label="Mix" ${open?'':'hidden'}>
   ${item('mxsave','Save',{key:'⌘S'})}${item('mxrename','Rename…',{title:'the name this mix is saved under'})}${item('mxload','Open…',{key:'⌘O',title:'open a saved mix: search them, versions grouped, newest edit first'})}<hr>
   ${item('mxnew',mxAsk('_new')?'sure?':'New',{cls:mxAsk('_new')?'ask':'',title:"start a new mashup: an empty slate to build up track by track (what's saved stays saved)"})}${item('mxrevert','Revert to saved',{off:!saved,title:saved?`back to “${esc(MX.opened)}” as it was last saved: drops the changes made since`:'nothing saved to go back to'})}${item('mxclear',mxAsk('_clr')?'sure?':'Clear all slots',{cls:mxAsk('_clr')?'ask':'',title:'a clean slate: empties every slot (locked ones too) and the snapshot strip. Saved combinations are not touched'})}<hr>
   ${item('mxdelsaved',mxAsk('_del')?'sure?':saved?`Delete “${esc(MX.opened)}”`:'Delete',{cls:mxAsk('_del')?'ask':'',off:!saved,title:saved?`delete the saved combination “${esc(MX.opened)}” (the mixer keeps what's in it)`:'nothing saved to delete'})}</div></span>`}
 // a click outside the menu, or Esc, shuts it
 document.addEventListener('pointerdown',e=>{if(!MX.fileMenu||!e.target.closest||e.target.closest('.mxfile'))return;MX.fileMenu=false;const m=document.querySelector('.mxfilemenu');if(m)m.hidden=true;$('mxfile')?.setAttribute('aria-expanded','false')},true);
 window.addEventListener('keydown',e=>{if(st.tab!=='M'||!MX.fileMenu)return;
  if(e.key==='Escape'){e.preventDefault();e.stopImmediatePropagation();MX.fileMenu=false;draw();$('mxfile')?.focus();return}
  if((e.key==='ArrowDown'||e.key==='ArrowUp')&&e.target.closest?.('.mxfile')){e.preventDefault();const B=[...document.querySelectorAll('.mxfilemenu button:not(:disabled)')],i=B.indexOf(document.activeElement);B[(i+(e.key==='ArrowDown'?1:-1)+B.length)%B.length]?.focus()}},true);
 // ⌘O opens a saved mix (the opener under the name)
 window.addEventListener('keydown',e=>{if(st.tab!=='M'||!(e.metaKey||e.ctrlKey)||e.key.toLowerCase()!=='o'||e.shiftKey||e.altKey)return;e.preventDefault();e.stopImmediatePropagation();MX.fileMenu=false;if($('mxopen'))mxoClose();else{draw();mxoOpen()}},true);
 // the Mix bus: the mix's own processing as a row at the foot of the tracks, as Live's Main track: FX on / off where a
 // track has S and M, a line saying how it is set, and its ▸ FX dock with the Glue, Master, Reverb (the return every
 // track's REVERB send feeds) and Spatial FX cards, made as a track's cards are
 function busHTML(){
  const open=!!MX.busOpen,fx=MX.fx!==false,rv=MX.reverb||{},br=window.BREATH?!!BREATH.config(MX.breath).on:false;
  const say=`Glue <b data-busgr="glue">${MX.glue.on?'on':'off'}</b> · Master <b data-busgr="master">${MX.mast.on?'on':'off'}</b> · Reverb ${esc(rv.type||'')} ${(+rv.decay||0).toFixed(1)} s · Modulate ${br?'on':'off'}`;
  const card=(dev,on,body)=>`<div class="trdev${on?'':' mxoff'}" data-dev="${dev}">${body}</div>`;
  const sw=(id,label,on,title)=>`<button type="button" class="trtoggle" id="${id}" aria-pressed="${on}" title="${title}">${label}</button>`;
  const dock=open?`<section class="trdock trdock-fx" id="mxbusdock" aria-label="Mix bus effects"><div class="trfxrail"><div class="trfxgroup"><div class="trcards">
   ${card('glue',MX.glue.on,sw('mxglue','Glue',MX.glue.on,'Glue on / off: light compression on Drums, Tops and drum racks together (FX on / off leaves it as it is)')+`<span class="mxbusnote">Drums, Tops and racks together</span><span class="mxbusgr">reduction <output id="mxglgr"></output></span>`)}
   ${card('master',MX.mast.on,sw('mxmaster','Master',MX.mast.on,'Master on / off: a light mastering chain on the output (trims the low and high ends, compression and limiting)')+`<span class="mxbusnote">EQ and two compressors on the output</span><span class="mxbusgr">reduction <output id="mxgr"></output></span>`)}
   ${card('reverb',fx,`<b>Reverb</b><span class="mxbusnote">every track's send</span><label class="mxbusf">type <select id="mxrvtype" title="the mixer's reverb: every track's REVERB send goes to it, unless the track's Reverb card picks its own room, decay or pre-delay; a type brings its own decay">${Object.keys(BLEND.REVERBS).map(k=>`<option ${k===rv.type?'selected':''}>${k}</option>`).join('')}</select></label><label class="mxbusf">decay <input type="range" id="mxrvdecay" min="0.3" max="6" step="0.1" value="${rv.decay}" title="decay time"><output>${(+rv.decay||0).toFixed(1)} s</output></label>`)}
   ${window.BREATH?card('modulate',br,`<b>Spatial FX</b>${BREATH.topHTML()}`):''}
  </div></div></div></section>`:'';
  return `<div class="trk mxbus${open?' mxbusopen':''}" aria-label="Mix bus"><div class="trh"><div class="trname">Mix bus</div>
   <span class="trgroup trsm"><button id="mxfx" class="tbtn${fx?' on':''}" aria-pressed="${fx}" title="every track's EQ, delay, reverb and harmonics on / off at once (your settings are kept)">FX ${fx?'on':'off'}</button></span>
   <div class="trsrc sub mxbussum">${open?"all tracks' EQ, delay, reverb and harmonics":say}</div>
   <button type="button" class="tbtn mxbusfx${open?' on':''}" id="mxbusfx" aria-expanded="${open}" aria-controls="mxbusdock" title="the mix's effects: Glue, Master, the Reverb every track sends to, Spatial FX">${open?'▾':'▸'} FX</button></div>${dock}</div>`}
 // ⇩ Ableton…: the Live set's options in the Samples export's own modal, with their ?, then the save-as flow. The choices
 // stay on MX. Rows that don't apply are hidden: pitch areas without areas, drum racks without a rack, bars each with
 // scenes or the strip.
 const exAreas=()=>MX.order.some(id=>MX.slots[id]&&(MX.slots[id].pr||[]).length)||(MX.snaps||[]).some(sn=>sn&&Object.values(sn.slots||{}).some(q=>q&&(q.pr||[]).length));
 function mxExportOpen(){
  const name=(MX.name||'').trim(),areas=exAreas(),noBars=['session','strip'].includes(exLay()),o=(v,l,cur)=>`<option value="${v}" ${cur===v?'selected':''}>${l}</option>`;
  modal(`<div id="mxexmodal" class="mxexm"><h2 style="margin:0">Ableton Live set${name?` of “${esc(name)}”`:''}</h2>
   <div class="mxexgrid">
    <label for="mxexlay">layout</label><span><select id="mxexlay" title="where the clips go in the Live set: scenes puts each snapshot in a row of Session View (launch the row to recall it); arrangement lays the snapshots end to end; as the strip plays lays out the play strip on auto, its holds and blends, as one Arrangement, with each snapshot a scene too">${[['session','scenes'],['arrangement','arrangement'],['both','both'],...((MX.snaps||[]).length>1?[['strip','as the strip plays']]:[])].map(([v,l])=>o(v,l,exLay())).join('')}</select>${hq('layout')}</span>
    <label for="mxexfx">effects</label><span><select id="mxexfx" title="${MX.fx===false?'FX are off here: the set is dry':{live:'Live devices you can change, set from each track\'s first snapshot: later snapshots\' levels and mutes carry, their own effect settings don\'t (the strip layout keeps them on second tracks) · ducks are not exported',rendered:'EQ, delay and reverb rendered; reordered chains include harmonics; active ordered Spatial FX or Duck rejects explicitly; no glue or master',dry:'no effects in the set'}[exFx()]}">${[['live','effects as Live devices'],['rendered','effects rendered'],['dry','dry']].map(([v,l])=>o(v,l,exFx())).join('')}</select>${hq('fx')}</span>
    <label for="mxexpr" ${areas?'':'hidden'}>pitch areas</label><span ${areas?'':'hidden'}><select id="mxexpr" ${areas?'':'hidden'} title="pitch areas in the Live set: rendered plays them exactly as here (the clip is not processed by Live); editable writes them as the clip's Transposition envelope, which you can change in Live, shifted by Live's Complex Pro warping">${[['baked','areas rendered'],['live','areas editable']].map(([v,l])=>o(v,l,MX.exPr||'baked')).join('')}</select>${hq('areas')}</span>
    ${exHasRack()?`<label for="mxexrk">drum racks</label><span><select id="mxexrk" title="drum rack tracks in the Live set: a Drum Rack with a MIDI clip you can edit in Live, its swing in the notes or in a groove you can change; or the pattern as a rendered audio loop (the safe choice)">${[['midi','racks as Drum Racks'],['groove','racks as Drum Racks, groove editable'],['audio','racks as audio']].map(([v,l])=>o(v,l,MX.exRk||'midi')).join('')}</select>${hq('racks')}</span>`:''}
    <label for="mxexbars" ${noBars?'hidden':''}>bars each</label><span ${noBars?'hidden':''}><select id="mxexbars" ${noBars?'hidden':''} title="how long each section is in the Live set's arrangement">${[4,8,16].map(b=>o(b,b+' bars each',MX.exBars||8)).join('')}</select></span>
   </div>
   <div class="edrow"><button data-close>cancel</button><button id="mxexgo" class="pill" title="a Live set of this mashup: a track per slot, each part a looping clip at the tempo; each snapshot a scene in Session View, or laid end to end in the arrangement; muted tracks come muted · asks where to save it, starting at Mashups/&lt;its name&gt; in your Ableton samples folder">⇩ save the Live set…</button></div></div>`)}
 $('modalBody').addEventListener('change',e=>{const t=e.target;if(!t.closest?.('#mxexmodal'))return;
  if(t.id==='mxexbars')MX.exBars=+t.value;else if(t.id==='mxexpr')MX.exPr=t.value;else if(t.id==='mxexrk')MX.exRk=t.value;
  else if(t.id==='mxexlay'){MX.exLay=t.value;mxExportOpen()}else if(t.id==='mxexfx'){MX.exFx=t.value;mxExportOpen()}});
 $('modalBody').addEventListener('click',e=>{const b=e.target.closest?.('#mxexgo');if(b&&!b.disabled)mxExport(b)});
 const mxExReopen=()=>{if($('mxexmodal'))mxExportOpen()};
 async function mxExport(t){BLEND.keep();const now=BLEND.snapNow(),secs=(MX.snaps||[]).length?MX.snaps.map((sn,k)=>({label:BLEND.LETTERS[k],...(BLEND.nameOf(sn)?{name:BLEND.nameOf(sn)}:{}),order:sn.order,roles:sn.roles,slots:sn.slots,duck:sn.duck||MX.duck||{}})):[{label:MX.name||'Mashup',order:now.order,roles:now.roles,slots:Object.fromEntries(Object.entries(now.slots||{}).map(([id,p])=>[id,p&&MX.slots[id]&&MX.slots[id].solo?Object.assign({},p,{solo:true}):p])),duck:MX.duck||{}}];  // (solo isn't saved with a mix: sent as it is now)
  const name=(MX.name||'').trim()||`Mashup ${new Date().toISOString().slice(0,10)}`;let exTo=null;
  t.disabled=true;t.textContent='where to save…';  // (said at once: the dialog is another window, and may open behind this one)
  try{const w=await api('api/stems/exportas',{name});if(w.to==null){mxExReopen();return}exTo=w.to}catch(err){toast('export: '+err.message);mxExReopen();return}  // (the Mac's save dialog, at the usual place and name: Enter keeps them)
  t.disabled=true;t.textContent='exporting…';
  try{const r=await api('api/stems/export',{name,bpm:MX.bpm,key:MX.key||(MX.info&&MX.info.key)||null,groove:MX.groove||'',sections:secs,bars:MX.exBars||8,layout:exLay(),...(exLay()==='strip'?{hold:MX.autoHold||8,trans:MX.trans||[]}:{}),areas:MX.exPr||'baked',effects:MX.fx!==false?exFx():'dry',reverb:MX.reverb||null,glue:MX.glue.on!==false,master:MX.mast.on!==false,racks:['audio','groove'].includes(MX.exRk)?MX.exRk:'midi',breath:BREATH.exportCfg(MX),nums:(renum(),MX.num),names:Object.fromEntries(Object.entries(MX.names||{}).filter(([id])=>MX.order.includes(id)||(MX.snaps||[]).some(sn=>(sn.order||[]).includes(id)))),to:exTo||undefined});
   if($('mxexmodal'))$('modal').hidden=true;
   {const done=new Set();secs.forEach(sc=>Object.entries(sc.slots||{}).forEach(([id,p])=>{const k=has(p)&&dwKey(id,p);if(k&&!done.has(k)){done.add(k);out('exported',id,null,p)}}))}
   toast(`Live set → ${exTo?exTo:`${r.dest}/${r.als}`} · ${r.tracks} tracks, ${r.layout==='strip'&&r.strip?`the strip's run in the arrangement: ${r.sections} snapshots held ${r.strip.hold} bars each, ${r.strip.transitions} transition${r.strip.transitions===1?'':'s'}, ${r.strip.bars} bars in all${r.strip.note?` (${r.strip.note})`:''}, and ${r.scenes} scene${r.scenes>1?'s':''} in Session View`:r.layout==='arrangement'?`${r.sections} section${r.sections>1?'s':''} of ${r.bars} bars`:`${r.scenes} scene${r.scenes>1?'s':''} in Session View${r.layout==='both'?' and the arrangement':''}`}, ${exFxSaid(r.effects)}${r.areas?` · ${r.areas} pitch area${r.areas>1?'s':''} ${r.areas_as==='live'?'as clip envelopes':'rendered in'}`:''}${exRkSaid(r.racks)}`);if(exTo){const folder=exTo.replace(/\/[^/]*$/,''),tt=document.getElementById('toast');  // (saved somewhere else: offer to make that the usual place)
    tt.insertAdjacentHTML('beforeend',' <button id="mxexroot" title="from now on mashups are saved in this folder, each in a folder of its own">always save mashups in this folder</button>');clearTimeout(toast.t);toast.t=setTimeout(()=>{tt.hidden=true},15000);
    document.getElementById('mxexroot').onclick=async()=>{try{const x=await api('api/stems/exportroot',{folder});toast('mashups are saved in '+x.root+' from now on')}catch(err){toast('couldn’t set the folder: '+err.message)}}}}catch(err){toast('export failed: '+err.message);mxExReopen();return}draw()}
 const L=$('list');
 let pressedButton=null;
 L.addEventListener('pointerdown',e=>{pressedButton=e.target.closest('button')});
 {let sd=null;const beat=(box,x,L)=>{const r=box.getBoundingClientRect();return Math.max(0,Math.min(L-4,Math.floor((x-r.left)/r.width*L/4)*4))};
  L.addEventListener('pointerdown',e=>{if(st.tab!=='M'||e.button!==0||!e.target.closest)return;const box=e.target.closest('[data-mxpcstrip]');if(!box)return;
   const id=box.dataset.mxpcstrip,p=MX.slots[id];if(!p||!prOK(id,p))return;const band=e.target.closest('[data-mxpcband]');
   if(band&&!e.shiftKey){e.preventDefault();const x=(p.pr||[])[+band.dataset.mxpcband.split(':')[1]];if(x)prOpen(id,x[0],x[1]);return}
   if(!e.shiftKey)return;e.preventDefault();const Ln=prLen(id,p),s0=beat(box,e.clientX,Ln);sd={id,box,L:Ln,s0,s1:s0,ptr:e.pointerId}});
  window.addEventListener('pointermove',e=>{if(!sd||e.pointerId!==sd.ptr)return;if(!sd.box.isConnected){const nb=document.querySelector(`[data-mxpcstrip="${CSS.escape(sd.id)}"]`);if(nb)sd.box=nb}
   sd.s1=beat(sd.box,e.clientX,sd.L);const a=Math.min(sd.s0,sd.s1),b=Math.max(sd.s0,sd.s1)+4;let sel=sd.box.querySelector('.mxprsel');if(!sel){sel=document.createElement('em');sel.className='mxprsel';sd.box.appendChild(sel)}
   sel.style.left=(a/sd.L*100)+'%';sel.style.width=((b-a)/sd.L*100)+'%';sel.textContent=barTxt(a,b)});
  const end=e=>{if(!sd||e.pointerId!==sd.ptr)return;const d=sd;sd=null;d.box.querySelectorAll('.mxprsel').forEach(x=>x.remove());if(e.type!=='pointerup')return;
   prOpen(d.id,Math.min(d.s0,d.s1),Math.min(d.L,Math.max(d.s0,d.s1)+4))};
  window.addEventListener('pointerup',end);window.addEventListener('pointercancel',end)}
 L.addEventListener('click',async e=>{if(st.tab!=='M')return;let t=e.target.closest('button');
  // the mixer may redraw between the press and the release of a click (a part finished loading): the button under the
  // pointer was replaced, and the browser hands the click to the container instead. Take the button that's there now.
  if(!t&&e.detail&&pressedButton&&!pressedButton.isConnected){
   const replacement=document.elementFromPoint(e.clientX,e.clientY)?.closest('button');
   if(replacement&&L.contains(replacement)&&replacement.id===pressedButton.id&&
      Object.entries(pressedButton.dataset).every(([key,value])=>replacement.dataset[key]===value))t=replacement;
  }
  if(!t||t.disabled)return;const ds=t.dataset;
  if(MX._prDragged&&ds.mxstep)return;  // (a Shift-drag across the steps chose an area: its last click is not a step's)
  if(t.id==='mxplay'){play(!MX.on);return}if(t.id==='mxall'){await rollAll();return}
  if(t.id==='mxfavonly'){MX.favOnly=!MX.favOnly;try{localStorage.setItem('dcMxFavOnly',MX.favOnly?'1':'0')}catch(e){}MX.pre={};draw();prefetchSoon();toast(MX.favOnly?'favorites only: the dice deals from your favorites':'the dice deals from the whole library again');return}
  if(t.id==='mxadd'){const id='s'+Date.now().toString(36);MX.order.push(id);MX.roles[id]=$('mxaddrole').value;save();draw();await roll(id);if(!MX.on)play(true);return}
  if(ds.mxrm||ds.mxshut){const id=ds.mxrm||ds.mxshut,at=MX.order.indexOf(id),focused=document.activeElement?.closest('[data-mxrow]')?.dataset.mxrow===id;retire(id);delete MX.slots[id];delete MX.roles[id];if(MX.names)delete MX.names[id];MX.order=MX.order.filter(x=>x!==id);
   if(TR.selected===id){const next=MX.order.slice(at).find(x=>has(MX.slots[x]))||MX.order.slice(0,at).reverse().find(x=>has(MX.slots[x]));TR.selected=null;if(next){TR.select(next);if(focused)document.querySelector(`[data-mxrow="${CSS.escape(next)}"] .trname`)?.focus({preventScroll:true})}}
   if(MX.find&&MX.find.stem===id)MX.find=null;await sync();return}
  if(t.id==='mxfile'){MX.fileMenu=!MX.fileMenu;draw();if(MX.fileMenu)document.querySelector('.mxfilemenu button:not(:disabled)')?.focus();return}
  if(t.id==='mxrename'){MX.fileMenu=false;MX._renaming=true;MX._renameWas=MX.name||'';draw();const n=$('mxname');if(n){n.focus();n.select()}return}
  if(t.id==='mxbusfx'){MX.busOpen=!MX.busOpen;draw();return}
  if(t.id==='mxmaster'){MX.mast.on=!MX.mast.on;BLEND.mxRoute(MX);save();draw();return}
  if(t.id==='mxglue'){MX.glue.on=!MX.glue.on;MX.bus?.g?.set(MX.glue.on);save();draw();return}
  if(t.id==='mxfx'){MX.fx=MX.fx===false;MX.order.forEach(id=>{if(MX.slots[id]){initHarm(id);apply(id)}});save();draw();return}
  if(ds.mxeqon){const p=MX.slots[ds.mxeqon];p.eqOn=p.eqOn===false;apply(ds.mxeqon);save();draw();return}
  if(ds.mxrevon){const p=MX.slots[ds.mxrevon];p.revOn=p.revOn===false;apply(ds.mxrevon);save();draw();return}
  if(ds.mxhist){const [id,d]=ds.mxhist.split(':');hgo(id,+d);return}
  if(ds.mxdlyon){const p=MX.slots[ds.mxdlyon];p.dlyOn=p.dlyOn===false;apply(ds.mxdlyon);save();draw();return}
  if(ds.mxclean){  // Other, Vocals: off -> Clean -> Clean+ -> off (the part's cond, as a bass's Even: rendered again)
   const id=ds.mxclean,p=MX.slots[id];if(!p||!CLEANED.has(role(id)))return;
   if(p._cleaning)return;  // (still rendering the last click: a second one would skip a setting unseen)
   const c=((p.cond||0)+1)%3;if(c)p.cond=c;else delete p.cond;
   const entry=MX.hist[id]?.[MX.hpos[id]];
   if(sameHistoryPart(entry,snap(id,p)))entry.cond=p.cond;
   p._cleaning=true;save();markSave();draw();  // the switch says so while the part is rendered again (a couple of seconds the first time)
   try{await sync()}finally{delete p._cleaning;draw()}return;
  }
  if(ds.mxtune){  // Vocals: Tune on / off (its Strength and Glide kept; the part's tune, as Clean's cond: rendered again)
   const id=ds.mxtune,p=MX.slots[id];if(!p||role(id)!=='vocals'||p._tuning)return;
   if(!p.tune)p.tune={amt:1,spd:0};else if(TR.tuneOn(p))p.tune.off=true;else{delete p.tune.off;if(!(p.tune.amt>0))p.tune.amt=1}
   const entry=MX.hist[id]?.[MX.hpos[id]];
   if(sameHistoryPart(entry,snap(id,p)))entry.tune={...p.tune};
   p._tuning=true;save();markSave();draw();  // (the first time for a song its singing is tracked: several seconds)
   try{await sync()}finally{delete p._tuning;draw()}return;
  }
  if(ds.mxwob){  // Other: Warble on / off (its Length and Amount kept), played live: nothing rendered again
   const id=ds.mxwob,p=MX.slots[id];if(!p||role(id)!=='other')return;
   p.wob={...BLEND.wobOf(p),on:!BLEND.wobOf(p).on};apply(id);save();markSave();draw();return;
  }
  if(ds.mxeven){
   const id=ds.mxeven,p=MX.slots[id];
   if(p.cond)delete p.cond;else p.cond=1;
   const entry=MX.hist[id]?.[MX.hpos[id]];
   if(sameHistoryPart(entry,snap(id,p)))entry.cond=p.cond;
   save();markSave();await sync();return;
  }
  if(t.id==='mxclear'){const ns=(MX.snaps||[]).length;  // a clean slate: the snapshot strip goes too (it used to stay, and tag along into the next combination)
   if(ns&&!(MX._clr&&Date.now()-MX._clr<4000)){MX._clr=Date.now();draw();toast(`this also clears ${ns===1?'the snapshot':'the '+ns+' snapshots'}: click “sure?” to clear all`);setTimeout(()=>{if(MX._clr&&Date.now()-MX._clr>=3900){MX._clr=0;draw()}},4000);return}  // (kept on MX: a redraw between the two clicks mustn't forget the first)
   MX._clr=0;MX.fileMenu=false;MX.order.forEach(id=>out('removed',id,{by:'clear'}));clearAll();save();draw();return}
  // a new mashup: a clean slate (asking first if there is unsaved work or a strip of snapshots), left empty
  if(t.id==='mxnew'){const lose=dirty(),ns=(MX.snaps||[]).length;
   if((lose||ns)&&!(MX._new&&Date.now()-MX._new<4000)){MX._new=Date.now();draw();toast(`${lose?'unsaved changes will be lost':'this clears the snapshots'}: click “sure?” to start a new mashup`);setTimeout(()=>{if(MX._new&&Date.now()-MX._new>=3900){MX._new=0;draw()}},4000);return}
   MX._new=0;MX.fileMenu=false;MX.order.forEach(id=>out('removed',id,{by:'new'}));clearAll();save();draw();return}  // empty: you build it up (a dealt combination was a mess to start from)
  if(ds.mxalt){const id=ds.mxalt,p=MX.slots[id],sv=state(),key=JSON.stringify([p.track,p.n,role(id),p.off||0,p.ct||0,sv.bpm,sv.key,Object.entries(sv.slots).filter(([x])=>x!==id)]);  // (the takes are ranked against the key and the other tracks: asked again when they change)
   if(!p._alts||p._altk!==key){try{p._alts=(await api('api/stems/alts',{state:state(),slot:id})).alts;p._altk=key}catch(err){toast('mashup: '+err.message);return}}
   const A=p._alts||[];if(A.length<2){toast('no other good stretch of this in the song');return}
   const k=(Math.max(0,A.findIndex(a=>a.bar0===p.bar0))+1)%A.length,nx=A[k];out('replaced',id,{by:'alt'});p.bar0=nx.bar0;p.k=(nx.k||1)*TR.speedOf(p);if(nx.why)p.why=nx.why;
   delete p._hkRequest;p.cond=CLEANED.has(role(id))?p.cond:nx.cond;p.alt=[k+1,A.length];delete p.legacyLoop;delete p._viewKey;delete p._repeatPiece;delete p._sectionPick;p.cut=null;p.xf=0;delete p.pr;if(MX.pr&&MX.pr.id===id)MX.pr=null;p.since=performance.now();p.harm=null;delete p.hup;hpush(id);await sync();return}  // (a take is a loop of the song: a splice goes, as when you move the loop; the cents stay: the same song, the same tuning)
  if(ds.mxdel){const s=ds.mxdel;if(MX.slots[s]&&MX.slots[s].since&&(performance.now()-MX.slots[s].since)/1000<20)ev('remove',s);out('removed',s);retire(s);delete MX.slots[s];await sync();return}
  if(ds.mxprx){TR.collapse();return}
  if(ds.tredit){const [id,mode]=ds.tredit.split(':');TR.select(id,mode,true);return}
  if(ds.mxprsuggest){if(MX.pr)MX.pr.suggest=!MX.pr.suggest;draw();return}
  if(ds.mxprmore){if(MX.pr)MX.pr.more=!MX.pr.more;draw();return}
  if(ds.mxprpick!=null){prApply(+ds.mxprpick);return}  // (a chord: whole semitones, its cents back to 0)
  if(ds.mxprfree){if(document.querySelector('[data-mxprn]'))prFree();return}
  if(ds.mxprclr){prApply(0);MX.pr=null;draw();return}
  if(ds.mxprnudge){const [w,d]=ds.mxprnudge.split(':');prNudge(w,+d);return}
  if(ds.mxfindx){MX.find=null;draw();return}
  if(ds.mxbestx){MX.best=null;draw();return}
  if(ds.mxsame){const p=MX.slots[ds.mxsame];if(p&&p.sample){MX.find=null;await bestLoad(ds.mxsame,p.sample)}return}
  if(ds.mxbest){if(MX.best&&MX.best.id===ds.mxbest){MX.best=null;draw();return}MX.find=null;await bestLoad(ds.mxbest);return}
  if(ds.mxbestpick){const [id,k]=ds.mxbestpick.split(':'),p=MX.best&&MX.best.parts[+k];if(!p)return;await roll(id,false,p.sample||p.track,'best',{list:MX.best.imp??null,rank:+k});if(!MX.on)play(true);return}
  if(ds.mxfav){await lyFav(ds.mxfav,t);return}
  if(ds.mxnope){await lyNope(ds.mxnope);return}
  if(t.id==='mxlayersbtn'){lyOpen();return}
  if(ds.mxsection){const [id,i]=ds.mxsection.split(':');repeatSection(id,+i);return}
  if(ds.mxrepeat){const p=MX.slots[ds.mxrepeat];repeatSection(ds.mxrepeat,p?._sectionPick??0);return}
  if(ds.mxfollow){followSections(ds.mxfollow);return}
  if(ds.mxsplice){MX.splice=MX.splice===ds.mxsplice?null:ds.mxsplice;draw();return}
  if(ds.mxpcadd){const p=MX.slots[ds.mxpcadd],cut=cutOf(p),last=cut.filter(c=>c[0]!=null).pop();cut.push([Math.min((p.bars||9999)-1,last[0]+last[1]),1]);await setCut(ds.mxpcadd,cut);return}
  if(ds.mxpcrest){const cut=cutOf(MX.slots[ds.mxpcrest]);cut.push([null,1]);await setCut(ds.mxpcrest,cut);return}
  if(ds.mxpcrev){const [id,i]=ds.mxpcrev.split(':'),cut=cutOf(MX.slots[id]);cut[+i][2]=cut[+i][2]?0:1;await setCut(id,cut);return}
  if(ds.mxpcx){const [id,i]=ds.mxpcx.split(':'),cut=cutOf(MX.slots[id]);cut.splice(+i,1);await setCut(id,cut);return}
  if(ds.mxpcup){const [id,i]=ds.mxpcup.split(':'),cut=cutOf(MX.slots[id]);if(+i>0){[cut[+i-1],cut[+i]]=[cut[+i],cut[+i-1]];await setCut(id,cut)}return}
  if(ds.mxpcoff){const id=ds.mxpcoff,p=MX.slots[id],c=cutOf(p)[0];await setLoop(id,Math.floor(c[0]*2)/2,Math.max(1,Math.round(cutTotal(cutOf(p))/(p.k||1))));return}
  // a stem part becomes a one-shot: the same audio, played where you place it in a cycle (so it can leave gaps), with a
  // one-shot's trim, fades and warp. It starts as one hit at the top of a cycle twice its length: once, then a rest.
  if(ds.mxshot){const id=ds.mxshot,p=MX.slots[id],R=role(id);if(!p||p.track==null||isOS(id))return;
   if(!(MX.hist[id]||[]).length)hpush(id);
   const n=p.n||4,cyc=[1,2,4,8,16].find(c=>c>=2*n)||16,semis=TR.semis(p.semis||0,p);
   stopSrc(id);
   MX.roles[id]='oneshot';
   MX.slots[id]={stem:'oneshot',sample:['stem',p.track,R,p.bar0,n,p.k||1,semis,p.cond||0,p.legacyLoop?1:0,...(cutKey(p)||TR.tuneOn(p)?[cutKey(p)]:[]),...(TR.tuneOn(p)?[TR.tuneKey(p,MX.key||MX.info?.key)]:[])].join(':'),artist:p.artist,title:p.title,
    sub:`${TR.name(R).toLowerCase()} · bars ${p.bar0+1}–${p.bar0+TR.srcBars(n,p.k||1)}`,dur:+(n*barLenM()).toFixed(2),n:cyc,steps:[0],every:1,off:0,ct:0,
    back:p.back||undefined,db:p.db,mute:p.mute,solo:p.solo,...BLEND.fxFields(p),eq:p.eq,dly:p.dly,dt:p.dt,fb:p.fb,eqOn:p.eqOn,dlyOn:p.dlyOn,rev:p.rev,revOn:p.revOn,_c:p._c,since:performance.now()};  // (backwards: the one-shot's own ◀ reverse, the whole piece)
   apply(id);hpush(id);await sync();markSave();
   toast(`${TR.name(R)} is a one-shot now: it plays once every ${cyc} bars · click steps to place it, Shape to trim it · ↶ brings the loop back${p.pr&&p.pr.length?' · its pitch areas are not carried over yet':''}`);return}
  if(ds.mxfind){if(MX.find&&MX.find.stem===ds.mxfind){MX.find=null;draw();return}MX.find={stem:ds.mxfind,q:''};await refreshSongs();draw();return}  // (songs still being prepared show up as they finish)
  if(ds.mxdup){const id=ds.mxdup,p=MX.slots[id];if(!has(p))return;if(MX.order.length>=MAXT){toast(`the mashup is full (${MAXT} tracks)`);return}
   const nid='s'+Date.now().toString(36),q={};Object.keys(p).forEach(k=>{if(k[0]!=='_')q[k]=Array.isArray(p[k])?p[k].slice():p[k]});  // everything but its audio chain; the decoded audio is shared
   if(q.pads)q.pads=p.pads.map((x,j)=>Object.assign(rackPads(p)[j],{_buf:x._buf,_bk:x._bk,_tk:x._tk,_tkk:x._tkk}));if(q.loops)q.loops=p.loops.map((x,j)=>Object.assign(skipLoops(p)[j],{_buf:x._buf,_bk:x._bk}));q.lock=false;q.solo=false;q.since=performance.now();q._key=p._key;q._hc=p._hc;q._legacyHc=p._legacyHc;q._playingLoop=p._playingLoop;MX.slots[nid]=q;MX.roles[nid]=role(id);MX.order.splice(MX.order.indexOf(id)+1,0,nid);if((MX.duck||{})[id])MX.duck[nid]=Object.assign({},MX.duck[id]);
   {const b=MX.breath;if(b&&typeof b==='object'&&b.v===2&&b.tracks&&b.tracks[id])b.tracks[nid]=JSON.parse(JSON.stringify(b.tracks[id]))}  // its Spatial FX knobs too (kept for the whole mix by track id, so they don't come with the slot)
   q._loading=!!p._loading;q._request=p._request;q._wkey=p._wkey;q._warpRequest=p._warpRequest;
   hpush(nid);if(MX.on){if(isOS(nid)){chain(nid);apply(nid)}else startSrc(nid)}
   save();draw();toast('duplicated: change the copy from here');
   if(q._loading||q.err)await sync();
   else if(isOS(nid))await refreshShot(nid);
   return}
  if(ds.mxtrimopen){TR.select(ds.mxtrimopen,'shape',true);return}
  if(ds.mxpropen){TR.select(ds.mxpropen,'pitch',true);return}
  if(ds.mxtrimall){const p=MX.slots[ds.mxtrimall];p.trim=null;save();draw();refreshShot(ds.mxtrimall);return}
  if(ds.mxhk){
   const id=ds.mxhk,p=MX.slots[id];if(!p?.buf)return;
   const os=isOS(id),kind=(p._hkRequest?.kind||BLEND.harmKind(p))==='oct'?'drive':'oct';
   const request=p._hkRequest={kind};
   const audio=()=>os?osPlay(p):{buf:p.buf};
   await acceptAudio(audio,()=>kind,()=>MX.slots[id]===p&&p._hkRequest===request,hc=>{
    delete p._hkRequest;
    if(kind==='oct')p.hk='oct';else delete p.hk;
    p._hc=hc;
    const previous=MX.hist[id]?.[MX.hpos[id]];
    if(sameHistoryPart(previous,snap(id,p)))previous.hk=p.hk;
    apply(id);save();markSave();draw();
   });
   return;
  }
  if(ds.mxharm){const p=MX.slots[ds.mxharm];p.harm=!BLEND.harmAmt(p);apply(ds.mxharm);save();draw();return}
  if(ds.mxnudge){const [id,w,d]=ds.mxnudge.split(':'),p=MX.slots[id],D=p.buf?p.buf.duration:1,t=osTrim(p).slice(),stp=(e.shiftKey?0.001:0.005)/D;
   t[+w]=Math.max(0,Math.min(1,t[+w]+(+d)*stp));if(t[1]-t[0]<0.004/D)return;p.trim=t;save();refreshShot(id);osTrimDraw(id,p);const box=document.querySelector(`[data-mxwave="${id}"]`);if(box)osWave(id,p,box);return}
  if(ds.mxstep){const [id,k]=ds.mxstep.split(':'),p=MX.slots[id],st2=new Set(p.steps||[]);
   if(e.shiftKey){const g=p.gate||(p.gate={}),cur=g[+k]||1;st2.add(+k);if(cur===1)g[+k]=0.5;else if(cur===0.5)g[+k]=0.25;else delete g[+k]}
   else if(st2.has(+k)){st2.delete(+k);if(p.gate)delete p.gate[+k]}else st2.add(+k);
   p.steps=[...st2].sort((a,b)=>a-b);save();markSave();draw();refits();return}
  if(ds.mxhold){const p=MX.slots[ds.mxhold];p.hold=!p.hold;p._next=null;save();markSave();draw();refits();return}
  if(ds.mxback){const id=ds.mxback,p=MX.slots[id];p.back=!p.back;if(!p.back)delete p.back;if(!isOS(id)){hpush(id);if(MX.on&&p._s)startSrc(id)}save();markSave();draw();return}  // (a stem loop: again from where it is, the other way)
  if(ds.mxshear){const id=ds.mxshear,p=MX.slots[id];if(p&&p.buf){AC.resume();BLEND.out(MX,AC);const c=chain(id);apply(id);const s=AC.createBufferSource();s.buffer=TR.faded(p.buf,p);s.connect(c.in);s.start(AC.currentTime+0.01)}return}  // the loop once, as it plays
  if(ds.mxaud){const p=MX.slots[ds.mxaud];if(p&&p.buf){AC.resume();BLEND.out(MX,AC);if(!p._c){chain(ds.mxaud);apply(ds.mxaud)}osLive.add(osHit(ds.mxaud,p,AC.currentTime+0.01))}return}
  if(ds.mxospick){const [id,i]=ds.mxospick.split(':');MX.find=null;await roll(id,false,S[+i][F_.path]);if(!MX.on)play(true);return}
  if(ds.mxput){const [k,tid]=ds.mxput.split(':'),ids=MX.order.filter(id=>role(id)===k);  // an empty slot of that kind, else an unlocked one, else a new slot
   let id=ids.find(x=>!MX.slots[x])||ids.find(x=>!MX.slots[x].lock);
   if(!id){if(MX.order.length>=MAXT){toast(`every ${k} slot is locked and the mixer is full`);return}id='s'+Date.now().toString(36);MX.order.push(id);MX.roles[id]=k}
   await roll(id,false,+tid);if(!MX.on)play(true);return}
  if(ds.mxsong){const [s,tid]=ds.mxsong.split(':');MX.find=null;await roll(s,false,+tid,'find');if(!MX.on)play(true);return}
  if(t.id==='mxsave'||t.id==='mxkeepsn'||t.id==='mxdropsn'){BLEND.keep();if($('mxname'))MX.name=$('mxname').value;MX.fileMenu=false;MX._renaming=false;const name=(MX.name||'').trim()||`Mix ${new Date().toLocaleString()}`;
   if(MX._saving)return;
   // a strip that came with another saved combination doesn't silently become part of this one
   if(t.id==='mxsave'&&(MX.snaps||[]).length&&MX.snapsOf&&MX.snapsOf!==name){MX.ask=name;draw();return}
   MX._saving=true;markSave();
   // never silently replace a saved mix: another one of this name, or this one saved again elsewhere since it was opened
   await refreshSaved();const row=(MX.saved||[]).find(m=>m.name===name);
   const clash=!row?null:name!==MX.opened?`A mix called “${name}” is saved already. Replace it with this one?`
    :MX.openedAt&&row.updated_at&&row.updated_at!==MX.openedAt?`“${name}” was saved again elsewhere (another window?) since you opened it. Replace that with this one?`:null;
   if(clash&&!confirm(clash)){MX._saving=false;draw();return}
   if(t.id==='mxdropsn'){MX.snaps=[];MX.trans=[];MX.snapSel=null}
   MX.ask=null;MX.name=name;MX.snapsOf=(MX.snaps||[]).length?name:null;
   const J=save(),savedSig=sig();
   if(!J){MX._saving=false;draw();toast('not saved: the mix could not be written out');return}
   const mix=JSON.parse(J);
   try{
    // expected: the version just checked ('': none yet); the server answers 409 {conflict} if it changed since
    const body={name,mix,expected:row?row.updated_at||'':'',state:state(),outs:MX.order.filter(id=>has(MX.slots[id])).map(id=>(heard(),oRec('saved',id,MX.slots[id])))};
    let r=await api('api/stems/save',body);
    if(r.conflict){if(!confirm(`“${name}” was just saved elsewhere (another window?). Replace that with this one?`)){toast(`not saved (your combination is still here)`);return}
     delete body.expected;r=await api('api/stems/save',body)}
    MX.rated=r.rated;MX.savedSig=savedSig;save();await refreshSaved();
    setOpened(name,r.updated_at||((MX.saved||[]).find(m=>m.name===name)||{}).updated_at);toast(`saved “${name}”`);
   }catch(err){toast('not saved: '+err.message+' (your combination is still here: try again)')}
   finally{MX._saving=false;draw()}
   return}
  if(t.id==='mxaskno'){MX.ask=null;draw();return}
  if(t.id==='mxexport'){mxExportOpen();return}
  if(t.id==='mxload'){MX.fileMenu=false;draw();if($('mxopen'))mxoClose();else mxoOpen();return}
  if(t.id==='mxrevert'){MX.fileMenu=false;draw();await refreshSaved();const m=(MX.saved||[]).find(x=>x.name===MX.opened);if(!m){toast('no saved copy of this one');return}await openSaved(m);toast(`back to “${m.name}” as saved`);return}
  if(t.id==='mxdelsaved'){const nm=MX.opened;if(!nm)return;
   if(!(MX._del&&Date.now()-MX._del<4000)){MX._del=Date.now();draw();toast(`click “sure?” to delete the saved “${nm}” (the mixer keeps what's in it)`);setTimeout(()=>{if(MX._del&&Date.now()-MX._del>=3900){MX._del=0;draw()}},4000);return}
   MX._del=0;try{await api('api/stems/delete',{name:nm})}catch(err){toast('not deleted: '+err.message);draw();return}
   MX.fileMenu=false;await refreshSaved();toast(`deleted “${nm}”`);if(MX.name===nm)MX.name='';setOpened(null);MX.savedSig=null;save();draw();return}
  if(t.id==='mxup'){MX.order.forEach(id=>out('rated_mix',id,{value:1}));ev('like');toast('👍 noted: more like this');return}
  if(t.id==='mxdown'){MX.order.forEach(id=>out('rated_mix',id,{value:-1}));ev('dislike');MX.order.forEach(s=>{if(MX.slots[s])MX.slots[s].since=null});await rollAll('down');return}
  if(ds.mxroll){await roll(ds.mxroll);if(!MX.on)play(true);return}
  if(ds.mxalign){const id=ds.mxalign,p=MX.slots[id];if(p){if(p.alignOff)delete p.alignOff;else{p.alignOff=true;p.align=null;p._alignKey=null}if(MX.on&&p._s)startSrc(id);save();markSave();draw();alignAll()}return}
  if(ds.mxlock){const p=MX.slots[ds.mxlock];p.lock=!p.lock;out(p.lock?'locked':'unlocked',ds.mxlock);if(p.lock)ev('lock',ds.mxlock);save();draw();return}
  if(ds.mxsolo){heard();const p=MX.slots[ds.mxsolo],on=!p.solo;if(on&&!e.metaKey&&!e.ctrlKey)MX.order.forEach(s=>{if(MX.slots[s])MX.slots[s].solo=false});p.solo=on;MX.order.forEach(apply);draw();refits();return}
  if(ds.mxmute){heard();const p=MX.slots[ds.mxmute];p.mute=!p.mute;MX.order.forEach(apply);save();draw();refits();return}});
 // a track's source (artist — title): click shows the samples cut from that song in the Samples tab; ⌥-click its file
 L.addEventListener('click',async e=>{if(st.tab!=='M'||!e.target.closest)return;const el=e.target.closest('[data-mxsrcgo]');if(!el)return;
  const id=el.dataset.mxsrcgo,p=MX.slots[id];if(!p)return;let tid=p.track;
  if(tid==null&&p.sample){if(String(p.sample).startsWith('stem:'))tid=+p.sample.split(':')[1];else{const i=S.findIndex(s=>s[F_.path]===p.sample);if(i>=0)tid=S[i][F_.tid]}}
  if(tid==null){toast('its song isn’t in the library');return}
  if(e.altKey){try{await api('api/stems/source',{track:tid});toast('the song’s file is shown in Finder')}catch(err){toast(err.message)}return}
  if(!S.some(s=>String(s[F_.tid])===String(tid))){toast('no samples were cut from this song · ⌥-click shows its file in Finder');return}
  showTracks([tid],{label:`${p.artist||''} — ${p.title||''}`})});
 L.addEventListener('input',e=>{if(st.tab!=='M')return;const t=e.target,ds=t.dataset;
  if(ds.mxprn!=null){if(MX.pr)MX.pr.free=t.value;return}if(ds.mxprc!=null){if(MX.pr)MX.pr.freeCt=t.value;return}  // (kept: the menu is redrawn under you while other tracks load)
  if(t.id==='mxq'){MX.find.q=t.value;draw();return}if(t.id==='mxname'){MX.name=t.value;return}
  if(ds.mxdb){MX.slots[ds.mxdb].db=+t.value;apply(ds.mxdb);t.title=dbv(+t.value)+' · double-click for 0 dB'}
  else if(ds.mxfade){const [id,w]=ds.mxfade.split(':'),p=MX.slots[id];p[w]=+t.value;t.nextElementSibling.textContent=t.value+' ms';osTrimDraw(id,p)}
  else if(ds.mxpcxf){t.nextElementSibling.textContent=t.value+' ms';const p=MX.slots[ds.mxpcxf];if(p){p._xfLive=+t.value;spliceDraw(ds.mxpcxf)}}
  else if(t.id==='mxrvdecay'){t.parentNode.querySelector('output').textContent=(+t.value).toFixed(1)+' s'}markSave()});
 L.addEventListener('keydown',e=>{if(st.tab!=='M'||e.key!=='Enter'||!e.target.dataset||e.target.dataset.mxprn==null&&e.target.dataset.mxprc==null)return;e.preventDefault();prFree()});
 // renaming the mix in the bar: Enter or leaving the field keeps the name, Esc puts the last one back
 const renameEnd=keep=>{if(!MX._renaming)return;const n=$('mxname');if(keep&&n)MX.name=n.value.trim();else if(!keep)MX.name=MX._renameWas||'';MX._renaming=false;draw();markSave();$('mxfile')?.focus()};
 L.addEventListener('keydown',e=>{if(st.tab!=='M'||e.target.id!=='mxname')return;if(e.key==='Enter'){e.preventDefault();renameEnd(true)}else if(e.key==='Escape'){e.preventDefault();e.stopPropagation();renameEnd(false)}});
 L.addEventListener('focusout',e=>{if(e.target.id==='mxname'&&e.target.isConnected&&MX._renaming)setTimeout(()=>{if(document.activeElement?.id!=='mxname')renameEnd(true)},0)});
 // Keep the native number input (typing and arrow keys); dragging commits once, rather than rendering on every pixel.
 let tempoDrag=null;
 {
  L.addEventListener('pointerdown',e=>{if(e.target.id!=='mxbpm'||e.button!==0)return;
   tempoDrag={el:e.target,ptr:e.pointerId,x:e.clientX,y:e.clientY,raw:+e.target.value,start:e.target.value,far:0,moved:false};
   L.setPointerCapture(e.pointerId)});
  window.addEventListener('pointermove',e=>{const d=tempoDrag;if(!d||e.pointerId!==d.ptr)return;if(!d.el.isConnected)d.el=$('mxbpm');if(!d.el){tempoDrag=null;return}
   const delta=d.y-e.clientY+e.clientX-d.x;d.x=e.clientX;d.y=e.clientY;d.far+=Math.abs(delta);if(d.far<3)return;
   e.preventDefault();d.moved=true;d.raw=Math.max(50,Math.min(200,d.raw+delta/(e.shiftKey?30:3)));
   d.value=String(Math.round(d.raw*(e.shiftKey?10:1))/(e.shiftKey?10:1));d.el.value=d.value});
  const finish=e=>{const d=tempoDrag;if(!d||e.pointerId!==d.ptr)return;tempoDrag=null;if(!d.el.isConnected)d.el=$('mxbpm');if(!d.el)return;
   if(e.type==='pointerup'&&d.moved){d.el.value=d.value;d.el.dispatchEvent(new Event('change',{bubbles:true}))}else if(d.moved)d.el.value=d.start};
  window.addEventListener('pointerup',finish);window.addEventListener('pointercancel',finish);
  window.addEventListener('keydown',e=>{if(e.key==='Escape'&&tempoDrag){const d=tempoDrag;d.el.value=d.start;if($('mxbpm'))$('mxbpm').value=d.start;tempoDrag=null;e.preventDefault()}},true);
 }
 L.addEventListener('change',async e=>{if(st.tab!=='M')return;const t=e.target,ds=t.dataset;
  if(t.id==='mxbpm'){if(tempoDrag)return;MX.bpm=Math.max(50,Math.min(200,+t.value||100));const was=MX.on;if(was)play(false);await sync();MX.order.forEach(apply);if(was)play(true);return}
  if(t.id==='mxkey'){MX.key=t.value;await sync();return}
  if(t.id==='mxgroove'){MX.groove=t.value;await sync();return}
  if(t.id==='mxexbars'){MX.exBars=+t.value;return}
  if(t.id==='mxexlay'){MX.exLay=t.value;draw();return}
  if(t.id==='mxexpr'){MX.exPr=t.value;return}
  if(t.id==='mxexfx'){MX.exFx=t.value;draw();return}
  if(t.id==='mxexrk'){MX.exRk=t.value;return}
  if(t.id==='mxrvtype'){BLEND.out(MX,AC);BLEND.setReverb(MX,t.value);save();draw();return}        // a type brings its own decay
  if(t.id==='mxrvdecay'){BLEND.out(MX,AC);BLEND.setReverb(MX,MX.reverb.type,+t.value);save();markSave();return}  // (on release: the room is rebuilt)
  if(ds.mxrole){const id=ds.mxrole,old=MX.slots[id];if(MX.roles[id]===t.value)return;out('replaced',id,{by:'role'});stopSrc(id);MX.roles[id]=t.value;  // a new role: a new part of that kind, the slot's mix settings stay
   if(old)MX.slots[id]={db:old.db,mute:old.mute,solo:old.solo,...BLEND.fxFields(old),eq:old.eq,dly:old.dly,dt:old.dt,fb:old.fb,eqOn:old.eqOn,dlyOn:old.dlyOn,rev:old.rev,revOn:old.revOn,fadein:old.fadein,fadeout:old.fadeout,back:isOS(id)||old.sample?undefined:old.back,half:old.half,_c:old._c,n:old.n,_v:old._v,_viewMode:old._viewMode,_preset:old._preset,_blank:true};
   apply(id);  // reroute any echoes while the new part loads
   await roll(id,false,undefined,'role');if(MX.slots[id]&&MX.slots[id]._blank){retire(id);delete MX.slots[id];await sync()}return}
  if(ds.mxbestn){MX.bestN=+t.value;await bestLoad(ds.mxbestn,MX.best&&MX.best.song);return}
  if(ds.mxpcxf){const p=MX.slots[ds.mxpcxf];p.xf=+t.value;delete p._xfLive;await setCut(ds.mxpcxf,cutOf(p));return}
  if(ds.mxpcb||ds.mxpcl||ds.mxpcs||ds.mxpcn){const [id,i]=(ds.mxpcb||ds.mxpcl||ds.mxpcs||ds.mxpcn).split(':'),cut=cutOf(MX.slots[id]);
   if(ds.mxpcb){const v=parseFloat(t.value);if(!Number.isFinite(v))return;cut[+i][0]=v-1}else if(ds.mxpcl)cut[+i][1]=+t.value;
   else if(ds.mxpcs){cut[+i][2]=cut[+i][2]||0;cut[+i][3]=+t.value}else{cut[+i][2]=cut[+i][2]||0;cut[+i][3]=cut[+i][3]||1;cut[+i][4]=+t.value}
   await setCut(id,cut);return}
  if(ds.mxwarp){const p=MX.slots[ds.mxwarp];p.warp=+t.value;p._next=null;await sync();return}
  if(ds.mxwarpn){const p=MX.slots[ds.mxwarpn],v=+t.value;p.warp=v>0?Math.max(0.1,Math.min(32,Math.round(v*100)/100)):0;p._next=null;await sync();return}
  if(ds.mxfade){save();return}
  if(ds.mxevery){MX.slots[ds.mxevery].every=+t.value;save();draw();refits();return}
  if(ds.mxlen&&isOS(ds.mxlen)){const p=MX.slots[ds.mxlen];p.n=+t.value;p.steps=(p.steps||[]).filter(k=>k<p.n*16);p.fit=null;p._next=null;
   if(p.pr){p.pr=TR.prClean(p.pr,p.n*16);if(!p.pr.length)delete p.pr}if(MX.pr&&MX.pr.id===ds.mxlen)MX.pr=null;save();draw();
   refits();return}  // how it fits each bar of the new cycle (and the others, now that its hits moved)
  save()});
 L.addEventListener('keydown',e=>{if(st.tab!=='M'||e.target.id!=='mxq')return;if(e.key==='Enter'){const b=document.querySelector('.mxfind [data-mxsong]');if(b)b.click()}else if(e.key==='Escape'){MX.find=null;draw()}e.stopPropagation()});
 {let dr=null;const fr=(c,e)=>Math.max(0,Math.min(1,(e.clientX-c.getBoundingClientRect().left)/c.clientWidth));
  const edge=(c,p,f)=>{const [a,b]=osTrim(p),px=9/c.clientWidth,da=Math.abs(f-a),db=Math.abs(f-b);return da<=px&&da<=db?'a':db<=px?'b':null};  // which edge of the piece is under the pointer (within 9 px)
  L.addEventListener('mousedown',e=>{const c=e.target.closest&&e.target.closest('canvas[data-mxtrim]');if(!c||st.tab!=='M')return;e.preventDefault();const id=c.dataset.mxtrim,p=MX.slots[id];if(!p||!p.buf)return;
   const f=fr(c,e),[a,b]=osTrim(p),g=edge(c,p,f);  // on an edge (the whole sample's ends too): that edge moves, the other stays
   dr={c,id,p,anchor:g==='a'?b:g==='b'?a:f,moved:false,last:f,cur:g==='a'?a:g==='b'?b:f}});
  // the pointer says what a drag will do: ↔ on an edge (it moves that edge), a cross elsewhere (it draws a new piece)
  L.addEventListener('mousemove',e=>{if(dr||st.tab!=='M')return;const c=e.target.closest&&e.target.closest('canvas[data-mxtrim]'),p=c&&MX.slots[c.dataset.mxtrim];if(p)c.style.cursor=edge(c,p,fr(c,e))?'ew-resize':'crosshair'});
  // (a redraw under the drag, a render landing, replaces the canvas: the drag goes on on the new one. Measured on the old,
  // detached one, the pointer was at x/0, and the piece jumped to the sample's end or vanished)
  window.addEventListener('mousemove',e=>{if(!dr)return;if(!dr.c.isConnected){const big=dr.c.classList.contains('big'),nc=[...document.querySelectorAll(`canvas[data-mxtrim="${CSS.escape(dr.id)}"]`)].find(x=>x.classList.contains('big')===big);if(!nc)return;dr.c=nc}
   if(!dr.c.clientWidth)return;const raw=fr(dr.c,e);dr.cur=Math.max(0,Math.min(1,dr.cur+(raw-dr.last)*(e.shiftKey?0.1:1)));dr.last=raw;const f=dr.cur;  // shift: ten times finer
   dr.moved=true;dr.p.trim=[Math.min(dr.anchor,f),Math.max(dr.anchor,f)];osTrimDraw(dr.id,dr.p);const box=document.querySelector(`[data-mxwave="${dr.id}"]`);if(box)osWave(dr.id,dr.p,box)});
  window.addEventListener('mouseup',()=>{if(!dr)return;const {id,p,moved}=dr;dr=null;if(!moved)return;  // a plain click changes nothing (and mustn't redraw: a double-click needs the same canvas twice)
   if(!p.trim||p.trim[1]-p.trim[0]<0.01||(p.trim[0]<0.005&&p.trim[1]>0.995))p.trim=null;save();draw();refreshShot(id)});
  L.addEventListener('dblclick',e=>{const c=e.target.closest&&e.target.closest('canvas[data-mxtrim]');if(!c||st.tab!=='M')return;const p=MX.slots[c.dataset.mxtrim];if(p){p.trim=null;save();draw();refreshShot(c.dataset.mxtrim)}})}
 L.addEventListener('dblclick',e=>{if(st.tab!=='M')return;const t=e.target,ds=t.dataset||{};if(ds.mxdb){MX.slots[ds.mxdb].db=0;t.value=0;t.title=dbv(0)+' · double-click for 0 dB';apply(ds.mxdb)}
  save();markSave()});

 // ---------------------------------------------------------------- drum rack tracks
 // A rack track holds pads: library drum hits, each with its own steps on the track's cycle, played as they are (never
 // shifted to the key) through the track's one chain, with the sketchpad drum lane's features (swing, humanize, flams,
 // velocity, takes, tune, trim, decay, choke groups). The server's fitting never sees a rack (state() leaves it out);
 // stems.rack_loop renders it for the Live export exactly as rkPlan plays it here.
 // A rack slot: {stem:'rack', pads:[pad…] (up to RK_MAX), n: 1|2|4 bars a cycle, every: 1|2|4 (it plays every n-th
 //   time round), swing?: 0..0.6 of a 16th (every other 16th that much late), human?: 0..1 (up to ±12 ms and ±15%
 //   strength a hit), seed?: humanize's seed (an integer: the same feel every time round and in the export; 1 when
 //   missing), tall?: true when the lane is shown a row a pad (a view setting), artist, title (where the kit is from),
 //   and the usual mix fields: db, mute, lock, solo, eq, dly, dt, fb, eqOn, dlyOn, rev, revOn}
 // A pad: {sample: a library path, name: "Artist — Title", kind: kick|snare|clap|hat|shaker|cymbal|tom|perc,
 //   label?: your name for it (shown in place of the kind; the pad's name when it is exported), steps: [16ths from
 //   the cycle's start], vel?: {step: 0..1, only where not full}, flam?: [steps with a grace hit 20 ms before],
 //   db, mute, tune?: semitones (tape: pitch and length together), start?, end?: seconds into the sample (a trim; a
 //   loop's slices are this), decay?: seconds to -40 dB, choke?: 1..3 (pads in a group cut each other off),
 //   takes?: [library paths] (round robin: other hits of the drum, in turn with the pad's own), order?: 'shuffle'
 //   (else in turn), seed?: the shuffle's seed, pins?: {step: take number, 1 = the pad's own sample}}
 // Optional fields are left out when not set (rackPads), so a rack saved before they existed reads and compares the same.
 const SKP=window.CRATE;  // (the sketchpad drum lane's helpers: takes, the sample picture, the kit finder)
 const RK_MAX=16,RK_KINDS=['kick','snare','clap','hat','shaker','cymbal','tom','perc'];
 const rkSet=(o,k,v)=>{if(v!=null&&v!==''&&v!==0&&v!==false&&!(Array.isArray(v)&&!v.length)&&!(typeof v==='object'&&!Array.isArray(v)&&!Object.keys(v).length))o[k]=v;return o};
 function rackPads(p){return p&&Array.isArray(p.pads)?p.pads.map(x=>{const o={sample:x.sample,name:x.name||'',kind:x.kind||'perc',steps:(x.steps||[]).slice(),vel:x.vel&&Object.keys(x.vel).length?{...x.vel}:undefined,db:x.db||0,mute:!!x.mute};
   rkSet(o,'label',x.label);rkSet(o,'flam',x.flam&&x.flam.slice());rkSet(o,'tune',x.tune);rkSet(o,'start',x.start);rkSet(o,'end',x.end);rkSet(o,'decay',x.decay);rkSet(o,'choke',x.choke);
   if(rkSet(o,'takes',x.takes&&x.takes.slice()).takes){rkSet(o,'pins',x.pins&&Object.fromEntries(Object.entries(x.pins).filter(([,v])=>v)));if(x.order==='shuffle')o.order='shuffle';rkSet(o,'seed',x.seed)}return o}):undefined}
 const rkKind=sub=>{const t=(sub||'').toLowerCase();return /^kick/.test(t)?'kick':/^snare/.test(t)?'snare':/rim|clap/.test(t)?'clap':/hat/.test(t)?'hat':/ride|crash|cymbal/.test(t)?'cymbal':/shaker|tamb/.test(t)?'shaker':/tom/.test(t)?'tom':'perc'};
 const rkCol=k=>`var(--K-${RK_KINDS.includes(k)?k:'perc'})`,rkLab=x=>x.label||x.kind||'perc',rkSort=pads=>pads.sort((a,b)=>RK_KINDS.indexOf(a.kind)-RK_KINDS.indexOf(b.kind));
 // a pad's first pattern, by what it is (the sketchpad's drum lane starts the same way), over n bars
 function rkStarter(kind,n){const one=kind==='kick'?[[0,1],[8,0.75],[10,1]]:kind==='snare'?[[4,1],[12,1]]:kind==='clap'?[[4,0.8],[12,0.8]]:kind==='hat'?[0,2,4,6,8,10,12,14].map(k=>[k,k%4?0.5:0.8])
   :kind==='shaker'?Array.from({length:16},(_,k)=>[k,k%2?0.3:0.5]):kind==='tom'?[[14,0.7]]:kind==='cymbal'?[[0,0.8]]:[[6,0.6]];
  const steps=[],vel={};for(let b=0;b<n;b++){if(kind==='cymbal'&&b)break;one.forEach(([k,v])=>{steps.push(b*16+k);if(v<0.9)vel[b*16+k]=v})}return {steps,vel}}
 let rkPool=null;
 const rkPoolNow=()=>{if(!rkPool||rkPool.n!==S.length||rkPool.d!==TASTE.disliked.size){const list=S.map((s,i)=>i).filter(i=>S[i][F_.cat]==='Percussion'&&S[i][F_.kind]==='oneshot'&&!TASTE.disliked.has(S[i][F_.path]));
   rkPool={n:S.length,d:TASTE.disliked.size,list,at:new Map(list.map(i=>[S[i][F_.path],i])),loops:S.map((s,i)=>i).filter(i=>S[i][F_.cat]==='Percussion'&&S[i][F_.kind]==='loop'&&!TASTE.disliked.has(S[i][F_.path]))}}return rkPool};
 const rkHits=()=>rkPoolNow().list,rkAt=()=>rkPoolNow().at,rkName=i=>`${S[i][F_.artist]||''} — ${S[i][F_.title]||''}`;
 // a new pad has no steps: you place them (✨ starter in Edit writes a pattern from the pad types)
 const rkPad=i=>({sample:S[i][F_.path],name:rkName(i),kind:rkKind(S[i][F_.sub]),db:0,mute:false,_new:1,steps:[],vel:{}});  // (_new: it starts on the hit once loaded)
 // the kit recommender (drumkit.complete, the drum lane's "complete the kit"): hits of these kinds that sound as if
 // recorded with these paths -> {kind: [library index, best first]} ({} when it can't say)
 async function rkSuggest(paths,kinds,per=6){try{const r=await api('api/drumkit',{paths,kinds,per}),at=rkAt(),out={};(r.missing||[]).forEach(m=>{out[m.kind]=m.picks.map(q=>at.get(q.path)).filter(i=>i!=null)});return out}catch(e){return {}}}
 // a kit from one song's drum hits: a kick, a snare (or a clap), a hat where it has one, and up to three more kinds
 function rkDeal(avoid,rnd=Math.random,only=null){const by=new Map();rkHits().forEach(i=>{const t=S[i][F_.tid];if(only&&!only.has(t))return;if(!by.has(t))by.set(t,[]);by.get(t).push(i)});
  const kinds=L=>new Set(L.map(i=>rkKind(S[i][F_.sub])));
  let ok=[...by.entries()].filter(([t,L])=>{const k=kinds(L);return k.has('kick')&&(k.has('snare')||k.has('clap'))});
  if(!ok.length)ok=[...by.entries()].filter(([t,L])=>kinds(L).size>=2);if(!ok.length)ok=[...by.entries()];if(!ok.length)return null;
  let pool=ok.filter(([t])=>!avoid.includes(t));if(!pool.length)pool=ok;
  const hat=pool.filter(([t,L])=>kinds(L).has('hat'));if(hat.length&&rnd()<0.75)pool=hat;
  const [tid,L]=pool[Math.floor(rnd()*pool.length)],have=kinds(L),want=[];
  if(have.has('kick'))want.push('kick');want.push(have.has('snare')?'snare':'clap');if(have.has('hat'))want.push('hat');
  RK_KINDS.forEach(k=>{if(want.length<6&&have.has(k)&&!want.includes(k))want.push(k)});
  const hits=want.filter(k=>have.has(k)).map(k=>{const c=L.filter(i=>rkKind(S[i][F_.sub])===k).sort((a,b)=>S[b][F_.q]-S[a][F_.q]).slice(0,3);return c[Math.floor(rnd()*c.length)]});
  return {tid,hits}}
 // the core of a kit a song's hits leave out (a kick, a snare or clap, a hat): the recommender's picks, recorded alike
 async function rkComplete(pads,n,rnd=Math.random){const have=new Set(pads.map(x=>x.kind)),want=['kick',have.has('clap')?null:'snare','hat'].filter(k=>k&&!have.has(k));
  if(!want.length||!pads.length||pads.length>=RK_MAX)return [];const sug=await rkSuggest(pads.map(x=>x.sample),want,6),in_=new Set(pads.map(x=>x.sample));
  return want.map(k=>{const c=(sug[k]||[]).filter(i=>!in_.has(S[i][F_.path])).slice(0,3);return c.length?rkPad(c[Math.floor(rnd()*c.length)]):null}).filter(Boolean)}
 // the die swaps the sounds, never your beats: every pad you placed hits on comes back as a pad of the same kind with
 // the same steps (their strengths, flams, name, choke group and level), playing the new kit's drum of that kind, else
 // the kit recommender's, else any hit of that kind in the library, else its own. The kit's other pads come empty.
 async function rkKeepPlaced(pads,placed,rnd=Math.random){if(!placed.length)return pads;const free=pads.slice(),out=[],need=[];
  placed.forEach(w=>{const j=free.findIndex(x=>x.kind===w.kind);if(j>=0)out.push([w,free.splice(j,1)[0]]);else need.push(w)});
  if(need.length){const in_=new Set(pads.map(x=>x.sample)),sug=await rkSuggest(pads.map(x=>x.sample),[...new Set(need.map(w=>w.kind))],6);
   need.forEach(w=>{let c=(sug[w.kind]||[]).filter(i=>!in_.has(S[i][F_.path])).slice(0,3);if(!c.length)c=rkHits().filter(i=>rkKind(S[i][F_.sub])===w.kind&&!in_.has(S[i][F_.path]));
    const x=c.length?rkPad(c[Math.floor(rnd()*c.length)]):{...w,steps:[],vel:{}};in_.add(x.sample);out.push([w,x])})}
  out.forEach(([w,x])=>{x.steps=w.steps.slice();x.vel={...(w.vel||{})};x.db=w.db||0;x.mute=!!w.mute;rkSet(x,'flam',w.flam&&w.flam.slice());rkSet(x,'label',w.label);rkSet(x,'choke',w.choke)});
  return [...out.map(o=>o[1]),...free].slice(0,RK_MAX)}
 // favorites only, for a drum rack's die (the rest is the server's: stems.fav_songs): the songs of the samples you
 // hearted in the library and of the track parts kept in Layers
 function favTids(){const t=new Set(),paths=new Set(FAV.keys());(lyS().list||[]).forEach(x=>{const p=x.part||{};if(p.track!=null)t.add(+p.track);(p.loops||[]).forEach(l=>{if(l.track!=null)t.add(+l.track)});if(p.sample)paths.add(p.sample);(p.pads||[]).forEach(q=>{if(q.sample)paths.add(q.sample)})});
  S.forEach(s=>{if(paths.has(s[F_.path])&&s[F_.tid]!=null)t.add(s[F_.tid])});return t}
 async function rackRoll(id,quiet,via){const old=MX.slots[id];if(old&&old.lock&&via!=='role')return;
  const rec=MX.recent[id]||(MX.recent[id]=[]),n=old&&[1,2,4].includes(old.n)?old.n:1,fav=!!MX.favOnly&&favTids(),deal=rkDeal(rec.slice(-20),Math.random,fav||null);
  if(fav&&!deal){if(!quiet)toast(fav.size?'favorites only: none of your favorite songs has drum hits for a rack':favMiss(id,0));return 'fav'}  // (the rack keeps its kit)
  const keep=old?{db:old.db,mute:old.mute,solo:old.solo,...BLEND.fxFields(old),eq:old.eq,dly:old.dly,dt:old.dt,fb:old.fb,eqOn:old.eqOn,dlyOn:old.dlyOn,rev:old.rev,revOn:old.revOn,_c:old._c,every:old.every,swing:old.swing,human:old.human,seed:old.seed,tall:old.tall,wide:old.wide}:{db:-2};
  let pads=[],artist='',title='';
  if(deal){pads=deal.hits.map(i=>rkPad(i,n));if(!fav)pads.push(...await rkComplete(pads,n));  // (favorites only: the song's own hits, nothing added from elsewhere)
   pads=await rkKeepPlaced(pads,((old&&old.pads)||[]).filter(x=>(x.steps||[]).length));rkSort(pads);
   artist=S[deal.hits[0]][F_.artist]||'';title=S[deal.hits[0]][F_.title]||'';rec.push(deal.tid);if(rec.length>80)rec.splice(0,rec.length-80);try{localStorage.setItem('dcStemsRecent',JSON.stringify(MX.recent))}catch(e){}}
  else if(!quiet)toast('no drum hits in the library yet: an empty rack (add pads with Edit)');
  MX.slots[id]=Object.assign(keep,{stem:'rack',pads,n,every:keep.every||1,artist,title,since:performance.now(),_next:null});
  if(!deal)MX.rkOpen=id;hpush(id);await sync()}
 async function syncRack(id,p,current){const owns=()=>current()&&MX.slots[id]===p;p.err=null;let moved=false;
  if(p.pads.some(x=>!x._buf||x._bk!==x.sample||(x._tkk||'')!==(x.takes||[]).join('|'))){p._loading=true;const el=document.querySelector(`[data-mxrow="${id}"] .mxsrc .sub`);if(el)el.textContent='loading…'}
  await Promise.all(p.pads.map(async x=>{
   if(!(x._buf&&x._bk===x.sample)){const want=x.sample;try{const b=await decode(url(want));if(owns()&&x.sample===want){x._buf=b;x._bk=want;delete x._err}}catch(e){x._err=e.message}}
   if(x._new&&x._buf&&x._bk===x.sample){delete x._new;const a=SKP.padAttack(x._buf);if(a>0.003){x.start=+a.toFixed(4);moved=true}}  // a new pad starts on its hit, as the drum lane's do ("from 0" in its settings undoes it)
   const T=(x.takes||[]).slice(),key=T.join('|');if((x._tkk||'')===key)return;  // a pad's takes: each decoded too, from its own hit (one that fails is left out: the pad's own plays there)
   const tk=await Promise.all(T.map(async q=>{try{const buf=await decode(url(q));return {path:q,buf,start:SKP.padAttack(buf)}}catch(e){return {path:q,buf:null}}}));if(owns()&&(x.takes||[]).join('|')===key){x._tk=tk;x._tkk=key}}));
  if(owns()){p._loading=false;p._ready=true;if(p._c)apply(id);if(moved)rkChanged(id)}}
 // one hit: take w (0: the pad's own sample) from its start for its length (a take from its own hit), tape-tuned,
 // its decay or a 4 ms fade at a set end (stems._rk_voice renders the same)
 function rkHit(p,x,t,v,w){const tk=w&&x._tk&&x._tk[w-1]&&x._tk[w-1].buf?x._tk[w-1]:null,B=tk?tk.buf:x._buf;if(!B)return null;
  const src=AC.createBufferSource(),g=AC.createGain(),rate=Math.pow(2,(x.tune||0)/12),a=tk?Math.min(tk.start||0,B.duration):Math.min(x.start||0,B.duration),span=x.end?x.end-(x.start||0):B.duration-a,
   spanC=Math.max(0.005,Math.min(span,B.duration-a)),len=spanC/rate,amp=v*Math.pow(10,(x.db||0)/20);  // (start's duration is the buffer's own seconds: len is what it lasts)
  src.buffer=B;src.playbackRate.value=rate;src.connect(g);g.connect(p._c.in);g.gain.setValueAtTime(amp,t);
  if(x.decay){g.gain.setTargetAtTime(0,t+0.005,x.decay/4.6);src.start(t,a,Math.min(spanC,x.decay*1.5*rate))}
  else{if(x.end){g.gain.setValueAtTime(amp,t+Math.max(0,len-0.004));g.gain.linearRampToValueAtTime(0,t+len)}src.start(t,a,spanC)}
  src._g=g;src._t=t;src.onended=()=>osLive.delete(src);return src}
 // choke groups: a hit cuts off whatever its group still has ringing (a closed hat silences the open one)
 function rkChoke(p,grp,src,t){const m=p._ck||(p._ck={}),prev=m[grp];if(prev&&prev!==src&&prev._t<=t){try{prev._g.gain.cancelScheduledValues(t);prev._g.gain.setTargetAtTime(0,Math.max(t,AC.currentTime),0.004);prev.stop(t+0.06)}catch(e){}}m[grp]=src}
 // what plays on the rack's k-th 16th from the top: [{j: pad, dt: seconds from the step, v, w: take, grace}]. The
 // same function as stems.rack_hits: swing, seeded humanize, flams, takes in turn over rkPasses times round.
 const rkGcd=(a,b)=>b?rkGcd(b,a%b):a,rkSteps=(x,cyc)=>[...new Set(x.steps||[])].filter(s=>s>=0&&s<cyc).sort((a,b)=>a-b);
 function rkPasses(p){const cyc=16*(p.n||1);let P=1;(p.pads||[]).forEach(x=>{const nt=1+(x.takes||[]).length,act=rkSteps(x,cyc).length;if(nt<2||!act)return;const m=nt/rkGcd(act,nt);P=P*m/rkGcd(P,m);if(x.order==='shuffle')P=P*4/rkGcd(P,4)});return Math.min(P,6)}
 const rkRand=(seed,ps,j,s,salt)=>SKP.takeHash(((seed|0)*7919+ps*100003+j*1009+s*31+salt*7)>>>0)/4294967296;
 function rkPlan(p,k,st){const cyc=16*(p.n||1),c=Math.floor(k/cyc),s=k-c*cyc,ev=p.every||1;if(c%ev)return [];
  const ps=Math.floor(c/ev)%rkPasses(p),sw=+p.swing||0,hu=+p.human||0,seed=p.seed||1,out=[];
  (p.pads||[]).forEach((x,j)=>{if(x.mute)return;const steps=rkSteps(x,cyc);if(!steps.includes(s))return;let v=(x.vel||{})[s]??1;const nt=1+(x.takes||[]).length;
   const w=nt>1?SKP.takeIdx({pins:x.pins||{},order:x.order,seed:x.seed},ps*steps.length+steps.indexOf(s),s,nt):0;let dt=(s%2?sw*st:0)+((MX.info&&MX.info.groove&&MX.info.groove.prof||[])[s%16]||0)*st;
   if(hu){dt+=(2*rkRand(seed,ps,j,s,1)-1)*0.012*hu;v=Math.max(0.05,Math.min(1,v*(1+(2*rkRand(seed,ps,j,s,2)-1)*0.15*hu)))}
   if((x.flam||[]).includes(s))out.push({j,dt:dt-0.02,v:v*0.45,w,grace:true});out.push({j,dt,v,w,grace:false})});return out}
 // the rack's hits, scheduled a little ahead on the mixer's bar clock like the one-shots' (osTick calls this)
 function rackTick(now,st){MX.order.forEach(id=>{const p=MX.slots[id];if(role(id)!=='rack'||!p||!p.pads||!p.pads.length)return;
   if(!p._c){chain(id);apply(id)}let k=p._next!=null?p._next:Math.ceil((now-MX.t0)/st-1e-6);
   for(;MX.t0+k*st<now+0.25;k++){if(k<0)continue;
    rkPlan(p,k,st).forEach(h=>{const x=p.pads[h.j];if(!x||!x._buf)return;try{const t=Math.max(now,MX.t0+k*st+h.dt),src=rkHit(p,x,t,h.v,h.w);if(!src)return;osLive.add(src);if(x.choke&&!h.grace)rkChoke(p,x.choke,src,t)}catch(e){console.error('drum rack',id,e)}})}
   p._next=k})}
 function rkChanged(id,resync){const p=MX.slots[id];if(!p)return;const entry=MX.hist[id]?.[MX.hpos[id]];if(entry&&entry.pads){entry.pads=rackPads(p);['swing','human','seed','n'].forEach(k=>entry[k]=p[k])}  // (↶ ↷ keep the rack as you left it)
  save();markSave();draw();if(resync)sync()}
 // a new length: longer, the pattern comes round again (its strengths, flams and pins with it); shorter, cut
 function rkSetLen(p,n){const was=p.n||1;if(n===was)return;p.pads.forEach(x=>{const vel=x.vel||{},pins=x.pins||{},fl=new Set(x.flam||[]);
   if(n>was){const steps=[],nv={},np={},nf=[];for(let r=0;r<n/was;r++)x.steps.filter(q=>q<was*16).forEach(q=>{const k=q+r*was*16;steps.push(k);if(vel[q]!=null)nv[k]=vel[q];if(pins[q])np[k]=pins[q];if(fl.has(q))nf.push(k)});x.steps=steps.sort((u,v)=>u-v);x.vel=nv;if(x.pins)x.pins=np;if(x.flam)x.flam=nf}
   else{x.steps=x.steps.filter(q=>q<n*16);Object.keys(vel).forEach(q=>{if(+q>=n*16)delete vel[q]});Object.keys(pins).forEach(q=>{if(+q>=n*16)delete pins[q]});if(x.flam)x.flam=x.flam.filter(q=>q<n*16)}});
  p.n=n;p._next=null}
 function rackMore(id){const p=MX.slots[id],filled=has(p),item=(key,label,attrs='')=>`<button type="button" data-mx${key}="${id}" ${attrs}>${label}</button>`;
  return `<button type="button" class="tbtn" data-trmore="${id}" aria-label="Track options" aria-expanded="${TR.isOpen(id)}" title="track options">⋯</button>
      <div class="trmenu">${item('rename','Rename…')}${filled?item('lock','Keep on “all”',`aria-pressed="${!!p.lock}"`)+item('dup','Duplicate')+((MX.snaps||[]).some((s,k)=>k!==MX.snapSel)?item('cpsnap','Copy to snapshots…',`aria-expanded="${!!(BLEND.cp&&BLEND.cp.id===id)}"`):'')+item('del','Empty this track'):''}
        ${!filled&&(MX.hist[id]||[]).length?`<button type="button" data-mxhist="${id}:0">Bring back last part</button>`:''}
        <label>Plays <select data-mxrole="${id}" aria-label="What this track plays">${ROLES.map(r=>`<option value="${r}" ${r===role(id)?'selected':''}>${TR.name(r)}</option>`).join('')}</select></label>
        ${role(id)==='skip'?TR.speedMenu(id):''}${MX.order.length>1?item('rm','Remove the track'):''}</div>`}
 const rkVel=v=>v>=0.9?'':v>=0.5?' v2':' v3';
 // a step's look, in the lane and the Edit grid: on (its strength as its strength), a flam, a pin to one take
 const rkStepLook=(x,k,on)=>{if(!on)return {cls:'',attrs:''};const v=(x.vel||{})[k]??1,pin=(x.takes||[]).length&&x.pins&&x.pins[k];
  return {cls:' on'+rkVel(v)+((x.flam||[]).includes(k)?' flam':'')+(pin?' pin':''),attrs:`${v<1?` style="--v:${v}"`:''}${pin?` data-pin="${pin}"`:''}`}};
 const rkTip=(x,k,on)=>`bar ${Math.floor(k/16)+1}, beat ${Math.floor(k%16/4)+1}${k%4?' + '+(k%4)+'/16':''}${on?` · ${Math.round(((x.vel||{})[k]??1)*100)}%${(x.flam||[]).includes(k)?' · flam':''}${(x.takes||[]).length&&x.pins&&x.pins[k]?` · take ${x.pins[k]}`:''}`:''}`;
 function rackRow(id,p,{open,name,die,more,shut}){const n=p.n||1,hits=p.pads.reduce((a,x)=>a+x.steps.length,0),tall=!!p.tall&&p.pads.length>0;
  const sm=`<span class="trgroup trsm"><button class="tbtn${p.solo?' on':''}" data-mxsolo="${id}" title="solo (⌘-click to add)">S</button><button class="tbtn${p.mute?' on':''}" data-mxmute="${id}" title="mute">M</button></span>`;
  const history=`<button class="tbtn" data-mxhist="${id}:-1" title="back to the previous rack" ${(MX.hpos[id]??-1)>0?'':'disabled'}>↶</button>
    <button class="tbtn" data-mxhist="${id}:1" title="forward again" ${(MX.hpos[id]??-1)<(MX.hist[id]||[]).length-1?'':'disabled'}>↷</button>`;
  const sub=p._loading?'loading…':`${p.pads.length} pad${p.pads.length===1?'':'s'} · ${hits} hit${hits===1?'':'s'}${p.swing?` · swing ${Math.round(p.swing*100)}%`:''}`;
  const src=`<div class="mxsrc trsrc" title="${esc(p.artist||'')} — ${esc(p.title||'')} · ${sub}">${p.artist||p.title?`<b>${esc(p.artist||'')}</b> — ${esc(p.title||'')} `:''}<span class="sub">${sub}</span></div>`;
  const cycle=`<select data-rklen="${id}" title="cycle length">${[1,2,4].map(l=>`<option value="${l}" ${n===l?'selected':''}>${l} bar${l===1?'':'s'}</option>`).join('')}</select>
    <select data-rkevery="${id}" title="how often it plays">${[[1,'every time'],[2,'every 2nd'],[4,'every 4th']].map(([v,l])=>`<option value="${v}" ${(p.every||1)===v?'selected':''}>${l}</option>`).join('')}</select>`;
  const mix=`<input type="range" min="-24" max="6" step="0.5" value="${p.db||0}" data-mxdb="${id}" aria-label="Volume" title="${dbv(p.db)} · double-click for 0 dB">`;
  // the lane: a row a pad, its name at the left in its kind's color. Taller (↕), a row is big enough to click its steps
  const lane=`<div class="mxrklane${tall?' tall':''}" ${tall?'':`data-rkedit="${id}"`} style="--rows:${Math.max(1,p.pads.length)}" title="${tall?'click a step: a hit · Shift-click: softer · Alt-click: a flam · scroll: its strength · click a name to hear it':"the rack's hits, a row a pad · click to edit"}">${p.pads.length?p.pads.map((x,j)=>{const on=new Set(x.steps);
    return `<div class="mxrkr${x.mute?' muted':''}" style="--n:${n*16};--kc:${rkCol(x.kind)}"><b class="mxrkl"${tall?` data-rkplay="${id}:${j}"`:''} title="${esc(rkLab(x))} · ${esc(x.name)}">${esc(rkLab(x))}</b>${Array.from({length:n*16},(_,k)=>{const L=rkStepLook(x,k,on.has(k));
     return `<i class="${on.has(k)?L.cls.slice(1):k%16===0?'b':k%4===0?'q':''}"${L.attrs}${tall?` data-rkstep="${id}:${j}:${k}" title="${rkTip(x,k,on.has(k))}"`:''}></i>`}).join('')}</div>`}).join(''):'<span class="sub">no pads yet: Edit adds them</span>'}${p.pads.length?`<i class="mxrkph" data-rkph="${id}" style="--o:53px"></i>`:''}</div>`;
  return `${open}<div class="trh">${name}${sm}<span class="trgroup trpick">${die}${history}</span>${src}${rateHTML(id,p)}<div class="trbars">${cycle}</div>
    <span class="trgroup"><button type="button" class="tbtn trfine" data-rkedit="${id}" aria-expanded="${MX.rkOpen===id}" title="the pads and their steps, swing, takes, the kit finder">Edit</button><button type="button" class="tbtn trfine" data-rktall="${id}" aria-pressed="${!!p.tall}" title="${p.tall?'shorter: the lane back to its usual height':'taller: a row a pad, its name and its steps to click right here'}">↕</button></span><span class="trgroup">${mix}</span>${more}${shut}</div>
    ${lane}${TR.actions(id)}${TR.dock(id)}</div>${BLEND.cpHTML(id)}${rackHTML(id)}`}
 function rkSketches(){if(MX.rkSk)return;MX.rkSk=[];api('api/sketches').then(rows=>{MX.rkSk=(rows||[]).map(r=>{try{const stt=JSON.parse(r.state),l=(stt.lanes||[]).find(x=>x.type==='drums'&&(x.pads||[]).length);return l?{name:r.name,lane:l}:null}catch(e){return null}}).filter(Boolean);draw()}).catch(()=>{})}
 // Saved beats (beats.py): a rack's kit (its pads and their sounds) and its pattern under a name, to bring into any
 // rack later. MX.beats: every saved beat, grouped by kit (a kit: its pads' samples, in any order). In a rack's Edit
 // panel, Beats lists this rack's kit's first, then the kits that share the most of its pads.
 MX.rkBName={};
 const rkKitOf=p=>[...new Set((p.pads||[]).map(x=>x.sample))].sort();
 function rkBeatsLoad(){const tok=MX._bkTok=(MX._bkTok||0)+1;if(MX.beats===undefined)MX.beats=null;
  return api('api/beats/list',{}).then(r=>{if(MX._bkTok===tok){MX.beats=r.kits||[];draw()}}).catch(()=>{if(MX.beats==null)MX.beats=[]})}
 function rkBeatGroups(p){const have=new Set(rkKitOf(p));return (MX.beats||[]).map((g,i)=>({...g,i,shared:g.samples.filter(s=>have.has(s)).length,
  exact:!!have.size&&g.samples.length===have.size&&g.samples.every(s=>have.has(s))})).sort((a,b)=>(b.exact-a.exact)||(b.shared-a.shared)||(a.i-b.i))}
 // a new beat's name: the kit's name, else the rack's song, else "Beat", and the next free number
 function rkBeatDefault(p){const g=rkBeatGroups(p)[0],base=(g&&g.exact&&g.kit_name)||p.title||'Beat',taken=new Set((MX.beats||[]).flatMap(g=>g.beats.map(b=>b.name)));
  let k=1;while(taken.has(`${base} ${k}`))k++;return `${base} ${k}`}
 const rkBeatRack=p=>({pads:rackPads(p),n:p.n||1,every:p.every||1,swing:p.swing||0,human:p.human||0,seed:p.seed||undefined,artist:p.artist||'',title:p.title||''});
 // a saved beat's pads as a rack's (the whole beat: its sounds and its pattern)
 const rkBeatPads=st=>(st.pads||[]).slice(0,RK_MAX).map(d=>{const x={...d,kind:RK_KINDS.includes(d.kind)?d.kind:'perc',name:d.name||d.sample.split('/').pop(),steps:(d.steps||[]).slice(),vel:{...(d.vel||{})},db:d.db||0,mute:!!d.mute};
  ['flam','takes'].forEach(k=>{if(d[k])x[k]=d[k].slice()});if(d.pins)x.pins={...d.pins};return x});
 function rkGroove(p,st){p.n=[1,2,4].includes(st.n)?st.n:1;p.every=[1,2,4].includes(st.every)?st.every:1;p.swing=st.swing||0;p.human=st.human||0;
  p.seed=st.seed||(p.human?1+Math.floor(Math.random()*99999):undefined);p._next=null}
 // use pattern: this rack keeps its pads; each of the beat's pads gives its steps to the pad with its sample, else to
 // one of its kind (one pad each). -> what mapped and what did not
 function rkMapPattern(p,st){const src=st.pads||[],got=new Map(),done=new Set(),out={sample:0,kind:0,lost:[],silent:[]};
  [['sample',(x,d)=>x.sample===d.sample],['kind',(x,d)=>x.kind===(d.kind||'perc')]].forEach(([how,same])=>src.forEach((d,i)=>{if(done.has(i))return;
   const j=p.pads.findIndex((x,k)=>!got.has(k)&&same(x,d));if(j<0)return;got.set(j,{d,how});done.add(i);out[how]++}));
  src.forEach((d,i)=>{if(!done.has(i)&&(d.steps||[]).length)out.lost.push(d.label||d.kind||'perc')});
  p.pads.forEach((x,j)=>{const m=got.get(j);delete x.flam;delete x.pins;
   if(!m){if(x.steps.length)out.silent.push(rkLab(x));x.steps=[];x.vel={};return}
   const d=m.d;x.steps=(d.steps||[]).slice();x.vel={...(d.vel||{})};if((d.flam||[]).length)x.flam=d.flam.slice();
   if(m.how==='sample'&&d.pins&&(x.takes||[]).length)x.pins={...d.pins}});  // (a pin names a take: only kept on the same sample)
  rkGroove(p,st);return out}
 async function rkBeatGet(name){try{return await api('api/beats/get',{name})}catch(e){toast(`couldn't open “${name}”: ${e.message}`);return null}}
 // how: 'beat' (its pads and pattern in place of the rack's), 'pattern' (the rack's pads play its pattern), 'try' (the
 // beat, to hear it: keep, or back to the rack you had). Each is a step of the track's history (↶ goes back).
 async function rkBeatUse(id,name,how){const p=MX.slots[id];if(!p?.pads)return;const b=await rkBeatGet(name);if(!b||MX.slots[id]!==p)return;const st=b.state;
  hpush(id);if(how==='try'){if(!(MX.rkTry&&MX.rkTry.id===id))MX.rkTry={id,at:MX.hpos[id]??-1};MX.rkTry.name=name}else if(MX.rkTry&&MX.rkTry.id===id)MX.rkTry=null;
  let msg;
  if(how==='pattern'){if(!p.pads.length){toast('this rack has no pads: “use beat” brings the beat’s');return}const r=MX.rkMapped=rkMapPattern(p,st);
   msg=`the pattern of “${name}”: ${r.sample} pad${r.sample===1?'':'s'} by sample, ${r.kind} by kind${r.lost.length?` · not mapped (no pad of that kind): ${r.lost.join(', ')}`:''}${r.silent.length?` · silent now: ${r.silent.join(', ')}`:''}`}
  else{p.pads=rkBeatPads(st);rkGroove(p,st);p.artist=st.artist||'';p.title=st.title||name;
   msg=how==='try'?`trying “${name}” on this track: keep it, or back to your rack (↶ also goes back)`:`“${name}” is in the rack · ↶ goes back`}
  MX.rkPe=null;hpush(id);rkChanged(id,true);if(how==='try'&&!MX.on)play(true);toast(msg)}
 async function rkBeatSave(id){const p=MX.slots[id];if(!p?.pads?.length){toast('an empty rack: nothing to save');return}
  const name=(MX.rkBName[id]??rkBeatDefault(p)).trim();if(!name){toast('the beat needs a name');return}
  const body={name,rack:rkBeatRack(p),bpm:MX.bpm};
  try{let r=await api('api/beats/save',body);
   if(r.exists){if(!confirm(`A beat called “${name}” is saved already. Replace it with this one?`))return;r=await api('api/beats/save',{...body,overwrite:true})}
   delete MX.rkBName[id];await rkBeatsLoad();toast(`saved “${name}”: ${r.pads} pads, ${r.hits} hits`)}catch(e){toast("couldn't save the beat: "+e.message)}}
 function rkBeatsHTML(id,p){const G=rkBeatGroups(p),all=G.reduce((a,g)=>a+g.beats.length,0),mine=G.filter(g=>g.exact).reduce((a,g)=>a+g.beats.length,0),tr=MX.rkTry&&MX.rkTry.id===id?MX.rkTry:null;
  const open=MX.rkBeatsOpen??!p.pads.length,b1=b=>`${b.pads} pad${b.pads===1?'':'s'} · ${b.hits} hit${b.hits===1?'':'s'} · ${b.bars} bar${b.bars===1?'':'s'}${b.swing?` · swing ${Math.round(b.swing*100)}%`:''}${b.bpm?` · ${Math.round(b.bpm)} BPM`:''}`;
  const btn=(k,b,label,tip)=>`<button class="tbtn" data-rkb${k}="${id}" data-beat="${esc(b.name)}" title="${tip}">${label}</button>`;
  return `<details class="mxrkbeats" data-rkbeats="${id}" ${open?'open':''}><summary><b>Beats</b> <span class="sub">${all?`${all} saved${mine?` · ${mine} for this kit`:''}`:'none saved yet'}</span></summary>
   <div class="mxrkctl"><input class="mxrkbname" data-rkbname="${id}" value="${esc(MX.rkBName[id]??rkBeatDefault(p))}" maxlength="60" aria-label="Beat name"><button class="tbtn" data-rkbsave="${id}" ${p.pads.length?'':'disabled'} title="keep this rack's pads, their sounds and the pattern under this name (the same name again replaces it, after asking)">save beat</button>
    <span class="sub">at ${Math.round(MX.bpm||100)} BPM</span></div>
   ${tr?`<div class="mxrkctl mxrktry"><span>Trying “${esc(tr.name||'')}”</span><button class="tbtn" data-rkbkeep="${id}" title="keep it in the rack">keep</button><button class="tbtn" data-rkbback="${id}" title="the rack as it was before you tried beats">back to my rack</button></div>`:''}
   ${G.map(g=>`<div class="mxrkbk${g.exact?' mine':''}"><div class="mxrkbkh"><b>${esc(g.kit_name||(g.exact?'This kit':'A kit'))}</b><span class="sub">${g.exact?"this rack's kit":g.shared?`uses ${g.shared} of these pads`:'other pads'} · ${g.samples.length} pad${g.samples.length===1?'':'s'}</span>
     <button class="tbtn" data-rkbkit="${id}" data-bkit="${g.kit}" data-bkname="${esc(g.kit_name||'')}" title="give this kit a name (on all its beats)">name kit</button></div>
    ${g.beats.map(b=>`<div class="mxrkb" data-rkbrow="${esc(b.name)}">${btn('try',b,'▶',"hear it on this track: it goes into the rack (keep it, or back to your rack)")}<span class="mxrkbn" title="${esc(b.name)}">${esc(b.name)}</span><span class="sub">${b1(b)}</span>
     ${btn('pat',b,'use pattern',"this rack's pads play its pattern: each pad takes the steps of the pad with its sample, else of its kind")}${btn('use',b,'use beat','its pads and pattern in place of these')}${btn('ren',b,'rename','rename this beat')}${btn('del',b,'×','delete this beat')}</div>`).join('')}</div>`).join('')}
  </details>`}
 function rkRefocus(){const id=MX._rkbFocus,el=id&&document.querySelector(`[data-rkbname="${CSS.escape(id)}"]`);if(el&&document.activeElement!==el){el.focus();el.setSelectionRange(el.value.length,el.value.length)}}
 // a new drum rack track from a saved beat (＋ add slot's "drum rack from a saved beat")
 async function rkNewFromBeat(name){const b=await rkBeatGet(name);if(!b)return;const id='s'+Date.now().toString(36);
  MX.order.push(id);MX.roles[id]='rack';MX.slots[id]={stem:'rack',db:-2,pads:[],n:1,every:1,artist:'',title:'',since:performance.now(),_next:null};
  const p=MX.slots[id];p.pads=rkBeatPads(b.state);rkGroove(p,b.state);p.artist=b.state.artist||'';p.title=b.state.title||name;
  hpush(id);rkChanged(id,true);if(!MX.on)play(true);toast(`a drum rack with “${name}”`)}
 // (the state is taken on the click itself too: a redraw between the click and its toggle event, as the beats list loading
 // draws, would put the section back as it was and lose the click)
 L.addEventListener('click',e=>{const sm=st.tab==='M'&&e.target.closest&&e.target.closest('details[data-rkbeats]>summary');if(!sm)return;const d=sm.parentElement;MX.rkBeatsOpen=!d.open},true);
 L.addEventListener('toggle',e=>{const d=e.target;if(st.tab!=='M'||!d.matches||!d.matches('details[data-rkbeats]'))return;const was=MX.rkBeatsOpen;MX.rkBeatsOpen=d.open;if(d.open&&was!==true)rkBeatsLoad()},true);
 L.addEventListener('input',e=>{const ds=e.target.dataset||{};if(st.tab!=='M'||ds.rkbname==null)return;MX.rkBName[ds.rkbname]=e.target.value;MX._rkbFocus=ds.rkbname});
 L.addEventListener('focusout',e=>{if((e.target.dataset||{}).rkbname!=null&&e.relatedTarget)MX._rkbFocus=null});
 L.addEventListener('keydown',e=>{const ds=e.target.dataset||{};if(st.tab==='M'&&ds.rkbname!=null&&e.key==='Enter'){e.preventDefault();rkBeatSave(ds.rkbname)}});
 L.addEventListener('change',e=>{if(st.tab!=='M'||e.target.id!=='mxaddbeat'||!e.target.value)return;const v=e.target.value;e.target.value='';rkNewFromBeat(v)});
 L.addEventListener('click',async e=>{if(st.tab!=='M'||!e.target.closest)return;const t=e.target.closest('[data-rkbsave],[data-rkbtry],[data-rkbpat],[data-rkbuse],[data-rkbren],[data-rkbdel],[data-rkbkit],[data-rkbkeep],[data-rkbback]');if(!t||t.disabled)return;
  const ds=t.dataset,name=ds.beat;
  if(ds.rkbsave){MX._rkbFocus=null;rkBeatSave(ds.rkbsave);return}
  if(ds.rkbtry){rkBeatUse(ds.rkbtry,name,'try');return}
  if(ds.rkbpat){rkBeatUse(ds.rkbpat,name,'pattern');return}
  if(ds.rkbuse){rkBeatUse(ds.rkbuse,name,'beat');return}
  if(ds.rkbkeep){MX.rkTry=null;draw();return}
  if(ds.rkbback){const r=MX.rkTry;MX.rkTry=null;if(r&&r.id===ds.rkbback&&r.at>=0){MX.rkPe=null;await hgo(r.id,r.at-(MX.hpos[r.id]??-1))}draw();return}
  try{
   if(ds.rkbren){const nw=window.prompt?prompt('Rename the beat',name):null;if(!nw||!nw.trim()||nw.trim()===name)return;await api('api/beats/rename',{name,new:nw.trim()});if(MX.rkTry&&MX.rkTry.name===name)MX.rkTry.name=nw.trim()}
   else if(ds.rkbdel){if(!confirm(`Delete the beat “${name}”?`))return;await api('api/beats/delete',{name})}
   else if(ds.rkbkit){const nw=window.prompt?prompt('Name this kit',ds.bkname||''):null;if(nw==null)return;await api('api/beats/kit',{kit:ds.bkit,name:nw})}
   await rkBeatsLoad()}catch(err){toast(err.message)}});
 // a pad's own settings (▸ beside its name): its kind, trim, tune, decay, choke group, takes, copy and paste, a kit around it
 function rkPadHTML(id,p,x,j){const at=`${id}:${j}`,ms=Math.round((x.start||0)*1000),dec=x.decay||0,T=x.takes||[];
  const takes=T.length?`<span class="sub">takes</span>${[x.sample,...T].map((q,w)=>`<span class="dtkb"><button class="tbtn" data-rktkplay="${at}:${w}" title="hear take ${w+1}">▶ ${w+1}${w?'':' main'}</button>${w?`<button class="tbtn" data-rktkmain="${at}:${w}" title="make take ${w+1} the pad's own sample (the others stay as takes)">★</button>`:''}</span>`).join('')}
    <select data-rkord="${at}" title="in turn: main, 2, 3, main… · shuffled: every take once in a random order, then a new order, the same every play and in the export"><option value="cycle">in turn</option><option value="shuffle" ${x.order==='shuffle'?'selected':''}>shuffled</option></select>
    ${x.order==='shuffle'?`<button class="tbtn" data-rktkseed="${at}" title="a different shuffle">${TR.DIE}</button>`:''}${Object.keys(x.pins||{}).length?`<button class="tbtn" data-rkunpin="${at}" title="every hit back to taking its turn">unpin all</button>`:''}<button class="tbtn" data-rktkoff="${at}" title="back to one take">takes off</button>
    <span class="sub">⌘-click a step: pin it to one take</span>`
   :`<button class="tbtn" data-rktakes="${at}" title="alternate takes (round robin): other hits of this drum from the same song, in turn, so repeated hits sound played, not copied">takes (round robin)</button>`;
  return `<div class="mxrkpe" style="--kc:${rkCol(x.kind)}"><canvas data-rkpc="${at}" title="drag the white line to where the hit starts, the blue one to where it ends"></canvas>
   <div class="mxrkctl"><select data-rkkind="${at}" title="what kind of drum it is: its color, its starter part, what the die swaps it for">${RK_KINDS.map(k=>`<option value="${k}" ${x.kind===k?'selected':''}>${k}</option>`).join('')}</select>
    <span class="sub">start ${ms} ms</span><button class="tbtn" data-rkpstart="${at}:hit" title="start on the hit (where the sound rises)">to the hit</button><button class="tbtn" data-rkpstart="${at}:0" title="play from the sample's beginning">from 0</button><button class="tbtn" data-rkpend="${at}" title="let it ring to its end">full length</button>
    <label title="tape-style: higher is shorter">tune <input type="range" min="-12" max="12" step="1" value="${Math.round(x.tune||0)}" data-rktune="${at}"> <input type="range" min="-50" max="50" step="1" value="${tuneCt(x.tune)}" data-rktune="${at}" data-fine="1" title="fine: cents between semitones"><output>${tuneTxt(x.tune)}</output></label>
    <label title="shortens the tail with a natural fade">decay <input type="range" min="0" max="100" step="1" value="${decayVal(dec)}" data-rkdecay="${at}"><output>${dec?dec.toFixed(2)+' s':'natural'}</output></label>
    <select data-rkchoke="${at}" title="choke group: pads in the same group cut each other off, like a real hi-hat (a closed hat silences a ringing open hat)"><option value="0">no choke</option>${[1,2,3].map(g=>`<option value="${g}" ${x.choke===g?'selected':''}>choke grp ${g}</option>`).join('')}</select></div>
   <div class="mxrkctl">${takes}</div>
   <div class="mxrkctl"><button class="tbtn" data-rkcopy="${at}" title="copy this pad's steps (strengths, flams)">copy steps</button><button class="tbtn" data-rkpaste="${at}" ${MX.rkClip?'':'disabled'} title="this pad plays the copied steps">paste steps</button>
    <button class="tbtn" data-rkkit="${at}" title="find the rest of a kit that sounds like this pad (recorded alike): ▶ hear, ≈ more like this, ✕ the next one, ＋ add it, or take the first of each">build a kit around this</button></div></div>`}
 function rkFindHTML(id){const f=MX.rkFind;if(!f||f.id!==id)return'';const p=MX.slots[id],a=f.anchor&&p.pads.find(x=>x.sample===f.anchor);
  return `<div class="mxrkfind"><div class="mxrkctl"><b>${a?`A kit around ${esc(rkLab(a))}`:'Complete the kit'}</b><span style="flex:1"></span>${f.missing&&f.missing.length?`<button class="tbtn" data-rkfuse="${id}" title="the first suggestion of each kind listed: in place of the pad of that kind (its steps stay), or a new pad">take the first of each</button>`:''}<button class="tbtn" data-rkfclose="${id}">close</button></div>${SKP.drumFindHTML({find:f},id,'rkf')}</div>`}
 function rackHTML(id){const p=MX.slots[id];if(MX.rkOpen!==id||!p||!p.pads)return'';const n=p.n||1,q=(MX.rkQ||'').toLowerCase().trim(),in_=new Set(p.pads.map(x=>x.sample));
  const match=i=>q.split(/\s+/).every(w=>`${S[i][F_.artist]} ${S[i][F_.title]} ${S[i][F_.sub]} ${rkKind(S[i][F_.sub])} ${S[i][F_.kind]}`.toLowerCase().includes(w));
  const found=q?rkHits().filter(i=>!in_.has(S[i][F_.path])&&match(i)).slice(0,14):[],loops=q?rkPoolNow().loops.filter(match).slice(0,4):[];
  return `<div class="mxtrimbox mxrkbox" data-rkbox="${id}"><div class="mxrkhead"><b>Drum rack</b><span class="sub">click a step: a hit · Shift-click: softer · Alt-click: a flam · scroll: its strength</span><span style="flex:1"></span>
    <label title="delays every other 16th: 0 is straight">swing <input type="range" min="0" max="0.6" step="0.05" value="${p.swing||0}" data-rkswing="${id}"><output>${Math.round((p.swing||0)*100)}%</output></label>
    <label title="loosens timing (up to ±12 ms) and strength (up to ±15%), the same every time round and in the export">humanize <input type="range" min="0" max="1" step="0.05" value="${p.human||0}" data-rkhuman="${id}"><output>${Math.round((p.human||0)*100)}%</output></label>
    <button class="tbtn" data-rkdouble="${id}" ${n>=4?'disabled':''} title="twice as long: the pattern comes round again (1, 2, 4 bars), ready to vary">×2</button>
    <button class="tbtn" data-rkstarter="${id}" title="a starter pattern from the pads' kinds (kick, snare, hats…)">starter</button>
    <button class="tbtn${MX.rkFind&&MX.rkFind.id===id&&!MX.rkFind.anchor?' on':''}" data-rkfind="${id}" title="hits for the kinds this kit is missing, that sound like they were recorded with the pads you have">complete the kit</button>
    ${(MX.rkSk||[]).length?`<select data-rksk="${id}" title="copy a saved sketch's drum lane in: its pads, their pattern, swing, takes, flams and trims"><option value="">from a sketch…</option>${MX.rkSk.map((x,j)=>`<option value="${j}">${esc(x.name)}</option>`).join('')}</select>`:''}
    <button class="tbtn" data-rkclear="${id}" title="take every hit off; the pads stay">clear steps</button><button class="tbtn" data-rkedit="${id}">done</button></div>
   ${p.pads.map((x,j)=>{const on=new Set(x.steps),pe=MX.rkPe===`${id}:${j}`;return `<div class="mxrkrow" style="--kc:${rkCol(x.kind)}"><button class="tbtn" data-rkplay="${id}:${j}" title="hear this pad">▶</button>
     <input class="mxrklab" data-rklabel="${id}:${j}" value="${esc(x.label||'')}" placeholder="${esc(x.kind)}" maxlength="24" aria-label="Pad name" title="this pad's name: shown in the lane, and its name when exported (empty: its kind)">
     <button type="button" class="mxrkname${pe?' on':''}" data-rkpe="${id}:${j}" aria-expanded="${pe}" title="${esc(x.name)}${x._err?' · '+esc(x._err):''} · this pad's settings: trim, tune, decay, choke, takes, copy, a kit around it">${pe?'▾':'▸'} ${esc(x.name)}${x.tune||x.decay||x.end||x.choke?' ✎':''}${(x.takes||[]).length?` · ${x.takes.length+1} takes`:''}</button>
     <span class="mxrkdice"><button class="tbtn trdie" data-rkswap="${id}:${j}" title="another ${esc(x.kind)} from the same song (or the one that sounds most like this kit when it has no more)">${TR.DIE}<small>song</small></button><button class="tbtn trdie" data-rkout="${id}:${j}" title="another ${esc(x.kind)} from any other song in your library">${TR.DIE}<small>other</small></button></span>
     <div class="mxrksteps" style="--n:${n*16}">${Array.from({length:n*16},(_,k)=>{const L=rkStepLook(x,k,on.has(k));return `<button class="mxst${L.cls}${k%16===0?' bar':k%4===0?' beat':''}" data-rkstep="${id}:${j}:${k}"${L.attrs} title="${rkTip(x,k,on.has(k))}"></button>`}).join('')}<i class="mxrkph" data-rkph="${id}"></i></div>
     <input type="range" min="-24" max="6" step="0.5" value="${x.db||0}" data-rkdb="${id}:${j}" aria-label="Pad volume" title="${dbv(x.db)}"><button class="tbtn${x.mute?' on':''}" data-rkmute="${id}:${j}" title="mute this pad">M</button><button class="tbtn" data-rkrm="${id}:${j}" title="take this pad out">×</button></div>${pe?rkPadHTML(id,p,x,j):''}`}).join('')}
   <div class="mxrkadd">${p.pads.length<RK_MAX?`<input id="rkq" data-rkq="${id}" placeholder="+ pad: search your drum hits (kick, snare, hat, an artist, a song…) · a drum loop: slice it into pads" value="${esc(MX.rkQ||'')}">${found.map(i=>`<button class="tbtn" data-rkadd="${id}:${i}" title="${esc(rkName(i))}"><b>${esc(rkKind(S[i][F_.sub]))}</b> ${esc(rkName(i))}</button>`).join('')}${loops.map(i=>`<button class="tbtn" data-rkslice="${id}:${i}" title="cut ${esc(rkName(i))} at its hits: a pad a hit, each on its step (in place of these pads)"><b>loop</b> ${esc(rkName(i))} · slice into pads</button>`).join('')}${q&&!found.length&&!loops.length?'<span class="sub">no drum hit like that</span>':''}`:`<span class="sub">a rack holds ${RK_MAX} pads</span>`}</div>${rkFindHTML(id)}${rkBeatsHTML(id,p)}</div>`}
 // the kit finder for a rack: around one pad (build a kit around this) or the whole kit (complete the kit)
 async function rkFind(id,keep,anchor){const p=MX.slots[id];if(!p?.pads)return;const prev=MX.rkFind&&MX.rkFind.id===id&&keep?MX.rkFind:{};
  const f=MX.rkFind={...prev,id,anchor:anchor!==undefined?anchor:prev.anchor||null,loading:true,missing:keep?prev.missing:null,off:keep?prev.off||{}:{},hidden:prev.hidden||new Set(),steer:prev.steer||{},all:!!prev.all};draw();
  try{const r=await api('api/drumkit',{paths:f.anchor?[f.anchor]:p.pads.map(x=>x.sample),steer:f.steer,everything:true});if(MX.rkFind!==f)return;
   const off={...f.off};r.missing.forEach(m=>{if(m.steered)off[m.kind]=0});Object.assign(f,{missing:r.missing,loading:false,off})}catch(e){if(MX.rkFind===f)MX.rkFind={id,error:"couldn't search: "+e.message}}draw()}
 // the finder's first suggestion of each kind it lists, into the rack: in place of the pad of that kind (its steps stay), else a new pad
 function rkFindUse(id){const p=MX.slots[id],f=MX.rkFind;if(!p?.pads||!f||!f.missing)return;const at=rkAt(),n=p.n||1;let k=0;
  f.missing.filter(m=>f.all||!m.have).forEach(m=>{const vis=m.picks.filter(q=>!f.hidden.has(q.path)&&at.has(q.path)&&!p.pads.some(x=>x.sample===q.path)),o=Math.min(f.off[m.kind]||0,Math.max(0,vis.length-3)),q=vis[o];if(!q)return;const i=at.get(q.path);
   const x=p.pads.find(x=>x.kind===m.kind&&x.sample!==f.anchor);if(x){Object.assign(x,{sample:q.path,name:rkName(i),_buf:null,_new:1});['takes','pins','order','seed','start','end','_tk','_tkk'].forEach(z=>delete x[z]);k++}
   else if(p.pads.length<RK_MAX){p.pads.push(rkPad(i));k++}});
  rkSort(p.pads);MX.rkPe=null;hpush(id);rkChanged(id,true);toast(k?`${k} pad${k===1?'':'s'} from the kit finder`:'nothing new to take')}
 // slice into pads: a drum loop cut at its hits, a pad a hit on the step where it falls (the drum lane's sliceLoop)
 async function rkSlice(id,i){const p=MX.slots[id],s=S[i];if(!p?.pads||!s)return;let r;try{r=await api('api/slices?path='+encodeURIComponent(s[F_.path])+'&n=16')}catch(e){toast("couldn't slice it: "+e.message);return}
  const bpm=s[F_.bpm]||MX.bpm||120,st=60/bpm/4,bars=s[F_.bars]||Math.round(s[F_.dur]/(st*16))||1,n=bars>2?4:bars>1?2:1,pads=[];
  (r.slices||[]).forEach(([t0,t1],k)=>{const at=Math.round(t0/st);if(at>=16*n||pads.length>=RK_MAX)return;pads.push({sample:s[F_.path],name:rkName(i),kind:'perc',label:`slice ${k+1}`,steps:[at],vel:{},db:0,mute:false,start:+(+t0).toFixed(4),end:+(+t1).toFixed(4)})});
  if(!pads.length){toast('no hits found in that loop');return}
  if(MX.slots[id]!==p)return;Object.assign(p,{pads,n,artist:s[F_.artist]||'',title:s[F_.title]||'',_next:null});MX.rkQ='';MX.rkPe=null;hpush(id);rkChanged(id,true);toast(`${pads.length} slices, each on its step · move, retune or drop them`)}
 // the open pads' sample pictures (the drum lane's padWave), drawn after the mixer is
 function rkWaves(){if(!MX.rkPe)return;const [id,j]=MX.rkPe.split(':'),x=MX.slots[id]?.pads?.[+j],c=document.querySelector(`canvas[data-rkpc="${MX.rkPe}"]`);if(x&&x._buf&&c)SKP.padWave(c,{buf:x._buf,start:x.start||0,end:x.end||null})}
 const rkAudition=async path=>{try{const b=await decode(url(path));AC.resume();const s=AC.createBufferSource();s.buffer=b;s.connect(AC.destination);s.start()}catch(e){}};
 L.addEventListener('click',async e=>{if(st.tab!=='M'||!e.target.closest)return;
  const t=e.target.closest('[data-rkedit],[data-rkstep],[data-rkplay],[data-rkswap],[data-rkout],[data-rkmute],[data-rkrm],[data-rkadd],[data-rkclear],[data-rktall],[data-rkpe],[data-rkdouble],[data-rkstarter],[data-rkfind],[data-rkfclose],[data-rkfuse],[data-rkslice],[data-rkkit],[data-rkcopy],[data-rkpaste],[data-rktakes],[data-rktkplay],[data-rktkmain],[data-rktkseed],[data-rkunpin],[data-rktkoff],[data-rkpstart],[data-rkpend],[data-rkfplay],[data-rkfsteer],[data-rkfno],[data-rkfmore],[data-rkfadd]');if(!t)return;
  const ds=t.dataset,at=v=>{const [id,j,k]=v.split(':');return {id,p:MX.slots[id],j:+j,k:+k,x:MX.slots[id]?.pads?.[+j],how:k}};
  if(ds.rkedit){MX.rkOpen=MX.rkOpen===ds.rkedit?null:ds.rkedit;MX.rkQ='';MX.rkPe=null;if(MX.rkOpen){rkSketches();rkBeatsLoad()}draw();return}
  if(ds.rktall){const p=MX.slots[ds.rktall];if(!p)return;p.tall=!p.tall||undefined;save();draw();return}
  if(ds.rkclear){const p=MX.slots[ds.rkclear];if(!p?.pads)return;p.pads.forEach(x=>{x.steps=[];x.vel={};delete x.flam;delete x.pins});rkChanged(ds.rkclear);return}
  if(ds.rkdouble){const p=MX.slots[ds.rkdouble];if(!p?.pads||(p.n||1)>=4)return;rkSetLen(p,(p.n||1)*2);rkChanged(ds.rkdouble);return}
  if(ds.rkstarter){const p=MX.slots[ds.rkstarter];if(!p?.pads)return;const seen=new Set();p.pads.forEach(x=>{Object.assign(x,seen.has(x.kind)?{steps:[],vel:{}}:rkStarter(x.kind,p.n||1));delete x.flam;delete x.pins;seen.add(x.kind)});rkChanged(ds.rkstarter);return}
  if(ds.rkfind){if(MX.rkFind&&MX.rkFind.id===ds.rkfind&&!MX.rkFind.anchor){MX.rkFind=null;draw();return}rkFind(ds.rkfind,false,null);return}
  if(ds.rkfclose){MX.rkFind=null;draw();return}
  if(ds.rkfuse){rkFindUse(ds.rkfuse);return}
  if(ds.rkfplay){rkAudition(ds.rkfplay);return}
  if(ds.rkfno){const [,,q]=ds.rkfno.split('|');MX.rkFind?.hidden.add(q);draw();return}
  if(ds.rkfmore){const [,kind,d]=ds.rkfmore.split('|'),f=MX.rkFind;if(f){f.off[kind]=Math.max(0,(f.off[kind]||0)+(+d));draw()}return}
  if(ds.rkfsteer){const [id,kind,q]=ds.rkfsteer.split('|'),f=MX.rkFind;if(!f)return;if(f.steer[kind]===q)delete f.steer[kind];else f.steer[kind]=q;rkFind(id,true);return}
  if(ds.rkfadd){const id=MX.rkFind?.id,p=MX.slots[id],i=+ds.rkfadd;if(!p?.pads||!S[i])return;if(p.pads.length>=RK_MAX){toast(`a rack holds ${RK_MAX} pads`);return}if(p.pads.some(x=>x.sample===S[i][F_.path]))return;
   const kind=rkKind(S[i][F_.sub]);p.pads.push(rkPad(i));rkChanged(id,true);rkFind(id,true);return}
  if(ds.rkadd){const [id,i]=ds.rkadd.split(':'),p=MX.slots[id];if(!p?.pads||p.pads.length>=RK_MAX||!S[+i])return;const kind=rkKind(S[+i][F_.sub]);
   p.pads.push(rkPad(+i));if(!p.artist&&!p.title){p.artist=S[+i][F_.artist]||'';p.title=S[+i][F_.title]||''}rkChanged(id,true);return}
  if(ds.rkslice){const [id,i]=ds.rkslice.split(':');rkSlice(id,+i);return}
  const a=at(ds.rkstep||ds.rkplay||ds.rkswap||ds.rkout||ds.rkmute||ds.rkrm||ds.rkpe||ds.rkkit||ds.rkcopy||ds.rkpaste||ds.rktakes||ds.rktkplay||ds.rktkmain||ds.rktkseed||ds.rkunpin||ds.rktkoff||ds.rkpstart||ds.rkpend);if(!a.x)return;const x=a.x;
  if(ds.rkstep){const s=a.k,on=x.steps.includes(s),nt=1+(x.takes||[]).length,add=()=>{if(!x.steps.includes(s))x.steps=[...x.steps,s].sort((u,v)=>u-v)};
   if((e.metaKey||e.ctrlKey)&&nt>1){x.pins=x.pins||{};const c=((x.pins[s]||0)+1)%(nt+1);if(c)x.pins[s]=c;else delete x.pins[s];add()}  // ⌘-click: pinned to the main take, the next, …, then free again
   else if(e.altKey){const f=new Set(x.flam||[]);if(on&&f.has(s))f.delete(s);else f.add(s);x.flam=[...f].sort((u,v)=>u-v);add()}  // ⌥: a flam (a soft grace hit 20 ms before)
   else if(e.shiftKey&&on){const v=(x.vel||{})[s]??1,nv=v>=0.9?0.6:v>=0.5?0.35:1;x.vel=x.vel||{};if(nv===1)delete x.vel[s];else x.vel[s]=nv}
   else if(on){x.steps=x.steps.filter(q=>q!==s);if(x.vel)delete x.vel[s];if(x.flam)x.flam=x.flam.filter(q=>q!==s);if(x.pins)delete x.pins[s]}else add();
   rkChanged(a.id);return}
  if(ds.rkplay){if(!x._buf)return;AC.resume();BLEND.out(MX,AC);if(!a.p._c){chain(a.id);apply(a.id)}osLive.add(rkHit(a.p,x,AC.currentTime+0.01,1,0));return}
  if(ds.rktkplay){if(!x._buf)return;AC.resume();BLEND.out(MX,AC);if(!a.p._c){chain(a.id);apply(a.id)}const src=rkHit(a.p,x,AC.currentTime+0.01,1,+a.how);if(src)osLive.add(src);return}
  if(ds.rkmute){x.mute=!x.mute;rkChanged(a.id);return}
  if(ds.rkrm){a.p.pads.splice(a.j,1);MX.rkPe=null;rkChanged(a.id);return}
  if(ds.rkpe){MX.rkPe=MX.rkPe===ds.rkpe?null:ds.rkpe;draw();return}
  if(ds.rkkit){MX.rkPe=null;rkFind(a.id,false,x.sample);return}
  if(ds.rkcopy){MX.rkClip={n:a.p.n||1,steps:x.steps.slice(),vel:{...(x.vel||{})},flam:(x.flam||[]).slice()};draw();toast(`${rkLab(x)}'s steps copied: paste them on any pad`);return}
  if(ds.rkpaste){const c=MX.rkClip,n=a.p.n||1;if(!c)return;const steps=[],vel={},flam=[];for(let r=0;r*c.n<n;r++)c.steps.forEach(q=>{const k=q+r*c.n*16;if(k>=n*16)return;steps.push(k);if(c.vel[q]!=null)vel[k]=c.vel[q];if(c.flam.includes(q))flam.push(k)});
   x.steps=steps.sort((u,v)=>u-v);x.vel=vel;if(flam.length)x.flam=flam;else delete x.flam;delete x.pins;rkChanged(a.id);return}
  if(ds.rktakes){t.disabled=true;let T=[];try{T=(await api('api/drums/takes?path='+encodeURIComponent(x.sample))).takes.map(q=>q.path).filter(q=>rkAt().has(q)&&q!==x.sample)}catch(err){}
   t.disabled=false;if(!T.length){toast('no other takes of this hit in its song');return}x.takes=T;rkChanged(a.id,true);toast(`${T.length+1} takes: its hits now go round them`);return}
  if(ds.rktkmain){const w=+a.how,nw=x.takes[w-1];if(!nw)return;x.takes[w-1]=x.sample;x.sample=nw;const i=rkAt().get(nw);if(i!=null)x.name=rkName(i);x._buf=null;x._tkk=null;x._new=1;delete x.start;delete x.end;
   if(x.pins)Object.keys(x.pins).forEach(q=>{const v=x.pins[q];x.pins[q]=v===1?w+1:v===w+1?1:v});rkChanged(a.id,true);toast(`take ${w+1} is now the pad's own`);return}
  if(ds.rktkseed){x.seed=1+Math.floor(Math.random()*99999);rkChanged(a.id);return}
  if(ds.rkunpin){delete x.pins;rkChanged(a.id);return}
  if(ds.rktkoff){['takes','pins','order','seed','_tk','_tkk'].forEach(z=>delete x[z]);rkChanged(a.id);return}
  if(ds.rkpstart){if(a.how==='hit'&&x._buf){const s0=SKP.padAttack(x._buf);if(s0>0.0005)x.start=+s0.toFixed(4);else delete x.start}else delete x.start;if(x.end&&x.end<=(x.start||0)+0.01)delete x.end;rkChanged(a.id);return}
  if(ds.rkpend){delete x.end;rkChanged(a.id);return}
  if(ds.rkswap||ds.rkout){const in_=new Set(a.p.pads.map(q=>q.sample)),all=rkHits().filter(i=>rkKind(S[i][F_.sub])===x.kind&&!in_.has(S[i][F_.path])),cur=rkAt().get(x.sample),tid=cur!=null?S[cur][F_.tid]:null;
   let c=ds.rkout?all.filter(i=>S[i][F_.tid]!==tid):all.filter(i=>S[i][F_.tid]===tid);  // (other: any hit of its kind from another song)
   if(ds.rkout&&!c.length){toast(`no ${x.kind} in other songs`);return}
   if(!c.length){const others=a.p.pads.filter(q=>q!==x).map(q=>q.sample);if(others.length){const sug=(await rkSuggest(others,[x.kind],8))[x.kind]||[];c=sug.filter(i=>!in_.has(S[i][F_.path])).slice(0,4)}}  // none left in its song: the ones that sound most like the rest of the kit
   if(!c.length)c=all;if(!c.length){toast(`no other ${x.kind} in the library`);return}
   if(!(MX.hist[a.id]||[]).length)hpush(a.id);  // (what was there before the first roll can be gone back to)
   const i=c[Math.floor(Math.random()*c.length)];x.sample=S[i][F_.path];x.name=rkName(i);x._buf=null;x._new=1;['takes','pins','order','seed','start','end','_tk','_tkk'].forEach(z=>delete x[z]);
   hpush(a.id);toast(`${rkLab(x)}: ${x.name}${S[i][F_.tid]===tid?' (same song)':''} · ↶ goes back`);rkChanged(a.id,true);return}});
 // scroll over a step: its strength, a tenth at a time (to nothing: the hit is off), as in the drum lane
 L.addEventListener('wheel',e=>{if(st.tab!=='M')return;const t=e.target.closest&&e.target.closest('[data-rkstep]');if(!t)return;e.preventDefault();
  const [id,j,k]=t.dataset.rkstep.split(':'),x=MX.slots[id]?.pads?.[+j],s=+k;if(!x)return;const on=x.steps.includes(s),v=on?(x.vel||{})[s]??1:0,nv=Math.round(Math.max(0,Math.min(1,v+(e.deltaY<0?0.1:-0.1)))*10)/10;
  if(nv===v)return;x.vel=x.vel||{};if(nv<=0){x.steps=x.steps.filter(q=>q!==s);delete x.vel[s];if(x.flam)x.flam=x.flam.filter(q=>q!==s)}else{if(!on)x.steps=[...x.steps,s].sort((u,w)=>u-w);if(nv>=1)delete x.vel[s];else x.vel[s]=nv}rkChanged(id)},{passive:false});
 // drag the start / end lines of a pad's picture
 L.addEventListener('mousedown',e=>{const c=e.target.closest&&e.target.closest('canvas[data-rkpc]');if(!c||st.tab!=='M')return;const [id,j]=c.dataset.rkpc.split(':'),x=MX.slots[id]?.pads?.[+j];if(!x||!x._buf||!c._view)return;e.preventDefault();
  const B=x._buf,tAt=ev=>Math.max(0,Math.min(B.duration,(ev.clientX-c.getBoundingClientRect().left)/c.clientWidth*c._view)),t0=tAt(e),which=Math.abs(t0-(x.start||0))<=Math.abs(t0-(x.end||B.duration))?'start':'end';
  const move=ev=>{const t=tAt(ev);if(which==='start'){const s0=Math.min(t,(x.end||B.duration)-0.01);if(s0>0.0005)x.start=+s0.toFixed(4);else delete x.start}else{const e0=Math.max(t,(x.start||0)+0.01);if(e0<B.duration-0.0005)x.end=+e0.toFixed(4);else delete x.end}
   SKP.padWave(c,{buf:B,start:x.start||0,end:x.end||null})};
  move(e);const up=()=>{removeEventListener('mousemove',move);removeEventListener('mouseup',up);rkChanged(id)};addEventListener('mousemove',move);addEventListener('mouseup',up)});
 L.addEventListener('input',e=>{if(st.tab!=='M')return;const t=e.target,ds=t.dataset||{},o=t.parentNode&&t.parentNode.querySelector('output');
  if(ds.rkq!=null){MX.rkQ=t.value;draw();const q=$('rkq');if(q){q.focus();q.setSelectionRange(q.value.length,q.value.length)}return}  // (the list is drawn again: the box keeps the cursor)
  if(ds.rkdb){const [id,j]=ds.rkdb.split(':'),x=MX.slots[id]?.pads?.[+j];if(x){x.db=+t.value;t.title=dbv(x.db)}return}
  if(ds.rkswing){const p=MX.slots[ds.rkswing];if(p){p.swing=+t.value;if(o)o.textContent=Math.round(p.swing*100)+'%'}return}  // (heard as it is scheduled)
  if(ds.rkhuman){const p=MX.slots[ds.rkhuman];if(p){p.human=+t.value;if(p.human&&!p.seed)p.seed=1+Math.floor(Math.random()*99999);if(o)o.textContent=Math.round(p.human*100)+'%'}return}
  const pk=ds.rktune||ds.rkdecay;if(pk){const [id,j]=pk.split(':'),x=MX.slots[id]?.pads?.[+j];if(!x)return;
   if(ds.rktune){x.tune=tuneSet(t,x.tune);if(o)o.textContent=tuneTxt(x.tune)}else{x.decay=+decayS(+t.value).toFixed(3);if(o)o.textContent=x.decay?x.decay.toFixed(2)+' s':'natural'}}});
 L.addEventListener('change',e=>{if(st.tab!=='M')return;const t=e.target,ds=t.dataset||{};
  if(ds.rkdb||ds.rktune||ds.rkdecay){rkChanged((ds.rkdb||ds.rktune||ds.rkdecay).split(':')[0]);return}
  if(ds.rkswing||ds.rkhuman){rkChanged(ds.rkswing||ds.rkhuman);return}
  if(ds.rklabel||ds.rkkind||ds.rkchoke||ds.rkord){const k=ds.rklabel||ds.rkkind||ds.rkchoke||ds.rkord,[id,j]=k.split(':'),x=MX.slots[id]?.pads?.[+j];if(!x)return;
   if(ds.rklabel){const v=t.value.trim().slice(0,24);if(v&&v!==x.kind)x.label=v;else delete x.label}
   else if(ds.rkkind)x.kind=RK_KINDS.includes(t.value)?t.value:'perc';
   else if(ds.rkchoke){if(+t.value)x.choke=+t.value;else delete x.choke}
   else if(t.value==='shuffle'){x.order='shuffle';if(!x.seed)x.seed=1+Math.floor(Math.random()*99999)}else delete x.order;
   rkChanged(id);return}
  if(ds.rkfall!=null){if(MX.rkFind){MX.rkFind.all=t.checked;draw()}return}
  if(ds.rkevery){const p=MX.slots[ds.rkevery];if(p){p.every=+t.value;p._next=null;rkChanged(ds.rkevery)}return}
  if(ds.rklen){const p=MX.slots[ds.rklen];if(!p?.pads)return;rkSetLen(p,+t.value);rkChanged(ds.rklen);return}
  if(ds.rksk){const p=MX.slots[ds.rksk],sk=(MX.rkSk||[])[+t.value];if(!p||!sk)return;const l=sk.lane,n=[1,2,4].includes(l.bars)?l.bars:1,at=rkAt();
   p.pads=l.pads.slice(0,RK_MAX).map(d=>{const i=at.get(d.path)??S.findIndex(s=>s[F_.path]===d.path),steps=[],vel={},flam=[],pins={};
    (d.steps||[]).slice(0,16*n).forEach((v,k)=>{if(v>0){steps.push(k);if(v<0.9)vel[k]=+v;if(d.flams&&d.flams[k])flam.push(k);if(d.pins&&d.pins[k])pins[k]=d.pins[k]}});
    const x={sample:d.path,name:i>=0?rkName(i):(d.label||d.path.split('/').pop()),kind:i>=0?rkKind(S[i][F_.sub]):'perc',steps,vel,db:d.db||0,mute:!!d.mute};
    rkSet(x,'label',d.label);rkSet(x,'flam',flam);rkSet(x,'tune',d.tune);if(d.start>0.0005)x.start=+(+d.start).toFixed(4);rkSet(x,'end',d.end);rkSet(x,'decay',d.decay);rkSet(x,'choke',d.choke);
    if((d.takes||[]).length){x.takes=d.takes.slice();rkSet(x,'pins',pins);if(d.order==='shuffle'){x.order='shuffle';x.seed=d.seed||1}}return x});
   p.swing=l.swing||0;p.human=l.human||0;if(p.human&&!p.seed)p.seed=1+Math.floor(Math.random()*99999);
   p.n=n;p.artist='sketch';p.title=sk.name;p._next=null;MX.rkPe=null;hpush(ds.rksk);rkChanged(ds.rksk,true);toast(`the drum lane of “${sk.name}” is in the rack`)}});
 // Going to a snapshot while playing, without a gap: what plays carries on while the snapshot's audio is made ready
 // (liveQueue), then everything changes together on the next bar line, the snapshot starting from its top (liveCarry).
 let swapTok=0,swapAt=0;
 async function preloadState(st){
  const sv=[MX.order,MX.roles,MX.slots];let want,kinds;
  try{MX.order=st.order;MX.roles=st.roles;MX.slots=st.slots;want=state();kinds=Object.fromEntries(st.order.map(id=>[id,[role(id),isOS(id)]]))}
  finally{[MX.order,MX.roles,MX.slots]=sv}  // (state() reads the mixer: lent the snapshot for one call, nothing awaited meanwhile)
  const info=await preApi('api/stems/info',{state:want}),bpm=want.bpm,ck=MX.key||info.key||'';
  await Promise.all(st.order.map(async id=>{const p=st.slots[id];if(!p)return;const [kind,os]=kinds[id];
   try{
    if(os){
     if(!p.sample)return;
     if(String(p.sample).startsWith('stem:')){const [,track,stem,bar0,n,k,semis,cond,legacy,pieces,tune]=p.sample.split(':');
      const r=await preApi('api/stems/render',{track:+track,stem,bar0:+bar0,n:+n,k:+k,bpm,semis:+semis,legacy:legacy==='1',cond:+cond||undefined,cut:pieces||undefined,tune:tune||undefined});await decode(url(r.url))}
     else await decode(ck?window.CRATE.conformURL(p.sample,ck,''):url(p.sample));
     if(p.warp){const r=await preApi('api/stems/oswarp',{sample:p.sample,key:ck||null,trim:osTrim(p),beats:p.warp,bpm,semis:TR.semis(p.off||0,p)});await decode(url(r.url))}
    }else{
     if(p.track==null)return;
     const r=await preApi('api/stems/render',{track:p.track,stem:kind,bar0:p.bar0,n:p.n,k:p.k||1,bpm,semis:TR.semis(info.slots?.[id]?.semis||0,p),legacy:!!p.legacyLoop,cond:p.cond,tune:TR.tuneReq(p,ck),cut:p.cut&&p.cut.length?p.cut:undefined,xf:p.xf||undefined,pr:p.pr&&p.pr.length?p.pr:undefined,groove:gProf(p,info)});
     await decode(url(r.url))}
   }catch(e){}}));  // (a part that can't be made ready here is loaded after the switch, as before)
 }
 // -> true: switch now, live (liveCarry) · false: another snapshot was asked for meanwhile · null: playing stopped (switch the plain way)
 async function liveQueue(st,i){const tok=++swapTok;MX.snapNext=i;draw();
  const over=()=>{if(tok===swapTok){MX.snapNext=null;draw()}};
  try{await preloadState(st)}catch(e){}
  if(tok!==swapTok)return false;
  if(!MX.on){over();return null}
  const bar=barLenM(),lead=0.25,at=MX.t0+Math.ceil((AC.currentTime+lead+0.02-MX.t0)/bar-1e-6)*bar;
  await new Promise(r=>setTimeout(r,Math.max(0,(at-lead-AC.currentTime)*1000)));
  if(tok!==swapTok)return false;
  over();
  if(!MX.on)return null;
  osTick();swapAt=at;return true}  // (the hits up to the bar line are scheduled; the rest belongs to the snapshot)
 // the mixer's slots have just been replaced by the snapshot's (old: what was there). The old loops play on to the bar
 // line: a slot that loops again hands over there as its new audio starts (startSrc), the others stop there.
 function liveCarry(old){const at=swapAt;MX.t0=at;
  Object.keys(old).forEach(id=>{const o=old[id],p=MX.slots[id];if(!o)return;if(o._sk)skipStop(o,at);
   if(p&&MX.order.includes(id)&&!isOS(id)&&p.track!=null){p._s=o._s;p._c=o._c;return}
   if(o._s){try{o._s.g.gain.setTargetAtTime(0,at,0.006);o._s.src.stop(at+0.05)}catch(e){}o._s=null}
   if(p&&MX.order.includes(id))p._c=o._c;else if(o._c){const w=Math.max(0,(at-AC.currentTime)*1000);setTimeout(()=>o._c.applyDucks({}),w+150);dropLater(o._c,w+4000)}});
  MX.order.forEach(id=>{if(MX.slots[id])MX.slots[id]._next=null})}
 BLEND.init({MX,STEMS,ICON,PITCHED,DT,MAXT,role,state,save,mixNow,draw,sync,play,apply,retire,ev,barLenM,refreshSongs,split:splitKits,liveQueue,liveCarry});
 // which snapshot the mixer is on, after a state came back (a reload, an undo, a saved mashup opened): the one the state
 // names, else the one the mixer is identical to. Work is kept in that snapshot when you move on.
 function resolveSel(){const w=MX._selWant;MX._selWant=null;try{MX.snapSel=w!=null&&MX.snaps[w]?w:BLEND.findSel()}catch(e){}}
 resolveSel();
 TR.init({MX,AC,role,isOS,refreshShot,checkpoint:()=>{UN.t=0},openPitch:id=>{const range=TR.pitchRanges.get(id)||[0,prLen(id,MX.slots[id])];prOpen(id,...range,true)},editorHTML:(id,mode)=>mode==='fx'?TR.fxHTML(id):mode==='shape'?trimHTML(id):prHTML(id),part:id=>MX.slots[id],apply,sync,save,mark:markSave,draw,loop:setLoop,selectSection:repeatSection,moveSection:setCut,prOK,
  fade:id=>{hpush(id);save();markSave();if(MX.on&&MX.slots[id]?._s)startSrc(id);draw()},  /* a fade changed: the loop again, faded so, from where it is */barTxt,area:prOpen,prLabels:id=>MX.info?.slots?.[id]?.pr,pitch:id=>{
  const p=MX.slots[id];
  hpush(id);
  const entry=MX.hist[id]?.[MX.hpos[id]];
  if(entry){entry.off=p.off;entry.ct=p.ct;entry.tune=p.tune?{...p.tune}:undefined}
  if(isOS(id)&&p.buf)draw()
 }});
 // the tab
 $('tabY').insertAdjacentHTML('afterend',`<button id="tabM" title="recombine drums, bass, vocals and the rest from different songs">🎛 Mashup</button>`);
 $('tabM').onclick=()=>{st.tab='M';render()};
 // a mashup left playing can be stopped from any tab
 $('tabM').insertAdjacentHTML('afterend',`<button id="mxstopg" hidden title="stop the mashup that is playing">■ stop mashup</button>`);
 $('mxstopg').onclick=e=>{e.stopPropagation();play(false);if(st.tab==='M')draw()};
 function stopBtn(){const b=$('mxstopg');if(b)b.hidden=!(MX.on&&st.tab!=='M')}
 // away from the Mashup tab, ■ stop all stops a mashup left playing too (Space there only stops samples: by design)
 if($('stop'))$('stop').addEventListener('click',()=>{if(MX.on&&st.tab!=='M')play(false)});
 const _rM=render;render=function(...a){$('tabM').classList.toggle('on',st.tab==='M');stopBtn();if(st.tab!=='M'){TR.closeMenu();document.body.classList.remove('mash');if(MX._refit){MX._refit=false;if(typeof scheduleRefit==='function')scheduleRefit()}return _rM.apply(this,a)}
  document.querySelectorAll('.tabs button').forEach(b=>b.classList.toggle('on',b.id==='tabM'));try{localStorage.setItem('dcTab','M')}catch(e){}
  document.body.classList.add('wide','mash');['cats','subsBox','sbanner','tbanner'].forEach(id=>{if($(id))$(id).hidden=true});$('count').textContent='mashup';draw();
  if(MX.saved==null){MX.saved=[];refreshSaved().then(draw)}
  if(MX.n==null)refreshSongs().then(()=>{if(MX.n==null)MX.n=0;draw();if(MX.n&&(MX.order.some(s=>MX.slots[s])||MX.snaps.length))sync()})};
 try{if(localStorage.getItem('dcTab')==='M'){st.tab='M';render()}}catch(e){}  // back on this tab after a refresh
 // ＋ Mashup in the sample panel: a short sample goes into a one-shot slot (an empty one, else a new one)
 async function addOneShot(i){const path=S[i][F_.path];if(S[i][F_.dur]>2*barLenM()+0.05){toast(`too long for a one-shot at ${MX.bpm} bpm (two bars at most)`);return}
  let id=MX.order.find(x=>isOS(x)&&!MX.slots[x]);if(!id){if(MX.order.length>=MAXT){toast(`the mashup is full (${MAXT} tracks)`);return}id='s'+Date.now().toString(36);MX.order.push(id);MX.roles[id]='oneshot'}
  await roll(id,true,path,'add');toast(MX.slots[id]?'added to Mashup as a one-shot: place its hits there':'that sample can\'t be a one-shot');save();draw()}
 window.CRATE.mxAddOneShot=addOneShot;window.CRATE.osPlay=osPlay;
 const _selOS=select;select=function(i,from){_selOS(i,from);if(!SERVED||!S[i]||S[i][F_.dur]>8||S[i][F_.cat]==='Percussion'&&S[i][F_.kind]!=='oneshot')return;const xb=document.querySelector('#detail [data-xp]');
  if(xb&&!$('mxosadd'))xb.insertAdjacentHTML('afterend',`<button id="mxosadd" data-i="${i}" title="put it in the Mashup as a one-shot: it plays at the steps you choose, shifted to the mashup's key">✦ Mashup</button>`)};
 document.addEventListener('click',e=>{const b=e.target.closest('#mxosadd');if(b)addOneShot(+b.dataset.i)});
 if(typeof scheduleRefit==='function'){const _sr=scheduleRefit;scheduleRefit=function(){if(st.tab==='M'){MX._refit=true;return}_sr()}}
 const partId=p=>p?[cutKey(p),p.stem,p.track,p.sample,p.bar0,p.n,p.k||1,p.off||0,p.ct||0,!!p.legacyLoop,!!p.kit,p.cond||0,TR.tuneSig(p),p.hk||'',p.hup||''].join('|'):'';
 // the fields save() leaves out when unset: a kept slot loses any the older state didn't have (Object.assign can't)
 const UNDO_OPT=['rvb','fadein','fadeout','back','half','gate','hold','swing','human','seed','tall','wide','cut','xf','hup','kit','hk','cond','tune','legacyLoop','alignOff','align','tenv','wob'];  // (not imp: a deal's record id that arrived later still belongs to the part)
 // one step at a time: a ⌘Z or ⌘⇧Z while the one before is still rendering waits for it (run together, the first
 // one's end landed after the second's, its note said undone over a redo, and its sync could be cut short)
 let UNQ=Promise.resolve();
 const undoGo=d=>UNQ=UNQ.catch(()=>{}).then(()=>undoStep(d));
 async function undoStep(d){save();const from=d<0?UN.u:UN.r,to=d<0?UN.r:UN.u;if(!from.length){toast(d<0?'nothing to undo':'nothing to redo');return}
  to.push(UN.cur);UN.cur=from.pop();UN.busy=true;
  try{const sv=JSON.parse(UN.cur),old=MX.slots,keep={};
   // a slot whose part is the same keeps playing (only its settings change); the others stop and come back in
   const by=d<0?'undo':'redo';  // (an undo is not a judgment of either part: undone / restored, not replaced)
   MX.order.forEach(id=>{const o=old[id],n=(sv.slots||{})[id];if(o&&n&&partId(o)===partId(n)&&(sv.roles||{})[id]===MX.roles[id])keep[id]=o;else{out('undone',id,{by},o);retire(id)}});
   MX.bpm=sv.bpm||MX.bpm;MX.key=sv.key||'';MX.groove=sv.groove||'';MX.fx=sv.fx!==false;if(sv.reverb)BLEND.setReverb(MX,sv.reverb.type,sv.reverb.decay);
   const refade=new Set();  // (a part kept playing whose fades or direction changed: its loop again, as it was then)
   restore(sv);Object.entries(keep).forEach(([id,o])=>{const q=MX.slots[id];if(q){const shape=x=>TR.fades(x).join()+TR.back(x)+BLEND.tenvOf(x),f=shape(o);MX.slots[id]=Object.assign(o,q);if(!q.pr)delete o.pr;UNDO_OPT.forEach(k=>{if(q[k]==null)delete o[k]});if(shape(o)!==f)refade.add(id)}});MX.order.forEach(id=>{if(!keep[id])out('restored',id,{by})});
   // stored at once (not after the renders below, which can take a while: a reload meanwhile keeps the step)
   save();MX.info=null;await sync();MX.order.forEach(apply);refade.forEach(id=>{if(MX.on&&MX.slots[id]?._s)startSrc(id)});resolveSel()}catch(e){toast('undo: '+e.message)}finally{UN.busy=false}
  save();markSave();draw();toast(d<0?'undone · ⌘⇧Z to redo':'redone')}
 // ⌘Z / ⌘⇧Z on this tab undo and redo in the mashup (not the sketch); while typing, they stay the text field's own
 window.addEventListener('keydown',e=>{if(st.tab!=='M'||!(e.metaKey||e.ctrlKey)||e.key.toLowerCase()!=='z')return;const t=e.target,tag=t.tagName;
  if(tag==='TEXTAREA'||t.isContentEditable||(tag==='INPUT'&&!['range','checkbox','button'].includes(t.type)))return;
  e.preventDefault();e.stopImmediatePropagation();if(!e.repeat)undoGo(e.shiftKey?1:-1)},true);
 window.CRATE.mxUndo=undoGo;save();
 // Direct range creation, before the waveform's ordinary move/resize/pan handlers. No splice panel is required.
 {let selection=null;
  const clear=()=>{if(!selection)return;selection.box.querySelector('.trnewsection')?.remove();selection=null};
  document.addEventListener('pointerdown',e=>{if(st.tab!=='M'||e.button!==0||!(e.metaKey||e.ctrlKey))return;
   const box=e.target.closest?.('.trwave'),id=box?.dataset.mxwave,p=id&&MX.slots[id];if(!p||p.track==null)return;
   const a=TR.sectionAt(id,e.clientX);if(a==null)return;e.preventDefault();e.stopImmediatePropagation();
   clear();box.focus({preventScroll:true});box.setPointerCapture(e.pointerId);
   selection={box,id,p,a,b:a,x:e.clientX,ptr:e.pointerId,moved:false};
   const shade=document.createElement('span');shade.className='trnewsection';box.appendChild(shade)},true);
  window.addEventListener('pointermove',e=>{const d=selection;if(!d||e.pointerId!==d.ptr)return;
   if(MX.slots[d.id]!==d.p||!d.box.isConnected){clear();return}
   const b=TR.sectionAt(d.id,e.clientX);if(b==null)return;d.b=b;d.moved ||= Math.abs(e.clientX-d.x)>3;
   const r=d.box.getBoundingClientRect(),x0=Math.max(0,Math.min(r.width,d.x-r.left)),x1=Math.max(0,Math.min(r.width,e.clientX-r.left)),shade=d.box.querySelector('.trnewsection');
   shade.style.left=Math.min(x0,x1)+'px';shade.style.width=Math.abs(x1-x0)+'px';shade.textContent=`${Math.abs(d.b-d.a)} bars`});
  window.addEventListener('pointerup',e=>{const d=selection;if(!d||e.pointerId!==d.ptr)return;clear();
   if(!d.moved||MX.slots[d.id]!==d.p||d.a===d.b)return;
   const cut=cutOf(d.p);if(!d.p.cut?.length)d.p._repeatPiece=0; // Keep the original loop sounding while the new section is added.
   TR.select(d.id);cut.push([Math.min(d.a,d.b),Math.abs(d.b-d.a)]);d.p._sectionPick=cut.length-1;setCut(d.id,cut)});
  window.addEventListener('pointercancel',clear);
  window.addEventListener('keydown',e=>{if(e.key==='Escape'&&selection){e.preventDefault();clear()}},true);
 }
 document.addEventListener('pointerdown',e=>{if(st.tab!=='M'||!MX.splice||!e.altKey||!e.target.closest)return;const box=e.target.closest(`[data-mxwave="${CSS.escape(MX.splice)}"]`);if(!box)return;
  const id=MX.splice,b=TR.barAt(id,e.clientX,e.shiftKey);if(b==null)return;e.preventDefault();e.stopImmediatePropagation();
  const cut=cutOf(MX.slots[id]);cut.push([b,e.shiftKey?0.5:1]);setCut(id,cut)},true);
 document.addEventListener('mouseover',e=>{if(st.tab!=='M'||!MX.splice||!e.target.closest)return;const el=e.target.closest('[data-mxpci]'),box=document.querySelector('.mxsplice');if(!box)return;
  const i=el?el.dataset.mxpci.split(':')[1]:null;box.querySelectorAll('[data-mxpci]').forEach(x=>x.classList.toggle('hi',i!=null&&x.dataset.mxpci.split(':')[1]===i))});
 // drag to rearrange: a splice's pieces (its blocks, or the numbers of its rows), and the tracks (by their names)
 let dragged=null;
 document.addEventListener('dragstart',e=>{if(st.tab!=='M'||!e.target.closest)return;if(e.shiftKey&&e.target.closest('[data-mxpcstrip]')){e.preventDefault();return}  // (Shift: choosing a pitch area there)
 const pc=e.target.closest('[data-mxpci]')||pieceAt(e),tr=e.target.closest('[data-mxtrdrag]');
  if(pc){const [id,i]=pc.dataset.mxpci.split(':');dragged={kind:'piece',id,i:+i}}else if(tr)dragged={kind:'track',id:tr.dataset.mxtrdrag};else return;
  e.dataTransfer.effectAllowed='move';try{e.dataTransfer.setData('text/plain','')}catch(err){}});
 // anywhere in a piece's column of the strip of what plays (its waveform as well as its name) is that piece
 function pieceAt(e){const box=e.target.closest&&e.target.closest('[data-mxpcstrip]');if(!box)return null;const id=box.dataset.mxpcstrip,p=MX.slots[id];if(!p)return null;
  const cut=cutOf(p),T=cutTotal(cut),r=box.getBoundingClientRect(),f=(e.clientX-r.left)/r.width*T;let at=0;
  for(let i=0;i<cut.length;i++){at+=TR.pieceBars(cut[i]);if(f<at)return {dataset:{mxpci:id+':'+i}}}return cut.length?{dataset:{mxpci:id+':'+(cut.length-1)}}:null}
 const dropAt=e=>{if(!dragged||!e.target.closest)return null;
  if(dragged.kind==='piece'){const pc=e.target.closest('[data-mxpci]')||pieceAt(e);if(!pc)return null;const [id,i]=pc.dataset.mxpci.split(':');return id===dragged.id?{i:+i}:null}
  const row=e.target.closest('[data-mxrow]');return row&&MX.order.includes(row.dataset.mxrow)?{id:row.dataset.mxrow,row}:null};
 const dropMarks=()=>document.querySelectorAll('.dropbefore,.dropafter,.dragging').forEach(x=>x.classList.remove('dropbefore','dropafter','dragging'));
 document.addEventListener('dragover',e=>{if(st.tab!=='M')return;const to=dropAt(e);if(!to)return;e.preventDefault();e.dataTransfer.dropEffect='move';
  document.querySelectorAll('.dropbefore,.dropafter').forEach(x=>x.classList.remove('dropbefore','dropafter'));
  if(dragged.kind==='piece'){if(to.i===dragged.i)return;const side=to.i<dragged.i?'dropbefore':'dropafter';   // it lands where the target is: before it going earlier, after it going later
   document.querySelectorAll(`[data-mxpci="${CSS.escape(dragged.id+':'+to.i)}"]`).forEach(x=>x.classList.add(side));
   document.querySelectorAll(`[data-mxpci="${CSS.escape(dragged.id+':'+dragged.i)}"]`).forEach(x=>x.classList.add('dragging'))}
  else{if(to.id===dragged.id)return;const r=to.row.getBoundingClientRect();to.row.classList.add(e.clientY>r.top+r.height/2?'dropafter':'dropbefore');
   const me=document.querySelector(`[data-mxrow="${CSS.escape(dragged.id)}"]`);if(me)me.classList.add('dragging')}});
 document.addEventListener('dragend',()=>{dragged=null;dropMarks()});
 document.addEventListener('drop',e=>{if(st.tab!=='M')return;const to=dropAt(e),d=dragged;dragged=null;dropMarks();if(!to||!d)return;e.preventDefault();
  if(d.kind==='piece'){if(to.i===d.i)return;const cut=cutOf(MX.slots[d.id]),[pc]=cut.splice(d.i,1);cut.splice(to.i,0,pc);setCut(d.id,cut);return}
  if(to.id===d.id)return;const r=to.row.getBoundingClientRect(),after=e.clientY>r.top+r.height/2,order=MX.order.filter(x=>x!==d.id);
  order.splice(order.indexOf(to.id)+(after?1:0),0,d.id);MX.order=order;save();markSave();draw()});
 // an open search closes with Esc from anywhere, or a click outside it
 window.addEventListener('keydown',e=>{if(st.tab==='M'&&e.key==='Escape'&&(MX.find||MX.best||MX.pr)){MX.find=null;MX.best=null;MX.pr=null;draw()}});

 // choosing a pitch area: Shift-drag across a one-shot or pad track's steps, or a plain drag along its bar numbers or
 // over its waveform, snapped to 16ths (with ⌥ held as the drag starts: to a quarter of a 16th). It is a drag once the pointer reaches another step (a Shift-click on one step still cycles how much it
 // plays). A click on an area's band opens its menu again.
 {let ad=null;const stepAt=(box,x,q=1)=>{const g=box.querySelector('.mxsg').getBoundingClientRect(),L=+getComputedStyle(box).getPropertyValue('--n')||16;return Math.max(0,Math.min(L-1/q,Math.floor((x-g.left)/g.width*L*q)/q))};  // (q 4: to a quarter of a step, with ⌥ held)
  L.addEventListener('pointerdown',e=>{if(ad&&e.pointerId===ad.ptr){ad.box.querySelectorAll('.mxprsel,.mxprtip').forEach(x=>x.remove());ad=null}  // (a press elsewhere while an area is being dragged, the Pitch button say: the drag chooses nothing)
   if(st.tab!=='M'||e.button!==0||!e.target.closest)return;const box=e.target.closest('.mxsteps[data-mxwave]');if(!box)return;
   const id=box.dataset.mxwave,p=MX.slots[id],row=e.target.closest('.mxsax,.mxprb'),grid=e.target.closest('.mxsg');const open=!grid&&!row&&!e.target.closest('button');  // (the waveform under the steps: a plain drag selects there too)
   if(!prOK(id,p)||!(row||open||(grid&&e.shiftKey)))return;
   if(row||open)e.preventDefault();const q=e.altKey?4:1,s=stepAt(box,e.clientX,q);ad={id,box,q,s0:s,s1:s,moved:false,band:e.target.closest('[data-mxprband]')?.dataset.mxprband,ptr:e.pointerId}});
  window.addEventListener('pointermove',e=>{if(!ad||e.pointerId!==ad.ptr)return;
   if(!ad.box.isConnected){const nb=document.querySelector(`.mxsteps[data-mxwave="${CSS.escape(ad.id)}"]`);if(nb)ad.box=nb}  // (the row was drawn again under the drag: carry on in the new one)
   const s=stepAt(ad.box,e.clientX,ad.q);if(s===ad.s1&&!ad.moved)return;ad.s1=s;if(s!==ad.s0)ad.moved=true;if(!ad.moved)return;
   const L=+getComputedStyle(ad.box).getPropertyValue('--n')||16,a=Math.min(ad.s0,s),b=Math.max(ad.s0,s)+1/ad.q;
   let sel=ad.box.querySelector('.mxprsel');if(!sel){sel=document.createElement('span');sel.className='mxprsel';ad.box.appendChild(sel)}
   let tip=ad.box.querySelector('.trtip');if(!tip){tip=document.createElement('span');tip.className='trtip mxprtip';ad.box.appendChild(tip)}
   sel.style.left=(a/L*100)+'%';sel.style.width=((b-a)/L*100)+'%';tip.textContent=barTxt(a,b);tip.style.left=Math.max(0,Math.min(ad.box.clientWidth-tip.offsetWidth,a/L*ad.box.clientWidth))+'px'});
  const end=e=>{if(!ad||e.pointerId!==ad.ptr)return;const d=ad;ad=null;d.box.querySelectorAll('.mxprsel,.mxprtip').forEach(x=>x.remove());if(e.type!=='pointerup')return;
   if(d.moved){MX._prDragged=true;setTimeout(()=>{MX._prDragged=false},0);prOpen(d.id,Math.min(d.s0,d.s1),Math.max(d.s0,d.s1)+1/d.q);return}
   if(d.band){const [id,k]=d.band.split(':'),x=(MX.slots[id]?.pr||[])[+k];if(x)prOpen(id,x[0],x[1])}};
  window.addEventListener('pointerup',end);window.addEventListener('pointercancel',end)}
 document.addEventListener('pointerdown',e=>{if(st.tab!=='M'||!MX.find||!e.target.closest)return;if(e.target.closest(`.mxfind,.trmenu,[data-trmore],[data-mxfind],[data-mxsolo],[data-mxmute],[data-mxdb],[data-mxrow="${CSS.escape(MX.find.stem)}"] .trh`))return;MX.find=null;setTimeout(draw,0)},true);
 // ⌘S on this tab saves the mashup (not the sketch)
 window.addEventListener('keydown',e=>{if(st.tab!=='M'||!(e.metaKey||e.ctrlKey)||e.key.toLowerCase()!=='s')return;e.preventDefault();e.stopImmediatePropagation();const b=$('mxsave');if(b&&!b.disabled)b.click()},true);
 // space starts and stops the mashup (the strip while it is open), whatever control has the focus: it presses the play
 // button and nothing else. In a text or number box it is typed as usual.
 const textBox=el=>!!el&&(el.isContentEditable||el.tagName==='TEXTAREA'||el.tagName==='INPUT'&&!['range','checkbox','radio','button'].includes(el.type));
 let spaceDown=false;
 window.addEventListener('keydown',e=>{if(e.key!==' '||st.tab!=='M'||e.metaKey||e.ctrlKey||e.altKey||textBox(e.target))return;
  const b=$('pbplay')||$('mxplay');if(!b)return;
  e.preventDefault();e.stopImmediatePropagation();spaceDown=true;if(!e.repeat)b.click()},true);
 // a focused button, switch or list would act on the key's release
 window.addEventListener('keyup',e=>{if(e.key!==' '||!spaceDown)return;spaceDown=false;e.preventDefault();e.stopImmediatePropagation()},true);
 // ---------- the Step Slicer: a track that hops between drum layers, a step at a time
 // A slot: {stem:'skip', loops:[{track, bar0, n, k, artist, title}] (2..8 drums parts, each n bars long at the tempo, the
 //   whole kit), seq:[a loop's index, or -1 for a rest, a step of the cycle], res: 8|16|32 steps a bar, n: bars a cycle
 //   (1 for now; the server takes any), run:[min, max] steps randomize holds one loop, artist, title (the first loop's),
 //   and the usual mix fields}. Every loop plays all the time, in the mixer's phase, through the track's one chain; step s
 //   opens loop seq[s]'s gain and closes the others': the leaving loop's over the 4 ms before the step line, the entering
 //   loop's from the line (1 ms on drums, tops and low, 4 ms on pitched stems: skXin), so nothing a leaving loop plays after
 //   the line (the next hit in its song) leaks through; a run of steps on one loop is the loop itself and a hop is a cut.
 //   stems.skip_loop sums the same for the strip and the Live set.
 //   A lit step is a piece of its layer's audio: the chop it plays (l.order, "the chops" below) goes with it when it is moved or copied; its loop is re-cut, the gating above it unchanged.
 // what a Step Slicer's layers are: a stem, or 'low', the drums without their tops (the kit's low half) from songs that have Tops
 function skFrom(f){return ['drums','low','tops','bass','vocals','other'].includes(f)?f:'drums'}  // (declared, not const: mixNow can run before this line)
 const SK_FROMS=['drums','low','tops','bass','vocals','other'],skStem=f=>f==='low'?'drums':f,skPickStem=f=>f==='low'?'tops':f,skFromName=f=>f==='low'?'drums (low)':f;
 function skDens(d){return Number.isFinite(+d)&&d!==null&&d!==''?Math.max(0,Math.min(1,+d)):0.85}
 // level-matched loops: the loudness of what sounds (above -50 dBFS, as the sketchpad levels its lanes: skNorm) to 0.07 RMS,
 // at most ×6, the peaks held under 0.95 (stems.skip_gain is the same, so the strip and the Live set agree with the mixer)
 function skLoopGain(b){let s=0,n=0,pk=0;const g=Math.pow(10,-50/20);for(let c=0;c<b.numberOfChannels;c++){const d=b.getChannelData(c);for(let k=0;k<d.length;k+=8){const v=Math.abs(d[k]);if(v>pk)pk=v;if(v>g){s+=d[k]*d[k];n++}}}
  const rms=n?Math.sqrt(s/n):0.05;return Math.min(6,0.07/Math.max(rms,1e-4),0.95/Math.max(pk,1e-9))}
 function skRun(r){const a=Array.isArray(r)?r:[1,3],lo=Math.max(1,Math.min(64,Math.round(+a[0])||1)),hi=Math.max(lo,Math.min(64,Math.round(+a[1])||lo));return [lo,hi]}
 function skipLoops(p){return p&&Array.isArray(p.loops)?p.loops.map(l=>({track:l.track,bar0:l.bar0,n:p.n||1,k:l.k||1,semis:l.semis||0,order:skIsOrder(l.order,(p.n||1)*(p.res||16))&&!skNatural(l.order)?l.order.slice():undefined,artist:l.artist||'',title:l.title||''})):undefined}
 function skipReq(p){return {groove:gProf(),from:skFrom(p.from),n:p.n||1,res:p.res||16,seq:(p.seq||[]).slice(),...skMelody(p,true),loops:(p.loops||[]).map(l=>({track:l.track,bar0:l.bar0,n:p.n||1,k:l.k||1,semis:l.semis||0,...(skOrder(p,l)?{order:l.order.slice()}:{})}))}}
 // the slicer's drawn melody (static/slicetune.js): p.pitch, a note or null a step of the cycle, whichever layer plays it
 // ({n: semitones from the key's root, g: glide 0..1, w: chance, alts}), p.pseed (the seed of its per-pass draws) and
 // p.formant ('move': tape-style; else the formants kept). As saved (undefined when no step has a note), and the fields
 // a part carries (key: with the mixer's key, for a render request). The die, randomize and every chop gesture leave it be
 function skPitch(p){if(!p||!Array.isArray(p.pitch))return undefined;const cyc=(p.n||1)*(p.res||16);return window.SLICETUNE?window.SLICETUNE.clean(p.pitch,cyc):JSON.parse(JSON.stringify(p.pitch))}
 function skMelody(p,key){const t=skPitch(p);return t?{pitch:t,pseed:p.pseed>1?p.pseed:undefined,formant:p.formant==='move'?'move':undefined,...(key&&skFrom(p.from)==='vocals'?{key:skKey()}:{})}:{}}
 function skKey(){return MX.key||(MX.info&&MX.info.key)||''}
 // the chops: each layer's loop re-cut in another order. l.order[s] is the chop (the loop's own step) that plays at step s
 // of the cycle, or -1 for none there; a chop may sit in several places; left out when it is the song's own order (so an
 // older save reads and compares the same). A lit cell is a piece of an arrangement's audio: its layer (seq) and its chop
 // (order) at that step, drawn under it. Dragging, nudging, ⌥-dragging or ⌘D-ing a step takes its chop along (to another
 // layer's row: that layer's own chop there); a place its layer does not play holds its own chop (skTidy), so a click on
 // an empty cell puts the song's own sound there, the one drawn faint under it. A layer's name menu shuffles or restores it
 // the fade in of an entering loop or chop, from the line (stems.skip_xin): 1 ms where the stem is hits, 4 ms on pitched stems; the fade out is always the 4 ms before the line
 const skXin=f=>f==='drums'||f==='low'||f==='tops'?0.001:0.004;
 const skNatural=o=>!o||o.every((c,s)=>c===s);
 const skIsOrder=(o,cyc)=>Array.isArray(o)&&o.length===cyc&&o.every(c=>Number.isInteger(c)&&c>=-1&&c<cyc);
 // any array made an order of a cyc-step cycle: a place beyond the array, or holding what is not a chop of it, gets its own chop
 const skFixOrder=(o,cyc)=>Array.from({length:cyc},(_,s)=>{const c=Array.isArray(o)&&s<o.length?Math.round(+o[s]):s;return Number.isInteger(c)&&c>=-1&&c<cyc?c:s});
 // a layer's order (repaired in place when a save or a change left it short); null when it is the song's own
 function skOrder(p,l){if(!l||!Array.isArray(l.order))return null;const cyc=(p.n||1)*(p.res||16);if(!skIsOrder(l.order,cyc))l.order=skFixOrder(l.order,cyc);if(skNatural(l.order)){delete l.order;return null}return l.order}
 const skSetOrder=(l,o)=>{if(skNatural(o))delete l.order;else l.order=o};
 // the chop layer j plays at step s; one put there (the order made, or dropped when it is the song's own again)
 const skChopAt=(p,j,s)=>{const o=skOrder(p,p.loops[j]);return o?o[s]:s};
 function skPutChop(p,j,s,c){const l=p.loops[j];if(!l)return;const o=skOrder(p,l)?l.order.slice():Array.from({length:(p.n||1)*(p.res||16)},(_,k)=>k);o[s]=c;skSetOrder(l,o)}
 // every place a layer does not play back to its own chop, so what an empty cell would put there is what is drawn under it
 function skTidy(p){(p.loops||[]).forEach((l,j)=>{const o=skOrder(p,l);if(o)skSetOrder(l,o.map((c,s)=>(p.seq||[])[s]===j?c:s))})}
 // a shuffle: every chop once, in a random order
 function skShuffled(cyc){const a=Array.from({length:cyc},(_,s)=>s);for(let i=a.length-1;i>0;i--){const r=Math.floor(Math.random()*(i+1));[a[i],a[r]]=[a[r],a[i]]}return a}
 // what the lane's gestures edit: the sequence, a row a layer
 function skGrid(id){const p=MX.slots[id];return p?.loops?{p,arr:p.seq,rows:p.loops.length}:null}
 const skEdited=id=>skChanged(id);
 // an order as runs of chops that follow each other in the loop: [[first step, steps, the chop it starts at]]; a place with
 // no chop is no run; a run over the cycle's end joins the one at its start, so one run over the whole cycle (the song's
 // order, or a rotation of it) has no seam
 function skChopRuns(order){const cyc=order.length,runs=[];for(let s=0;s<cyc;s++){const c=order[s];if(!(c>=0))continue;const l=runs[runs.length-1];if(l&&l[0]+l[1]===s&&(l[2]+l[1])%cyc===c)l[1]++;else runs.push([s,1,c])}
  if(runs.length>1){const f=runs[0],l=runs[runs.length-1];if(f[0]===0&&l[0]+l[1]===cyc&&(l[2]+l[1])%cyc===f[2]){runs.shift();l[1]+=f[1]}}return runs}
 // a layer's loop re-cut in its order, the server's arithmetic (stems.skip_loop's runs): each run's samples placed at its steps,
 // faded out over the 4 ms before its last line and in from its first line (skXin), so nothing a chop's song plays after it
 // (the next hit) leaks past the line
 function skReorder(buf,order,xin){const cyc=order.length,N=buf.length,X=Math.max(2,Math.round(0.004*buf.sampleRate)),XI=Math.max(2,Math.round(xin*buf.sampleRate)),out=AC.createBuffer(buf.numberOfChannels,N,buf.sampleRate);
  for(const [s0,L,c0] of skChopRuns(order)){const a=Math.round(s0*N/cyc),b=Math.round((s0+L)*N/cyc),n=b-a,src=Math.round(c0*N/cyc);
   for(let ch=0;ch<buf.numberOfChannels;ch++){const y=buf.getChannelData(ch),o=out.getChannelData(ch);
    for(let i=0;i<n;i++){let w=1;if(L<cyc){if(i<XI)w*=(i+0.5)/XI;if(i>=n-X)w*=(n-i-0.5)/X}o[(((a+i)%N)+N)%N]+=y[(((src+i)%N)+N)%N]*w}}}
  return out}
 // what a layer plays (and what its picture draws): its loop as rendered, or that loop re-cut in its order, made once per loop and order
 function skBuf(p,l){const o=skOrder(p,l);if(!o||!l._buf)return l._buf;const key=l._bk+'|'+o.join(',');if(l._pk!==key){l._pb=skReorder(l._buf,o,skXin(skFrom(p.from)));l._pk=key}return l._pb}
 // the drawn melody on a vocals slicer (static/slicetune.js has the model, the resolver and the engine; the strip and
 // the Live set do the same on the server, mix/slicetune.py). While the slicer has a melody each layer plays a pass of
 // its cycle at a time (skipTick): as each pass is scheduled the melody is resolved for that pass (seeded by it, so a
 // note's chances draw anew each time), sung by the layer in its own register, and the layer plays that pass's bake,
 // asked of the worker passes ahead; a pass whose bake is not back in time plays as it is, never late. Passes that
 // resolve the same share a bake.
 // SKT.slow: milliseconds the worker waits before each bake (a test's slow worker); SKT.log: the passes as scheduled
 const SKT={worker:null,jobs:new Map(),reg:new Set(),job:0,slow:0,log:[]};
 {const base=((document.currentScript&&document.currentScript.src)||'').replace(/studio\.js(\?.*)?$/,'')||'studio/';
  try{const s=document.createElement('script');s.src=base+'slicetune.js';document.head.appendChild(s)}catch(e){}
  try{SKT.worker=new Worker(base+'slicetune.js');SKT.worker.onmessage=e=>skTuneDone(e.data);SKT.worker.onerror=()=>{SKT.worker=null}}catch(e){SKT.worker=null}}
 function skTunes(p){return skFrom(p.from)==='vocals'&&!!skPitch(p)}
 // the song's pitch on the layer's own loop (api/stems/contour, the render's request): asked once per render; null until it is in
 function skContour(l){if(!l._bk||!l._rq)return null;if(l._ct&&l._ct.key===l._bk)return l._ct.hz?l._ct:null;
  const c=l._ct={key:l._bk,hz:null};api('api/stems/contour',l._rq).then(r=>{if(l._ct===c){c.hop=r.hop;c.hz=Float64Array.from(r.hz);mdSoon()}}).catch(e=>{if(l._ct===c)c.err=e.message});return null}
 // pass k of layer l, tuned: its bake when it is back, else null (asked for now, if it hasn't been)
 function skTuneFor(p,l,k){const T=window.SLICETUNE;if(!T||!SKT.worker||!l._buf||!skTunes(p))return null;const ct=skContour(l);if(!ct)return null;
  const cyc=(p.n||1)*(p.res||16),root=T.rootOf(skKey());if(ct.root!==root){ct.root=root;ct.anc=T.anchor(ct.hz,root)}
  const res=T.resolve(p.pitch,p.pseed||1,cyc,k,ct.anc);if(!res)return null;
  const mode=p.formant==='move'?'move':'keep',B=skBuf(p,l),o=skOrder(p,l),bk=l._bk+'|'+(o?o.join(','):''),h=bk+'#'+mode+T.sig(res),C=l._tc||(l._tc=new Map());
  if(C.has(h)){const v=C.get(h);C.delete(h);C.set(h,v);return v.buf||null}
  if(!SKT.reg.has(bk)){if(!ct.m)ct.m=T.prep(ct.hz);const chs=[];for(let c=0;c<B.numberOfChannels;c++)chs.push(B.getChannelData(c).slice());
   SKT.worker.postMessage({type:'buf',key:bk,chs,sr:B.sampleRate,m:T.reorder(ct.m,ct.hop,B.sampleRate,B.length,o),hop:ct.hop},chs.map(c=>c.buffer));if(SKT.reg.size>64)SKT.reg.clear();SKT.reg.add(bk)}
  const job=++SKT.job,v={buf:null,job};C.set(h,v);while(C.size>8)C.delete(C.keys().next().value);
  SKT.jobs.set(job,{l,h,v,sr:B.sampleRate});SKT.worker.postMessage({type:'bake',job,key:bk,res,mode,delay:SKT.slow||0});return null}
 // for the console and the tests: CRATE.skTune.set(id, steps) gives a slicer its melody (steps[s]: null, or {n, g, w,
 // alts}) and keeps it as an edit does (saved, undoable); resolve(id, j, pass): layer j's targets that pass
 SKT.set=(id,steps)=>{const p=MX.slots[id];if(!p?.loops)return false;const t=window.SLICETUNE?window.SLICETUNE.clean(steps,(p.n||1)*(p.res||16)):steps;if(t)p.pitch=t;else delete p.pitch;skChanged(id);return true};
 SKT.resolve=(id,j,k)=>{const p=MX.slots[id],l=p?.loops?.[j],T=window.SLICETUNE,ct=l&&skContour(l);return ct&&T?T.resolve(p.pitch,p.pseed||1,(p.n||1)*(p.res||16),k,T.anchor(ct.hz,T.rootOf(skKey()))):null};
 function skTuneDone(d){const j=SKT.jobs.get(d.job);SKT.jobs.delete(d.job);if(!j)return;
  if(d.missing){SKT.reg.delete(d.key);if(j.l._tc&&j.l._tc.get(j.h)===j.v)j.l._tc.delete(j.h);return}   // (the worker let the audio go: sent again next time)
  const b=AC.createBuffer(d.chs.length,d.chs[0].length,j.sr);d.chs.forEach((c,i)=>b.copyToChannel(c,i));j.v.buf=b;j.v.ms=d.ms}
 // a new sequence: runs of run[0]..run[1] steps, each on a layer drawn at random (the one just left included: with two
 // layers and a run of 1 every 16th is a coin toss, not an alternation), then
 // thinned to the density
 function skipRandom(count,steps,run,dens){const [lo,hi]=skRun(run),seq=[];
  while(seq.length<steps){const len=lo+Math.floor(Math.random()*(hi-lo+1)),j=count>0?Math.floor(Math.random()*count):-1;
   for(let i=0;i<len&&seq.length<steps;i++)seq.push(j)}
  return skDensify(seq,count,skDens(dens))}
 // the runs of a sequence: [[start, length, loop], ...]
 const skRuns=seq=>{const out=[];for(let s=0;s<seq.length;s++){const l=out[out.length-1];if(l&&l[2]===seq[s])l[1]++;else out.push([s,1,seq[s]])}return out};
 // the share of the cycle that plays, kept in whole runs: too many hits and runs go to rests (the one that would
 // overshoot cut at its end); too few and rests fill with a loop, not the one either side when there is a choice
 function skDensify(seq,count,dens){const out=seq.slice(),target=Math.round(dens*out.length);if(count<1){out.fill(-1);return out}
  const shuffle=a=>{for(let i=a.length-1;i>0;i--){const r=Math.floor(Math.random()*(i+1));[a[i],a[r]]=[a[r],a[i]]}return a};
  let h=out.filter(j=>j>=0).length;
  if(h>target)for(const [a,len] of shuffle(skRuns(out).filter(r=>r[2]>=0))){if(h<=target)break;const cut=Math.min(len,h-target);for(let s=a+len-cut;s<a+len;s++)out[s]=-1;h-=cut}
  else if(h<target)for(const [a,len] of shuffle(skRuns(out).filter(r=>r[2]<0))){if(h>=target)break;const fill=Math.min(len,target-h),before=out[a-1],after=out[a+len];let j,tries=0;do{j=Math.floor(Math.random()*count)}while(count>1&&(j===before||j===after)&&tries++<8);for(let s=a;s<a+fill;s++)out[s]=j;h+=fill}
  return out}
 // the mixer's state with this track's loops in it as drums parts, so the dice leaves their songs out as it does the other tracks'
 function skipState(id,loops,from){const s=state();loops.forEach((l,i)=>{s.slots[id+'~'+i]={stem:skStem(skFrom(from)),track:l.track,bar0:l.bar0,n:l.n||1,k:l.k||1,off:0}});return s}
 const skLoopOf=(q,n,speed=1)=>({track:q.track,bar0:q.bar0,n,k:(q.k||1)*speed,semis:q.semis||0,artist:q.artist||'',title:q.title||''});
 async function skipDeal(id,count,n,rec,via,have,from,speed){const loops=have.slice();speed=speed||1;from=skFrom(from);
  for(let i=loops.length;i<count;i++){let r;try{r=await api('api/stems/pick',{stem:skPickStem(from),slot:id,state:skipState(id,loops,from),avoid:rec.filter(Number.isInteger).slice(-60),n,deal:via,fav:!!MX.favOnly})}catch(e){toast('mashup: '+e.message);loops.err=true;break}
   if(!r||!r.part){if(r&&r.favs!=null)loops.favs=r.favs;break}const q=r.part;loops.push(skLoopOf(q,n,speed));rec.push(q.track);if(rec.length>80)rec.splice(0,rec.length-80)}
  try{localStorage.setItem('dcStemsRecent',JSON.stringify(MX.recent))}catch(e){}
  return loops}
 // one row's die: another loop of the stem for that row alone (the others, and the sequence, stay)
 async function skipDealOne(id,j){const p=MX.slots[id];if(!p?.loops||!p.loops[j]||p.lock)return;const rec=MX.recent[id]||(MX.recent[id]=[]),from=skFrom(p.from);
  let r;try{r=await api('api/stems/pick',{stem:skPickStem(from),slot:id,state:state(),avoid:rec.filter(Number.isInteger).slice(-60),n:p.n||1,deal:'dice',fav:!!MX.favOnly})}catch(e){toast('mashup: '+e.message);return}
  if(MX.slots[id]!==p||!p.loops[j])return;if(!r||!r.part){toast(r&&r.favs!=null?favMiss(id,r.favs):`no other ${skFromName(from)} part fits this tempo${PITCHED.has(from)?' and key':''}`);return}
  const o=p.loops[j].order;p.loops[j]=skLoopOf(r.part,p.n||1,TR.speedOf(p));if(o)p.loops[j].order=o;rec.push(r.part.track);if(rec.length>80)rec.splice(0,rec.length-80);try{localStorage.setItem('dcStemsRecent',JSON.stringify(MX.recent))}catch(e){}
  if(j===0){p.artist=p.loops[0].artist;p.title=p.loops[0].title}hpush(id);await sync()}
 // a row taken out (×): the loops after it move up, its steps fill back to the density with the loops that stay
 function skipRemoveLoop(id,j){const p=MX.slots[id];if(!p?.loops||p.loops.length<2||!p.loops[j])return;p.loops.splice(j,1);
  p.seq=skDensify((p.seq||[]).map(x=>x===j?-1:x>j?x-1:x),p.loops.length,skDens(p.density));if(j===0){p.artist=p.loops[0].artist;p.title=p.loops[0].title}MX.skSel=null;hpush(id);skChanged(id)}
 // the die: new loops (as many as before), the sequence kept, as a rack keeps its pattern through a new kit
 async function skipRoll(id,quiet,via){const old=MX.slots[id];if(old&&old.lock&&via!=='role'&&via!=='from')return;
  const rec=MX.recent[id]||(MX.recent[id]=[]),n=old&&old.loops&&old.n>0?old.n:1,speed=TR.speedOf(old),res=old&&[8,16,32].includes(old.res)?old.res:16,run=skRun(old&&old.run),dens=skDens(old&&old.density),from=skFrom(old&&old.from),count=old&&old.loops&&old.loops.length?old.loops.length:4;  // (a slicer left empty deals four again)
  const keep=old?{db:old.db,mute:old.mute,solo:old.solo,...BLEND.fxFields(old),eq:old.eq,dly:old.dly,dt:old.dt,fb:old.fb,eqOn:old.eqOn,dlyOn:old.dlyOn,rev:old.rev,revOn:old.revOn,speed:old.speed,_c:old._c,...(old.loops&&old.n===n?skMelody(old):{})}:{db:-2};  // (the melody too: the die deals new voices to sing it)
  if(has(old)&&!(MX.hist[id]||[]).length)hpush(id);
  const loops=await skipDeal(id,count,n,rec,via||'dice',[],from,speed);
  if(MX.slots[id]!==old)return;  // (the track went or changed while the loops were picked)
  if(!loops.length&&loops.favs!=null){if(!quiet)toast(favMiss(id,loops.favs));return 'fav'}  // (favorites only, none fits: the slicer keeps its loops)
  if(!loops.length&&!quiet&&!loops.err)toast(`no ${skFromName(from)} part fits this tempo${PITCHED.has(from)?' and key':''}: try another tempo, or prepare more songs${from==='low'||from==='tops'?' (digitalcrate stems --tops-only makes Tops for songs that lack them)':''}`);
  const cyc=n*res,seq=old&&old.loops&&Array.isArray(old.seq)&&old.seq.length===cyc&&old.seq.some(j=>j>=0&&j<loops.length)?old.seq.map(j=>j<loops.length?j:-1):skipRandom(loops.length,cyc,run,dens);
  loops.forEach((l,j)=>{const o=old?.loops?.[j]?.order;if(skIsOrder(o,cyc)&&!skNatural(o))l.order=o.slice()});  // (each row's order kept through the deal, as the sequence is)
  stopSrc(id);  // (the old loops played on while the new ones were picked; their voices go with their slot)
  MX.slots[id]=Object.assign(keep,{stem:'skip',from,loops,seq,res,n,run,density:dens,artist:loops[0]?.artist||'',title:loops[0]?.title||'',since:performance.now(),_next:null});
  MX.skSel=null;hpush(id);await sync()}
 // each loop rendered at the tempo, the whole kit, n bars (stems.render), decoded once per tempo and length
 async function syncSkip(id,p,current,info){const owns=()=>current()&&MX.slots[id]===p;p.err=null;const bpm=MX.bpm,n=p.n||1,from=skFrom(p.from),pitched=PITCHED.has(from);
  p.loops.forEach((l,i)=>{const s=info&&info.slots&&info.slots[id+'~'+i];if(s&&Number.isFinite(+s.semis))l.semis=+s.semis});
  const gp=gProf(null,info),want=l=>[from,l.track,l.bar0,n,l.k||1,pitched?l.semis||0:0,bpm].join('|')+gSig(gp);
  if(p.loops.some(l=>!(l._buf&&l._bk===want(l)))){p._loading=true;hint(id)}
  await Promise.all(p.loops.map(async l=>{const key=want(l);if(l._buf&&l._bk===key)return;
   const rq={track:l.track,stem:skStem(from),bar0:l.bar0,n,k:l.k||1,bpm,semis:pitched?l.semis||0:0,whole:from==='drums'||undefined,groove:gp};
   try{const r=await api('api/stems/render',rq);const b=await decode(url(r.url));if(owns()&&want(l)===key){l._buf=b;l._bk=key;l._rq=rq;l._gain=skLoopGain(b);delete l._err}}catch(e){if(owns())l._err=e.message}}));
  if(skTunes(p))p.loops.forEach(l=>skTuneFor(p,l,0));   // (a sung layer's contour, and its first pass, asked before it plays)
  if(owns()){p._loading=false;if(p._c)apply(id)}}
 // the voices (osTick calls this): a looping source a loop, started on the mixer's phase through the track's chain,
 // its gain gated on the step clock a little ahead: open where its loop owns the step, shut elsewhere; it shuts over the
 // 4 ms before a line it loses and opens from a line it takes (skXin), as the server's render does. A loop that went, or
 // whose audio or the clock changed, is dropped; a new one joins
 function skipTick(now){MX.order.forEach(id=>{const p=MX.slots[id];if(role(id)!=='skip'||!p||!p.loops||!(p.seq||[]).length)return;
   if(!p._c){chain(id);apply(id)}const res=p.res||16,sl=barLenM()/res,cyc=p.seq.length,X=0.004,XI=skXin(skFrom(p.from)),S=p._sk||(p._sk=[]);
   for(let i=S.length-1;i>=0;i--){const e=S[i];if(!p.loops.includes(e.l)||e.buf!==skBuf(p,e.l)||e.sl!==sl||e.t0!==MX.t0||!!e.passes!==skTunes(p)){skVoiceStop(e);S.splice(i,1)}}
   p.loops.forEach((l,i)=>{if(!l._buf||S.some(e=>e.l===l))return;const B=skBuf(p,l),when=Math.max(now+0.03,MX.t0),d=B.duration,g=AC.createGain(),tuned=skTunes(p);
    const norm=AC.createGain();norm.gain.value=l._gain||1;g.connect(norm);norm.connect(p._c.in);const k=Math.floor((when-MX.t0)/sl+1e-6),v=k>=0&&p.seq[((k%cyc)+cyc)%cyc]===i?1:0;
    g.gain.setValueAtTime(v,when);if(tuned){S.push({l,g,buf:B,v,k,t:when,sl,t0:MX.t0,passes:new Map()});return}   // (its passes: below)
    const src=AC.createBufferSource();src.buffer=B;src.loop=true;src.connect(g);try{src.start(when,(((when-MX.t0)%d)+d)%d)}catch(e){return}S.push({l,src,g,buf:B,v,k,t:when,sl,t0:MX.t0})});
   // a sung layer (the slicer has a melody): each pass of its cycle its own source, started on the pass's line (or where the voice joins) and
   // stopped on the next, playing that pass's bake when it is back and the layer as it is when not; bakes asked 2 passes ahead
   S.forEach(e=>{if(!e.passes)return;const d=e.buf.duration,j=p.loops.indexOf(e.l),k0=Math.floor((Math.max(e.t,now)-MX.t0)/d),k1=Math.floor((now+0.25-MX.t0)/d);
    for(let k=k0;k<=k1;k++){if(e.passes.has(k))continue;const ps=MX.t0+k*d,pe=ps+d,st=Math.max(ps,e.t,AC.currentTime+0.005);if(st>=pe-0.001)continue;
     const tb=skTuneFor(p,e.l,k),src=AC.createBufferSource();src.buffer=tb||e.buf;src.connect(e.g);try{src.start(st,st-ps);src.stop(pe)}catch(x){continue}
     e.passes.set(k,{src,tuned:!!tb,end:pe});SKT.log.push({id,j,pass:k,tuned:!!tb,at:st});if(SKT.log.length>400)SKT.log.shift()}
    for(let k=k0;k<=k0+2;k++)skTuneFor(p,e.l,k);
    e.passes.forEach((x,k)=>{if(x.end<now-0.1)e.passes.delete(k)})});
   const K=Math.ceil((now+0.25-MX.t0)/sl);
   S.forEach(e=>{const i=p.loops.indexOf(e.l);for(let k=e.k+1;k<=K;k++){if(k<0)continue;const want=p.seq[((k%cyc)+cyc)%cyc]===i?1:0;if(want===e.v)continue;const t=MX.t0+k*sl;
     if(want){const t0=Math.max(e.t,t);e.g.gain.setValueAtTime(0,t0);e.g.gain.linearRampToValueAtTime(1,t0+XI)}else{const t0=Math.max(e.t,t-X);e.g.gain.setValueAtTime(1,t0);e.g.gain.linearRampToValueAtTime(0,Math.max(t0+0.0005,t))}e.v=want}e.k=Math.max(e.k,K)})})}
 const skVoiceStop=(e,t=AC.currentTime)=>{try{e.g.gain.cancelScheduledValues(t);e.g.gain.setTargetAtTime(0,t,0.006);if(e.src)e.src.stop(t+0.05)}catch(x){}
  if(e.passes)e.passes.forEach(x=>{try{x.src.stop(t+0.05)}catch(_){}})};
 function skipStop(p,when){if(!p||!p._sk)return;const t=when||AC.currentTime;p._sk.forEach(e=>skVoiceStop(e,t));p._sk=null}
 const skTip=(res,k)=>`bar ${Math.floor(k/res)+1}, beat ${Math.floor(k%res/(res/4))+1}${k%(res/4)?' + '+(k%(res/4))+'/'+res:''}`;
 function skSel(id){const s=MX.skSel;return s&&s.id===id?s.steps:new Set()}
 function skSetSel(id,steps){MX.skSel=steps&&steps.size?{id,steps}:null}
 function skipRow(id,p,{open,name,die,more,shut}){const n=p.n||1,res=p.res||16,cyc=n*res,L_=p.loops||[],seq=p.seq||[],run=skRun(p.run),dens=skDens(p.density),from=skFrom(p.from),mn=MX.skMenu&&MX.skMenu.id===id&&L_[MX.skMenu.j]?MX.skMenu.j:null,recut=L_.filter(l=>skOrder(p,l)).length,sel=skSel(id);
  const sm=`<span class="trgroup trsm"><button class="tbtn${p.solo?' on':''}" data-mxsolo="${id}" title="solo (⌘-click to add)">S</button><button class="tbtn${p.mute?' on':''}" data-mxmute="${id}" title="mute">M</button></span>`;
  const history=`<button class="tbtn" data-mxhist="${id}:-1" title="back to the previous layers" ${(MX.hpos[id]??-1)>0?'':'disabled'}>↶</button>
    <button class="tbtn" data-mxhist="${id}:1" title="forward again" ${(MX.hpos[id]??-1)<(MX.hist[id]||[]).length-1?'':'disabled'}>↷</button>`;
  const hops=seq.reduce((a,j,i)=>a+(j>=0&&j!==(i?seq[i-1]:seq[cyc-1])?1:0),0),rests=seq.filter(j=>j<0).length;
  const sub=p._loading?'rendering…':L_.length?`${L_.length} layer${L_.length===1?'':'s'} · ${hops} hop${hops===1?'':'s'}${rests?` · ${rests} rest${rests===1?'':'s'}`:''}${recut?` · ${recut} layer${recut===1?'':'s'} re-cut`:''}${TR.speedOf(p)!==1?` · ${TR.speedText(TR.speedOf(p))}`:''}${from==='vocals'&&mdCount(p)?` · ${mdCount(p)} note${mdCount(p)===1?'':'s'}`:''}`:'no layers: the die deals them';
  const src=`<div class="mxsrc trsrc" title="hops between drum layers, a step at a time: each step plays its layer from that step's own place · ${sub}"><span class="sub">${sub}</span></div>`;
  const settings=`<select data-sklen="${id}" aria-label="Length" title="length: how many bars each layer is cut to from its song, and how long the sequence runs (a longer one repeats the steps, a shorter one cuts them; the density and run stay)">${[1,2,4,8,16].map(l=>`<option value="${l}" ${n===l?'selected':''}>${l} bar${l===1?'':'s'}</option>`).join('')}</select>
    <select data-skfrom="${id}" title="the stem its layers are: changing it deals new ones, the sequence stays">${SK_FROMS.map(x=>`<option value="${x}" ${from===x?'selected':''}>${ICON[skStem(x)]} ${skFromName(x)}</option>`).join('')}</select>
    <select data-skcount="${id}" title="how many layers it hops between (more: dealt now; fewer: the last ones go, their steps to the rest)">${[1,2,3,4,5,6,7,8].map(c=>`<option value="${c}" ${(L_.length||4)===c?'selected':''}>${c} layer${c===1?'':'s'}</option>`).join('')}</select>
    <select data-skres="${id}" title="step size: how often it can hop">${[[8,'1/8'],[16,'1/16'],[32,'1/32']].map(([v,l])=>`<option value="${v}" ${res===v?'selected':''}>${l}</option>`).join('')}</select>`;
  const dsl=`<label class="skdens" title="how much of the cycle plays: down, whole runs become rests; up, rests fill with a layer"><span class="mxlab">density</span><input type="range" min="0" max="1" step="0.05" value="${dens}" data-skdens="${id}" aria-label="Density"><output>${Math.round(dens*100)}%</output></label>`;
  const rnd=`<span class="trgroup skrun" title="a run: how many steps randomize stays on one layer, at least and at most"><span class="mxlab">run</span><input type="number" min="1" max="64" value="${run[0]}" data-skrun="${id}:0" aria-label="Shortest run, in steps">–<input type="number" min="1" max="64" value="${run[1]}" data-skrun="${id}:1" aria-label="Longest run, in steps"></span><button type="button" class="tbtn trfine" data-skrand="${id}" title="a new sequence: runs of ${run[0]===run[1]?run[0]:run[0]+' to '+run[1]} step${run[1]===1?'':'s'} on one layer, ${Math.round(dens*100)}% of the cycle playing">randomize</button>`;
  const mix=`<input type="range" min="-24" max="6" step="0.5" value="${p.db||0}" data-mxdb="${id}" aria-label="Volume" title="${dbv(p.db)} · double-click for 0 dB">`;
  const rowHTML=(l,j,o)=>`<div class="mxskr"><b class="mxskl" title="${esc(l.artist||'')} — ${esc(l.title||'')}${l._err?' · failed: '+esc(l._err):''}"><button type="button" class="skdie" data-skdie="${id}:${j}" aria-label="New layer for this row" title="another ${skFromName(from)} layer for this row (the others stay)" ${p.lock?'disabled':''}>${TR.DIE}</button><button type="button" class="skname${mn===j?' on':''}" data-skmenu="${id}:${j}" aria-haspopup="menu" aria-expanded="${mn===j}" title="its chops: shuffle them, or the song's order">${esc(l.artist||'')}${l.artist&&l.title?' — ':''}${esc(l.title||'')}</button><button type="button" class="skx" data-skx="${id}:${j}" aria-label="Take this layer out" title="take this layer out: its steps go to the others" ${L_.length<2?'disabled':''}>×</button></b><div class="mxsks" style="--n:${cyc}"><canvas class="mxskw" data-skwave="${id}:${j}"></canvas>${Array.from({length:cyc},(_,k)=>`<i class="mxskc${seq[k]===j?' on':''}${sel.has(k)&&seq[k]===j?' sel':''}${o&&o[k]!==k?' mv':''}${k%res===0?' b':k%(res/4)===0?' q':''}" data-skcell="${id}:${j}:${k}" title="${skTip(res,k)}${seq[k]===j&&o&&o[k]!==k?(o[k]<0?' · plays nothing here':' · plays its '+skTip(res,o[k])):''}${seq[k]===j?' · this loop':''}"></i>`).join('')}</div></div>`;
  const menu=mn==null?'':`<div class="trmenu skmenu" role="menu" style="top:${4+(mn+1)*23}px"><button type="button" role="menuitem" data-skshuf="${id}:${mn}">Shuffle its chops</button><button type="button" role="menuitem" data-skorder="${id}:${mn}" ${skOrder(p,L_[mn])?'':'disabled'}>Song's order</button></div>`;
  const lane=`<div class="mxsklane" data-sklane="${id}" tabindex="0" aria-label="Step Slicer steps" title="each lit step is a piece of its layer's audio · click a step: that layer plays there · drag a step: its sound goes with it (to another layer: that layer's own) · ⌥-drag or ⌘D: a copy · double-click, Backspace: take it out · ⇧-click, a drag across empty steps: more of them · a layer's name: shuffle its chops${from==='vocals'?' · moving or randomizing chops changes what is sung, not the melody; a note\'s chances vary the tune each pass, never the audio':''}">${L_.length?L_.map((l,j)=>rowHTML(l,j,skOrder(p,l))).join(''):'<span class="sub">no layers yet: the die deals them</span>'}${menu}${L_.length?`<i class="mxrkph" data-rkph="${id}" style="--o:113px"></i>`:''}</div>${from==='vocals'&&L_.length?mdStripHTML(id,p):''}`;
  return `${open}<div class="trh">${name}${sm}<span class="trgroup trpick">${die}${history}</span>${src}${rateHTML(id,p)}<div class="trbars">${settings}</div><span class="trgroup">${dsl+rnd}</span><span class="trgroup">${mix}</span>${more}${shut}</div>${lane}${TR.actions(id)}${TR.dock(id)}</div>${BLEND.cpHTML(id)}`}
 // each loop's picture under its steps (drawn after the mixer is, as the rack's pad pictures are)
 function skipWaves(){const colOf=c=>{const row=c.closest('[data-mxrow]');return (row&&getComputedStyle(row).getPropertyValue('--trcol').trim())||'#d96c6c'};
  document.querySelectorAll('canvas[data-skwave]').forEach(c=>{const [id,j]=c.dataset.skwave.split(':'),p=MX.slots[id],l=p?.loops?.[+j];if(!l||!l._buf)return;skWave(c,skBuf(p,l),colOf(c))});mdDrawAll()}
 function skWave(canvas,buf,col){const dpr=window.devicePixelRatio||1,w=canvas.clientWidth,h=canvas.clientHeight;if(!w||!h)return;canvas.width=Math.round(w*dpr);canvas.height=Math.round(h*dpr);const g=canvas.getContext('2d');g.setTransform(dpr,0,0,dpr,0,0);g.clearRect(0,0,w,h);
  const a=buf.getChannelData(0),i0=0,step=a.length/w,peaks=new Float32Array(w);let max=0;
  for(let x=0;x<w;x++){const end=i0+Math.floor((x+1)*step);for(let i=i0+Math.floor(x*step);i<end;i+=3)peaks[x]=Math.max(peaks[x],Math.abs(a[i]));max=Math.max(max,peaks[x])}
  g.fillStyle=col;for(let x=0;x<w;x++){const amp=Math.max(1,peaks[x]/(max||1)*h);g.fillRect(x,(h-amp)/2,1,amp)}}
 // ---------- the melody strip: on a vocals slicer, one strip under the layer rows where its melody (p.pitch, the
 // drawn Tune: skPitch) is painted like an envelope, its steps the lane's. Painting takes each step crossed to the
 // key's note under the pointer (⌥: any semitone); double-click a note: sung as it is again; scroll on a note: a scale
 // degree (the selected ones together); the jump between two notes dragged sideways: a glide over that many steps
 // (back, or a double-click on the slope: hard again). Focused: ←→ move the selected notes, ↑↓ a degree, ⌘D a copy
 // after them, Backspace out. Drawn: the notes in the track's colour (fainter under 100% chance), slopes for glides,
 // gaps where it is sung as is, the voice's own pitch (whichever layer plays each step, in its register) faint
 // behind, the playhead through it. Chances, the glide as a number and the formants: the track's Pitch editor (mdHTML)
 var MD_SCALES={major:[0,2,4,5,7,9,11],minor:[0,2,3,5,7,8,10]},MD_SHARP=['C','C♯','D','D♯','E','F','F♯','G','G♯','A','A♯','B'],MD_FLAT=['C','D♭','D','E♭','E','F','G♭','G','A♭','A','B♭','B'];
 function mdKey(){const k=String(skKey()||'').trim(),m=/^([A-Ga-g])([#b♯♭]?)\s*(.*)$/.exec(k);if(!m)return {root:null,minor:false,name:'no key',flat:false};
  const root=window.SLICETUNE?window.SLICETUNE.rootOf(k):null,rest=m[3].toLowerCase(),minor=(rest==='m'||rest.startsWith('min'))&&!rest.startsWith('maj');
  const flat=m[2]==='b'||m[2]==='♭'||(minor?[2,7,0,5,10,3]:[5,10,3,8,1,6]).includes(root);return {root,minor,flat,name:`${m[1].toUpperCase()}${signs('C'+m[2]).slice(1)} ${minor?'minor':'major'}`}}
 // (declared, not const: a draw can run before these lines, as mixNow can)
 function mdInKey(n,K){return K.root==null||MD_SCALES[K.minor?'minor':'major'].includes(((Math.round(n)%12)+12)%12)}
 function mdName(n,K){if(K.root==null)return `${n>0?'+':''}${n}`;const r=Math.round(n),c=Math.round((n-r)*100);return (K.flat?MD_FLAT:MD_SHARP)[((K.root+r)%12+12)%12]+(c?` ${c>0?'+':''}${c}¢`:'')}
 // the key's note nearest nf (⌥: the nearest semitone); a scale degree up (d 1) or down (-1) from n
 function mdSnap(nf,K,any){if(any||K.root==null)return Math.round(nf);let best=null;for(let n=Math.floor(nf)-2;n<=Math.ceil(nf)+2;n++)if(mdInKey(n,K)&&(best===null||Math.abs(n-nf)<Math.abs(best-nf)))best=n;return best??Math.round(nf)}
 function mdDegree(n,d,K){let m=Math.round(n);if(m!==n&&(d>0?m<n:m>n)&&mdInKey(m,K))return m;for(let i=0;i<12;i++){m+=d;if(mdInKey(m,K))return m}return Math.round(n)+d}
 function mdCount(p){return Array.isArray(p.pitch)?p.pitch.filter(Boolean).length:0}
 function mdSel(id){return MX.mdSel&&MX.mdSel.id===id?MX.mdSel.steps:new Set()}
 function mdSetSel(id,steps){MX.mdSel=steps&&steps.size?{id,steps}:null}
 function mdOK(id,p){return role(id)==='skip'&&!!p?.loops&&skFrom(p.from)==='vocals'}
 function mdStripHTML(id,p){const K=mdKey(),n=mdCount(p);
  return `<div class="mxskmel" data-mxskmel="${id}"><b class="mxskl mxskml" title="the melody its vocal layers are sung to, in ${esc(K.name)} · paint across it: each step takes the note under the pointer (⌥: any semitone) · double-click a note: sung as it is again · scroll on a note: a scale degree · drag the jump between two notes sideways: a glide · click it, then ←→ ↑↓, ⌘D, Backspace · chances, glide and formants: the Pitch editor">melody · ${esc(K.name)}</b><div class="mxskm" data-skmel="${id}" tabindex="0" role="img" aria-label="Melody, ${n} note${n===1?'':'s'}"><canvas data-skmelc="${id}"></canvas></div><i class="mxrkph" data-rkph="${id}" style="--o:113px"></i></div>`}
 // the notes the strip spans: two octaves round the root, more when the melody goes further
 function mdRange(p){let lo=-12,hi=12;(p.pitch||[]).forEach(st=>{if(!st)return;[st,...(st.alts||[])].forEach(o=>{lo=Math.min(lo,Math.floor(o.n)-1);hi=Math.max(hi,Math.ceil(o.n)+1)})});return {lo,hi}}
 function mdGeo(id,G){const el=document.querySelector(`[data-skmel="${CSS.escape(id)}"]`),p=MX.slots[id];if(!el||!p)return null;const r=el.getBoundingClientRect(),cyc=(p.n||1)*(p.res||16),R=G||mdRange(p),pad=4,h=r.height-2*pad;
  return {el,p,r,cyc,R,sw:r.width/cyc,y:n=>pad+(R.hi-n)/(R.hi-R.lo)*h,n:y=>R.hi-(y-pad)/h*(R.hi-R.lo),step:x=>Math.max(0,Math.min(cyc-1,Math.floor(x/(r.width/cyc))))}}
 function mdSoon(){if(!MX.mdRaf)MX.mdRaf=requestAnimationFrame(()=>{MX.mdRaf=0;mdDrawAll()})}
 function mdDrawAll(){document.querySelectorAll('[data-skmel]').forEach(el=>mdDraw(el.dataset.skmel))}
 // the melody as it plays without its chances: each step's target and glide, slopes laid out (slicetune slopes)
 function mdLine(p,cyc){const st=p.pitch||[],t=Array.from({length:cyc},(_,s)=>st[s]?st[s].n:null),g=Array.from({length:cyc},(_,s)=>st[s]&&st[s].g||0);
  return window.SLICETUNE?window.SLICETUNE.slopes(t,g,t[cyc-1]):{tgt:t,glide:g.map(x=>Math.min(1,x))}}
 function mdDraw(id){const G=mdGeo(id,MX.mdDrag&&MX.mdDrag.id===id?MX.mdDrag.R:null);if(!G)return;const {el,p,cyc,sw}=G,c=el.querySelector('canvas'),dpr=devicePixelRatio||1,W=G.r.width,H=G.r.height;if(!W||!H)return;
  c.width=Math.round(W*dpr);c.height=Math.round(H*dpr);const g=c.getContext('2d');g.setTransform(dpr,0,0,dpr,0,0);g.clearRect(0,0,W,H);
  const res=p.res||16,K=mdKey(),sel=mdSel(id),row=el.closest('[data-mxrow]'),col=(row&&getComputedStyle(row).getPropertyValue('--trcol').trim())||'#d96c6c';
  sel.forEach(s=>{g.fillStyle='#7fb0c936';g.fillRect(s*sw,0,sw,H)});
  for(let s=0;s<=cyc;s++){g.fillStyle=s%res===0?'#ffffff59':s%(res/4)===0?'#ffffff26':'#ffffff0c';g.fillRect(Math.min(W-1,Math.round(s*sw)),0,1,H)}
  [0,12,-12].forEach(n=>{if(n<G.R.lo||n>G.R.hi)return;g.fillStyle='#ffffff14';g.fillRect(0,Math.round(G.y(n)),W,1)});
  // the voice's own pitch: each step from the layer that plays it, in that layer's register
  const T=window.SLICETUNE,root=K.root;if(T&&root!=null)(p.loops||[]).forEach((l,j)=>{if(!(p.seq||[]).includes(j)||!l._buf)return;const ct=skContour(l);if(!ct)return;const o=skOrder(p,l),key=(o?o.join(','):'')+'|'+root;
   if(!ct.disp||ct.disp.key!==key){if(!ct.m)ct.m=T.prep(ct.hz);ct.disp={key,m:T.reorder(ct.m,ct.hop,l._buf.sampleRate,l._buf.length,o),anc:T.anchor(ct.hz,root)}}
   const {m,anc}=ct.disp,N=l._buf.length,hs=ct.hop*l._buf.sampleRate;if(anc==null)return;g.strokeStyle='#ffffff38';g.lineWidth=1;
   for(let s=0;s<cyc;s++){if(p.seq[s]!==j)continue;g.beginPath();let on=false;for(let i=Math.ceil(s*N/cyc/hs);i*hs<(s+1)*N/cyc&&i<m.length;i++){const v=m[i];if(Number.isNaN(v)){on=false;continue}const x=i*hs/N*W,yy=G.y(v-anc);if(on)g.lineTo(x,yy);else g.moveTo(x,yy);on=true}g.stroke()}});
  // the melody
  const st=p.pitch||[],ln=mdLine(p,cyc);g.lineWidth=2;g.lineCap='round';
  for(let s=0;s<cyc;s++){const t=ln.tgt[s];if(t===null||!st[s])continue;const x0=s*sw,x1=x0+sw,prev=s?ln.tgt[s-1]:ln.tgt[cyc-1],gl=ln.glide[s],chance=st[s].w===undefined?1:st[s].w;
   g.globalAlpha=chance<1?0.45:1;g.strokeStyle=sel.has(s)?'#cfe6f2':col;g.beginPath();
   if(gl>0&&prev!==null){g.moveTo(x0,G.y(prev));g.lineTo(x0+gl*sw,G.y(t));g.lineTo(x1,G.y(t))}
   else{if(prev!==null&&s&&ln.tgt[s-1]!==null&&prev!==t){g.moveTo(x0,G.y(prev));g.lineTo(x0,G.y(t))}else g.moveTo(x0,G.y(t));g.lineTo(x1,G.y(t))}
   g.stroke();(st[s].alts||[]).forEach(a=>{g.globalAlpha=0.5;g.fillStyle=col;g.fillRect(x0+sw*0.3,G.y(a.n)-1,sw*0.4,2)})}
  g.globalAlpha=1;g.fillStyle='#e8ecef';g.font='600 9px -apple-system,BlinkMacSystemFont,sans-serif';
  for(let s=0;s<cyc;){if(!st[s]){s++;continue}let e=s+1;while(e<cyc&&st[e]&&st[e].n===st[s].n&&!st[e].g)e++;if((e-s)*sw>=24)g.fillText(mdName(st[s].n,K),s*sw+3,Math.max(9,G.y(ln.tgt[e-1])-4));s=e}}
 // a melody edit: kept (saved, ↶ ↷, the history entry) and drawn
 function mdEdited(id){const p=MX.slots[id];if(!p)return;const t=window.SLICETUNE?window.SLICETUNE.clean(p.pitch,(p.n||1)*(p.res||16)):p.pitch;if(t)p.pitch=t;else delete p.pitch;skChanged(id)}
 function mdPitch(p){const cyc=(p.n||1)*(p.res||16);if(!Array.isArray(p.pitch))p.pitch=[];while(p.pitch.length<cyc)p.pitch.push(null);p.pitch.length=cyc;return p.pitch}
 // the jump at the line before step s (two notes either side, or a slope from it): its glide and how far it can go
 function mdJumpAt(G,x,y){const p=G.p,st=p.pitch||[],ln=mdLine(p,G.cyc);for(let s=1;s<G.cyc;s++){if(!st[s]||!st[s-1])continue;const xb=s*G.sw,gl=st[s].g||0,end=xb+gl*G.sw,a=G.y(st[s-1].n),b=G.y(st[s].n);
   if(st[s].n===st[s-1].n&&!gl)continue;const lo=Math.min(a,b)-5,hi=Math.max(a,b)+5;if(y<lo||y>hi)continue;if(Math.abs(x-xb)<=5||gl&&x>=xb&&x<=end+5)return {s,xb,max:(()=>{let k=1;while(s+k<G.cyc&&st[s+k]&&st[s+k].n===st[s].n&&!st[s+k].g)k++;return k})()}}return null}
 // a step's note near the pointer (6 px)
 function mdNoteAt(G,x,y){const s=G.step(x),st=(G.p.pitch||[])[s];return st&&Math.abs(G.y(st.n)-y)<=6?s:null}
 // move the selected notes dStep steps (what they land on gives way), or each dDeg scale degrees
 function mdMove(id,dStep,dDeg,any){const p=MX.slots[id],sel=[...mdSel(id)],K=mdKey();if(!p||!sel.length)return;const P=mdPitch(p),cyc=P.length;
  if(dDeg){sel.forEach(s=>{if(P[s])P[s]=Object.assign({},P[s],{n:any?Math.round(P[s].n)+dDeg:mdDegree(P[s].n,dDeg,K)})});mdEdited(id);return}
  const lo=Math.min(...sel),hi=Math.max(...sel);dStep=Math.max(-lo,Math.min(cyc-1-hi,dStep));if(!dStep)return;const was=P.slice();sel.forEach(s=>{P[s]=null});sel.forEach(s=>{P[s+dStep]=was[s]});mdSetSel(id,new Set(sel.map(s=>s+dStep)));mdEdited(id)}
 function mdDuplicate(id){const p=MX.slots[id],sel=[...mdSel(id)].sort((a,b)=>a-b);if(!p||!sel.length)return;const P=mdPitch(p),span=sel[sel.length-1]-sel[0]+1,to=sel.map(s=>s+span).filter(t=>t<P.length);if(!to.length)return;
  sel.forEach(s=>{if(s+span<P.length)P[s+span]=P[s]?JSON.parse(JSON.stringify(P[s])):null});mdSetSel(id,new Set(to));mdEdited(id)}
 {let md=null;
  const at=(e,G)=>({x:e.clientX-G.r.left,y:e.clientY-G.r.top});
  const paint=(e)=>{const G=mdGeo(md.id,md.R);if(!G)return;const {x,y}=at(e,G),s=G.step(x),n=mdSnap(G.n(y),mdKey(),e.altKey),P=mdPitch(G.p);
   const from=md.last??s,d=s>=from?1:-1;for(let k=from;;k+=d){P[k]=Object.assign({},P[k]||{},{n});md.sel.add(k);if(k===s)break}md.last=s;mdSetSel(md.id,md.sel);mdDraw(md.id)};
  const move=e=>{if(!md||e.pointerId!==md.ptr)return;const G=mdGeo(md.id,md.R);if(!G)return;const {x}=at(e,G);
   if(md.mode==='glide'){const P=mdPitch(G.p),gl=Math.max(0,Math.min(md.max,Math.round((x-md.xb)/G.sw*4)/4));P[md.s]=Object.assign({},P[md.s]);if(gl)P[md.s].g=gl;else delete P[md.s].g;mdDraw(md.id);md.moved=true;return}
   if(md.mode==='pick'){if(Math.hypot(e.clientX-md.x0,e.clientY-md.y0)<3)return;md.mode='paint';md.last=null;md.sel=new Set()}
   md.moved=true;paint(e)};
  const end=e=>{if(!md||e.pointerId!==md.ptr)return;const d=md;md=null;MX.mdDrag=null;window.removeEventListener('pointermove',move);window.removeEventListener('pointerup',end);window.removeEventListener('pointercancel',end);
   if(d.mode==='pick'){const sel=d.add?new Set(d.before):new Set();if(d.add&&d.before.has(d.s))sel.delete(d.s);else sel.add(d.s);mdSetSel(d.id,sel);if(MX.pr&&MX.pr.id===d.id)draw();else mdDraw(d.id);return}
   if(d.moved||d.mode==='paint')mdEdited(d.id);else mdDraw(d.id)};
  L.addEventListener('pointerdown',e=>{if(st.tab!=='M'||e.button!==0||!e.target.closest)return;const el=e.target.closest('[data-skmel]');if(!el)return;const id=el.dataset.skmel,G=mdGeo(id);if(!G)return;e.preventDefault();
   if(document.activeElement!==el)el.focus({preventScroll:true});const {x,y}=at(e,G),add=e.shiftKey||e.metaKey||e.ctrlKey;
   md={id,ptr:e.pointerId,x0:e.clientX,y0:e.clientY,R:G.R,moved:false,add,before:new Set(mdSel(id)),sel:new Set(add?mdSel(id):[]),last:null};MX.mdDrag=md;
   const j=mdJumpAt(G,x,y),s=mdNoteAt(G,x,y);
   if(j&&!add){Object.assign(md,{mode:'glide',s:j.s,xb:j.xb,max:j.max})}
   else if(s!=null){Object.assign(md,{mode:'pick',s})}
   else{md.mode='paint';paint(e)}
   window.addEventListener('pointermove',move);window.addEventListener('pointerup',end);window.addEventListener('pointercancel',end)});
  // the pointer over the strip: a jump or a slope can be dragged sideways
  L.addEventListener('pointermove',e=>{if(md||!e.target.closest)return;const el=e.target.closest('[data-skmel]');if(!el)return;const G=mdGeo(el.dataset.skmel);if(!G)return;const {x,y}=at(e,G);el.style.cursor=mdJumpAt(G,x,y)?'ew-resize':mdNoteAt(G,x,y)!=null?'pointer':'crosshair'});
  L.addEventListener('dblclick',e=>{if(st.tab!=='M'||!e.target.closest)return;const el=e.target.closest('[data-skmel]');if(!el)return;const id=el.dataset.skmel,G=mdGeo(id);if(!G)return;e.preventDefault();const {x,y}=at(e,G),P=mdPitch(G.p);
   const j=mdJumpAt(G,x,y);if(j&&P[j.s]&&P[j.s].g&&x>j.xb+2){P[j.s]=Object.assign({},P[j.s]);delete P[j.s].g;mdEdited(id);return}   // (a double-click on a slope: hard again)
   const s=mdNoteAt(G,x,y)??G.step(x);if(P[s]){P[s]=null;const sel=mdSel(id);sel.delete(s);mdSetSel(id,sel);mdEdited(id)}});
  L.addEventListener('wheel',e=>{if(st.tab!=='M'||!e.target.closest)return;const el=e.target.closest('[data-skmel]');if(!el)return;const id=el.dataset.skmel,G=mdGeo(id);if(!G)return;const {x,y}=at(e,G),s=mdNoteAt(G,x,y);if(s==null)return;e.preventDefault();
   const sel=mdSel(id);if(!sel.has(s))mdSetSel(id,new Set([s]));const t=MX.mdWheel=(MX.mdWheel||0)+e.deltaY;if(Math.abs(t)<20)return;MX.mdWheel=0;mdMove(id,0,t<0?1:-1,e.altKey)},{passive:false});
  L.addEventListener('keydown',e=>{if(st.tab!=='M'||!e.target.closest)return;const el=e.target.closest('[data-skmel]');if(!el)return;const id=el.dataset.skmel,p=MX.slots[id];if(!p)return;const sel=mdSel(id),stop=()=>{e.preventDefault();e.stopPropagation()};
   if(e.key==='Escape'){mdSetSel(id,null);mdDraw(id);stop();return}
   if((e.metaKey||e.ctrlKey)&&!e.shiftKey&&e.key.toLowerCase()==='d'){mdDuplicate(id);stop();return}
   if((e.metaKey||e.ctrlKey)&&e.key.toLowerCase()==='a'){mdSetSel(id,new Set((p.pitch||[]).map((x,s)=>x?s:-1).filter(s=>s>=0)));mdDraw(id);stop();return}
   if(e.key==='Backspace'||e.key==='Delete'){if(sel.size){const P=mdPitch(p);sel.forEach(s=>{P[s]=null});mdSetSel(id,null);mdEdited(id)}stop();return}
   const ds=e.key==='ArrowLeft'?-1:e.key==='ArrowRight'?1:0,dd=e.key==='ArrowUp'?1:e.key==='ArrowDown'?-1:0;
   if((ds||dd)&&!e.metaKey&&!e.ctrlKey){if(sel.size)mdMove(id,ds,dd,e.altKey);stop()}});
 }
 // the Pitch editor of a vocals slicer: the selected notes (Note, Glide, their chances and alternatives), a new draw of
 // the chances, and the formants (Keep: the voice's own character; Move: tape-style)
 function mdHTML(id){const p=MX.slots[id];if(!p)return'';const K=mdKey(),sel=[...mdSel(id)].sort((a,b)=>a-b),P=p.pitch||[],first=sel.map(s=>P[s]).find(Boolean),cyc=(p.n||1)*(p.res||16),fm=p.formant==='move'?'move':'keep',res=p.res||16;
  const noteOpts=v=>{let o='';for(let n=Math.min(-12,Math.floor(v??0));n<=Math.max(19,Math.ceil(v??0));n++)if(mdInKey(n,K)||n===Math.round(v??0))o+=`<option value="${n}" ${Math.round(v??NaN)===n?'selected':''}>${esc(mdName(n,K))} (${n>0?'+':''}${n})</option>`;return o};
  const pct=w=>Math.round((w===undefined?1:w)*100),opts=first?[first,...(first.alts||[])]:[],tot=opts.reduce((a,o)=>a+(o.w===undefined?1:o.w),0);
  const chip=(o,k)=>`<span class="mdchip"><select data-mdalt="${k}" aria-label="${k?'Alternative note':'Note'}">${noteOpts(o.n)}</select><input type="number" min="0" max="100" step="5" value="${pct(o.w)}" data-mdw="${k}" aria-label="Chance, %" title="how often it is sung, in %"><span class="sub">%</span>${k?`<button type="button" class="tbtn" data-mdaltx="${k}" aria-label="Take this note out" title="take this alternative out">×</button>`:''}</span>`;
  const where=s=>`${Math.floor(s/res)+1}.${Math.floor(s%res/(res/4))+1}${s%(res/4)?'.'+(s%(res/4)+1):''}`;
  return `<div class="mxfind mxprm mdock" aria-label="Melody"><b>Melody · ${esc(K.name)}${sel.length?` <span class="sub">${sel.length===1?'step '+where(sel[0]):sel.length+' notes selected'}</span>`:''}</b>
   <span class="trpitchpurpose">Its vocal layers are sung to the melody drawn under them, each in its own register.</span>
   ${first?`<span class="mxlab">Note</span>${chip(first,0)}<span class="mxlab">Glide</span><input type="number" class="mxwarpn" min="0" max="${Math.min(64,cyc)}" step="0.25" value="${first.g||0}" data-mdglide="1" aria-label="Glide, in steps" title="how many steps it slides in from the note before (0: a hard step)"><span class="sub">steps</span>
   <span class="mdalts"><span class="mxlab">Or</span>${(first.alts||[]).map((o,k)=>chip(o,k+1)).join('')}<button type="button" class="tbtn" data-mdaltadd="1" title="another note this step can sing, each pass drawn by the chances">+ note</button></span>
   <span class="sub">${tot<1?`sung as it is ${Math.round((1-tot)*100)}% of passes`:tot>1?'chances shared out':''}</span>
   <button type="button" class="tbtn" data-mdclear="1" title="the selected steps sung as they are">clear</button>`:`<span class="sub">${mdCount(p)?'Click notes in the melody strip to edit them.':'Paint a melody in the strip under the layers.'}</span>`}
   <button type="button" class="tbtn trdie" data-mddie="1" aria-label="New draw" title="a new draw of the notes' chances, pass by pass (the audio stays)">${TR.DIE}</button>
   <span class="trgroup" role="group" aria-label="Formants"><span class="mxlab">Formants</span><button type="button" class="tbtn${fm==='keep'?' on':''}" data-mdfmt="keep" aria-pressed="${fm==='keep'}" title="the voice keeps its own character as its pitch moves">Keep</button><button type="button" class="tbtn${fm==='move'?' on':''}" data-mdfmt="move" aria-pressed="${fm==='move'}" title="tape-style: the voice's character moves with its pitch">Move</button></span></div>`}
 {const sel=()=>{const M=MX.pr;if(!M||!M.melody)return null;const p=MX.slots[M.id];return p?{id:M.id,p,steps:[...mdSel(M.id)].filter(s=>(p.pitch||[])[s])}:null};
  const each=(f)=>{const c=sel();if(!c)return;const P=mdPitch(c.p);c.steps.forEach(s=>{P[s]=JSON.parse(JSON.stringify(P[s]));f(P[s],s)});mdEdited(c.id)};
  const alt=(st,k)=>k?st.alts&&st.alts[k-1]:st;
  L.addEventListener('change',e=>{if(st.tab!=='M')return;const t=e.target,ds=t.dataset||{};
   if(ds.mdalt!=null){const k=+ds.mdalt,v=+t.value;each(x=>{const o=alt(x,k);if(o)o.n=v});return}
   if(ds.mdw!=null){const k=+ds.mdw,v=Math.max(0,Math.min(100,+t.value||0))/100;each(x=>{const o=alt(x,k);if(!o)return;if(v===1)delete o.w;else o.w=v});return}
   if(ds.mdglide){const v=Math.max(0,+t.value||0);each(x=>{if(v)x.g=v;else delete x.g});return}});
  L.addEventListener('click',e=>{if(st.tab!=='M'||!e.target.closest)return;const b=e.target.closest('[data-mdaltadd],[data-mdaltx],[data-mdclear],[data-mddie],[data-mdfmt]');if(!b)return;const ds=b.dataset,M=MX.pr;if(!M||!M.melody)return;const p=MX.slots[M.id];if(!p)return;
   if(ds.mdaltadd){const K=mdKey();each(x=>{(x.alts=x.alts||[]).push({n:mdDegree((x.alts.length?x.alts[x.alts.length-1]:x).n,1,K),w:0.5})});return}
   if(ds.mdaltx){const k=+ds.mdaltx;each(x=>{if(x.alts){x.alts.splice(k-1,1);if(!x.alts.length)delete x.alts}});return}
   if(ds.mdclear){const c=sel();if(!c)return;const P=mdPitch(p);c.steps.forEach(s=>{P[s]=null});mdSetSel(M.id,null);mdEdited(M.id);return}
   if(ds.mddie){p.pseed=1+Math.floor(Math.random()*2147483646);mdEdited(M.id);return}
   if(ds.mdfmt){if(ds.mdfmt==='move')p.formant='move';else delete p.formant;mdEdited(M.id)}});
 }
 // a change to the sequence or the settings: kept, in the ↶ ↷ entry too (as a rack's pattern is), drawn; resync: the loops rendered again
 // the length: every layer cut n bars long from its song (the next sync renders them), the sequence repeated or cut to n × res steps as a rack's pattern is (rkSetLen), the density and run as they were; each layer's order repeated a bar at a time (a bar's chops its own) or cut, then made a permutation again
 function skSetLen(p,n){const was=p.n||1,res=p.res||16,seq=(p.seq||[]).slice(0,was*res);while(seq.length<was*res)seq.push(-1);
  p.seq=[];for(let r=0;r<Math.ceil(n/was);r++)p.seq.push(...seq);p.seq=p.seq.slice(0,n*res);p.n=n;p._next=null;MX.skSel=null;if(p.pitch&&window.SLICETUNE){const t=window.SLICETUNE.resize(p.pitch,was*res,n*res);if(t)p.pitch=t;else delete p.pitch}(p.loops||[]).forEach(l=>{l.n=n;const o=skIsOrder(l.order,was*res)?l.order:null;if(!o)return;const out=[];for(let r=0;r<Math.ceil(n/was);r++)out.push(...o.map(c=>c<0?-1:c+r*was*res));skSetOrder(l,out.slice(0,n*res).map(c=>c<n*res?c:-1))})}
 function skChanged(id,resync){const p=MX.slots[id];if(!p)return;skTidy(p);const e=MX.hist[id]?.[MX.hpos[id]];if(e&&e.loops){e.loops=skipLoops(p);e.from=skFrom(p.from);e.seq=(p.seq||[]).slice();e.res=p.res;e.n=p.n;e.run=skRun(p.run);e.density=skDens(p.density);const mel=skMelody(p);e.pitch=mel.pitch;e.pseed=mel.pseed;e.formant=mel.formant}
  save();markSave();draw();if(resync)sync()}
 function skRemove(id,steps){const g=skGrid(id);if(!g)return;let k=0;steps.forEach(s=>{if(g.arr[s]>=0){g.arr[s]=-1;k++}});MX.skSel=null;if(k)skEdited(id);else draw()}
 // how far the steps src can move: every one stays in the lane
 function skDelta(g,src,dRow,dStep){const rows=g.rows,cyc=g.arr.length,js=src.map(s=>g.arr[s]);if(!src.length)return [0,0];
  dRow=Math.max(-Math.min(...js),Math.min(rows-1-Math.max(...js),dRow));dStep=Math.max(-Math.min(...src),Math.min(cyc-1-Math.max(...src),dStep));return [dRow,dStep]}
 // move the selected steps by dRow rows and dStep steps (copy: the originals stay); what they land on gives way. Each takes
 // its chop along on its own row; on another layer's row it plays that layer's own chop there
 function skMove(id,steps,dRow,dStep,copy){const g=skGrid(id);if(!g)return false;const p=g.p,src=[...steps].filter(s=>g.arr[s]>=0);if(!src.length)return false;
  [dRow,dStep]=skDelta(g,src,dRow,dStep);if(!dRow&&!dStep)return false;
  const was=g.arr.slice(),moved=src.map(s=>[s+dStep,was[s]+dRow,dRow?s+dStep:skChopAt(p,was[s],s)]);if(!copy)src.forEach(s=>{g.arr[s]=-1});moved.forEach(([s,j,c])=>{g.arr[s]=j;skPutChop(p,j,s,c)});
  skSetSel(id,new Set(moved.map(([s])=>s)));skEdited(id);return true}
 // ⌘D: the selected steps copied right after their own span (an arrangement's duplicate), each with its chop; what they land on gives way, the copies selected
 function skDuplicate(id){const p=MX.slots[id];if(!p?.loops)return;const src=[...skSel(id)].filter(s=>p.seq[s]>=0).sort((a,b)=>a-b);if(!src.length)return;
  const span=src[src.length-1]-src[0]+1,cp=src.map(s=>[s+span,p.seq[s],skChopAt(p,p.seq[s],s)]).filter(([t])=>t<p.seq.length);if(!cp.length)return;
  cp.forEach(([t,j,c])=>{p.seq[t]=j;skPutChop(p,j,t,c)});skSetSel(id,new Set(cp.map(([t])=>t)));skEdited(id)}
 function skPaintSel(id){const ln=document.querySelector(`[data-sklane="${CSS.escape(id)}"]`),g=skGrid(id);if(!ln||!g)return;ln.querySelectorAll('.mxskc.sel').forEach(c=>c.classList.remove('sel'));
  skSel(id).forEach(s=>{const c=ln.querySelector(`[data-skcell="${CSS.escape(id)}:${g.arr[s]}:${s}"]`);if(c)c.classList.add('sel')})}
 // the steps' gestures (a step sequencer's, as Drum Sequencer's grid has them): click an empty cell to put the step
 // there; click a step to select it (⇧ or ⌘: more of them); drag a step (4 px) to move the selection to the loop and
 // step under the pointer (shown as a ghost); drag from an empty cell to select the steps it crosses;
 // double-click a step to take it out; Backspace or Delete takes the selection out; Esc drops it; arrows nudge it; ⌥ while
 // dropping copies; ⌘D duplicates it. A step's chop goes with it (skMove)
 {let sk=null;
  const laneOf=id=>document.querySelector(`[data-sklane="${CSS.escape(id)}"]`);
  const cellAt=(x,y)=>{const el=document.elementFromPoint(x,y),c=el&&el.closest&&el.closest('[data-skcell]');if(!c)return null;const [id,j,k]=c.dataset.skcell.split(':');return {id,j:+j,k:+k}};
  const ghost=(d,on)=>{const ln=laneOf(d.id);if(!ln)return;ln.querySelectorAll('.mxskc.ghost,.mxskc.moving').forEach(c=>c.classList.remove('ghost','moving'));ln.classList.toggle('dragging',on);if(!on)return;const g=skGrid(d.id);if(!g)return;
   (d.src||[]).forEach(s=>{const c=ln.querySelector(`[data-skcell="${CSS.escape(d.id)}:${g.arr[s]}:${s}"]`);if(c&&!d.copy)c.classList.add('moving');const c2=ln.querySelector(`[data-skcell="${CSS.escape(d.id)}:${g.arr[s]+d.dRow}:${s+d.dStep}"]`);if(c2)c2.classList.add('ghost')})};
  const move=e=>{if(!sk||e.pointerId!==sk.ptr)return;const g=skGrid(sk.id);if(!g){end(e);return}
   if(!sk.moved&&Math.hypot(e.clientX-sk.x,e.clientY-sk.y)<4)return;sk.moved=true;sk.copy=e.altKey;const c=cellAt(e.clientX,e.clientY);
   if(sk.mode==='note'){if(c&&c.id===sk.id){[sk.dRow,sk.dStep]=skDelta(g,sk.src,c.j-sk.j,c.k-sk.k)}ghost(sk,true);return}
   sk.mode='band';if(!c||c.id!==sk.id)return;const j0=Math.min(sk.j,c.j),j1=Math.max(sk.j,c.j),k0=Math.min(sk.k,c.k),k1=Math.max(sk.k,c.k),sel=new Set(sk.add?sk.before:[]);
   for(let s=k0;s<=k1;s++)if(g.arr[s]>=j0&&g.arr[s]<=j1)sel.add(s);skSetSel(sk.id,sel);skPaintSel(sk.id)};
  const end=e=>{if(!sk||e.pointerId!==sk.ptr)return;const d=sk;sk=null;window.removeEventListener('pointermove',move);window.removeEventListener('pointerup',end);window.removeEventListener('pointercancel',end);ghost(d,false);const g=skGrid(d.id);if(!g)return;d.copy=d.copy||e.altKey;
   if(e.type!=='pointerup'){skPaintSel(d.id);return}
   if(d.mode==='note'){if(d.moved){if(!skMove(d.id,new Set(d.src),d.dRow,d.dStep,d.copy))draw()}else{const sel=skSel(d.id);if(d.add&&d.was)sel.delete(d.k);else if(!d.add){sel.clear();sel.add(d.k)}skSetSel(d.id,sel);skPaintSel(d.id)}return}  // a click selects; it never sounds the step
   if(d.mode==='add'){g.arr[d.k]=d.j;skSetSel(d.id,new Set([d.k]));MX._skAdded={id:d.id,k:d.k,t:performance.now()};skEdited(d.id);return}
   draw()};
  L.addEventListener('pointerdown',e=>{if(st.tab!=='M'||e.button!==0||!e.target.closest)return;const c=e.target.closest('[data-skcell]');if(!c)return;const [id,j,k]=c.dataset.skcell.split(':'),g=skGrid(id);if(!g)return;e.preventDefault();
   const ln=laneOf(id);if(ln&&document.activeElement!==ln)ln.focus({preventScroll:true});
   const J=+j,K=+k,on=g.arr[K]===J,add=e.shiftKey||e.metaKey||e.ctrlKey,sel=skSel(id),was=on&&sel.has(K);
   sk={id,ptr:e.pointerId,x:e.clientX,y:e.clientY,j:J,k:K,moved:false,mode:on?'note':'add',add,was,copy:e.altKey,before:new Set(sel),dRow:0,dStep:0,src:[]};
   if(on){if(!was){if(!add)sel.clear();sel.add(K);skSetSel(id,sel)}sk.src=[...skSel(id)].filter(s=>g.arr[s]>=0);skPaintSel(id)}
   else if(!add&&sel.size){skSetSel(id,null);skPaintSel(id)}
   window.addEventListener('pointermove',move);window.addEventListener('pointerup',end);window.addEventListener('pointercancel',end)});
  L.addEventListener('dblclick',e=>{if(st.tab!=='M'||!e.target.closest)return;const c=e.target.closest('[data-skcell]');if(!c)return;const [id,j,k]=c.dataset.skcell.split(':'),g=skGrid(id);if(!g)return;e.preventDefault();const K=+k,J=+j,a=MX._skAdded;
   if(a&&a.id===id&&a.k===K&&performance.now()-a.t<700){MX._skAdded=null;return}  // (the first click of this double put the step there: it stays)
   if(g.arr[K]===J){g.arr[K]=-1;MX.skSel=null}else{g.arr[K]=J;skSetSel(id,new Set([K]))}skEdited(id)});
  L.addEventListener('keydown',e=>{if(st.tab!=='M'||!e.target.closest)return;const ln=e.target.closest('[data-sklane]');if(!ln)return;const id=ln.dataset.sklane,g=skGrid(id);if(!g)return;const sel=skSel(id);
   if(e.key==='Escape'){if(sk){const d=sk;sk=null;ghost(d,false)}skSetSel(id,null);skPaintSel(id);e.preventDefault();e.stopPropagation();return}
   if((e.metaKey||e.ctrlKey)&&!e.shiftKey&&e.key.toLowerCase()==='d'){skDuplicate(id);e.preventDefault();e.stopPropagation();return}
   if(e.key==='Backspace'||e.key==='Delete'){if(sel.size)skRemove(id,sel);e.preventDefault();e.stopPropagation();return}
   if((e.metaKey||e.ctrlKey)&&e.key.toLowerCase()==='a'){skSetSel(id,new Set(g.arr.map((j,s)=>j>=0?s:-1).filter(s=>s>=0)));skPaintSel(id);e.preventDefault();e.stopPropagation();return}
   const dr=e.key==='ArrowUp'?-1:e.key==='ArrowDown'?1:0,ds=e.key==='ArrowLeft'?-1:e.key==='ArrowRight'?1:0;
   if((dr||ds)&&!e.metaKey&&!e.ctrlKey&&!e.altKey){if(sel.size)skMove(id,sel,dr,ds);e.preventDefault();e.stopPropagation()}});
  // the lane's own clicks: randomize, and the settings (change)
  L.addEventListener('click',e=>{if(st.tab!=='M'||!e.target.closest)return;const b=e.target.closest('[data-skrand]');if(!b)return;const id=b.dataset.skrand,p=MX.slots[id];if(!p?.loops)return;
   p.seq=skipRandom(p.loops.length,(p.n||1)*(p.res||16),skRun(p.run),skDens(p.density));MX.skSel=null;skChanged(id)});
  // a layer's name opens its menu (one a page, this session only): shuffle its chops (every chop once, where it plays), or
  // the song's order; a click elsewhere or Esc shuts it
  const skMenuShut=()=>{if(!MX.skMenu)return;MX.skMenu=null;document.querySelectorAll('.skmenu').forEach(m=>m.remove());document.querySelectorAll('[data-skmenu][aria-expanded="true"]').forEach(b=>{b.setAttribute('aria-expanded','false');b.classList.remove('on')})};
  document.addEventListener('pointerdown',e=>{if(MX.skMenu&&!(e.target.closest&&e.target.closest('.skmenu,[data-skmenu]')))skMenuShut()},true);
  document.addEventListener('keydown',e=>{if(e.key!=='Escape'||!MX.skMenu)return;skMenuShut();e.preventDefault();e.stopPropagation()},true);
  L.addEventListener('click',e=>{if(st.tab!=='M'||!e.target.closest)return;const m=e.target.closest('[data-skmenu]');
   if(m){const [id,j]=m.dataset.skmenu.split(':'),o=MX.skMenu;MX.skMenu=o&&o.id===id&&o.j===+j?null:{id,j:+j};draw();return}
   const b=e.target.closest('[data-skshuf],[data-skorder]');if(!b)return;const [id,j]=(b.dataset.skshuf||b.dataset.skorder).split(':'),p=MX.slots[id],l=p?.loops?.[+j];MX.skMenu=null;if(!l){draw();return}
   if(b.dataset.skshuf)skSetOrder(l,skShuffled((p.n||1)*(p.res||16)));else delete l.order;MX.skSel=null;skChanged(id)});
  L.addEventListener('click',e=>{if(st.tab!=='M'||!e.target.closest)return;const x=e.target.closest('[data-skx]');if(x){const [id,j]=x.dataset.skx.split(':');skipRemoveLoop(id,+j);return}const b=e.target.closest('[data-skdie]');if(!b)return;const [id,j]=b.dataset.skdie.split(':');skipDealOne(id,+j)});
  // the density slider as it moves: the sequence thinned or filled at once, the cells repainted; the step is kept on release
  const skPaintCells=id=>{const ln=laneOf(id),p=MX.slots[id];if(!ln||!p?.loops)return;ln.querySelectorAll('[data-skcell]').forEach(c=>{const [,j,k]=c.dataset.skcell.split(':');c.classList.toggle('on',p.seq[+k]===+j)});MX.skSel=null;skPaintSel(id)};
  L.addEventListener('input',e=>{if(st.tab!=='M')return;const t=e.target,ds=t.dataset||{};if(!ds.skdens)return;const id=ds.skdens,p=MX.slots[id];if(!p?.loops)return;p.density=skDens(t.value);p.seq=skDensify(p.seq,p.loops.length,p.density);const o=t.parentElement&&t.parentElement.querySelector('output');if(o)o.textContent=Math.round(p.density*100)+'%';skPaintCells(id)});
  L.addEventListener('change',async e=>{if(st.tab!=='M')return;const t=e.target,ds=t.dataset||{};
   if(ds.skdens){const id=ds.skdens,p=MX.slots[id];if(!p?.loops)return;p.density=skDens(t.value);p.seq=skDensify(p.seq,p.loops.length,p.density);MX.skSel=null;skChanged(id);return}
   if(ds.skfrom){const id=ds.skfrom,p=MX.slots[id];if(!p?.loops)return;const v=skFrom(t.value);if(v===skFrom(p.from))return;p.from=v;save();draw();await skipRoll(id,false,'from');return}
   if(ds.skcount){const id=ds.skcount,p=MX.slots[id];if(!p?.loops)return;const want=+t.value;
    if(want<p.loops.length){p.loops=p.loops.slice(0,want);p.seq=skDensify(p.seq.map(j=>j<want?j:-1),want,skDens(p.density));MX.skSel=null;skChanged(id)}
    else if(want>p.loops.length){p._loading=true;draw();const rec=MX.recent[id]||(MX.recent[id]=[]),loops=await skipDeal(id,want,p.n||1,rec,'add',p.loops,p.from,TR.speedOf(p));if(MX.slots[id]!==p)return;p.loops=loops;p._loading=false;skChanged(id,true)}return}
   if(ds.sklen){const id=ds.sklen,p=MX.slots[id];if(!p?.loops)return;const to=+t.value;if(!(to>0)||to===(p.n||1)){draw();return}skSetLen(p,to);p._loading=true;skChanged(id,true);return}
   if(ds.skres){const id=ds.skres,p=MX.slots[id];if(!p?.loops)return;const to=+t.value,from=p.res||16;if(to===from)return;const f=to/from,cyc=(p.n||1)*to,seq=[];  // finer: each step repeated; coarser: the first of each pair
    for(let s=0;s<cyc;s++)seq.push(p.seq[Math.floor(s/f)]??-1);p.loops.forEach(l=>{const o=skIsOrder(l.order,(p.n||1)*from)?l.order:null;if(!o)return;const out=[];for(let s=0;s<cyc;s++){const c=o[Math.floor(s/f)];out.push(c<0?-1:f>1?c*f+s%f:Math.floor(c*f))}skSetOrder(l,out)});if(p.pitch&&window.SLICETUNE){const t=window.SLICETUNE.restep(p.pitch,f,cyc);if(t)p.pitch=t;else delete p.pitch}p.seq=seq;p.res=to;p._next=null;MX.skSel=null;skChanged(id);return}
   if(ds.skrun){const [id,i]=ds.skrun.split(':'),p=MX.slots[id];if(!p?.loops)return;const r=skRun(p.run),v=Math.max(1,Math.min(64,Math.round(+t.value)||1));r[+i]=v;if(+i===1&&v<r[0])r[0]=v;if(+i===0&&v>r[1])r[1]=v;p.run=skRun(r);save();markSave();draw()}});
 }

 // ---------- a track's own name, its speed
 // MX.names[id] sits beside MX.roles[id]: the track's, not the part's, so a deal keeps it; saved and restored with the mix (restore),
 // in the strip's rows (BLEND.tname), the groove select, and sent to the export. Double-click the name in the header, or ⋯ Rename…:
 // an input in its place; Enter or leaving it keeps the name, Esc leaves it, empty goes back to the role's word
 function startRename(id){if(!MX.order.includes(id))return;MX.rename={id,val:label(id)};draw()}
 function endRename(keep,val){const r=MX.rename;if(!r)return;MX.rename=null;
  if(keep){const v=String(val==null?r.val:val).replace(/\s+/g,' ').trim().slice(0,32),w=v===TR.name(role(r.id))?'':v;if(!MX.names)MX.names={};if(w!==(MX.names[r.id]||'')){if(w)MX.names[r.id]=w;else delete MX.names[r.id];save();markSave()}}
  draw();const b=document.querySelector(`[data-mxrow="${CSS.escape(r.id)}"] .trname[role="button"]`);if(b&&!document.activeElement?.closest?.('input,select,textarea'))b.focus({preventScroll:true})}
 // speed: ×2 or :2 of the sound as dealt (p.speed 0.5, 1 or 2; a deal keeps it). A stem part's k and a Step Slicer's layers' k are
 // the dealt k times the speed, so every request, the strip, the export and Layers see k as it plays; a one-shot, vocal one-shot or
 // pad goes 12 st up or down through its semitones (tape: speed and pitch together); a drum rack has none (its pads have tune)
 function spDeal(id,old){const p=MX.slots[id],s=TR.speedOf(old);if(!p)return;delete p.speed;if(s===1||role(id)==='rack'||role(id)==='skip')return;p.speed=s;
  if(isOS(id))p.off=Math.max(-24,Math.min(24,(p.off||0)+12*Math.log2(s)));else p.k=(p.k||1)*s}
 async function spSet(id,to){const p=MX.slots[id],R=role(id);if(!has(p)||R==='rack'||!TR.SPEEDS.includes(to))return;const was=TR.speedOf(p);if(to===was)return;const f=to/was;
  if(!isOS(id)&&!(MX.hist[id]||[]).length)hpush(id);
  p.speed=to===1?undefined:to;
  if(isOS(id)){await TR.set(id,'st',(p.off||0)+12*Math.log2(f));draw();return}
  if(p.loops){p.loops.forEach(l=>{l.k=(l.k||1)*f});p._next=null;p._loading=true}
  else{const k=(p.k||1)*f,song=TR.song(p.track,R),nb=song?song.bars.length-1:p.bars;let bar0=p.bar0,n=p.n;
   if(nb){const next=TR.moveTo({...p,k},p.bar0,nb);bar0=next.bar0;n=next.n}
   delete p._repeatPiece;Object.assign(p,{bar0,n,k,_loading:true});prFit(id)}
  hpush(id);save();markSave();draw();await sync()}
 {const spStep=(id,d)=>{const p=MX.slots[id];if(!has(p)||role(id)==='rack')return;const at=TR.SPEEDS.indexOf(TR.speedOf(p))+d;if(at<0||at>=TR.SPEEDS.length)return;spSet(id,TR.SPEEDS[at])};
  const nameRow=e=>{const b=e.target.closest&&e.target.closest('.trname[role="button"]');return b&&b.closest('[data-mxrow]')};
  L.addEventListener('dblclick',e=>{if(st.tab!=='M')return;const row=nameRow(e);if(!row)return;e.preventDefault();startRename(row.dataset.mxrow)});
  L.addEventListener('click',e=>{if(st.tab!=='M'||!e.target.closest)return;const b=e.target.closest('[data-mxrename]');if(b)startRename(b.dataset.mxrename)});
  L.addEventListener('input',e=>{const t=e.target;if(t.matches&&t.matches('[data-mxrenin]')&&MX.rename)MX.rename.val=t.value});
  L.addEventListener('keydown',e=>{const t=e.target;if(!t.matches||!t.matches('[data-mxrenin]'))return;e.stopPropagation();
   if(e.key==='Enter'){e.preventDefault();endRename(true,t.value)}else if(e.key==='Escape'){e.preventDefault();endRename(false)}});
  L.addEventListener('focusout',e=>{const t=e.target;if(t.matches&&t.matches('[data-mxrenin]')&&MX.rename&&MX.rename.id===t.dataset.mxrenin)endRename(true,t.value)});
  L.addEventListener('change',e=>{const t=e.target;if(st.tab!=='M'||!t.matches||!t.matches('[data-mxspeed]'))return;TR.closeMenu();spSet(t.dataset.mxspeed,+t.value)});
  // * and : on a focused track's row (its waveform, its steps, its name): ×2 and :2 from the speed it has now, no further than those
  window.addEventListener('keydown',e=>{if(st.tab!=='M'||e.defaultPrevented||e.metaKey||e.ctrlKey||e.altKey||(e.key!=='*'&&e.key!==':'))return;
   const t=e.target;if(!t.closest||t.closest('input,select,textarea,[contenteditable="true"]'))return;const row=t.closest('[data-mxrow]');if(!row)return;
   e.preventDefault();spStep(row.dataset.mxrow,e.key==='*'?1:-1)})}
 // ---- Layers: the track parts you favorited (layers.py), to put into any mashup, with tags. The heart on a track keeps
 // its part here and likes it for the recommendations (a stem part: 👍 for that part; a library sample: its ★); the
 // thumb is the dislike. (Only function declarations here: a redraw can come before this part of the file has run.)
 function lyS(){return MX.ly||(MX.ly={list:null,tags:[],keys:new Set(),q:'',sel:[],edit:null,open:false})}
 function lyKind(R){return R==='rack'?'rack':R==='skip'?'skip':R==='oneshot'||R==='vox'||R==='pad'?'sample':'stem'}
 // what a layer plays, whatever its settings (layers.layer_key makes the same)
 function lyKey(R,p){const k=lyKind(R),cut=p.cut&&p.cut.length;
  const id=k==='stem'?[p.track,p.bar0,p.n,p.k||1,cut?p.cut:0,cut&&p.xf||0,p.pr&&p.pr.length?p.pr:0,...(p.back?['back']:[])]:k==='sample'?[p.sample]:k==='skip'?[skFrom(p.from),...(p.loops||[]).map(l=>[l.track,l.bar0,p.n||1,l.k||1,...(l.order?[l.order]:[])]),p.seq||[],p.res||16]:(p.pads||[]).map(x=>[x.sample,(x.steps||[]).slice().sort((a,b)=>a-b)]);
  return `${k}:${R}:${JSON.stringify(id)}`}
 function lyHas(R,p){return has(p)&&lyS().keys.has(lyKey(R,p))}
 function lyLib(p){return !!p.sample&&!String(p.sample).startsWith('stem:')}
 function lyPart(id,p){const o=snap(id,p);['fit','imp','alt','why'].forEach(k=>delete o[k]);
  return Object.assign(o,{db:p.db||0,...BLEND.fxFields(p),eq:p.eq||[0,0,0],eqOn:p.eqOn!==false,dly:p.dly||0,dt:p.dt||'1/8',fb:p.fb??0.35,dlyOn:p.dlyOn!==false,rev:p.rev||0,revOn:p.revOn!==false,harm:p.harm==null?undefined:BLEND.harmAmt(p),hk:p.hk==='oct'?'oct':undefined,cond:p.cond||undefined,tune:p.tune?{...p.tune}:undefined,fadein:p.fadein||undefined,fadeout:p.fadeout||undefined,semis:p.sample?p.semis||0:undefined})}  // (a sample's shift to the key: until the fit for the new key comes)
 function lySrc(p){return `${p.artist||''}${p.artist&&p.title?' — ':''}${p.title||''}${p.sample&&p.sub?' · '+p.sub:''}`}
 const LY_GROUPS=[['drums','Drums'],['tops','Tops'],['bass','Bass'],['vocals','Vocals'],['other','Other'],['oneshot','One-shots'],['vox','Vocal shots'],['pad','Pads'],['rack','Racks'],['skip','Step Slicers']];
 function lySvg(w){return w==='heart'?'<svg class="lyico" viewBox="0 0 24 24" aria-hidden="true"><path d="M12 20.3s-7.6-4.7-9.4-9.3C1.3 7.6 3.4 4.2 6.9 4.2c2.1 0 3.7 1.2 5.1 3.1 1.4-1.9 3-3.1 5.1-3.1 3.5 0 5.6 3.4 4.3 6.8-1.8 4.6-9.4 9.3-9.4 9.3z"/></svg>'
  :'<svg class="lyico" viewBox="0 0 24 24" aria-hidden="true"><path d="M7 3h9.6c1 0 1.8.7 2 1.6l1.3 7c.2 1.2-.7 2.4-2 2.4H13l.8 4.1c.2 1.1-.4 2.2-1.4 2.6l-.6.3L7 14V3zM7 3H3.5v11H7"/></svg>'}
 function lyIn(r){if(!r)return;const S_=lyS();S_.list=r.layers||[];S_.tags=r.tags||[];S_.keys=new Set(S_.list.map(x=>x.key));S_.sel=S_.sel.filter(t=>S_.tags.some(([x])=>x===t))}
 async function lyApi(what,body){try{const r=await api('api/stems/'+what,body||{});lyIn(r);lyDraw();draw();return r}catch(e){toast('layers: '+e.message);return null}}
 function lyLoad(){const S_=lyS();if(S_.list||S_._asked)return;S_._asked=true;lyApi('layers').then(r=>{if(!r)S_._asked=false})}
 // the heart and the thumb on a track: drawn, not characters (a track row has no emoji)
 function rateHTML(id,p){const R=role(id),k=lyKind(R),lib=k==='sample'&&lyLib(p);
  const fav=lyHas(R,p)||k==='stem'&&p.rated===1,nope=lib?TASTE.disliked.has(p.sample):p.rated===-1;
  const like=k==='stem'?' and deal more parts like it':lib?' and star the sample in your library':'';
  const no=k==='stem'?'deal fewer parts like this one':lib?'the library stops suggesting this sample':'marks this '+(k==='rack'?'rack':k==='skip'?'slicer':'part')+' as not for you (and takes it out of Layers)';
  return `<span class="trgroup trrate"><button class="tbtn trlove${fav?' on':''}" data-mxfav="${id}" aria-pressed="${fav}" aria-label="Favorite" title="${fav?'a favorite: click to take it back out of Layers':`favorite: keep this ${k==='rack'?'rack':k==='skip'?'slicer':'part'} in Layers, to put in any mashup,${like}`}">${lySvg('heart')}</button><button class="tbtn trnope${nope?' on':''}" data-mxnope="${id}" aria-pressed="${nope}" aria-label="Dislike" title="${nope?'disliked: click to take that back':'dislike: '+no}">${lySvg('thumb')}</button></span>`}
 async function lyFav(id,btn){const p=MX.slots[id],R=role(id);if(!has(p))return;const k=lyKind(R),key=lyKey(R,p),lib=k==='sample'&&lyLib(p),S_=lyS(),lbl=`${p.artist||''} — ${p.title||''}${p.sub?' · '+p.sub:''}`;
  if(lyHas(R,p)||k==='stem'&&p.rated===1){  // off again: out of Layers, and the like taken back
   if(S_.keys.has(key)){S_.keys.delete(key);lyApi('layer_unfav',{key})}
   if(k==='stem'){p.rated=0;out('rated',id,{value:0})}
   if(lib&&FAV.has(p.sample)){out('starred',id,{value:0});await toggleFav(p.sample,p.sid,lbl)}
   draw();toast('taken out of Layers');return}
  if(k==='stem'){p.rated=1;out('rated',id,{value:1});ev('like',id)}
  else if(lib){if(TASTE.disliked.has(p.sample)){out('nope',id,{value:0});toggleDislike(p.sample,p.sid)}if(!FAV.has(p.sample)){out('starred',id,{value:1});await toggleFav(p.sample,p.sid,lbl)}}
  else p.rated=0;
  const at=btn&&btn.isConnected?btn.getBoundingClientRect():null;S_.keys.add(key);draw();
  const r=await lyApi('layer_save',{role:R,key,part:lyPart(id,p),source:lySrc(p),bpm:MX.bpm,song_key:MX.key||(MX.info&&MX.info.key)||''});
  if(r&&r.layer)lyPop(r.layer,at)}
 async function lyNope(id){const p=MX.slots[id],R=role(id);if(!has(p))return;const k=lyKind(R),lib=k==='sample'&&lyLib(p),key=lyKey(R,p),S_=lyS();
  if(lib?TASTE.disliked.has(p.sample):p.rated===-1){if(lib){out('nope',id,{value:0});toggleDislike(p.sample,p.sid)}else{p.rated=0;out('rated',id,{value:0})}setTimeout(draw,60);return}
  if(S_.keys.has(key)){S_.keys.delete(key);lyApi('layer_unfav',{key})}  // (a dislike takes a favorite back)
  if(lib){if(FAV.has(p.sample)){out('starred',id,{value:0});await toggleFav(p.sample,p.sid,`${p.artist||''} — ${p.title||''}`)}out('nope',id,{value:1});toggleDislike(p.sample,p.sid)}
  else{p.rated=-1;out('rated',id,{value:-1});if(k==='stem')ev('dislike',id)}
  setTimeout(draw,60);toast(k==='stem'?'noted: fewer parts like this one · 🎲 for another':lib?'not for me: the library stops suggesting it':'noted')}
 // right after a favorite: a small box to tag it (optional; it goes by itself)
 function lyPop(L,at){let el=$('lypop');if(el)el.remove();if(!at)return;el=document.createElement('div');el.id='lypop';el.className='lypop';
  const left=Math.max(8,Math.min(innerWidth-300,at.left-120)),top=at.bottom+6>innerHeight-90?at.top-84:at.bottom+6;el.style.left=left+'px';el.style.top=top+'px';
  const paint=()=>{const x=(lyS().list||[]).find(q=>q.id===L.id)||L;el.innerHTML=`<div><b>In Layers</b> under ${esc((LY_GROUPS.find(g=>g[0]===x.role)||[0,x.role])[1])} <button class="tbtn" data-lypopx aria-label="Close">×</button></div>
   <div class="lychips">${x.tags.map(t=>`<span class="lychip">${esc(t)}</span>`).join('')}<input data-lypopin list="lytaglist" placeholder="add a tag (Enter)" aria-label="Add a tag"></div>
   <div class="sub"><button class="tbtn" data-lypopopen>open Layers</button></div>`;lyDatalist(el)};
  paint();document.body.appendChild(el);let t=setTimeout(()=>el.remove(),7000);
  el.addEventListener('focusin',()=>clearTimeout(t));
  el.addEventListener('keydown',async e=>{const i=e.target.closest('[data-lypopin]');if(e.key==='Escape'){el.remove();return}if(!i||e.key!=='Enter')return;e.preventDefault();
   const x=(lyS().list||[]).find(q=>q.id===L.id)||L,add=i.value;if(!add.trim())return;await lyApi('layer_tags',{id:L.id,tags:[...x.tags,...add.split(',')]});paint();el.querySelector('[data-lypopin]').focus()});
  el.addEventListener('click',e=>{if(e.target.closest('[data-lypopx]'))el.remove();if(e.target.closest('[data-lypopopen]')){el.remove();lyOpen(true)}});
  const away=e=>{if(!el.isConnected){document.removeEventListener('pointerdown',away,true);return}if(!el.contains(e.target)&&!e.target.closest('[data-mxfav]')){el.remove();document.removeEventListener('pointerdown',away,true)}};
  document.addEventListener('pointerdown',away,true)}
 function lyDatalist(root){const d=$('lytaglist')||document.body.appendChild(Object.assign(document.createElement('datalist'),{id:'lytaglist'}));d.innerHTML=lyS().tags.map(([t])=>`<option value="${esc(t)}">`).join('')}
 // the panel: a drawer at the right, beside the mixer (outside its redraws, so typing in it isn't interrupted)
 function lyOpen(on){const S_=lyS();S_.open=on==null?!S_.open:on;if(S_.open){lyLoad();if(S_.list)lyApi('layers')}lyVis();const b=$('mxlayersbtn');if(b)b.classList.toggle('on',S_.open);if(S_.open){const q=$('lyq');if(q)q.focus()}}
 function lyVis(){const S_=lyS();let el=$('mxlayers');const show=S_.open&&st.tab==='M';
  if(!el){if(!show)return;el=document.createElement('div');el.id='mxlayers';el.className='lyp';el.setAttribute('role','region');el.setAttribute('aria-label','Layers');
   el.innerHTML=`<div class="lyhead"><b>Layers</b><span class="sub">your favorite track parts</span><button class="tbtn" data-lyx aria-label="Close Layers" title="close">×</button></div>
    <input id="lyq" type="search" placeholder="search names, songs, tags" aria-label="Search layers"><div class="lytags" id="lytagbar"></div><div class="lylist" id="lylist"></div>`;
   document.body.appendChild(el);lyWire(el);lyDraw()}
  el.hidden=!show}
 function lyFilt(){const S_=lyS(),q=S_.q.trim().toLowerCase();return (S_.list||[]).filter(x=>S_.sel.every(t=>x.tags.includes(t))&&(!q||[x.name,x.source,x.tags.join(' '),(LY_GROUPS.find(g=>g[0]===x.role)||[])[1]||''].join(' ').toLowerCase().includes(q)))}
 function lyDraw(){const el=$('mxlayers');if(!el||el.hidden&&!lyS().open)return;const S_=lyS(),bar=$('lytagbar'),list=$('lylist');lyDatalist();
  bar.innerHTML=S_.tags.length?S_.tags.map(([t,n])=>`<button class="tbtn lychip${S_.sel.includes(t)?' on':''}" data-lysel="${esc(t)}" aria-pressed="${S_.sel.includes(t)}" title="${S_.sel.includes(t)?'show every layer again':'only the layers tagged “'+esc(t)+'”'}">${esc(t)} <span class="sub">${n}</span></button>`).join(''):'';
  if(!S_.list){list.innerHTML='<div class="sub">loading…</div>';return}
  if(!S_.list.length){list.innerHTML='<div class="sub lyempty">No layers yet. The heart on a track keeps its part here.</div>';return}
  const L=lyFilt(),ed=S_.edit;
  const row=x=>{const p=x.part,what=x.kind==='stem'?`${p.n||'?'} bar${p.n===1?'':'s'}${p.cut&&p.cut.length?' · spliced':''}`:x.kind==='rack'?`${(p.pads||[]).length} pads · ${p.n||1} bar${(p.n||1)===1?'':'s'}`:x.kind==='skip'?`${(p.loops||[]).length} layers · 1/${p.res||16}`:`${(p.steps||[]).length} hit${(p.steps||[]).length===1?'':'s'} · ${p.n||1} bar${(p.n||1)===1?'':'s'}`;
   const tagEd=ed&&ed.id===x.id&&ed.what==='tags',nameEd=ed&&ed.id===x.id&&ed.what==='name';
   return `<div class="lyrow" data-lyrow="${x.id}"><div class="lyl1"><button class="tbtn${MX._lyAud===x.id?' on':''}" data-lyaud="${x.id}" aria-label="Hear it" title="hear it once, at the mixer's tempo">${MX._lyAud===x.id?'■':'▶'}</button>
    ${nameEd?`<input data-lyname="${x.id}" value="${esc(x.name||x.source)}" aria-label="Name">`:`<span class="lyname" title="${esc(x.source)}">${esc(x.name||x.source||'(no name)')}</span>`}
    <button class="tbtn" data-lyput="${x.id}" title="put it in a ${esc(TR.name(x.role))} track: an empty one, else the first one not locked (↶ there goes back), else a new one">put in</button><button class="tbtn" data-lynew="${x.id}" title="put it in a new ${esc(TR.name(x.role))} track">＋ track</button></div>
    <div class="lyl2 sub">${x.name&&x.source?esc(x.source)+' · ':''}${what}${x.bpm?` · made at ${Math.round(x.bpm)} bpm`:''}${x.song_key?' · '+esc(x.song_key):''}</div>
    <div class="lyl3">${tagEd?`<span class="lychips">${x.tags.map(t=>`<span class="lychip">${esc(t)}<button class="lyx" data-lyuntag="${x.id}" data-t="${esc(t)}" aria-label="Remove the tag ${esc(t)}">×</button></span>`).join('')}<input data-lytagin="${x.id}" list="lytaglist" placeholder="add a tag (Enter)" aria-label="Add a tag"><button class="tbtn" data-lydone>done</button></span>`
     :`${x.tags.map(t=>`<button class="tbtn lychip${S_.sel.includes(t)?' on':''}" data-lysel="${esc(t)}">${esc(t)}</button>`).join('')}<button class="tbtn lysm" data-lytags="${x.id}" title="add or remove tags">${x.tags.length?'edit tags':'＋ tags'}</button>`}
     <button class="tbtn lysm" data-lyren="${x.id}" title="name it">rename</button><button class="tbtn lysm lyunfav" data-lyunfav="${x.id}" aria-label="Unfavorite" title="unfavorite: out of Layers (its tags are kept if you favorite it again)">${lySvg('heart')}</button></div></div>`};
  list.innerHTML=(L.length?'':'<div class="sub lyempty">Nothing matches.</div>')+LY_GROUPS.map(([R,lab])=>{const g=L.filter(x=>x.role===R);return g.length?`<section class="lygrp" data-lygrp="${R}"><h4>${lab} <span class="sub">${g.length}</span></h4>${g.map(row).join('')}</section>`:''}).join('');
  if(ed){const i=list.querySelector(ed.what==='tags'?`[data-lytagin="${ed.id}"]`:`[data-lyname="${ed.id}"]`);if(i){i.focus();if(ed.what==='name')i.select()}}}
 // a layer into the mixer, as ↶ brings a part back: it follows the mixer's tempo and key like any part put in
 async function lyPut(x,fresh){const R=x.role,ids=MX.order.filter(id=>role(id)===R);
  let id=fresh?null:ids.find(s=>!has(MX.slots[s]))||ids.find(s=>!MX.slots[s].lock);
  if(!id){if(MX.order.length>=MAXT){toast(`the mixer is full (${MAXT} tracks)`);return}id='s'+Date.now().toString(36);MX.order.push(id);MX.roles[id]=R}
  const old=MX.slots[id];if(has(old)){leaving(id);out('replaced',id,{by:'layer'});if(!(MX.hist[id]||[]).length)hpush(id)}stopSrc(id);
  const keep=old?{mute:old.mute,solo:old.solo,_c:old._c,_v:old._v,_viewMode:old._viewMode,tall:old.tall,wide:old.wide}:{};
  const part=JSON.parse(JSON.stringify(x.part));if(part.pads)part.pads.forEach(q=>{q.steps=q.steps||[]});if(part.loops){part.seq=part.seq||[];part.run=skRun(part.run);part.from=skFrom(part.from);part.density=skDens(part.density)}
  MX.slots[id]=Object.assign({db:-2},keep,part,{since:performance.now(),buf:null,_key:null,_next:null,harm:part.harm??null});if(MX.pr&&MX.pr.id===id)MX.pr=null;
  hpush(id);toast(`${x.name||x.source||'the layer'} → ${TR.name(R)}`);await sync();if(!MX.on)play(true)}
 async function lyAud(x){const was=MX._lyAud;if(MX._lyAudSrc){try{MX._lyAudSrc.stop()}catch(e){}MX._lyAudSrc=null}MX._lyAud=null;if(was===x.id){lyDraw();return}
  MX._lyAud=x.id;lyDraw();AC.resume();const p=x.part;let buf;
  try{if(x.kind==='stem'){const r=await api('api/stems/render',{track:p.track,stem:x.role,bar0:p.bar0,n:p.n,k:p.k||1,bpm:MX.bpm,semis:0,cond:p.cond,cut:p.cut&&p.cut.length?p.cut:undefined,xf:p.xf||undefined,pr:p.pr&&p.pr.length?p.pr:undefined,groove:gProf(p)});buf=TR.faded(await decode(url(r.url)),p)}
   else if(x.kind==='rack'){const r=await api('api/stems/rackloop',{bpm:MX.bpm,rack:{groove:gProf(),n:p.n||1,every:1,swing:p.swing||0,human:p.human||0,seed:p.seed||1,pads:p.pads}});buf=await decode(url(r.url))}
   else if(x.kind==='skip'){const r=await api('api/stems/skiploop',{bpm:MX.bpm,skip:skipReq(p)});buf=await decode(url(r.url))}
   else if(String(p.sample).startsWith('stem:')){const [,track,stem,bar0,n,k,semis,cond,legacy,pieces,tune]=p.sample.split(':');const r=await api('api/stems/render',{track:+track,stem,bar0:+bar0,n:+n,k:+k,bpm:MX.bpm,semis:+semis,legacy:legacy==='1',cond:+cond||undefined,cut:pieces||undefined,tune:tune||undefined});buf=await decode(url(r.url))}
   else buf=await decode(url(p.sample))}catch(e){if(MX._lyAud===x.id){MX._lyAud=null;lyDraw()}toast('layers: '+e.message);return}
  if(MX._lyAud!==x.id)return;const s=AC.createBufferSource(),g=AC.createGain();g.gain.value=0.8;s.buffer=buf;s.connect(g);g.connect(AC.destination);
  s.onended=()=>{if(MX._lyAudSrc===s){MX._lyAudSrc=null;MX._lyAud=null;lyDraw()}};MX._lyAudSrc=s;s.start()}
 function lyWire(el){const S_=lyS(),byId=id=>(S_.list||[]).find(x=>x.id===+id);
  el.addEventListener('input',e=>{if(e.target.id==='lyq'){S_.q=e.target.value;lyDraw()}});
  el.addEventListener('keydown',async e=>{const t=e.target;
   if(e.key==='Escape'){if(S_.edit){S_.edit=null;lyDraw()}else lyOpen(false);e.stopPropagation();return}
   if(e.key!=='Enter')return;
   if(t.dataset.lytagin){e.preventDefault();const x=byId(t.dataset.lytagin);if(x&&t.value.trim())await lyApi('layer_tags',{id:x.id,tags:[...x.tags,...t.value.split(',')]});return}
   if(t.dataset.lyname){e.preventDefault();const x=byId(t.dataset.lyname);S_.edit=null;if(x)await lyApi('layer_rename',{id:x.id,name:t.value});else lyDraw()}});
  el.addEventListener('click',async e=>{const b=e.target.closest('button');if(!b)return;const d=b.dataset;
   if(d.lyx!=null){lyOpen(false);return}
   if(d.lysel!=null){S_.sel=S_.sel.includes(d.lysel)?S_.sel.filter(t=>t!==d.lysel):[...S_.sel,d.lysel];lyDraw();return}
   if(d.lydone!=null){S_.edit=null;lyDraw();return}
   const x=byId(d.lyaud||d.lyput||d.lynew||d.lytags||d.lyren||d.lyunfav||d.lyuntag);if(!x)return;
   if(d.lyaud)return lyAud(x);
   if(d.lyput||d.lynew)return lyPut(x,!!d.lynew);
   if(d.lytags){S_.edit={id:x.id,what:'tags'};lyDraw();return}
   if(d.lyren){S_.edit={id:x.id,what:'name'};lyDraw();return}
   if(d.lyuntag)return lyApi('layer_tags',{id:x.id,tags:x.tags.filter(t=>t!==d.t)});
   if(d.lyunfav)return lyApi('layer_unfav',{id:x.id})})}
 document.addEventListener('click',e=>{if(e.target.closest&&e.target.closest('.tabs button'))setTimeout(lyVis,0)},true);
 window.CRATE.TR=TRACKS;window.CRATE.skTune=SKT;window.CRATE.mxSig=sig;window.CRATE.MX=MX;window.CRATE.mxState=state;window.CRATE.mxSave=save;window.CRATE.mxRoll=roll;window.CRATE.mxRollAll=rollAll;window.CRATE.mxPlay=play;window.CRATE.mxSync=sync;window.CRATE.lyPut=lyPut;window.CRATE.lyKey=lyKey;window.CRATE.mxRefreshSongs=refreshSongs;Object.assign(window.CRATE,{rkPlan,rkPasses,rackPads,rkComplete,rkSlice,rkStarter})}
// ---------- sliders: keep each one's fill (--a .. --b, see studio.css) in step with its value. The fill runs from the
// minimum, or from zero when the range spans it (EQ, tune, dB), so "all the way down" and "0" both look off.
{const paint=el=>{const mn=+el.min||0,mx=el.max===''?100:+el.max,v=+el.value,span=mx-mn||1,p=Math.max(0,Math.min(1,(v-mn)/span)),z=mn<0&&mx>0?(0-mn)/span:0;
  el.style.setProperty('--a',Math.min(p,z).toFixed(4));el.style.setProperty('--b',Math.max(p,z).toFixed(4))};
 let q=0;const all=()=>{q=0;document.querySelectorAll('input[type=range]').forEach(paint)},soon=()=>{if(!q)q=requestAnimationFrame(all)};
 document.addEventListener('input',e=>{if(e.target&&e.target.type==='range')paint(e.target)},true);
 ['change','click','dblclick','keyup'].forEach(t=>document.addEventListener(t,soon,true));
 new MutationObserver(soon).observe(document.body,{childList:true,subtree:true});all()}
// ---------- Master check (master.py): a finished mix measured for mastering, in plain words. A bounce on disk (a path or
// dropped), or the Mashup as it plays (recorded from the mixer's output); reference tracks are only measured, never kept.
{const MC={refs:[],busy:false,rec:null,last:null};
 const V={fine:['Fine','fine'],look:['Worth a look','look'],fix:['Fix','fix']};
 const lsGet=(k,d)=>{try{return JSON.parse(localStorage.getItem(k)||'null')??d}catch(e){return d}},lsSet=(k,v)=>{try{localStorage.setItem(k,JSON.stringify(v))}catch(e){}};
 MC.refs=lsGet('dcMasterRefs',[]).filter(r=>r&&r.file);  // (paths only: a dropped reference is forgotten with the page)
 const mmss=s=>{s=Math.max(0,Math.round(s));return Math.floor(s/60)+':'+String(s%60).padStart(2,'0')};
 const read=f=>new Promise((ok,no)=>{const rd=new FileReader();rd.onload=()=>ok(rd.result);rd.onerror=()=>no(rd.error);rd.readAsDataURL(f)});
 $('expbtn').insertAdjacentHTML('afterend',`<button id="mcbtn" title="Master check: is a finished mix ready to release? Loudness, peaks, dynamics, low end, the ending, with what to do in Live">Master check</button>`);
 document.body.insertAdjacentHTML('beforeend',`<div id="mcwrap" class="modal" hidden><div class="mcbox" role="dialog" aria-modal="true" aria-labelledby="mctitle">
  <div class="mchead"><h3 id="mctitle">Master check</h3><span class="sub">Measures a finished mix and says what, if anything, to do before release.</span><button id="mcx" title="close (Esc)" aria-label="close">×</button></div>
  <div class="mcin"><div>
    <div id="mcdrop" class="mydrop mcdrop">drop your bounce here <span class="sub">or</span> <input id="mcfile" type="file" accept="audio/*"></div>
    <div class="edrow"><input id="mcpath" placeholder="/path/to/bounce.wav" value="${esc(lsGet('dcMasterPath',''))}"><button id="mcgo" class="pill">check</button></div>
    <div class="edrow" id="mcmixrow"><span class="sub">or the Mashup as it plays:</span><select id="mcsecs" title="how long to record the mixer's output"><option value="30">30 s</option><option value="60">1 min</option><option value="120">2 min</option></select><button id="mcrec" title="plays the mashup and records the mixer's output, then checks it">record and check</button></div></div>
   <div class="mcrefs"><div class="sub">Reference tracks (optional): released music you'd like yours to sit beside. Shown side by side; only measured, never copied or kept.</div>
    <div id="mcreflist" class="mcreflist"></div>
    <div class="edrow"><input id="mcrefpath" placeholder="/path/to/reference.wav, or drop it here"><button id="mcrefadd">add</button></div></div></div>
  <div id="mcmsg" class="sub" aria-live="polite"></div><div id="mcout"></div><div id="mctip" class="mctip" hidden></div></div></div>`);
 const open=()=>{if(!SERVED){toast('needs the local server');return}$('mcwrap').hidden=false;refsDraw();mixRow();if(MC.last)draw(MC.last)};
 const close=()=>{$('mcwrap').hidden=true};
 $('mcbtn').onclick=open;$('mcx').onclick=close;
 $('mcwrap').addEventListener('click',e=>{if(e.target.id==='mcwrap')close()});
 document.addEventListener('keydown',e=>{if(e.key==='Escape'&&!$('mcwrap').hidden){e.stopPropagation();close()}},true);
 const mixRow=()=>{const MX=window.CRATE.MX,on=!!(MX&&MX.order.some(id=>MX.slots[id]));$('mcmixrow').hidden=!on&&!MC.rec};
 function refsDraw(){$('mcreflist').innerHTML=MC.refs.map((r,k)=>`<span class="mcref"><i class="mcsw" style="--c:${REFC[k%REFC.length]}"></i>${esc(r.name||r.file)}<button data-mcrefx="${k}" title="remove" aria-label="remove reference">×</button></span>`).join('');
  lsSet('dcMasterRefs',MC.refs.filter(r=>r.file).map(r=>({file:r.file,name:r.name})))}
 $('mcreflist').addEventListener('click',e=>{const b=e.target.closest('[data-mcrefx]');if(!b)return;MC.refs.splice(+b.dataset.mcrefx,1);refsDraw();if(MC.main)go(MC.main)});
 const addRef=r=>{if(MC.refs.length>=4){toast('four references at most');return}MC.refs.push(r);refsDraw();if(MC.main)go(MC.main)};
 $('mcrefadd').onclick=()=>{const t=$('mcrefpath').value.trim();if(!t)return;$('mcrefpath').value='';addRef({file:t,name:t.split('/').pop()})};
 $('mcrefpath').onkeydown=e=>{if(e.key==='Enter')$('mcrefadd').click()};
 const refDrop=$('mcrefpath');refDrop.ondragover=e=>{e.preventDefault()};
 refDrop.ondrop=async e=>{e.preventDefault();const f=e.dataTransfer.files[0];if(f)addRef({b64:await read(f),name:f.name})};
 // the mix to check: {file} | {b64,name} | {wav,name} (recorded)
 async function go(main,recorded){if(MC.busy)return;MC.busy=true;MC.main=main;MC.recorded=!!recorded;$('mcgo').disabled=true;
  $('mcmsg').textContent=`measuring ${main.name||main.file}${MC.refs.length?` and ${MC.refs.length} reference${MC.refs.length>1?'s':''}`:''}… (a few seconds for a long track)`;
  try{const r=await window.CRATE.api('api/master',{main,refs:MC.refs,recorded:!!recorded});MC.last=r;$('mcmsg').textContent='';draw(r)}
  catch(e){$('mcmsg').textContent='Could not check it: '+e.message}finally{MC.busy=false;$('mcgo').disabled=false}}
 $('mcgo').onclick=()=>{const t=$('mcpath').value.trim();if(!t)return;lsSet('dcMasterPath',t);go({file:t,name:t.split('/').pop()})};
 $('mcpath').onkeydown=e=>{if(e.key==='Enter')$('mcgo').click()};
 const dz=$('mcdrop');dz.ondragover=e=>{e.preventDefault();dz.classList.add('on')};dz.ondragleave=()=>dz.classList.remove('on');
 const send=async f=>{$('mcmsg').textContent='reading '+f.name+'…';go({b64:await read(f),name:f.name})};
 dz.ondrop=e=>{e.preventDefault();dz.classList.remove('on');const f=e.dataTransfer.files[0];if(f)send(f)};
 $('mcfile').onchange=e=>{const f=e.target.files[0];if(f)send(f)};
 // ---- the Mashup as it plays: the mixer's output (after MASTER when it's on), recorded in real time
 $('mcrec').onclick=()=>{if(MC.rec){MC.rec.stop();return}record(+$('mcsecs').value)};
 async function record(secs){const C=window.CRATE,MX=C.MX;if(!MX||!MX.master){toast('open Mashup and deal a mix first');return}
  const ctx=MX.master.context,src=MX.mast&&MX.mast.on&&MX.mast.chain?MX.mast.chain.out:MX.master;
  if(!MX.on)C.mxPlay(true);await ctx.resume();
  const sp=ctx.createScriptProcessor(4096,2,2),sink=ctx.createGain(),L=[],R=[],need=Math.round(secs*ctx.sampleRate);let got=0,done;
  sink.gain.value=0;const finished=new Promise(r=>done=r);
  sp.onaudioprocess=e=>{if(got>=need)return;const a=e.inputBuffer.getChannelData(0),b=e.inputBuffer.getChannelData(1);L.push(new Float32Array(a));R.push(new Float32Array(b));got+=a.length;
   $('mcmsg').textContent=`recording the mix: ${Math.min(secs,Math.round(got/ctx.sampleRate))} of ${secs} s`;if(got>=need)done()};
  src.connect(sp);sp.connect(sink);sink.connect(ctx.destination);
  MC.rec={stop:done};$('mcrec').textContent='stop and check';
  await finished;MC.rec=null;$('mcrec').textContent='record and check';
  try{src.disconnect(sp)}catch(e){}sp.disconnect();sink.disconnect();
  const n=Math.min(got,need);if(n<ctx.sampleRate*3){$('mcmsg').textContent='Too short to measure: record at least a few seconds.';return}
  const buf=new AudioBuffer({numberOfChannels:2,length:n,sampleRate:ctx.sampleRate});let at=0;
  for(let k=0;k<L.length&&at<n;k++){const m=Math.min(L[k].length,n-at);buf.copyToChannel(L[k].subarray(0,m),0,at);buf.copyToChannel(R[k].subarray(0,m),1,at);at+=m}
  go({wav:await C.wavB64(buf),name:`${(MX.name||'Mashup').trim()||'Mashup'} (recorded ${mmss(n/ctx.sampleRate)})`},true)}
 window.CRATE.master={open,go,record,MC};
 // ---- drawing the results
 const REFC=['#7fb0c9','#c4a7e0','#9fc29a','#c9a27f'];
 function card(f){const [lbl,cls]=V[f.verdict];
  return `<div class="mccard v-${cls}" data-mckey="${f.key}"><div class="mctop"><span class="mcv"><i></i>${lbl}</span><b>${esc(f.title)}</b></div>
   <div class="mcval">${esc(f.value)}</div><div class="mcwhy">${esc(f.why)}</div>${f.todo&&f.todo!=='Nothing to do.'?`<div class="mctodo">${esc(f.todo)}</div>`:''}
   ${f.live&&f.live.length?`<details class="mclive"><summary>How to do it in Live</summary><ol>${f.live.map(s=>`<li>${esc(s)}</li>`).join('')}</ol></details>`:''}</div>`}
 function draw(r){const m=r.main,worst=r.findings.some(f=>f.verdict==='fix')?'fix':r.findings.some(f=>f.verdict==='look')?'look':'fine';
  const fmt=m.format||{},said=[m.name,mmss(m.duration),fmt.format,fmt.sr?fmt.sr/1000+' kHz':''].filter(Boolean).join(' · ');
  $('mcout').innerHTML=`<div class="mcsum v-${worst}">${esc(r.summary)}</div><div class="sub mcfile">${esc(said)}</div>
   <div class="mcstats">${[['Loudness',m.lufs!=null?m.lufs.toFixed(1)+' LUFS':'–'],['True peak',m.true_peak.toFixed(1)+' dBTP'],['Loudness range',m.lra!=null?m.lra.toFixed(1)+' LU':'–'],['Low end correlation',m.low_corr.toFixed(2)]].map(([k,v])=>`<div><span>${k}</span><b>${v}</b></div>`).join('')}</div>
   <div class="mccards">${r.findings.map(card).join('')}</div>
   <div class="mccharts"><figure><figcaption>Loudness over time <span class="sub">short-term (3 s), LUFS</span></figcaption><div id="mcloud" class="mcplot"></div></figure>
    <figure><figcaption>Band balance <span class="sub">share of the energy per octave, dB</span></figcaption><div id="mcbal" class="mcplot"></div></figure></div>
   <div class="mcchain"><h4>On the Main track in Live, in this order</h4><ol>${r.chain.map(s=>`<li><b>${esc(s.device)}</b>: ${esc(s.what)}</li>`).join('')}</ol>
    <div class="sub">Then bounce it (24-bit WAV, Normalize off) and check the bounce here: the loudness should land where it says, the true peak at -1 dBTP or lower, the loudness range about the same.</div></div>
   ${r.refs.length?sideBySide(r):''}`;
  loudChart(r);balChart(r)}
 function sideBySide(r){const cols=[r.main,...r.refs],B=[['sub','Sub'],['bass','Bass'],['lowmid','Low mids'],['mid','Mids'],['high','Highs']];
  const pct=v=>v<0.1?'<0.1%':v.toFixed(1)+'%',row=(k,f)=>`<tr><th>${k}</th>${cols.map(c=>`<td>${f(c)}</td>`).join('')}</tr>`;
  return `<div class="mctabw"><table class="mctab"><thead><tr><th></th>${cols.map((c,k)=>`<th>${k?`<i class="mcsw" style="--c:${REFC[(k-1)%REFC.length]}"></i>`:'<i class="mcsw" style="--c:var(--acc)"></i>'}${esc(k?c.name:'Yours')}</th>`).join('')}</tr></thead><tbody>
   ${row('Loudness',c=>c.lufs!=null?c.lufs.toFixed(1)+' LUFS':'–')}${row('True peak',c=>c.true_peak.toFixed(1)+' dBTP')}${row('Loudness range',c=>c.lra!=null?c.lra.toFixed(1)+' LU':'–')}
   ${row('Width (side vs mid)',c=>c.side!=null?c.side.toFixed(1)+' dB':'mono')}${row('Low end correlation',c=>c.low_corr.toFixed(2))}
   ${B.map(([k,l])=>row(l,c=>pct(c.bands[k]))).join('')}</tbody></table></div>`}
 // a small SVG line chart: series [{pts:[[x,y]...], color, dash, name}], with a crosshair and a tooltip on hover
 function lineChart(el,{series,xs,ylo,yhi,xfmt,yfmt,refs=[],cat=null,h=170}){const W=Math.max(280,el.clientWidth||520),H=h,l=38,rt=10,t=10,b=24;
  const X=x=>l+(x-xs[0])/((xs[1]-xs[0])||1)*(W-l-rt),Y=y=>t+(yhi-Math.max(ylo,Math.min(yhi,y)))/((yhi-ylo)||1)*(H-t-b);
  let g='';const step=(yhi-ylo)>30?10:(yhi-ylo)>12?6:3;
  for(let y=Math.ceil(ylo/step)*step;y<=yhi;y+=step)g+=`<line x1="${l}" x2="${W-rt}" y1="${Y(y)}" y2="${Y(y)}" class="mcgrid"/><text x="${l-5}" y="${Y(y)+3}" class="mcax" text-anchor="end">${y}</text>`;
  if(cat)cat.forEach((c,k)=>{g+=`<text x="${X(k)}" y="${H-8}" class="mcax" text-anchor="middle">${c}</text>`});
  else{const n=5;for(let k=0;k<=n;k++){const x=xs[0]+(xs[1]-xs[0])*k/n;g+=`<text x="${X(x)}" y="${H-8}" class="mcax" text-anchor="${k===0?'start':k===n?'end':'middle'}">${xfmt(x)}</text>`}}
  refs.forEach(rf=>{g+=`<line x1="${l}" x2="${W-rt}" y1="${Y(rf.y)}" y2="${Y(rf.y)}" class="mcref-line" style="stroke:${rf.color||'var(--mute)'}"/><text x="${W-rt-2}" y="${Y(rf.y)-4}" class="mcax" text-anchor="end">${rf.label}</text>`});
  series.forEach(s=>{const d=s.pts.filter(p=>p[1]!=null).map((p,k)=>(k?'L':'M')+X(p[0]).toFixed(1)+','+Y(p[1]).toFixed(1)).join('');
   g+=`<path d="${d}" fill="none" stroke="${s.color}" stroke-width="2" stroke-linejoin="round" ${s.dash?'stroke-dasharray="5 4"':''}/>`;
   if(s.dots)s.pts.forEach(p=>{if(p[1]!=null)g+=`<circle cx="${X(p[0])}" cy="${Y(p[1])}" r="4" fill="${s.color}" stroke="var(--panel)" stroke-width="2"/>`})});
  el.innerHTML=`<svg width="${W}" height="${H}" viewBox="0 0 ${W} ${H}" role="img">${g}<line class="mccross" y1="${t}" y2="${H-b}" x1="0" x2="0" visibility="hidden"/><rect x="${l}" y="${t}" width="${W-l-rt}" height="${H-t-b}" fill="transparent"/></svg>`;
  const svg=el.querySelector('svg'),cross=svg.querySelector('.mccross'),tip=$('mctip');
  svg.onmousemove=e=>{const bx=svg.getBoundingClientRect(),px=e.clientX-bx.left;if(px<l||px>W-rt){cross.setAttribute('visibility','hidden');tip.hidden=true;return}
   let x=xs[0]+(px-l)/(W-l-rt)*(xs[1]-xs[0]);if(cat)x=Math.max(0,Math.min(cat.length-1,Math.round(x)));
   cross.setAttribute('x1',X(x));cross.setAttribute('x2',X(x));cross.setAttribute('visibility','visible');
   const near=s=>{let best=null;for(const p of s.pts){if(p[1]==null)continue;if(!best||Math.abs(p[0]-x)<Math.abs(best[0]-x))best=p}return best};
   tip.innerHTML=`<b>${cat?cat[x]:xfmt(x)}</b>`+series.map(s=>{const p=near(s);return p?`<div><i class="mcsw" style="--c:${s.color}"></i>${esc(s.name)}: ${yfmt(p[1])}</div>`:''}).join('');
   tip.hidden=false;const box=$('mcwrap').querySelector('.mcbox').getBoundingClientRect();tip.style.left=Math.min(e.clientX-box.left+14,box.width-170)+'px';tip.style.top=(e.clientY-box.top+$('mcwrap').querySelector('.mcbox').scrollTop+12)+'px'};
  svg.onmouseleave=()=>{cross.setAttribute('visibility','hidden');tip.hidden=true}}
 function loudChart(r){const el=$('mcloud'),m=r.main,c=m.curve||[];if(!c.length){el.innerHTML='<div class="sub">Too short for a loudness curve.</div>';return}
  const ys=c.map(p=>p[1]).filter(v=>v>-70),lo=Math.floor(Math.max(-60,Math.min(...ys,r.targets.streaming)-4)),hi=Math.ceil(Math.max(...ys,r.targets.streaming)+3);
  const refs=[{y:r.targets.streaming,label:'-14 streaming',color:'var(--mute)'}];if(m.lufs!=null)refs.push({y:m.lufs,label:'yours '+m.lufs.toFixed(1),color:'var(--acc)'});
  lineChart(el,{series:[{pts:c,color:'var(--acc)',name:'short-term'}],xs:[0,m.duration],ylo:lo,yhi:hi,xfmt:mmss,yfmt:v=>v.toFixed(1)+' LUFS',refs})}
 function balChart(r){const el=$('mcbal'),cat=['31','63','125','250','500','1k','2k','4k','8k','16k'];
  const ser=[{pts:r.main.octaves.map((v,k)=>[k,v]),color:'var(--acc)',name:'Yours',dots:true},...r.refs.map((x,k)=>({pts:x.octaves.map((v,j)=>[j,v]),color:REFC[k%REFC.length],dash:true,dots:true,name:x.name}))];
  const all=ser.flatMap(s=>s.pts.map(p=>p[1])).filter(v=>v!=null);const lo=Math.max(-80,Math.floor(Math.min(...all)/6)*6),hi=0;
  lineChart(el,{series:ser,xs:[0,cat.length-1],ylo:lo,yhi:hi,cat,xfmt:k=>cat[k]+' Hz',yfmt:v=>v.toFixed(1)+' dB'});
  if(r.refs.length)el.insertAdjacentHTML('beforeend',`<div class="mclegend">${ser.map(s=>`<span><i class="mcsw${s.dash?' dash':''}" style="--c:${s.color}"></i>${esc(s.name)}</span>`).join('')}</div>`)}
 window.addEventListener('resize',()=>{if(!$('mcwrap').hidden&&MC.last){loudChart(MC.last);balChart(MC.last)}})}
