'use strict';
// Simulate editor lifetimes without accessing a library or starting FFmpeg.
const test=require('node:test');
const assert=require('node:assert/strict');
const vm=require('node:vm');
const fs=require('node:fs');
const code=fs.readFileSync(require.resolve('../web/playback.js'),'utf8');

function fixture() {
  const nodes={}, requests=[], responses=[], timers=new Map();
  class Node {
    children=[];
    events={};
    classes=new Set();
    classList={add:key=>this.classes.add(key),remove:key=>this.classes.delete(key)};
    constructor(tag,id) {this.tag=tag;if(id)this.id=id;}
    set id(id) {nodes[id]=this;}
    set innerHTML(markup) {
      for (const [,tag,id] of markup.matchAll(/<(\w+)[^>]*? id="(\w+)"/g)) new Node(tag,id);
    }
    addEventListener(name,handler){this.events[name]=handler;}
    setAttribute(name,value){this[name]=value;}
    removeAttribute(key){delete this[key];}
    querySelector(selector){return selector==='.still'?this.still:new Node(selector);}
    querySelectorAll(tag){return this.children.flatMap(n=>n.tag===tag?[n]:n.querySelectorAll(tag));}
    closest(){return this;}
    matches(){return true;}
    append(...nodes){this.children.push(...nodes);}
    replaceChildren(){this.children=[];}
    remove(){this.removed=true;}
    after(){}
    before(){}
    pause(){this.paused=true;}
    async play(){this.paused=false;}
    load(){}
  }
  const player=new Node('video','player'), document=new Node('document'), window=new Node('window');
  const clip={id:'demo',duration:10}, status={automation:{gamePaused:false}};
  const card=new Node('button');
  Object.assign(card,{isConnected:true,still:new Node('span'),dataset:{play:clip.id}});
  document.createElement=tag=>new Node(tag);
  document.querySelector=()=>null;
  window.matchMedia=()=>({matches:false});
  for(const key of ['audio','trackInfo','normalizeOption','videoError']) new Node('node',key);
  nodes.audio.value='0';
  vm.runInNewContext(code,{window,document,player,clips:[clip],lastStatus:status,
    t:(x,y)=>y||x,$:key=>nodes[key],
    setTimeout(fn,ms){timers.set(fn,ms);return fn;},
    clearTimeout(fn){timers.delete(fn);},
    async api(name,body) {requests.push([name,body.id]);return responses.shift();}
  });
  function runNext() {
    const fn=timers.keys().next().value;
    assert.ok(fn);
    timers.delete(fn);
    return fn();
  }
  return {player,clip,card,nodes,status,document,requests,responses,runNext,timers,ui:window.clipPlayback};
}

const tick=()=>new Promise(resolve=>setImmediate(resolve));
const tracks=[{index:0,label:'Mic'},{index:1,label:'Game'}];

test('mix starts with the selected track only, follows the draft and resets on close',()=>{
  const {ui,clip,nodes}=fixture();
  ui.open(clip,false);
  nodes.audio.value='1';
  ui.tracks(tracks);
  assert.equal(nodes.mixToggle.hidden,false);
  assert.equal(ui.options().mix,null);
  nodes.exportMix.checked=true;
  nodes.exportMix.events.change();
  assert.deepEqual([...ui.options().mix],[0,100]);
  assert.equal(nodes.audio.disabled,true);
  ui.restore({mix:[30,85],sourceFps:true});
  assert.deepEqual([...ui.options().mix],[30,85]);
  assert.equal(ui.options().sourceFps,true);
  ui.close();
  assert.equal(nodes.audio.disabled,false);
  assert.equal(ui.options().mix,null);
  assert.equal(ui.options().sourceFps,false);
  ui.open(clip,false);
  ui.restore({mix:[10,150],sourceFps:true});
  ui.tracks(tracks);
  assert.deepEqual([...ui.options().mix],[10,150]);
  ui.restore({mix:[100,-1]});
  assert.equal(ui.options().mix,null);
  nodes.audio.value='-1';
  ui.tracks(tracks);
  assert.equal(nodes.mixToggle.hidden,true);
});

test('no conversion on a normal open, single request on decode failure, late result ignored',async()=>{
  const {ui,clip,player,requests,responses,runNext}=fixture();
  ui.open(clip,true);
  assert.equal(requests.length,0);
  responses.push({state:'running',progress:.2},{state:'ready'});
  player.currentTime=3.25;
  assert.equal(ui.fallback(),true);
  ui.fallback();
  assert.equal(requests.length,1);
  await tick();
  await runNext();
  assert.equal(player.src,'/compatible/demo');
  assert.equal(player.currentTime,3.25);
  assert.equal(player.paused,false);
  assert.equal(ui.fallback(),false);
  assert.equal(requests.length,2);
  ui.close();
  responses.push({state:'ready'});
  player.src='/video/second';
  ui.open({id:'second'},false);
  ui.fallback();
  ui.close();
  await tick();
  assert.equal(player.src,'/video/second');
});

test('silent card hover is delayed, releases the decoder and never requests conversion',()=>{
  const {document,card,timers,runNext,requests,status}=fixture();
  const enter=()=>document.events.pointerover({target:card,pointerType:'mouse'});
  enter();
  assert.equal(card.still.children.length,0);
  document.events.scroll();
  assert.equal(timers.size,0);
  enter();
  runNext();
  const video=card.still.children[0];
  assert.equal(video.muted,true);
  video.videoWidth=0;
  video.onplaying();
  assert.equal(video.removed,true);
  assert.match(card.still.children[1].src,/^\/frame\/demo\?t=/);
  document.events.visibilitychange();
  assert.equal(timers.size,0);
  assert.equal(requests.length,0);
  status.automation.gamePaused=true;
  enter();
  assert.equal(timers.size,0);
});
