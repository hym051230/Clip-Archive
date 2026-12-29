'use strict';

const test=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');
const {clipDraft,studioDraft,reviewStudio,pack,available,store,namespace,limit}=require('../web/drafts.js');
const id='a'.repeat(24), pip='b'.repeat(24);
const clip={id,size:7000,mtime:500.25,duration:42,title:'Private filename',path:'Private source'};
const clips=[clip,{...clip,id:pip,mtime:42}];
const lookup=key=>clips.find(c=>c.id===key);
const edit={ranges:[{start:1,end:3},{start:7,end:10}],aspect:'4:3',fit:'contain',limit:25,audio:1,
  mix:[100,0],normalize:true,sourceFps:true};
const montage={
  fields:{mixIntro:'Week 1',mixWatermark:'Highlights',mixTransition:'cut',mixTransitionMs:'350',
    mixAspect:'16:9',mixFit:'blur',mixQuality:'1080',mixMusicStart:'7',mixMusicAt:'2',
    mixGameVolume:'43',mixMusicVolume:'60'},
  head:1.4,secondsLimit:30,sync:true,music:{name:'Private song',token:'Private token',beats:[0,1,2]},
  parts:[{...clip,start:1,end:5,volume:56,speed:.5,transition:'fade'}],
  overlays:[{...clip,id:pip,start:0,end:2,at:3,corner:'tl',width:31}]
};
class Storage {
  setItem(k,v){this[k]=String(v);}
  getItem(k){return this[k]??null;}
  removeItem(k){delete this[k];}
}

test('only selected ranges and validated export controls survive clip recovery',()=>{
  const clean=clipDraft({...edit,path:'Private',ranges:edit.ranges.map(p=>({...p,path:'Private'}))},clip);
  assert.deepEqual(clean,edit);
  for(const bad of [
    {ranges:[]},{ranges:[{start:0,end:43}]},{ranges:[{start:2,end:7},{start:6,end:10}]},
    {ranges:Array(17).fill({start:0,end:1})},{mix:[100,151]},{audio:'1'},{limit:99},{normalize:1},
    {fit:'other'},{sourceFps:'on'}
  ]) assert.equal(clipDraft({...edit,...bad},clip),null);
});

test('studio excludes filenames, paths and tokens and rebuilds manual selection',()=>{
  const draft=studioDraft(montage);
  assert.doesNotMatch(JSON.stringify(draft),/Private/);
  assert.deepEqual(draft.music,{start:7,at:2,sync:true});
  assert.equal(draft.body.parts[0].speed,.5);
  assert.equal(draft.body.overlays[0].corner,'tl');
  assert.equal(draft.body.preset,'selection');
  const raw=JSON.parse(JSON.stringify(draft));
  Object.assign(raw.body,{music:'Private token',ids:[pip],preset:'today',path:'Private'});
  raw.body.parts[0].title='Private';
  assert.deepEqual(reviewStudio(raw),draft);
  const blocked=studioDraft({...montage,fields:{...montage.fields,mixIntro:'D:\\Private\\test.mp4'}});
  assert.equal(blocked.body.intro,'');
});

test('custom minutes and long Studio drafts survive reopening beyond three minutes',()=>{
  const {studioLimits}=require('../web/drafts.js');
  assert.equal(studioLimits.customSeconds('8'),480);
  assert.ok(studioLimits.validSeconds(30));
  for(let n=1;n<=15;n++) assert.ok(studioLimits.validSeconds(studioLimits.customSeconds(String(n))));
  for(const value of ['','0','16','8.5','1e1','-1','8min']) assert.equal(studioLimits.customSeconds(value),null);
  const parts=Array.from({length:180},(_,i)=>({...montage.parts[0],id:i.toString(16).padStart(24,'0')}));
  const state={...montage,fields:{...montage.fields,mixMusicAt:'245'},parts,head:460,secondsLimit:480};
  const edit=studioDraft(state);
  assert.equal(edit.music.at,245);
  assert.equal(edit.body.duration,480);
  assert.equal(edit.body.parts.length,180);
  assert.deepEqual(reviewStudio(edit),edit);
  assert.equal(studioDraft({...state,parts:[...parts,parts[0]]}),null);
  assert.equal(studioDraft({...state,secondsLimit:960}),null);
  assert.equal(studioDraft({...state,head:901}),null);
});

test('missing or replaced originals and overlays cannot be resumed',()=>{
  const record=pack('studio',studioDraft(montage),lookup);
  assert.equal(available(record,'studio',lookup),true);
  assert.equal(available(record,'studio',key=>key===id?clip:null),false);
  assert.equal(available(record,'studio',key=>({...lookup(key),size:4})),false);
  assert.equal(available(record,'studio',key=>({...lookup(key),mtime:42})),false);
  assert.equal(available({...record,sources:[record.sources[0]]},'studio',lookup),false);
  assert.equal(available({},id,lookup),false);
});

