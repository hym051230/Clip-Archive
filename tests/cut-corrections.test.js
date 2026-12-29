'use strict';

const test=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');

async function fixture(language='en'){
  const nodes={}, window={}, saved=[];
  const tabs=['apex','r6'].map(gameTab=>({dataset:{gameTab}}));
  function node(){
    return {children:[],style:{},dataset:{},classList:{toggle(){}},
      append(child){this.children.push(child);},replaceChildren(){this.children=[];},
      setAttribute(){},querySelectorAll(){return tabs;},reportValidity(){return true;},
      showModal(){this.open=true;},close(){this.open=false;},
      set innerHTML(text){
        for(const [,id] of text.matchAll(/ id="([^"]+)"/g))nodes[id]=node();
      }};
  }
  const document={documentElement:{lang:language},body:node(),createElement:node};
  const profile={mode:'full',before:4,after:2,merge:true,safe:true,learn:true};
  function state(records,rules){
    return {profile,effective:profile,defaults:{...profile,learn:false},count:{before:0,after:0},
      corrections:{records,rules}};
  }
  const status={settings:{cutProfiles:{
    apex:state([{action:'move',source:'Outplayed',delta:-1.25},{action:'added',source:'Medal'}],
      {Outplayed:{before:1.25}}),
    r6:state([{action:'rejected',source:'NVIDIA'}],{NVIDIA:{discount:.1}})
  }}};
  vm.runInNewContext(fs.readFileSync(require.resolve('../web/cut-style.js'),'utf8'),{
    document, window, $:id=>nodes[id]??=node(),active:null,icon:()=>'',setStatus(){},
    toast(){},handle(error){throw error;},
    async api(route,data){
      if(route==='cut-profile')saved.push(data);
      return status;
    }
  });
  await window.clipStyle.open('apex');
  return {nodes,tabs,saved,submit:()=>nodes.styleForm.onsubmit({preventDefault(){}})};
}

test('per-game correction details and pending undo survive a tab switch',async()=>{
  const {nodes,tabs,saved,submit}=await fixture();
  assert.match(nodes.correctionSummary.textContent,/2 \/ 24/);
  assert.match(nodes.correctionLog.children[0].textContent,/Medal.*Added missing kill/);
  assert.match(nodes.correctionRules.children[0].textContent,/Outplayed.*Before \+1.25 s/);
  nodes.correctionUndo.onclick();
  assert.match(nodes.correctionStatus.textContent,/Saving undoes/);
  tabs[1].onclick();
  assert.match(nodes.correctionRules.children[0].textContent,/NVIDIA.*0\.1/);
  assert.match(nodes.correctionLog.children[0].textContent,/Rejected weak cue/);
  tabs[0].onclick();
  assert.match(nodes.correctionUndo.textContent,/Cancel undo/);
  assert.equal(saved.length,0);
  await submit();
  assert.equal(saved.length,1);
  assert.equal(saved[0].game,'apex');
  assert.equal(saved[0].undoCorrection,true);
  assert.equal(saved[0].expectedCorrections.length,2);
});

test('clearing timeline feedback keeps trim settings and requires saving',async()=>{
  const {nodes,saved,submit}=await fixture('zh-CN');
  nodes.correctionForget.onclick();
  assert.match(nodes.correctionStatus.textContent,/保留修剪样本/);
  assert.equal(nodes.correctionUndo.disabled,true);
  nodes.correctionForget.onclick();
  assert.equal(nodes.correctionUndo.disabled,false);
  nodes.styleLearn.checked=false;
  nodes.styleLearn.onchange();
  assert.match(nodes.styleNote.textContent,/清除本游戏的微调与纠错/);
  nodes.styleLearn.checked=true;
  nodes.styleLearn.onchange();
  nodes.correctionForget.onclick();
  assert.equal(saved.length,0);
  await submit();
  assert.equal(saved.length,1);
  assert.equal(saved[0].forgetCorrections,true);
  assert.equal(saved[0].forget,false);
  assert.equal(saved[0].profile.learn,true);
});
