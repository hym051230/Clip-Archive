'use strict';

(() => {
  const finder=document.createElement('dialog');
  finder.id='finder';
  finder.setAttribute('aria-labelledby','finderTitle');
  document.body.append(finder);
  const prefs=document.createElement('dialog');
  prefs.id='sourcePrefs';
  prefs.setAttribute('aria-labelledby','sourceTitle');
  document.body.append(prefs);
  const badgeFor=name=>'<span class="rec-badge">'+icon(name?name.toLowerCase():'drive')+'</span>';
  const bytes=n=>n<1e6?Math.ceil(n/1e3)+' KB':size(n);
  const audioMode=mode=>({auto:t('智能推荐','Recommended'),first:t('音轨 1','Track 1'),game:t('仅游戏声音','Game only'),
    custom:t('自定义混音','Custom mix'),mute:t('静音','Mute')})[mode];
  const recLabel=name=>name||t('自动识别','Auto-detect');
  let snapshot, onboarding=false, shown=false, working=false, pending=null, session=0, timer;
  const manual=new Map(), excluded=new Set(), choices=new Map();
  const key=p=>p.replaceAll('\\','/').replace(/\/+$/,'').toLowerCase();
  function results() {
    const rows=new Map(manual);
    for(const row of pending?.results||[]) rows.set(key(row.path),row);
    return [...rows.values()];
  }
  const heading=name=>badgeFor(name)+'<b>'+esc(recLabel(name))+'</b>';
  const err=e=>{if($('findError')) $('findError').textContent=e.message;};
  const summary=(row)=>row?num(row.count)+' '+t('个片段',row.count===1?'clip':'clips')+' · '+bytes(row.size):t('未检测到','Not detected');
  function chooseList(selected) {
    return ['',...recorders].map(name=>'<option value="'+name+'" '+(selected===name?'selected':'')+'>'+recLabel(name)+'</option>').join('');
  }

  function layout(){
    finder.innerHTML=`
      <div class="find-brand"><img src="/mark.svg" alt="">Clip Archive <small>· 往事却寻</small><span class="spacer"></span>
        <button id="findLanguage" class="outline">${t('EN','中文')}</button>
        ${onboarding?'':'<button class="square" id="findClose" aria-label="'+t('关闭','Close')+'">'+icon('x')+'</button>'}</div>
      <section class="find-body">
        <h2 id="finderTitle">${onboarding?t('找到你的游戏高光','Find your highlights'):t('查找录像目录','Find recording folders')}</h2>
        <p>${t('查找 Apex Legends 和 Rainbow Six Siege 录像。只在本机建立索引，原文件保留在原处。',
          'Find Apex Legends and Rainbow Six Siege clips. Indexing stays on this PC and leaves files in place.')}</p>
        <div class="rec-summary" id="findSummary"></div>
        <div class="find-state" role="status"><span id="findLabel"></span><button id="findCancel" class="subtle">${t('取消搜索','Cancel search')}</button></div>
        <div class="find-progress" hidden><i></i></div>
        <small id="findPath"></small>
        <div id="foundList"></div>
        <div class="find-actions">
          <button class="outline" id="findQuick">${icon('refresh')}${t('快速查找','Quick search')}</button>
          <button class="outline" id="findDeep" aria-expanded="false">${icon('search')}${t('深度搜索','Deep search')}${icon('down')}</button>
          <button class="subtle" id="findAdd">${icon('folderPlus')}${t('手动添加','Add folder')}</button>
        </div>
        <section id="deepChoices" hidden>
          <p>${t('深度搜索可能需要几分钟。选择一个文件夹或搜索本机固定磁盘，随时可取消。游戏运行时暂停。',
          'A deep search can take several minutes. Choose a folder or all fixed drives. You can cancel anytime. Search pauses during gameplay.')}</p>
          <div class="find-actions"><button id="deepPick" class="outline">${t('选择文件夹或移动硬盘','Choose folder or external drive')}</button>
            <button id="deepAll" class="outline">${t('搜索全部固定磁盘','Search all fixed drives')}</button></div>
        </section>
        <div id="findError" class="error" role="alert"></div>
      </section>
      <div class="find-footer"><button id="findLater" class="subtle">${onboarding?t('稍后设置','Set up later'):t('取消','Cancel')}</button>
        <span class="spacer"></span><button class="solid" id="findImport"></button></div>`;
    $('findLanguage').onclick=()=>{$('language').click();layout();render();};
    if($('findClose')) $('findClose').onclick=()=>finder.close();
    $('findCancel').onclick=()=>action('cancel');
    $('findQuick').onclick=()=>action('quick');
    $('findDeep').onclick=()=>{
      const part=$('deepChoices');
      part.hidden=!part.hidden;
      $('findDeep').setAttribute('aria-expanded',String(!part.hidden));
      if(!part.hidden) part.scrollIntoView({block:'nearest'});
    };
    $('deepAll').onclick=()=>action('deep');
    $('deepPick').onclick=()=>browse(true);
    $('findAdd').onclick=()=>browse(false);
    $('findImport').onclick=()=>apply(false);
    $('findLater').onclick=()=>onboarding?apply(true):finder.close();
  }

  function render(){
    if(!finder.open) return;
    const rows=results(), busy=pending?.state==='running', paused=pending?.paused||lastStatus?.automation?.gamePaused;
    $('findSummary').innerHTML=recorders.map(name=>{
      const group=rows.filter(r=>(choices.get(key(r.path))??r.source)===name);
      const stat=group.reduce((a,r)=>({count:a.count+r.count,size:a.size+r.size}),{count:0,size:0});
      return '<div>'+heading(name)+'<small>'+(group.length?summary(stat):rows.some(r=>r.sources?.includes(name))?
        t('混合目录','Mixed folder'):busy?t('正在查找…','Searching…'):t('未检测到','Not detected'))+'</small></div>';
    }).join('');
    $('findLabel').textContent=(paused?t('游戏运行中，已暂停','Paused during gameplay'):busy?
      (pending.deep?t('正在深度搜索','Deep search'):t('正在检查常用位置','Checking common locations')):
      pending?.state==='cancelled'?t('已取消，保留已找到的结果','Canceled · partial results'):
      pending?.state==='error'?t('搜索失败，请重试','Search failed. Please retry.'):
      pending?.truncated?t('达到搜索上限，请缩小范围','Limit reached. Try a smaller folder.'):
      t('已找到 '+rows.length+' 个目录',rows.length+' folders found'))+
      (pending?.visited?' · '+t('已检查 '+num(pending.visited)+' 个文件夹',num(pending.visited)+' folders checked'):'');
    $('findPath').textContent=busy?pending.current||'':'';
    $('findCancel').hidden=!busy;
    finder.querySelector('.find-progress').hidden=!busy;
    for(const id of ['findQuick','findDeep','deepPick','deepAll']) $(id).disabled=busy||working||!!paused;
    $('findLater').disabled=working;
    const box=$('foundList'), scroll=box.scrollTop;
    const known=new Set((onboarding?[]:pendingRoots).map(key));
    const reason={config:t('录制设置','Recorder settings'),standard:t('常用位置','Common location'),
      deep:t('深度搜索','Deep search'),manual:t('手动添加','Added manually')};
    const signature=JSON.stringify([rows,[...known],!!busy]);
    if(box._signature!==signature){
      box._signature=signature;
      box.innerHTML=rows.map((r,i)=>{
        const k=key(r.path), exists=known.has(k);
        const detail=r.reason==='manual'?[]:[summary(r),...r.games.map(g=>g==='apex'?'Apex':'R6')];
        return `<div class="found-item">
          <label><input type="checkbox" data-found="${i}" ${exists?'disabled':excluded.has(k)?'':'checked'}>
          <span><strong title="${esc(r.path)}">${esc(r.path)}</strong><small>${[exists?t('已添加','Added'):reason[r.reason],...detail].join(' · ')}</small></span></label>
          <select aria-label="${t('录制来源','Recorder')} · ${esc(r.path)}" data-rec="${i}" ${exists?'disabled':''}>
            ${chooseList(choices.get(k)??(exists?pendingSources.get(r.path):r.source)??'')}</select></div>`;
      }).join('')||(!busy?'<p class="find-hint">'+t('没有找到录像？试试深度搜索，或手动选择录制文件夹。','No recordings found? Try a deep search or choose a recording folder.')+'</p>':'');
      box.scrollTop=scroll;
      box.onchange=e=>{
        const {found,rec}=e.target.dataset;
        if(rec!==undefined){choices.set(key(rows[rec].path),e.target.value);render();}
        if(found!==undefined){
          const k=key(rows[found].path);
          if(e.target.checked) excluded.delete(k); else excluded.add(k);
          render();
        }
      };
    }
    const count=rows.filter(r=>!excluded.has(key(r.path))&&!known.has(key(r.path))).length;
    $('findImport').disabled=!count||working||busy||!!paused;
    $('findImport').textContent=(onboarding?t('一键导入','Import selected'):t('添加所选目录','Add selected'))+(count?' ('+count+')':'');
  }
  async function browse(deep){
    try{
      const {path}=await api('choose',{});
      if(!path || !finder.open) return;
      if(deep) return action('deep',[path]);
      manual.set(key(path),{path,reason:'manual',count:0,size:0,games:[],source:''});
      excluded.delete(key(path));
      render();
    }catch(e){err(e);}
  }
  async function action(name,roots){
    const generation=++session;
    clearTimeout(timer);
    $('findError').textContent='';
    if(name==='deep') $('deepChoices').hidden=true;
    try{
      const data=await api('discovery',name?{action:name,...(roots?{roots}:{})}:undefined);
      if(generation!==session || !finder.open) return;
      pending=data;
      if(data.state==='idle' && !lastStatus?.automation?.gamePaused) return action('quick');
      render();
      if(['running','idle'].includes(data.state)) timer=setTimeout(()=>action(),500);
    }catch(e){if(generation===session) err(e);}
  }
  async function apply(skip){
    if(working) return;
    working=true;render();
    try{
      if(pending?.state==='running') await api('discovery',{action:'cancel'});
      const selected=skip?[]:results().filter(r=>!excluded.has(key(r.path)));
      if(onboarding){
        const sources={};
        for(const r of selected) {
          const name=choices.get(key(r.path))??r.source;
          if(name) sources[r.path]=name;
        }
        const info=await api('roots',{roots:selected.map(r=>r.path),sources});
        setStatus(info);
        schedule(200);
      }else{
        const existing=new Set(pendingRoots.map(key));
        for(const r of selected) if(!existing.has(key(r.path))) addRoot(r.path,choices.get(key(r.path))??r.source,false);
        showRoots();
      }
      finder.close();
    }catch(e){err(e);}
    finally{working=false;render();}
  }
  function open(welcome){
    if(finder.open) return;
    onboarding=welcome;
    pending=null;manual.clear();excluded.clear();choices.clear();
    layout();finder.showModal();render();action(welcome?null:'quick');
  }
  finder.oncancel=e=>{if(onboarding||working)e.preventDefault();};
  finder.onclose=()=>{
    ++session;clearTimeout(timer);
    if(pending?.state==='running') api('discovery',{action:'cancel'}).catch(handle);
  };

  async function refresh(){
    const hub=$('recorderHub');
    try{
      const state=await api('recorders');
      snapshot=state;
      if(!$('settings').open) return;
      const options=lastStatus?.settings?.audioProfiles;
      hub.innerHTML='<div class="rec-summary">'+recorders.map(name=>`<button type="button" data-pref-rec="${name}">
        ${heading(name)}${icon('right')}<small>${summary(state.stats[name])}</small><small>${audioMode(options?.[name]?.mode||'auto')}</small></button>`).join('')+
        '</div><div class="rec-meta"><span>'+t('实时监听 '+(lastStatus?.watching||0)+' 个目录',(lastStatus?.watching||0)+' watched folders')+
        '</span><button class="subtle" id="recCache">'+t('管理封面缓存','Manage image cache')+' · '+bytes(state.cache.bytes)+'</button></div>';
      hub.querySelectorAll('[data-pref-rec]').forEach(el=>el.onclick=()=>configure(el.dataset.prefRec));
      $('recCache').onclick=()=>{$('settings').close();window.openManager('clean');};
    }catch(e){handle(e);}
  }
  function configure(name){
    const o=snapshot.options[name],auto=lastStatus.automation;
    const toggle=(k,label,sub)=>`<label class="rec-toggle"><span>${label}<small>${sub}</small></span>
      <input type="checkbox" id="rec-${k}" ${o[k]?'checked':''}></label>`;
    const global=k=>auto[k]?t('全局开关已开启','Global switch on'):t('全局开关已关闭，可在「设置与更新」开启','Global switch off. Enable it in Settings & updates.');
    prefs.innerHTML=`<div class="dialog-head">${heading(name)}<span class="spacer"></span><button data-close class="square" aria-label="${t('关闭','Close')}">${icon('x')}</button></div>
      <section><h2 id="sourceTitle">${t('来源设置','Recorder settings')}</h2>
        ${toggle('watch',t('实时监听','Watch for changes'),t('关闭后仍定时扫描。混合目录由启用监听的来源共享。','Periodic scans continue. Enabled sources share mixed folders.'))}
        ${toggle('autoAnalyze',t('允许自动识别','Allow automatic analysis'),global('autoAnalyze'))}
        ${toggle('autoClip',t('允许自动剪辑','Allow automatic clips'),global('autoClip'))}
        <button class="outline" id="recAudio">${icon('music')}${t('音轨偏好','Audio preferences')}${icon('right')}</button>
        <div class="rec-fields">
        <label>${t('导出分辨率上限','Resolution cap')}<select id="recHeight"><option value="1080">1080p</option><option value="720">720p</option></select></label>
        <label>${t('默认大小上限','Size limit')}<select id="recLimit"><option value="0">${t('沿用原设置','App defaults')}</option>${[10,25,50,100,500].map(n=>'<option value="'+n+'">'+n+' MB</option>').join('')}</select></label>
        </div>
        <label>${t('单片导出目录','Clip export folder')}<input id="recDestination" placeholder="${esc(snapshot.exports)}" value="${esc(o.destination)}"></label>
        <div class="find-actions"><button class="outline" id="recPick">${icon('folder')}${t('浏览…','Browse…')}</button><button class="subtle" id="recDefault">${t('恢复默认','Reset to default')}</button>
        <button id="recOpen" class="subtle">${t('打开已保存目录','Open saved folder')}${icon('external')}</button></div>
        <p>${t('请选择录像目录以外的文件夹。分辨率会根据时长和体积上限自动下调。','Choose a folder outside recording directories. Long clips may use a lower resolution to fit the size limit.')}</p>
        <div id="recError" class="error" role="alert"></div>
      </section>
      <div class="find-footer"><button id="recAdd" class="outline">${icon('folderPlus')}${t('添加录像目录','Add recording folder')}</button><span class="spacer"></span>
        <button class="solid" id="recSave">${t('保存设置','Save settings')}</button></div>`;
    $('recLimit').value=o.limit;
    $('recHeight').value=o.height;
    $('recOpen').onclick=()=>api('exports',{source:name}).catch(handle);
    $('recAudio').onclick=()=>window.audioProfiles.open(name);
    $('recDefault').onclick=()=>$('recDestination').value='';
    $('recPick').onclick=async()=>{
      try{const result=await api('choose',{});if(result.path) $('recDestination').value=result.path;}
      catch(e){$('recError').textContent=e.message;}
    };
    $('recAdd').onclick=()=>{prefs.close();browseRoot(name);};
    $('recSave').onclick=async()=>{
      $('recSave').disabled=true;
      try{
        const fields={height:+$('recHeight').value,limit:+$('recLimit').value,destination:$('recDestination').value.trim()};
        for(const k of ['autoAnalyze','autoClip','watch']) fields[k]=$('rec-'+k).checked;
        const result=await api('recorders',{source:name,options:fields});
        setStatus(result);
        prefs.close();refresh();schedule(800);
        toast(t('已保存来源设置','Recorder settings saved'));
      }catch(e){$('recError').textContent=e.message;}
      finally{$('recSave').disabled=false;}
    };
    prefs.showModal();
  }
  function update(info){
    if(!info) return;
    if(!shown && info.welcome && !info.safeMode) {shown=true;open(true);}
    const bar=$('sourceNotice');
    bar.hidden=!(info.safeMode||info.newFolders);
    if(!bar.hidden){
      const text=info.safeMode?t('安全模式 · 已暂停后台任务、自动扫描和封面生成。','Safe mode · Background tasks, automatic scans and new thumbnails are paused.'):
        t('发现 '+info.newFolders+' 个新的常用录像目录',info.newFolders+' new recording folders detected');
      bar.innerHTML=icon('folder')+'<span>'+text+'</span><span class="spacer"></span>'+
        (info.safeMode?'':'<button id="recReview" class="outline">'+t('查看','Review')+'</button><button id="recHide" class="square" aria-label="'+t('忽略','Dismiss')+'">'+icon('x')+'</button>');
      if(!info.safeMode){
        $('recReview').onclick=()=>{openSettings();open(false);};
        $('recHide').onclick=()=>api('discovery',{action:'dismiss'}).then(setStatus).catch(handle);
      }
    }
    if(finder.open) render();
  }
  window.addEventListener('archivestatus',e=>update(e.detail));
  window.addEventListener('languagechange',()=>update(lastStatus));
  window.addEventListener('audioprofilesaved',()=>{if($('settings').open) refresh();});
  window.clipSources={open,refresh};
  if(lastStatus) update(lastStatus);
})();
