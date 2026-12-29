'use strict';

const test=require('node:test');
const assert=require('node:assert/strict');
const {actions,find,recent,shortcut}=require('../web/command.js');

const a='a'.repeat(24), b='b'.repeat(24), c='c'.repeat(24), d='d'.repeat(24), e='e'.repeat(24);

test('recent history accepts only local clip IDs, promotes reopens, and prunes vanished clips',()=>{
  const ids=Object.freeze([a,b,c,d,e,'a/b/path','<img src=x>',{id:b},a]);
  assert.deepEqual(recent(ids,b),[b,a,c,d]);
  assert.deepEqual(recent(ids,e),[e,a,b,c]);
  assert.deepEqual(recent(null,b),[b]);
  assert.deepEqual(recent(ids,null,new Set([a,c,e])),[a,c,e]);
  assert.deepEqual(recent({id:a,title:'Private'}),[]);
  assert.deepEqual(recent(ids,null,new Map()),[]);
});

test('Ctrl+K and Command+K respect text entry, media keys, composition and existing handlers',()=>{
  const event={ctrlKey:true,key:'k',target:{closest:()=>null}};
  assert.ok(shortcut(event));
  assert.ok(shortcut({...event,ctrlKey:false,metaKey:true,key:'K'}));
  for(const extra of [{ctrlKey:false},{altKey:true},{shiftKey:true},{isComposing:true},{keyCode:229},
    {repeat:true},{defaultPrevented:true},{target:{isContentEditable:true}},{key:'Enter'}]){
    assert.ok(!shortcut({...event,...extra}));
  }
  for(const field of ['input','textarea','select','video','audio','[role="textbox"]']){
    assert.ok(!shortcut({...event,target:{closest:css=>css.includes(field)}}));
  }
});

test('actions support both languages, multi-word aliases, and unavailable destinations',()=>{
  const keys=(query,allowed=()=>true)=>actions(query.split(' '),allowed).map(row=>row[0]);
  assert.deepEqual(keys('集锦'),['montageOpen']);
  assert.deepEqual(keys('montage studio'),['montageOpen']);
  assert.deepEqual(keys('data center'),['hubOpen']);
  assert.deepEqual(keys('自动查找'),['folders']);
  assert.deepEqual(keys('更新'),['openPreferences']);
  assert.deepEqual(keys('收藏'),['favorite']);
  assert.deepEqual(keys('draft',id=>id!=='openDrafts'),[]);
  assert.deepEqual(keys('nonexistent'),[]);
});

test('quick search preserves display order, caps results and stops once another match is known',()=>{
  const rows=Object.freeze(Array.from({length:3000},(_,i)=>i));
  let visits=0;
  find(rows,i=>{visits++;return i%2===0;},(matches,more)=>{
    assert.deepEqual(matches,[0,2,4,6,8,10,12,14,16,18]);
    assert.equal(more,true);
  },()=>0);
  assert.equal(visits,21);
  find(rows.slice(0,10),()=>true,(matches,more)=>{
    assert.equal(matches.length,10);
    assert.equal(more,false);
  },()=>0);
});

test('cold searches yield and a superseded query cannot replace the next results',()=>{
  const frames=[], results=[];
  let now=0;
  const query=id=>find(Array.from({length:130},(_,i)=>i),i=>i===id,
    matches=>results.push(matches),()=>now+=7,fn=>frames.push(fn));
  const cancel=query(110);
  assert.equal(frames.length,1);
  cancel();
  query(125);
  while(frames.length)frames.shift()();
  assert.deepEqual(results,[[125]]);
});
