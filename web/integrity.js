'use strict';

(() => {
  // Marker position in the source, never the reel's output timestamp, is
  // authoritative. Two successes at the same tick are independent credits.
  const spans=row=>row.styles?.[row.style]||[];
  const length=ranges=>ranges.reduce((n,p)=>n+Math.round((p.end-p.start)*60),0);
  const covered=(marks,ranges)=>{
    let kept=0,repeated=0;
    for(const at of marks){
      let n=0;
      for(const p of ranges)if(p.start<=at&&at<p.end)n++;
      if(n){kept++;repeated+=n-1;}
    }
    return {kept,repeated};
  };
  function audit(rows){
    let total=0,kept=0,repeated=0,protectedCount=0,sources=0;
    for(const row of rows){
      if(!row.marks?.length)continue;
      sources++;total+=row.marks.length;
      if(!row.styles)protectedCount+=row.marks.length;
      if(!row.selected)continue;
      const stats=covered(row.marks,spans(row));
      kept+=stats.kept;repeated+=stats.repeated;
    }
    return {sources,total,kept,missed:total-kept,repeated,protectedCount};
  }
  function init(row){
    if(!row.recovery)return {...row};
    const styles={...row.styles,...row.recovery};
    const copy={...row,styles,style:row.style||'complete'};
    copy.kills=covered(row.marks,spans(copy)).kept;
    return copy;
  }
  function choose(row,style){
    if(!row.styles?.[style])return;
    row.style=style;
    if(row.marks)row.kills=covered(row.marks,spans(row)).kept;
  }
  function improve(row,restore){
    if(!row.styles||row.locked)return;
    let best=row.style,target=row.kills,cost=length(spans(row));
    const required=row.marks.filter(t=>spans(row).some(p=>p.start<=t&&t<p.end));
    for(const [style,parts] of Object.entries(row.styles)){
      const n=covered(row.marks,parts).kept,frames=length(parts);
      if(covered(required,parts).kept!==required.length)continue;
      if((restore&&n>target)||(!restore&&n===target&&frames<cost)){
        best=style;target=n;cost=frames;
      }
    }
    choose(row,best);
  }
  function include(row,picked,lock=false){
    if(!row.styles)return;
    if(!row.selected){row.selected=true;picked.push(row);}
    improve(row,true);
    if(lock)row.locked=true;
  }
  function episodes(rows,seconds,limit){
    // Match the server's greedy split. A source belongs to exactly one
    // episode and its protected action is never divided between projects.
    const groups=[];
    let group=null;
    if(rows.length>720)return [];
    for(const row of rows){
      const frames=length(spans(row)),parts=spans(row).length;
      if(frames>seconds*60||parts>limit)return [];
      if(!group||group.frames+frames>seconds*60||group.parts+parts>limit){
        if(groups.length===20)return [];
        group={frames:0,parts:0,count:0,kills:0};
        groups.push(group);
      }
      group.frames+=frames;group.parts+=parts;group.count++;group.kills+=row.kills;
    }
    return groups;
  }
  const extend=frames=>Math.ceil(frames/3600)*60;
  function sources(parts){
    const lookup=new Map();
    parts.forEach((part,index)=>{
      if(!lookup.has(part.id))lookup.set(part.id,{id:part.id,title:part.title,marks:[],
        styles:{track:[]},style:'track',selected:true});
      const item=lookup.get(part.id);
      if(part.killMarks)item.marks=part.killMarks;
      item.styles.track.push({...part,index});
    });
    return [...lookup.values()];
  }
  if(typeof module==='object'){
    module.exports={init,choose,audit,covered,episodes,improve,include,sources,extend};
    return;
  }

  const percent=v=>v.total?Math.floor(1000*v.kept/v.total)/10+'%':'—';
  const stamp=n=>Math.floor(Math.round(n*100)/6000)+':'+((Math.round(n*100)%6000)/100).toFixed(2).padStart(5,'0');
  const minute=n=>n>=60?n/60+t(' 分钟',' min'):n+t(' 秒',' s');
  const reason=row=>row.mapProtected?t('地图遮挡，保留原片','Map obscured the fight'):
    !row.styles?t('无法安全截取','No safe cut'):
    row.manual?t('手动排除','Manually excluded'):
    row.reason==='kills'&&!row.selected?t('单回合未达门槛，可跨回合补齐','Combine rounds to meet the minimum'):
    row.selected?t('当前选段未覆盖','Outside the cuts'):t('时长或段数限制','Time or segment limit');
  const stat=(caption,n,active=false)=>`<span><b ${active?'class="iv-warn"':''}>${n}</b>${caption}</span>`;
  function metrics(v){
    return `<div class="iv-stats">
      ${stat(t('录像','Clips'),v.sources)}
      ${stat(t('确认击杀','Confirmed'),v.total)}
      ${stat(t('保留','Kept'),v.kept)}
      ${stat(t('未覆盖','Missing'),v.missed,v.missed)}
      ${stat(t('重复播放','Replays'),v.repeated,v.repeated)}
      ${stat(t('覆盖率','Coverage'),percent(v))}
      </div><progress value="${v.kept}" max="${Math.max(1,v.total)}"></progress>`;
  }
  function inspect({rows,title,jump,tools,apply}){
    const panel=document.createElement('dialog');
    panel.className='iv-modal';
    panel.setAttribute('aria-labelledby','iv-title');
    const review=!!tools,stats=audit(rows);
    let page=0,view=stats.missed?'missing':stats.repeated?'repeat':'all';
    panel.innerHTML=`<div class="dialog-head"><b id="iv-title">${t('击杀完整性检查','Kill coverage')}</b>
      <button class="square" data-do="close" aria-label="${t('关闭','Close')}">${icon('x')}</button></div>
      <div class="iv-body"><div id="iv-stats"></div>
      <p>${review?t('按通过筛选并去重的原片统计，包括未入选和安全保留的录像。仅核对已确认的击杀。','Includes filtered, unique recordings, even when excluded or protected. Only confirmed source kills count.'):
        t('核对主轨仍在使用的原片。点击时间回看，慢动作和转场按成片时间定位。重复播放只算一次击杀。','Checks sources currently on the main track. Click to seek through speed changes and transitions. Replays count as one kill.')}</p>
      <div id="iv-tools"></div>
      <div class="iv-tabs"><button data-tab="missing">${t('未覆盖','Missing')}</button>
        <button data-tab="repeat">${t('重复播放','Replays')}</button>
        <button data-tab="all">${t('全部击杀','All kills')}</button>
        <span class="spacer"></span><small id="iv-count"></small></div>
      <div id="iv-list"></div>
      <div class="iv-pagination"><button data-do="prev">‹ ${t('上一页','Previous')}</button>
        <button data-do="next">${t('下一页','Next')} ›</button></div>
      </div>`;
    document.body.append(panel);
    const el=id=>panel.querySelector(id);
    const toggle=(key,value)=>el('[data-do="'+key+'"]').disabled=value;
    function paint(){
      const v=audit(rows);
      el('#iv-stats').innerHTML=metrics(v);
      if(tools)el('#iv-tools').innerHTML=tools(v);
      for(const b of panel.querySelectorAll('[data-tab]'))b.setAttribute('aria-pressed',String(b.dataset.tab===view));
      const matches=[];
      rows.forEach((row,i)=>{
        if(!row.marks?.length)return;
        const {kept,repeated}=covered(row.marks,row.selected?spans(row):[]);
        if(view==='all'||(view==='missing'?kept<row.marks.length:repeated>0))matches.push({row,i,kept});
      });
      page=Math.min(page,Math.max(0,Math.ceil(matches.length/16)-1));
      el('#iv-count').textContent=matches.length?(page+1)+' / '+Math.ceil(matches.length/16):'';
      toggle('prev',!page);toggle('next',16*(page+1)>=matches.length);
      el('.iv-pagination').hidden=matches.length<=16;
      el('#iv-list').innerHTML=matches.slice(page*16,page*16+16).map(({row,i,kept})=>{
        const ranges=row.selected?spans(row):[];
        const times=row.marks.map((at,j)=>{
          const hits=ranges.filter(p=>p.start<=at&&at<p.end);
          if((view==='missing'&&hits.length)||(view==='repeat'&&hits.length<=1))return '';
          return (hits.length?hits:[null]).map((part,k)=>`<button class="iv-hit ${!part?'miss':hits.length>1?'again':''}"
            data-time="${j}" data-clip="${i}" data-range="${part?ranges.indexOf(part):-1}"
            title="${t('原片时间','Source time')} · ${at.toFixed(3)}s">
            ${!part?'−':hits.length>1?'↻'+(k+1):'✓'} ${stamp(at)}</button>`).join('');
        }).join('');
        return `<div class="iv-line"><div class="row"><b>${esc(title(row))}</b><span>${kept}/${row.marks.length}</span>
          ${review&&row.styles?`<button data-do="pin" data-clip="${i}" aria-pressed="${!!row.locked}">${row.locked?t('已锁定','Locked'):t('锁定保留','Pin')}</button>`:''}</div>
          <div class="iv-times">${times}</div>
          ${kept<row.marks.length?`<div class="row"><small>${review?reason(row):t('当前主轨未覆盖，点击时间查看原片。','Outside the main track. Click a time to see the source.')}</small>
            ${review&&row.styles&&!row.locked&&(!row.selected||row.recovery?.complete&&row.style!=='complete')?
             `<button data-do="include" data-clip="${i}">＋ ${t('补回本条','Restore clip')}</button>`:''}</div>`:''}</div>`;
      }).join('')||`<div class="iv-empty">${view==='missing'?t('已覆盖全部可核对击杀','All confirmed kills covered'):view==='repeat'?t('没有重复播放','No replays'):t('暂无已确认的击杀','No confirmed kills')}</div>`;
    }
    panel.onclick=e=>{
      const b=e.target.closest('button');
      if(!b||b.disabled)return;
      const d=b.dataset,row=rows[Number(d.clip)];
      if(d.do==='close'){panel.close();return;}
      if(d.tab){view=d.tab;page=0;}
      else if(d.do==='prev')page--;
      else if(d.do==='next')page++;
      else if(d.time!=null){
        const at=row.marks[Number(d.time)],part=spans(row)[Number(d.range)];
        panel.close();
        jump(row,at,part);return;
      }else if(apply)apply(d.do,row);
      paint();
    };
    panel.onclose=()=>panel.remove();
    paint();panel.showModal();
  }
  function studio(parts,seek){
    const host=$('mixSummary');
    if(!host)return;
    let button=$('mixCoverage');
    if(!button){
      button=document.createElement('button');
      button.id='mixCoverage';button.className='subtle';
      host.after(button);
    }
    button.hidden=!parts.length;
    if(!parts.length)return;
    const rows=sources(parts),stats=audit(rows);
    button.textContent=t('击杀核对 ','Kills ')+stats.kept+'/'+stats.total+(stats.repeated?' ↻'+stats.repeated:'');
    button.title=t('击杀完整性检查','Check kill coverage');
    button.onclick=()=>inspect({rows,title:row=>row.title,jump(row,at,part){
      if(part)seek(part.index,part.offset+(at-part.start)/(part.speed||1));
      else {
        if(!clips.some(c=>c.id===row.id))return;
        openClip(row.id,true);
        window.clipTimeline?.seek(at);
      }
    }});
  }

  function controls({rows,picked,data,cache,index,rebuild,jump}){
    cache.duration??=data.duration;
    const status=()=>{
      let frames=0,count=0,largest=0;
      for(const row of picked){
        const secs=length(spans(row));
        frames+=secs;count+=spans(row).length;largest=Math.max(largest,secs);
      }
      const groups=episodes(picked,cache.duration,data.maxParts);
      const over=frames>cache.duration*60||count>data.maxParts;
      const splitting=over&&groups.length>1&&data.mode==='recent';
      if(!splitting)cache.split=false;
      return {frames,count,over,groups,splitting,largest};
    };
    const tools=v=>{
      const {frames,count,groups,splitting,over,largest}=status();
      const duration=extend(frames);
      const needed=duration<=900&&count<=data.maxParts?duration:extend(largest);
      const allowed=over&&needed>cache.duration&&needed<=900;
      const series=cache.split?`<div class="iv-series">${groups.map((g,i)=>`<span>${t('第 ','Ep. ')}${i+1}${t(' 集','')} · ${stamp(g.frames/60)} · ${g.kills}K</span>`).join('')}</div>`:'';
      const canRestore=rows.some(r=>!r.manual&&!r.locked&&r.styles&&(!r.selected||
        (r.recovery?.complete&&covered(r.marks,r.recovery.complete).kept>r.kills)));
      return `<div class="iv-options">
        <button data-do="all" ${canRestore?'':'disabled'}>${t('一键补回','Restore missing')}</button>
        <button data-do="compress" ${picked.length?'':'disabled'}>${t('压缩空隙','Compress gaps')}</button>
        ${allowed?`<button data-do="extend">${t('延长至 ','Extend to ')+minute(needed)}</button>`:''}
        ${splitting?`<button data-do="split" aria-pressed="${!!cache.split}">${cache.split?t('取消分集','Cancel split'):t('拆成 '+groups.length+' 集','Split into '+groups.length+' episodes')}</button>`:''}
        <span class="spacer"></span><b class="${over&&!cache.split?'iv-warn':''}">${stamp(frames/60)} / ${stamp(cache.duration)}</b></div>
        ${series}
        <p>${cache.split?t('按录像顺序分集，不拆散同一原片。确认后保存为独立工程，需分别导出。','Episodes keep each recording together. Confirm to save separate projects and export each individually.'):
          over?t('超出上限。可先压缩空隙，或调整时长、分集和选片。每集最多 15 分钟、180 段。','Over budget. Compress gaps, extend, split or adjust picks. Up to 15 minutes and 180 cuts per episode.'):
          t('一键补回跳过手动排除和无法安全剪辑的片段。锁定后不参与压缩。','Restore skips manual exclusions and unsafe cuts. Locked clips keep their timing.')}</p>`;
    };
    function apply(action,row){
      if(action==='extend'){
        const {frames,count,largest}=status();
        cache.duration=extend(extend(frames)<=900&&count<=data.maxParts?frames:largest);
      }
      if(action==='split')cache.split=!cache.split;
      if(action==='compress')picked.forEach(r=>improve(r,false));
      if(action==='all')for(const item of rows)if(item.styles&&!item.manual)include(item,picked);
      if(action==='pin'||action==='include'){
        if(row.locked)row.locked=false;
        else{row.manual=false;include(row,picked,action==='pin');}
      }
      rebuild();
    }
    const button=$('rv-integrity');
    button.onclick=()=>inspect({rows,title:r=>index.get(r.id)?.title||t('素材已离线','Offline'),jump,tools,apply});
    return {update(){
      const v=audit(rows),{groups}=status();
      button.textContent=t('击杀核对 ','Kill coverage ')+v.kept+'/'+v.total+' · '+percent(v)+
        (v.missed?t('　未覆盖 ',' · Missing ')+v.missed:'')+'  ›';
      return cache.split?groups.length:0;
    }};
  }
  window.clipIntegrity={controls,studio,init,choose};
})();
