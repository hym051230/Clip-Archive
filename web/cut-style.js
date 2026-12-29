'use strict';

// Shared by Settings and the editor. Preview overrides stay local to one clip.
(() => {
  const dialog=document.createElement('dialog');
  dialog.id='styleDialog';
  dialog.setAttribute('aria-labelledby','styleTitle');
  document.body.append(dialog);
  const p=(zh,en)=>document.documentElement.lang==='en'?en:zh;
  let game, data, basis, working, sourceId, pending, personal=true;
  function sceneName(g,s) {
    const apex=g==='apex';
    return ({
      duel:apex?p('单次交战','Single fight'):p('单杀','Single kill'),
      streak:apex?p('连续击倒或击杀','Multi-knock or kill'):p('连杀','Kill streak'),
      extended:p('长交战','Extended fight'),clutch:p('残局或 ACE','Clutch or ace')
    })[s] || p('战斗','Fight');
  }
  function pickName(key){
    return ({
      wipe:p('团灭','Squad wipe'),close:p('贴脸秒人','Close range'),push:p('前压','Push'),
      armor:p('破甲','Shield break'),comeback:p('残血反杀','Low-health comeback'),
      longFight:p('多阶段交战','Multi-stage fight'),headshot:p('爆头','Headshot'),
      wallbang:p('穿墙','Wallbang'),longshot:p('远距','Long shot'),preaim:p('预瞄','Pre-aim'),
      ace:'ACE',lastStand:p('残局','Last stand')
    })[key] || sceneName(game,key);
  }
  function compareLabel(){
    const btn=$('compareStyle');
    btn.textContent=personal?p('对比基础选段','Compare base'):p('返回个性选段','Use learned cuts');
    btn.setAttribute('aria-pressed',String(!personal));
  }
  $('compareStyle').onclick=()=>{
    const previous=selectedCut;
    personal=!personal;
    compareLabel();
    basis=null;
    resetTime();
    loadCuts(true,previous).catch(handle);
  };
  const snapshot=g=>lastStatus?.settings?.cutProfiles?.[g];
  function init(g){
    basis=null;
    personal=true;
    $('compareStyle').hidden=!Object.values(snapshot(g)?.scenes||{}).some(r=>r.learned.length);
    compareLabel();
    $('fightReview').hidden=true;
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
        ${toggle('styleSafe',p('不确定时保留原片','Keep original when uncertain'),game==='apex'?
          p('从击倒前保留到确认淘汰，队友收尾时也保留交火，只计个人击杀。起点不明时，最多保留击杀前 8 秒、后 3 秒。地图遮挡或分段不可靠时仍保留原片。','Keep the fight through the elimination, including a teammate’s finish. Only your kills count. If the start is unclear, keep up to 8 s before and 3 s after the kill. Map interruptions and unreliable gaps still protect the original.'):
          p('分段依据不足时跳过自动导出，留给你手动判断。','Skip automatic exports when the cut is uncertain. Review the original yourself.'))}
        ${toggle('stylePicks',p('学习选片偏好','Learn from reel choices'),
          p('生成合集后，按你在预览中保留和排除的操作类型微调推荐顺序。只在本机记录分类投票，关闭可暂停学习和应用。','After you create a reel, the plays you keep or remove in review inform future suggestions. Only category votes are stored locally. Switch off to pause learning and ranking adjustments.'))}
        <div id="pickLearning">
          <small id="pickStatus" role="status"></small>
          <details id="pickDetails">
            <summary>${p('查看选片记录与评分','Review votes and scores')}</summary>
            <small>${p('每个项目按同类片段的多数选择记一票，平票不计。最近 12 票中，排除比保留多 3 票起降低推荐分，最多减 8 分。重新保留可恢复。','Each project casts one majority vote per category. Ties are ignored. In the last 12 votes, three more removals than keeps reduce the score, down to −8. Keeping more plays restores it.')}</small>
            <table aria-label="${p('选片偏好','Reel preferences')}"><thead><tr>
              <th scope="col">${p('操作类型','Play')}</th><th scope="col">${p('保留','Kept')}</th>
              <th scope="col">${p('排除','Removed')}</th><th scope="col">${p('分数调整','Score change')}</th>
            </tr></thead><tbody id="pickWeights"></tbody></table>
            <button type="button" id="pickForget">${p('清除选片记录','Clear reel choices')}</button>
          </details>
        </div>
        ${toggle('styleLearn',p('学习我的微调','Learn from my trims'),p('按交战类型分别学习。用已保存的风格微调连续选段并导出成功，每端满 3 次且多数接近时，采用最近 12 次的中位数。只在本机保存秒数。','Trim a continuous suggestion using the saved style and export successfully. Each edge learns per fight type after 3 consistent adjustments, using the median of up to 12. Only seconds are saved locally.'))}
        <div id="learningLine"><small id="styleCount"></small><button type="button" id="styleForget">${p('清除微调记录','Forget trims')}</button></div>
        <div id="sceneTable" hidden></div>
        <small id="styleNote" role="status"></small>
      </div>
        <div class="row style-save"><button type="button" id="styleReset" class="subtle">${p('恢复默认','Reset defaults')}</button>
          <span class="spacer"></span><button class="solid" type="submit" id="styleSave">${p('保存偏好','Save preferences')}</button></div>
      </form>`;
    $('styleClose').onclick=()=>dialog.close();
    let forget=pending[game]?.forget || false;
    const selection=data[game].selection || {enabled:false,weights:{}};
    let forgetSelection=pending[game]?.forgetSelection || false;
    $('stylePicks').checked=pending[game]?.learnSelection ?? selection.enabled;
    const resets=new Set(pending[game]?.resetScenes||[]);
    const remember=()=>{
      const profile={mode:$('styleMode').value,before:Number($('styleBefore').value),after:Number($('styleAfter').value),
        merge:$('styleMerge').checked,safe:$('styleSafe').checked,learn:$('styleLearn').checked};
      const learnSelection=$('stylePicks').checked;
      if(forget || resets.size || learnSelection!==selection.enabled || forgetSelection ||
          Object.keys(profile).some(key=>profile[key]!==data[game].profile[key])){
        pending[game]={game,profile,forget,resetScenes:[...resets],learnSelection,forgetSelection};
      }else delete pending[game];
    };
    function load(o){
      $('styleMode').value=o.mode;
      $('styleBefore').value=o.before;
      $('styleAfter').value=o.after;
      for(const key of ['Merge','Safe','Learn']) $('style'+key).checked=o[key.toLowerCase()];
    }
    function describePicks(){
      const enabled=$('stylePicks').checked;
      const weights=Object.entries(selection.weights).sort((a,b)=>a[1].score-b[1].score);
      const changed=weights.filter(([,row])=>row.score<0).length;
      $('pickLearning').hidden=!enabled && !weights.length;
      $('pickStatus').textContent=forgetSelection?p('保存后清除本游戏的选片记录。','Saving will clear reel votes for this game.'):
        !enabled?p('已暂停，已有记录会保留。','Paused. Saved votes are retained.'):
        !weights.length?p('暂无选片记录。','No reel choices yet.'):
        p('已记录 '+weights.length+' 类，'+changed+' 类降低推荐分。',weights.length+' tracked · '+changed+' with a lower score');
      $('pickDetails').hidden=forgetSelection || !weights.length;
      const table=$('pickWeights');
      table.replaceChildren();
      for(const [key,row] of weights){
        const tr=document.createElement('tr');
        for(const value of [pickName(key),row.kept,row.removed,row.score]){
          const cell=document.createElement('td');
          cell.textContent=value;
          tr.append(cell);
        }
        table.append(tr);
      }
    }
    function describe(){
      describePicks();
      const c=data[game], {before,after}=c.count;
      const e=c.effective;
      const rows=Object.entries(c.scenes||{});
      const total=before+after+rows.reduce((n,[,r])=>n+r.count.before+r.count.after,0);
      const enabled=$('styleLearn').checked;
      $('styleCount').textContent=forget?p('保存后清除。','Cleared on save.'):
        p('基础留时  '+e.before+' 秒 / '+e.after+' 秒','Base padding  '+e.before+' s / '+e.after+' s');
      $('styleForget').disabled=forget||!total;
      $('styleNote').textContent=!enabled && total?
        p('关闭微调学习并保存会清除本游戏的微调记录。','Saving with trim learning off clears the trims for this game.'):
        enabled?p('每端统计最近 12 次。更改留时会清除对应端，更改风格、合并或保护设置会重置本游戏的微调记录。',
          'Up to 12 trims per edge. A timing change resets that edge. Changes to style, merging or safety reset trims for this game.'):'';
      const table=$('sceneTable');
      table.hidden=!enabled;
      table.replaceChildren();
      if(!enabled) return;
      for(const title of [p('交战类型','Fight type'),p('前留','Before'),p('后留','After'),'']){
        const cell=document.createElement('small');
        cell.textContent=title;
        table.append(cell);
      }
      for(const [s,r] of rows){
        const reset=forget || resets.has(s);
        const name=document.createElement('strong');
        name.textContent=sceneName(game,s);
        table.append(name);
        for(const k of ['before','after']){
          const cell=document.createElement('span'), n=reset?0:r.count[k];
          const ready=!reset&&r.learned.includes(k);
          cell.classList.toggle('calibrated',ready);
          cell.textContent=ready?r.effective[k]+p(' 秒',' s'):n>=3?p('待稳定','Varies'):n+' / 3';
          cell.title=n+p(' 次调整',' trims');
          table.append(cell);
        }
        const clear=document.createElement('button');
        clear.type='button';
        clear.dataset.resetScene=s;
        clear.textContent=reset?p('待清除','Pending'):p('清除','Clear');
        clear.setAttribute('aria-label',clear.textContent+' · '+name.textContent);
        clear.disabled=reset||!(r.count.before+r.count.after);
        clear.onclick=()=>{resets.add(s);describe();};
        table.append(clear);
      }
    }
    load(pending[game]?.profile || data[game].profile);
    describe();
    $('styleLearn').onchange=describe;
    $('stylePicks').onchange=describePicks;
    $('pickForget').onclick=()=>{forgetSelection=true;describePicks();};
    $('styleForget').onclick=()=>{forget=true;describe();};
    $('styleReset').onclick=()=>{
      load(data[game].defaults);
      $('stylePicks').checked=false;
      forget=forgetSelection=true;
      describe();
    };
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
          if(selectedCut) resetTime();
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
      game=g==='r6'?'r6':'apex';
      sourceId=active?.id;
      form();
      dialog.showModal();
    }catch(e){handle(e);}
  }
  $('editStyle').onclick=()=>open(active.game);
  function review(cut){
    const box=$('fightReview');
    box.replaceChildren();
    box.hidden=false;
    const title=document.createElement('strong');
    title.textContent=cut.preserved?p('保留原片','Keep original'):sceneName(active.game,cut.scene);
    box.append(title);
    if(cut.padding){
      const label=document.createElement('span');
      const style=cut.learned?.length?p('已应用学习','Learned'):p('基础留时','Base padding');
      label.textContent=style+'  '+cut.padding.before+p(' 秒 / ',' s / ')+cut.padding.after+p(' 秒',' s');
      box.append(label);
    }
    const reasons={
      setup:p('保留接敌准备','Keep the approach'),bridge:p('保留交火间的战术动作','Keep maneuvers between hits'),
      streak:p('合并同场连杀','Group consecutive kills'),clutch:p('保留残局过程','Keep the clutch'),
      map:p('地图遮挡交战','Map obscured combat'),gap:p('战斗中断点不可靠','Unclear fight boundary'),
      uncertain:p('证据不足','Insufficient cues'),manual:p('使用手动标记','Manual markers'),
      contact:active.game==='r6'?p('以击杀标记定位','Kill marker'):p('从首次接敌开始','Start at first contact'),
      fallback:p('未确定首次接敌','First contact unclear'),
      compact:p('跳过空档','Skip gaps')
    };
    const reasonsText=(cut.decisions||[]).map(k=>reasons[k]).filter(Boolean).join(' · ');
    if(reasonsText){
      const why=document.createElement('span');
      why.textContent=reasonsText;
      box.append(why);
    }
    const markers=document.createElement('div');
    markers.setAttribute('role','group');
    markers.setAttribute('aria-label',p('查看战斗依据','Review fight evidence'));
    for(const cue of cut.evidence||[]){
      if(!Number.isFinite(cue.t)) continue;
      const jump=document.createElement('button');
      jump.type='button';
      jump.textContent=seconds(cue.t)+'  '+window.clipTimeline.kindName(cue.kind);
      jump.title=p('定位至对应画面','Seek to this frame');
      jump.onclick=()=>window.clipTimeline.seek(cue.t);
      markers.append(jump);
    }
    if(markers.childElementCount) box.append(markers);
  }
  window.clipStyle={init,open,personalize:()=>personal,resetSample(){basis=null;},
    syncComparison(cuts){
      $('compareStyle').hidden=personal&&!cuts.some(c=>c.learned?.length);
    },
    picked(cut){
      review(cut);
      basis=cut.learnable && cut.profile && !cut.preserved && cut.ranges?.length===1?
        {start:cut.start,end:cut.end,profile:cut.profile,scene:cut.scene,padding:cut.padding}:null;
    },
    sample(body){
      if(basis && snapshot(active.game)?.profile.learn && !body.ranges &&
        (body.start!==basis.start || body.end!==basis.end)) body.adjustedFrom=basis;
    }
  };
})();
