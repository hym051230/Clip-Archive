'use strict';
const test=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');
const {totals,request,move,fit}=require('../web/edit-review.js');
const first={id:'one',kills:3,style:'auto',styles:{
  auto:[{start:3,end:8.5},{start:39,end:47.5}],
  fast:[{start:6,end:7.6},{start:42,end:46.6}]}};
const other={id:'other',kills:1,style:'auto',styles:{auto:[{start:1,end:3.011}]}};
test('fill suggests a shorter recut without changing the earlier selection',()=>{
  const limits={duration:10,maxParts:3};
  assert.deepEqual(fit([other],[{reason:'used'},first],limits),[{row:first,style:'fast'}]);
  assert.equal(first.style,'auto');
  assert.deepEqual(fit([other],[first],{...limits,maxParts:2}),[]);
  assert.deepEqual(fit([other],[first],{...limits,duration:8}),[]);
});

test('review counts disjoint intervals in frames and recuts only the selected source',()=>{
  const rows=[first,other];
  assert.deepEqual(totals(rows),{kills:4,parts:3,frames:961});
  assert.deepEqual(totals([{...first,style:'fast'},other]),{kills:4,parts:3,frames:493});
  assert.deepEqual(totals([]),{kills:0,parts:0,frames:0});
});
test('drag and button reordering send only clip ids and trusted style keys',()=>{
  const rows=[first,other];
  move(rows,0,1);
  move(rows,-1,1);
  move(rows,1,2);
  assert.deepEqual(request(rows),[{id:'other',style:'auto'},{id:'one',style:'auto'}]);
  move(rows,1,0);
  assert.deepEqual(rows,[first,other]);
});

// Exercise the same rendering and recut handlers as the browser, without media IO.
function review(language,selectedPlan={},reservePlan={},source={},hooks={}){
  const nodes={},window={clipTimeline:hooks.timeline};
  function $(id){
    return nodes[id]??={children:[],setAttribute(){},replaceChildren(){},pause(){this.paused=true;},
      play(){this.paused=false;return Promise.resolve();},querySelectorAll(){return [];}};
  }
  const t=(zh,en)=>language==='en'?en??zh:zh;
  vm.runInNewContext(fs.readFileSync(require.resolve('../web/edit-review.js'),'utf8'),{
    window,$,t,esc:String,gameName:()=> 'Apex Legends',icon:()=>'',killLabel:String,segmentLabel:String,
    cancelAnimationFrame(){},requestAnimationFrame(){},clearTimeout(){},api:hooks.api,clips:[first,other],openClip:hooks.openClip
  });
  const rows=[{...first,killFallback:true,...selectedPlan,selected:true},{...other,selected:true},
    {...first,id:'reserve',reason:'limit',killFallback:true,...reservePlan,selected:false},
    {id:'none',reason:'zero',selected:false},{id:'manual',reason:'unsafe',selected:false}];
  window.editReview.show({
    modal:hooks.modal||{addEventListener(){},showModal(){}},index:new Map(rows.map(r=>[r.id,{title:r.id,...source}])),
    refresh:hooks.refresh,send:hooks.send,
    data:{mode:'recent',rows,duration:20,maxParts:180},ticket:'test',header:()=>'',poster:()=>''
  });
  return nodes;
}

test('kill timing is visible on selected and reserve clips, with accurate recut guidance',()=>{
  for(const lang of ['zh','en']){
    const nodes=review(lang),list=nodes['rv-list'],note=nodes['rv-fallback'];
    const badge=lang==='zh'?'按击杀时间':'Kill timing';
    assert.equal(list.innerHTML.split(badge).length-1,1);
    assert.equal(note.hidden,false);
    assert.match(note.textContent,/8 .*3 /);
    assert.match(note.textContent,lang==='zh'?/重叠/:/Overlapping/);
    const shortened=lang==='zh'?/已缩短/:/shorter ranges/;
    assert.doesNotMatch(note.textContent,shortened);
    nodes['rv-styles'].onclick({target:{closest:()=>({dataset:{style:'fast'}})}});
    assert.match(note.textContent,shortened);
    assert.ok(list.innerHTML.includes(badge+' · '+(lang==='zh'?'快切':'Fast')));
    const button={closest:()=>({dataset:{row:'other'}}),hasAttribute:()=>true,dataset:{}};
    list.onclick({target:{closest:()=>button}});
    assert.equal(note.hidden,true);
    assert.equal(note.textContent,'');
    nodes['rv-rest'].onclick();
    assert.equal(list.innerHTML.split(badge).length-1,1);
    assert.match(list.innerHTML,lang==='zh'?/超出时长/:/Over time/);
    assert.match(list.innerHTML,lang==='zh'?/未确认击杀时间.*击倒和助攻/:/No confirmed kill time.*Knockdowns and assists/);
    assert.match(list.innerHTML,lang==='zh'?/已确认击杀.*手动剪辑/:/Kill confirmed.*Trim manually/);
  }
  assert.deepEqual(request([{...first,killFallback:true}]),[{id:'one',style:'auto'}]);
});

