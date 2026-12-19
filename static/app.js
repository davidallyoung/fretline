'use strict';
const $ = id => document.getElementById(id);
const audio = $('audio');
const icons = {
  help:'M22 12a10 10 0 1 1-20 0 10 10 0 0 1 20 0M9 9a3 3 0 1 1 4 2.8q-1 .4-1 2M12 17h.01',
  upload:'M12 16V3m-5 5 5-5 5 5M4 15v5h16v-5',
  download:'M12 3v13m-5-5 5 5 5-5M4 16v5h16v-5',
  layers:'M2 7 12 2 22 7 12 12Z M2 12l10 5 10-5M2 17l10 5 10-5',
  guitar:'M12 8q-4-2-5 3-7 1-4 7t9-1q5-1 4-5l6-7-3-3-7 6M9 14l1 1m3-4 5-5',
  spark:'M10 4q1 8 8 9-7 1-8 9-1-8-8-9 7-1 8-9M19 2v6m-3-3h6',
  sliders:'M3 6h4m4 0h10M3 12h10m4 0h4M3 18h4m4 0h10M7 4v4h4V4ZM13 10v4h4v-4ZM7 16v4h4v-4Z',
  tab:'M3 5h18M3 12h18M3 19h18M6 3v18M18 3v18',
  play:'M6 3 20 12 6 21Z',pause:'M6 4h4v16H6zM14 4h4v16h-4z',
  restart:'M5 5v14M19 5 8 12l11 7Z',
  volume:'M3 9h4l5-5v16l-5-5H3ZM16 8q3 4 0 8M19 5q6 7 0 14',
  muted:'M3 9h4l5-5v16l-5-5H3ZM16 9l6 6m0-6-6 6'
};
function icon(name) {
  const fill = ['play','pause','restart'].includes(name) ? 'currentColor' : 'none';
  return '<svg aria-hidden="true" viewBox="0 0 24 24" fill="'+fill+'" stroke="currentColor" stroke-linecap="round" stroke-linejoin="round" stroke-width="1.8"><path d="'+icons[name]+'"/></svg>';
}
document.querySelectorAll('[data-icon]').forEach(el=>el.innerHTML=icon(el.dataset.icon));
const presets = {
  'E Standard':[40,45,50,55,59,64], 'E♭ Standard':[39,44,49,54,58,63],
  'Drop D':[38,45,50,55,59,64], 'Drop C':[36,43,48,53,57,62],
  'Hot Mulligan':[37,44,47,54,59,63], 'FACGCE':[41,45,48,55,60,64],
  'DAEAC♯E':[38,45,52,57,61,64], 'Custom':null
};
const pitchName = p=>['C','C#','D','Eb','E','F','F#','G','G#','A','Bb','B'][p%12];
const octaveName = p=>pitchName(p)+(Math.floor(p/12)-1);
const clock = t=>Math.floor(t/60)+':'+String(Math.floor(t%60)).padStart(2,'0');
let track, source='mix', tab, busy=false, tuning=[...presets['E Standard']], capo=0;
let context, splitter, gains, cursor, rowSize, activeRow, renderedRows=[], hit=[];
const channel = ()=>$('channel').value;
const names={guitar:'All guitars',lead:'Lead guitar',rhythm:'Rhythm guitar',left:'Left',center:'Center',right:'Right',
  'lead-vocal':'Lead vocals','back-vocal':'Backing vocals',hh:'Hi-hat',other:'Other'};
const models={sw:'BS-RoFormer',mega:'MVSep Mega',demucs:'Demucs'};
const unpitched=['drums','kick','snare','toms','hh','percussion','tambourine','congas','triangle'];
const extras=['lead','rhythm','left','center','right'];
let model='sw',part='guitar',hasSaved=false;
const threshold=()=>Number($('filter').value);
const detector=()=>$('detector').value;
const tabKey=()=>JSON.stringify([tuning,capo,channel(),part,threshold(),model,detector()]);
const tabs=new Map();
const stems=()=>track?.versions?.[model];
const stemUrl=key=>'/audio/'+track.id+'/'+model+'/'+key;

