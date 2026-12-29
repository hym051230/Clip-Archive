'use strict';

const test=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');
const source=fs.readFileSync(require.resolve('../web/timeline.js'),'utf8');

// Drive the actual marker dialog and inspect what reaches /api/events.
function editor(events,game='apex',openEditor=false){
  let panel;
  class Element {
    constructor(){ this.children=[];this.style={};this.dataset={};this.value='';this.classList={add(){}}; }
    before(e){panel=e;}
    get valueAsNumber(){return +this.value;}
    querySelector(){return new Element();}
    querySelectorAll(){return this.children;}
    replaceChildren(...children){this.children=children;}
    add(el){this.children.push(el);}
    append(...els){this.children.push(...els);}
    showModal(){this.open=true;}
    close(){this.open=false;}
    addEventListener(){} setAttribute(){} removeAttribute(){} pause(){} scrollIntoView(){}
  }
  const elements={}, $=key=>elements[key]??=new Element();
  const active={id:'a'.repeat(24),duration:20,game};
  const requests=[];
  const ctx={$,active,clips:[active],selectedCut:null,player:$('player'),inputs:{},labelNames:{},AbortController,
    searchIndex:new Map(),document:{createElement:()=>new Element()},
    Option:class{constructor(label,value){this.textContent=label;this.value=value;}},ResizeObserver:class{observe(){}disconnect(){}},
    stopPreview(){},clearTimeout(){},setTimeout(){},cancelAnimationFrame(){},time:String,
    addEventListener(){},seconds:String,t:(zh,en)=>en||zh,toast(){},loadCuts(){
      if(openEditor)ctx.clipTimeline.update({events:active.eventEdits||events});
    },draw(){},updateSidebar(){},
    api(route,body){requests.push({route,...structuredClone(body)});return {eventEdits:body.events};}};
  ctx.window=ctx;
  ctx.player.currentTime=3;
  vm.runInNewContext(source,ctx);
  if(openEditor)ctx.clipTimeline.open(active);
  ctx.clipTimeline.update({events,evidence:events.map(({confirmed,...row})=>row)});
  async function submit(action='save'){
    if(action==='save') $('inspectForm').onsubmit({preventDefault(){}});
    else await $(action).onclick();
    await new Promise(setImmediate);
    assert.equal($('inspectError').textContent,'');
    assert.equal(requests.length,1);
    assert.equal(requests[0].route,'events');
    return requests[0].events;
  }
  function find(cls,root=panel){
    const all=[];
    function visit(n){
      if(n.className?.split(' ').includes(cls))all.push(n);
      for(const c of n.children||[])visit(c);
    }
    visit(root);return all;
  }
  return {$,submit,requests,ctx,find,Element};
}

const weak={kind:'kill',t:3,origin:'vision',score:.86,confirmed:false};
const strong={...weak,score:.98,confirmed:true};
const assist={kind:'assist',t:5,origin:'vision',score:.95};

test('adding an assist drops only unconfirmed visual kills, including a lingering opening notice',async()=>{
  const kept=[strong,...['manual','recorder','both'].map(origin=>({...weak,origin}))];
  const {$,submit}=editor([{...strong,t:0,confirmed:false},weak,...kept]);
  $('newMarker').onclick();
  $('markerKind').value='assist';
  const saved=await submit();
  assert.deepEqual(saved.slice(0,-1),kept);
  assert.equal(saved.at(-1).kind,'assist');
});

test('editing an unrelated marker never confirms a weak R6 flash',async()=>{
  const {$,submit}=editor([weak,assist],'r6');
  $('openEvidence').onclick();
  $('showMarkers').onclick();
  $('inspectList').children[1].onclick();
  $('markerTime').value=8;
  const saved=await submit();
  assert.deepEqual(saved.map(m=>[m.kind,m.t]),[['assist',8]]);
});

test('explicit confirmation through evidence keeps the selected credit and same-frame confirmed kills',async()=>{
  const {$,submit}=editor([weak,{...weak,longshot:true},strong]);
  $('openEvidence').onclick();
  $('inspectList').children[1].onclick();
  assert.match($('inspectTitle').textContent,/Unconfirmed/);
  assert.match($('inspectNote').textContent,/confirm this marker/);
  const saved=await submit();
  assert.equal(saved.length,2);
  assert.equal(saved[0].origin,'manual');
  assert.equal(saved[0].longshot,true);
  assert.deepEqual(saved[1],strong);
  assert.equal(weak.confirmed,false);
});

test('an explicitly added kill survives without copying the unconfirmed hint',async()=>{
  const {$,submit}=editor([weak]);
  $('newMarker').onclick();
  $('isHeadshot').checked=true;
  const saved=await submit();
  assert.equal(saved.length,1);
  assert.equal(saved[0].kind,'kill');
  assert.equal(saved[0].headshot,true);
  assert.equal(saved[0].origin,'manual');
});

