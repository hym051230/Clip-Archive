'use strict';
const test=require('node:test');
const assert=require('node:assert/strict');
const {itemsFor,review}=require('../web/removal.js');

const source=i=>({id:i.toString(16).padStart(24,'0'),size:1e6+i,mtime:120+i,path:'private',title:'Original '+i});
const rows=Array.from({length:502},(_,i)=>source(i));
const files=itemsFor(rows);
function packet(items,extra=[]){
  return {token:'temporary',expires:200,rows:items.map((item,i)=>({
    ...item,title:'Clip '+i,path:'C:/test/'+i+'.mp4',favorite:false,used:false,reason:'',...extra[i]
  }))};
}
function scope(n,extra=[]){
  const items=files.slice(0,n);
  return review(items,packet(items,extra));
}

test('a review starts with only stable, distinct ids and file stamps',()=>{
  const clean=itemsFor([rows[0],rows[0],{...source(5),size:0},{...source(1),mtime:NaN},{...source(2),id:'?'},rows[3]]);
  assert.deepEqual(clean,[files[0],files[3]]);
  assert.deepEqual(Object.keys(clean[0]),['id','size','mtime']);
});

test('an incomplete, expanded, duplicated or inconsistent response cannot authorize files',()=>{
  const items=files.slice(0,2),first=packet(items).rows[0];
  for(const reply of [null,packet(items.slice(0,1)),packet(files.slice(0,3)),packet(items,[{size:1}]),
    packet(items,[{path:''}]),packet(items,[{used:null}]),packet(items,[{id:files[2].id}]),
    {...packet(items),token:''},{...packet(items),rows:[first,first]}])assert.equal(review(items,reply),null);
  assert.equal(scope(501),null);
});

test('only acknowledged ids in a current review can reach the apply endpoint',()=>{
  const model=scope(2);
  assert.equal(model.request('2',false,199),null);
  assert.equal(model.request('',true,200),null);
  assert.deepEqual(model.request('',true,199),{
    token:'temporary',ids:[files[0].id,files[1].id],includeFavorites:false,includeUsed:false
  });
  model.clear();
  assert.equal(model.request('',true,199),null);
});

test('favorites and project sources require unlocking, individual recheck and typed count',()=>{
  const model=scope(5,[{}, {favorite:true},{used:true},{used:true,favorite:true},{reason:'changed'}]);
  assert.equal(model.summary().count,1);
  model.select(files[3].id,true);
  model.unlock(true,false);
  model.select(files[3].id,true);
  assert.equal(model.summary().count,1);
  model.unlock(true,true);model.all();
  assert.equal(model.summary().count,1);
  model.select(files[3].id,true);
  model.select(files[4].id,true);
  assert.equal(model.request('',true,199),null);
  const request=model.request('2',false,199);
  assert.equal(request.includeFavorites,true);
  assert.equal(request.includeUsed,true);
  assert.deepEqual(request.ids,[files[0].id,files[3].id]);
  model.unlock(false,true);
  assert.equal(model.summary().count,1);
  model.unlock(true,true);
  assert.equal(model.summary().count,1);
});

test('unsafe, missing and unavailable files always stay outside a batch',()=>{
  const model=scope(4,[{reason:'unsafe'},{reason:'recycle'},{reason:'changed',path:''}]);
  model.unlock(true,true);
  model.all();
  for(const row of files)model.select(row.id,true);
  assert.deepEqual(model.request('',true,199).ids,[files[3].id]);
});

test('large scopes start empty and searching drops hidden checks, never adding matches',()=>{
  const model=scope(500);
  assert.equal(model.summary().count,0);
  model.all();
  assert.equal(model.summary().count,500);
  assert.equal(model.request('499',true,199),null);
  assert.equal(model.request('500',false,199).ids.length,500);
  model.filter('CLIP /10.mp4');
  assert.equal(model.summary().bytes,files[10].size);
  model.filter('');
  assert.deepEqual(model.request('',true,199).ids,[files[10].id]);
  const last=files.slice(500);
  assert.equal(review(last,packet(last),true).summary().count,0);
});
