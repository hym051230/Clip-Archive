'use strict';

const test=require('node:test');
const assert=require('node:assert/strict');
const iv=require('../web/integrity.js');

const part=(start,end)=>({start,end});
const row=id=>iv.init({id,selected:true,kills:2,marks:[10,43,43],style:'auto',
  styles:{auto:[part(39,47)],fast:[part(42,44)]},
  recovery:{complete:[part(5,12),part(39,47)],packed:[part(8,11),part(41,44)]}});

test('credit coverage counts simultaneous ticks and excludes unqualified rows',()=>{
  const rows=[row('a'),{reason:'zero'},{marks:[15],mapProtected:true},
    {selected:false,styles:{auto:[]},marks:[10,12]}];
  assert.deepEqual(iv.audit(rows),{sources:3,total:6,kept:2,missed:4,repeated:0,protectedCount:1});
  assert.deepEqual(iv.covered([1,2,2,3,5],[part(1,3),part(2,4)]),{kept:4,repeated:2});
});

test('restore, pin and compress keep one source per choice and all restored kills',()=>{
  const a=row('a'),b=row('b'),picked=[a];
  b.selected=false;
  iv.include(a,picked,true);iv.include(b,picked);iv.include(b,picked);
  assert.equal(picked.length,2);
  assert.equal(iv.audit(picked).missed,0);
  for(const item of picked)iv.improve(item,false);
  assert.equal(a.style,'complete');
  assert.equal(b.style,'packed');
  assert.equal(iv.audit(picked).kept,6);
  assert.equal(iv.audit(picked).repeated,0);
});

test('time and segment limits split between complete recordings in order',()=>{
  const rows=Array.from({length:8},(_,i)=>row(i));
  const groups=iv.episodes(rows,30,180);
  assert.deepEqual(groups.map(g=>g.count),[3,3,2]);
  assert.deepEqual(groups.map(g=>g.kills),[6,6,4]);
  assert.equal(iv.episodes(rows,30,1).length,8);
  assert.equal(iv.episodes(rows,5,180).length,0);
  assert.equal(iv.episodes(Array.from({length:21},(_,i)=>row(i)),30,1).length,0);
  assert.equal(iv.extend(3601),120);
});

test('reusing a studio source counts duplicated playback and exposes uncovered kills',()=>{
  const parts=[{...part(1,3),id:'a',killMarks:[1.5,2,4]}, {...part(5,6),id:'b',killMarks:[5.5]},
    {...part(2,3),id:'a',speed:.5,offset:10}];
  const sources=iv.sources(parts);
  assert.deepEqual(iv.audit(sources),{sources:2,total:4,kept:3,missed:1,repeated:1,protectedCount:0});
  assert.equal(sources[0].styles.track[1].index,2);
});

test('compression cannot trade an included kill for a different one',()=>{
  const clip=iv.init({id:'a',marks:[5,30],style:'auto',kills:1,
    styles:{auto:[part(2,7)],bad:[part(28,31)]}});
  iv.improve(clip,false);
  assert.equal(clip.style,'auto');
});
