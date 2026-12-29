'use strict';
const test=require('node:test');
const assert=require('node:assert/strict');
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