const keyName=id=>pitchName(id)+(id<12?' major':' minor');
const keyGuide=$('keyGuide');
for(let id=0;id<24;id++)keyGuide.add(new Option(keyName(id),id));
function setKeyEstimate(info){
  keyGuide.value='auto';
  keyGuide.options[0].text='Auto · '+(info?keyName(info.key):'Unclear');
  $('keyEstimate').textContent=info?'Estimated key · '+keyName(info.key)+
    (info.tentative?' or '+keyName(info.alternate):''):'Key unclear';
}
function referenceKey(){
  if(keyGuide.value==='off')return null;
  return keyGuide.value==='auto'?track?.mix.tonality?.key??null:Number(keyGuide.value);
}
function inScale(pitch){
  const id=referenceKey();
  if(id===null)return true;
  return (id<12?[0,2,4,5,7,9,11]:[0,2,3,5,7,8,10]).includes((pitch-id+24)%12);
}
function reviewKey(){
  const notes=tab?.groups.flatMap(group=>group.notes) || [];
  const key=referenceKey();
  const outside=notes.filter(n=>!inScale(n.pitch)).length;
  $('agreement').textContent=key===null||!notes.length?'':Math.round(100*(1-outside/notes.length))+
    '% in scale · '+outside+' outside'+(outside?' (underlined)':'');
  $('agreement').title='Counts displayed notes including repeats. Scale membership cannot verify timing or octave.';
}
keyGuide.onchange=()=>{
  reviewKey();
  if(tab)renderTab();
};

