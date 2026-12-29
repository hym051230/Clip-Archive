'use strict';

// A montage is a local draft. Only an explicit export writes to the export folder.
(() => {
  const dialog=$('montage'), browser=$('mixLibrary'), video=$('mixPreview');
  const value=id=>$(id).value;
  const preset=()=>value('mixPreset');
  const clipById=id=>library.get(id);
  const {studio,studioDraft,studioLimits}=window.clipDrafts;
  const {maxParts,maxSeconds,customSeconds,presets}=studioLimits;
  const layers=window.StudioLayers;
  const readLayers=s=>layers?.read(s)||{keyframes:[],captions:[],effects:[]};
  let sheet=readLayers(), live=null, useLive=false, testing=false, liveTimer;
  const canvas=$('mixCanvas');
  const isLayer=lane=>layers?.lanes.includes(lane);
  const controls=layers?.mount($('mixLayers'),{
    get:()=>({data:sheet,head,duration}),
    preview(extra,at){
      if(!ready || !dialog.open || planning)return;
      if(!live) enableLive();
      live?.pause();
      testing=true;
      live?.load({...liveModel(),...extra,head:at});
      $('mixNow').textContent=t('试看片段 · 点击添加或应用以保存','Preview only · Add or apply to save');
    },
    cancel:cancelTest,
    select:selectLayer,
    commit:commitLayer
  });
  function commitLayer(lane,next,at) {
    if(!ready || planning)return;
    sheet=next.layers;
    selection={lane,index:next.index};
    head=at;
    useLive=true;
    plan(true);
  }
  function selectLayer(lane,index,at){
    selection={lane,index};
    showPane('mixLayers');
    drawTracks();
    seekHead(at);
  }
  function refreshLayers(){
    if(controls && !$('mixLayers').hidden) {
      if(isLayer(selection.lane)) controls.show(selection.lane,selection.index);
      else controls.show();
    }
  }

  const transitions=()=>[
    ['cut',t('直接切换')],['fade',t('淡入淡出')],['crossfade',t('交叉溶解')],
    ['wipeleft',t('左擦除','Wipe left')],['slideright',t('右滑入','Slide right')],
    ['circleopen',t('圆形揭幕','Circle open')],['fadeblack',t('过黑','Dip to black')],
    ['fadewhite',t('闪白','Dip to white')]
  ];
  const compact=parts=>parts.map(({id,start,end,speed,volume,transition})=>({id,start,end,speed,volume,transition}));
  const pip=$('mixPip'), inspector=$('mixInspector');
  let selection={lane:'main',index:0}, overlays=[], duration=0, head=0, picker='batch';
  let redo=[], saved=null, renderId='', matched=0;
  const waves=new Map(), pending=[];
  let readers=0;
  function loadWaves() {
    while(readers<2 && pending.length) {
      const {id,done}=pending.shift();
      if(!dialog.open || !parts.some(p=>p.id===id)) {
        waves.delete(id);done(null);continue;
      }
      readers++;
      const read=async url=>{
        const r=await fetch(url);
        if(!r.ok) throw Error();
        return r.json();
      };
      (async()=>{
        const options=await read('/audio-options/'+id);
        const track=options.find(a=>a.recommended) || options[0];
        if(!track) return null;
        const data=await read('/timeline/'+id+'?audio='+track.index);
        return {duration:clipById(id)?.duration,peaks:data.peaks};
      })().then(done,()=>done(null)).finally(()=>{readers--;loadWaves();});
    }
  }
  function wave(id) {
    if(!waves.has(id)) {
      if(waves.size>=100) waves.delete(waves.keys().next().value);
      waves.set(id,new Promise(done=>pending.push({id,done})));
      loadWaves();
    }
    return waves.get(id);
  }
  const tracks=window.StudioTracks.mount($('mixTracks'),{
    wave,seek:seekHead,reorder:changeOrder,
    select(lane,index) {
      if(isLayer(lane))return selectLayer(lane,index,sheet[lane][index].at??sheet[lane][index].start);
      selection={lane,index};
      showPane(lane==='music'?'mixSound':'mixInspector');
      drawTracks(); inspect();
    },
    add(lane) {
      if(lane==='music') {showPane('mixSound');$('mixMusic').click();}
      else openBrowser(lane);
    },
    move(lane,index,at) {
      if(isLayer(lane)){
        showPane('mixLayers');
        return commitLayer(lane,layers.move(sheet,lane,index,at),at);
      }
      selection={lane,index};
      if(lane==='music') $('mixMusicAt').value=at.toFixed(4);
      else overlays[index].at=at;
      head=at;
      showPane(lane==='music'?'mixSound':'mixInspector');
      plan(true);
    }
  });
  function showPane(id) {
    controls?.stop();
    if(id!=='mixSound')desk?.stop();
    cancelTest();
    for(const button of all('#mixSettings [data-pane]')) {
      const visible=button.dataset.pane===id;
      button.setAttribute('aria-pressed',String(visible));
      $(button.dataset.pane).hidden=!visible;
    }
    $('mixSettings').scrollTop=0;
    if(id==='mixInspector')inspect();
    if(id==='mixSound')desk?.refresh();
    if(id==='mixVisuals')plus?.sync();
    if(id==='mixLayers'){
      if(ready && !live)enableLive();
      refreshLayers();
    }
  }
  for(const button of all('#mixSettings [data-pane]')) button.onclick=()=>showPane(button.dataset.pane);
  for(const opt of $('mixTransitionMs').options) {
    opt.value=opt.text;opt.text+=' ms';
  }
  function templates() {
    const last=value('mixTransition')||'cut';
    $('mixTransition').replaceChildren(...transitions().map(([key,label])=>new Option(label,key)));
    $('mixTransition').value=last;
    $('mixTemplates').innerHTML=transitions().map(([key,label])=>
      `<button data-effect="${key}" aria-pressed="${last===key}"><i></i>${label}</button>`).join('');
  }
  $('mixTemplates').onclick=e=>{
    const b=e.target.closest('button');
    if(!b || b.dataset.effect===value('mixTransition')) return;
    $('mixTransition').value=b.dataset.effect;
    $('mixTransition').onchange();
  };
  const localDay=d=>`${d.getFullYear()}-${two(d.getMonth()+1)}-${two(d.getDate())}`;
  let library=new Map(), filtered=[], manual=[], checked=new Set(), browsePage=1;
  let parts=[], history=[], music=null, pendingMusic=null, secondsLimit=60, request=0, timer;
  let customLimit=false;
  const invalidLimit=()=>customLimit && customSeconds(value('mixMinutes'))===null;
  function showLimit(custom=!presets.includes(secondsLimit)){
    customLimit=custom;
    $('mixCustom').hidden=!custom;
    $('mixMinutes').value=custom && secondsLimit%60===0?String(secondsLimit/60):'';
    for(const b of all('[data-seconds]')){
      b.setAttribute('aria-pressed',String(b.dataset.seconds===(custom?'custom':String(secondsLimit))));
    }
    updateLimitHint();
  }
  function updateLimitHint(){
    const invalid=invalidLimit();
    $('mixMinutesHint').hidden=!invalid;
    $('mixMinutes').setAttribute('aria-invalid',String(invalid));
    updateActions();
  }
  let ready=false, planning=false, importing=false, exporting=false;
  let projectSession=null, studioActive=false;
  let current=-1, continuous=false, sourceRatio=0;
  const desk=window.StudioWorkbench?.mount({
    current:()=>({parts,current,head}),lookup:clipById,
    pause:()=>stopPreview(),
    change:()=>{
      if(!ready||planning||!saved)return;
      history.push(saved);if(history.length>55)history.shift();
      redo=[];saved=snapshot();persist();updateActions();
      if(live&&!testing)live.load(liveModel());
    }
  });
  window.clipRhythm?.mount(rhythm=>plan(true,0,null,true,rhythm));
  const plus=window.StudioPlus?.mount({
    model:()=>({parts,duration,lookup:clipById,options:options(),project:projectSession?.project,head}),
    replan:()=>{if(ready&&!planning)plan(true);},
    enqueue:()=>render(false,true),
    restore:async previous=>{
      if(planning||!projectSession||!previous)return;
      const session=projectSession;
      if(session.pending&&!await session.pending)return;
      const {id,revision}=session.project;
      const old=await api('auto-project',{action:'revision',id,revision,previous});
      if(session!==projectSession||revision!==session.project.revision||!validSources(old.edit,old.sources))throw Error(sourceError());
      const initial=session.project.sources;
      session.project.sources=old.sources;
      try{await recoverDraft(old.edit,'mixVisuals');persist();}
      catch(e){session.project.sources=initial;throw e;}
    },
    draw:()=>{sizeFrame();if(live)live.load(liveModel());}
  });
  const options=()=>{
    const mode=preset();
    const manualMode=mode==='manual', selection=manualMode || mode==='filtered';
    return {
      ...readLayers(sheet),
      overlays:overlays.map(({id,start,end,at,width,corner})=>({id,start,end,at,width,corner})),
      transitionMs:+value('mixTransitionMs'),musicAt:+value('mixMusicAt'),musicStart:+value('mixMusicStart'),
      preset:selection?'selection':mode, game:value('mixGame'), filtered:mode==='filtered',
      character:mode==='character'?value('mixCharacter'):'',
      from:mode==='custom'?value('mixFrom'):'', to:mode==='custom'?value('mixTo'):'',
      favorite:$('mixFavorite').checked,
      ids:selection?(manualMode?manual:filtered):[],
      duration:secondsLimit, aspect:value('mixAspect'), fit:value('mixFit'),
      backdrop:plus?.key(),audioDesk:desk?.value(),
      quality:value('mixQuality'), transition:value('mixTransition'),
      intro:value('mixIntro').trim(), watermark:value('mixWatermark').trim(),
      music:music?.token||'', sync:!!music && $('mixSync').checked,
      gameVolume:Number(value('mixGameVolume')), musicVolume:Number(value('mixMusicVolume'))
    };
  };
  function updateActions() {
    const locked=planning || invalidLimit();
    const enabled=ready && parts.length>0 && !locked && !importing && !exporting;
    window.clipRhythm?.lock(!enabled);
    plus?.lock(!enabled);
    if($('audioWorkbench'))$('audioWorkbench').inert=locked||importing||exporting;
    $('mixExport').dataset.ready=String(enabled);
    $('mixTracks').inert=inspector.inert=$('mixLayers').inert=locked;
    $('mixAdd').disabled=!enabled || overlays.length>=6;
    $('mixAppend').disabled=locked || parts.length>=maxParts;
    $('mixRedo').disabled=planning || !redo.length;
    $('mixRender').disabled=$('mixExport').disabled=!enabled || currentJob.state==='running';
    $('mixRefresh').disabled=locked;
    $('mixUndo').disabled=planning || !history.length;
    $('mixLive').disabled=$('mixPlay').disabled=planning || !parts.length;
    $('mixMusic').disabled=$('mixMusicClear').disabled=importing;
  }
  function inScope(c) {
    return (value('mixGame')==='all' || c.game===value('mixGame')) && (!$('mixFavorite').checked || c.favorite);
  }
  function sourceFields() {
    const mode=preset();
    $('mixPreset').querySelector('option[value="filtered"]').textContent=t('当前筛选')+' · '+num(filtered.length);
    $('mixDates').hidden=mode!=='custom';
    $('mixCharacterField').hidden=mode!=='character';
    $('mixPick').hidden=mode!=='manual';
    $('mixPick').textContent=manual.length?t(`更改手选 · 已选 ${manual.length} 条`,`Edit picks · ${manual.length} selected`):t('选择录像');
    if (mode==='character') {
      const list=$('mixCharacter'), last=list.value || $('character').value;
      const names=[...new Set(clips.filter(inScope).map(c=>c.character).filter(Boolean))].sort((a,b)=>a.localeCompare(b,'zh'));
      list.replaceChildren(...names.map(s=>new Option(s,s)));
      if(names.includes(last)) list.value=last;
      if(!names.length) list.add(new Option(t('无已标注角色'),''));
    }
  }
  function launch(filteredMode, rows=filteredClips, handpicked=false) {
    if(dialog.open || studioActive)return;
    studioActive=true;
    library=new Map(clips.map(c=>[c.id,c]));
    templates();
    showPane('mixSources');
    notice('');
    const resume=!filteredMode && saved?.parts.length && saved.sources.every(({id,size,mtime})=>{
      const c=clipById(id);
      return c && c.size===size && c.mtime===mtime;
    });
    let original=clips, latest=library;
    studio.open('studio',id=>{
      if(original!==clips) {original=clips;latest=new Map(clips.map(c=>[c.id,c]));}
      const prev=clipById(id),current=latest.get(id);
      return current && prev && current.mtime===prev.mtime && current.size===prev.size?current:null;
    },recoverDraft,resume && saved.persisted);
    if(resume && (!saved.persisted || studio.saved)) {
      dialog.showModal();
      restore(saved);showJob();return;
    }
    saved=null;history=[];redo=[];sheet=readLayers();
    if(value('mixFit')==='image')$('mixFit').value='blur';
    desk?.restore();plus?.restore();
    filtered=rows.map(c=>c.id);
    manual=manual.filter(id=>library.has(id));
    if (!$('mixFrom').value) {
      const d=new Date();
      $('mixTo').value=localDay(d);
      d.setDate(d.getDate()-6);
      $('mixFrom').value=localDay(d);
    }
    const mode=$('mixPreset');
    if (filteredMode) {
      mode.value=handpicked?'manual':'filtered';
      if(handpicked)manual=filtered.slice();
      $('mixGame').value='all';
      $('mixFavorite').checked=false;
    }
    $('mixMusicAt').value=0;
    showLimit();
    musicInfo(); sourceFields();
    dialog.showModal();
    dialog.scrollTop=$('mixSettings').scrollTop=0;
    showJob();
    plan(false,0,null,false);
  }
  $('montageOpen').onclick=()=>launch(false);
  $('montageFiltered').onclick=()=>launch(true);
  window.mixHighlights=rows=>launch(true,rows);
  window.mixHandpicked=rows=>launch(true,rows,true);

  // Auto Edit owns a separate timeline per project. Park the normal Studio
  // session (including an uncommitted draft and its live music handle) while
  // editing one of them. Never open or overwrite the shared draft slot here.
  function validSources(edit,sources){
    if(!edit || !Array.isArray(sources))return false;
    const ids=new Set([...edit.body.parts,...edit.body.overlays].map(p=>p.id));
    if(ids.size!==sources.length)return false;
    const current=projectSession?.libraryRef===clips?library:new Map(clips.map(c=>[c.id,c]));
    return sources.every(s=>{
      const c=current.get(s?.id);
      return c && ids.delete(c.id) && s.mtime===c.mtime && s.size===c.size;
    });
  }
  function projectStatus(session,message,failed=false){
    if(session!==projectSession)return;
    session.label.textContent=session.project.name+' · '+message;
    session.retry.hidden=session.discard.hidden=!failed;
    session.bar.classList.toggle('pending',failed);
  }
  const projectSaved=()=>t('已保存到自动剪辑','Saved to Auto Edit');
  const sourceError=()=>t('原片缺失或已更改，请重新扫描。','Source missing or changed. Rescan your library.');
  window.mixAutoProject=async(project,pane='edit')=>{
    // HTML closes a dialog synchronously, then dispatches close on the next
    // frame. Reopening immediately must wait for the old session's teardown.
    if(!dialog.open && studioActive)await new Promise(done=>dialog.addEventListener('close',done,{once:true}));
    if(dialog.open || studioActive || importing || exporting)return false;
    let reviewed;
    try {reviewed=window.clipDrafts.reviewStudio(project.edit);} catch {throw Error(sourceError());}
    if(!/^[0-9a-f]{32}$/.test(project.id) || !validSources(reviewed,project.sources))throw Error(sourceError());
    const parked={saved,history,redo,filtered,manual,music,pendingMusic,secondsLimit,hasIntro,
      fields:Object.fromEntries(draftFields.map(id=>[id,value(id)])),
      sync:$('mixSync').checked,favorite:$('mixFavorite').checked};
    const bar=document.createElement('div'), label=document.createElement('span'), retry=document.createElement('button');
    bar.id='mixProjectStatus';bar.className='draft-status';
    label.setAttribute('role','status');
    retry.textContent=t('重试保存','Retry save');
    retry.onclick=()=>{if(!planning)persist();};
    const discard=document.createElement('button');
    discard.textContent=t('放弃更改并关闭','Close without saving');
    discard.onclick=()=>{if(!planning)dialog.close();};
    bar.append(label,retry,discard);
    inspector.before(bar);
    studioActive=true;
    const session=projectSession={project,parked,bar,label,retry,discard,serial:0,loading:true,libraryRef:clips};
    projectStatus(session,t('正在打开…','Opening…'));
    library=new Map(clips.map(c=>[c.id,c]));
    saved=music=pendingMusic=null;
    ready=false;parts=[];overlays=[];history=[];redo=[];sheet=readLayers();
    filtered=filteredClips.map(c=>c.id);
    templates();showPane('mixInspector');notice('');
    $('mixSummary').textContent='';
    $('mixPlaceholder').querySelector('strong').textContent=t('正在整理选段…');
    dialog.showModal();
    dialog.scrollTop=0;
    try{
      await recoverDraft(reviewed,pane==='audio'?'mixSound':'mixInspector');
      if(session!==projectSession || !dialog.open)return false;
      session.loading=false;
      projectStatus(session,projectSaved());
      if(!pendingMusic)notice('');
      showJob();
      return true;
    }catch(error){
      if(session!==projectSession || !dialog.open)return false;
      dialog.close();
      throw error;
    }
  };
  function leaveProject(){
    const {bar,parked}=projectSession;
    projectSession=null;
    bar.remove();
    ({saved,history,redo,filtered,manual,music,pendingMusic,secondsLimit,hasIntro}=parked);
    for(const [id,val] of Object.entries(parked.fields)) $(id).value=val;
    desk?.restore(saved?.audioDesk);plus?.restore(saved?.backdrop);
    for(const type of ['Game','Music']) $('mix'+type+'Value').textContent=value('mix'+type+'Volume')+'%';
    $('mixFavorite').checked=parked.favorite;
    $('mixSync').checked=parked.sync;
    showLimit();
    parts=[];overlays=[];duration=head=0;sheet=readLayers();ready=false;
    selection={lane:'main',index:0};
    musicInfo();notifyMusic();
  }
  // An inline trim can trigger a server validation when the field loses
  // focus to the close button. Finish that validation before dismissing.
  function deferClose(e){
    if(!projectSession || projectSession.loading)return;
    if(delayedSave)persist();
    if(!planning && !projectSession.saving && projectSession.retry.hidden)return;
    e.preventDefault();e.stopPropagation();
    if(planning || projectSession.saving)projectSession.closeRequested=true;
    else projectSession.retry.focus();
  }
  dialog.addEventListener('cancel',deferClose);
  dialog.addEventListener('click',e=>{if(e.target.closest('[data-close]'))deferClose(e);});
  dialog.onclose=()=>{
    studioActive=false;
    desk?.stop();
    controls?.stop();
    useLive=false;
    if(projectSession)leaveProject();
    else {
      if(!planning && studio.saved && saved?.persisted) persist();
      studio.close();
    }
    request++;planning=false;
    $('mixSettings').inert=false;
    tracks.clear();waves.clear();
    pip.pause();pip.removeAttribute('src');delete pip.dataset.clip;pip.load();
    clearTimeout(timer);
    stopPreview(true);
    showJob();
  };

  function notice(text,error=false) {
    $('mixNotice').textContent=text;
    $('mixNotice').classList.toggle('error',error);
  }
  function validate(body) {
    if (body.preset==='selection') {
      if (!body.ids.length) return preset()==='manual'?t('请先选择录像。'):t('当前筛选没有录像，请返回片段库调整筛选。');
      if (body.ids.length>20000) return t('请缩小范围，一次最多选择 20,000 条录像。');
    }
    if (body.preset==='character' && !body.character) return t('未找到已标注的角色，请调整游戏或收藏筛选。');
    if (body.preset==='custom' && (!body.from || !body.to || body.from>body.to)) return t('请选择有效的起止日期，结束日期应不早于起始日期。');
    return '';
  }

  // Only validated drafts enter history. The server is authoritative for frame offsets.
  const copyItems=list=>list.map(p=>({...p}));
  const draftFields=['mixTransition','mixTransitionMs','mixIntro','mixMusicAt','mixMusicStart',
    'mixPreset','mixGame','mixCharacter','mixFrom','mixTo','mixAspect','mixFit','mixQuality',
    'mixWatermark','mixGameVolume','mixMusicVolume'];
  function snapshot() {
    const sources=[...new Set([...parts,...overlays].map(p=>p.id))].map(id=>{
      const {size,mtime}=clipById(id);
      return {id,size,mtime};
    });
    return {parts:copyItems(parts),overlays:copyItems(overlays),...readLayers(sheet),duration,selection:{...selection},head,
      audioDesk:desk?.value(),backdrop:plus?.key(),
      fields:Object.fromEntries(draftFields.map(id=>[id,value(id)])),music,pendingMusic,manual,secondsLimit,sources,
      sync:$('mixSync').checked,favorite:$('mixFavorite').checked,matched};
  }
  function restore(s) {
    sheet=readLayers(s);
    parts=copyItems(s.parts);overlays=copyItems(s.overlays);duration=s.duration;
    selection={...s.selection};head=s.head;music=s.music;manual=s.manual;secondsLimit=s.secondsLimit;
    pendingMusic=s.pendingMusic;
    for(const [id,val] of Object.entries(s.fields)) $(id).value=val;
    desk?.restore(s.audioDesk);plus?.restore(s.backdrop);
    for(const type of ['Game','Music']) $('mix'+type+'Value').textContent=value('mix'+type+'Volume')+'%';
    $('mixFavorite').checked=s.favorite;
    $('mixSync').checked=s.sync;
    matched=s.matched;
    hasIntro=!!value('mixIntro').trim();
    sourceFields();
    $('mixCharacter').value=s.fields.mixCharacter;
    showLimit();
    templates();musicInfo();notifyMusic();
    ready=parts.length>0;
    saved=s;
    summary();
    if(!planning) refreshEditor();
  }
  let delayedSave;
  function persist() {
    clearTimeout(delayedSave);delayedSave=null;
    if(!saved?.parts.length) return;
    saved.head=head;
    const edit=studioDraft(saved);
    if(projectSession){
      const session=projectSession, serial=++session.serial;
      const sources=saved.sources;
      session.saving=true;
      projectStatus(session,t('正在保存…','Saving…'));
      session.pending=(async()=>{
        try {
          if(!validSources(edit,sources))throw Error(sourceError());
          if(edit.body.intro!==saved.fields.mixIntro || edit.body.watermark!==saved.fields.mixWatermark)
            throw Error(t('片头和水印中不能包含文件路径。','Remove file paths from the intro and watermark.'));
          await window.autoEditSave(session.project,edit,sources);
          if(session.serial===serial && projectSession===session){
            session.saving=false;
            projectStatus(session,projectSaved());
            if(session.closeRequested && !planning)dialog.close();
          }
          return true;
        }catch(error){
          if(session.serial===serial){
            session.saving=session.closeRequested=false;
            const message=t('作品未保存。','Project not saved. ')+error.message;
            if(projectSession===session)projectStatus(session,message,true);
            else toast(message);
          }
          return false;
        }
      })();
      return;
    }
    studio.save(edit);
    saved.persisted=studio.saved;
  }
  async function recoverDraft(edit,pane='mixSources') {
    // Re-run the normal server validation before putting anything from WebView
    // storage on the timeline. Titles and exact frame offsets come from here.
    const seq=++request;
    clearTimeout(timer);
    stopPreview(true);
    planning=true;
    $('mixSettings').inert=true;
    updateActions();
    try {
      const reviewed=window.clipDrafts.reviewStudio(edit);
      const {body,head:cursor,music:relink}=reviewed;
      const result=await api('montage-plan',body);
      if(!dialog.open || seq!==request || !result.parts.length) throw Error();
      if(projectSession && !validSources(reviewed,projectSession.project.sources)) throw Error(sourceError());
      parts=result.parts;overlays=result.overlays;sheet=readLayers(result);
      duration=result.duration;matched=result.matched;head=Math.min(cursor,duration);
      music=null;pendingMusic=relink;manual=body.ids;secondsLimit=body.duration;
      selection={lane:'main',index:0};
      const item=snapshot();
      item.audioDesk=body.audioDesk;item.backdrop=body.backdrop;
      Object.assign(item.fields,{
        mixPreset:'manual',mixGame:'all',mixCharacter:'',mixTransition:body.transition,
        mixTransitionMs:body.transitionMs,mixIntro:body.intro,mixWatermark:body.watermark,
        mixAspect:body.aspect,mixFit:body.fit,mixQuality:body.quality,
        mixGameVolume:body.gameVolume,mixMusicVolume:body.musicVolume,mixMusicAt:0,mixMusicStart:0
      });
      history=[];redo=[];
      restore({...item,sync:false,favorite:false,persisted:true});
      showPane(pane);
      notice(relink?t('草稿已恢复。请在「声音」中重新选择本地配乐。','Draft restored. Reconnect local music under Audio.'):
        t('已按原始剪辑顺序恢复草稿。','Draft restored in the original clip order.'));
    } finally {
      if(dialog.open && seq===request) {
        planning=false;
        $('mixSettings').inert=false;
        refreshEditor();
      }
    }
  }
  function summary() {
    $('mixScope').textContent=t(`匹配 ${num(matched)} 条`,`${num(matched)} matched`);
    $('mixSummary').textContent=parts.length?
      `${segmentLabel(parts.length)} · ${duration.toFixed(2)} / ${secondsLimit} ${t('秒')}`:t('未选出片段');
    window.clipIntegrity?.studio(parts,(i,at)=>{selection={lane:'main',index:i};seekHead(at);});
  }
  function plan(keep=false,delay=0,focus=null,remember=true,rhythm=null) {
    if(invalidLimit()){
      showPane('mixSources');
      $('mixMinutes').focus();
      return;
    }
    const seq=++request;
    controls?.stop();
    clearTimeout(timer);
    stopPreview(true);
    planning=true;
    ready=false;
    if(!keep) {
      parts=[];overlays=[];duration=0;head=0;sheet=readLayers();
      selection={lane:'main',index:0};
      $('mixScope').textContent='';
    }
    $('mixSummary').textContent=t('正在选片…');
    $('mixPlaceholder').querySelector('strong').textContent=t('正在整理选段…');
    notice('');
    updateActions();
    timer=setTimeout(async()=>{
      const body=options();
      if(rhythm)body.rhythm=rhythm;
      if(keep && parts.length) body.parts=compact(parts);
      const problem=validate(body);
      try {
        if(problem) throw Error(problem);
        const result=await api('montage-plan',body);
        if(seq!==request || !dialog.open) return;
        if(projectSession && !result.parts.length)throw Error(t(result.warning)||t('未选出片段'));
        parts=result.parts;overlays=result.overlays;sheet=readLayers(result);
        window.clipRhythm?.applied(result.rhythm);if(result.rhythm)templates();
        duration=result.duration;
        ready=parts.length>0;
        if(!keep) head=parts[0]?.offset||0;
        if(focus!=null && parts.length) {
          const index=Math.min(focus,parts.length-1);
          selection={lane:'main',index};head=parts[index].offset;
        }
        head=Math.min(head,duration);
        matched=result.matched;
        const hint=[t(result.warning)];
        if(body.sync && !body.parts) hint.push(result.synced?t(`已对齐 ${result.synced} 个节拍`,`Synced to ${result.synced} beats.`):t('没有合适的节拍，保留原切点。'));
        if(!ready && !result.warning) hint.push(t('没有合适的选段，请调整范围或手选片段。'));
        notice(hint.filter(Boolean).join(' '));
        summary();
        if(saved) {
          history.push(saved);if(history.length>55) history.shift();
        }
        redo=[];saved=snapshot();
        if(remember && ready) persist();
      } catch(error) {
        if(seq!==request || !dialog.open) return;
        if(projectSession)projectSession.closeRequested=false;
        if(saved && (keep || (!problem && saved.parts.length))) restore(saved);
        else $('mixSummary').textContent=t('请调整选片');
        notice(error.message,true);
      } finally {
        if(seq===request && dialog.open) {
          planning=false;
          refreshEditor();
        }
      }
    },delay);
  }
  function drawTracks() {
    const {gameVolume,musicVolume,musicAt,musicStart,transition,intro}=options();
    tracks.render({parts,overlays,...sheet,duration,intro:!!intro,gameVolume,musicVolume,musicAt,musicStart,
      music,selection,time:head,transition});
  }
  function refreshEditor() {
    if(!$('mixSound').hidden)desk?.refresh();
    plus?.sync();
    sourceRatio=ratios.get(parts[0]?.id)||0;
    stopPreview(true);
    $('mixPlaceholder').querySelector('strong').textContent=t('暂时没有选段');
    inspect();drawTracks();updateActions();refreshLayers();
    if(parts.length && useLive)return enableLive();
    if(parts.length) seekHead(head);
  }
  function changeOrder(from,to) {
    if(planning || !parts[from] || from===to) return;
    if(parts.length===1 && to==null) return toast(t('至少保留一个主片段。','Keep at least one video clip.'));
    const [part]=parts.splice(from,1);
    if(to!=null) parts.splice(to,0,part);
    plan(true,0,to??from);
  }
  function stepHistory(from,to) {
    if(planning || !from.length) return;
    if(saved) to.push(saved);
    notice('');
    restore(from.pop());
    persist();
  }
  $('mixUndo').onclick=()=>stepHistory(history,redo);
  $('mixRedo').onclick=()=>stepHistory(redo,history);
  $('mixRefresh').onclick=()=>plan(false);
  $('mixAdd').onclick=()=>openBrowser('overlay');
  $('mixAppend').onclick=()=>openBrowser('main');
  dialog.addEventListener('keydown',e=>{
    if(!['INPUT','TEXTAREA','SELECT'].includes(e.target.tagName) && (e.ctrlKey || e.metaKey)) {
      const key=e.key.toLowerCase();
      if(!['y','z'].includes(key)) return;
      e.preventDefault();
      $(e.shiftKey || key==='y'?'mixRedo':'mixUndo').click();
    }
  });

  function inspect() {
    const layer=selection.lane==='overlay', i=selection.index;
    const part=layer?overlays[i]:selection.lane==='main'?parts[i]:null;
    if(!part) {
      inspector.innerHTML=`<p>${t('在时间轴上选择要编辑的片段。','Select a clip in the timeline to edit it.')}</p>`;
      return;
    }
    const field=(key,label,min=0,max=clipById(part.id)?.duration,step=.01)=>
      `<label>${label}<input type="number" data-field="${key}" step="${step}" min="${min}" max="${max}"
       value="${+part[key].toFixed(4)}"></label>`;
    const select=(key,label,choices,disabled=false)=>`<label>${label}<select data-field="${key}" ${disabled?'disabled':''}>`+
      choices.map(([v,l])=>`<option value="${v}" ${v===(part[key]??'')?'selected':''}>${l}</option>`).join('')+'</select></label>';
    const controls=layer?
      field('at',t('插入位置（秒）'),0,duration)+field('width',t('宽度 (%)','Width (%)'),20,50,1)+
      select('corner',t('位置','Corner'),[['tl',t('左上','Top left')],['tr',t('右上','Top right')],
        ['bl',t('左下','Bottom left')],['br',t('右下','Bottom right')]]):
      select('speed',t('速度','Speed'),[.25,.5,.75,1,1.5,2].map(v=>[v,`${v}×`]))+
      field('volume',t('片段原声 (%)','Clip audio (%)'),0,100,1)+
      select('transition',t('入场转场','Transition in'),[['',t('跟随全局','Use global')],...transitions()],!i);
    inspector.innerHTML=`<legend>${layer?'V2':'V1'} · ${two(i+1)} ／ ${(part.frames/60).toFixed(2)} ${t('秒')}</legend>
      <strong title="${esc(part.title)}">${esc(part.title)}</strong>
      <div class="mix-two">${field('start',t('原片入点（秒）','Source in (s)'))}${field('end',t('原片出点（秒）','Source out (s)'))}${controls}</div>
      <div class="row">
        ${layer?'':`<button data-op="split" class="outline">${t('在播放头切分','Split at playhead')}</button>
        <button data-op="copy" class="outline">${t('复制','Duplicate')}</button>`}
        <button data-op="remove" class="subtle" ${!layer && parts.length===1?'disabled':''}>${t('移除','Remove')}</button>
      </div>
      <p>${layer?t('画中画为静音视频。拖动 V2 调整出现时间。','Overlays are muted. Drag on V2 to set the start time.'):
        t('原声跟随变速，片段音量与全局音量相乘。切分处默认直接切换。','Audio follows clip speed. Clip gain scales the game volume. Splits use a direct cut.')}</p>`;
  }
  inspector.onchange=e=>{
    const key=e.target.dataset.field, {lane,index}=selection;
    if(!key || planning) return;
    const p=(lane==='overlay'?overlays:parts)[index], val=e.target.value;
    if(key==='transition' && !val) delete p.transition;
    else if(['transition','corner'].includes(key)) p[key]=val;
    else if(val && Number.isFinite(+val)) {
      // Jump to a later source window in one operation, even in a short overlay.
      if(key==='start' && +val>=p.end) {
        p.end=Math.min(clipById(p.id).duration,+val+(p.end-p.start));
      }
      p[key]=+val;
    }
    else return inspect();
    if(lane==='overlay') head=p.at;
    plan(true,0,lane==='main'?index:null);
  };
  inspector.onclick=e=>{
    const op=e.target.closest('button')?.dataset.op;
    if(!op || planning) return;
    const {lane,index}=selection;
    if(lane==='overlay') {
      overlays.splice(index,1);
      plan(true,0,Math.max(current,0));return;
    }
    if(op==='remove') return changeOrder(index,null);
    if(parts.length>=maxParts) return toast(t('请选择 1 至 180 个片段。'));
    const p=parts[index], other={...p};
    if(op==='split') {
      const at=p.start+(head-p.offset)*p.speed;
      if(at-p.start<.1 || p.end-at<.1) return toast(t('请把播放头移到所选片段内，两端各保留至少 0.1 秒。','Move the playhead inside the selected clip, leaving 0.1 s on each side.'));
      p.end=other.start=at;
      other.transition='cut';
    }
    parts.splice(index+1,0,other);
    plan(true,0,index+1);
  };

  function updatePip() {
    const p=overlays.find(o=>head>=o.at && head<o.at+o.frames/60);
    pip.hidden=!p;
    if(!p) {pip.pause();return;}
    if(pip.dataset.clip!==p.id) {
      pip.dataset.clip=p.id;pip.src='/video/'+encodeURIComponent(p.id);
    }
    const at=p.start+head-p.at;
    if(pip.readyState && Math.abs(pip.currentTime-at)>(video.paused ? .025 : .15)) pip.currentTime=at;
    if(video.paused || switching) pip.pause();
    else if(pip.paused) pip.play().catch(()=>{});
    const [y,x]=p.corner;
    Object.assign(pip.style,{width:p.width+'%',top:y==='t'?'2.5%':'auto',bottom:y==='b'?'2.5%':'auto',
      left:x==='l'?'2.5%':'auto',right:x==='r'?'2.5%':'auto',objectPosition:(x==='l'?'left':'right')+' '+(y==='t'?'top':'bottom')});
  }
  pip.onloadedmetadata=updatePip;
  function seekHead(at) {
    cancelTest();
    head=Math.max(0,Math.min(duration,at));
    if(saved && !planning) {saved.head=head;saved.selection={...selection};}
    tracks.seek(head);
    controls?.timeChanged(head);
    if(live){live.pause();live.seek(head);return;}
    if(!parts.length) return;
    let i=parts.length-1;
    while(i>0 && parts[i].offset>head) i--;
    const p=parts[i];
    const pos=Math.min(p.end-.001,p.start+Math.max(0,head-p.offset)*p.speed);
    if(i!==current) preview(i,false,false,pos);
    else if(switching) pendingSeek=pos;
    else {stopPreview();finished=false;video.currentTime=pos;}
    updatePip();
  }
  function followHead() {
    const part=parts[current];
    if(!part || switching || video.paused || video.seeking) return;
    head=Math.max(part.offset,Math.min(duration,part.offset+(video.currentTime-part.start)/part.speed));
    controls?.timeChanged(head);
    tracks.seek(head);updatePip();
  }

  const liveModel=()=>({...options(),parts,overlays,music,duration,head});
  function cancelTest(){
    if(!testing)return;
    testing=false;
    if(live){live.load(liveModel());liveStatus(live.state);}
  }
  function liveStatus(state){
    const playing=state==='playing'||state==='buffering';
    $('mixLive').textContent=playing?t('暂停预览','Pause'):state==='ended'?t('重新播放','Replay'):t('实时预览','Live preview');
    $('mixLive').setAttribute('aria-pressed',String(playing));
    if(testing)return;
    const titles={playing:t('实时播放','Live'),buffering:t('正在缓冲…','Buffering…'),
      paused:t('实时预览','Live preview'),ended:t('播放结束','End of preview'),error:t('请改用合成预览','Try a rendered preview')};
    $('mixNow').textContent=titles[state]||titles.paused;
  }
  function releaseLive(){
    clearTimeout(liveTimer);
    live?.close();
    live=null;
    testing=false;
    canvas.hidden=true;
    $('mixLive').textContent=t('实时预览','Live preview');
    $('mixLive').setAttribute('aria-pressed','false');
    $('mixHint').textContent=t('原片使用默认音轨。合成预览包含片头、转场、画中画与混音。');
  }
  function enableLive(){
    if(!window.StudioLive || !ready || !parts.length || live)return;
    stopPreview(true);
    useLive=true;
    $('mixPlaceholder').hidden=true;
    canvas.hidden=false;
    $('mixHint').textContent=t('实时预览近似成片。完整混音和画面请用合成预览。','Live playback is approximate. Render a preview for the final mix and picture.');
    live=window.StudioLive.create({
      canvas,onState:liveStatus,
      onError(message){$('mixHint').textContent=message;},
      onTime(time){
        head=time;
        tracks.seek(time);
        controls?.timeChanged(time);
        if(saved && !planning && !testing)saved.head=time;
      }
    });
    liveStatus('paused');
    live.load(liveModel());
  }
  function toggleLive(){
    if(!ready || planning || !parts.length)return;
    if(!live)enableLive();
    if(live?.playing)live.pause();
    else live?.play();
  }
  $('mixLive').onclick=toggleLive;
  canvas.onclick=toggleLive;
  dialog.addEventListener('keydown',event=>{
    if(event.code==='Space' && !event.repeat && !event.ctrlKey && !event.metaKey &&
       !event.target.closest('input,textarea,button,select,[contenteditable]')){
      event.preventDefault();toggleLive();
    }
  });

  const monitor=$('mixMonitor'), backdrop=$('mixBackdrop'), frame=$('mixFrame');
  const ratios=new Map();
  let pendingSeek=null;
  let previewGeneration=0, frameHandle, finished=false, switching=false;
  function aspect() {
    const setting=value('mixAspect');
    if(setting==='source') return sourceRatio || video.videoWidth/video.videoHeight || 16/9;
    const [w,h]=setting.split(':').map(Number);
    return w/h;
  }
  function sizeFrame() {
    if(frame.hidden) return;
    const ratio=aspect(), width=Math.min(monitor.clientWidth,monitor.clientHeight*ratio);
    frame.style.width=width+'px';
    frame.style.height=width/ratio+'px';
    const fit=value('mixFit');
    video.style.objectFit=fit==='cover'?'cover':fit==='stretch'?'fill':'contain';
    frame.style.background=fit==='image'&&plus?.key()?`center / cover url("/studio-bg/${plus.key()}")`:'';
    backdrop.hidden=fit!=='blur';
    $('mixMark').textContent=value('mixWatermark').trim();
    $('mixMark').style.fontSize=Math.max(9,width*.021)+'px';
    paint();
  }
  new ResizeObserver(sizeFrame).observe(monitor);
  function paint() {
    if(!backdrop.hidden && video.readyState>=2) {
      backdrop.getContext('2d').drawImage(video,0,0,backdrop.width,backdrop.height);
    }
  }
  function stopPreview(release=false) {
    live?.pause();
    if(release)releaseLive();
    continuous=false;
    video.pause();pip.pause();
    $('mixPlay').innerHTML=icon('play')+t('原片连播');
    if(frameHandle!=null) video.cancelVideoFrameCallback?.(frameHandle);
    frameHandle=null;
    if(release) {
      previewGeneration++;
      switching=false;
      current=-1;
      video.onloadedmetadata=video.onerror=null;
      video.removeAttribute('src');
      video.load();
      frame.hidden=true;
      $('mixPlaceholder').hidden=false;
      $('mixNow').textContent=t('选段预览');
    }
  }
  function preview(i,play=false,chain=false,at=null) {
    if(!dialog.open || !parts[i]) return;
    stopPreview();
    pendingSeek=at;
    switching=true;
    const seq=++previewGeneration;
    const part=parts[i], src='/video/'+encodeURIComponent(part.id);
    current=i;
    if(!$('mixSound').hidden)desk?.refresh();
    finished=false;
    continuous=chain;
    if(at==null) {head=part.offset;tracks.seek(head);}
    $('mixNow').textContent=`${two(i+1)} / ${two(parts.length)}　${part.title || clipById(part.id)?.title || ''}`;
    $('mixPlay').innerHTML=chain?t('暂停连播'):icon('play')+t('原片连播');
    frame.hidden=false;
    $('mixPlaceholder').hidden=true;
    backdrop.getContext('2d').clearRect(0,0,backdrop.width,backdrop.height);
    video.volume=Number(value('mixGameVolume'))*part.volume/10000;
    const c=clipById(part.id);
    video.poster=c?imageUrl(c,'thumb'):'';
    video.onerror=()=>{
      if(seq!==previewGeneration) return;
      stopPreview();
      $('mixNow').textContent=t('浏览器无法预览此原片，仍可尝试导出');
    };
    video.onloadedmetadata=()=>{
      if(seq!==previewGeneration) return;
      switching=false;
      if(video.videoHeight) ratios.set(part.id,video.videoWidth/video.videoHeight);
      if(i===0) sourceRatio=ratios.get(part.id)||0;
      sizeFrame();
      video.currentTime=pendingSeek??part.start;
      video.playbackRate=part.speed;
      updatePip();
      if(play) video.play().catch(()=>{
        if(seq!==previewGeneration) return;
        stopPreview();
        $('mixNow').textContent=t('无法自动播放，请点击播放器重试。');
      });
    };
    video.src=src;
    sizeFrame();
  }
  function checkEnd() {
    if(!dialog.open || !parts[current] || video.seeking || finished || switching) return;
    if(video.ended || video.currentTime>=parts[current].end) {
      finished=true;
      if(continuous && current<parts.length-1) preview(current+1,true,true);
      else stopPreview();
    }
  }
  function tick() {
    frameHandle=null;
    if(video.paused) return;
    paint();followHead();
    checkEnd();
    if(!video.paused) frameHandle=video.requestVideoFrameCallback?.(tick);
  }
  video.onplaying=()=>{if(frameHandle==null) tick();};
  video.onpause=()=>{
    pip.pause();
    if(frameHandle!=null) video.cancelVideoFrameCallback?.(frameHandle);
    frameHandle=null;
    // Changing the source queues a pause from the previous clip.
    if(!switching && !video.ended) {
      continuous=false;
      $('mixPlay').innerHTML=icon('play')+t('原片连播');
    }
  };
  video.onplay=()=>{
    const part=parts[current];
    if(!part || switching) return;
    if(finished || video.currentTime<part.start || video.currentTime>=part.end) video.currentTime=part.start;
    finished=false;
  };
  video.onseeked=()=>{
    const part=parts[current];
    if(!switching && part && video.currentTime+.04<part.start) video.currentTime=part.start;
    if(!switching && part && video.paused && Math.abs(part.start+(head-part.offset)*part.speed-video.currentTime)>.05 && head>=part.offset) {
      head=Math.min(duration,part.offset+(video.currentTime-part.start)/part.speed);
      tracks.seek(head);updatePip();
    }
    paint();
  };
  video.onended=checkEnd;
  video.ontimeupdate=()=>{
    if(!video.requestVideoFrameCallback) {paint();followHead();}
    checkEnd();
  };
  $('mixPlay').onclick=()=>{
    if(live){useLive=false;releaseLive();}
    if(continuous) stopPreview();
    else preview(0,true,true);
  };
  for(const id of ['mixFit','mixAspect']) $(id).onchange=sizeFrame;
  $('mixWatermark').oninput=sizeFrame;
  for(const id of ['mixPreset','mixGame','mixFavorite','mixCharacter','mixFrom','mixTo']) {
    $(id).onchange=()=>{
      sourceFields();
      if(id==='mixPreset' && preset()==='manual' && !manual.length) openBrowser();
      plan(false,120);
    };
  }
  for(const b of all('[data-seconds]')) b.onclick=()=>{
    if(b.dataset.seconds==='custom'){
      if(!customLimit)showLimit(true);
      $('mixMinutes').focus();
      $('mixMinutes').select();
      return;
    }
    const changed=secondsLimit!==Number(b.dataset.seconds);
    secondsLimit=Number(b.dataset.seconds);
    showLimit(false);
    if(changed)plan(false);
  };
  // Rebuild only after a complete entry, never on the first digit of 10–15.
  $('mixMinutes').oninput=updateLimitHint;
  $('mixMinutes').onkeydown=e=>{
    if(e.key==='Enter'){e.preventDefault();e.target.blur();}
  };
  $('mixMinutes').onchange=()=>{
    if(!customLimit)return;
    updateLimitHint();
    const next=customSeconds(value('mixMinutes'));
    if(next===null || next===secondsLimit)return;
    secondsLimit=next;
    plan(false);
  };
  let hasIntro=false;
  $('mixIntro').oninput=()=>{
    const hasTitle=!!value('mixIntro').trim();
    if(hasTitle!==hasIntro) {
      hasIntro=hasTitle;
      // Keep the selected ranges and validate the new duration with the title.
      plan(parts.length>0,300);
    } else if(saved && !planning) saved.fields.mixIntro=value('mixIntro');
  };
  for(const id of ['mixTransition','mixTransitionMs','mixMusicStart','mixMusicAt']) $(id).onchange=()=>{
    if(id==='mixTransition') templates();
    plan(parts.length>0);
  };
  $('mixSync').onchange=()=>{if(saved) saved.sync=$('mixSync').checked;};
  // These controls don't change cut boundaries and need no server round trip.
  for(const id of ['mixFit','mixAspect','mixQuality','mixWatermark','mixIntro','mixGameVolume','mixMusicVolume','mixSync']) {
    const direct=$(id).tagName==='SELECT'||id==='mixSync';
    if(!direct)$(id).addEventListener('change',()=>{if(delayedSave)persist();});
    $(id).addEventListener(direct?'change':'input',()=>{
      if(!ready || planning || !saved) return;
      if(id==='mixFit'&&value('mixFit')==='image'&&!plus?.key())return;
      if(id!=='mixSync') saved.fields[id]=value(id);
      if(live) {
        clearTimeout(liveTimer);
        liveTimer=setTimeout(()=>{if(live&&!testing)live.load(liveModel());},80);
      }
      if(projectSession&&!direct){
        clearTimeout(delayedSave);
        delayedSave=setTimeout(persist,450);
      }else persist();
    });
  }

  // The picker searches local metadata without opening videos or changing favorites.
  function openBrowser(mode='batch') {
    picker=mode;
    browser.querySelector('b').textContent=mode==='overlay'?t('添加画中画','Add overlay'):mode==='main'?t('添加主片','Append clip'):t('手选片段');
    stopPreview();
    checked=new Set(manual.filter(id=>clipById(id) && inScope(clipById(id))));
    if(mode!=='batch') checked.clear();
    browsePage=1;
    $('mixSearch').value='';
    $('mixOnlyPicked').checked=checked.size>0;
    browser.showModal();
    choosePage();
    $('mixSearch').focus();
  }
  function choosePage() {
    const terms=normalize(value('mixSearch')).split(/[\s,，、]+/).filter(Boolean);
    const entries=clips.filter(c=>(picker!=='batch' || inScope(c)) && matchesSearch(c,terms));
    entries.sort((a,b)=>($('mixOnlyPicked').checked?Number(checked.has(b.id))-Number(checked.has(a.id)):0) || recorded(b)-recorded(a));
    const perPage=28, pages=Math.max(1,Math.ceil(entries.length/perPage));
    browsePage=Math.max(1,Math.min(pages,browsePage));
    $('mixPage').textContent=`${browsePage} / ${pages}`+t(' 页','');
    $('mixBack').disabled=browsePage<=1;
    $('mixNext').disabled=browsePage>=pages;
    $('mixChoices').innerHTML=entries.slice((browsePage-1)*perPage,browsePage*perPage).map(c=>{
      const info=[date(c,true),c.character,c.map,c.clipKills?clipStats(c):t('无确认击杀','No confirmed kills'),time(c.duration)].filter(Boolean).join(' · ');
      return `<label class="mix-option">
        <input type="checkbox" value="${esc(c.id)}" ${checked.has(c.id)?'checked':''}>
        <img src="${imageUrl(c,'thumb')}" alt="" loading="lazy">
        <span><b>${badge(c)} ${esc(c.title)}</b><small>${esc(info)}</small></span>
        ${c.favorite?icon('heart'):''}
        </label>`;
    }).join('')||`<p>${t('没有匹配的录像。可以调整搜索词、游戏或收藏筛选。')}</p>`;
    $('mixChoices').scrollTop=0;
    pickedText();
  }
  function pickedText() {
    $('mixUse').textContent=t('使用已选')+' · '+num(checked.size);
    $('mixUse').disabled=!checked.size || checked.size>20000;
  }
  $('mixChoices').onchange=e=>{
    if(e.target.type!=='checkbox') return;
    if(picker!=='batch') {
      checked.clear();
      for(const box of all('#mixChoices input:checked')) if(box!==e.target) box.checked=false;
    }
    if(e.target.checked) checked.add(e.target.value);
    else checked.delete(e.target.value);
    pickedText();
  };
  $('mixSearch').oninput=$('mixOnlyPicked').onchange=()=>{browsePage=1;choosePage();};
  $('mixPickClear').onclick=()=>{checked.clear();choosePage();};
  $('mixBack').onclick=()=>{browsePage--;choosePage();};
  $('mixNext').onclick=()=>{browsePage++;choosePage();};
  $('mixPick').onclick=()=>openBrowser();
  $('mixUse').onclick=()=>{
    if(picker!=='batch') {browser.close();addClip(clipById([...checked][0]));return;}
    manual=[...checked];
    browser.close();
    sourceFields();
    plan(false);
  };


  function addClip(c) {
    if(!c?.duration) return;
    if(picker==='overlay') {
      if(!parts.length) return toast(t('请先选择录像。'));
      if(overlays.length===6) return toast(t('画中画最多可添加 6 段。'));
      let pos=Math.round(head*60), limit=Math.round(duration*60);
      for(const o of [...overlays].sort((a,b)=>a.at-b.at)) {
        const start=Math.round(o.at*60);
        if(start-pos>=6) {limit=start;break;}
        pos=Math.max(pos,start+o.frames);
      }
      if(limit-pos<6) return toast(t('播放头后没有可用空间，请移到更早的位置。','No free space after the playhead. Seek earlier.'));
      const end=Math.min(c.duration,4,(limit-pos)/60);
      head=pos/60;
      selection={lane:'overlay',index:overlays.length};
      overlays.push({id:c.id,start:0,end,at:head,width:32,corner:'tr'});
      showPane('mixInspector');
      plan(true);
    } else {
      if(parts.length>=maxParts) return toast(t('请选择 1 至 180 个片段。'));
      const end=Math.min(c.duration,10,Math.max(0,maxSeconds-duration));
      if(end<.1) return toast(t('成片最长为 15 分钟。'));
      parts.push({id:c.id,start:0,end,speed:1,volume:100});
      manual=Array.from(new Set(parts.map(p=>p.id)));
      $('mixPreset').value='manual';$('mixGame').value='all';$('mixFavorite').checked=false;
      sourceFields();
      showPane('mixInspector');
      plan(true,0,parts.length-1);
    }
  }
  function notifyMusic() {
    window.dispatchEvent(new CustomEvent('montagebeats',{detail:music?.beats||[]}));
  }

  function musicInfo() {
    window.clipRhythm?.music(music);
    const track=music?.name||(pendingMusic?t('重新选择草稿配乐','Reconnect draft music'):t('选择本地配乐'));
    const button=$('mixMusic');
    button.querySelector('span').textContent=importing?t('读取音乐与节拍…'):track;
    button.title=music?track+' · '+time(music.duration):'';
    $('mixTiming').hidden=!music;
    $('mixMusicClear').hidden=!music && !pendingMusic;
    $('mixMusicVolume').disabled=!music;
    const hasBeats=music?.beats?.length>0;
    $('mixSync').disabled=!hasBeats;
    if(!hasBeats) $('mixSync').checked=false;
    $('mixBeat').textContent=!music?'':music.bpm?Math.round(music.bpm)+' BPM':hasBeats?t('已检测节拍'):t('未检测到节拍');
    updateActions();
  }
  $('mixMusic').onclick=async()=>{
    if(importing) return;
    const owner=projectSession;
    stopPreview();
    importing=true;
    musicInfo();
    try {
      const track=await api('music',{});
      if(track.cancelled || !dialog.open || owner!==projectSession) return;
      music=track;
      $('mixMusicStart').value=pendingMusic?.start<track.duration?pendingMusic.start:0;
      $('mixMusicAt').value=pendingMusic?.at<duration?pendingMusic.at:0;
      $('mixSync').checked=!!music.beats?.length && (pendingMusic?.sync??true);
      pendingMusic=null;
      notifyMusic();
      plan(parts.length>0);
    } catch(error){if(dialog.open) toast(error.message);}
    finally {importing=false;musicInfo();}
  };
  $('mixMusicClear').onclick=()=>{
    music=pendingMusic=null;
    $('mixMusicStart').value=$('mixMusicAt').value=0;notifyMusic();
    musicInfo();
    plan(parts.length>0);
  };
  for(const type of ['Game','Music']) {
    const slider=$('mix'+type+'Volume');
    slider.oninput=()=>{
      $('mix'+type+'Value').textContent=slider.value+'%';
      if(type==='Game') video.volume=Number(slider.value)*(parts[current]?.volume??100)/10000;
      drawTracks();
    };
  }

  async function render(proxy,enqueue=false) {
    if(!ready || !parts.length || planning || importing || exporting || invalidLimit() || (!enqueue&&currentJob.state==='running')) return;
    const session=projectSession;
    if(delayedSave)persist();
    if(pendingMusic){
      showPane('mixSound');
      $('mixMusic').focus();
      return notice(t('请先重新选择本地配乐，或点 × 移除配乐。','Reconnect your local music or choose × to remove it.'),true);
    }
    if(controls?.dirty){
      $('fxApply').focus();
      return toast(t('请先添加、应用或取消特效修改。','Add, apply or cancel the FX edit first.'));
    }
    notice('');
    stopPreview();
    exporting=true;
    updateActions();
    try {
      const body={...options(),parts:compact(parts)};
      body.performance=plus?.performance();
      if(session && !proxy){
        const serial=session.serial;
        if(session.pending && !await session.pending)return;
        if(!dialog.open || projectSession!==session || session.serial!==serial || planning)return;
        if(!validSources(studioDraft(saved),saved.sources))throw Error(sourceError());
        body.autoProject=session.project.id;
        body.autoRevision=session.project.revision;
      }
      if(enqueue){
        const queue=await api('studio-queue',{action:'add',edit:body});
        plus?.queued(queue);schedule(200);return;
      }
      currentJob=await api(proxy?'montage-preview':'montage',body);
      renderId=proxy?currentJob.id:'';
      dismissed=false;
      showJob();
      schedule(200);
    } catch(error){toast(error.message);}
    finally {exporting=false;updateActions();}
  }
  const proxyVideo=$('mixProxyVideo');
  function playProxy(url) {
    stopPreview();
    proxyVideo.src=url;
    $('mixProxy').showModal();
    proxyVideo.play().catch(()=>{});
  }
  $('mixProxy').onclose=()=>{
    proxyVideo.pause();
    proxyVideo.removeAttribute('src');proxyVideo.load();
  };
  window.studioJob=(job,open=false)=>{
    updateActions();
    if(job.kind!=='preview' || job.state!=='done' || !job.url || !(open || job.id===renderId)) return;
    renderId='';
    if(open || (dialog.open && !browser.open)) playProxy(job.url);
  };
  $('mixRender').onclick=()=>render(true);
  $('mixExport').onclick=()=>render(false);
})();
