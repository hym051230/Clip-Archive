'use strict';
const test=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');
const {camera,crop,plan,scene,sourceTime,gameGain}=require('../web/live');

const first={id:'a',start:3,end:5,offset:2,frames:120,speed:1,overlap:0,volume:80};
const next={id:'b',start:5,end:6,offset:3.5,frames:120,speed:.5,overlap:30};
const pip={id:'a',at:2.5,frames:60,start:3,end:4,corner:'tr',width:30};
const model=plan({parts:[first,next],overlays:[pip],transition:'crossfade',intro:'Title',duration:60});

test('camera interpolates zoom and center while holding both ends',()=>{
  const keys=[{at:3,zoom:3,x:100,y:25},{at:1,zoom:1,x:40,y:75}];
  assert.deepEqual(camera([],2),{zoom:1,x:50,y:50});
  assert.deepEqual(camera(keys,0),{zoom:1,x:40,y:75});
  assert.deepEqual(camera(keys,2),{zoom:2,x:70,y:50});
  assert.deepEqual(camera(keys,5),{zoom:3,x:100,y:25});
  assert.deepEqual(camera([{at:.2,zoom:2.5}],0),{zoom:2.5,x:50,y:50});
});
test('crop never reveals black edges for off-center camera targets',()=>{
  for(const [w,h] of [[960,540],[720,540],[540,960]]) {
    assert.deepEqual(crop({zoom:1,x:0,y:100},w,h),{x:0,y:0,zoom:1});
    assert.deepEqual(crop({zoom:2,x:50,y:50},w,h),{x:w/2,y:h/2,zoom:2});
    assert.deepEqual(crop({zoom:3,x:100,y:0},w,h),{x:w*2,y:0,zoom:3});
  }
});
test('uses planned frame counts and exclusive stops, including the intro and last frame',()=>{
  assert.equal(model.duration,5.5);
  assert.equal(scene(model,1.999).intro,true);
  assert.equal(scene(model,2).intro,false);
  assert.equal(sourceTime(model.parts[0],1),3);
  assert.equal(scene(model,5.5).layers[0].p.id,'b');
  assert.equal(scene(model,5.5).at,329/60);
  assert.equal(scene(model,2.49).pip,undefined);
  assert.equal(scene(model,2.5).pip.id,'a');
  assert.equal(sourceTime(scene(model,3.25).pip,3.25),3.75);
  assert.equal(scene(model,3.5).pip,undefined);
});
test('overlaps play both sources at their own rates with a shared transition clock',()=>{
  for(const style of ['crossfade','wipeleft','slideright','circleopen','fadeblack','fadewhite']) {
    const reel=plan({parts:[first,{...next,transition:style}]});
    const mid=scene(reel,3.75);
    assert.equal(mid.style,style);
    assert.equal(mid.u,.5);
    assert.deepEqual(mid.layers.map(({p})=>sourceTime(p,mid.at)),[4.75,5.125]);
    assert.equal(scene(reel,4).layers.length,1);
    assert.equal(sourceTime(reel.parts[1],4.5),5.5);
  }
});
test('fade through black does not shorten the reel or fade its outer ends',()=>{
  const reel=plan({parts:[first,{...next,offset:4,overlap:0,transition:'fade'}],transitionMs:500});
  assert.equal(reel.duration,6);
  assert.equal(scene(reel,2).layers[0].opacity,1);
  assert.equal(scene(reel,3.75).layers[0].opacity,.5);
  assert.equal(scene(reel,4).layers[0].opacity,0);
  assert.equal(scene(reel,4.25).layers[0].opacity,.5);
  assert.equal(scene(reel,5.9).layers[0].opacity,1);
});
test('never substitutes the default audio stream for a mute, inaccessible track or custom mix',()=>{
  const prefs=(audio,mix=null,n=2)=>({tracks:Array(n),selection:{audio,mix}});
  assert.equal(gameGain({},prefs(-1)),0);
  assert.equal(gameGain({},prefs(0,null,1)),1);
  assert.equal(gameGain({},prefs(0)),null);
  assert.equal(gameGain({},prefs(1)),null);
  assert.equal(gameGain({},prefs(0,[0,0])),0);
  assert.equal(gameGain({},prefs(0,[40,70])),null);
  const video={audioTracks:[{enabled:true},{enabled:false}]};
  assert.equal(gameGain(video,prefs(1,[0,70])),.7);
  assert.deepEqual(video.audioTracks.map(a=>a.enabled),[false,true]);
});

test('a stalled decoder freezes the playhead; scrubbing reuses it and close releases it',()=>{
  const media=[],events={},warnings=[];
  const context=new Proxy({},{get:()=>()=>{}});
  const canvas={getContext:()=>context};
  const document={
    createElement(tag) {
      if(tag==='canvas') return {...canvas};
      const node={
        paused:true,readyState:0,currentTime:0,duration:10,videoWidth:640,videoHeight:360,
        play(){this.paused=false;return Promise.resolve();},
        pause(){this.paused=true;},
        removeAttribute(key){delete this[key];},load(){}
      };
      media.push(node);
      return node;
    },
    addEventListener(key,fn){events[key]=fn;},
    removeEventListener(key){delete events[key];}
  };
  let pending;
  const window={};
  vm.runInNewContext(fs.readFileSync(require.resolve('../web/live'),'utf8'),{
    window,document,AbortController,
    requestAnimationFrame(fn){pending=fn;return 1;},
    cancelAnimationFrame(){pending=null;}
  });
  const live=window.StudioLive.create({canvas,onError:m=>warnings.push(m)});
  live.load({parts:[{...first,offset:0,start:0,end:2}],gameVolume:0});
  live.play();
  pending(10);
  pending(1100);
  assert.equal(live.state,'buffering');
  assert.equal(live.time,0);
  media[0].readyState=4;
  pending(1200);
  pending(1300);
  assert.equal(live.state,'playing');
  assert.equal(live.time,.1);
  live.pause();
  live.seek(1);
  pending(1450);
  pending(1500);
  assert.equal(live.time,1);
  assert.equal(media[0].currentTime,1);
  assert.equal(media.length,1);
  assert.equal(media[0].paused,true);
  live.play();
  pending(1600);
  document.hidden=true;
  events.visibilitychange();
  assert.equal(live.playing,false);
  live.close();
  live.close();
  assert.equal(media[0].src,undefined);
  assert.equal(events.visibilitychange,undefined);
  assert.equal(pending,null);
  assert.deepEqual(warnings,[]);
});