function stemButton(parent,key){
  const label=names[key] ||= key.replace(/[-_]/g,' ').replace(/^./,s=>s.toUpperCase());
  const btn=add(parent,'button','stemButton');
  btn.dataset.part=key;
  btn.onclick=()=>selectPart(key);
  add(btn,'span','stemName',label);
  const wave=stems()[key].wave;
  const mini=add(btn,'canvas','mini');
  mini.width=240;mini.height=48;
  const ctx=mini.getContext('2d');
  ctx.fillStyle='#fff';
  for(let i=0;i<80;i++){
    const a=Math.floor(i*wave.length/80), b=Math.ceil((i+1)*wave.length/80);
    const h=Math.max(2,Math.sqrt(Math.max(...wave.slice(a,b)))*46);
    ctx.fillRect(i*3,(48-h)/2,2,h);
  }
  add(btn,'small','',Math.round(stems()[key].level)+' dB');
  btn.title=label+' · average level in dBFS. Click to solo.';
}
function updateParts(){
  const list=$('partButtons');
  list.replaceChildren();
  if(!stems())return;
  const keys=Object.keys(stems());
  const primary=['guitar','vocals','bass','drums','piano','other'];
  const overview=model==='mega'?['electric-guitar','acoustic-guitar','lead-vocal','back-vocal','bass','drums',
    'kick','snare','toms','hh','keys','piano','strings','bowed_strings','guitar','vocals']:primary;
  const featured=overview.filter(k=>stems()[k]);
  const rest=keys.filter(k=>!overview.includes(k)&&!extras.includes(k)).sort((a,b)=>stems()[b].level-stems()[a].level);
  const items=add(list,'div','stemGrid');
  for(const k of [...featured,...rest.filter(k=>stems()[k].level>=-35)]) stemButton(items,k);
  const quiet=rest.filter(k=>stems()[k].level< -35);
  if(quiet.length){
    const details=add(list,'details','');
    add(details,'summary','',quiet.length+' quieter estimates · possible bleed');
    const more=add(details,'div','stemGrid');
    for(const k of quiet)stemButton(more,k);
    details.open=quiet.includes(part);
  }
  const derived=extras.filter(k=>stems()[k]);
  if(derived.length){
    add(list,'h3','',model==='mega'?'Electric guitar by position':'Additional guitar estimates');
    add(list,'div','riffHint','For an individual riff, choose Left or Right and listen for the clearest part. Single line follows one pitch at a time.');
    const subgroup=add(list,'div','stemGrid');
    for(const key of derived)stemButton(subgroup,key);
  }
  $('summary').textContent=models[model]+' · '+(keys.length-derived.length)+' outputs';
  $('partHint').textContent=model==='mega'?
    'Some categories overlap. Quiet estimates can contain other instruments. Select a stem to solo it.':
    'Select a stem to solo it. Switch models to compare the same passage.';
  partDisplay();
}
function partDisplay(){
  for(const btn of $('partButtons').querySelectorAll('button'))btn.setAttribute('aria-pressed',btn.dataset.part===part);
  $('soloLabel').textContent=names[part];
  $('stem').href=stemUrl(part);
  $('stem').download=$('title').textContent+' - '+models[model]+' - '+names[part]+'.wav';
  $('stem').title='Download '+names[part]+' as WAV';
  $('stem').lastElementChild.textContent=names[part]+' WAV';
}
function chooseModel(next,solo=true){
  model=next;
  $('channel').value='both';
  if(!stems()){
    switchTo('mix');
    clearTab('Separate the song to audition the stems.');
    return;
  }
  if(!stems()[part])part=stems().guitar?'guitar':Object.keys(stems())[0];
  updateParts();
  selectPart(part,solo);
}
function selectPart(key,solo=true){
  if(!stems()?.[key])return;
  part=key;
  $('detector').value=['lead','left','right'].includes(key)?'melody':'chords';
  $('channel').value='both';
  partDisplay();
  clearTab(unpitched.includes(part)?'Select a pitched instrument to generate a tab.':'Generate a tab for '+names[key]+'.');
  switchTo(solo?'guitar':'mix');
  if(tabs.has(tabKey()))showTab(tabs.get(tabKey()));
}
for(const btn of $('models').children)btn.onclick=()=>chooseModel(btn.dataset.model);
function notice(text='') {
  $('notice').textContent=text;
  $('notice').hidden=!text;
}
function controls() {
  const isolated=!!stems();
  $('sources').hidden=!isolated;
  $('split').hidden=isolated;
  $('ready').hidden=!isolated&&!busy;
  if(!busy)$('ready').textContent=isolated?'Ready · Select a stem below':'';
  $('stem').hidden=!isolated;
  $('parts').hidden=!isolated;
  $('saved').hidden=!hasSaved || track?.id==='current';
  $('saved').disabled=busy;
  $('channelRow').hidden=!isolated || ['left','center','right'].includes(part);
  for(const btn of $('models').children){
    btn.disabled=busy || !track;
    btn.setAttribute('aria-pressed',btn.dataset.model===model);
    btn.classList.toggle('available',!!track?.versions?.[btn.dataset.model]);
  }
  for(const btn of $('partButtons').querySelectorAll('button'))btn.disabled=busy;
  for(const id of ['play','restart','seek','mix','guitar']) $(id).disabled=!track;
  for(const id of ['load','youtube','split','reset','tuning','channel','filter','detector']) $(id).disabled=busy;
  for(const s of $('strings').children) s.disabled=busy;
  $('minus').disabled=busy || capo===0;
  $('plus').disabled=busy || capo===12;
  $('generate').disabled=busy || !isolated || unpitched.includes(part);
  $('export').disabled=!tab?.groups.length;
}
function clearTab(msg='Choose Generate tab to update the fingerings.') {
  releasePreview();
  tab=null;
  $('compare').hidden=true;
  $('rangeHint').hidden=true;
  reviewKey();
  $('empty').textContent=msg;
  $('empty').hidden=false;
  $('count').textContent='';
  $('tabs').replaceChildren();
  cursor=null;
  controls();
}
function settings() {
  $('capo').value=capo;
  [...$('strings').children].forEach((el,i)=>{
    el.value=tuning[i];
    el.title='String '+(6-i)+' · '+octaveName(tuning[i]);
    for(const opt of el.options) opt.text=+opt.value===tuning[i]?pitchName(+opt.value):octaveName(+opt.value);
  });
  if(stems()) clearTab();
  controls();
}
for(const name in presets) $('tuning').add(new Option(name,name));
tuning.forEach((_,i)=>{
  const el=document.createElement('select');
  el.setAttribute('aria-label','String '+(6-i)+' pitch');
  for(let p=28;p<=75;p++) el.add(new Option(octaveName(p),p));
  el.onchange=()=>{
    tuning[i]=+el.value;
    $('tuning').value='Custom';
    settings();
  };
  $('strings').append(el);
});
$('tuning').onchange=()=>{
  tuning=[...(presets[$('tuning').value]||tuning)];
  settings();
  if($('tuning').value==='Custom') $('strings').firstChild.focus();
};
$('minus').onclick=()=>{capo--;settings()};
$('plus').onclick=()=>{capo++;settings()};
$('channel').onchange=()=>{
  clearTab('Generate a tab for the selected guitar channel.');
  switchTo('guitar');
};
$('detector').onchange=$('filter').onchange=()=>{
  if(!tab)return;
  clearTab();
  if(tabs.has(tabKey()))showTab(tabs.get(tabKey()));
  else task(()=>processTrack('tab'));
};
$('guide').onclick=()=>$('help').showModal();
settings();

