'use strict';

// All charts and the recap use the already-loaded library. Never read media to count it.
(() => {
  const hub=$('hub'), library=$('libraryPage'), tabs=$('hubTabs'), entry=$('hubOpen');
  const today=new Date(), dayKey=d=>`${d.getFullYear()}-${two(d.getMonth()+1)}-${two(d.getDate())}`;
  const filters={period:'all',game:'all',source:'all',favorites:false,year:null,
    from:dayKey(new Date(today.getFullYear(),today.getMonth(),today.getDate()-29)),to:dayKey(today)};
  let annual=false, recapYear=null, metric='clips', board='characters', data=null, selections=[], scroll=0;
  const lang=()=>document.documentElement.lang;
  const scopeName=()=>annual?t('年度回顾'):t('游戏统计');
  const countText=n=>t(num(n)+' 条',num(n)+(n===1?' clip':' clips'));
  const niceDate=s=>s?new Date(s+'T12:00:00').toLocaleDateString(lang(),{year:'numeric',month:'short',day:'numeric'}):'—';
  const spanText=(a,b)=>a===b?niceDate(a):`${niceDate(a)} – ${niceDate(b)}`;
  const gameLabel=k=>k==='r6'?'R6 Siege':k==='apex'?'Apex Legends':t('全部游戏');
  function choice(key,options,current,label) {
    return `<select id="hub-${key}" data-select="${key}" aria-label="${esc(label)}">${options.map(([v,s])=>
      `<option value="${esc(v)}" ${String(v)===String(current)?'selected':''}>${esc(s)}</option>`).join('')}</select>`;
  }
  function selectRows(rows,name) {
    const i=selections.push({rows,name})-1;
    return `data-pick="${i}"${rows.length?'':' disabled'}`;
  }
  function pick(i) {
    const set=selections[Number(i)];
    if(!set?.rows.length)return;
    scroll=window.scrollY;
    $('hubReturn').querySelector('span').textContent=[scopeName(),set.name].join(' · ');
    navigate('all',new Set(set.rows.map(c=>c.id)));
  }
  const barToggle=(key,items,active)=>`<div class="hub-toggle">${items.map(([val,text])=>
    `<button data-${key}="${val}" aria-pressed="${val===active}">${esc(text)}</button>`).join('')}</div>`;
  const yearSelect=(value)=>choice('year',(data.years.length?data.years:[today.getFullYear()]).map(y=>[y,y]),value,t('录制年份','Recording year'));
  function toolbar(){
    const f=filters;
    const scope=annual?yearSelect(recapYear):`
      ${barToggle('game', [['all',t('全部游戏')],['apex','Apex'],['r6','R6']],f.game)}
      ${choice('period',[['all',t('全部时间','All time')],['7d',t('近 7 天','Last 7 days')],['30d',t('近 30 天','Last 30 days')],['90d',t('近 90 天','Last 90 days')],['year',t('按年份','By year')],['custom',t('自定义日期','Custom dates')]], f.period,t('日期范围','Date range'))}
      ${f.period==='year'?yearSelect(f.year):''}
      ${choice('source',['all','Medal','Outplayed','NVIDIA','本地'].map(s=>[s,s==='all'?t('全部来源'):t(s)]),f.source,t('录制来源'))}
      <label class="hub-fav"><input type="checkbox" id="hubFav" ${f.favorites?'checked':''}>${t('仅收藏','Favorites only')}</label>`;
    const custom=!annual&&f.period==='custom';
    return `<div class="hub-heading">
      <div><h2>${annual?t('年度回顾'):t('数据中心')}</h2>
      <p>${annual?t('按录制年份回看你的本地高光。','A look back through your local highlights.'):t('点击指标或图表，回看对应的录像。','Select a metric or chart to see the recordings behind it.')}</p></div>
      <div class="hub-actions"><button class="outline" id="hubTheme">${icon('palette')}${t('自定义主题','Themes')}</button>
      <button class="outline" id="hubExit">${icon('library')}${t('返回片段库','Library')}</button></div></div>
      <div class="hub-controls">${scope}
        <button class="subtle" id="hubView" ${selectRows(data.rows,spanText(data.from,data.to))}>${t('查看片段','View clips')} ${icon('right')}</button>
      </div>
      ${custom?`<form id="hubRange">
        <input id="hubFrom" type="date" value="${f.from}" min="1000-01-01" max="9999-12-31" aria-label="${t('开始日期','Start date')}" required>
        <span>–</span><input id="hubTo" type="date" value="${f.to}" min="1000-01-01" max="9999-12-31" aria-label="${t('结束日期','End date')}" required>
        <button class="outline" type="submit">${t('应用','Apply')}</button></form>`:''}`;
  }
  function overview(){
    const d=data.totals, prev=data.previous;
    const diff=(k)=>{
      if(!prev || (k==='kills'&&(!d.knownKills || !prev.knownKills)))return '';
      const delta=d[k]-prev[k];
      const value=k==='seconds'?time(Math.round(Math.abs(delta))):num(Math.abs(delta));
      const sign=delta>0?'+':delta<0?'−':'';
      return `<span class="hub-diff" title="${t('与上一周期相比','Change from previous period')}">${t('较上期 ','vs prior ')}${sign}${value}</span>`;
    };
    const stat=(key,symbol,name,value,caption,rows)=>`<button class="hub-panel hub-kpi" ${selectRows(rows,name)}>
      <span>${icon(symbol)}${name}</span><strong>${value}</strong><small>${caption}</small>${diff(key)}</button>`;
    return `<div class="hub-kpis">
      ${stat('clips','film',t('录制片段','Clips'),num(d.clips),t(`${num(d.activeDays)} 天有录制`,d.activeDays===1?'1 active day':`${num(d.activeDays)} active days`),data.rows)}
      ${stat('kills','target',t('已记录击杀','Recorded kills'),d.knownKills?num(d.kills):'—',t(`${num(d.knownKills)} 条有击杀数`,d.knownKills===1?'1 clip with a count':`${num(d.knownKills)} clips with counts`),data.rows.filter(c=>Number.isInteger(c.kills)))}
      ${stat('favorites','heart',t('我的收藏'),num(d.favorites),t(`占片段 ${Math.round(100*d.favorites/d.clips)}%`,`${Math.round(100*d.favorites/d.clips)}% of clips`),data.rows.filter(c=>c.favorite))}
      ${stat('seconds','clock',t('录制时长','Recorded time'),d.seconds>=3600?`${num(Number((d.seconds/3600).toFixed(1)))} <em>h</em>`:time(d.seconds),size(d.bytes),data.rows)}
    </div>`;
  }
  function mix(){
    const d=data.totals;
    const pct=Math.round(100*d.apex/d.clips);
    const line=(k,v)=>`<button ${selectRows(data.rows.filter(c=>c.game===k),gameLabel(k))}>
      <i class="hub-key ${k}"></i>${gameLabel(k)}<strong>${num(d[k])}</strong><small>${v}%</small></button>`;
    return `<div class="hub-panel hub-mix"><h3>${t('游戏分布','By game')}</h3>
      <div class="hub-ring" style="--angle:${d.apex/d.clips*360}deg"><div><strong>${num(d.clips)}</strong><small>${t('片段','Clips')}</small></div></div>
      <div>${line('apex',pct)}${line('r6',100-pct)}</div></div>`;
  }
  function chart(){
    const list=data.trend;
    const byKills=metric==='kills', total=data.totals;
    const name=byKills?t('已记录击杀','Recorded kills'):t('录制片段','Clips');
    const peak=list.reduce((m,b)=>Math.max(m,b[metric]),0);
    const unit=10**Math.floor(Math.log10(peak||1));
    const step=Math.max(1,Math.ceil(peak/(4*unit)*10)*unit/10);
    const top=4*Math.ceil(step);
    const stride=Math.ceil(list.length/(window.innerWidth<680?4:8));
    const columns=list.map((b,i)=>{
      const value=b[metric], rows=byKills?b.rows.filter(c=>Number.isInteger(c.kills)):b.rows;
      const apex=byKills?rows.reduce((n,c)=>n+(c.game==='apex'?c.kills:0),0):b.apex;
      const label=spanText(b.from,b.to), amount=byKills&&!b.knownKills?'—':num(value);
      const tooltip=`${label} · ${name} ${amount}`;
      return `<button class="hub-col" aria-label="${esc(tooltip)}" data-readout="${esc(tooltip)}" ${selectRows(rows,label+' · '+name)}>
        <span class="hub-stack" style="height:${100*value/top}%">
          <i style="height:${value?100*apex/value:0}%"></i></span>
        <small>${i%stride===0?esc(b.label):''}</small></button>`;
    }).join('');
    return `<div class="hub-panel hub-plot">
      <div class="hub-plot-top"><h3>${t('录制趋势','Recording trend')}</h3>
      ${barToggle('metric',[['clips',t('片段','Clips')],['kills',t('击杀','Kills')]],metric)}</div>
      <div class="hub-readout" id="hubReadout">${spanText(data.from,data.to)}</div>
      ${list.length&&(!byKills||total.knownKills)?`<div class="hub-axis">
      ${[0,1,2,3,4].map(i=>`<div style="bottom:${i*25}%"><span>${num(i*top/4)}</span></div>`).join('')}
      <div class="hub-bars">${columns}</div></div>`:`<div class="hub-placeholder">${t('当前范围没有可用数据','No data for this metric')}</div>`}
      <div class="hub-legend"><i class="hub-key apex"></i>Apex Legends<i class="hub-key r6"></i>R6 Siege</div>
    </div>`;
  }

  const boardOptions=()=>[
    ['characters',t('角色 / 干员','Characters')],['maps',t('地图','Maps')],['weapons',t('武器','Weapons')],
    ['tags',t('战斗标签','Combat tags')],['ranks',t('Apex 段位','Apex ranks')],['sources',t('录制来源')]
  ].filter(([key])=>key!=='ranks'||annual||filters.game!=='r6');
  function ranks(){
    const items=data.boards[board];
    const caption=board==='weapons'?t('按武器在片段中出现的次数统计，每条只计一次。','Each weapon counts once per clip where it appeared.'):
      t('按片段数排行，点击查看相关录像。','Ranked by clip count. Select a row to view clips.');
    const bars=items.slice(0,6).map((s,i)=>{
      const label=['characters','maps','weapons'].includes(board)?s.name:t(s.name);
      return `<button class="hub-rank" ${selectRows(s.rows,label)} title="${esc(label)}">
        <small>${two(i+1)}</small>${s.game?badge(s):''}<span>${esc(label)}</span>
        <div><i style="width:${100*s.count/items[0].count}%"></i></div><b>${num(s.count)}</b></button>`;
    }).join('');
    return `<div class="hub-panel hub-rankings">
      <div class="hub-plot-top"><h3>${t('片段排行','Most recorded')}</h3>
        ${choice('board',boardOptions(),board,t('排行类型','Ranking category'))}</div>
      <p>${caption}</p>${bars||`<div class="hub-placeholder">${t('这个分类还没有标注。可在播放器中分析或添加。','No labels here yet. Analyze or tag a clip in the player.')}</div>`}</div>`;
  }
  function records(){
    const d=data.totals;
    const stats=[
      [t('单片最高击杀','Most kills in a clip'),d.maxKills,data.bestKill],
      [t('最高高光评分','Best highlight score'),data.bestScore?.rating,data.bestScore]
    ];
    if(d.apex)stats.push([t('Apex 片段最高伤害','Most damage in an Apex clip'),d.maxDamage,data.bestDamage]);
    const best=stats.map(([title,value,clip])=>`<button class="hub-record" ${value==null?'disabled':`data-play="${esc(clip.id)}"`}>
      <span>${title}</span><strong>${value==null?'—':num(value)}</strong>${icon('play')}</button>`).join('');
    const tags=(k,choices)=>{
      const parts=choices.map(([name,pattern])=>{
        const matches=data.boards.tags.filter(tag=>pattern.test(tag.name)).flatMap(tag=>tag.rows);
        const rows=[...new Set(matches.filter(c=>c.game===k))];
        return `<button ${selectRows(rows,gameLabel(k)+' · '+name)}>${name}<b>${num(rows.length)}</b></button>`;
      });
      return `<div class="hub-cues">${badge({game:k})}${parts.join('')}</div>`;
    };
    return `<div class="hub-panel hub-records"><h3>${t('高光记录','Highlights')}</h3>
      <p>${t('点击最高记录直接播放，下方标签按片段数统计。','Play a record or browse clips by combat tag.')}</p>
      ${best}
      ${d.apex?tags('apex',[[t('贴脸秒人'),/^(贴脸秒人|close range)$/i],[t('残血反杀'),/^(残血反杀|low-health clutch)$/i],[t('团灭候选'),/^(团灭候选|团灭|squad wipe)$/i]]):''}
      ${d.r6?tags('r6',[[t('爆头'),/^(爆头|headshot)$/i],[t('翻盘','Clutch'),/^1v[1-5] (翻盘|clutch)$/i],[t('ACE 候选'),/^ace( 候选)?$/i]]):''}
      </div>`;
  }
  function watch(){
    return `<div class="hub-panel hub-watch">
      <div class="hub-plot-top"><h3>${t('高光回放')}</h3>
        <button id="hubMix" class="subtle" ${data.top.length?'':'disabled'}>${icon('film')}${t('用这些片段制作合集','Make a montage')}</button></div>
      <p>${data.top.length?t('优先展示片段内多杀。击杀相同时，Apex 再比较新增伤害。','Most in-clip kills first. Apex ties use damage gained during the clip.'):t('没有可确认的击杀，请分析画面或在时间轴上标记击杀。','No confirmed kills. Analyze footage or mark a kill on the timeline.')}</p>
      <div class="hub-reels">${data.top.map(c=>`<button data-play="${esc(c.id)}">
        <div><img alt="" src="${imageUrl(c,'thumb')}" loading="lazy">${badge(c)}
        <small>${time(c.duration)}</small>${icon('play')}</div>
        <b title="${esc(c.title)}">${esc(c.title)}</b>
        <span>${esc(clipStats(c))}</span>
      </button>`).join('')}</div></div>`;
  }
  function heatmap(){
    const day=new Date(recapYear,0,1,12), peak=data.days[data.peakDay].length;
    const offset=(day.getDay()+6)%7;
    const months=[], cells=[];
    let i=offset;
    // Calendar columns start on Mondays, including a partial first week.
    while(day.getFullYear()===recapYear){
      const key=dayKey(day), rows=data.days[key]||[], col=Math.floor(i/7)+1;
      const tip=niceDate(key)+' · '+countText(rows.length);
      if(day.getDate()===1)months.push(`<span style="grid-column:${col};grid-row:1">${day.toLocaleDateString(lang(),{month:'short'})}</span>`);
      const grade=rows.length?Math.ceil(4*Math.sqrt(rows.length/peak)):0;
      const style=`grid-column:${col};grid-row:${2+i%7}`;
      cells.push(rows.length?`<button ${selectRows(rows,niceDate(key))} style="${style}" class="heat${grade}" aria-label="${esc(tip)}" title="${esc(tip)}"></button>`:
        `<i style="${style}" title="${esc(tip)}"></i>`);
      day.setDate(day.getDate()+1);i++;
    }
    return `<div class="hub-panel hub-activity"><div class="hub-plot-top"><h3>${t('录制日历','Recording calendar')}</h3>
      <small>${t('少','Less')}<i></i><i class="heat1"></i><i class="heat2"></i><i class="heat3"></i><i class="heat4"></i>${t('多','More')}</small></div>
      <div class="hub-heat-scroll"><div class="hub-heat" style="--weeks:${Math.ceil(i/7)}">${months.join('')}${cells.join('')}</div></div></div>`;
  }
  function recap(){
    const d=data.totals, day=data.peakDay;
    const named=entry=>entry?entry.name+' · '+(entry.game==='apex'?'Apex':'R6'):'';
    const facts=[
      [t('最活跃的一天','Busiest day'),niceDate(day),data.days[day]],
      [t('最常录制的角色','Most recorded character'),named(data.boards.characters[0]),data.boards.characters[0]?.rows],
      [t('最常录制的地图','Most recorded map'),named(data.boards.maps[0]),data.boards.maps[0]?.rows],
      [t('最常见的战斗标签','Top combat tag'),t(data.boards.tags[0]?.name||''),data.boards.tags[0]?.rows]
    ];
    return `<div class="hub-panel hub-recap">
      <div class="hub-story"><div class="hub-bigyear">${recapYear}</div>
        <h3>${t(`这一年，你在 ${num(d.activeDays)} 天里留下了 ${num(d.clips)} 条高光。`,
          `${num(d.clips)} highlight${d.clips===1?'':'s'} across ${num(d.activeDays)} active day${d.activeDays===1?'':'s'}.`)}</h3>
        ${facts.filter(([,v])=>v).map(([label,value,rows])=>`<button ${selectRows(rows,String(value))}>
          <small>${label}</small><b title="${esc(value)}">${esc(value)}</b><span>${countText(rows.length)}</span>${icon('right')}</button>`).join('')}
        <div class="hub-share"><button class="solid" id="saveRecap">${icon('download')}${t('保存年度回顾图','Save recap image')}</button>
          <button class="subtle" id="reportFolder">${icon('folder')}${t('导出文件夹')}</button></div>
        <p id="reportHint" role="status">${t('预览只含汇总数据，保存为本机 PNG。','The preview contains summary stats only. Saved locally as PNG.')}</p>
      </div><div id="posterBox"></div></div>`;
  }
  function footnote(){
    const d=data.totals;
    const duplicate=data.duplicates?t(`已合并 ${num(data.duplicates)} 个相同副本。`,`Excluded ${num(data.duplicates)} identical copies. `):'';
    return `<div class="hub-note">
      <div>${icon('layers')}${t(`${num(d.analyzed)} 条已分析 · ${num(d.scored)} 条有评分`,`${num(d.analyzed)} analyzed · ${num(d.scored)} scored`)}
      <button class="subtle" id="hubAnalysis">${t('画面分析')}${icon('right')}</button></div>
      <p>${esc(duplicate)}${t('按本地录制日期统计。总击杀只计已知数值，重叠录像可能重复计数。高光回放只计有时间标记的击杀。Apex 伤害取片段内稳定读数的差值，无法确认时留空。','Totals use known kills and local dates. Overlapping clips may count the same kill twice. Featured clips require timed kills. Apex damage uses the change between reliable HUD readings. Uncertain values stay blank.')}</p>
    </div>`;
  }

  function empty(){
    return `<div class="hub-panel hub-null">${icon('chart')}<h3>${clips.length?
      t('当前范围没有录像','No recordings in this range'):t('还没有找到录像')}</h3>
      ${clips.length?`<button class="outline" id="hubReset">${t('查看全部时间','View all time')}</button>`:
        `<button class="outline" data-open-folders>${t('选择录像目录')}</button>`}</div>`;
  }
  function refresh(){
    if(hub.hidden)return;
    const focused=hub.contains(document.activeElement)?document.activeElement:null;
    const dates=$('hubRange')&&[$('hubFrom').value,$('hubTo').value];
    const options=annual?{period:'year',year:recapYear}:filters;
    data=ClipInsights.build(clips,options);
    if(annual||filters.period==='year'){
      const years=data.years.length?data.years:[today.getFullYear()];
      if(!years.includes(options.year)){
        options.year=years[0];
        data=ClipInsights.build(clips,options);
      }
      if(annual)recapYear=options.year;
    }
    if(!annual && board==='ranks' && filters.game==='r6')board='characters';
    selections=[];
    $('hubStats').setAttribute('aria-pressed',String(!annual));
    $('hubYear').setAttribute('aria-pressed',String(annual));
    hub.innerHTML=toolbar()+(data.rows.length?`
      ${annual?recap()+heatmap():''}
      ${overview()}
      <div class="hub-split">${chart()}${mix()}</div>
      <div class="hub-split hub-bottom-grid">${ranks()}${records()}</div>
      ${watch()}${footnote()}`:empty());
    if(annual&&data.rows.length)$('posterBox').append(makeRecapPoster(data,recapYear));
    if(dates && $('hubRange')){
      $('hubFrom').value=dates[0];$('hubTo').value=dates[1];
    }
    if(focused?.id)$(focused.id)?.focus({preventScroll:true});
    else if(focused){
      const attr=['metric','game'].find(k=>focused.dataset[k]);
      if(attr)hub.querySelector(`[data-${attr}="${focused.dataset[attr]}"]`)?.focus({preventScroll:true});
    }
  }
  function show(year,back=false){
    window.autoWorkspace?.close();
    if(hub.hidden&&!back)scroll=0;
    annual=year;
    entry.classList.add('current');
    library.hidden=document.querySelector('header .search').hidden=true;
    hub.hidden=tabs.hidden=false;
    document.body.classList.add('insights-open');
    refresh();
    window.scrollTo(0,back?scroll:0);
  }
  function close(){
    if(hub.hidden)return;
    document.body.classList.remove('insights-open');
    entry.classList.remove('current');
    library.hidden=document.querySelector('header .search').hidden=false;
    hub.hidden=tabs.hidden=true;
    hub.replaceChildren();
    data=null;selections=[];
    window.scrollTo(0,0);
  }
  async function savePoster(button){
    button.disabled=true;
    const hint=$('reportHint');
    try{
      const response=await api('report',{year:recapYear,png:$('posterBox').firstChild.toDataURL('image/png')});
      const message=t('已保存至导出文件夹','Saved to exports')+' · '+response.name;
      hint.textContent=message;
      toast(message);
    }catch(e){handle(e);}
    finally{button.disabled=false;}
  }
  hub.addEventListener('change',event=>{
    const el=event.target,key=el.dataset.select;
    if(key==='board')board=el.value;
    else if(key==='year'){
      if(annual)recapYear=Number(el.value);else filters.year=Number(el.value);
    }else if(key==='source'||key==='period')filters[key]=el.value;
    else if(el.id==='hubFav')filters.favorites=el.checked;
    else return;
    refresh();
  });
  hub.addEventListener('submit',event=>{
    event.preventDefault();
    const from=$('hubFrom').value,to=$('hubTo').value;
    if(!from || !to || to<from)return toast(t('结束日期不能早于开始日期。','The end date must be on or after the start date.'));
    Object.assign(filters,{from,to});
    refresh();
  });
  hub.addEventListener('click',event=>{
    const button=event.target.closest('button');
    if(!button||button.disabled)return;
    const {game,metric:requested,pick:index}=button.dataset;
    if(index!==undefined)return pick(index);
    if(game){filters.game=game;refresh();}
    if(requested){metric=requested;refresh();}
    switch(button.id){
      case 'hubTheme':window.openThemeStudio();break;
      case 'hubExit':close();break;
      case 'hubReset':
        Object.assign(filters,{game:'all',source:'all',favorites:false,period:'all'});
        show(false);break;
      case 'hubMix': window.mixHighlights(data.top);break;
      case 'hubAnalysis': $('aiOpen').click();break;
      case 'saveRecap':savePoster(button);break;
      case 'reportFolder':$('openExports').click();break;
    }
  });
  function readout(event){
    const column=event.target.closest('[data-readout]');
    if(column)$('hubReadout').textContent=column.dataset.readout;
  }
  hub.addEventListener('pointerover',readout);
  hub.addEventListener('focusin',readout);
  hub.addEventListener('pointerout',event=>{
    if(event.target.closest('.hub-col') && !event.relatedTarget?.closest?.('.hub-col')){
      const tip=$('hubReadout');
      if(tip)tip.textContent=spanText(data.from,data.to);
    }
  });
  entry.onclick=()=>show(false);
  $('hubStats').onclick=()=>show(false);
  $('hubYear').onclick=()=>show(true);
  $('hubBack').onclick=()=>show(annual,true);
  $('hubClear').onclick=()=>navigate('all');
  let posterFrame;
  window.addEventListener('themechange',()=>{
    if(!hub.hidden && annual && $('posterBox')){
      cancelAnimationFrame(posterFrame);
      posterFrame=requestAnimationFrame(()=>{
        if(annual && $('posterBox'))$('posterBox').replaceChildren(makeRecapPoster(data,recapYear));
      });
    }
  });
  window.clipHub={close,refresh};
})();
