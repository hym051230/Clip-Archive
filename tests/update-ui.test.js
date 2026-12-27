'use strict';
// Minimal renderer for the standalone settings script. No browser, network or installer.
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const source = fs.readFileSync(require.resolve('../web/settings.js'), 'utf8');

function fixture(){
  const nodes = {}, events = {}, requests = [];
  function element(tag) {
    return {
      tag, dataset:{}, classList:{toggle(){}},
      set id(name) { nodes[name] = this; },
      set innerHTML(html) {
        for (const match of html.matchAll(/<(\w+)[^>]*? id="([^"]+)"[^>]*>([^<]*)/g)) {
          const [,type,id,text] = match;
          const item = nodes[id] = element(type);
          item.textContent = text;
          item.hidden = / hidden[ >]/.test(match[0]);
          assert.doesNotMatch(match[0], /href="\/upgrade\//);
        }
      },
      setAttribute(key,value){this[key]=value;},
      removeAttribute(key){delete this[key];},
      replaceChildren(){}, append(){}, after(){}
    };
  }
  const document = {documentElement:{lang:'zh-CN'},body:element(),querySelector:element,createElement:element};
  const window = {themeCaption:()=>'',addEventListener:(type,handler)=>{events[type]=handler;}};
  const info = {
    desktop:true,upgradeReady:true,upgradeBusy:false,automation:{gamePaused:false},
    settings:{latest:'1.0.3',newer:true,autoUpdate:true,download:{state:'done',version:'1.0.3'}}
  };
  vm.runInNewContext(source,{
    document,window,$:id=>nodes[id],icon:()=>'',Option:class{},schedule(){},setTimeout(){},clearTimeout(){},
    api:async route=>{requests.push(route);return info.settings;}
  });
  nodes.preferences.open=true;
  const refresh=()=>events.archivestatus({detail:info});
  const check=(enabled,visible=enabled)=>{
    for(const key of ['prefUpgradeNow','upgradeNow']){
      assert.equal(nodes[key].tag,'a');
      assert.equal(nodes[key].hidden,!visible);
      assert.equal(nodes[key].href,enabled?'/upgrade/1.0.3':undefined);
      assert.equal(nodes[key]['aria-disabled'],String(!enabled));
      assert.equal(nodes[key].onclick,undefined);
    }
  };
  refresh();
  return {nodes,info,requests,refresh,check,english(){
    document.documentElement.lang='en';
    events.languagechange();
  }};
}

test('desktop offers a native link after verification and keeps manual reveal',async()=>{
  const {nodes,requests,check,english}=fixture();
  check(true);
  assert.equal(nodes.upgradeNow.textContent,'立即升级');
  assert.match(nodes.prefDownloadHint.textContent,/保存编辑.*重启/);
  assert.equal(nodes.downloadNow.textContent,'打开文件位置');
  assert.equal(nodes.prefDownloadNow.className,'outline');
  english();
  check(true);
  assert.equal(nodes.prefUpgradeNow.textContent,'Upgrade now');
  assert.match(nodes.updateHint.textContent,/Save your edits.*restart/);
  assert.deepEqual(requests,[]);
  await nodes.prefDownloadNow.onclick();
  assert.deepEqual(requests,['reveal-update']);
  check(true);
});

test('busy state removes both links until it is safe, including while gaming',()=>{
  const {nodes,info,check,refresh}=fixture();
  info.upgradeBusy=true;
  refresh();
  check(false,true);
  assert.match(nodes.prefDownloadHint.textContent,/任务/);
  assert.equal(nodes.prefDownloadNow.disabled,false);
  info.upgradeBusy=false;
  info.automation.gamePaused=true;
  refresh();
  check(false,true);
  assert.match(nodes.prefDownloadHint.textContent,/退出游戏/);
  assert.ok(nodes.updateNotice.hidden);
  info.automation.gamePaused=false;
  refresh();
  check(true);
});

test('browser, missing native capability, stale releases or invalid versions have no link',()=>{
  for(const update of [
    i=>i.desktop=false, i=>delete i.upgradeReady, i=>i.upgradeReady='true',
    i=>i.settings.checking=true, i=>i.settings.newer=false, i=>i.settings.latest='2.0.0',
    ...['1.2','1.2.3.4','1.0.3?param','1.0.3-beta','/1.2.3','1.2.3\n','１.２.３'].map(
      v=>i=>i.settings.latest=i.settings.download.version=v)
  ]) {
    const {info,check,refresh,nodes}=fixture();
    check(true);
    update(info);
    refresh();
    check(false);
    if(!info.desktop) assert.match(nodes.updateHint.textContent,/运行安装包/);
  }
});

test('a failed download allows retry and cannot trigger an upgrade',async()=>{
  const {nodes,info,check,refresh,requests}=fixture();
  info.settings.download={state:'running',bytes:5,total:10,version:'1.0.3'};
  refresh();
  check(false);
  assert.equal(nodes.downloadNow.disabled,true);
  assert.match(nodes.downloadNow.textContent,/50%/);
  info.settings.download.state='error';
  refresh();
  check(false);
  assert.equal(nodes.downloadNow.textContent,'重新下载');
  await nodes.downloadNow.onclick();
  assert.deepEqual(requests,['download-update']);
});