test('bounded storage evicts oldest clip only and preserves unrelated preferences and studio',()=>{
  const storage=new Storage();
  storage.setItem('language','en');
  store(storage,'studio',pack('studio',studioDraft(montage),lookup));
  for(let i=0;i<=limit;i++) store(storage,i.toString(16).padStart(24,'0'),{at:i});
  assert.equal(Object.keys(storage).length,limit+2);
  assert.equal(storage.getItem(namespace+'0'.repeat(24)),null);
  assert.ok(storage.getItem(namespace+'studio'));
  assert.equal(storage.getItem('language'),'en');
});

// Use the actual browser handlers in a fresh context for each simulated launch.
function browser(localStorage=new Storage(),library=clips) {
  const elements=new Map();
  const node=()=>({
    value:'',checked:false,style:{},dataset:{},children:[],options:[],classList:{toggle(){}},
    append(...kids){this.children.push(...kids);},before(el){this.bar=el;},after(el){this.next=el;},
    addEventListener(type,fn){this[type]=fn;},
    setAttribute(){},removeAttribute(){},replaceChildren(...nodes){this.children=nodes;},querySelector(){return {};},
    showModal(){this.open=true;},close(){this.open=false;},click(){return this.onclick();},
    pause(){},load(){},getContext(){return {clearRect(){}};}
  });
  const $=key=>{
    if(!elements.has(key)) elements.set(key,node());
    return elements.get(key);
  };
  for(const [key,val] of Object.entries({start:0,end:42,audio:0,limit:10,clipAspect:'source',
    clipFit:'blur',mixPreset:'week',mixGame:'all',...montage.fields})) $(key).value=String(val);
  $('end').max=42;
  $('audio').options=[{value:'0'},{value:'1'}];
  const ctx={document:{createElement:node,documentElement:{lang:'en'},body:node()},localStorage,$,clips:library,
    addEventListener(){},icon:()=>'',esc:String,
    active:library[0],trackTouched:false,trackOptions:[{index:0},{index:1}],toast:text=>{ctx.message=text;},
    selectedCut:null,t:(zh,en)=>en??zh,player:$('player'),queueMicrotask,
    clipPlayback:{options:()=>({mix:ctx.mix??null,sourceFps:true}),restore:opts=>{ctx.media=opts;}},
    clipStyle:{resetSample(){ctx.reset=true;}},renderAudio(){},
    setTime(k,v){$(k).value=v;ctx.clipDrafts.changed();},
    applyCut(cut){ctx.selectedCut=cut;ctx.clipDrafts.changed();}};
  ctx.window=ctx;
  const run=file=>vm.runInNewContext(fs.readFileSync(require.resolve('../web/'+file+'.js'),'utf8'),ctx);
  run('drafts');
  ctx.clipDrafts.open(ctx.active);
  return {ctx,$,run,localStorage,bar:$('fav').bar,api:ctx.clipDrafts};
}

test('clip edits survive close, restore multi-cut audio after delayed track discovery and discard',async()=>{
  const a=browser();
  assert.equal(a.bar.hidden,true);
  a.api.audioReady();
  a.$('audio').value='1';
  a.ctx.mix=[100,0];
  a.ctx.selectedCut=edit;
  a.api.changed();
  a.api.close(); // Synchronous close before the coalesced handle update.
  const key=namespace+id, raw=a.localStorage.getItem(key);
  assert.doesNotMatch(raw,/Private/);
  const b=browser(a.localStorage);
  const [,resume,discard]=b.bar.children;
  assert.equal(resume.hidden,false);
  await resume.onclick();
  assert.equal(b.ctx.selectedCut.kept,5);
  assert.equal(b.ctx.reset,true);
  assert.equal(b.ctx.media,undefined);
  b.api.audioReady();
  assert.equal(b.$('audio').value,'1');
  assert.deepEqual([...b.ctx.media.mix],[100,0]);
  assert.equal(b.ctx.media.sourceFps,true);
  assert.equal(b.localStorage.getItem(key),raw);
  discard.onclick();
  b.api.close();
  assert.equal(a.localStorage.getItem(key),null);
});

