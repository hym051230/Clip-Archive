'use strict';

const test=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');
const drafts=require('../web/drafts.js');

const source={id:'a'.repeat(24),mtime:100,size:5678};
const clip={...source,duration:60,title:'Game'};
function project(id='1'){
  return {name:'Automatic',id:id.repeat(32),revision:3,sources:[source],edit:{
    head:1,music:null,body:{
      parts:[{id:clip.id,start:12,end:20,speed:1,volume:85}],overlays:[],
      transition:'cut',transitionMs:350,aspect:'16:9',fit:'blur',quality:'1080',
      duration:60,intro:'',watermark:'Highlights',gameVolume:73,musicVolume:27
    }
  }};
}

// Exercise the actual dialog handlers without a WebView or source files.
function setup(){
  const elements=new Map(),calls=[],writes=[],shared=[];
  function node(){
    return {value:'',checked:false,style:{},dataset:{},children:[],options:[],classList:{toggle(){}},
      append(...children){this.children.push(...children);},before(bar){this.bar=bar;},
      addEventListener(k,fn){this['on_'+k]=fn;},setAttribute(){},removeAttribute(){},
      replaceChildren(){},remove(){},querySelector(){return {};},pause(){},load(){},focus(){},
      showModal(){this.open=true;},close(){this.open=false;this.onclose?.();},
      getContext(){return {clearRect(){}};}};
  }
  const $=id=>{
    if(!elements.has(id))elements.set(id,node());
    return elements.get(id);
  };
  $('mixPreset').value='week';$('mixGame').value='all';$('mixWatermark').value='Ordinary';
  const tabs=['mixSound','mixSources','mixInspector'].map(pane=>({...node(),dataset:{pane}}));
  const studio={open(){shared.push('open');},close(){shared.push('close');},save(){shared.push('save');}};
  const ctx={document:{createElement:node},$,clips:[clip],filteredClips:[clip],clipDrafts:{...drafts,studio},
    all:selector=>selector.includes('data-pane')?tabs:[],StudioTracks:{mount:()=>({seek(){},clear(){},render(){}})},
    Option:class {},ResizeObserver:class {observe(){}},CustomEvent:class {},dispatchEvent(){},
    icon:()=>'',imageUrl:()=>'',showJob(){},schedule(){},two:String,t:(zh,en)=>en??zh,
    num:String,segmentLabel:String,esc:String,currentJob:{},toast:text=>{ctx.message=text;},
    setTimeout,clearTimeout,
    autoEditSave:async(p,edit,sources)=>{writes.push({p,edit,sources});p.revision++;return p;},
    api:async(route,body)=>{
      calls.push({route,body});
      if(route==='montage-plan')return {matched:1,duration:8,overlays:[],
        parts:[{...body.parts[0],frames:480,offset:0,title:'Game'}]};
      return {id:'render'};
    }};
  ctx.window=ctx;
  vm.runInNewContext(fs.readFileSync(require.resolve('../web/montage.js'),'utf8'),ctx);
  return {ctx,$,calls,writes,shared};
}

test('projects restore exact cuts in edit or audio without saving or touching the normal slot',async()=>{
  const {ctx,$,calls,writes,shared}=setup();
  assert.equal(await ctx.mixAutoProject(project(),'audio'),true);
  assert.equal($('mixSound').hidden,false);
  assert.equal(calls.length,1);
  assert.equal(calls[0].route,'montage-plan');
  assert.equal(calls[0].body.parts[0].start,12);
  assert.equal($('mixGameValue').textContent,'73%');
  assert.equal($('mixWatermark').value,'Highlights');
  $('montage').close();
  assert.equal($('mixWatermark').value,'Ordinary');
  assert.equal($('mixPreset').value,'week');
  assert.equal(await ctx.mixAutoProject(project('2')),true);
  assert.equal($('mixInspector').hidden,false);
  $('montage').close();
  assert.deepEqual(writes,[]);
  assert.deepEqual(shared,[]);
  $('montageOpen').onclick();
  $('montage').close();
  assert.deepEqual(shared,['open','close']);
});

test('stale source stamps reject before opening or saving',async()=>{
  const {ctx,$,calls,writes}=setup();
  const p=project();
  p.sources=[{...source,mtime:900}];
  await assert.rejects(ctx.mixAutoProject(p),/Source missing/);
  assert.ok(!$('montage').open);
  assert.deepEqual(calls,[]);
  assert.deepEqual(writes,[]);
});

