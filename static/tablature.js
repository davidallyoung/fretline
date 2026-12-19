import {keyName, octaveName, pitchName} from './music.js';

export function tabText({title,tuning,capo,groups,key,agreement,notes}){
  const lines=[title,'Tuning (low to high) '+tuning.map(octaveName).join(' '),'Capo '+capo+' · Frets relative to capo','Time in seconds · Columns follow attacks, spacing is approximate',''];
  if(key!==null)lines.splice(3,0,'Key guide '+keyName(key)+' · '+agreement);
  for(let i=0;i<groups.length;i+=16){
    const block=groups.slice(i,i+16);
    lines.push(block[0].time.toFixed(2)+'s');
    for(let string=1;string<=6;string++){
      lines.push(pitchName(tuning[6-string]).padStart(2)+'|'+block.map(g=>{
        const n=g.notes.find(note=>note.string===string);
        return String(n?.fret??'').padStart(3,'-')+'-';
      }).join('')+'|');
    }
    lines.push('');
  }
  if(notes){
    lines.push('Sounding notes · String 1 is the top tab line','Time (s)  Note  Position');
    for(const n of notes){
      const position=n.string?'String '+n.string+', fret '+n.fret:'Unplaced';
      lines.push(n.start.toFixed(3).padEnd(10)+octaveName(n.pitch).padEnd(6)+position);
    }
  }
  return lines.join('\r\n');
}

export function synthesizeTab(groups,duration,tuning,capo){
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
