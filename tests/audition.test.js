'use strict';
const test=require('node:test');
const assert=require('node:assert/strict');
const {profile,decode,peak}=require('../web/audition');

const context={
  createBuffer(channels,length,sampleRate) {
    const dst=Array.from({length:channels},()=>new Float32Array(length));
    return {length,sampleRate,getChannelData:i=>dst[i]};
  }
};
function excerpt() {
  const raw=Buffer.alloc(4*3);
  [-32768,32767,0,-16384,8192,0].forEach((sample,i)=>raw.writeInt16LE(sample,i*2));
  return {track:1,rate:24000,frames:3,pcm:raw.toString('base64')};
}

test('single-track defaults retain explicit ordinals, never unmute other tracks',()=>{
  const saved={mode:'custom',levels:[0,33,80]};
  assert.deepEqual(profile(-1,null,saved),{mode:'mute',levels:saved.levels});
  assert.deepEqual(profile(0,null,saved),{mode:'first',levels:saved.levels});
  assert.deepEqual(profile(1,null,saved),{mode:'custom',levels:[0,100]});
  assert.deepEqual(profile(11,null,saved),{mode:'custom',levels:Array(11).fill(0).concat(100)});
});
test('custom source mix snapshot is independent and pads a lone channel with silence',()=>{
  assert.deepEqual(profile(0,[55]),{mode:'custom',levels:[55,0]});
  const levels=[0,150,23];
  const saved=profile(2,levels);
  levels[0]=100;
  assert.deepEqual(saved,{mode:'custom',levels:[0,150,23]});
});
test('PCM decoding preserves stereo, signed extremes, and meter timing',()=>{
  const buffer=decode(context,excerpt(),1);
  assert.deepEqual([...buffer.getChannelData(0)],[-1,0,.25]);
  assert.deepEqual([...buffer.getChannelData(1)],[32767/32768,-.5,0]);
  assert.equal(peak(buffer,0),0);
  assert.equal(peak(buffer,.001),1);
  const long=context.createBuffer(2,24000,24000);
  long.getChannelData(1)[12000]=.25;
  assert.equal(peak(long,.49),0);
  assert.equal(peak(long,.51),.25);
  assert.equal(peak(long,.57),0);
});
test('unattributed, wrong-rate, oversized or truncated stems fail before playback',()=>{
  for (const bad of [{track:0},{frames:0},{frames:192001},{rate:48000},{pcm:'AA=='}]) {
    assert.throws(()=>decode(context,{...excerpt(),...bad},1));
  }
});
