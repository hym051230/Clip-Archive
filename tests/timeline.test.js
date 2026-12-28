'use strict';

const test=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');
const source=fs.readFileSync(require.resolve('../web/timeline.js'),'utf8');

// Drive the actual marker dialog and inspect what reaches /api/events.
function editor(events,game='apex'){
  class Element {
    constructor(){ this.children=[];this.style={};this.dataset={};this.value=''; }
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
  const ctx={$,active,clips:[active],selectedCut:null,player:$('player'),inputs:{},
    searchIndex:new Map(),document:{createElement:()=>new Element()},
    Option:Element,ResizeObserver:class{observe(){}},stopPreview(){},clearTimeout(){},setTimeout(){},
    addEventListener(){},seconds:String,t:(zh,en)=>en||zh,toast(){},loadCuts(){},draw(){},updateSidebar(){},
    api(route,body){requests.push({route,...structuredClone(body)});return {eventEdits:body.events};}};
  ctx.window=ctx;
  ctx.player.currentTime=3;
  vm.runInNewContext(source,ctx);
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
  return {$,submit};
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
