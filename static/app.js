import {inScale, keyName, octaveName, pitchName, presets} from './music.js';
import {createMetronome} from './metronome.js';
import {synthesizeTab, tabText} from './tablature.js';
import {drawStemWave, drawWave, waveBars} from './waveform.js';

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
  metronome:'M3 21 9 3h5l6 18Z M6 15h11M11 18 21 5M16 7l4 3',
  edit:'M4 16 17 3l4 4L8 20l-5 1Z M14 6l4 4',
  volume:'M3 9h4l5-5v16l-5-5H3ZM16 8q3 4 0 8M19 5q6 7 0 14',
  muted:'M3 9h4l5-5v16l-5-5H3ZM16 9l6 6m0-6-6 6'
};
function icon(name) {
  const fill = ['play','pause','restart'].includes(name) ? 'currentColor' : 'none';
  return '<svg aria-hidden="true" viewBox="0 0 24 24" fill="'+fill+'" stroke="currentColor" stroke-linecap="round" stroke-linejoin="round" stroke-width="1.8"><path d="'+icons[name]+'"/></svg>';
}
document.querySelectorAll('[data-icon]').forEach(el=>el.innerHTML=icon(el.dataset.icon));
const clock = t=>Math.floor(t/60)+':'+String(Math.floor(t%60)).padStart(2,'0');
let track, source='mix', tab, busy=false, tuning=[...presets['E Standard']], capo=0;
let context, splitter, gains, cursor, rowSize, activeRow, renderedRows=[], hit=[];
const channel = ()=>$('channel').value;
const names={guitar:'All guitars',left:'Left',center:'Center',right:'Right',
  'lead-vocal':'Lead vocals','back-vocal':'Backing vocals',hh:'Hi-hat'};
const model='mega', modelName='MVSep Mega';
const unpitched=['drums','kick','snare','toms','hh','percussion','tambourine','congas','triangle'];
const positions=['left','center','right'];
let part='guitar',hasSaved=false;
let diagnostics=false;
// Only one task runs at a time. Keep its server trace through the final status poll.
let taskParent;
function timing(action,start,ok=true,parent=null) {
  if(!diagnostics)return;
  const headers={'X-Fretline':'local','Content-Type':'application/json'};
  if(parent)headers.traceparent=parent;
  const ms=Math.min(3600000,performance.now()-start);
  fetch('/ui-timing',{method:'POST',headers,body:JSON.stringify({action,ms,ok})}).catch(()=>{});
}
function measure(action,fn,parent=null) {
  if(!diagnostics)return fn();
  const start=performance.now();
  let ok=false;
  try {
    const result=fn();
    ok=true;
    return result;
  } finally { timing(action,start,ok,parent) }
}
const threshold=()=>Number($('filter').value);
const detector=()=>$('detector').value;
const positionChanges=new Map();
const positionKey=()=>JSON.stringify([tuning,capo,channel(),part]);
const neckPositions=()=>positionChanges.get(positionKey())||[];
const tabKey=()=>JSON.stringify([tuning,capo,channel(),part,threshold(),model,detector(),neckPositions()]);
const tabs=new Map();
const codexEdits=new Map();
let codexJob=null, codexResume=null, codexMessage='';
const stems=()=>track?.versions?.[model];
const stemUrl=key=>'/audio/'+track.id+'/'+model+'/'+key;

const keyGuide=$('keyGuide');
const showNotes=$('showNotes');
let attacks=[];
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
function reviewKey(){
  const key=referenceKey();
  const outside=attacks.filter(n=>!inScale(n.pitch,key)).length;
  $('agreement').textContent=key===null||!attacks.length?'':Math.round(100*(1-outside/attacks.length))+
    '% in scale · '+outside+' outside'+(outside?' (underlined)':'');
  $('agreement').title='Counts displayed notes including repeats. Scale membership cannot verify timing or octave.';
}
keyGuide.onchange=()=>{
  reviewKey();
  if(tab)renderTab();
};
showNotes.onchange=()=>{if(tab)updateSheet()};

