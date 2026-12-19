export function drawStemWave(mini,wave){
  mini.width=240;mini.height=48;
  const ctx=mini.getContext('2d');
  ctx.fillStyle='#fff';
  for(let i=0;i<80;i++){
    const a=Math.floor(i*wave.length/80), b=Math.ceil((i+1)*wave.length/80);
    const h=Math.max(2,Math.sqrt(Math.max(...wave.slice(a,b)))*46);
    ctx.fillRect(i*3,(48-h)/2,2,h);
  }
}

export function waveBars(canvas,wave){
  const dpr=window.devicePixelRatio||1;
  canvas.width=canvas.clientWidth*dpr;
  canvas.height=canvas.clientHeight*dpr;
  const total=Math.floor(canvas.clientWidth/3.4);
  return Array.from({length:total},(_,i)=>{
    const start=Math.floor(i*wave.length/total);
    return Math.max(...wave.slice(start,Math.max(start+1,Math.floor((i+1)*wave.length/total))));
  });
}

export function drawWave(c,bars,fraction){
  const ctx=c.getContext('2d'), h=c.height, w=c.width;
  ctx.clearRect(0,0,w,h);
  const step=w/bars.length, position=fraction*w;
  for(let i=0;i<bars.length;i++){
    const height=Math.max(2,Math.pow(bars[i],.8)*h*.91);
    ctx.fillStyle=i*step<position?'#ffd1b8':'#ff794b';
    ctx.fillRect(i*step,(h-height)/2,step*.65,height);
  }
  ctx.fillStyle='#fff3da';
  ctx.fillRect(position,0,1.6*devicePixelRatio,h);
}
