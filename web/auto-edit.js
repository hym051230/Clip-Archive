'use strict';

// Saved projects are independent of the single, general-purpose Studio draft.
// Keep a separate write queue per editor instance so a stale second window
// cannot accidentally adopt another editor's revision.
(() => {
  function writer(post,changed){
    const queues=new WeakMap();
    return (project,edit,sources)=>{
      let q=queues.get(project);
      if(!q){q={};queues.set(project,q);}
      const snapshot=JSON.parse(JSON.stringify({edit,sources}));
      const result=new Promise((resolve,reject)=>{
        if(!q.next)q.next={listeners:[]};
        q.next.data=snapshot;
        q.next.listeners.push({resolve,reject});
      });
      async function flush(){
        q.busy=true;
        while(q.next){
          const {listeners,data}=q.next;q.next=null;
          try{
            const p=await post({action:'save',id:project.id,revision:project.revision,...data});
            Object.assign(project,p);
            changed();
            for(const l of listeners)l.resolve(p);
          }catch(e){
            for(const l of [...listeners,...(q.next?.listeners||[])])l.reject(e);
            q.next=null;
          }
        }
        q.busy=false;
      }
      if(!q.busy)flush();
      return result;
    };
  }
  const localDay=d=>[d.getFullYear(),String(d.getMonth()+1).padStart(2,'0'),String(d.getDate()).padStart(2,'0')].join('-');
  function scope(rows,options,now=new Date()){
    const {period,game,favorite,from,to}=options;
    const today=localDay(now), days={'24h':1,'7d':7,'30d':30}[period];
    return rows.filter(c=>{
      if((game!=='all' && c.game!==game) || (favorite && !c.favorite))return false;
      const stamp=c.recordedAt*1000;
      if(!Number.isFinite(stamp) || stamp>+now)return false;
      if(days)return stamp>=+now-days*86400000;
      const day=localDay(new Date(stamp));
      return period==='today'?day===today:!!(from && to && from<=day && day<=to);
    });
  }
  function available(p,index){
    return p.sources.length && p.sources.every(s=>{
      const c=index.get(s.id);return c && c.mtime===s.mtime && c.size===s.size;
    });
  }
  if(typeof module==='object'){module.exports={scope,writer,available};return;}

  const page=$('autoPage'),modal=$('autoDialog'),entry=$('autoOpen');
  const {presets,customSeconds}=window.clipDrafts.studioLimits;
  const send=body=>api('auto-project',body);
  const today=new Date(),week=new Date();
  week.setDate(today.getDate()-6);
  const form={mode:'single',id:'',period:'7d',game:'all',favorite:false,from:localDay(week),to:localDay(today),
    duration:60,minutes:'',aspect:'16:9',fit:'blur',transition:'cut',analyze:true,export:false,
    minKills:'1',feature:'all',damage:'0',customDamage:'',character:'',matchType:'all',sort:'best',excludeUsed:false};
  const durationLimit=()=>form.duration==='custom'?customSeconds(form.minutes):form.duration;
  let catalog=[],index=new Map(),sorted=[],status={},job={},paused=false,safe=false,tab='all',shown=12;
  let gpuAnalysis=false,savingGpu=false;
  let generation=0,loaded=-1,pending=false,hiddenTicket='',lastTicket='',opening=false,hiddenFailure='';
  const poster=(c,kind='thumb')=>c?'<img alt="" loading="lazy" src="'+esc(imageUrl(c,kind))+'">':'';
  const modeName=m=>m==='single'?t('单条剪辑','Single clip'):m==='recent'?t('近期合集','Recent reel'):t('后台自动剪辑','Background clip');
  const stamps=p=>new Date(p.updated*1000).toLocaleString(document.documentElement.lang,{month:'short',day:'numeric',hour:'2-digit',minute:'2-digit'});
  const options=(key,pairs)=>pairs.map(([v,name])=>'<option value="'+esc(v)+'" '+(form[key]===v?'selected':'')+'>'+esc(name)+'</option>').join('');
  const field=(key,label,pairs)=>'<label>'+label+'<select data-field="'+key+'" id="ae-'+key+'">'+options(key,pairs)+'</select></label>';
  const check=(key,label)=>'<label class="ae-check"><input type="checkbox" id="ae-'+key+'" data-field="'+key+'" '+(form[key]?'checked':'')+'>'+label+'</label>';

  const damage=()=>form.game!=='apex'?0:form.damage!=='custom'?Number(form.damage):
    /^\d{1,5}$/.test(form.customDamage)?Number(form.customDamage):null;
  function smartFilters(){
    const apex=form.game==='apex',any=t('不限','Any');
    const characters=[...new Set(sorted.filter(c=>form.game==='all'||form.game===c.game).map(c=>c.character).filter(Boolean))].sort((a,b)=>a.localeCompare(b));
    if(!characters.includes(form.character))form.character='';
    return `<div class="ae-fields">
      ${field('minKills',t('最低击杀','Minimum kills'),[1,2,3,4,5].map(n=>[String(n),n+'K+']))}
      ${field('sort',t('选片顺序','Pick order'),[['best',t('精彩优先','Best first')],['oldest',t('时间顺序','Oldest first')],['newest',t('最新优先','Newest first')],['shuffle',t('随机','Shuffle')]])}
      ${apex?field('matchType',t('Apex 对局类型','Apex mode'),[['all',any],['ranked',t('排位','Ranked')],['unranked',t('非排位','Unranked')],['unknown',t('未知','Unknown')]])+
        field('damage',t('最低新增伤害','Min. damage gain'),[['0',any],['300','300+'],['500','500+'],['1000','1000+'],['custom',t('自定义','Custom')]]):''}
      ${apex?`<label id="ae-damage-box" ${form.damage==='custom'?'':'hidden'}>${t('伤害增量','Damage gain')}<input id="ae-custom-damage" type="number" min="0" max="99999" step="1" value="${esc(form.customDamage)}" placeholder="0–99999"></label>`:''}
      ${field('feature',t('精彩操作','Highlight tag'),[['all',any],['streak',t('连杀','Kill streak')],['clutch',t('残局 / 反杀','Clutch')],['headshot',t('爆头','Headshot')],
        ...(!apex?[['wallbang',t('穿墙','Wallbang')],['ace','ACE']]:[]),...(form.game!=='r6'?[['wipe',t('灭队','Squad wipe')],['close',t('贴脸秒人','Close range')]]:[])])}
      ${field('character',t('角色 / 干员','Legend / operator'),[['',any],...characters.map(c=>[c,c])])}
    </div>`;
  }
  function init(){
    const single=form.mode==='single';
    page.innerHTML=`<div class="ae-heading row"><h2>${t('自动剪辑','Auto Edit')}</h2>
      <div class="ae-switch">${['single','recent'].map(k=>`<button id="ae-${k}" data-mode="${k}" aria-pressed="${form.mode===k}">${icon(k==='single'?'cut':'film')}${modeName(k)}</button>`).join('')}</div>
      <span class="spacer"></span><button class="subtle" data-act="style">${icon('magic')}${t('剪辑偏好','Cut preferences')}</button>
      <button class="subtle" data-act="usage">${icon('clock')}${t('已用素材','Used clips')}</button>
      <button class="subtle" data-act="folder">${icon('folder')}${t('导出文件夹','Exports')}</button></div>
    <div class="ae-create">
      <div id="ae-stage"></div>
      <div class="ae-config">
        ${single?`<div class="ae-pick row"><div><b>${t('原始录像','Source recording')}</b><small id="ae-source"></small></div>
          <button class="outline" data-act="pick">${icon('library')}${t('选择录像','Choose clip')}</button></div>`:
        `<div class="ae-fields">${field('period',t('录制时间','Recorded'),[['today',t('今天','Today')],['24h',t('最近 24 小时','Last 24 hours')],['7d',t('最近 7 天','Last 7 days')],['30d',t('最近 30 天','Last 30 days')],['custom',t('自定义日期','Date range')]])}
          ${field('game',t('游戏','Game'),[['all',t('全部游戏','All games')],['apex','Apex Legends'],['r6','R6 Siege']])}</div>
          <div class="ae-fields" id="ae-dates" ${form.period==='custom'?'':'hidden'}>
            <label>${t('开始日期','Start date')}<input data-field="from" type="date" value="${form.from}"></label>
            <label>${t('结束日期','End date')}<input data-field="to" type="date" value="${form.to}"></label></div>`}
        ${single?'':smartFilters()}
        <div class="ae-fields">${field('aspect',t('画幅 · 1080p','Format · 1080p'),[['16:9',t('B 站横屏 · 16:9','Landscape · 16:9')],['9:16',t('手机竖屏 · 9:16','Vertical · 9:16')],['4:3',t('经典 · 4:3','Classic · 4:3')],['source',t('原片比例','Source ratio')]])}
          ${field('transition',t('转场','Transition'),[['cut',t('直接切换','Cut')],['fade',t('淡入淡出','Fade')]])}</div>
        <div class="ae-fields ae-fit">${field('fit',t('画面适配','Framing'),[
          ['blur',t('模糊背景','Blur background')],['contain',t('完整画面','Fit entire frame')],
          ['stretch',t('拉伸铺满','Stretch to fill')],['cover',t('居中裁切','Center crop')],
          ['hud',t('保护 HUD','Protect HUD')]])}</div>
        <div class="ae-limit row"><span id="ae-limit-label">${t('最长时长','Max length')}</span><div class="ae-switch" role="group" aria-labelledby="ae-limit-label">
          ${presets.map(n=>`<button data-limit="${n}" aria-pressed="${form.duration===n}">${n===180?t('3 分钟','3 min'):n+t(' 秒',' sec')}</button>`).join('')}
          <button data-limit="custom" aria-controls="ae-custom" aria-pressed="${form.duration==='custom'}">${t('自定义')}</button></div>
          <label id="ae-custom" ${form.duration==='custom'?'':'hidden'}>${t('自定义时长（1–15 整分钟）')}
            <input id="ae-minutes" type="number" min="1" max="15" step="1" required inputmode="numeric" placeholder="1–15" aria-describedby="ae-hint" value="${esc(form.minutes)}">
          </label></div>
        <div class="ae-checks">${single?'':check('favorite',t('仅收藏','Favorites only'))+check('excludeUsed',t('排除已用素材','Exclude used clips'))}${check('analyze',t('补分析缺失事件','Analyze missing events'))}
          ${check('export',t('同时导出 MP4','Also export MP4'))}</div>
        <label class="ae-gpu"><span><b>${icon('bolt')}${t('GPU 加速分析','GPU acceleration')}</b>
          <small>${t('优先硬件解码，不支持时自动切回 CPU。','Hardware decoding with automatic CPU fallback.')}</small></span>
          <input type="checkbox" role="switch" id="ae-gpu" ${gpuAnalysis?'checked':''} ${savingGpu||status.state==='running'?'disabled':''}></label>
        <div class="ae-actions"><button class="solid" id="ae-preview" data-act="preview">${icon('play')}${t('预览并选片','Review cuts')}</button>
        <button class="outline" id="ae-generate" data-act="create">${icon('magic')}${t('直接生成','Quick create')}</button></div>
        <p id="ae-hint"></p>
      </div>
    </div>
    <div id="ae-progress" role="status" hidden></div>
    <div class="row ae-works"><h3>${t('我的作品','My projects')}</h3><span id="ae-count"></span><span class="spacer"></span>
      <select id="ae-show" aria-label="${t('作品类型','Project type')}"><option value="all">${t('全部作品','All projects')}</option>
      ${['single','recent','background'].map(k=>`<option value="${k}">${modeName(k)}</option>`).join('')}<option value="file">${t('已导出','Exported')}</option></select>
      <button class="square" data-act="reload" title="${t('刷新作品','Refresh projects')}">${icon('refresh')}</button></div>
    <div id="ae-grid"></div><button id="ae-more" class="outline" data-act="more" hidden>${t('加载更多','Load more')}</button>`;
    $('ae-show').value=tab;
    if($('ae-custom-damage'))$('ae-custom-damage').oninput=e=>{form.customDamage=e.target.value;stage();};
    $('ae-minutes').oninput=$('ae-minutes').onchange=e=>{
      form.minutes=e.target.value;
      updateGenerate();
    };
    stage();draw();progress();
  }
  function stage(){
    const single=form.mode==='single';
    const rows=single?[index.get(form.id)].filter(Boolean):scope(sorted,form);
    // The cover reflects the current metadata. The review checks every timed
    // credit, duplicate, export and actual cut before showing the final count.
    const visible=single?rows:rows.filter(c=>(!form.character||form.character===c.character)&&
      (form.matchType==='all'||c.matchType===form.matchType)&&(!damage()||c.damageDelta>=damage()));
    const timed=visible.filter(c=>c.clipKills>=(single?1:Number(form.minKills)));
    const c=timed[0]||visible[0];
    if(single)$('ae-source').textContent=c?c.title:t('尚未选择','Not selected');
    const title=single?(c?c.title:t('选择一条录像','Select a recording')):
      form.game==='all'?t('近期高光合集','Recent highlights'):gameName({game:form.game});
    const sub=single?(c?[gameName(c),c.source,date(c,true),time(c.duration)].join('  ·  '):''):
      t('范围内 '+num(rows.length)+' 条录像  ·  预览查看入选结果',num(rows.length)+' in scope  ·  Review to check final picks');
    const summary=single?(c?.clipKills?clipStats(c):t('查找可靠击杀','Find verified kills')):
      [form.minKills+'K+',$('ae-sort').selectedOptions[0].textContent,
        form.matchType==='all'?'':$('ae-matchType').selectedOptions[0].textContent].filter(Boolean).join(' · ');
    const pool=single?sorted:timed;
    const strip=[c,...pool.filter(v=>v!==c)].filter(Boolean).slice(0,5);
    const cover=`${poster(c,'poster')}
      <div class="ae-meta"><span>${icon('bolt')}${esc(summary)}</span>
      <strong title="${esc(title)}">${esc(title)}</strong>
      <div>${esc(sub)}</div></div>
      <div class="ae-strip">${strip.map((v,i)=>`<button data-source="${v.id}" title="${esc(v.title)}" aria-label="${esc(v.title)}" class="${single&&!i?'on':''}">${poster(v)}${v.clipKills?'<small>'+v.clipKills+'K</small>':''}</button>`).join('')}
        ${!rows.length?`<button class="outline" data-act="folders">${icon('folderPlus')}${t('录像目录','Folders')}</button>`:''}
      </div>`;
    const stage=$('ae-stage');
    if(stage._cover!==cover){stage.innerHTML=cover;stage._cover=cover;}
    updateGenerate(rows,single);
  }
  function updateGenerate(rows,single=form.mode==='single'){
    rows??=single?[index.get(form.id)].filter(Boolean):scope(sorted,form);
    const invalid=!single && form.period==='custom' && (!form.from || !form.to || form.from>form.to);
    const noLimit=durationLimit()===null;
    $('ae-minutes').setAttribute('aria-invalid',String(noLimit));
    const few=rows.length<(single?1:2);
    const noDamage=!single && damage()===null;
    const apexFeed=form.analyze&&(single?rows[0]?.game==='apex':form.game!=='r6');
    $('ae-preview').disabled=pending||savingGpu||status.state==='running'||!rows.length||invalid||noLimit||noDamage||safe||revision<0;
    $('ae-generate').disabled=few||$('ae-preview').disabled;
    $('ae-hint').textContent=safe?t('请在正常模式下开始自动剪辑。','Start Auto Edit in normal mode.'):
      noLimit?t('请输入 1 至 15 之间的整数分钟。'):
      noDamage?t('请输入 0 到 99999 的整数伤害。','Enter a whole number from 0 to 99999.'):
      invalid?t('请选择有效的起止日期。','Choose a valid date range.'):
      few?(single?t('先在录像目录中添加素材。','Add a recording folder first.'):t('至少需要两条不同录像，请扩大时间范围。','Expand the range to include at least two recordings.')):
      t('仅剪确认击杀，时长为上限。','Verified kills only. Duration is an upper limit. ')+
        ((single?rows[0]?.game==='r6':form.game!=='apex')?
          t('R6 默认保留同回合全部击杀，跳过交火间的空档。','R6 keeps all kills in a round by default and skips gaps between fights. '):'')+
        (!single&&form.analyze?t('每次最多补分析最新的 12 条。','Analysis covers up to 12 of the newest candidates. '):'')+
        (apexFeed?t('Apex 排位和非排位均可补查中英文击杀播报，无需切换软件语言。','Ranked and unranked Apex clips support Chinese and English kill feeds in either app language.'):
          single||!form.analyze?t('工程会保存在下方，可继续剪辑。','Projects stay editable below.'):'');
  }

  function draw(){
    const rows=catalog.filter(p=>tab==='all'||(tab==='file'?!!p.output:p.mode===tab));
    $('ae-count').textContent=num(rows.length);
    $('ae-grid').innerHTML=rows.slice(0,shown).map(p=>{
      const cover=p.sources.slice(0,3).map(s=>index.get(s.id)).filter(Boolean);
      const offline=!available(p,index);
      const outdated=p.output && p.revision!==p.outputRevision;
      const tag=offline?t('素材已变更','Source changed'):outdated?t('有未导出的修改','New edits'):
        p.output?t('已导出','Exported'):t('可编辑','Editable');
      const first=p.output?'watch':'edit';
      const subtitle=[modeName(p.mode),segmentLabel(p.parts),p.kills!=null?killLabel(p.kills):'',p.aspect==='source'?t('原画幅','Source'):p.aspect].filter(Boolean);
      return `<div class="ae-work" data-key="${p.id}" data-fresh="${p.id===status.project}">
        <button class="ae-cover" data-act="${first}" aria-label="${esc(p.name)}" ${offline && !p.output?'disabled':''}>
          <span class="ae-images">${cover.map(c=>poster(c)).join('')}</span><span class="ae-label">${tag}</span>
          <span class="ae-time">${time(Math.round(p.duration))}</span>${icon(p.output?'play':'cut')}
        </button>
        <div class="ae-body">
          <div class="row"><b title="${esc(p.name)}">${esc(p.name)}</b><button class="square" data-act="details" title="${t('作品详情','Project details')}" aria-label="${t('作品详情','Project details')}">•••</button></div>
          <small>${subtitle.join(' · ')}</small>
          <small>${esc(stamps(p))}${p.needsMusic?t(' · 待重新选择配乐',' · Reconnect music'):''}</small>
          <div class="row ae-buttons">
            <button class="outline" data-act="edit" ${offline?'disabled':''}>${icon('cut')}${t('继续剪辑','Edit')}</button>
            <button class="outline" data-act="audio" ${offline?'disabled':''}>${icon('music')}${t('配乐与声音','Audio')}</button>
            <button class="subtle" data-act="${p.output&&!outdated?'reveal':'export'}" ${offline&&(!p.output||outdated)?'disabled':''}>${p.output&&!outdated?t('定位','Locate'):t('导出','Export')}</button>
          </div>
        </div>
      </div>`;
    }).join('') || `<div class="ae-blank">${icon('film')}<div><b>${catalog.length?t('没有这类作品','No matching projects'):t('还没有剪辑作品','No projects yet')}</b>
       <p>${catalog.length?t('切换到全部作品查看其他类型。','Switch to All projects to see the rest.'):t('生成的剪辑会保存在这里。你可以随时调整片段、添加配乐或导出成片。','Your edits appear here. Revisit the timeline, add music or export an MP4 at any time.')}</p></div></div>`;
    $('ae-more').hidden=shown>=rows.length;
  }
  async function reload(){
    const id=++generation,serial=status.serial;
    try{
      const projects=await api('auto-projects');
      if(id!==generation)return;
      loaded=serial;catalog=projects;
      if(!page.hidden)draw();
    } catch(e){if(!page.hidden && id===generation)handle(e);}
  }
  const write=writer(send,()=>{loaded=-1;});
  const saves=new Map();
  window.autoEditSave=(p,e,s)=>{
    const done=write(p,e,s).finally(()=>{
      if(saves.get(p.id)===done)saves.delete(p.id);
    });
    saves.set(p.id,done);
    return done;
  };
  async function edit(p,pane){
    if(opening)return;
    opening=true;
    try{
      if(saves.has(p.id))await saves.get(p.id);
      const latest=await send({action:'read',id:p.id});
      if(!page.hidden && !document.querySelector('dialog[open]'))await window.mixAutoProject(latest,pane);
    }finally{opening=false;}
  }
  function progress(){
    const box=$('ae-progress'),running=status.state==='running',exporting=job?.project&&job.state==='running';
    const visibleError=hiddenFailure!==job.project+'-'+job.projectRevision;
    const failure=visibleError&&job?.project&&job.state==='error';
    const showStatus=status.ticket && status.ticket!==hiddenTicket;
    const open=running||exporting||showStatus||failure||(visibleError&&job?.unlinked);
    box.hidden=!open;
    if(!open)return;
    const percent=Math.min(100,Math.round((exporting?job.progress:status.progress||0)*100));
    const details=[];
    if(running){
      let msg=paused?t('游戏运行中，自动剪辑已暂停','Paused while a game is running'):
        status.phase==='analysis'?t('正在分析录像','Analyzing')+' '+Math.min(status.done+1,status.total)+' / '+status.total:
        status.phase==='saving'?t('正在保存工程','Saving project'):t('正在选取高光','Finding highlights');
      details.push(msg+' · '+percent+'%');
      if(!paused && status.phase==='analysis'){
        if(status.currentSeconds)details.push(time(status.position||0)+' / '+time(status.currentSeconds));
        if(status.decoder)details.push(decoderName());
        if(status.limited)details.push(t('正在降低占用','Reducing load'));
      }
    }else if(showStatus){
      if(status.state==='cancelled')details.push(t('剪辑任务已取消','Auto Edit canceled'));
      if(status.state==='done')details.push(status.review?t('预览已就绪，尚未创建作品','Review ready. Project not saved yet.'):t('已保存到「我的作品」','Saved to My projects'));
      if(status.integrity){
        const {kept,total,missed}=status.integrity;
        details.push(t('击杀核对 ','Kill coverage ')+kept+'/'+total+(missed?t('，未覆盖 ',', missing ')+missed:''));
      }
      if(status.failed)details.push(t('分析失败 ','Analysis failed ')+status.failed);
      if(status.deferred)details.push(t('未继续分析 ','Left unanalyzed ')+status.deferred);
      if(status.decoder&&status.total)details.push(decoderName());
      if(status.error)details.push(t(status.error));
    }
    if(exporting)details.push([t('正在导出 MP4','Exporting MP4'),job.encoder?.toUpperCase(),percent+'%'].filter(Boolean).join(' · '));
    if(failure)details.push(t(job.error));
    if(visibleError&&job?.unlinked)details.push(t('成片已导出，请在导出文件夹中查看。','MP4 exported. Check the exports folder.'));
    box.classList.toggle('error',!!((showStatus&&status.error)||failure));
    box.innerHTML=`<div class="row"><div>${esc(details.join(' · '))}</div><span class="spacer"></span>
      ${status.review?`<button class="outline" data-act="resume">${t('查看选片','Open review')}</button>`:''}
      ${running&&status.canFinish&&!paused?`<button class="outline" data-act="use-ready" title="${t('停止补分析，只用已确认的击杀继续。','Stop analysis and continue with verified kills only.')}">${t('先用已有结果','Use ready clips')}</button>`:''}
      ${running?`<button class="subtle" data-act="cancel" ${status.phase==='saving'?'disabled':''}>${t('取消','Cancel')}</button>`:
        !exporting?`<button data-act="dismiss" aria-label="${t('关闭','Close')}">${icon('x')}</button>`:''}</div>
      ${running||exporting?`<progress value="${percent}" max="100"></progress>`:''}`;
  }
  function decoderName(){
    if(status.decoder==='d3d11va')return t('GPU 解码','GPU decode')+' · D3D11VA';
    return status.gpuRequested?t('已回退 CPU 解码','CPU fallback'):t('CPU 解码','CPU decode');
  }
  function changed(){
    index=new Map(clips.map(c=>[c.id,c]));
    sorted=clips.slice().sort((a,b)=>b.recordedAt-a.recordedAt);
    if(!form.id && sorted.length)form.id=(sorted.find(c=>c.clipKills>0)||sorted[0]).id;
    if(!page.hidden){stage();draw();}
  }
  function observe(info){
    const previous=status,oldJob=job;
    status=info?.autoEdit||{};job=info?.job||{};
    paused=!!info?.automation?.gamePaused;safe=!!info?.safeMode;
    const busy=status.state==='running';
    if(!savingGpu&&info?.settings)gpuAnalysis=!!info.settings.gpuAnalysis;
    const gpu=$('ae-gpu');
    if(gpu){gpu.disabled=busy||savingGpu;if(!savingGpu)gpu.checked=gpuAnalysis;}
    if(job.state==='running')hiddenFailure='';
    const label=entry.querySelector('small');
    label.hidden=!busy;
    if(busy)label.textContent=Math.round(status.progress*100)+'%';
    if(page.hidden)return;
    if(status.state==='done' && lastTicket===status.ticket && previous.state!=='done'){
      tab='all';shown=12;$('ae-show').value=tab;
      if(status.review && !document.querySelector('dialog[open]'))openReview().catch(handle);
    }
    if(previous.state!==status.state || oldJob.state!==job.state)stage();
    progress();
    if(loaded!==status.serial && !$('montage').open)reload();
  }
  const header=title=>`<div class="dialog-head"><b>${title}</b><span class="spacer"></span><button class="square" data-close aria-label="${t('关闭','Close')}">${icon('x')}</button></div>`;
  function picker(){
    modal.className='ae-browser';
    modal.innerHTML=header(t('选择一条录像','Choose a recording'))+`<div class="ae-inner">
      <div class="row"><input id="ae-search" type="search" placeholder="${t('搜索录像、游戏、角色或标签','Search recordings, games, characters or tags')}">
      <label class="ae-check"><input type="checkbox" id="ae-fav">${t('仅收藏','Favorites only')}</label></div>
      <div id="ae-list"></div><div class="row ae-pager"><button class="outline" id="ae-prev">${icon('left')}</button><span></span><button class="outline" id="ae-next">${icon('right')}</button></div></div>`;
    const results=$('ae-list');
    let cursor=0;
    function filter(){
      const terms=normalize($('ae-search').value.trim()).split(/[\s,，、]+/).filter(Boolean);
      const rows=sorted.filter(c=>(!$('ae-fav').checked||c.favorite)&&matchesSearch(c,terms));
      cursor=Math.max(0,Math.min(cursor,Math.ceil(rows.length/20)-1));
      results.innerHTML=rows.slice(cursor*20,cursor*20+20).map(c=>`<button data-select="${c.id}">
        ${poster(c)}<span><b>${esc(c.title)}</b><small>${esc([gameName(c),c.source,date(c,true),time(c.duration)].join(' · '))}</small></span>
        <strong>${c.clipKills?esc(clipStats(c)):t('待核实','Unverified')}</strong></button>`).join('')||`<p>${t('没有匹配的片段','No matching clips')}</p>`;
      results.scrollTop=0;
      $('ae-prev').disabled=!cursor;$('ae-next').disabled=(cursor+1)*20>=rows.length;
      modal.querySelector('.ae-pager span').textContent=(cursor+1)+' / '+Math.max(1,Math.ceil(rows.length/20))+' · '+num(rows.length);
    }
    $('ae-search').oninput=$('ae-fav').onchange=()=>{cursor=0;filter();};
    $('ae-prev').onclick=()=>{cursor--;filter();};
    $('ae-next').onclick=()=>{cursor++;filter();};
    results.onclick=e=>{
      const id=e.target.closest('[data-select]')?.dataset.select;
      if(id){form.id=id;modal.close();stage();}
    };
    filter();modal.showModal();$('ae-search').focus();
  }
  function details(p){
    modal.className='ae-details';
    modal.innerHTML=header(t('作品详情','Project details'))+`<div class="ae-inner">
      <form class="row"><input id="ae-name" required maxlength="80" aria-label="${t('作品名称','Project name')}" value="${esc(p.name)}"><button class="solid">${t('重命名','Rename')}</button></form>
      <p>${esc(modeName(p.mode))} · ${num(p.sources.length)} ${t('个素材','sources')} · ${segmentLabel(p.parts)} · ${time(Math.round(p.duration))}</p>
      ${p.output?`<p>${esc(p.output)}</p>`:''}
      <div class="row">${p.output?`<button class="outline" data-go="watch">${icon('play')}${t('播放成片','Play MP4')}</button><button class="outline" data-go="reveal">${icon('folder')}${t('定位','Locate')}</button>`:''}
      <button class="subtle" data-go="export" ${available(p,index)?'':'disabled'}>${t('导出 MP4','Export MP4')}</button></div>
      <div class="ae-remove"><p>${t('移除工程会丢失可编辑的时间轴，原片和已导出的 MP4 会保留。','Removing a project deletes its editable timeline. Original recordings and exported MP4s stay on disk.')}</p>
      <button class="outline" id="ae-remove">${t('移除工程','Remove project')}</button></div></div>`;
    const change=async(action,name)=>{
      try{
        await send({action,id:p.id,revision:p.revision,name});
        if(action==='remove' && p.id===status.project)hiddenTicket=status.ticket;
        modal.close();await reload();progress();
      } catch(e){handle(e);reload();}
    };
    modal.querySelector('form').onsubmit=e=>{e.preventDefault();change('rename',$('ae-name').value);};
    $('ae-remove').onclick=e=>{
      e.currentTarget.textContent=t('确认移除工程','Confirm removal');
      e.currentTarget.onclick=()=>change('remove');
    };
    for(const b of modal.querySelectorAll('[data-go]'))b.onclick=()=>{
      modal.close();perform(b.dataset.go,p).catch(handle);
    };
    modal.showModal();
  }
  function play(p){
    modal.className='ae-video';
    modal.innerHTML=header(esc(p.name))+`<video controls autoplay playsinline></video>`;
    const v=modal.querySelector('video');
    v.onerror=()=>{if(modal.open && modal.contains(v))toast(t('无法播放成片，请检查文件位置或重新导出。','Check the output file location or export again.'));};
    v.src='/auto-output/'+p.id+'?v='+p.outputRevision;
    modal.showModal();
  }
  modal.onclose=()=>{
    if(modal.open)return;
    const v=modal.querySelector('video');
    if(v){v.pause();v.removeAttribute('src');v.load();}
    modal.replaceChildren();
  };
  let reviewing=false;
  async function openReview(){
    if(reviewing||!status.review)return;
    reviewing=true;
    const ticket=status.ticket;
    try{
      const data=await send({action:'preview',ticket});
      if(page.hidden||status.ticket!==ticket||modal.open)return;
      window.editReview.show({modal,data,ticket,index,header,send,poster,exportNow:status.export,
        refresh:()=>perform('preview').catch(handle),
        saved:project=>{
          status={...status,review:false,project:project.id};
          if(project.episodes)toast(t('已保存 '+project.episodes.length+' 集，可分别编辑并导出。',
            'Saved '+project.episodes.length+' episodes. Edit and export them individually.'));
          tab='all';shown=12;loaded=-1;
          if(!page.hidden){$('ae-show').value=tab;progress();reload();}
          schedule(80);
        }});
    }finally{reviewing=false;}
  }
  async function perform(action,p){
    if(action==='resume')return openReview();
    if(action==='usage')return window.editReview.history({modal,index,header,send,poster});
    if(action==='style')return window.clipStyle.open(form.mode==='single'?index.get(form.id)?.game:form.game);
    if(action==='pick')picker();
    if(action==='folder')$('openExports').click();
    if(action==='folders')$('folders').click();
    if(action==='reload')await reload();
    if(action==='more'){shown+=12;draw();}
    if(action==='dismiss'){hiddenTicket=status.ticket;hiddenFailure=job.project+'-'+job.projectRevision;progress();}
    if(action==='create'||action==='preview'){
      if(pending||status.state==='running')return;
      const duration=durationLimit();
      if(duration===null)return;
      const {mode,id,period,game,favorite,from,to,aspect,transition,analyze}=form;
      const body={mode,aspect,fit:form.fit,duration,transition,analyze,export:form.export,preview:action==='preview'};
      if(mode==='single')body.id=id;
      else{
        Object.assign(body,{period,game,favorite});
        body.filters={minKills:Number(form.minKills),damage:damage(),character:form.character,
          feature:form.feature,matchType:game==='apex'?form.matchType:'all',sort:form.sort,excludeUsed:form.excludeUsed};
        if(period==='custom')Object.assign(body,{from,to});
      }
      pending=true;stage();
      try{
        status=await api('auto-edit',body);
        lastTicket=status.ticket;hiddenTicket='';progress();schedule(120);
        $('ae-progress')?.scrollIntoView({block:'nearest'});
      }finally{pending=false;if(!page.hidden)stage();}
    }
    if(action==='cancel'){await send({action:'cancel',ticket:status.ticket});schedule(100);}
    if(action==='use-ready'){status=await send({action:'use-ready',ticket:status.ticket});progress();schedule(100);}
    if(!p)return;
    if(action==='edit'||action==='audio')await edit(p,action);
    if(action==='watch')play(p);
    if(action==='details')details(p);
    if(action==='reveal')await send({action,id:p.id});
    if(action==='export'){
      if(p.needsMusic)return edit(p,'audio');
      currentJob=await send({action,id:p.id,revision:p.revision});
      dismissed=false;showJob();schedule(100);
    }
  }
  page.onchange=async e=>{
    const el=e.target,key=el.dataset.field;
    if(el.id==='ae-gpu'){
      savingGpu=true;el.disabled=true;updateGenerate();
      try{
        const info=await api('settings',{gpuAnalysis:el.checked});
        gpuAnalysis=info.settings.gpuAnalysis;
        window.dispatchEvent(new CustomEvent('archivestatus',{detail:info}));
      }catch(error){handle(error);}
      finally{
        savingGpu=false;
        if(!page.hidden){
          $('ae-gpu').checked=gpuAnalysis;
          $('ae-gpu').disabled=status.state==='running';
          updateGenerate();
        }
      }
      return;
    }
    if(el.id==='ae-show'){tab=el.value;shown=12;draw();return;}
    if(!key)return;
    form[key]=el.type==='checkbox'?el.checked:el.value;
    if(key==='game'){form.character='';form.feature='all';form.matchType='all';form.damage='0';init();return;}
    if(key==='damage')$('ae-damage-box').hidden=form.damage!=='custom';
    if(key==='period')$('ae-dates').hidden=el.value!=='custom';
    stage();
  };
  page.onclick=e=>{
    const b=e.target.closest('button');
    if(!b||b.disabled)return;
    const {mode,limit,source,act}=b.dataset;
    if(mode){form.mode=mode;init();return;}
    if(limit){
      const custom=limit==='custom';
      form.duration=custom?'custom':Number(limit);
      $('ae-custom').hidden=!custom;
      for(const btn of page.querySelectorAll('[data-limit]'))btn.setAttribute('aria-pressed',String(btn===b));
      updateGenerate();
      if(custom){$('ae-minutes').focus();$('ae-minutes').select();}
      return;
    }
    if(source){
      if(form.mode==='single'){form.id=source;stage();}
      else openClip(source,false);
      return;
    }
    const id=b.closest('[data-key]')?.dataset.key;
    perform(act,id&&catalog.find(p=>p.id===id)).catch(handle);
  };
  function close(){
    if(page.hidden)return;
    page.hidden=true;entry.classList.remove('current');entry.removeAttribute('aria-current');
    $('libraryPage').hidden=document.querySelector('header .search').hidden=false;
    page.replaceChildren();index.clear();sorted=[];catalog=[];generation++;loaded=-1;
    updateSidebar();window.clipGrid?.measure();
  }
  function open(){
    window.clipHub?.close();
    $('libraryPage').hidden=document.querySelector('header .search').hidden=true;
    if(page.hidden)changed();
    page.hidden=false;entry.classList.add('current');entry.setAttribute('aria-current','page');
    all('aside [data-nav]').forEach(el=>el.classList.remove('current'));
    init();reload();window.scrollTo(0,0);
  }
  entry.onclick=open;
  $('autoFromPlayer').onclick=()=>{
    if(!active)return;
    form.mode='single';form.id=active.id;
    $('editor').close();
    if(!page.hidden)changed();
    open();
  };
  window.autoWorkspace={close,open};
  window.addEventListener('archivestatus',e=>observe(e.detail));
  window.addEventListener('librarychange',()=>{if(!page.hidden)changed();});
  window.addEventListener('languagechange',()=>{if(!page.hidden)init();});
  $('montage').addEventListener('close',()=>{if(!page.hidden)reload();});
  if(lastStatus)observe(lastStatus);
})();