const metronome=createMetronome(audio);
function bindVolume(slider,apply){
  const output=slider.nextElementSibling;
  slider.oninput=()=>{
    output.value=slider.value+'%';
    slider.setAttribute('aria-valuetext',output.value);
    apply(slider.valueAsNumber/100);
  };
  slider.oninput();
}
let trackLevel;
bindVolume($('volume'),level=>{trackLevel=level;routeAudio()});
bindVolume($('metronomeVolume'),metronome.setVolume);
let rhythm, beatPosition;
function enableClick(on){
  $('metronome').setAttribute('aria-pressed',on);
  metronome.setEnabled(on);
}
function setRhythm(value){
  rhythm=value;
  const automatic=value===track.mix.rhythm;
  const signature=value?.signature;
  const pulses=signature?parseInt(signature)/(signature.endsWith('/8')?3:1):null;
  $('rhythm').disabled=false;
  $('rhythmLabel').textContent=value?(automatic?'Estimated':'Custom'):'';
  $('rhythmValue').textContent=value?value.bpm+' BPM · '+(signature||(automatic?'Meter unclear':'No accent')):'Set BPM & meter';
  $('metronome').disabled=!value;
  if(!value)enableClick(false);
  metronome.setGrid(value?.beats||[],pulses,value?.downbeat);
}
$('metronome').onclick=()=>measure('metronome',()=>enableClick($('metronome').getAttribute('aria-pressed')!=='true'));
$('rhythm').onclick=()=>{
  const estimate=track.mix.rhythm;
  $('rhythmEstimate').textContent=estimate?'Estimated at original speed · '+estimate.bpm+' BPM · '+
    (estimate.signature||'Meter unclear'):'No clear beat detected. Enter a tempo to start.';
  $('bpm').value=rhythm?.bpm??'';
  $('signature').value=rhythm?.signature||'';
  $('alignBeat').checked=false;
  beatPosition=audio.currentTime;
  $('beatPosition').textContent=beatPosition.toFixed(3)+' s';
  $('autoRhythm').hidden=!estimate;
  $('rhythmDialog').showModal();
};
$('autoRhythm').onclick=()=>{
  setRhythm(track.mix.rhythm);
  $('rhythmDialog').close();
};
$('cancelRhythm').onclick=()=>$('rhythmDialog').close();
$('rhythmForm').onsubmit=e=>{
  e.preventDefault();
  const bpm=+$('bpm').value, signature=$('signature').value;
  const align=$('alignBeat').checked;
  if(align || bpm!==rhythm?.bpm){
    const period=60/bpm;
    const anchor=align?beatPosition:rhythm?.anchor??rhythm?.beats[rhythm.downbeat]??0;
    const downbeat=Math.floor(anchor/period+1e-8);
    const beats=[];
    for(let i=-downbeat;anchor+i*period<track.mix.duration;i++)beats.push(Math.max(0,anchor+i*period));
    setRhythm({bpm,signature,beats,downbeat,anchor});
  }else if(signature!==(rhythm.signature||'')){
    setRhythm({...rhythm,signature});
  }
  $('rhythmDialog').close();
};

