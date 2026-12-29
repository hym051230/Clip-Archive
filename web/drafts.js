'use strict';

// Drafts never need a filename or the library's full clip objects. A source id
// can survive file replacement, so size and modification time must also match.
(() => {
  const namespace='cliparchive.draft.1.', limit=40;
  const idOK=id=>typeof id==='string' && /^[0-9a-f]{24}$/.test(id);
  const between=(x,a,b)=>Number.isFinite(x) && x>=a && x<=b;
  const integer=(x,a,b)=>Number.isInteger(x) && between(x,a,b);
  const studioLimits=Object.freeze({
    maxParts:180,maxOverlays:6,maxSeconds:900,
    presets:Object.freeze([30,60,180]),
    validSeconds:n=>n===30 || (integer(n,60,900) && n%60===0),
    customSeconds:value=>/^\d{1,2}$/.test(value) && integer(Number(value),1,15)?Number(value)*60:null
  });
  const part=({id,start,end,speed,volume,transition})=>({id,start,end,speed,volume,transition});
  const overlay=({id,start,end,at,width,corner})=>({id,start,end,at,width,corner});
  const stamp=({id,mtime,size})=>({id,mtime,size});
  function matches(s,c) {
    return idOK(s?.id) && s.id===c?.id && Number.isFinite(s.mtime) && s.mtime===c.mtime &&
      Number.isSafeInteger(s.size) && s.size>0 && s.size===c.size;
  }
  function clipDraft(edit,c) {
    const {ranges,aspect,fit,limit,audio,normalize,mix,sourceFps}=edit;
    if(edit.denoiseTrack!=null && !integer(edit.denoiseTrack,0,11)) return null;
    if(!Array.isArray(ranges) || !ranges.length || ranges.length>16 ||
       !['source','16:9','9:16','4:3'].includes(aspect) || !['blur','contain','cover','hud','stretch'].includes(fit) ||
       ![10,25,50,100,500].includes(limit) || !(audio===null || integer(audio,-1,255)) ||
       typeof normalize!=='boolean' || typeof sourceFps!=='boolean' ||
       !(mix===null || (Array.isArray(mix) && mix.length>=1 && mix.length<=12 &&
          integer(audio,0,mix.length-1) && mix.every(x=>integer(x,0,150))))) return null;
    let last=0;
    const max=Math.round(c.duration*100)/100, pieces=[];
    for(const {start,end} of ranges) {
      if(!between(start,last,max) || !between(end,start,max) || end-start<.099999) return null;
      last=end;
      pieces.push({start,end});
    }
    return {ranges:pieces,aspect,fit,limit,audio,normalize,mix,sourceFps,
      ...(edit.denoiseTrack!=null?{denoiseTrack:edit.denoiseTrack}:{})};
  }

  // Always reopen a reviewed timeline as an explicit selection, even if its
  // original filter was time-relative ("today" or "this week").
  function studioDraft(s) {
    const {parts,overlays,head,secondsLimit,fields:f}=s;
    if(!Array.isArray(parts) || !parts.length || parts.length>studioLimits.maxParts ||
       !Array.isArray(overlays) || overlays.length>studioLimits.maxOverlays || !studioLimits.validSeconds(secondsLimit) ||
       !between(head,0,studioLimits.maxSeconds) || ![...parts,...overlays].every(p=>idOK(p?.id))) return null;
    const text=(x,max)=>typeof x==='string' && x.length<=max && !/(?:[a-z]:[\\\/]|\\\\|file:\/\/)/i.test(x)?x:'';
    const body={
      preset:'selection',ids:[...new Set(parts.map(p=>p.id))],parts:parts.map(part),overlays:overlays.map(overlay),
      duration:secondsLimit,aspect:f.mixAspect,fit:f.mixFit,quality:f.mixQuality,transition:f.mixTransition,
      transitionMs:+f.mixTransitionMs,intro:text(f.mixIntro,48),watermark:text(f.mixWatermark,32),
      gameVolume:+f.mixGameVolume,musicVolume:+f.mixMusicVolume
    };
    if(f.mixFit==='image'&&/^[0-9a-f]{64}$/.test(s.backdrop)) body.backdrop=s.backdrop;
    else if(f.mixFit==='image') body.fit='contain';
    if(s.audioDesk!=null){
      const {duck,level,limit,clips}=s.audioDesk;
      if(![duck,level,limit].every(v=>typeof v==='boolean')||!clips||
        typeof clips!=='object'||Array.isArray(clips))return null;
      const safe={};
      for(const key of body.ids){
        if(!Object.hasOwn(clips,key))continue;
        const {levels,mic,denoise}=clips[key]||{};
        if(!Array.isArray(levels)||!integer(levels.length,1,12)||!levels.every(n=>integer(n,0,150))||
          !integer(mic,-1,levels.length-1)||typeof denoise!=='boolean'||(denoise&&mic<0))return null;
        safe[key]={levels:[...levels],mic,denoise};
      }
      body.audioDesk={clips:safe,duck,level,limit};
    }
    // Drafts can be edited outside this app. Copy only the compositor's
    // numeric fields and user-facing text, never runtime handles or paths.
    for(const [lane,max,fields] of [
      ['keyframes',32,['at','zoom','x','y']],
      ['captions',48,['start','end','text','style','position']],
      ['effects',48,['at','sound','volume']]
    ]) {
      const rows=s[lane]??[];
      if(!Array.isArray(rows)||rows.length>max)return null;
      body[lane]=[];
      for(const row of rows){
        if(!row||typeof row!=='object')return null;
        const item={};
        for(const key of fields){
          const v=row[key];
          if(['text','style','position','sound'].includes(key)){
            if(!text(v,key==='text'?120:12))return null;
          }else if(!Number.isFinite(v))return null;
          item[key]=v;
        }
        body[lane].push(item);
      }
    }
    // Audio tokens are process-local. Keep offsets but never persist a token,
    // file path, track name, waveform or beat data.
    const pending=s.music?{start:+f.mixMusicStart,at:+f.mixMusicAt,sync:s.sync}:s.pendingMusic;
    const music=pending && between(pending.start,0,86400) && between(pending.at,0,studioLimits.maxSeconds)?
      {start:pending.start,at:pending.at,sync:pending.sync===true}:null;
    return {body,head,music};
  }
  function reviewStudio({body:b,head,music}) {
    // Rebuild the same allowlist, ignoring extra options in a modified draft.
    return studioDraft({backdrop:b.backdrop,parts:b.parts,overlays:b.overlays,keyframes:b.keyframes,captions:b.captions,effects:b.effects,
      head,secondsLimit:b.duration,pendingMusic:music,audioDesk:b.audioDesk,
      fields:{mixAspect:b.aspect,mixFit:b.fit,mixQuality:b.quality,mixTransition:b.transition,
        mixTransitionMs:b.transitionMs,mixIntro:b.intro,mixWatermark:b.watermark,
        mixGameVolume:b.gameVolume,mixMusicVolume:b.musicVolume}});
  }
  const sourceIds=(key,edit)=>key==='studio'?
    [...new Set([...edit.body.parts,...edit.body.overlays].map(p=>p.id))]:[key];
  function pack(key,edit,lookup) {
    const sources=sourceIds(key,edit).map(id=>stamp(lookup(id)));
    return {at:Date.now(),sources,edit};
  }
  function available(record,key,lookup) {
    try {
      const ids=sourceIds(key,record.edit);
      return integer(record.at,0,8640000000000000) && Array.isArray(record.sources) &&
        ids.length>0 && ids.length<=studioLimits.maxParts+studioLimits.maxOverlays && record.sources.length===ids.length &&
        ids.every((id,i)=>id===record.sources[i]?.id && matches(record.sources[i],lookup(id)));
    } catch {return false;}
  }
  function store(storage,key,record) {
    const name=namespace+key, existed=storage.getItem(name)!==null;
    storage.setItem(name,JSON.stringify(record));
    if(existed || key==='studio') return;
    const keys=Object.keys(storage).filter(k=>k.startsWith(namespace) && idOK(k.slice(namespace.length)));
    if(keys.length<=limit) return;
    const date=k=>{try{return JSON.parse(storage.getItem(k)).at||0;}catch{return 0;}};
    const oldest=keys.filter(k=>k!==name).map(k=>[k,date(k)]).sort((a,b)=>a[1]-b[1]);
    for(const [k] of oldest.slice(0,keys.length-limit)) storage.removeItem(k);
  }
  if(typeof document==='undefined') {
    module.exports={clipDraft,studioDraft,studioLimits,reviewStudio,pack,available,store,namespace,limit};
    return;
  }

  // Never overwrite an unreviewed draft just because the user opened the
  // viewer, started a different studio selection or changed an export option.
  let displayTime, language;
  function when(at) {
    if(!displayTime || language!==document.documentElement.lang) {
      language=document.documentElement.lang;
      displayTime=new Intl.DateTimeFormat(language || undefined,
        {month:'short',day:'numeric',hour:'2-digit',minute:'2-digit'});
    }
    return displayTime.format(at);
  }
  function slot(host) {
    const bar=document.createElement('div'), label=document.createElement('span');
    const resume=document.createElement('button'), remove=document.createElement('button');
    bar.className='draft-status';
    bar.hidden=true;
    label.setAttribute('role','status');
    for(const button of [resume,remove]) button.type='button';
    bar.append(label,resume,remove);
    host.before(bar);
    let key,lookup,restore,record,pending,dirty,busy,error,serial=0;
    function draw() {
      bar.hidden=!record && !error;
      if(bar.hidden) return;
      const valid=available(record,key,lookup);
      const date=valid?when(record.at):'';
      const action=pending?t('上次草稿','Last draft'):t('已保存草稿','Draft saved');
      const stale=t('素材已变更或草稿不可用','Sources changed or draft unavailable');
      const conflict=t('保留上次草稿，当前编辑尚未保存','Previous draft kept. New edits unsaved.');
      label.textContent=error || (dirty?conflict:valid?action+' · '+date:stale);
      label.title=label.textContent;
      bar.classList.toggle('pending',!!pending);
      resume.hidden=!valid || !pending;
      resume.textContent=t('恢复','Restore');
      remove.hidden=!record;
      remove.textContent=dirty?t('覆盖草稿','Replace'):t('丢弃','Discard');
      resume.disabled=remove.disabled=busy;
    }
    function open(id,find,recover,sameSession=false) {
      serial++;key=id;lookup=find;restore=recover;
      record=error=dirty=null;busy=false;
      try {
        const raw=localStorage.getItem(namespace+key);
        if(raw!==null) record=JSON.parse(raw)||{};
      } catch(e) {
        if(e instanceof SyntaxError) record={};
        else error=t('无法读取本机草稿','Local drafts unavailable');
      }
      pending=!!record && (!sameSession || !available(record,key,lookup));
      draw();
    }
    function save(edit) {
      if(!key || busy || !edit) return;
      if(pending) {
        const first=!dirty;
        dirty=edit;
        if(first) draw();
        return;
      }
      try {
        const next=pack(key,edit,lookup);
        if(!available(next,key,lookup)) throw Error();
        store(localStorage,key,next);
        record=next;error=dirty=null;
      } catch {
        error=t('草稿未保存，请检查本地存储空间','Draft not saved. Check local storage.');
      }
      draw();
    }
    resume.onclick=async()=>{
      const seq=serial;
      if(!available(record,key,lookup)) return draw();
      busy=true;draw();
      try {
        await restore(record.edit);
        if(seq===serial) {pending=false;error=dirty=null;}
      } catch(e) {
        if(seq===serial) error=t('无法恢复，请检查素材','Cannot restore. Check the source files.');
      } finally {
        if(seq===serial) {busy=false;draw();}
      }
    };
    remove.onclick=()=>{
      if(dirty) {
        pending=false;save(dirty);
        if(error) {pending=true;draw();}
        return;
      }
      try {
        localStorage.removeItem(namespace+key);
        record=error=null;pending=false;
      } catch {error=t('无法丢弃草稿','Could not discard draft');}
      draw();
    };
    return {open,save,close() {serial++;key=null;bar.hidden=true;refreshCount();},
      resume(){if(pending && !resume.hidden) return resume.onclick();},
      get saved(){return !!record && !pending && !error;}};
  }

  const editor=slot($('fav')), studio=slot($('mixInspector'));
  const entry=document.createElement('button'), shelf=document.createElement('dialog');
  entry.id='openDrafts';
  entry.setAttribute('aria-haspopup','dialog');
  shelf.id='draftShelf';
  shelf.setAttribute('aria-labelledby','draftTitle');
  $('montageOpen').after(entry);
  document.body.append(shelf);
  function keys() {
    try {
      return Object.keys(localStorage).filter(k=>k.startsWith(namespace))
        .map(k=>k.slice(namespace.length)).filter(k=>k==='studio' || idOK(k));
    } catch {return [];}
  }
  function refreshCount() {
    const n=keys().length;
    entry.hidden=!n;
    entry.innerHTML=icon('cut')+t('剪辑草稿','Drafts')+'<small>'+n+'</small>';
  }
  function showShelf() {
    const library=new Map(clips.map(c=>[c.id,c]));
    const drafts=keys().map(key=>{
      try {return {key,record:JSON.parse(localStorage.getItem(namespace+key))};}
      catch {return {key};}
    }).sort((a,b)=>(b.record?.at||0)-(a.record?.at||0));
    if(!drafts.length) {shelf.close();refreshCount();return;}
    const heading=document.createElement('div');
    heading.className='dialog-head';
    heading.innerHTML='<b id="draftTitle">'+t('剪辑草稿','Drafts')+'</b>';
    const exit=document.createElement('button');
    exit.className='square';
    exit.innerHTML=icon('x');
    exit.setAttribute('aria-label',t('关闭','Close'));
    exit.onclick=()=>shelf.close();
    const note=document.createElement('p');
    note.textContent=t('本机保留最近 40 个单片草稿和 1 个集锦草稿。丢弃草稿不会删除录像。',
      'Keeps the latest 40 clip drafts and one montage on this device. Discarding a draft leaves the original videos intact.');
    heading.append(exit);
    shelf.replaceChildren(heading,note);
    for(const {key,record} of drafts) {
      const mix=key==='studio', clip=library.get(key);
      const row=document.createElement('div'), open=document.createElement('button'), discard=document.createElement('button');
      row.className='draft-row';
      const valid=available(record,key,id=>library.get(id));
      const title=mix?t('集锦工作室','Montage Studio'):clip?.title || t('未找到原片','Source unavailable');
      const info=valid?when(record.at):t('原片已变更、离线或草稿不可用','Source changed, offline or draft unavailable');
      open.disabled=!valid;
      open.innerHTML=icon(mix?'film':'cut')+'<span><b>'+esc(title)+'</b><small>'+esc(info)+'</small></span>'+
        (valid?'<em>'+t('恢复','Restore')+'</em>':'');
      open.onclick=()=>{
        if(!available(record,key,id=>clips.find(c=>c.id===id))) return showShelf();
        shelf.close();
        if(mix) $('montageOpen').click();
        else openClip(key,true);
        return (mix?studio:editor).resume();
      };
      discard.textContent=t('丢弃','Discard');
      discard.onclick=()=>{
        try {localStorage.removeItem(namespace+key);}
        catch {return toast(t('无法丢弃草稿','Could not discard draft'));}
        refreshCount();
        showShelf();
      };
      row.append(open,discard);
      shelf.append(row);
    }
    if(!shelf.open) shelf.showModal();
  }
  entry.onclick=showShelf;
  window.addEventListener('languagechange',refreshCount);
  window.addEventListener('storage',()=>{refreshCount();if(shelf.open) showShelf();});
  refreshCount();

  let source=null, queued=false, restoring=false, loaded=false, waiting=null;
  function applyAudio() {
    if(!waiting || !loaded) return;
    const {audio,mix,sourceFps,denoiseTrack}=waiting;
    waiting=null;
    const missing=audio!==null && audio>=0 &&
      (!trackOptions.some(track=>track.index===audio) || (mix && mix.length!==trackOptions.length));
    if(audio!==null) {
      $('audio').value=missing?'-1':String(audio);
      trackTouched=true;
      renderAudio();
    }
    window.clipPlayback?.restore({mix:missing?null:mix,sourceFps,denoiseTrack:missing?null:denoiseTrack});
    if(missing) toast(t('未找到草稿音轨，已将导出设为静音。','Draft tracks unavailable. Export set to mute.'));
  }
  function recoverClip(edit) {
    if(!matches(source,active)) throw Error();
    const clip=clipDraft(edit,active);
    if(!clip) throw Error();
    restoring=true;
    try {
      const {ranges,aspect,fit,limit,normalize}=clip;
      const start=ranges[0].start, end=ranges.at(-1).end;
      $('clipAspect').value=aspect;
      $('clipFit').disabled=aspect==='source';
      $('clipFit').value=fit;
      $('limit').value=String(limit);
      $('normalize').checked=normalize;
      waiting=clip;applyAudio();
      if(ranges.length>1) {
        const kept=ranges.reduce((total,p)=>total+p.end-p.start,0);
        applyCut({ranges,start,end,kept,tags:[]});
      } else {
        player.pause();
        $('end').value=$('end').max;
        setTime('start',start,false);
        setTime('end',end,false);
        player.currentTime=start;
      }
      window.clipStyle?.resetSample();
    } finally {restoring=false;}
  }
  function flush() {
    if(!queued) return;
    queued=false;
    if(!source || !matches(source,active)) return;
    const ranges=selectedCut?.ranges || [{start:+$('start').value,end:+$('end').value}];
    const media=waiting || window.clipPlayback?.options();
    const draft=clipDraft({ranges,aspect:$('clipAspect').value,fit:$('clipFit').value,limit:+$('limit').value,
      audio:waiting?waiting.audio:(loaded || trackTouched)?+$('audio').value:null,normalize:$('normalize').checked,
      mix:media?.mix??null,denoiseTrack:media?.denoiseTrack,sourceFps:media?.sourceFps===true},active);
    editor.save(draft);
  }
  function changed() {
    if(!source || restoring || queued) return;
    queued=true;
    // Applying a cut updates both handles and then its optional list of ranges.
    // Commit the final state once, before control returns to the event loop.
    queueMicrotask(flush);
  }
  $('editor').addEventListener('change',e=>{
    if(waiting && e.target.id==='audio') waiting={...waiting,audio:+e.target.value,mix:null};
    if(waiting && e.target.id==='sourceFps') waiting={...waiting,sourceFps:e.target.checked};
    if(e.target.matches('#audio,#normalize,#limit,#clipFit,#clipAspect,#sourceFps,#exportMix,#stemSliders input')) changed();
  });
  // Do not fall back to a default track (which can contain voice chat) while
  // the restored recording's tracks are still being identified.
  $('export').addEventListener('click',e=>{
    if(!waiting) return;
    e.stopImmediatePropagation();
    toast(t('正在恢复草稿音轨，请稍后再导出。','Restoring audio tracks. Try exporting again shortly.'));
  },true);
  window.clipDrafts={
    open(c) {
      source=stamp(c);queued=false;loaded=false;waiting=null;
      let library=clips,clip=c;
      editor.open(c.id,id=>{
        if(library!==clips) {library=clips;clip=clips.find(x=>x.id===id);}
        return matches(source,clip)?clip:null;
      },recoverClip);
    },
    audioReady() {loaded=true;applyAudio();},
    close() {flush();source=null;waiting=null;queued=false;editor.close();},
    changed,
    studio,studioDraft,studioLimits,reviewStudio
  };
})();
