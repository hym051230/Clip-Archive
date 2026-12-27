'use strict';

// A montage is a local draft. Only the explicit export action writes an MP4.
(() => {
  const dialog=$('montage'), browser=$('mixLibrary'), video=$('mixPreview');
  const value=id=>$(id).value;
  const preset=()=>value('mixPreset');
  const clipById=id=>library.get(id);
  const compact=parts=>parts.map(({id,start,end})=>({id,start,end}));
  const localDay=d=>`${d.getFullYear()}-${two(d.getMonth()+1)}-${two(d.getDate())}`;
  let library=new Map(), filtered=[], manual=[], checked=new Set(), browsePage=1;
  let parts=[], history=[], music=null, secondsLimit=60, request=0, timer;
  let ready=false, planning=false, importing=false, exporting=false;
  let current=-1, continuous=false, sourceRatio=0, dragging=null;
  const options=()=>{
    const mode=preset();
    const manualMode=mode==='manual', selection=manualMode || mode==='filtered';
    return {
      preset:selection?'selection':mode, game:value('mixGame'),
      character:mode==='character'?value('mixCharacter'):'',
      from:mode==='custom'?value('mixFrom'):'', to:mode==='custom'?value('mixTo'):'',
      favorite:$('mixFavorite').checked,
      ids:selection?(manualMode?manual:filtered):[],
      duration:secondsLimit, aspect:value('mixAspect'), fit:value('mixFit'),
      quality:value('mixQuality'), transition:value('mixTransition'),
      intro:value('mixIntro').trim(), watermark:value('mixWatermark').trim(),
      music:music?.token||'', sync:!!music && $('mixSync').checked,
      gameVolume:Number(value('mixGameVolume')), musicVolume:Number(value('mixMusicVolume'))
    };
  };
  function updateActions() {
    const enabled=ready && parts.length>0 && !planning && !importing && !exporting;
    $('mixExport').dataset.ready=String(enabled);
    $('mixExport').disabled=!enabled || currentJob.state==='running';
    $('mixRefresh').disabled=planning;
    $('mixUndo').disabled=planning || !history.length;
    $('mixPlay').disabled=planning || !parts.length;
    $('mixMusic').disabled=$('mixMusicClear').disabled=importing;
  }
  function inScope(c) {
    return (value('mixGame')==='all' || c.game===value('mixGame')) && (!$('mixFavorite').checked || c.favorite);
  }
  function sourceFields() {
    const mode=preset();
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
  function launch(filteredMode, rows=filteredClips) {
    library=new Map(clips.map(c=>[c.id,c]));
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
      mode.value='filtered';
      $('mixGame').value='all';
      $('mixFavorite').checked=false;
    }
    mode.querySelector('option[value="filtered"]').textContent=t('当前筛选')+' · '+num(filtered.length);
    musicInfo(); sourceFields();
    dialog.showModal();
    dialog.scrollTop=$('mixSettings').scrollTop=0;
    showJob();
    plan(false);
  }
  $('montageOpen').onclick=()=>launch(false);
  $('montageFiltered').onclick=()=>launch(true);
  window.mixHighlights=rows=>launch(true,rows);
  dialog.onclose=()=>{
    request++;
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
  function plan(keep=false,delay=0,focus=0) {
    const seq=++request;
    clearTimeout(timer);
    stopPreview(true);
    planning=true;
    ready=false;
    sourceRatio=0;
    if(!keep) {
      parts=[];history=[];
      $('mixScope').textContent='';
      $('mixParts').scrollTop=0;
    }
    $('mixSummary').textContent=t('正在选片…');
    $('mixPlaceholder').querySelector('strong').textContent=t('正在整理选段…');
    notice('');
    renderParts();
    timer=setTimeout(async()=>{
      const body=options();
      if(keep && parts.length) body.parts=compact(parts);
      try {
        const problem=validate(body);
        if(problem) throw Error(problem);
        const result=await api('montage-plan',body);
        if(seq!==request || !dialog.open) return;
        parts=result.parts;
        ready=parts.length>0;
        $('mixScope').textContent=t(`匹配 ${num(result.matched)} 条`,`${num(result.matched)} matched`);
        const hint=[t(result.warning)];
        if(body.sync) hint.push(result.synced?t(`已对齐 ${result.synced} 个节拍`,`Synced to ${result.synced} beats.`):t('没有合适的节拍，保留原切点。'));
        if(!ready && !result.warning) hint.push(t('没有合适的选段，请调整范围或手选片段。'));
        notice(hint.filter(Boolean).join(' '));
        $('mixSummary').textContent=ready?`${segmentLabel(parts.length)} · ${result.duration.toFixed(1)} / ${body.duration} ${t('秒')}`:t('未选出片段');
      } catch(error) {
        if(seq!==request || !dialog.open) return;
        $('mixSummary').textContent=t('请调整选片');
        notice(error.message,true);
      } finally {
        if(seq===request && dialog.open) {
          planning=false;
          renderParts();
          $('mixPlaceholder').querySelector('strong').textContent=t('暂时没有选段');
          if(parts.length) preview(Math.min(focus,parts.length-1));
        }
      }
    },delay);
  }
  function renderParts() {
    $('mixCount').textContent=parts.length?segmentLabel(parts.length)+t(' · 拖动可排序',' · Drag to reorder'):'';
    $('mixParts').innerHTML=parts.map((part,i)=>{
      const c=clipById(part.id);
      const title=c?.title||part.title;
      const stats=[c?.character,c?.map,part.rating!=null?scoreLabel(part.rating):'',part.kills?killLabel(part.kills):''].filter(Boolean);
      const length=part.end-part.start;
      return `<li data-item="${i}" draggable="${!planning}">
        <span class="mix-index">${two(i+1)}</span>
        <button class="mix-watch" title="${esc(title)}" data-watch="${i}">
          <img src="${c?imageUrl(c,'thumb'):'/thumb/'+encodeURIComponent(part.id)}" loading="lazy" alt="" draggable="false">
          <span><b>${esc(title)}</b><small>${esc(stats.join(' · ')||t(part.reason)||t('原片'))}　·　${seconds(part.start)} – ${seconds(part.end)}</small></span>
        </button>
        <span class="mix-duration">${length.toFixed(1)} ${t('秒')}</span>
        <button class="square" data-up="${i}" title="${t('上移')}" aria-label="${t('上移')} ${i+1}" ${!i?'disabled':''}>${icon('down')}</button>
        <button class="square" data-down="${i}" title="${t('下移')}" aria-label="${t('下移')} ${i+1}" ${i===parts.length-1?'disabled':''}>${icon('down')}</button>
        <button class="square" data-drop="${i}" title="${t('移除选段')}" aria-label="${t('移除选段')} ${i+1}">${icon('x')}</button>
      </li>`;
    }).join('');
    $('mixParts').inert=planning;
    updateActions();
  }
  function changeOrder(from,to) {
    if(planning || !parts[from] || from===to) return;
    history.push(parts.slice());
    const [part]=parts.splice(from,1);
    if(to!=null) parts.splice(to,0,part);
    if(parts.length) plan(true,0,to??from);
    else {
      ready=false;
      stopPreview(true);
      $('mixSummary').textContent=t('还没有选段');
      notice(t('可撤销移除，或重新选段。'));
      renderParts();
    }
  }
  $('mixUndo').onclick=()=>{
    if(planning || !history.length) return;
    parts=history.pop();
    plan(true);
  };
  $('mixRefresh').onclick=()=>plan(false);
  const queue=$('mixParts');
  queue.onclick=e=>{
    const d=e.target.closest('button')?.dataset;
    if(!d || planning) return;
    if ('watch' in d) preview(Number(d.watch),true);
    if ('drop' in d) changeOrder(Number(d.drop),null);
    if ('up' in d) changeOrder(Number(d.up),Number(d.up)-1);
    if ('down' in d) changeOrder(Number(d.down),Number(d.down)+1);
  };
  queue.ondragstart=e=>{
    const item=e.target.closest('li');
    if(!item || planning) return;
    dragging=Number(item.dataset.item);
    e.dataTransfer.effectAllowed='move';
    e.dataTransfer.setData('text/plain',String(dragging));
  };
  function clearDrag() {for(const el of queue.children) el.classList.remove('drop-on');}
  queue.ondragover=e=>{
    if(dragging==null) return;
    e.preventDefault();
    clearDrag();
    e.target.closest('li')?.classList.add('drop-on');
  };
  queue.ondragend=()=>{dragging=null;clearDrag();};
  queue.ondrop=e=>{
    e.preventDefault();
    const dest=e.target.closest('li');
    if(dragging!=null && dest) changeOrder(dragging,Number(dest.dataset.item));
    dragging=null;
    clearDrag();
  };

  const monitor=$('mixMonitor'), backdrop=$('mixBackdrop'), frame=$('mixFrame');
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
    video.style.objectFit=fit==='cover'?'cover':'contain';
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
    continuous=false;
    video.pause();
    $('mixPlay').innerHTML=icon('play')+t('连播选段');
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
  function preview(i,play=false,chain=false) {
    if(!dialog.open || !parts[i]) return;
    stopPreview();
    switching=true;
    const seq=++previewGeneration;
    const part=parts[i], src='/video/'+encodeURIComponent(part.id);
    current=i;
    finished=false;
    continuous=chain;
    for(const el of queue.children) el.classList.toggle('mix-current',Number(el.dataset.item)===i);
    if(chain) queue.children[i]?.scrollIntoView({block:'nearest'});
    $('mixNow').textContent=`${two(i+1)} / ${two(parts.length)}　${part.title || clipById(part.id)?.title || ''}`;
    $('mixPlay').innerHTML=chain?t('暂停连播'):icon('play')+t('连播选段');
    frame.hidden=false;
    $('mixPlaceholder').hidden=true;
    backdrop.getContext('2d').clearRect(0,0,backdrop.width,backdrop.height);
    video.volume=Number(value('mixGameVolume'))/100;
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
      if(i===0 && video.videoHeight) sourceRatio=video.videoWidth/video.videoHeight;
      sizeFrame();
      video.currentTime=part.start;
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
    paint();
    checkEnd();
    if(!video.paused) frameHandle=video.requestVideoFrameCallback?.(tick);
  }
  video.onplaying=()=>{if(frameHandle==null) tick();};
  video.onpause=()=>{
    if(frameHandle!=null) video.cancelVideoFrameCallback?.(frameHandle);
    frameHandle=null;
    // Changing the source queues a pause from the previous clip.
    if(!switching && !video.ended) {
      continuous=false;
      $('mixPlay').innerHTML=icon('play')+t('连播选段');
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
    paint();
  };
  video.onended=checkEnd;
  video.ontimeupdate=()=>{
    if(!video.requestVideoFrameCallback) paint();
    checkEnd();
  };
  $('mixPlay').onclick=()=>{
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
    if(secondsLimit===Number(b.dataset.seconds)) return;
    secondsLimit=Number(b.dataset.seconds);
    for(const choice of all('[data-seconds]')) choice.setAttribute('aria-pressed',String(choice===b));
    plan(false);
  };
  let hasIntro=false;
  $('mixIntro').oninput=()=>{
    const hasTitle=!!value('mixIntro').trim();
    if(hasTitle!==hasIntro) {
      hasIntro=hasTitle;
      // Refit automatic drafts to leave room for the new title card.
      // Explicit edits keep their order, and the planner checks the cap.
      plan(history.length>0 && parts.length>0,300);
    }
  };
  for(const id of ['mixSync','mixTransition']) $(id).onchange=()=>plan(history.length>0 && parts.length>0);

  // The picker searches local metadata without opening videos or changing favorites.
  function openBrowser() {
    stopPreview();
    checked=new Set(manual.filter(id=>clipById(id) && inScope(clipById(id))));
    browsePage=1;
    $('mixSearch').value='';
    $('mixOnlyPicked').checked=checked.size>0;
    browser.showModal();
    choosePage();
    $('mixSearch').focus();
  }
  function choosePage() {
    const terms=normalize(value('mixSearch')).split(/[\s,，、]+/).filter(Boolean);
    const entries=clips.filter(c=>inScope(c) && matchesSearch(c,terms));
    entries.sort((a,b)=>($('mixOnlyPicked').checked?Number(checked.has(b.id))-Number(checked.has(a.id)):0) || recorded(b)-recorded(a));
    const perPage=28, pages=Math.max(1,Math.ceil(entries.length/perPage));
    browsePage=Math.max(1,Math.min(pages,browsePage));
    $('mixPage').textContent=`${browsePage} / ${pages}`+t(' 页','');
    $('mixBack').disabled=browsePage<=1;
    $('mixNext').disabled=browsePage>=pages;
    $('mixChoices').innerHTML=entries.slice((browsePage-1)*perPage,browsePage*perPage).map(c=>{
      const info=[date(c,true),c.character,c.map,c.kills==null?'':killLabel(c.kills),time(c.duration)].filter(Boolean).join(' · ');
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
    if(e.target.checked) checked.add(e.target.value);
    else checked.delete(e.target.value);
    pickedText();
  };
  $('mixSearch').oninput=$('mixOnlyPicked').onchange=()=>{browsePage=1;choosePage();};
  $('mixPickClear').onclick=()=>{checked.clear();choosePage();};
  $('mixBack').onclick=()=>{browsePage--;choosePage();};
  $('mixNext').onclick=()=>{browsePage++;choosePage();};
  $('mixPick').onclick=openBrowser;
  $('mixUse').onclick=()=>{
    manual=[...checked];
    browser.close();
    sourceFields();
    plan(false);
  };

  function musicInfo() {
    const track=music?.name||t('选择本地配乐');
    const button=$('mixMusic');
    button.querySelector('span').textContent=importing?t('读取音乐与节拍…'):track;
    button.title=music?track+' · '+time(music.duration):'';
    $('mixMusicClear').hidden=!music;
    $('mixMusicVolume').disabled=!music;
    const hasBeats=music?.beats?.length>0;
    $('mixSync').disabled=!hasBeats;
    if(!hasBeats) $('mixSync').checked=false;
    $('mixBeat').textContent=!music?'':music.bpm?Math.round(music.bpm)+' BPM':hasBeats?t('已检测节拍'):t('未检测到节拍');
    updateActions();
  }
  $('mixMusic').onclick=async()=>{
    if(importing) return;
    stopPreview();
    importing=true;
    musicInfo();
    try {
      const track=await api('music',{});
      if(track.cancelled || !dialog.open) return;
      music=track;
      window.dispatchEvent(new CustomEvent('montagebeats',{detail:music.beats||[]}));
      $('mixSync').checked=!!music.beats?.length;
      plan(history.length>0 && parts.length>0);
    } catch(error){if(dialog.open) toast(error.message);}
    finally {importing=false;musicInfo();}
  };
  $('mixMusicClear').onclick=()=>{
    music=null;
    window.dispatchEvent(new CustomEvent('montagebeats',{detail:[]}));
    musicInfo();
    plan(history.length>0 && parts.length>0);
  };
  for(const type of ['Game','Music']) {
    const slider=$('mix'+type+'Volume');
    slider.oninput=()=>{
      $('mix'+type+'Value').textContent=slider.value+'%';
      if(type==='Game') video.volume=Number(slider.value)/100;
    };
  }
  $('mixExport').onclick=async()=>{
    if(!ready || !parts.length || planning || importing || exporting || currentJob.state==='running') return;
    stopPreview();
    exporting=true;
    updateActions();
    try {
      currentJob=await api('montage',{...options(),parts:compact(parts)});
      dismissed=false;
      showJob();
      schedule(200);
    } catch(error){toast(error.message);}
    finally {exporting=false;updateActions();}
  };
})();
