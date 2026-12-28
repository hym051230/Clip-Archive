'use strict';

const test=require('node:test');
const assert=require('node:assert/strict');
const {read,replace,move,moveAt}=require('../web/layers.js');
const {studioDraft,reviewStudio}=require('../web/drafts.js');

const model={
  duration:8,
  keyframes:[{at:0,zoom:1,x:50,y:50},{at:4,zoom:2,x:65,y:40}],
  captions:[{start:1,end:3.5,text:'决胜局\nFinal round',position:'top',style:'boxed'}],
  effects:[{at:.75,sound:'hit',volume:80}]
};

test('camera keys reorder on edit without mutating undo state',()=>{
  const shifted=move(model,'keyframes',0,5);
  assert.equal(shifted.index,1);
  assert.deepEqual(shifted.layers.keyframes.map(r=>r.at),[4,5]);
  assert.equal(model.keyframes[0].at,0);
  const deleted=replace(shifted.layers,'effects',0);
  assert.equal(deleted.index,-1);
  assert.deepEqual(deleted.layers.effects,[]);
  assert.deepEqual(deleted.layers.captions,model.captions);
  assert.notEqual(shifted.layers.captions[0],model.captions[0]);
  assert.equal(model.effects.length,1);
});

test('drag respects the last frame, caption length and 60 Hz clock',()=>{
  assert.equal(moveAt(model,'effects',0,8),479/60);
  assert.equal(moveAt(model,'keyframes',1,9),8);
  assert.equal(moveAt(model,'effects',0,-1),0);
  assert.equal(moveAt(model,'keyframes',1,.232),14/60);
  const pos=moveAt(model,'captions',0,7);
  assert.equal(pos,5.5);
  assert.deepEqual(move(model,'captions',0,pos).layers.captions,[{...model.captions[0],start:5.5,end:8}]);
});

const project={
  fields:{mixAspect:'4:3',mixQuality:'720',mixFit:'contain',mixMusicStart:0,mixMusicAt:0,
    mixTransition:'cut',mixTransitionMs:350,mixIntro:'',mixWatermark:'',mixGameVolume:80,mixMusicVolume:60},
  head:.5,secondsLimit:30,overlays:[],
  parts:[{id:'a'.repeat(24),start:0,end:8,volume:100,speed:1,transition:'cut'}]
};

test('legacy timelines open with empty FX lanes and no shared arrays',()=>{
  assert.deepEqual(read(reviewStudio(studioDraft(project)).body),read());
  assert.notEqual(read().effects,read().effects);
});

test('recovery retains multiline captions, skips runtime handles and rejects malformed rows',()=>{
  const dirty=read(model);
  for(const row of Object.values(dirty)) Object.assign(row[0],{token:'private',path:'private'});
  const draft=studioDraft({...project,...dirty});
  assert.deepEqual(read(reviewStudio(draft).body),read(model));
  assert.doesNotMatch(JSON.stringify(draft),/private/);
  assert.equal(studioDraft({...project,effects:Array(49).fill(model.effects[0])}),null);
  assert.equal(studioDraft({...project,keyframes:[{...model.keyframes[0],at:Infinity}]}),null);
});