let guided=false;
function stemButton(parent,key){
  const label=names[key] ||= key.replace(/[-_]/g,' ').replace(/^./,s=>s.toUpperCase());
  const btn=add(parent,'button','stemButton');
  btn.dataset.part=key;
  btn.onclick=()=>selectPart(key);
  add(btn,'span','stemName',label);
  const wave=stems()[key].wave;
  const mini=add(btn,'canvas','mini');
  drawStemWave(mini,wave);
  add(btn,'small','',Math.round(stems()[key].level)+' dB');
  btn.title=label+' · average level in dBFS. Click to solo.';
}
function guitarKey(primary,useGuidance=guided){
  const alternative=primary.replace(/^guitar-/,'guided-');
  return useGuidance && stems()[alternative]?alternative:primary;
}
function guitarCard(parent,key){
  const info=stems()[key];
  const card=add(parent,'div','guitarCard');
  const btn=add(card,'button','guitarPart');
  btn.dataset.part=key;
  btn.onclick=()=>selectPart(key);
  const [role,side]=info.label.split(' · ');
  const title=add(btn,'span','partName',role);
  add(title,'small','',side);
  const strip=add(btn,'span','partWave');
  drawStemWave(add(strip,'canvas','mini'),info.wave);
  if(info.cue==null)return;
  const marker=add(strip,'span','cueMarker');
  marker.style.left=100*info.cue/info.duration+'%';
  const jump=add(card,'button','jumpCue');
  jump.innerHTML=icon('play');
  add(jump,'span','',clock(info.cue));
  jump.title=jump.ariaLabel='Play clearest passage of '+info.label+' at '+clock(info.cue);
  jump.onclick=()=>{
    if(part!==key)selectPart(key);
    else switchTo('guitar');
    seek(info.cue);
    if(audio.paused)play();
  };
}
function guitarList(list,primary,derived){
  const order=['Rhythm','Lead','Intro','Strummed','Outro','Additional'];
  const rank=k=>order.indexOf(names[k].split(' ')[0]);
  primary.sort((a,b)=>rank(a)-rank(b)||names[a].localeCompare(names[b]));
  add(list,'h3','guitarHeading','Electric guitar parts');
  add(list,'p','riffHint','Choose a part to solo it, or play a timestamp to hear its clearest passage. Roles are estimated.');
  const grid=add(list,'div','guitarGrid');
  function render(){
    grid.replaceChildren();
    for(const k of primary)guitarCard(grid,guitarKey(k));
  }
  render();
  const alternatives=primary.some(k=>guitarKey(k,true)!==k);
  if(!alternatives && !derived.length)return;
  const advanced=add(list,'details','guitarOptions');
  add(advanced,'summary','','Advanced guitar options');
  advanced.open=positions.includes(part);
  if(alternatives){
    const label=add(advanced,'label','method','Separation method');
    const select=add(label,'select','');
    select.id='guitarMethod';
    select.add(new Option('Tone and timing','tone'));
    select.add(new Option('Audio-guided','guided'));
    select.value=guided?'guided':'tone';
    add(advanced,'p','riffHint','Audio guidance follows a short example of each part. Identical estimates appear only once.');
    select.onchange=()=>{
      guided=select.value==='guided';
      const current=stems()[part]?.primary;
      render();
      if(current && guitarKey(current)!==part)selectPart(guitarKey(current),source!=='mix');
      else partDisplay();
    };
  }
  if(derived.length){
    add(advanced,'h3','','By stereo position');
    const subgroup=add(advanced,'div','stemGrid');
    for(const key of derived)stemButton(subgroup,key);
  }
}
function updateParts(){
  const list=$('partButtons');
  list.replaceChildren();
  if(!stems())return;
  const all=Object.keys(stems());
  const keys=all.filter(k=>!stems()[k].primary);
  for(const k of all)if(stems()[k].label)names[k]=stems()[k].label;
  const overview=['electric-guitar','acoustic-guitar','lead-vocal','back-vocal','bass','drums',
    'kick','snare','toms','hh','keys','piano','strings','bowed_strings','guitar','vocals'];
  const featured=overview.filter(k=>stems()[k]);
  const rest=keys.filter(k=>!overview.includes(k)&&!positions.includes(k)).sort((a,b)=>stems()[b].level-stems()[a].level);
  const items=add(list,'div','stemGrid');
  for(const k of [...featured,...rest.filter(k=>stems()[k].level>=-35)]) stemButton(items,k);
  const quiet=rest.filter(k=>stems()[k].level< -35);
  if(quiet.length){
    const details=add(list,'details','');
    add(details,'summary','',quiet.length+' quieter estimate'+(quiet.length===1?'':'s')+' · possible bleed');
    const more=add(details,'div','stemGrid');
    for(const k of quiet)stemButton(more,k);
    details.open=quiet.includes(part);
  }
  const derived=positions.filter(k=>stems()[k]);
  const primary=all.filter(k=>stems()[k].primary===k);
  if(primary.length)guitarList(list,primary,derived);
  else if(derived.length){
    add(list,'h3','','Electric guitar by position');
    add(list,'div','riffHint','For an individual riff, choose Left or Right and listen for the clearest part. Single line follows one pitch at a time.');
    const subgroup=add(list,'div','stemGrid');
    for(const key of derived)stemButton(subgroup,key);
  }
  const count=primary.length;
  $('summary').textContent=count?count+' guitar part'+(count===1?'':'s'):
    modelName+' · '+(keys.length-derived.length)+' outputs';
  $('partHint').textContent=count?'Electric guitar combines all the electric parts. Choose an individual guitar below.':
    'Select a stem to solo it. Some categories overlap and quiet estimates can contain other instruments.';
}
function partDisplay(){
  for(const btn of $('partButtons').querySelectorAll('[data-part]'))btn.setAttribute('aria-pressed',btn.dataset.part===part);
  $('soloLabel').textContent=names[part];
  $('stem').href=stemUrl(part);
  const method=stems()[part].primary?(part.startsWith('guided-')?'Audio-guided':'Tone and timing'):modelName;
  $('stem').download=$('title').textContent+' - '+method+' - '+names[part]+'.wav';
  $('stem').title='Download '+names[part]+' as WAV';
  $('stem').lastElementChild.textContent=names[part]+' WAV';
}
function selectPart(key,solo=true){
  if(!stems()?.[key])return;
  part=key;
  $('detector').value=['left','right'].includes(key)?'melody':'chords';
  $('channel').value='both';
  partDisplay();
  clearTab(unpitched.includes(part)?'Select a pitched instrument to generate a tab.':'Generate a tab for '+names[key]+'.');
  switchTo(solo?'guitar':'mix');
  if(tabs.has(tabKey()))measure('cached_tab',()=>showTab(tabs.get(tabKey())));
}
function notice(text='') {
  $('notice').textContent=text;
  $('notice').hidden=!text;
}
function controls() {
  const isolated=!!stems();
  $('sources').hidden=!isolated;
  $('split').hidden=!track || isolated || busy;
  $('ready').hidden=isolated || !busy;
  $('stem').hidden=!isolated;
  $('parts').hidden=!isolated;
  $('saved').hidden=!hasSaved || track?.id==='current';
  $('saved').disabled=busy;
  $('channelRow').hidden=!isolated || positions.includes(part) || !!stems()?.[part]?.primary;
  for(const btn of $('partButtons').querySelectorAll('button,select'))btn.disabled=busy;
  for(const id of ['play','restart','seek','mix','guitar']) $(id).disabled=!track;
  for(const id of ['load','youtube','split','reset','tuning','channel','filter','detector']) $(id).disabled=busy;
  for(const s of $('strings').children) s.disabled=busy;
  $('minus').disabled=busy || capo===0;
  $('plus').disabled=busy || capo===12;
  $('generate').disabled=busy || !isolated || unpitched.includes(part);
  $('export').disabled=!attacks.length;
  codexControls();
}
function clearTab(msg='Choose Generate tab to update the fingerings.') {
  if(!codexJob)codexMessage='';
  releasePreview();
  tab=null;
  attacks=[];
  $('compare').hidden=true;
  $('neck').hidden=true;
  $('noteGuide').hidden=true;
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
function refreshTab(){
  if(!tab)return;
  clearTab();
  if(tabs.has(tabKey()))measure('cached_tab',()=>showTab(tabs.get(tabKey())));
  else task('tab',()=>processTrack('tab'));
}
$('detector').onchange=$('filter').onchange=refreshTab;
$('guide').onclick=()=>$('help').showModal();
settings();

async function api(path,method='GET',body) {
  const headers={'X-Fretline':'local'};
  if(typeof body==='string') headers['Content-Type']='application/json';
  const response=await fetch(path,{method,headers,body,cache:'no-store'});
  if(busy && response.headers.has('traceparent'))taskParent=response.headers.get('traceparent');
  const result=await response.json();
  if(!response.ok || result.error){
    const error=new Error(result.error||'Request failed.');
    error.resumable=result.resumable;
    throw error;
  }
  return result;
}
async function task(action,fn) {
  if(busy) return;
  const start=performance.now();
  taskParent=null;
  let ok=false;
  busy=true; $('ready').textContent='Working…'; controls(); notice();
  try { await fn(); ok=true }
  catch(e) {
    notice(e.message);
    if(!tab) clearTab('No tab yet. Try again or load a different song.');
  } finally {
    busy=false; controls();
    timing(action,start,ok,taskParent);
    taskParent=null;
  }
}
async function processTrack(mode,initial=false) {
  if(!initial) await api('/run/'+track.id,'POST',JSON.stringify({
    mode,tuning,capo,part,model,detector:detector(),channel:channel(),threshold:threshold(),positions:neckPositions()
  }));
  let result;
  while(true) {
    result=await api('/status/'+track.id);
    if(result.ready) break;
    $('ready').textContent=result.stage+' · '+result.progress+'%';
    clearTab($('ready').textContent);
    await new Promise(resolve=>setTimeout(resolve,350));
  }
  track.versions=result.versions;
  if(initial || mode==='split'){
    const available=stems();
    if(!available){
      clearTab('Separate tracks to start a tab.');
      return;
    }
    const preferred=['electric-guitar','guitar','acoustic-guitar','keys'];
    const keys=Object.keys(available);
    part=result.tab?.settings[3] ?? preferred.find(key=>available[key]) ??
      keys.find(key=>!unpitched.includes(key)) ?? keys[0];
    guided=part.startsWith('guided-');
    updateParts();
    selectPart(part,track.id!=='demo');
    if(initial && result.tab && JSON.stringify(result.tab.settings)===tabKey())showTab(result.tab);
    else if(initial && track.id==='demo')await processTrack('tab');
  } else {
    showTab(result.tab);
  }
}
function showTab(result){
  releasePreview();
  tabs.set(tabKey(),result);
  const edits=codexEdits.get(positionKey());
  tab=edits?.enabled?{...result,groups:edits.groups,unplaced:[],dropped:0,below:0,lowest:null,filtered:0}:result;
  if(!tab.groups.length && !tab.dropped) {
    clearTab('No clear notes found. Try a lighter note filter or another track.');
    return;
  }
  updateSheet();
}
function updateSheet(){
  const show=showNotes.checked;
  attacks=tab.groups.flatMap(g=>g.notes);
  if(show)attacks=attacks.concat(tab.unplaced);
  attacks.sort((a,b)=>a.start-b.start || b.pitch-a.pitch);
  const next=Array(7).fill(Infinity);
  for(let i=attacks.length-1;i>=0;i--){
    const n=attacks[i];
    if(!n.string)continue;
    n.stop=Math.min(n.end,next[n.string]);
    next[n.string]=n.start;
  }
  $('empty').hidden=!!attacks.length;
  $('empty').textContent='No detected notes fit this tuning. Turn on Show notes or try another tuning or capo.';
  $('rangeHint').hidden=!tab.below;
  if(tab.below)$('rangeHint').textContent=tab.below+' below '+octaveName(Math.min(...tuning)+capo)+
    ' · Lowest detection '+octaveName(tab.lowest)+'. Check for octave errors before retuning.';
  $('compare').hidden=!attacks.length;
  showNeck();
  $('listenTab').disabled=!tab.groups.length;
  $('noteGuide').hidden=!show;
  $('positions').textContent='Select a note to see where to play it.';
  $('unplacedHint').hidden=!tab.dropped;
  reviewKey();
  $('count').textContent=names[part]+' · '+attacks.length+' notes'+(tab.filtered?' · '+tab.filtered+' filtered':'')+
    (tab.dropped?' · '+tab.dropped+(show?' unplaced':' omitted'):'');
  measure('render',renderTab,taskParent);
  controls();
}
async function openSong(file,link,resume=false) {
  await task(link?'youtube':file?'import':'open',async()=>{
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
      diagnostics=next.diagnostics;
      $('device').textContent=next.device==='CUDA'?'GPU active':'CPU active';
    }
    const previous=track;
    releasePreview();
    track=next;
    guided=false;
    setKeyEstimate(next.mix.tonality);
    enableClick(false);
    setRhythm(next.mix.rhythm);
    tabs.clear();
    codexEdits.clear();
    codexMessage='';
    codexResume=null;
    positionChanges.clear();
    const restored=track.id==='current';
    $('filter').value=next.id==='demo'?'0':'0.5';
    $('detector').value='chords';
    hasSaved ||= restored;
    part='guitar';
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
  guided=requested.startsWith('guided-');
  if(guided || positions.includes(requested) || part.startsWith('guided-')){
    part=requested;
    updateParts();
  }
  if(Object.hasOwn(presets,preset)&&presets[preset]){
    $('tuning').value=preset;
    $('tuning').onchange();
  }
  selectPart(requested);
  const time=Number(params.get('t'));
  if(Number.isFinite(time))seek(time);
  if(!tab)await processTrack('tab');
  const target=location.hash==='#parts'?$('parts'):document.querySelector('.sheet');
  target.scrollIntoView({block:'center'});
}
$('split').onclick=()=>task('split',()=>processTrack('split'));
$('generate').onclick=()=>task('tab',async()=>{
  const edits=codexEdits.get(positionKey());
  if(edits)edits.enabled=false;
  await processTrack('tab');
});

function codexControls(){
  const sessions=stems()?.[part]?.codexSessions;
  $('codexBar').hidden=!sessions;
  if(!sessions)return;
  const edits=codexEdits.get(positionKey());
  const available=edits && tabs.has(tabKey());
  const duration=stems()[part].duration;
  const side=channel()==='both'?'':' · '+$('channel').selectedOptions[0].text;
  $('codexUsage').textContent=names[part]+side+' · '+clock(duration)+' · Sends the full stem online in '+
    sessions+' section'+(sessions===1?'':'s')+'. Invalid notes get one retry (up to '+(2*sessions)+' sessions total).';
  $('codexSend').hidden=!!codexJob;
  $('codexSend').disabled=busy;
  $('codexSend').textContent=codexResume===positionKey()?'Resume transcription':'Transcribe full stem';
  $('codexStop').hidden=!codexJob;
  $('codexStop').disabled=!codexJob?.url || codexJob.stopping;
  for(const id of ['codexCompare','codexUndo']){
    $(id).hidden=!available || !!codexJob;
    $(id).disabled=busy;
  }
  $('codexCompare').textContent=edits?.enabled?'Show local tab':'Show Codex tab';
  const gaps=edits?.missing;
  const label=gaps?.length?'Partial Codex tab · Missing section'+(gaps.length===1?'':'s')+' '+gaps.join(', '):'Showing full Codex tab';
  const info=available?(edits.enabled?label:'Showing local tab')+' · '+edits.model:'';
  $('codexStatus').textContent=codexJob?.stopping?'Finishing active sections…':codexMessage || info;
}
$('codexSend').onclick=()=>task('tab',async()=>{
  const key=positionKey();
  audio.pause();
  codexJob={url:null,stopping:false};
  codexMessage='Preparing the stem…';
  codexControls();
  try{
    if(!tabs.has(tabKey()))await processTrack('tab');
    const {job}=await api('/codex/'+track.id,'POST',JSON.stringify({
      part,channel:channel(),tuning,capo,sendStem:true
    }));
    codexJob.url='/codex/'+track.id+'/'+job;
    codexResume=null;
    while(true){
      const result=await api(codexJob.url);
      if(result.ready){
        if(result.resumable)codexResume=key;
        codexEdits.set(key,{enabled:true,groups:result.groups,model:result.model,missing:result.missing});
        codexMessage='';
        showTab(tabs.get(tabKey()));
        break;
      }
      if(result.stopped){
        if(result.resumable)codexResume=key;
        codexMessage='Stopped. Your previous tab is unchanged.';
        break;
      }
      $('codexStop').textContent=result.workers>1?'Stop after active sections':'Stop after section';
      codexMessage=result.total?
        'Transcribing · '+result.completed+' of '+result.total+' sections complete'+
        (result.retries?' · '+result.retries+' section'+(result.retries===1?'':'s')+' sent for retry':''):
        'Waiting for Codex…';
      codexControls();
      await new Promise(resolve=>setTimeout(resolve,1000));
    }
  }catch(err){
    if(err.resumable)codexResume=key;
    codexMessage=err.message;
    throw err;
  }finally{
    codexJob=null;
  }
});
$('codexStop').onclick=async()=>{
  const job=codexJob;
  if(!job?.url)return;
  job.stopping=true;
  codexControls();
  try{await api(job.url,'DELETE')}
  catch(err){job.stopping=false;codexControls();notice(err.message)}
};
function changeEdits(undo){
  const edits=codexEdits.get(positionKey());
  if(undo)codexEdits.delete(positionKey());
  else edits.enabled=!edits.enabled;
  codexMessage='';
  showTab(tabs.get(tabKey()));
}
$('codexCompare').onclick=()=>changeEdits(false);
$('codexUndo').onclick=()=>changeEdits(true);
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
function routeAudio(){
  if(!gains) return;
  const selected=source==='guitar'?channel():'both';
  gains.forEach((g,i)=>g.gain.value=(selected==='both'||+selected===i)?trackLevel:0);
}
async function play() {
  const start=performance.now(), action='play.'+(source==='guitar'?'stem':source);
  try {
    if(!context) {
      context=new AudioContext();
      metronome.connect(context);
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
    timing(action,start);
  } catch(e) {
    if(e.name==='AbortError')return;
    timing(action,start,false);
    notice('Playback failed. Reload the song and try again.');
    if(diagnostics)api('/playback-error','POST').catch(()=>{});
  }
}
let sourceStarted;
function sourceReady(ok) {
  if(sourceStarted!==undefined)timing('switch',sourceStarted,ok);
  sourceStarted=undefined;
}
audio.oncanplay=()=>sourceReady(true);
audio.onerror=()=>sourceReady(false);
function switchTo(kind,reset=false) {
  const position=reset?0:audio.currentTime;
  const resume=!audio.paused;
  source=kind;
  for(const name of ['mix','guitar']) $(name).setAttribute('aria-pressed',name===kind);
  ['mix','guitar','tab'].forEach((s,i)=>$('audition').children[i].setAttribute('aria-pressed',s===kind));
  routeAudio();
  const url=kind==='tab'?preview.url:'/audio/'+track.id+'/'+(kind==='guitar'?model+'/'+part:'mix');
  if(reset || audio.getAttribute('src')!==url){
    if(diagnostics)sourceStarted=performance.now();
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
  preview??=measure('synthesize',()=>synthesizeTab(tab.groups,track.mix.duration,tuning,capo));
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
$('mute').onclick=()=>audio.muted=!audio.muted;
audio.onvolumechange=()=>{
  $('mute').innerHTML=icon(audio.muted?'muted':'volume');
  $('mute').ariaLabel=$('mute').title=audio.muted?'Unmute all':'Mute all';
};
function seek(t) {
  audio.currentTime=Math.min(track.mix.duration,Math.max(0,t));
  sync();
}
document.addEventListener('keydown',e=>{
  if(e.code==='Space' && !e.repeat && !document.querySelector('dialog[open]') && !e.target.closest('button,select,input')){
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
let changes=[];
function setPosition(time,fret){
  if(busy)return;
  const next=changes.filter(([start])=>Math.abs(start-time)>=.0005);
  if(fret!==undefined)next.push([time,fret]);
  next.sort((a,b)=>a[0]-b[0]);
  if(changes.length)tabs.delete(tabKey());
  positionChanges.set(positionKey(),next);
  refreshTab();
}
$('position').onchange=e=>{
  // Treat a click on any note of a strum as a change for its entire shape.
  const now=audio.currentTime;
  const group=tab.groups.find(g=>g.notes.some(n=>Math.abs(n.start-now)<.0005));
  setPosition(group?.time??now,e.target.value==='auto'?null:Number(e.target.value));
};
function showNeck(){
  $('neck').hidden=!tab.groups.length || !!codexEdits.get(positionKey())?.enabled;
  changes=neckPositions();
  const select=$('position');
  select.replaceChildren(new Option('Auto','auto'));
  for(let i=0;i<=tab.frets-capo-3;i++)select.add(new Option('Frets '+i+'–'+(i+3),i));
  const list=$('changes');
  list.textContent=changes.length?'':'Choose a fret range to guide this passage.';
  for(const [time,fret] of changes){
    const item=add(list,'span');
    const stamp=time.toFixed(3)+'s';
    const jump=add(item,'button','',stamp+' · '+(fret===null?'Auto':fret+'–'+(fret+3)));
    jump.title='Go to position change';
    jump.onclick=()=>seek(time);
    const remove=add(item,'button','','×');
    remove.ariaLabel='Remove position change at '+stamp;
    remove.onclick=()=>setPosition(time);
  }
}
function sync(){
  if(!track)return;
  const t=audio.currentTime;
  $('now').textContent=clock(t);
  $('seek').value=t;
  drawWave($('wave'),bars,t/track.mix.duration);
  if(!cursor)return;
  const active=changes.findLast(([time])=>time<=t+.0005);
  const position=String(active?.[1]??'auto');
  if($('position').value!==position)$('position').value=position;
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
  const wave=(source==='tab'?preview:source==='guitar'?stems()[part]:track.mix).wave;
  bars=waveBars(canvas,wave);
  const ticks=canvas.clientWidth>450?8:4;
  $('ticks').textContent='';
  for(let i=0;i<=ticks;i++) add($('ticks'),'span','',clock(track.mix.duration*i/ticks));
  sync();
}
function add(parent,tag,cls,txt=''){
  const el=document.createElement(tag);el.className=cls;el.textContent=txt;
  parent.append(el);return el;
}
const onRow=seconds=>(2+96*seconds/rowSize)+'%';
function showPositions(note){
  const info=$('positions');
  info.replaceChildren();
  add(info,'strong','',octaveName(note.pitch)+' at '+note.start.toFixed(3)+'s'+(note.string?'':' · Unplaced'));
  for(let string=1;string<=6;string++){
    const fret=note.pitch-tuning[6-string]-capo;
    if(fret<0 || fret+capo>tab.frets)continue;
    const label='String '+string+' · '+(fret?'fret '+fret:'open');
    if(string===note.string)add(info,'b','',label+' (tab)');
    else add(info,'span','',label);
  }
  if(info.childElementCount===1)add(info,'span','','Out of range for this tuning and capo');
}
function markAttack(el,n,notes,t){
  el.style.left=onRow(n.start-t);
  const outside=!inScale(n.pitch,referenceKey());
  el.classList.toggle('outside',outside);
  el.title=octaveName(n.pitch)+' · '+n.start.toFixed(3)+'s'+(outside?' · Outside scale':'');
  el.onclick=e=>{
    e.stopPropagation();
    if(showNotes.checked)showPositions(n);
    seek(n.start);
  };
  const current={time:n.start,end:n.stop??n.end,el};
  notes.push(current);
  return current;
}
function renderTab(){
  const sheet=$('tabs');
  sheet.replaceChildren();
  cursor=null;
  if(!attacks.length)return;
  const width=sheet.clientWidth;
  rowSize=width<500?1:width<950?2:4;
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
    const previous=[],laneEnds=[];
    const pitches=showNotes.checked?add(grid,'div','pitches'):null;
    while(attackIndex<attacks.length && attacks[attackIndex].start<t+rowSize){
      const n=attacks[attackIndex++];
      if(pitches){
        // Stack close labels without moving them away from their attack times.
        const x=(n.start-t)*.96*(width-94)/rowSize;
        let lane=0;
        while(laneEnds[lane]>x)lane++;
        laneEnds[lane]=x+38;
        const pitch=add(pitches,'button','pitch',octaveName(n.pitch));
        pitch.style.top=(lane*26+13)+'px';
        pitch.classList.toggle('unplaced',!n.string);
        markAttack(pitch,n,notes,t);
      }
      if(!n.string)continue;
      const el=add(grid,'span','fret',n.fret);
      el.style.top=(38+24*(n.string-1))+'px';
      // Keep both centers exact even for rapid repeats on the same string.
      const current=markAttack(el,n,notes,t);
      const last=previous[n.string];
      if(last){
        const gap=(n.start-last.time)*.96*(width-94)/rowSize;
        for(const item of [last,current]){
          const size=Math.max(9,Math.min(16,(gap-2)/(.62*item.el.textContent.length)));
          item.el.style.fontSize=Math.min(size,parseFloat(item.el.style.fontSize)||16)+'px';
        }
      }
      previous[n.string]=current;
    }
    if(pitches)pitches.style.height=laneEnds.length*26+'px';
  }
  cursor=document.createElement('div');
  cursor.className='cursor';
  activeRow=-1; sync();
}
$('export').onclick=()=>measure('export',()=>{
  const edits=codexEdits.get(positionKey());
  const suffix=edits?.enabled?(edits.missing?.length?' - Partial Codex tab':' - Codex'):'';
  const title=$('title').textContent+' - '+modelName+' - '+names[part]+(channel()==='both'?'':' - '+$('channel').selectedOptions[0].text)+suffix;
  const text=tabText({
    title, tuning, capo, groups:tab.groups, key:referenceKey(),
    notes:showNotes.checked?attacks:null,
    agreement:$('agreement').textContent.replace(' (underlined)','')
  });
  const link=document.createElement('a');
  link.href=URL.createObjectURL(new Blob([text],{type:'text/plain;charset=utf-8'}));
  link.download=title+(showNotes.checked?' - tab and notes.txt':' - tab.txt');link.click();
  setTimeout(()=>URL.revokeObjectURL(link.href),2000);
});
window.onresize=()=>{if(track)redraw();if(tab)renderTab()};
window.addEventListener('pagehide', event=>{
  if(codexJob?.url)fetch(codexJob.url,{method:'DELETE',headers:{'X-Fretline':'local'},keepalive:true}).catch(()=>{});
  if(!event.persisted && track && track.id!=='demo') {
    fetch('/track/'+track.id,{method:'DELETE',headers:{'X-Fretline':'local'},keepalive:true}).catch(()=>{});
  }
});
openSong(null,null,!new URLSearchParams(location.search).has('demo'));
