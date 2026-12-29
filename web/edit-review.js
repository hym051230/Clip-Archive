'use strict';

(() => {
  // Server-generated intervals are authoritative. Keep only order, inclusion and style locally.
  const ranges=row=>row.styles[row.style];
  const frames=row=>ranges(row).reduce((n,p)=>n+Math.round((p.end-p.start)*60),0);
  function totals(rows){
    return rows.reduce((out,row)=>{
      out.kills+=row.kills;out.parts+=ranges(row).length;out.frames+=frames(row);
      return out;
    },{kills:0,parts:0,frames:0});
  }
  function move(list,from,to){
    if(from<0||to<0||from>=list.length||to>=list.length||from===to)return;
    list.splice(to,0,...list.splice(from,1));
  }
  function fit(picked,other,data){
    const sum=totals(picked),matches=[];
    for(const row of other){
      if(!row.styles||sum.parts>=data.maxParts)continue;
      const modes=[row.style,...Object.keys(row.styles).filter(style=>style!==row.style)];
      for(const style of modes){
        const n=row.styles[style].length,length=frames({...row,style});
        if(sum.parts+n>data.maxParts||sum.frames+length>data.duration*60)continue;
        matches.push({row,style});
        sum.parts+=n;sum.frames+=length;
        break;
      }
    }
    return matches;
  }
  const request=rows=>rows.map(({id,style})=>({id,style}));
  if(typeof module==='object'){module.exports={totals,move,request,fit};return;}

  const clock=n=>{
    const ticks=Math.round(n*10);
    return String(Math.floor(ticks/600)).padStart(2,'0')+':'+(ticks%600/10).toFixed(1).padStart(4,'0');
  };
  const reason=k=>({
    mode:t('对局类型不符','Different match type'), character:t('角色不符','Different character'),
    used:t('已导出过','Already exported'),duplicate:t('重复副本','Duplicate'),
    damage:t('新增伤害不足或未知','Damage gain too low or unknown'),
    feature:t('不含指定标签','Missing highlight tag'),kills:t('击杀数不足','Below kill minimum'),
    zero:t('未确认击杀时间。击倒和助攻不计入击杀。','No confirmed kill time. Knockdowns and assists don’t count as kills.'),invalid:t('原片不可用','Unavailable'),
    unsafe:t('已确认击杀，未找到可用选段。请手动剪辑。','Kill confirmed. No usable range found. Trim manually.'),limit:t('超出时长或段数','Over time or segment limit'),
    removed:t('手动取消','Manually excluded')
  })[k]||'';
  const excludedReason=row=>row.mapProtected?
    t('交火时打开了地图，已保留原片并跳过自动截取。','Map opened during combat. Original kept intact and auto-cut skipped.'):
    row.manual?reason('removed'):
    row.reason==='kills'&&row.recovery?t('单回合未达门槛，可跨回合补齐','Combine rounds to meet the minimum'):
    reason(row.reason||'removed');
  const styleName=k=>({auto:t('推荐','Suggested'),tight:t('紧凑','Compact'),fast:t('快切','Fast'),
    complete:t('完整','All cuts'),packed:t('去空隙','No gaps')})[k];
  const selectStyle=(row,key)=>{
    if(window.clipIntegrity)window.clipIntegrity.choose(row,key);
    else row.style=key;
  };
  // Only the original ranked-only review format guaranteed three personal RP credits.
  const legacyWipe=row=>!row.feedMode&&!row.teamFinish&&
    (row.kills==null||row.kills>=3*row.verifiedWipes);
  function planLabel(row){
    if(!row.wipePlan)return row.killFallback?t('按击杀时间','Kill timing'):'';
    let label;
    if(row.verifiedWipes>0){
      // A direct elimination in an unranked match need not have a prior knockdown.
      label=row.feedMode==='unranked'?t('灭队已确认','Squad wipe confirmed'):
        legacyWipe(row)?t('击倒 → 三人灭队','Knockdown → squad wipe'):t('击倒 → 灭队','Knockdown → squad wipe');
      if(row.verifiedWipes>1)label+=' ×'+row.verifiedWipes;
    }else{
      label=row.feedMode==='unranked'?t('个人淘汰已确认','Personal kill confirmed'):t('回溯击倒','Knockdown lead-in');
    }
    return row.teamFinish?label+t(' · 队友收尾',' · Teammate finish'):label;
  }
  function feedNote(row){
    const wipe=row.verifiedWipes>0;
    if(row.feedMode==='unranked'){
      return t('非排位按对手 ID 核对击倒、失血过多或直接淘汰。','In unranked matches, Clip Archive checks knockdown IDs, bleed-outs and direct eliminations. ')+
        (wipe?t('另有灭队证据。','Separate evidence confirms the squad wipe.'):
          t('仅确认个人淘汰。','Only personal eliminations are confirmed.'));
    }
    if(row.feedMode==='ranked'){
      return t('排位核对击倒与失血过多的对手 ID 及个人 RP 奖励。','Ranked checks match knockdown IDs to bleed-outs and verify personal RP awards.')+
        (wipe?t('灭队奖励已确认。',' The squad wipe bonus is confirmed.'):'');
    }
    if(wipe&&legacyWipe(row))return t('右上角击倒 ID、失血过多与三条个人 RP 播报确认灭队。伤害变化辅助回溯交火起点。',
      'Knockdown IDs, bleed-outs and three personal RP awards in the kill feed confirm the wipe. Damage changes help locate the opener.');
    return wipe?t('击杀播报已确认灭队。','The kill feed confirms a squad wipe.'):
      t('根据录像标记回溯到击倒前，保留后续交火。尚未核实最终结算。','The cut starts before a marked knockdown. The final outcome is unconfirmed.');
  }
  function planNote(row){
    if(row.wipePlan){
      const base=feedNote(row)+(row.teamFinish?t('保留队友收尾，队友击杀不计入个人击杀。',' The cut keeps your teammate’s finish. Only your kills count.'):'');
      return !row.style||row.style==='auto'?base:base+t('只缩短前后留白，保留核心交火。',' Only the padding is trimmed. The fight stays intact.');
    }
    if(!row.killFallback)return '';
    const base=t('交战起点不明时，按击杀前最多 8 秒、后最多 3 秒选段。重叠区间自动合并。',
      'Unclear opener? Keep up to 8 s before and 3 s after the kill. Overlapping ranges merge.');
    return row.style==='auto'?base:base+t('当前留时已缩短。',' This style uses shorter ranges.');
  }
  const modeName=k=>({ranked:t('排位','Ranked'),unranked:t('非排位','Unranked'),unknown:t('未知','Unknown')})[k];
  const sourceLabel=c=>c?.title||t('素材已离线','Source offline');
  const pageSize=32;
  let cached;

  function show({modal,data,ticket,index,send,poster,header,saved,exportNow,refresh}){
    if(cached?.ticket!==ticket){
      const rows=data.rows.map(row=>window.clipIntegrity?.init(row)||{...row});
      cached={ticket,rows,picked:rows.filter(r=>r.selected),exportNow};
    }
    const {rows,picked}=cached, byId=new Map(rows.map(r=>[r.id,r]));
    const single=data.mode==='single';
    const ceiling=()=>cached.duration||data.duration;
    const canInspect=row=>row.styles||(['zero','unsafe','limit','kills'].includes(row.reason)&&index.has(row.id));
    let current=picked[0]||rows.find(r=>r.styles)||rows.find(canInspect),tab=picked.length?'picked':'rest',
        limit=pageSize,busy=false,drag='',run=0,loop=0,conversion=0;
    modal.className='review-dialog';
    modal.innerHTML=header(t('剪辑前预览','Review cuts'))+`
      <div class="rv-main">
        <div class="rv-monitor">
          <div class="rv-screen"><video id="rv-video" playsinline controls preload="metadata"></video>
            <span id="rv-note" hidden></span></div>
          <div class="row rv-tools"><button id="rv-play" class="outline">${icon('play')}${t('播放所选','Play selected')}</button>
            <button id="rv-one" class="subtle">${t('回看本条','Replay clip')}</button><span class="spacer"></span><small id="rv-index"></small></div>
          <section id="rv-battle" hidden></section><small id="rv-loading" role="status"></small>
          <b id="rv-name"></b><small id="rv-info"></small>
          <small id="rv-fallback" hidden></small>
          <div id="rv-trim" class="row"><span>${icon('cut')}${t('单条重剪','Recut')}</span><div id="rv-styles" class="ae-switch"></div></div>
          <div id="rv-ranges"></div>
          <small>${t('按原片选段预览。切换重剪风格会保留击杀，转场和混音可在工作室预览。','Source ranges only. Recutting retains kills. Preview transitions and audio mixing in Studio.')}</small>
        </div>
        <div class="rv-queue">
          <button id="rv-integrity" hidden></button>
          <div class="rv-tabs row"><div class="ae-switch"><button id="rv-picked"></button><button id="rv-rest"></button></div>
            <span class="spacer"></span><button id="rv-reset" class="subtle">${t('恢复推荐','Reset picks')}</button></div>
          <div class="row rv-meta"><small id="rv-help"></small>
            <button class="subtle" id="rv-fit">${t('选满剩余时长','Fill remaining')}</button></div>
          <div id="rv-list"></div>
        </div>
      </div>
      <div class="rv-footer"><div><b id="rv-summary" aria-live="polite"></b><progress id="rv-meter" max="${data.duration*60}"></progress>
        <small id="rv-alert" role="status"></small></div>
        <label class="ae-check"><input type="checkbox" id="rv-export" ${cached.exportNow?'checked':''}>${t('同时导出 MP4','Also export MP4')}</label>
        <button class="solid" id="rv-confirm">${icon('tick')}${t('确认生成','Create project')}</button>
      </div>`;
    const list=$('rv-list'),video=$('rv-video'),note=$('rv-note');
    let chart=null,loadedClip=null,sourceSeek=null;
    const audit=window.clipIntegrity?.controls({
      rows,picked,data,cache:cached,index,
      rebuild(){render();watch(current||picked[0]);},
      jump(row,t){
        changeTab(row.selected?'picked':'rest');
        watch(row);sourceSeek?.(Math.max(0,t-2),t+2);
      }
    });
    if(audit)$('rv-integrity').hidden=false;
    function invalidate(){
      if(!cached||cached.ticket!==ticket)return;
      cached.dirty=true;
      stop();
      modal.querySelector('.rv-main').inert=true;
      $('rv-alert').textContent=t('事件已更改。请按原筛选条件重新预览，旧选段不会用于生成。','Events changed. Review again with the same filters to rebuild the cuts.');
      $('rv-confirm').textContent=t('重新预览','Review again');
      $('rv-confirm').disabled=!refresh;
    }
    function correct(event,at){
      const row=current;
      if(!row||busy)return;
      video.pause();
      if(!clips.some(c=>c.id===row.id)){
        message(t('原片已离线，请重新扫描。','Source offline. Scan your library again.'));return;
      }
      openClip(row.id,true,{event,at,changed:invalidate});
    }
    async function loadTimeline(row,session){
      if(!window.clipTimeline?.battle)return;
      const host=$('rv-battle'),status=$('rv-loading');
      host.hidden=true;
      status.textContent=t('正在读取战斗事件…','Loading combat events…');
      try{
        const result=loadedClip?.clip.id===row.id?loadedClip:await api('cuts',{id:row.id});
        if(session!==run||result.clip.id!==row.id)return;
        loadedClip=result;
        chart??=window.clipTimeline.battle(host,{correct,jumpTo:(at,end)=>sourceSeek?.(at,end)});
        const spans=row.styles?ranges(row):[];
        chart.show(result,spans,video.readyState?video.currentTime:spans[0]?.start||0);
        status.textContent='';
      }catch{
        if(session===run)status.textContent=t('战斗时间轴暂不可用，仍可预览原片。','Battle timeline unavailable. Source playback still works.');
      }
    }
    const rest=()=>rows.filter(row=>!row.selected);
    function stop(){
      run++;cancelAnimationFrame(loop);clearTimeout(conversion);
      video.onloadedmetadata=video.onerror=video.onended=video.onplay=video.onseeked=video.ontimeupdate=null;
      sourceSeek=null;
      video.pause();
    }
    function message(text){note.hidden=!text;note.textContent=text;}
    function watch(row,play=false,chain=false,piece=0){
      stop();
      current=row;details();
      const session=run;
      list.querySelectorAll('[data-row]').forEach(el=>el.classList.toggle('current',el.dataset.row===row?.id));
      if(!row){
        $('rv-battle').hidden=true;$('rv-loading').textContent='';
        video.removeAttribute('src');video.load();video.hidden=true;
        message(t('没有可预览的选段。查看未入选原因或调整筛选条件。','No cuts to preview. Check exclusions or adjust filters.'));
        return;
      }
      video.hidden=false;
      const spans=row.styles?ranges(row):[];
      let proxy=false,source=!spans.length,focus=null;
      function next(){
        if(session!==run)return;
        if(source){video.pause();return;}
        if(piece+1<spans.length){piece++;seek(true);return;}
        const following=chain?picked[picked.indexOf(row)+1]:null;
        if(following)watch(following,true,true);
        else{video.pause();video.currentTime=spans[0].start;piece=0;chain=false;indicate();}
      }
      function indicate(){
        $('rv-index').textContent=source?t('原片','Source'):(piece+1)+' / '+spans.length;
        for(const b of $('rv-ranges').children)b.setAttribute('aria-pressed',String(!source&&Number(b.dataset.piece)===piece));
      }
      function step(){
        if(session!==run||video.paused)return;
        chart?.progress(video.currentTime);
        if(!video.seeking){
          if(source&&focus?.end!=null&&video.currentTime>=focus.end){video.pause();focus=null;return;}
          if(!source&&video.currentTime>=spans[piece].end-.008){next();return;}
        }
        loop=requestAnimationFrame(step);
      }
      function seek(autoplay){
        cancelAnimationFrame(loop);
        indicate();
        video.currentTime=source?focus?.at||0:spans[piece].start;
        chart?.progress(video.currentTime);
        if(autoplay)video.play().catch(()=>{});
        if(!video.paused)loop=requestAnimationFrame(step);
      }
      sourceSeek=(at,end)=>{
        source=true;chain=false;focus={at,end};
        // A recut control can scroll the preview down. Bring the footage
        // back into view when stepping through a source event.
        const monitor=video.closest?.('.rv-monitor');
        if(monitor?.scrollTop)monitor.scrollTop=0;
        video.pause();seek(end!=null);
      };
      video.onplay=()=>{
        if(!source&&(video.currentTime<spans[piece].start||video.currentTime>=spans[piece].end))video.currentTime=spans[piece].start;
        cancelAnimationFrame(loop);loop=requestAnimationFrame(step);
      };
      video.ontimeupdate=()=>chart?.progress(video.currentTime);
      video.onseeked=()=>{
        if(session!==run||video.ended)return;
        chart?.progress(video.currentTime);
        if(source)return;
        const at=spans.findIndex(p=>p.start-.01<=video.currentTime&&video.currentTime<p.end);
        if(at>=0){piece=at;indicate();}
        else if(video.currentTime<spans[piece].start-.01)video.currentTime=spans[piece].start;
      };
      video.onended=next;
      video.onloadedmetadata=()=>{message('');seek(focus?focus.end!=null:play);};
      async function convert(){
        if(session!==run)return;
        try{
          if(proxy)throw Error();
          message(t('正在准备兼容预览…','Preparing compatible preview…'));
          const response=await api('playback',{id:row.id});
          if(session!==run)return;
          if(response.state==='ready'){proxy=true;video.src='/compatible/'+row.id;}
          else if(['paused','busy','running'].includes(response.state)){
            if(response.state==='paused')message(t('游戏运行中，已暂停转换。','Conversion paused while gaming.'));
            conversion=setTimeout(convert,1100);
          }else throw Error();
        }catch{if(session===run)message(t('无法播放，请检查原片。','Cannot play this recording.'));}
      }
      video.onerror=convert;
      message('');
      video.src='/video/'+row.id+(spans.length?'#t='+spans[piece].start:'');
      loadTimeline(row,session);
    }
    function details(){
      $('rv-one').disabled=!current;
      $('rv-trim').hidden=!current?.styles;
      $('rv-name').textContent=current?sourceLabel(index.get(current.id)):'';
      $('rv-info').textContent='';
      const note=current?planNote(current):'';
      $('rv-fallback').hidden=!note;
      $('rv-fallback').textContent=note;
      $('rv-ranges').replaceChildren();
      if(!current)return;
      const c=index.get(current.id);
      // Old library tags can include a speculative wipe. Use the reviewed badge instead.
      const tags=(c?.tags||[]).filter(k=>!current.wipePlan||!/^(团灭候选|团灭|灭队|(?:possible )?squad wipe)$/i.test(k));
      $('rv-info').textContent=[c&&gameName(c),modeName(current.feedMode||c?.matchType),c?.character,
        current.styles?killLabel(current.kills):excludedReason(current),
        c?.game==='apex'&&c.damageDelta!=null?'+'+c.damageDelta+t(' 伤害',' damage'):'',
        ...tags.slice(0,4).map(k=>t(k))].filter(Boolean).join(' · ');
      if(!current.styles)return;
      $('rv-styles').innerHTML=Object.keys(current.styles).map(s=>`<button ${current.locked?'disabled':''} data-style="${s}" aria-pressed="${s===current.style}">${styleName(s)}</button>`).join('');
      $('rv-ranges').innerHTML=ranges(current).map((p,i)=>`<button data-piece="${i}" aria-pressed="${!i}">${clock(p.start)} – ${clock(p.end)}</button>`).join('');
    }
    function render(){
      const other=rest(),chosen=tab==='picked',pool=chosen?picked:other;
      $('rv-picked').textContent=t('已选','Selected')+' '+picked.length;
      $('rv-rest').textContent=t('未入选','Excluded')+' '+other.length;
      $('rv-picked').setAttribute('aria-pressed',String(chosen));
      $('rv-rest').setAttribute('aria-pressed',String(!chosen));
      $('rv-help').textContent=chosen?t('拖动排序，取消选择不会删除原片。','Drag to reorder. Deselecting keeps the original.'):
        t('取消部分选择后可补入其他候选。','Make room to include other candidates.');
      const matches=single?[]:fit(picked,other,{...data,duration:ceiling()});
      $('rv-fit').hidden=!matches.length;
      if(matches.length){
        const n=matches.length,shorter=matches.some(({row,style})=>style!==row.style);
        $('rv-fit').textContent=shorter?t('缩短补入 '+n+' 条','Add '+n+' shorter cuts'):t('补入 '+n+' 条','Add '+n+' more');
      }
      list.innerHTML=pool.slice(0,limit).map((row,i)=>{
        const c=index.get(row.id),selectable=!!row.styles,checked=row.selected;
        const badge=[row.locked?t('已锁定','Locked'):'',planLabel(row)].filter(Boolean).join(' · ');
        const label=sourceLabel(c),meta=[c&&gameName(c),modeName(row.feedMode||c?.matchType),c?.character,
          selectable?row.kills+'K':null,selectable?clock(frames(row)/60):null,
          row.adjustment<0?t('偏好降权','Lower priority'):null].filter(Boolean);
        return `<div class="rv-row ${row===current?'current':''}" data-row="${row.id}" draggable="${checked}">
          <input aria-label="${esc(label)}" type="checkbox" ${checked?'checked':''} ${selectable&&!row.locked?'':'disabled'}>
          <button class="rv-clip" data-view ${canInspect(row)?'':'disabled'}>${poster(c)}
            <span><b title="${esc(label)}">${checked?String(i+1).padStart(2,'0')+'　':''}${esc(label)}</b>
            <small>${esc(meta.join(' · '))}</small>
            ${badge?`<strong class="rv-kill">${esc(badge)}${selectable?' · '+styleName(row.style):''}</strong>`:''}
            ${!checked?`<em>${excludedReason(row)}</em>`:''}</span></button>
          ${checked&&!single?`<div class="rv-arrows"><button data-step="-1" aria-label="${t('上移','Move up')}" ${!i?'disabled':''}>↑</button>
          <button data-step="1" aria-label="${t('下移','Move down')}" ${i===picked.length-1?'disabled':''}>↓</button></div>`:''}
          </div>`;
      }).join('')||`<p>${chosen?t('可从「未入选」添加候选。','Add candidates from Excluded.'):t('没有未入选素材','No exclusions')}</p>`;
      if(pool.length>limit)list.insertAdjacentHTML('beforeend',`<button class="outline" id="rv-more">${t('加载更多','Load more')}</button>`);
      const sum=totals(picked);
      const series=audit?.update()||0;
      const invalid=!series&&(sum.frames>ceiling()*60||sum.parts>data.maxParts);
      const few=picked.length<(single?1:2);
      $('rv-summary').textContent=[picked.length+t(' 条录像',picked.length===1?' recording':' recordings'),segmentLabel(sum.parts),killLabel(sum.kills),
        clock(sum.frames/60)+' / '+clock(ceiling())].join('  ·  ');
      $('rv-meter').max=ceiling()*60;
      $('rv-meter').value=sum.frames;
      $('rv-confirm').textContent=series?t('保存 '+series+' 集','Save '+series+' episodes'):t('确认生成','Create project');
      $('rv-export').disabled=!!series;
      $('rv-export').checked=!series&&cached.exportNow;
      $('rv-alert').textContent=series?t('分集保存为独立工程，请分别导出。','Separate projects. Export each individually.'):
        invalid?t('超出上限，请点「击杀核对」压缩空隙、延长时长或分集。','Over budget. Open Kill coverage to compress gaps, extend or split.'):
        few?(single?t('请选择一条录像。','Choose one recording.'):t('合集至少需要两条不同录像。','Select at least two recordings.')):'';
      $('rv-confirm').disabled=busy||few||invalid;
      $('rv-play').disabled=!picked.length;
    }
    function changeTab(next){tab=next;limit=pageSize;render();list.scrollTop=0;}
    $('rv-picked').onclick=()=>changeTab('picked');
    $('rv-rest').onclick=()=>changeTab('rest');
    $('rv-reset').onclick=()=>{
      const original=new Map(data.rows.map(row=>[row.id,row]));
      picked.length=0;
      cached.duration=data.duration;cached.split=false;
      for(const row of rows){
        const base=original.get(row.id);
        Object.assign(row,window.clipIntegrity?.init(base)||base,{manual:false,locked:false});
        if(row.selected)picked.push(row);
      }
      changeTab('picked');watch(picked[0]||rows.find(r=>r.styles));
    };
    $('rv-fit').onclick=()=>{
      const matches=fit(picked,rest(),{...data,duration:ceiling()});
      for(const {row,style} of matches){
        row.selected=true;row.manual=false;selectStyle(row,style);picked.push(row);
      }
      changeTab('picked');watch(matches[0]?.row||picked[0]);
    };
    $('rv-play').onclick=()=>watch(picked[0],true,true);
    $('rv-one').onclick=()=>watch(current,true);
    $('rv-styles').onclick=e=>{
      const style=e.target.closest('button')?.dataset.style;
      if(style&&!current.locked){selectStyle(current,style);render();watch(current,true);}
    };
    $('rv-ranges').onclick=e=>{
      const i=e.target.closest('button')?.dataset.piece;
      if(i!=null)watch(current,true,false,Number(i));
    };
    list.onchange=e=>{
      if(!e.target.matches('input'))return;
      const row=byId.get(e.target.closest('[data-row]').dataset.row);
      row.selected=e.target.checked;row.manual=!row.selected;
      if(row.selected)picked.push(row);else picked.splice(picked.indexOf(row),1);
      render();watch(row.selected?row:picked[0]||row);
    };
    list.onclick=e=>{
      if(e.target.id==='rv-more'){limit+=pageSize;render();return;}
      const button=e.target.closest('button');
      if(!button)return;
      const row=byId.get(button.closest('[data-row]').dataset.row);
      if(button.hasAttribute('data-view'))watch(row,true);
      if(button.dataset.step){
        const i=picked.indexOf(row);
        move(picked,i,i+Number(button.dataset.step));render();
        list.querySelector('[data-row="'+row.id+'"]')?.scrollIntoView({block:'nearest'});
      }
    };
    list.ondragstart=e=>{
      const item=e.target.closest('[data-row]');
      if(!item||tab!=='picked'){e.preventDefault();return;}
      drag=item.dataset.row;e.dataTransfer.setData('text/plain',drag);e.dataTransfer.effectAllowed='move';
    };
    list.ondragover=e=>{if(drag)e.preventDefault();};
    list.ondrop=e=>{
      e.preventDefault();
      const target=e.target.closest('[data-row]');
      if(drag&&target){move(picked,picked.indexOf(byId.get(drag)),picked.indexOf(byId.get(target.dataset.row)));render();}
      drag='';
    };
    list.ondragend=()=>{drag='';};
    $('rv-export').onchange=e=>{cached.exportNow=e.target.checked;};
    $('rv-confirm').onclick=async()=>{
      if(busy)return;
      if(cached?.dirty){
        if(!refresh)return;
        modal.close();
        return refresh();
      }
      busy=true;stop();
      modal.querySelector('.rv-main').inert=true;
      $('rv-confirm').disabled=true;
      try{
        const choices=request(picked);
        const items=cached.split||ceiling()!==data.duration?
          {choices,duration:ceiling(),split:!!cached.split}:choices;
        const project=await send({action:'confirm',ticket,items,export:!cached.split&&cached.exportNow});
        cached=null;
        if(modal.open&&modal.contains(list))modal.close();
        saved(project);
      }catch(e){
        if(modal.open&&modal.contains(list)){
          modal.querySelector('.rv-main').inert=false;
          busy=false;render();$('rv-alert').textContent=e.message;
        }
      }
    };
    modal.addEventListener('close',()=>{stop();chart?.destroy();loadedClip=null;},{once:true});
    render();modal.showModal();
    if(cached.dirty)invalidate();else watch(current);
  }

  async function history({modal,index,header,send,poster}){
    const response=await send({action:'usage'});
    if(modal.open)return;
    let items=response.items,limit=pageSize;
    modal.className='ae-history';
    modal.innerHTML=header(t('已用素材','Used clips'))+`<div class="ae-inner">
      <p>${t('仅记录成功导出的素材。忘记记录后可再次入选，不会删除原片或作品。','Only successful exports count. Forget a clip to include it again. Files and projects stay intact.')}</p>
      <div id="rv-history"></div><div class="row"><span id="rv-count"></span><span class="spacer"></span>
      <button class="outline" id="rv-clear">${t('清空记录','Clear history')}</button></div></div>`;
    const list=$('rv-history');
    function render(){
      $('rv-count').textContent=items.length+t(' 条记录',' records');
      $('rv-clear').disabled=!items.length;
      list.innerHTML=items.slice(0,limit).map(p=>{
        const c=index.get(p.id),same=c&&c.size===p.size&&c.mtime===p.mtime;
        return `<div class="rv-row">${same?poster(c):icon('film')}<span><b>${esc(sourceLabel(same?c:null))}</b>
          <small>${esc(new Date(p.usedAt*1000).toLocaleString())}</small></span>
          <button class="subtle" data-forget="${p.id}">${t('忘记','Forget')}</button></div>`;
      }).join('')||`<p>${t('还没有使用记录。','No export history yet.')}</p>`;
      if(limit<items.length)list.insertAdjacentHTML('beforeend',`<button id="rv-more" class="outline">${t('加载更多','Load more')}</button>`);
    }
    list.onclick=async e=>{
      if(e.target.id==='rv-more'){limit+=pageSize;render();return;}
      const id=e.target.dataset.forget;
      if(!id)return;
      try{
        await send({action:'forget-used',id});items=items.filter(item=>item.id!==id);
        if(modal.contains(list))render();
      }catch(e){handle(e);}
    };
    $('rv-clear').onclick=e=>{
      const button=e.currentTarget;
      button.textContent=t('确认清空记录','Confirm clear');
      button.onclick=async()=>{
        try{await send({action:'clear-used'});items=[];if(modal.contains(list))render();}
        catch(e){handle(e);}
      };
    };
    render();modal.showModal();
  }
  window.editReview={show,history};
})();