test('review distinguishes confirmed wipes from knockdown lead-ins and warns on recuts',()=>{
  const confirmed={wipePlan:true,verifiedWipes:1};
  const inferred={wipePlan:true,verifiedWipes:0,killFallback:false};
  for(const lang of ['zh','en']){
    const wipe=lang==='zh'?'击倒 → 三人灭队':'Knockdown → squad wipe';
    const lead=lang==='zh'?'回溯击倒':'Knockdown lead-in';
    const shorter=lang==='zh'?/保留核心交火/:/fight stays intact/;
    const nodes=review(lang,confirmed,inferred),list=nodes['rv-list'],note=nodes['rv-fallback'];
    assert.ok(list.innerHTML.includes(wipe+' · '+(lang==='zh'?'推荐':'Suggested')));
    assert.doesNotMatch(list.innerHTML,/按击杀时间|Kill timing/);
    assert.equal(note.hidden,false);
    assert.match(note.textContent,lang==='zh'?/击倒 ID.*失血过多.*三条个人 RP.*伤害变化/:/Knockdown IDs.*bleed-outs.*three personal RP.*Damage changes/);
    assert.doesNotMatch(note.textContent,/个人击杀数|kill counter/);
    assert.doesNotMatch(note.textContent,shorter);
    nodes['rv-styles'].onclick({target:{closest:()=>({dataset:{style:'fast'}})}});
    assert.match(note.textContent,shorter);
    assert.ok(list.innerHTML.includes(wipe+' · '+(lang==='zh'?'快切':'Fast')));
    nodes['rv-rest'].onclick();
    assert.ok(list.innerHTML.includes(lead));
    assert.ok(!list.innerHTML.includes(wipe));
    const button={closest:()=>({dataset:{row:'reserve'}}),hasAttribute:()=>true,dataset:{}};
    list.onclick({target:{closest:()=>button}});
    assert.equal(note.hidden,false);
    assert.match(note.textContent,lang==='zh'?/尚未核实/:/unconfirmed/);
    const more=review(lang,inferred,{...confirmed,verifiedWipes:2,kills:6});
    assert.ok(more['rv-list'].innerHTML.includes(lead));
    more['rv-rest'].onclick();
    assert.ok(more['rv-list'].innerHTML.includes(wipe+' ×2'));
    const over=review(lang,inferred,{...confirmed,styles:undefined,style:undefined});
    over['rv-rest'].onclick();
    assert.ok(over['rv-list'].innerHTML.includes(wipe));
    assert.doesNotMatch(over['rv-list'].innerHTML,/undefined/);
  }
  assert.deepEqual(request([{...first,...confirmed}]),[{id:'one',style:'auto'}]);
});

test('unranked personal eliminations stay distinct from a teammate-assisted squad wipe in both languages',()=>{
  const personal={wipePlan:true,verifiedWipes:0,feedMode:'unranked',kills:1};
  const team={...personal,verifiedWipes:1,teamFinish:true};
  for(const lang of ['zh','en']){
    const nodes=review(lang,personal,team,{matchType:'unknown',tags:['团灭候选','Squad wipe','R-99']});
    const list=nodes['rv-list'],note=nodes['rv-fallback'],info=nodes['rv-info'];
    assert.match(list.innerHTML,lang==='zh'?/个人淘汰已确认/:/Personal kill confirmed/);
    assert.match(note.textContent,lang==='zh'?/对手 ID.*击倒.*失血过多.*直接淘汰/:/knockdown IDs.*bleed-outs.*direct eliminations/);
    assert.match(info.textContent,lang==='zh'?/非排位.*R-99/:/Unranked.*R-99/);
    assert.doesNotMatch(list.innerHTML+note.textContent+info.textContent,/团灭|灭队|squad wipe|RP/i);
    nodes['rv-rest'].onclick();
    assert.match(list.innerHTML,/1K/);
    assert.match(list.innerHTML,lang==='zh'?/灭队已确认 · 队友收尾/:/Squad wipe confirmed · Teammate finish/);
    const button={closest:()=>({dataset:{row:'reserve'}}),hasAttribute:()=>true,dataset:{}};
    list.onclick({target:{closest:()=>button}});
    assert.match(note.textContent,lang==='zh'?/灭队证据.*队友击杀不计入个人/:/evidence confirms the squad wipe.*Only your kills count/);
    assert.doesNotMatch(list.innerHTML+note.textContent,/三人|三杀|three|RP|3K/i);
    nodes['rv-styles'].onclick({target:{closest:()=>({dataset:{style:'fast'}})}});
    assert.match(note.textContent,lang==='zh'?/队友收尾.*保留核心交火/:/teammate.*fight stays intact/);
  }
  assert.deepEqual(request([{...first,...team}]),[{id:'one',style:'auto'}]);
});