async function api(path,method='GET',body) {
  const headers={'X-Fretline':'local'};
  if(typeof body==='string') headers['Content-Type']='application/json';
  const response=await fetch(path,{method,headers,body,cache:'no-store'});
  const result=await response.json();
  if(!response.ok || result.error) throw new Error(result.error||'Request failed.');
  return result;
}
async function task(fn) {
  if(busy) return;
  busy=true; $('ready').textContent='Working…'; controls(); notice();
  try { await fn() }
  catch(e) {
    notice(e.message);
    if(!tab) clearTab('No tab yet. Try again or load a different song.');
  } finally { busy=false; controls() }
}
async function processTrack(mode,initial=false) {
  if(!initial) await api('/run/'+track.id,'POST',JSON.stringify({mode,tuning,capo,part,model,detector:detector(),channel:channel(),threshold:threshold()}));
  let result;
  while(true) {
    result=await api('/status/'+track.id);
    if(result.ready) break;
    $('ready').textContent=result.stage+' · '+result.progress+'%';
    clearTab($('ready').textContent);
    await new Promise(resolve=>setTimeout(resolve,350));
  }
  track.versions=result.versions;
  if(result.warning)notice(result.warning);
  if(initial || mode==='split'){
    if(initial)model=track.versions.mega?'mega':track.versions.sw?'sw':Object.keys(track.versions)[0]||'sw';
    part=model==='mega'&&stems()?.['electric-guitar']?'electric-guitar':'guitar';
    chooseModel(model,track.id!=='demo');
    if(initial && result.tab && JSON.stringify(result.tab.settings)===tabKey())showTab(result.tab);
  } else {
    showTab(result.tab);
  }
}
function showTab(result){
    releasePreview();
    tab=result;
    tabs.set(tabKey(),tab);
    if(!tab.groups.length) {
      clearTab(tab.dropped?'No detected notes fit this tuning. Try a lower tuning or capo.':'No clear notes found. Try a lighter note filter or another track.');
      return;
    }
    $('empty').hidden=true;
    $('rangeHint').hidden=!tab.below;
    if(tab.below)$('rangeHint').textContent=tab.below+' omitted below '+octaveName(Math.min(...tuning)+capo)+
      ' · Lowest detection '+octaveName(tab.lowest)+'. Check for octave errors before retuning.';
    $('compare').hidden=false;
    reviewKey();
    const count=tab.groups.reduce((sum,g)=>sum+g.notes.length,0);
    $('count').textContent=names[part]+' · '+count+' notes'+(tab.filtered?' · '+tab.filtered+' filtered':'')+(tab.dropped?' · '+tab.dropped+' omitted':'');
    renderTab();
    controls();
}
async function openSong(file,link,resume=false) {
  await task(async()=>{
    audio.pause();
    let next;
    if(link) {
      notice('Importing audio from YouTube…');
      next=await api('/load','POST',JSON.stringify({url:link}));
      $('link').value='';
    } else if(file) {
      if(file.size>300*1024*1024) throw new Error('Choose a file under 300 MB.');
      notice('Reading '+file.name+'…');
      const form=new FormData();
      form.append('file',file);
      next=await api('/load','POST',form);
    } else {
      next=await api(resume?'/resume':'/demo');
      $('device').textContent=next.device==='CUDA'?'GPU active':'CPU active';
    }
    const previous=track;
    releasePreview();
    track=next;
    setKeyEstimate(next.mix.tonality);
    tabs.clear();
    const restored=track.id==='current';
    $('filter').value=next.id==='demo'?'0':'0.5';
    $('detector').value='chords';
    hasSaved ||= restored;
    part='guitar'; model='sw';
    notice();
    $('channel').value='both';
    const isDemo=next.id==='demo';
    $('title').textContent=next.title || (file?file.name.replace(/\.[^.]+$/,''):'Night Drive');
    $('title').title=$('title').textContent;
    const format=link?'YouTube':file?file.name.split('.').pop().toUpperCase():'WAV';
    $('meta').textContent=format+'  ·  Stereo  ·  44.1 kHz';
    $('demo').hidden=!isDemo;
    $('reset').hidden=isDemo;
    $('length').textContent=clock(track.mix.duration);
    $('seek').max=track.mix.duration;
    clearTab(isDemo||restored?'Loading tracks…':'Separate tracks to start a tab.');
    switchTo('mix',true);
    if(previous && previous.id!=='demo') api('/track/'+previous.id,'DELETE').catch(()=>{});
    if(isDemo || restored) await processTrack('tab',true);
    if(restored && !previous)await openPassage(new URLSearchParams(location.search));

  });
}
async function openPassage(params){
  const requested=params.get('part'), preset=params.get('tuning');
  if(!Object.hasOwn(stems()||{},requested)||unpitched.includes(requested))return;
  if(Object.hasOwn(presets,preset)&&presets[preset]){
    $('tuning').value=preset;
    $('tuning').onchange();
  }
  selectPart(requested);
  const time=Number(params.get('t'));
  if(Number.isFinite(time))seek(time);
  if(!tab)await processTrack('tab');
  document.querySelector('.sheet').scrollIntoView({block:'center'});
}
$('split').onclick=()=>task(()=>processTrack('split'));
$('generate').onclick=()=>task(()=>processTrack('tab'));
$('load').onclick=()=>$('file').click();
$('youtube').onclick=()=>{
  $('linkDialog').showModal();
  $('link').select();
};
$('cancel').onclick=()=>$('linkDialog').close();
$('linkForm').onsubmit=e=>{
  e.preventDefault();
  const link=$('link').value.trim();
  if(!link) return $('link').focus();
  $('linkDialog').close();
  openSong(null,link);
};
$('file').onchange=e=>{if(e.target.files.length) openSong(e.target.files[0]);e.target.value=''};
$('reset').onclick=()=>openSong();
$('saved').onclick=()=>openSong(null,null,true);
window.ondragover=e=>e.preventDefault();
window.ondrop=e=>{e.preventDefault();if(e.dataTransfer.files.length)openSong(e.dataTransfer.files[0])};

