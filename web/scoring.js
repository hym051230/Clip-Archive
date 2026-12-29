'use strict';

(() => {
  const panel=document.createElement('dialog');
  panel.id='scorePanel';
  panel.setAttribute('aria-labelledby','scoreHeading');
  document.body.append(panel);
  const p=(zh,en)=>document.documentElement.lang==='en'?en:zh;
  const labels={
    kills:['片段击杀','Kills in clip'],damage:['伤害增量','Damage gained'],wipe:['确认灭队','Confirmed wipe'],
    ace:['ACE','Ace'],clutch:['残局反杀','Clutch'],streak:['连续击杀','Kill streak'],technique:['操作细节','Technique']
  };
  const label=k=>p(...labels[k]);
  const entries=obj=>Object.entries(obj).filter(([k])=>Object.hasOwn(labels,k));
  const colors=['var(--accent)','#7faffd','#c0a1fc','#ffb47a','#69d4e5','#ec89af'];
  const name=g=>g==='r6'?'R6 Siege':'Apex Legends';
  let state, draft, game, saving=false;
  function layout(){
    const rows=entries(draft);
    panel.innerHTML=`<div class="dialog-head">
      <b id="scoreHeading">${p('高光评分','Highlight scoring')}</b>
      <button class="square" id="scoreClose" aria-label="${p('关闭','Close')}">${icon('x')}</button></div>
      <div class="score-body">
        <div class="score-tabs">${['apex','r6'].map(g=>`<button aria-pressed="${g===game}" data-weights="${g}">${name(g)}</button>`).join('')}</div>
        <p>${p('调整录像库中整条录像的评分。击杀数和识别可信度独立计算。','Adjust the library score for each recording. Kill counts and confidence are calculated separately.')}</p>
        <div class="score-stack" aria-hidden="true">${rows.map(([k],i)=>`<i style="background:${colors[i]}"></i>`).join('')}</div>
        <div class="score-rows">${rows.map(([k,n],i)=>`<label>
          <span><i style="background:${colors[i]}"></i>${label(k)}</span>
          <input type="range" min="0" max="100" step="1" value="${n}" data-key="${k}" aria-label="${label(k)}">
          <output></output></label>`).join('')}</div>
        <small id="weightHint" role="status"></small>
        <div class="score-actions"><button id="scoreReset" class="subtle">${p('恢复默认','Reset')}</button>
        <button id="scoreApply" class="solid">${p('保存','Save')} · ${name(game)}</button></div>
      </div>`;
    const controls=panel.querySelectorAll('input');
    function update(){
      const total=Object.values(draft).reduce((a,b)=>a+b,0);
      const bars=panel.querySelectorAll('.score-stack i');
      controls.forEach((input,i)=>{
        const value=draft[input.dataset.key], part=(total?100*value/total:0);
        input.nextElementSibling.textContent=`${value} · ${+part.toFixed(1)}%`;
        bars[i].style.width=part+'%';
      });
      $('scoreApply').disabled=!total || saving;
      $('weightHint').textContent=total?p('右侧为权重和实际占比，总分按 100 分换算。切换游戏前请先保存。','The right column shows weight and share out of 100. Save before switching games.'):
        p('请至少保留一项权重。','Give at least one factor a positive weight.');
    }
    panel.querySelectorAll('[data-weights]').forEach(b=>b.onclick=()=>{
      if(!saving && b.dataset.weights!==game) select(b.dataset.weights);
    });
    controls.forEach(input=>input.oninput=()=>{
      draft[input.dataset.key]=Number(input.value);
      update();
    });
    $('scoreClose').onclick=()=>panel.close();
    $('scoreReset').onclick=()=>{draft={...state.defaults[game]};layout();};
    $('scoreApply').onclick=async()=>{
      if(saving)return;
      saving=true;
      panel.querySelectorAll('button,input').forEach(x=>x.disabled=true);
      try{
        const info=await api('battle-score',{game,weights:draft});
        state=info.settings.battleWeights;
        window.dispatchEvent(new CustomEvent('archivestatus',{detail:info}));
        panel.close();
        await window.reloadManagedLibrary();
      }catch(e){
        if(panel.open){
          panel.querySelectorAll('button,input').forEach(x=>x.disabled=false);
          $('weightHint').textContent=p('保存失败，请重试。','Could not save. Try again.');
        }else toast(p('请刷新录像库。','Refresh the library.'));
      }finally{saving=false;}
    };
    update();
  }
  function select(g){game=g;draft={...state.games[game]};layout();}
  function breakdown(stats){
    const box=$('battleBreakdown');
    if(!box)return;
    box.hidden=!Number.isFinite(stats?.rating);
    if(box.hidden)return;
    box.innerHTML=`<summary>${p('整片评分','Recording score')} · ${stats.rating} / 100</summary>
      <div>${entries(stats.components).map(([k,n])=>`<span>${label(k)} <b>+${n}</b></span>`).join('')}</div>`;
  }
  window.clipScoring={breakdown,open:async data=>{
    if(saving)return;
    try{
      state=data || (await api('status')).settings.battleWeights;
      select(game||'apex');
      panel.showModal();
    }catch(e){toast(p('评分设置暂不可用。','Scoring settings unavailable.'));}
  }};
})();
