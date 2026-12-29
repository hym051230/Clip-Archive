'use strict';
const {gameGain}=require('../web/live');
const test=require('node:test');
const assert=require('node:assert/strict');
const {seed,preset,peakBins}=require('../web/workbench.js');
const {studioDraft,reviewStudio}=require('../web/drafts.js');

test('live playback follows workbench mutes and never substitutes a different track',()=>{
  const video={audioTracks:[{enabled:true},{enabled:false}]};
  const source={tracks:[{},{}],selection:{audio:0}};
  assert.equal(gameGain(video,source,{levels:[0,0]}),0);
  assert.equal(gameGain(video,source,{levels:[0,60]}),.6);
  assert.deepEqual(video.audioTracks.map(t=>t.enabled),[false,true]);
  assert.equal(gameGain(video,source,{levels:[75,50]}),null);
  assert.equal(gameGain(video,source,{levels:[95]}),null);
  assert.equal(gameGain(video,source),1);
  assert.deepEqual(video.audioTracks.map(t=>t.enabled),[true,false]);
});

test('the workbench respects mute, first-track and explicit recorder mixes',()=>{
  const tracks=[{index:0},{index:1,role:'麦克风 / 语音'}];
  assert.deepEqual(seed(tracks,{audio:-1}),{levels:[0,0],mic:1,denoise:false});
  assert.deepEqual(seed(tracks,{audio:0}),{levels:[100,0],mic:1,denoise:false});
  assert.deepEqual(seed(tracks,{audio:1,mix:[0,135]}),{levels:[0,135],mic:1,denoise:false});
  assert.equal(seed([{index:0,role:'疑似语音'}],{audio:0}).mic,-1);
});

test('applying a preset rejects incompatible channels and never restores a name or token',()=>{
  const mix={levels:[61,115],mic:1,denoise:true};
  assert.deepEqual(preset({...mix,token:'x',file:'secret'},2),mix);
  assert.equal(preset(mix,1),null);
  for(const data of [null,{}, {levels:[55]}, {...mix,levels:[60,-1]}, {...mix,mic:2},
                    {...mix,mic:-1}, {...mix,denoise:1}])assert.equal(preset(data,2),null);
  const applied=preset(mix,2);
  applied.levels[1]=0;
  assert.equal(mix.levels[1],115);
});

test('waveforms retain peaks from both channels without averaging out opposite phases',()=>{
  const buffer={numberOfChannels:2,getChannelData:c=>c?[0,-.5,0,.75]:[0,.5,-1,0]};
  assert.deepEqual([...peakBins(buffer,2)],[.5,1]);
});

test('draft recovery keeps numeric processing settings only for selected recordings',()=>{
  const id='a'.repeat(24),other='b'.repeat(24);
  const row={levels:[100,65],mic:1,denoise:true};
  const audioDesk={clips:{[id]:row},duck:true,limit:true,level:false};
  const s={fields:{mixIntro:'',mixWatermark:'',mixTransition:'cut',mixTransitionMs:'350',mixAspect:'4:3',
      mixFit:'contain',mixQuality:'720',mixGameVolume:'75',mixMusicVolume:'45'},
    parts:[{id,start:0,end:4,speed:1,volume:100}],overlays:[],head:0,secondsLimit:60,
    audioDesk:{...audioDesk,path:'Private',clips:{[id]:{...row,path:'Private'},[other]:row}}};
  const draft=studioDraft(s);
  assert.deepEqual(draft.body.audioDesk,audioDesk);
  assert.deepEqual(reviewStudio(draft),draft);
  assert.equal(studioDraft({...s,audioDesk:{...audioDesk,duck:1}}),null);
  assert.equal(studioDraft({...s,audioDesk:{...audioDesk,clips:{[id]:{...row,levels:[0,175]}}}}),null);
});