let preview;
function releasePreview(){
  if(!preview)return;
  if(source==='tab')switchTo('mix');
  URL.revokeObjectURL(preview.url);
  preview=null;
}
function synthesizeTab(groups,duration){
  // A local mono PCM WAV shares the media clock, seeking and speed controls
  // with the original. Only allocate it when the listener asks to hear the tab.
  const rate=22050, frames=Math.ceil(duration*rate);
  const buffer=new ArrayBuffer(44+frames*2);
  const view=new DataView(buffer);
  const tag=(offset,s)=>[...s].forEach((c,i)=>view.setUint8(offset+i,c.charCodeAt(0)));
  tag(0,'RIFF');tag(8,'WAVEfmt ');tag(36,'data');
  for(const [offset,v] of [[4,36+frames*2],[16,16],[24,rate],[28,rate*2],[40,frames*2]])
    view.setUint32(offset,v,true);
  for(const [offset,v] of [[20,1],[22,1],[32,2],[34,16]])view.setUint16(offset,v,true);
  const pcm=new Int16Array(buffer,44);
  const wave=Array(1200).fill(0);
  for(const group of groups)for(const note of group.notes){
    const pitch=tuning[6-note.string]+capo+note.fret;
    const step=2*Math.PI*440*2**((pitch-69)/12)/rate;
    const first=Math.round(note.start*rate);
    const last=Math.min(frames,Math.round(note.stop*rate));
    for(let i=first;i<last;i++){
      const age=(i-first)/rate,phase=step*(i-first);
      const env=Math.min(1,age*250,(last-i)/(rate*.03))*Math.exp(-age*1.6);
      pcm[i]+=4000*env*(Math.sin(phase)+.25*Math.sin(2*phase)+.09*Math.sin(3*phase));
      const bin=Math.floor(i*wave.length/frames);
      wave[bin]=Math.max(wave[bin],Math.abs(pcm[i])/6000);
    }
  }
  return {url:URL.createObjectURL(new Blob([buffer],{type:'audio/wav'})),wave};
}
function routeAudio(){
  if(!gains) return;
  const selected=source==='guitar'?channel():'both';
  gains.forEach((g,i)=>g.gain.value=selected==='both'?1:(+selected===i?1:0));
}
async function play() {
  try {
    if(!context) {
      context=new AudioContext();
      const input=context.createMediaElementSource(audio);
      splitter=context.createChannelSplitter(2);
      // Upmix the mono tab preview before applying the stereo channel controls.
      const stereo=context.createGain();
      stereo.channelCountMode='explicit';
      stereo.channelCount=2;
      input.connect(stereo).connect(splitter);
      gains=[0,1].map(i=>{
        const gain=context.createGain();
        splitter.connect(gain,i);
        return gain;
      });
      const merger=context.createChannelMerger(2);
      gains.forEach((g,i)=>g.connect(merger,0,i));
      merger.connect(context.destination);
      routeAudio();
    }
    await context.resume();
    await audio.play();
  } catch(e) { if(e.name!=='AbortError')notice('Playback failed. Reload the song and try again.') }
}
function switchTo(kind,reset=false) {
  const position=reset?0:audio.currentTime;
  const resume=!audio.paused;
  source=kind;
  for(const name of ['mix','guitar']) $(name).setAttribute('aria-pressed',name===kind);
  ['mix','guitar','tab'].forEach((s,i)=>$('audition').children[i].setAttribute('aria-pressed',s===kind));
  routeAudio();
  const url=kind==='tab'?preview.url:'/audio/'+track.id+'/'+(kind==='guitar'?model+'/'+part:'mix');
  if(reset || audio.getAttribute('src')!==url){
    audio.src=url;
    audio.currentTime=position;
    audio.playbackRate=+$('rate').value;
    if(resume) play();
  }
  redraw();
}
$('listenMix').onclick=$('mix').onclick=()=>switchTo('mix');
$('listenStem').onclick=()=>switchTo('guitar');
$('listenTab').onclick=()=>{
  preview??=synthesizeTab(tab.groups,track.mix.duration);
  switchTo('tab');
};
$('tabPlay').onclick=()=>$('play').click();
$('follow').onchange=()=>{activeRow=-1;sync()};
audio.onseeked=()=>sync();
$('guitar').onclick=()=>switchTo('guitar');
$('play').onclick=()=>audio.paused?play():audio.pause();
$('restart').onclick=()=>seek(0);
$('seek').oninput=e=>seek(+e.target.value);
$('rate').onchange=e=>audio.playbackRate=+e.target.value;
audio.volume=+$('volume').value;
$('volume').oninput=e=>{audio.volume=+e.target.value;audio.muted=false};
$('mute').onclick=()=>audio.muted=!audio.muted;
audio.onvolumechange=()=>{
  $('mute').innerHTML=icon(audio.muted||audio.volume===0?'muted':'volume');
  $('mute').ariaLabel=audio.muted?'Unmute':'Mute';
  $('volume').value=audio.muted?0:audio.volume;
};
function seek(t) {
  audio.currentTime=Math.min(track.mix.duration,Math.max(0,t));
  sync();
}
document.addEventListener('keydown',e=>{
  if(e.code==='Space' && !e.repeat && !$('help').open && !e.target.closest('button,select,input')){
    e.preventDefault();$('play').click();
  }
});
let frame;
audio.onplay=audio.onpause=()=>{
  for(const btn of [$('play'),$('tabPlay')]){
    btn.innerHTML=icon(audio.paused?'play':'pause');
    btn.ariaLabel=audio.paused?'Play':'Pause';
  }
  cancelAnimationFrame(frame);
  animate();
};
function animate(){
  sync();
  if(!audio.paused) frame=requestAnimationFrame(animate);
}
function sync(){
  if(!track)return;
  const t=audio.currentTime;
  $('now').textContent=clock(t);
  $('seek').value=t;
  drawWave();
  if(!cursor)return;
  $('precise').textContent=clock(t)+'.'+String(Math.floor(t*100)%100).padStart(2,'0');
  const index=Math.min(renderedRows.length-1,Math.floor(t/rowSize));
  const row=renderedRows[index];
  if(index!==activeRow) {
    row.grid.append(cursor);
    activeRow=index;
    if($('follow').checked) $('tabs').scrollTop=row.grid.parentElement.offsetTop;
  }
  cursor.style.left=onRow(t-index*rowSize);
  const current=row.notes.filter(n=>n.time<=t+.0005 && t<n.end);
  hit.forEach(el=>el.classList.remove('hit'));
  hit=current.map(n=>n.el);
  hit.forEach(el=>el.classList.add('hit'));
}
let bars=[];
function redraw(){
  const canvas=$('wave');
  const dpr=window.devicePixelRatio||1;
  canvas.width=canvas.clientWidth*dpr;
  canvas.height=canvas.clientHeight*dpr;
  const wave=(source==='tab'?preview:source==='guitar'?stems()[part]:track.mix).wave;
  const total=Math.floor(canvas.clientWidth/3.4);
  bars=Array.from({length:total},(_,i)=>{
    const start=Math.floor(i*wave.length/total);
    return Math.max(...wave.slice(start,Math.max(start+1,Math.floor((i+1)*wave.length/total))));
  });
  const ticks=canvas.clientWidth>450?8:4;
  $('ticks').textContent='';
  for(let i=0;i<=ticks;i++) add($('ticks'),'span','',clock(track.mix.duration*i/ticks));
  sync();
}
function drawWave(){
  const c=$('wave'), ctx=c.getContext('2d'), h=c.height, w=c.width;
  ctx.clearRect(0,0,w,h);
  const step=w/bars.length, position=audio.currentTime/track.mix.duration*w;
  for(let i=0;i<bars.length;i++){
    const height=Math.max(2,Math.pow(bars[i],.8)*h*.91);
    ctx.fillStyle=i*step<position?'#ffd1b8':'#ff794b';
    ctx.fillRect(i*step,(h-height)/2,step*.65,height);
  }
  ctx.fillStyle='#fff3da';
  ctx.fillRect(position,0,1.6*devicePixelRatio,h);
}
function add(parent,tag,cls,txt=''){
  const el=document.createElement(tag);el.className=cls;el.textContent=txt;
  parent.append(el);return el;
}
const onRow=seconds=>(2+96*seconds/rowSize)+'%';
function renderTab(){
  const sheet=$('tabs');
  sheet.replaceChildren();
  const width=sheet.clientWidth;
  rowSize=width<500?1:width<950?2:4;
  const attacks=tab.groups.flatMap(g=>g.notes).sort((a,b)=>a.start-b.start);
  const next=Array(7).fill(Infinity);
  for(let i=attacks.length-1;i>=0;i--){
    const n=attacks[i];
    n.stop=Math.min(n.end,next[n.string]);
    next[n.string]=n.start;
  }
  const labels=tuning.map(pitchName).reverse();
  if(labels[0]===labels[5]) labels[0]=labels[0].toLowerCase();
  renderedRows=[];
  let attackIndex=0;
  for(let t=0;t<track.mix.duration;t+=rowSize) {
    const row=add(sheet,'div','row');
    const name=add(row,'div','labels');
    const grid=add(row,'div','grid');
    const notes=[];
    renderedRows.push({grid,notes});
    labels.forEach(label=>{add(name,'div','',label);add(grid,'div','line')});
    for(let i=0;i<=rowSize;i++){
      const line=add(grid,'span','marker',i<rowSize && i+t<track.mix.duration?clock(t+i):'');
      line.style.left=onRow(i);
    }
    grid.onclick=e=>{
      const rect=grid.getBoundingClientRect();
      seek(t+Math.max(0,Math.min(1,((e.clientX-rect.left)/rect.width-.02)/.96))*rowSize);
    };
    const previous=[];
    while(attackIndex<attacks.length && attacks[attackIndex].start<t+rowSize){
      const n=attacks[attackIndex++];
      const el=add(grid,'span','fret',n.fret);
      el.style.left=onRow(n.start-t);
      el.style.top=(38+24*(n.string-1))+'px';
      el.classList.toggle('outside',!inScale(n.pitch));
      el.title=octaveName(n.pitch)+' · '+n.start.toFixed(3)+'s'+(!inScale(n.pitch)?' · Outside scale':'');
      el.onclick=e=>{e.stopPropagation();seek(n.start)};
      // Keep both centers exact even for rapid repeats on the same string.
      const current={time:n.start,end:n.stop,el};
      const last=previous[n.string];
      if(last){
        const gap=(n.start-last.time)*.96*(width-94)/rowSize;
        for(const item of [last,current]){
          const size=Math.max(9,Math.min(16,(gap-2)/(.62*item.el.textContent.length)));
          item.el.style.fontSize=Math.min(size,parseFloat(item.el.style.fontSize)||16)+'px';
        }
      }
      previous[n.string]=current;
      notes.push(current);
    }
  }
  cursor=document.createElement('div');
  cursor.className='cursor';
  activeRow=-1; sync();
}
$('export').onclick=()=>{
  const title=$('title').textContent+' - '+models[model]+' - '+names[part]+(channel()==='both'?'':' - '+$('channel').selectedOptions[0].text);
  const lines=[title,'Tuning (low to high) '+tuning.map(octaveName).join(' '),'Capo '+capo+' · Frets relative to capo','Time in seconds · Columns follow attacks, spacing is approximate',''];
  if(referenceKey()!==null)lines.splice(3,0,'Key guide '+keyName(referenceKey())+' · '+$('agreement').textContent.replace(' (underlined)',''));
  for(let i=0;i<tab.groups.length;i+=16){
    const block=tab.groups.slice(i,i+16);
    lines.push(block[0].time.toFixed(2)+'s');
    for(let string=1;string<=6;string++){
      lines.push(pitchName(tuning[6-string]).padStart(2)+'|'+block.map(g=>{
        const n=g.notes.find(note=>note.string===string);
        return String(n?.fret??'').padStart(3,'-')+'-';
      }).join('')+'|');
    }
    lines.push('');
  }
  const link=document.createElement('a');
  link.href=URL.createObjectURL(new Blob([lines.join('\r\n')],{type:'text/plain;charset=utf-8'}));
  link.download=title+' - tab.txt';link.click();
  setTimeout(()=>URL.revokeObjectURL(link.href),2000);
};
window.onresize=()=>{if(track)redraw();if(tab)renderTab()};
window.addEventListener('pagehide', event=>{
  if(!event.persisted && track && track.id!=='demo') {
    fetch('/track/'+track.id,{method:'DELETE',headers:{'X-Fretline':'local'},keepalive:true}).catch(()=>{});
  }
});
openSong(null,null,!new URLSearchParams(location.search).has('demo'));
