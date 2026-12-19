// The song clock owns the beat position. Web Audio times each short click so
// rendering the tab or a delayed animation frame doesn't move the pulse.
export function createMetronome(audio){
  let context, output, timer, enabled=false, playing=false;
  let beats=[], meter, downbeat, next=0, level=1;
  const pending=new Map();

  function volume(){
    // Keep the original click level at 100% regardless of the track fader.
    if(output)output.gain.value=audio.muted?0:.8*level;
  }
  function click(index, time){
    const accent=meter && (index-downbeat)%meter===0;
    const tone=context.createOscillator();
    const envelope=context.createGain();
    tone.frequency.value=accent?1500:1000;
    envelope.gain.setValueAtTime(0,time);
    envelope.gain.linearRampToValueAtTime(accent ? .34 : .25,time+.001);
    envelope.gain.exponentialRampToValueAtTime(.0001,time+.045);
    tone.connect(envelope).connect(output);
    pending.set(tone,{index,time});
    tone.onended=()=>pending.delete(tone);
    tone.start(time);
    tone.stop(time+.045);
  }
  function schedule(initial=false){
    if(audio.paused || audio.seeking || audio.ended)return;
    const position=audio.currentTime, now=context.currentTime, rate=audio.playbackRate;
    // In Chrome the pitch-preserving stretcher reads about 25 ms of song
    // ahead of the media clock at slow speeds, once playback has started.
    const lead=rate<1 && audio.preservesPitch && !initial ? .025 : 0;
    // Queue beyond a busy UI frame, but sample the clock again just after
    // play/seek so we don't project the startup position over the next bar.
    const horizon=initial ? .1 : 1.2;
    while(next<beats.length){
      const delay=(beats[next]-position-lead)/rate;
      if(delay>horizon)break;
      // Allow the beat at a play or seek boundary, but never replay a backlog.
      if(delay>=-.04)click(next,now+Math.max(0,delay));
      next++;
    }
  }
  function stop(){
    clearInterval(timer);
    timer=null;
    for(const [tone,{index,time}] of pending){
      // Reschedule only unheard beats after a pause or speed change.
      if(time>context.currentTime)next=Math.min(next,index);
      tone.stop();
    }
    pending.clear();
  }
  function start(){
    if(!context || !enabled || !playing || !beats.length || timer)return;
    schedule(true);
    timer=setInterval(schedule,40);
  }
  audio.addEventListener('volumechange',volume);
  audio.addEventListener('ratechange',()=>{stop();start()});
  for(const event of ['pause','waiting','ended','seeking','emptied']){
    audio.addEventListener(event,()=>{
      playing=false;
      stop();
      if(event==='seeking' || event==='emptied')next=0;
    });
  }
  audio.addEventListener('playing',()=>{playing=true;start()});
  audio.addEventListener('seeked',()=>{
    // A seek within buffered audio need not trigger another playing event.
    if(!audio.paused && audio.readyState>=audio.HAVE_FUTURE_DATA){
      playing=true;
      start();
    }
  });

  return {
    connect(ctx){
      context=ctx;
      output=context.createGain();
      output.connect(context.destination);
      volume();
      start();
    },
    setVolume(value){
      level=value;
      volume();
    },
    setGrid(times, pulses, first=0){
      stop();
      beats=times;
      meter=pulses;
      downbeat=first;
      next=0;
      start();
    },
    setEnabled(on){
      enabled=on;
      if(on)start();
      else stop();
    }
  };
}