test('deleting by original index skips pending kills and restoring automatic events still sends null',async()=>{
  const {$,submit}=editor([weak,assist,{...strong,t:7}]);
  $('openEvidence').onclick();
  $('inspectList').children[1].onclick();
  assert.deepEqual(await submit('deleteMarker'),[{...strong,t:7}]);
  const reset=editor([weak,assist]);
  reset.$('openEvidence').onclick();
  assert.equal(await reset.submit('autoMarkers'),null);
});

test('battle view coalesces close events visually, preserves duplicate credits and keeps the original edit index',async()=>{
  const {$,requests,ctx,find}=editor([weak,strong,assist],'apex',true);
  ctx.clipTimeline.update({events:[weak,strong,assist],battleScore:{rating:83,confidence:'mixed'},
    evidence:[weak,strong,assist,{kind:'burst',t:4,score:.74,origin:'audio'}]});
  assert.match(find('bt-rating')[0].textContent,/Score 83.*Mixed evidence/);
  const pins=find('bt-pin');
  assert.equal(pins.length,3);
  assert.equal(pins[0].textContent,'2');
  assert.match(find('bt-event')[0].textContent,/Unconfirmed/);
  pins[0].onclick();
  assert.equal(ctx.player.currentTime,3);
  assert.match(find('bt-why')[0].textContent,/Video analysis.*98%/);
  find('bt-edit')[0].onclick();
  assert.equal($('markerKind').value,'kill');
  await $('deleteMarker').onclick();
  assert.deepEqual(requests[0].editingTarget,{kind:'kill',t:3});
  assert.deepEqual(requests[0].events,[assist]);
  assert.equal(find('bt-history')[0].disabled,false);
  await find('bt-history')[0].onclick();
  assert.deepEqual(requests[1],{id:ctx.active.id,route:'events',events:null,editingTarget:null,historyAction:'undo'});
  assert.equal(find('bt-history')[1].disabled,false);
  await find('bt-history')[1].onclick();
  assert.equal(requests[2].historyAction,'redo');
  assert.deepEqual(requests[2].events,[assist]);
  await find('bt-history')[0].onclick();
  $('newMarker').onclick();
  $('markerKind').value='damage';
  $('inspectForm').onsubmit({preventDefault(){}});
  await new Promise(setImmediate);
  assert.equal(requests.at(-1).editingTarget,null);
  assert.equal(find('bt-history')[1].disabled,true);
});

test('whole-source timeline distinguishes evidence, marker confidence, filters and replay from cut time',()=>{
  const {ctx,Element,find}=editor([]);
  const host=new Element(),jumped=[];
  const chart=ctx.clipTimeline.battle(host,{jumpTo:(...args)=>jumped.push(args),correct(){}});
  chart.show({clip:ctx.active,events:[{...strong,t:10,personalRP:true},weak,{kind:'damage',t:16,origin:'recorder'}],
              evidence:[{kind:'burst',t:5,origin:'audio',score:.78},{kind:'rank',t:6,field:'rank'},{kind:'damage',t:21}]},
             [{start:8,end:13},{start:17,end:18}],10);
  assert.equal(find('bt-pin',host).length,4);
  assert.equal(find('bt-piece',host)[0].style.left,'40%');
  assert.equal(find('bt-piece',host)[0].style.width,'25%');
  assert.match(find('bt-why',host)[0].textContent,/Kill feed.*98%/);
  const filter=find('bt-filter',host)[0];
  filter.value='pending';filter.onchange();
  assert.equal(find('bt-pin',host).length,1);
  assert.deepEqual(jumped.at(-1),[3]);
  find('bt-replay',host)[0].onclick();
  assert.deepEqual(jumped.at(-1),[1,5]);
  filter.value='cue';filter.onchange();
  find('bt-pin',host)[0].onclick();
  assert.equal(find('bt-edit',host)[0].disabled,true);
  find('bt-pin',host)[1].onclick();
  assert.match(find('bt-why',host)[0].textContent,/Recorder marker/);
  assert.doesNotMatch(find('bt-why',host)[0].textContent,/%/);
  chart.destroy();
  assert.equal(host.children.length,0);
});

test('Siege plant and defuse can be added and labeled, and are absent from the Apex add menu',async()=>{
  for(const kind of ['plant','defuse']){
    const {$,submit,ctx}=editor([],'r6');
    $('newMarker').onclick();
    const choice=$('markerKind').children.find(item=>item.value===kind);
    assert.equal(choice.textContent,ctx.clipTimeline.kindName(kind));
    assert.match(choice.textContent,/Defuser/);
    $('markerKind').value=kind;
    assert.equal((await submit())[0].kind,kind);
  }
  const {$}=editor([]);
  $('newMarker').onclick();
  assert.equal($('markerKind').children.some(item=>['plant','defuse'].includes(item.value)),false);
});