test('new edits do not clobber unreviewed work and stale drafts cannot restore',async()=>{
  const a=browser();
  a.$('start').value='4';
  a.api.changed();
  await Promise.resolve();
  const raw=a.localStorage.getItem(namespace+id), b=browser(a.localStorage);
  b.$('start').value='8'; b.api.changed(); await Promise.resolve();
  assert.equal(a.localStorage.getItem(namespace+id),raw);
  assert.equal(b.bar.children[2].textContent,'Replace');
  b.bar.children[2].onclick();
  const c=browser(a.localStorage);
  await c.bar.children[1].onclick();
  assert.equal(c.$('start').value,8);
  const d=browser(a.localStorage,[{...clip,mtime:8000}]);
  assert.equal(d.bar.children[1].hidden,true);
  assert.match(d.bar.children[0].textContent,/changed/);
});

test('cannot silently export the default voice track while recovering audio',async()=>{
  const disk=new Storage();
  store(disk,id,pack(id,edit,lookup));
  const b=browser(disk);
  await b.bar.children[1].onclick();
  let blocked=false;
  b.$('export').click({stopImmediatePropagation(){blocked=true;}});
  assert.equal(blocked,true);
  b.ctx.trackOptions=[{index:0}];
  b.api.audioReady();
  assert.equal(b.$('audio').value,'-1');
  assert.equal(b.ctx.media.mix,null);
  assert.match(b.ctx.message,/mute/);
});

test('quota failures are visible and corrupt drafts are discardable',async()=>{
  const denied=new Storage();
  denied.setItem=()=>{throw Error('full');};
  const a=browser(denied);
  a.api.changed();
  await Promise.resolve();
  assert.match(a.bar.children[0].textContent,/not saved/);
  const broken=new Storage();
  broken.setItem(namespace+id,'{malformed');
  const b=browser(broken);
  assert.equal(b.bar.children[1].hidden,true);
  b.bar.children[2].onclick();
  assert.equal(broken.getItem(namespace+id),null);
});

test('draft list opens the matching clip and drops only the requested draft',async()=>{
  const disk=new Storage();
  const rec=pack(id,edit,lookup);
  store(disk,id,rec);
  store(disk,pip,{...pack(pip,edit,lookup),at:rec.at-60000});
  const {ctx,$,api}=browser(disk,[clip]);
  const button=$('montageOpen').next, list=ctx.document.body.children[0];
  assert.equal(button.hidden,false);
  button.click();
  const [recent,missing]=list.children.slice(2);
  assert.equal(missing.children[0].disabled,true);
  missing.children[1].click();
  assert.equal(disk.getItem(namespace+pip),null);
  assert.ok(disk.getItem(namespace+id));
  ctx.openClip=(key,trim)=>{assert.equal(key,id);assert.equal(trim,true);api.open(clip);};
  await recent.children[0].click();
  assert.equal(ctx.selectedCut.kept,5);
  assert.equal(list.open,false);
});

test('studio recovery revalidates on the backend before editing and leaves music disconnected',async()=>{
  const disk=new Storage();
  store(disk,'studio',pack('studio',studioDraft(montage),lookup));
  const {ctx,run,$}=browser(disk);
  const calls=[];
  Object.assign(ctx,{
    StudioTracks:{mount(){return {seek(){},clear(){},render(){}};}},
    Option:class {},ResizeObserver:class {observe(){}},CustomEvent:class {},dispatchEvent(){},
    setTimeout,clearTimeout,all:()=>[],icon:()=>'',imageUrl:()=>'',showJob(){},two:String,
    num:String,segmentLabel:String,esc:String,currentJob:{},filteredClips:clips,
    api:async(route,body)=>{
      calls.push({route,body});
      return {matched:1,duration:8,parts:[{...body.parts[0],frames:480,offset:0,title:'Clip'}],
        overlays:[{...body.overlays[0],frames:120,title:'PIP'}]};
    }
  });
  run('montage');
  $('montageOpen').onclick();
  const [,resume,discard]=$('mixInspector').bar.children;
  assert.equal(resume.hidden,false);
  await resume.onclick();
  assert.equal(calls.length,1);
  assert.equal(calls[0].route,'montage-plan');
  assert.equal(calls[0].body.music,undefined);
  assert.equal($('mixPreset').value,'manual');
  assert.equal($('mixWatermark').value,'Highlights');
  assert.equal($('mixGameValue').textContent,'43%');
  assert.equal($('mixTiming').hidden,true);
  assert.equal($('mixMusicClear').hidden,false);
  assert.match($('mixNotice').textContent,/Reconnect/);
  $('mixWatermark').value='New';
  $('mixWatermark').input();
  const saved=JSON.parse(disk.getItem(namespace+'studio'));
  assert.equal(saved.edit.body.watermark,'New');
  assert.deepEqual(saved.edit.music,{start:7,at:2,sync:true});
  discard.onclick();
  $('montage').onclose();
  assert.equal(disk.getItem(namespace+'studio'),null);
});
