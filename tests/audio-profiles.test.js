'use strict';
// Isolated renderer fixtures. Never read a real library or preferences file.
const test=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');
const script=fs.readFileSync(require.resolve('../web/audio-profiles.js'),'utf8');
function fixture(lang='zh'){
  const nodes={}, requests=[], events=[], state={
    Medal:{mode:'first',levels:[100,0]},
    Outplayed:{mode:'auto',levels:[100,0]},
    NVIDIA:{mode:'game',levels:[0,80,60]}
  };
  class Element {
    set id(value){nodes[value]=this;}
    set innerHTML(html){
      for(const [,id] of html.matchAll(/ id="([\w-]+)"/g)) new Element().id=id;
    }
    setAttribute(key,value){this[key]=value;}
    scrollIntoView(){}
    close(){this.open=false;}
    showModal(){this.open=true;}
  }
  const window={dispatchEvent:event=>events.push(event)};
  const document={createElement:()=>new Element(),body:{append(){}}};
  const saved=info=>info.settings.audioProfiles;
  const api=async(route,body)=>{
    if(route!=='status'){
      assert.equal(route,'audio-profiles');
      const posted=JSON.parse(JSON.stringify(body.profiles));
      requests.push(posted);
      if(window.fail) throw Error('save failed');
      Object.assign(state,posted);
    }
    return {settings:{audioProfiles:state}};
  };
  vm.runInNewContext(script,{
    document,window,icon:()=>'',api,t:(zh,en)=>lang==='en'?en:zh,$:key=>nodes[key],
    setStatus:info=>{window.last=saved(info);},toast(){},handle:e=>{throw e;},
    CustomEvent:class {constructor(type,{detail}){this.type=type;this.detail=Array.from(detail);}}
  });
  return {window,nodes,requests,events,state,open:window.audioProfiles.open,
    save:()=>nodes.apForm.onsubmit({preventDefault(){}})};
}

test('keeps per-source edits across tabs and saves only changed recorders',async()=>{
  const {nodes:n,open,requests,events,state,save}=fixture();
  await open();
  assert.ok(n['apMode-first'].checked);
  assert.ok(n.apSave.disabled);
  n['apMode-mute'].onchange();
  n.apOutplayed.onclick();
  n['apMode-custom'].onchange();
  n.apPlus.onclick();
  n.apTrack3.value='125';
  n.apTrack3.oninput();
  n.apMedal.onclick();
  assert.equal(n.apSummaryMedal.textContent,'静音 •');
  n.apOutplayed.onclick();
  assert.equal(n.apGain3.textContent,'125%');
  assert.equal(state.Medal.mode,'first');
  assert.deepEqual(state.Outplayed.levels,[100,0]);
  await save();
  assert.deepEqual(requests,[{Medal:{mode:'mute',levels:[100,0]},Outplayed:{mode:'custom',levels:[100,0,125]}}]);
  assert.equal(events[0].type,'audioprofilesaved');
  assert.deepEqual(events[0].detail,['Medal','Outplayed']);
  assert.equal(n.audioProfileDialog.open,false);
});

test('new tracks start silent, limits and mute indicator follow volume changes',async()=>{
  const {nodes:n,open}=fixture('en');
  await open('Outplayed');
  n['apMode-custom'].onchange();
  assert.ok(n.apMinus.disabled);
  n.apTrack1.value='0';
  n.apTrack1.oninput();
  assert.equal(n.apSilent.hidden,false);
  for(let i=0;i<12;i++) n.apPlus.onclick();
  assert.ok(n.apPlus.disabled);
  assert.equal(n.apCount.textContent,'12 tracks');
  assert.equal(n.apGain12.textContent,'0%');
  n.apTrack12.value='150';
  n.apTrack12.oninput();
  assert.ok(n.apSilent.hidden);
  n.apMinus.onclick();
  assert.equal(n.apSilent.hidden,false);
  n.apReset.onclick();
  assert.equal(n.apSummaryOutplayed.textContent,'Recommended');
  assert.ok(n.apSave.disabled);
});

test('a failed save can be retried and cancelling later never sends changes',async()=>{
  const {window,nodes:n,open,save,requests,events,state}=fixture();
  await open('NVIDIA');
  assert.ok(n['apMode-game'].checked);
  n.apReset.onclick();
  window.fail=true;
  await save();
  assert.ok(n.audioProfileDialog.open && n.apError.textContent && !n.apForm.inert);
  assert.equal(events.length,0);
  assert.equal(state.NVIDIA.mode,'game');
  window.fail=false;
  await save();
  assert.deepEqual(requests[1],{NVIDIA:{mode:'auto',levels:[100,0]}});
  await open();
  n['apMode-game'].onchange();
  n.apClose.onclick();
  await open();
  assert.ok(n['apMode-first'].checked);
  assert.equal(requests.length,2);
});
