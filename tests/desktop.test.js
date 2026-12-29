'use strict';
const test=require('node:test');
const assert=require('node:assert/strict');
const {picks,cleanView}=require('../web/desktop.js');
const {connect,merge}=require('../web/library.js');

test('Apex mode filters and exact queue terms keep ranked, unranked and unknown distinct',()=>{
  const {matchesType,queueSearch}=require('../web/library.js');
  const rows=['ranked','unranked','unknown'].map(matchType=>({game:'apex',matchType}));
  rows.push({game:'r6'});
  for(const [n,type] of ['ranked','unranked','unknown'].entries()){
    assert.deepEqual(rows.filter(c=>matchesType(c,type)),[rows[n]]);
    const fields={game:'apex',source:'',map:'',character:'',rank:'',kills:'',matchType:type};
    const row={name:'Apex matches',section:'favorite',query:'',fields,sort:'recent',tags:[]};
    assert.deepEqual(cleanView(row),row);
    assert.equal(cleanView({...row,fields:{...fields,matchType:'bad'}}),null);
    assert.equal(cleanView({...row,fields:{...fields,game:'r6'}}),null);
  }
  for(const word of ['ranked','排位'])assert.deepEqual(rows.filter(c=>queueSearch(c,word)),[rows[0]]);
  for(const word of ['unranked','非排位'])assert.deepEqual(rows.filter(c=>queueSearch(c,word)),[rows[1]]);
  assert.equal(queueSearch(rows[0],'R99'),null);
});

const clips=Array.from({length:30},(_,i)=>({id:String(i),size:30,mtime:i,title:'Clip '+i}));
const initial={epoch:'server-1',revision:1,clips:clips.slice(0,3),roots:['library']};
const update={epoch:'server-1',revision:2,base:1,clips:[{...clips[2],favorite:true}],removed:[]};

test('a one-row update retains unchanged records and metadata',()=>{
  const next=merge(initial,update);
  assert.equal(next.clips[0],clips[0]);
  assert.equal(next.clips[1],clips[1]);
  assert.equal(next.clips[2].favorite,true);
  assert.equal(clips[2].favorite,undefined);
  assert.equal(next.roots,initial.roots);
  assert.equal(merge(next,{...update,base:2,clips:[]}).clips,next.clips);
});

test('reorder after insert/delete validates ids and rejects stale responses',()=>{
  const change={...update,removed:['0'],clips:[clips[3]],order:['3','2','1']};
  assert.deepEqual(merge(initial,change).clips,[clips[3],clips[2],clips[1]]);
  for (const invalid of [{order:['1','1','2']},{order:['3','2','9']},{order:null},
      {base:0},{epoch:'other'},{revision:-1},{removed:['3']},{removed:['4']},{clips:[clips[3],clips[3]]}]){
    assert.equal(merge(initial,{...change,...invalid}),null);
  }
  assert.equal(merge(null,change),null);
  assert.equal(merge(null,{...initial,clips:[null]}),null);
});

test('a new server or inconsistent delta triggers one full read',async()=>{
  const routes=[],seen=[];
  const reboot={...initial,epoch:'server-2'};
  const replies=[initial,{...update,epoch:'server-2'},reboot];
  const client=connect(async path=>{routes.push(path);return replies.shift();},v=>seen.push(v));
  await client.refresh();
  assert.equal(client.stale(initial),false);
  assert.equal(client.stale(reboot),true);
  await client.refresh();
  assert.deepEqual(seen,[initial,reboot]);
  assert.deepEqual(routes,['library?view=sync','library?view=sync&since=1&epoch=server-1','library?view=sync']);
});

test('simultaneous requests coalesce and a racing edit cannot be overwritten',async()=>{
  const seen=[];
  const replies=[initial,update,{...update,revision:3,clips:[{...clips[2],favorite:false}]}];
  const client=connect(async()=>replies.shift(),v=>seen.push(v));
  await client.refresh();
  const first=client.refresh();
  assert.equal(first,client.refresh());
  assert.equal(first,client.refresh());
  client.edited();
  await first;
  assert.deepEqual(seen.map(v=>v.revision),[1,3]);
  assert.equal(seen[1].clips[2].favorite,false);
  assert.equal(replies.length,0);
});

test('a failed load can be retried',async()=>{
  const replies=[{},initial];
  const client=connect(async()=>replies.shift(),()=>{});
  await assert.rejects(client.refresh(),/Invalid library/);
  await client.refresh();
  assert.equal(client.stale(initial),false);
});

test('ranges preserve earlier picks across searches and never partially apply a large range',()=>{
  const s=picks();
  s.toggle('5',clips);
  s.toggle('8',clips,true);
  s.toggle('2',clips.slice(0,4),true);
  assert.deepEqual([...s.items.keys()],['5','6','7','8','2']);
  assert.equal(s.toggle('29',clips,true),false);
  assert.equal(s.items.size,5);
  s.clear();
  s.toggle('0',clips);
  s.toggle('23',clips,true);
  assert.equal(s.items.size,24);
  assert.equal(s.toggle('24',clips),false);
  s.toggle('0',clips);
  assert.equal(s.toggle('24',clips),true);
  assert.equal(s.items.size,24);
});

test('missing or replaced recordings drop out, edited metadata stays selected',()=>{
  const s=picks();
  s.toggle('0',clips);s.toggle('3',clips,true);
  s.verify(new Map([['0',{...clips[0],size:32}],['1',{...clips[1],mtime:2}],['2',{...clips[2],title:'Updated'}]]));
  assert.deepEqual([...s.items.values()],[{id:'2',size:30,mtime:2}]);
});

test('saved filters allow only bounded, recognized values and strip unrelated fields',()=>{
  const fields={game:'r6',source:'Medal',map:'Clubhouse',character:'Ash',rank:'',kills:'2'};
  const row={name:'My matches',section:'favorite',query:'Ash',fields,sort:'kills',tags:['ACE']};
  assert.deepEqual(cleanView({...row,tags:['ACE','ACE'],other:true,fields:{...fields,path:'file'}}),row);
  for (const change of [{name:' '},{query:'a'.repeat(257)},{sort:'foo'},{tags:[{},'test']},{section:'none'},
       {fields:{...fields,kills:'all'}},{fields:null},{fields:{...fields,game:'other'}}]){
    assert.equal(cleanView({...row,...change}),null);
  }
});