test('ranked feed checks IDs and personal RP without assigning teammates’ kills to the player',()=>{
  const ranked={wipePlan:true,feedMode:'ranked',verifiedWipes:1,teamFinish:true,kills:2};
  for(const lang of ['zh','en']){
    const nodes=review(lang,ranked),note=nodes['rv-fallback'].textContent;
    assert.match(note,lang==='zh'?/排位.*对手 ID.*个人 RP.*灭队奖励.*队友收尾/:/Ranked.*IDs.*personal RP.*squad wipe bonus.*teammate/);
    assert.match(nodes['rv-list'].innerHTML,/2K/);
    assert.doesNotMatch(nodes['rv-list'].innerHTML+note,/三人|三杀|三条|three|3K/i);
    const lead=review(lang,{...ranked,verifiedWipes:0,teamFinish:false});
    assert.doesNotMatch(lead['rv-list'].innerHTML+lead['rv-fallback'].textContent,/灭队|队友|squad wipe|teammate/i);
  }
});

test('review lazy-loads only the active source, ignores stale data and never clamps an event jump to the cut',async()=>{
  const pending=new Map(),seen=[];
  let controls;
  const nodes=review('en',{},{},{},{
    api(route,{id}){
      assert.equal(route,'cuts');
      return new Promise(resolve=>pending.set(id,()=>resolve({clip:{id,duration:50}})));
    },
    timeline:{battle(host,callbacks){
      controls=callbacks;
      return {show(data,spans){seen.push([data.clip.id,spans.length]);},progress(){},destroy(){}};
    }}
  });
  assert.deepEqual([...pending.keys()],['one']);
  const view=id=>{
    const button={closest:()=>({dataset:{row:id}}),hasAttribute:()=>true,dataset:{}};
    nodes['rv-list'].onclick({target:{closest:()=>button}});
  };
  view('other');
  pending.get('other')();pending.get('one')();
  await new Promise(setImmediate);
  assert.deepEqual(seen,[['other',1]]);
  const video=nodes['rv-video'];
  video.onloadedmetadata();
  controls.jumpTo(0);
  video.onseeked();video.onplay();
  assert.equal(video.currentTime,0);
  assert.equal(nodes['rv-index'].textContent,'Source');
  controls.jumpTo(35,39);
  assert.equal(video.currentTime,35);
  assert.equal(video.paused,false);
  view('none');
  pending.get('none')();
  await new Promise(setImmediate);
  assert.deepEqual(seen.at(-1),['none',0]);
  assert.equal(nodes['rv-trim'].hidden,true);
  assert.equal(video.src,'/video/none');
});

test('correction invalidates the entire old review and offers regeneration without creating a stale project',async()=>{
  const main={};
  let controls,changed,refreshed=false,closed=false;
  const nodes=review('zh',{},{},{},{
    api:async(route,{id})=>({clip:{id,duration:50}}),
    timeline:{battle(host,callbacks){
      controls=callbacks;
      return {show(){},progress(){},destroy(){}};
    }},
    modal:{addEventListener(){},showModal(){},close(){closed=true;},querySelector(){return main;}},
    openClip(id,trim,focus){
      assert.equal(id,'one');assert.equal(trim,true);assert.equal(focus.at,8);
      changed=focus.changed;
    },
    refresh(){refreshed=true;},send(){assert.fail('Must never send stale edits');}
  });
  await new Promise(setImmediate);
  controls.correct({kind:'kill',t:8,marker:0},8);
  assert.equal(main.inert,undefined);
  changed();
  assert.equal(main.inert,true);
  assert.equal(nodes['rv-confirm'].textContent,'重新预览');
  await nodes['rv-confirm'].onclick();
  assert.ok(closed&&refreshed);
});
