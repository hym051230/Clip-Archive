'use strict';
const test=require('node:test');
const assert=require('node:assert/strict');
const {available,writer,scope}=require('../web/auto-edit.js');
const {cleanView}=require('../web/desktop.js');

test('rolling windows, local days and games respect favorites and exclude future dates',()=>{
  const now=new Date(2026,1,3,12,0,0);
  const recordings=[0,-60,-86399,-86400,-86401,1].map((delta,i)=>({
    recordedAt:now.getTime()/1000+delta,id:i,game:i%2?'apex':'r6',favorite:i===1
  }));
  const ids=(period,opts={})=>scope(recordings,{period,game:'all',...opts},now).map(c=>c.id);
  assert.deepEqual(ids('today'),[0,1]);
  assert.deepEqual(ids('24h'),[0,1,2,3]);
  assert.deepEqual(ids('7d',{favorite:true}),[1]);
  assert.deepEqual(ids('30d',{game:'r6'}),[0,2,4]);
  assert.deepEqual(ids('custom',{from:'2026-02-02',to:'2026-02-02'}),[2,3,4]);
  assert.deepEqual(ids('custom',{from:'2026-02-05',to:'2026-02-04'}),[]);
});
test('Auto Edit references exact source versions, not just ids',()=>{
  const c={id:'one',size:100,mtime:124};
  const p={sources:[c]};
  assert.ok(available(p,new Map([[c.id,c]])));
  assert.ok(!available(p,new Map()));
  for(const delta of [{mtime:125},{size:99}]){
    assert.ok(!available(p,new Map([[c.id,{...c,...delta}]])));
  }
});
test('rapid audio edits coalesce, preserving independent project revisions',async()=>{
  const logs=[];
  const write=writer(async({id,revision,edit})=>{
    logs.push([id,revision,edit.gain]);
    return {id,edit,revision:revision+1};
  },()=>{});
  const a={id:'a',revision:8}, b={id:'b',revision:3};
  const edit={gain:50};
  const first=write(a,edit,[]);
  edit.gain=99;
  await Promise.all([first,write(a,{gain:33},[]),write(a,{gain:16},[]),write(b,{gain:0},[])]);
  assert.deepEqual(logs,[['a',8,50],['b',3,0],['a',9,16]]);
  assert.equal(a.revision,10);
  assert.equal(b.revision,4);
});
test('conflicting saves reject all pending changes, leaving the last confirmed revision',async()=>{
  let posts=0;
  const save=writer(async()=>{posts++;throw Error('conflict');},()=>assert.fail());
  const p={revision:1},ops=await Promise.allSettled([save(p,{},[]),save(p,{},[])]);
  assert.ok(ops.every(v=>v.status==='rejected'));
  assert.equal(p.revision,1);
  assert.equal(posts,1);
});
test('saved filters can combine duration, size and zero detections, without saving a destructive action',()=>{
  const fields={game:'apex',map:'',character:'',rank:'',source:'Medal',kills:'none',
    lengthFilter:'long180',bytesFilter:'100'};
  const view={fields,sort:'size',tags:[],query:'',name:'Large clips',section:'all'};
  assert.deepEqual(cleanView({...view,remove:true}),view);
  assert.equal(cleanView({...view,fields:{...fields,lengthFilter:'bad'}}),null);
});