test('audio changes save the right project and only final exports attach its latest revision',async()=>{
  const {ctx,$,writes,calls}=setup();
  const p=project();
  await ctx.mixAutoProject(p,'audio');
  $('mixGameVolume').value='32';
  $('mixGameVolume').on_input();
  await $('mixRender').onclick();
  await $('mixExport').onclick();
  assert.equal(writes.length,1);
  assert.equal(writes[0].p,p);
  assert.equal(writes[0].edit.body.gameVolume,32);
  assert.deepEqual({...writes[0].sources[0]},source);
  assert.equal(calls[1].route,'montage-preview');
  assert.equal(calls[1].body.autoProject,undefined);
  assert.equal(calls[2].route,'montage');
  assert.equal(calls[2].body.autoProject,p.id);
  assert.equal(calls[2].body.autoRevision,4);
  $('montage').close();
  assert.equal(writes.length,1);
});

test('relinked music keeps timing while avoiding silent loss and leaked tokens',async()=>{
  const {ctx,$,calls,writes}=setup();
  const p=project();
  p.edit.music={start:8,at:1,sync:true};
  await ctx.mixAutoProject(p,'audio');
  $('mixGameVolume').value='52';
  $('mixGameVolume').on_input();
  await $('mixExport').onclick();
  assert.equal(calls.length,1);
  assert.equal(writes[0].edit.music.start,8);
  assert.equal(writes[0].edit.music.at,1);
  assert.equal(writes[0].edit.body.music,undefined);
  assert.match($('mixNotice').textContent,/Reconnect/);
});

test('a failed save blocks linked export and remains visible for retry',async()=>{
  const {ctx,$,calls}=setup();
  ctx.autoEditSave=async()=>{throw Error('revision conflict');};
  await ctx.mixAutoProject(project());
  $('mixWatermark').value='Modified';
  $('mixWatermark').on_input();
  await $('mixExport').onclick();
  assert.equal(calls.length,1);
  const [message,retry]=$('mixInspector').bar.children;
  assert.match(message.textContent,/revision conflict/);
  assert.equal(retry.hidden,false);
});

test('an earlier project cannot finish loading into a newer session',async()=>{
  const {ctx,$,writes}=setup();
  const api=ctx.api;
  let resolve;
  ctx.api=(...args)=>new Promise(done=>{resolve=()=>done(api(...args));});
  const first=ctx.mixAutoProject(project());
  $('montage').close();
  ctx.api=api;
  const next=project('b');
  next.edit.body.watermark='New project';
  await ctx.mixAutoProject(next);
  resolve();
  assert.equal(await first,false);
  assert.equal($('mixWatermark').value,'New project');
  assert.equal(writes.length,0);
});

test('closing during a trim waits for both server validation and the final save',async()=>{
  const {ctx,$}=setup();
  const p=project();
  await ctx.mixAutoProject(p);
  let release;
  const started=new Promise(notify=>{
    ctx.autoEditSave=(project,edit)=>new Promise(done=>{
      release=()=>done(project);
      notify(edit.body.parts[0].volume);
    });
  });
  $('mixInspector').onchange({target:{dataset:{field:'volume'},value:'48'}});
  let prevented=false;
  $('montage').on_cancel({preventDefault(){prevented=true;},stopPropagation(){}});
  assert.equal(prevented,true);
  assert.equal(await started,48);
  assert.equal($('montage').open,true);
  release();
  await new Promise(resolve=>setImmediate(resolve));
  assert.equal($('montage').open,false);
});

test('dragging a volume slider commits one final revision',async()=>{
  const {ctx,$,writes}=setup();
  await ctx.mixAutoProject(project());
  for(const n of [30,45,55]){
    $('mixGameVolume').value=String(n);
    $('mixGameVolume').on_input();
  }
  assert.equal(writes.length,0);
  $('mixGameVolume').on_change();
  await new Promise(resolve=>setImmediate(resolve));
  assert.equal(writes.length,1);
});

test('a late failed write cannot replace the status for a newer revision',async()=>{
  const {ctx,$}=setup();
  await ctx.mixAutoProject(project());
  const normal=ctx.autoEditSave;
  let reject;
  ctx.autoEditSave=()=>new Promise((_,fail)=>{reject=fail;});
  $('mixGameVolume').value='30';
  $('mixGameVolume').on_input();
  $('mixGameVolume').on_change();
  ctx.autoEditSave=normal;
  $('mixGameVolume').value='50';
  $('mixGameVolume').on_input();
  $('mixGameVolume').on_change();
  reject(Error('earlier'));
  await new Promise(resolve=>setImmediate(resolve));
  const [message,retry]=$('mixInspector').bar.children;
  assert.equal(retry.hidden,true);
  assert.match(message.textContent,/Saved to Auto Edit/);
});
