'use strict';

// Shared by Settings and the editor. Preview overrides stay local to one clip.
(() => {
  const dialog=document.createElement('dialog');
  dialog.id='styleDialog';
  dialog.setAttribute('aria-labelledby','styleTitle');
  document.body.append(dialog);
  const p=(zh,en)=>document.documentElement.lang==='en'?en:zh;
  let game, data, basis, working, sourceId, pending;
  const snapshot=g=>lastStatus?.settings?.cutProfiles?.[g];
  function init(g){
    basis=null;
    const c=snapshot(g)?.effective || (g==='apex'?{mode:'full',before:5,after:3}:{mode:'highlights',before:4,after:1.5});
    activateMode(c.mode);
    document.querySelector('[data-mode="highlights"]').textContent=g==='apex'?p('精彩瞬间','Highlights'):p('紧凑击杀','Quick kills');
    for(const key of ['before','after']){
      const values=new Set([c[key],...(key==='before'?[0,1,2,3,4,5,6,8,10,15,20]:[0,.5,1,1.5,2,3,4,5,8,10,15])]);
      $(key).replaceChildren(...[...values].sort((a,b)=>a-b).map(n=>new Option(n+p(' 秒',' s'),n)));
      $(key).value=String(c[key]);
    }
  }
  const toggle=(id,title,info)=>`<label class="pref-row"><span><strong>${title}</strong><small>${info}</small></span>
    <input type="checkbox" role="switch" id="${id}"></label>`;
  function form(){
    const mid=game==='apex'?p('精彩瞬间','Highlights'):p('紧凑击杀','Quick kills');
    const games=['apex','r6'];
    dialog.innerHTML=`<form id="styleForm">
      <div class="dialog-head"><b id="styleTitle">${p('剪辑偏好','Cut preferences')}</b>
        <button type="button" class="square" id="styleClose" aria-label="${p('关闭','Close')}">${icon('x')}</button></div>
      <div class="pref-content">
        <div class="style-game">${games.map((key,i)=>`<button type="button" data-game-tab="${key}" aria-pressed="${key===game}">${i?'R6 Siege':'Apex Legends'}</button>`).join('')}</div>
        <p class="pref-note">${p('用于新选段、后台剪辑和集锦选片。不改动已有成片。','Applies to new suggestions, background cuts and montage picks. Existing exports stay intact.')}</p>
        <div class="style-grid">
          <label>${p('默认风格','Default style')}<select id="styleMode"><option value="full">${p('完整交战','Full fight')}</option>
            <option value="highlights">${mid}</option><option value="clutch">${p('极限操作','Clutch')}</option></select></label>
          <label>${p('前留（秒）','Before (s)')}<input id="styleBefore" required type="number" min="0" max="20" step="0.01"></label>
          <label>${p('后留（秒）','After (s)')}<input id="styleAfter" required type="number" min="0" max="15" step="0.01"></label>
        </div>
        ${toggle('styleMerge',p('连杀合并','Merge kill streaks'),p('同一场交战内的连续击杀尽量保留在一段里。','Keep consecutive kills from the same encounter together.'))}
        ${toggle('styleSafe',p('不确定时保留原片','Keep original when uncertain'),p('分段依据不足时跳过自动导出，留给你手动判断。','Skip automatic exports when the cut is uncertain. Review the original yourself.'))}
        ${toggle('styleLearn',p('学习我的微调','Learn from my trims'),p('按默认偏好选中一个连续建议段，微调起止点并成功导出后才学习。每端至少 3 次，取最近 12 次的中位数。仅在本机保存秒数。','Adjust a continuous suggestion using the saved style and export successfully. Each edge learns the median of up to 12 changes after 3 samples. Only seconds are stored locally.'))}
        <div id="learningLine"><small id="styleCount"></small><button type="button" id="styleForget">${p('清除学习记录','Forget trims')}</button></div>
        <small id="styleNote" role="status"></small>
        <div class="row style-save"><button type="button" id="styleReset" class="subtle">${p('恢复默认','Reset defaults')}</button>
          <span class="spacer"></span><button class="solid" type="submit" id="styleSave">${p('保存偏好','Save preferences')}</button></div>
      </div></form>`;
    $('styleClose').onclick=()=>dialog.close();
    let forget=pending[game]?.forget || false;
    const remember=()=>{
      const profile={mode:$('styleMode').value,before:Number($('styleBefore').value),after:Number($('styleAfter').value),
        merge:$('styleMerge').checked,safe:$('styleSafe').checked,learn:$('styleLearn').checked};
      if(forget || Object.keys(profile).some(key=>profile[key]!==data[game].profile[key])){
        pending[game]={game,profile,forget};
      }else delete pending[game];
    };
    function load(o){
      $('styleMode').value=o.mode;
      $('styleBefore').value=o.before;
      $('styleAfter').value=o.after;
      for(const key of ['Merge','Safe','Learn']) $('style'+key).checked=o[key.toLowerCase()];
    }
    function describe(){
      const c=data[game], {before,after}=c.count;
      const e=c.effective;
      $('styleCount').textContent=forget?p('保存后清除。','Cleared on save.'):
        p(`起点 ${before} 次 · 终点 ${after} 次　当前前留 ${e.before} 秒，后留 ${e.after} 秒`,
          `In × ${before} · Out × ${after}　Active padding: ${e.before} s / ${e.after} s`);
      $('styleForget').disabled=forget||!(before+after);
      $('styleNote').textContent=!$('styleLearn').checked && before+after?
        p('关闭学习并保存会清除本游戏的记录。','Saving with learning off clears samples for this game.'):'';
    }
    load(pending[game]?.profile || data[game].profile);
    describe();
    $('styleLearn').onchange=describe;
    $('styleForget').onclick=()=>{forget=true;describe();};
    $('styleReset').onclick=()=>{load(data[game].defaults);forget=true;describe();};
    for(const tab of dialog.querySelectorAll('[data-game-tab]')) tab.onclick=()=>{
      if(game===tab.dataset.gameTab || working || !$('styleForm').reportValidity()) return;
      remember();
      game=tab.dataset.gameTab;
      form();
    };
    $('styleForm').onsubmit=async event=>{
      event.preventDefault();
      if(working)return;
      remember();
      working=true;
      $('styleForm').inert=true;
      try{
        for(const change of Object.values(pending)){
          const info=await api('cut-profile',change);
          setStatus(info);
          data=info.settings.cutProfiles;
        }
        dialog.close();
        if(active && sourceId===active.id && pending[active.game]){
          init(active.game);
          loadCuts().catch(handle);
        }
        toast(p('已保存剪辑偏好','Cut preferences saved'));
      }catch(e){$('styleNote').textContent=e.message;}
      finally{working=false;$('styleForm').inert=false;}
    };
  }
  async function open(g){
    if(working || dialog.open)return;
    try{
      const info=await api('status');
      setStatus(info);
      data=info.settings.cutProfiles;
      pending={};
      game=g||'apex';
      sourceId=active?.id;
      form();
      dialog.showModal();
    }catch(e){handle(e);}
  }
  $('editStyle').onclick=()=>open(active.game);
  window.clipStyle={init,open,resetSample(){basis=null;},
    picked(cut){
      basis=cut.profile && !cut.preserved && cut.ranges?.length===1?
        {start:cut.start,end:cut.end,profile:cut.profile}:null;
    },
    sample(body){
      if(basis && snapshot(active.game)?.profile.learn && !body.ranges &&
        (body.start!==basis.start || body.end!==basis.end)) body.adjustedFrom=basis;
    }
  };
})();
