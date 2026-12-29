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
function review(language){
  const nodes={},window={};
  function $(id){
    return nodes[id]??={setAttribute(){},replaceChildren(){},pause(){},querySelectorAll(){return [];}};
  }
  const t=(zh,en)=>language==='en'?en:zh;
  vm.runInNewContext(fs.readFileSync(require.resolve('../web/edit-review.js'),'utf8'),{
    window,$,t,esc:String,gameName:()=> 'Apex Legends',icon:()=>'',killLabel:String,segmentLabel:String,
    cancelAnimationFrame(){},clearTimeout(){}
  });
  const rows=[{...first,killFallback:true,selected:true},{...other,selected:true},
    {...first,id:'reserve',reason:'limit',killFallback:true,selected:false},
    {id:'none',reason:'zero'},{id:'manual',reason:'unsafe'}];
  window.editReview.show({
    modal:{addEventListener(){},showModal(){}},index:new Map(rows.map(r=>[r.id,{title:r.id}])),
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
