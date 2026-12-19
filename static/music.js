export const presets = {
  'E Standard':[40,45,50,55,59,64], 'E♭ Standard':[39,44,49,54,58,63],
  'Drop D':[38,45,50,55,59,64], 'Drop C':[36,43,48,53,57,62],
  'Hot Mulligan':[37,44,47,54,59,63], 'FACGCE':[41,45,48,55,60,64],
  'DAEAC♯E':[38,45,52,57,61,64], 'Custom':null
};
export const pitchName = p=>['C','C#','D','Eb','E','F','F#','G','G#','A','Bb','B'][p%12];
export const octaveName = p=>pitchName(p)+(Math.floor(p/12)-1);
export const keyName=id=>pitchName(id)+(id<12?' major':' minor');

export function inScale(pitch,id){
  if(id===null)return true;
  return (id<12?[0,2,4,5,7,9,11]:[0,2,3,5,7,8,10]).includes((pitch-id+24)%12);
}
