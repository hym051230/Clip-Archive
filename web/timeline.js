'use strict';
(() => {
  const editor=$('editor'), track=$('timeTrack'), timeline=$('timeline');
  const dialog=$('evidenceDialog'), beatSource=$('beatSource'), jump=$('eventJump');
  const kinds={
    kill:['击杀','Kill'], knockdown:['击倒','Knockdown'], damage:['伤害','Damage'],
    push:['前压','Push'], armor_break:['破甲','Armor break'], reload:['换弹','Reload'],
    reposition:['拉扯','Reposition'], squad_wipe:['团灭','Squad wipe'],
    assist:['助攻','Assist'], low_health:['残血','Low HP'], death:['死亡','Death'],
    victory:['胜利','Victory'], round_end:['回合结束','Round end'], menu:['菜单','Menu'],
    loss:['回合失败','Round lost'], win:['回合胜利','Round won'], revive:['救援','Revive'],
    loot:['拾取','Loot'], headshot:['爆头','Headshot']
  };
  const cues={
    ...kinds, clutch:['残局','Clutch'], penetration:['穿墙候选','Possible wallbang'],
    burst:['声音峰值','Audio peak'], preaim:['预瞄候选','Possible pre-aim'], approach:['移动接敌','Moving into contact'],
    swap:['换枪','Weapon swap'], heal:['恢复生命','Healing'],
    crossfire:['交火迹象','Fire cue'], map:['打开地图','Map opened'],
    longshot:['远距候选','Possible long shot'], weapon:['武器','Weapon'],
    health:['血量','Health'], weapons:['武器','Weapons'], tags:['战斗标签','Combat tags']
  };
  const kindName=key=>Object.hasOwn(cues,key)?t(...cues[key]):t(labelNames[key]||key||'');
  const pendingKill=e=>e?.kind==='kill' && e.origin==='vision' && e.confirmed!==true;
  const eventName=e=>[kindName(e.kind),pendingKill(e)&&t('待确认','Unconfirmed'),
    e.headshot&&kindName('headshot'),e.penetration&&t('穿墙'),e.longshot&&t('远距')].filter(Boolean).join(' · ');
  const timed=e=>Number.isFinite(e?.t) && e.t>=0;
  const position=()=>player.currentTime||0;
  const duration=()=>active?.duration||0;
  const fraction=sec=>Math.max(0,Math.min(1,sec/(duration()||1)));
  const frameUrl=(at,large=false)=>'/frame/'+encodeURIComponent(active.id)+'?t='+at.toFixed(6)+(large?'&large=1':'');
  let fps=0, peaks=[], beats=[], musicBeats=[], sound=null, request=null, markers=[], evidence=[];
  let loaded=false, wavePending=false, waveError=false, clockFrame=0;
  function clock() {
    $('frameTime').textContent=seconds(position());
    $('needle').style.left=100*fraction(position())+'%';
  }
  function tick() {
    clock();
    if(!player.paused && active) clockFrame=requestAnimationFrame(tick);
  }
  player.addEventListener('playing',()=>{cancelAnimationFrame(clockFrame);tick();});
  player.addEventListener('pause',()=>cancelAnimationFrame(clockFrame));
  player.addEventListener('seeked',clock);
  function seek(sec) {
    if(!active || !Number.isFinite(sec)) return;
    stopPreview();
    player.pause();
    player.currentTime=Math.max(0,Math.min(sec,duration()));
    clock();
  }
  function step(direction) {
    if(!fps || !duration()) return;
    const frame=Math.min(Math.round(position()*fps),Math.ceil(duration()*fps)-1);
    const next=Math.max(0,Math.min(frame+direction,Math.ceil(duration()*fps)-1));
    seek(next/fps);
  }
  $('frameBack').onclick=()=>step(-1);
  $('frameNext').onclick=()=>step(1);
  editor.addEventListener('keydown',event=>{
    if(event.target.closest('input,select,textarea,video,[contenteditable]') ||
      event.metaKey || event.altKey || event.ctrlKey || dialog.open) return;
    if(event.key===',' || event.key==='.') {
      event.preventDefault();
      step(event.key===','?-1:1);
    }
  });
  $('timelineRate').onchange=e=>{player.playbackRate=Number(e.target.value);};
  player.addEventListener('ratechange',()=>{$('timelineRate').value=String(player.playbackRate);});

  // All samples and beat marks are in source time. The optional montage track
  // starts at zero and is shown once as a timing reference, never played here.
  function drawWave() {
    if(!active) return;
    const canvas=$('waveform'), w=track.clientWidth, h=track.clientHeight;
    if(!w || !h) return;
    const ratio=window.devicePixelRatio||1;
    canvas.width=Math.round(w*ratio);
    canvas.height=Math.round(h*ratio);
    const ctx=canvas.getContext('2d');
    ctx.scale(ratio,ratio);
    const marks=beatSource.value==='music'?musicBeats:beatSource.value==='original'?beats:[];
    ctx.fillStyle='#dcb6ff';
    let last=-3;
    for(const m of marks) {
      if(!Number.isFinite(m) || m<0 || m>duration()) continue;
      const x=Math.round(fraction(m)*w);
      if(x-last<3) continue;
      last=x;
      ctx.fillRect(x,h-6,1,6);
    }
    if(!peaks.length) return;
    const bars=Math.min(peaks.length,Math.floor(w/3));
    ctx.fillStyle='rgba(189,239,232,.8)';
    for(let i=0;i<bars;i++){
      let peak=0;
      for(let j=Math.floor(i*peaks.length/bars);j<Math.floor((i+1)*peaks.length/bars);j++)
        peak=Math.max(peak,Number(peaks[j])||0);
      const amplitude=Math.max(.5,Math.min(peak,1)*(h-11)/2);
      ctx.fillRect(Math.floor(i*w/bars),h/2-amplitude,Math.max(1,Math.floor(w/bars)-1),amplitude*2);
    }
  }
  function waveStatus() {
    const withMusic=musicBeats.length>0;
    beatSource.querySelector('[value="music"]').disabled=!withMusic;
    if(!withMusic && beatSource.value==='music') beatSource.value='original';
    const music=beatSource.value==='music';
    const count=(music?musicBeats:beats).filter(n=>n>=0 && n<=duration()).length;
    const state=wavePending?t('读取波形…','Reading audio…'):waveError?t('波形不可用','Audio unavailable'):
      sound==='-1'?t('静音'):!peaks.length?t('无波形','No waveform'):'';
    const note=beatSource.value==='off'?'':count?t(count+' 拍',count+' beats'):wavePending?'':t('未检测到节拍');
    $('waveState').textContent=[state,note].filter(Boolean).join(' · ');
    beatSource.title=music?t('从 0 秒起对照合集配乐，仅显示节拍，不更改单片音轨。','Montage music beats from 0 s. This guide does not change the clip audio.'):
      t('紫色刻度为所选音轨的节拍。','Purple ticks mark beats on the selected track.');
    $('frameBack').disabled=$('frameNext').disabled=!fps;
    $('frameTime').title=fps?Number(fps.toFixed(3))+' FPS':t('帧率未知','Frame rate unknown');
  }
  async function audio() {
    const value=$('audio').value||'0';
    if(!active || sound===value) return;
    sound=value;
    request?.abort();
    const controller=request=new AbortController();
    peaks=[];beats=[];waveError=false;wavePending=true;
    waveStatus();drawWave();
    try {
      const r=await fetch('/timeline/'+encodeURIComponent(active.id)+'?audio='+encodeURIComponent(value),{signal:controller.signal});
      if(!r.ok) throw Error();
      const data=await r.json();
      if(controller!==request) return;
      if(Number.isFinite(data.fps) && data.fps>0) fps=data.fps;
      if(sound!=='-1'){
        if(Array.isArray(data.peaks)) peaks=data.peaks;
        if(Array.isArray(data.beats)) beats=data.beats;
      }
    } catch {
      if(controller===request) waveError=true;
    } finally {
      if(controller===request) {wavePending=false;waveStatus();drawWave();}
    }
  }
  beatSource.onchange=()=>{waveStatus();drawWave();};
  window.addEventListener('montagebeats',e=>{
    musicBeats=Array.isArray(e.detail)?e.detail:[];
    beatSource.value=musicBeats.length?'music':'original';
    if(active) {waveStatus();drawWave();}
  });
  function redraw(){
    if(!active) return;
    const n=Math.max(2,Math.min(10,Math.floor(track.clientWidth/90)));
    $('timeRuler').replaceChildren(...Array.from({length:n+1},(_,i)=>{
      const point=document.createElement('span');
      const sec=i*duration()/n;
      point.textContent=duration()<n?seconds(sec):time(Math.round(sec));
      point.style.left=i/n*100+'%';
      return point;
    }));
    drawWave();
    clock();
  }
  new ResizeObserver(redraw).observe(track);
  const peek=$('framePeek'), peekImage=peek.querySelector('img'), peekLabel=peek.querySelector('span');
  let peekTimer=0, hoverTime=null;
  function leave() {
    clearTimeout(peekTimer);
    hoverTime=null;
    peek.hidden=true;
    peekImage.removeAttribute('src');
  }
  function pointAt(e) {
    const pin=e.target.closest('[data-pin]');
    if(pin) return markers[Number(pin.dataset.pin)]?.t;
    const rect=track.getBoundingClientRect();
    const sec=(e.clientX-rect.left)/rect.width*duration();
    return Math.min(Math.max(0,duration()-.001),Math.max(0,sec));
  }
  timeline.onpointermove=e=>{
    if(!duration() || e.pointerType==='touch') return;
    const sec=pointAt(e);
    if(!Number.isFinite(sec)) return;
    // Request the frame visible at this timestamp, even on variable-rate video.
    const at=sec;
    if(at===hoverTime) return;
    hoverTime=at;
    peek.hidden=false;
    const half=peek.offsetWidth/2;
    const x=track.offsetLeft+track.clientWidth*fraction(at);
    peek.style.left=Math.max(half,Math.min(timeline.clientWidth-half,x))+'px';
    const pin=e.target.closest('[data-pin]');
    peekLabel.textContent=seconds(at)+(pin?' · '+eventName(markers[Number(pin.dataset.pin)]):'');
    peekImage.hidden=true;
    clearTimeout(peekTimer);
    peekTimer=setTimeout(()=>{
      if(!active || hoverTime!==at) return;
      peekImage.onload=()=>{if(hoverTime===at) peekImage.hidden=false;};
      peekImage.src=frameUrl(at);
    },125);
  };
  timeline.onpointerleave=leave;
  timeline.onpointercancel=leave;
  timeline.onclick=e=>{
    if(e.target.closest('input,button') || !duration()) return;
    seek(pointAt(e));
  };
  function nav(dir) {
    const list=dir===1?markers:[...markers].reverse();
    const next=list.find(m=>(m.t-position())*dir>.005)||list[0];
    if(next) seek(next.t);
  }
  $('prevMarker').onclick=()=>nav(-1);
  $('nextMarker').onclick=()=>nav(1);
  jump.onchange=()=>{
    const m=markers[parseInt(jump.value,10)];
    if(m) seek(m.t);
    jump.value='';
  };
  function renderMarkers() {
    const manual=Array.isArray(active.eventEdits);
    const label=t(markers.length+' 个事件',markers.length+(markers.length===1?' event':' events'));
    const main=new Option((manual?t('手动'):t('自动'))+' · '+label,'');
    jump.replaceChildren(main);
    const pins=$('timePins');
    pins.replaceChildren();
    markers.forEach((e,i)=>{
      const title=seconds(e.t)+'  '+eventName(e);
      jump.add(new Option(title,String(i)));
      const pin=document.createElement('button');
      pin.type='button';
      pin.dataset.pin=i;
      pin.className=['kill','knockdown','squad_wipe'].includes(e.kind)?'frag':
        ['victory','round_end','death','menu'].includes(e.kind)?'boundary':'context';
      pin.setAttribute('aria-label',title);
      pin.tabIndex=-1;
      pin.style.left=100*fraction(e.t)+'%';
      pin.onclick=()=>seek(e.t);
      pins.append(pin);
    });
    $('prevMarker').disabled=$('nextMarker').disabled=jump.disabled=!markers.length;
    $('openEvidence').disabled=$('newMarker').disabled=!loaded;
    $('evidenceCount').textContent=evidence.length||'';
  }

  // Keep original detections visible alongside manual corrections. Two kills
  // may share a timestamp; pair each evidence row with at most one marker.
  const markerKey=e=>e.kind+'@'+e.t;
  function update(data) {
    const available=new Map();
    markers=(data.events||[]).filter(timed).slice().sort((a,b)=>a.t-b.t);
    markers.forEach((item,index)=>{
      const key=markerKey(item);
      if(!available.has(key)) available.set(key,[]);
      available.get(key).push(index);
    });
    evidence=(data.evidence||[]).map(row=>{
      const marker=available.get(markerKey(row))?.shift();
      return {...row,marker,confirmed:markers[marker]?.confirmed};
    });
    for(const [key,entry] of Object.entries(data.labels||{})){
      if(!Object.hasOwn(inputs,key) || (key==='rank' && active.game!=='apex')) continue;
      if(!evidence.some(e=>e.kind===key)) evidence.push({...entry,field:key,kind:key});
    }
    evidence=evidence.filter(e=>active.game==='apex' || e.kind!=='rank');
    loaded=true;
    renderMarkers();
    if(dialog.open && !saving) {
      // An analysis can finish while a correction is being entered. Never
      // apply an index captured against a different set of markers.
      if(snapshot!==JSON.stringify(markers)){
        browse(tab);
        $('inspectError').textContent=t('分析结果已更新，请重新选择事件。','Analysis updated. Select the event again.');
      }
    }
  }
  const form=$('inspectForm'), markerTime=$('markerTime'), markerKind=$('markerKind');
  const frame=$('inspectFrame'), frameMessage=$('inspectEmpty'), fieldInput=$('fieldValue');
  const zoom=$('frameZoom'), large=$('frameLarge');
  $('zoomEvidence').onclick=()=>{
    large.src=frame.src;
    large.alt=$('inspectTitle').textContent;
    zoom.showModal();
    zoom.scrollTop=zoom.scrollLeft=0;
  };
  zoom.onclose=()=>large.removeAttribute('src');
  large.onclick=()=>zoom.close();
  const traitFields={headshot:'isHeadshot',penetration:'isPenetration',longshot:'isLongshot'};
  let tab='evidence', selected=null, editing=null, key='', saving=false, snapshot='', frameTimer=0;
  function media(at) {
    clearTimeout(frameTimer);
    frame.hidden=$('zoomEvidence').hidden=true;
    frame.removeAttribute('src');
    $('seekEvidence').hidden=!Number.isFinite(at);
    if(!Number.isFinite(at)) {
      frameMessage.textContent=t('该结果未保存时间点，请重新分析画面。','No timestamp saved. Analyze this clip again for frames.');
      return;
    }
    $('inspectStamp').textContent=seconds(at);
    $('seekEvidence').onclick=()=>{dialog.close();seek(at);};
    frameMessage.textContent=t('读取原片…','Loading frame…');
    frameTimer=setTimeout(()=>{
      if(!dialog.open || !active) return;
      frame.onload=()=>{frame.hidden=$('zoomEvidence').hidden=false;frameMessage.textContent='';};
      frame.onerror=()=>{frameMessage.textContent=t('无法读取这一帧。');};
      frame.src=frameUrl(at,true);
    },95);
  }
  function updateTraitVisibility() {
    $('killTraits').hidden=markerKind.value!=='kill';
  }
  markerKind.onchange=updateTraitVisibility;
  markerTime.oninput=()=>{
    if(markerTime.value!=='' && markerTime.validity.valid && markerTime.valueAsNumber<duration()) media(markerTime.valueAsNumber);
  };
  const source=row=>({
    recorder:t('录制标记','Recorder marker'), manual:t('手动标记','Manual marker'),
    both:t('录制与画面','Recorder and video'), audio:t('音频线索','Audio cue')
  })[row.origin]||t('画面识别','Video analysis');
  const score=row=>!['manual','recorder'].includes(row.origin) && Number.isFinite(row.score) && row.score>=0 && row.score<=1?
    Math.round(row.score*100)+'%':'';
  const displayName=row=>{
    const value=row.value;
    const extra=value==null || value===''?'':' · '+(row.kind==='rank'?t(value):String(value));
    return eventName(row)+extra;
  };
  function inspect(row,index,creating=false) {
    if(saving) return;
    selected=row;
    editing=creating?null:tab==='markers'?index:row?.marker;
    key=editing!=null || creating?'':Object.hasOwn(inputs,row?.field)?row.field:'tagEdits';
    $('inspectError').textContent='';
    $('inspectList').querySelectorAll('button').forEach((button,i)=>button.setAttribute('aria-pressed',i===index?'true':'false'));
    form.hidden=!row;
    $('deleteMarker').hidden=editing==null;
    if(!row) {
      media(null);
      frameMessage.textContent=tab==='markers'?t('在播放位置添加第一个事件。','Add the first event at the playhead.'):
        t('暂无识别依据，请先分析画面。','Analyze the clip to review detections.');
      $('inspectTitle').textContent=$('inspectReason').textContent='';
      $('inspectScore').hidden=true;
      return;
    }
    const confidence=score(row);
    $('inspectTitle').textContent=creating?t('添加事件'):displayName(row);
    $('inspectScore').textContent=confidence?t('置信度 ','Confidence ')+confidence:'';
    $('inspectScore').hidden=!confidence;
    const status=key && key!=='tagEdits'?(key in (active.vision||{})?t('已补全'):t('待确认')):'';
    $('inspectReason').textContent=creating?t('以当前播放位置为起点，可微调秒数。','Adjust the time to move this marker from the playhead.'):
      [source(row),status,row.reason?t(row.reason):''].filter(Boolean).join(' · ');
    media(timed(row)?row.t:null);
    $('markerFields').hidden=markerTime.disabled=markerKind.disabled=!!key;
    $('labelFields').hidden=fieldInput.disabled=!key;
    $('saveEvidence').textContent=creating?t('添加事件'):t('保存纠正','Save correction');
    if(!key) {
      const item=creating?row:markers[editing];
      const options=Object.keys(kinds);
      if(!options.includes(item.kind)) options.push(item.kind);
      markerKind.replaceChildren(...options.map(k=>new Option(kindName(k),k)));
      markerKind.value=item.kind;
      markerTime.max=duration();
      markerTime.value=item.t;
      for(const [flag,id] of Object.entries(traitFields)) $(id).checked=item[flag]===true;
      updateTraitVisibility();
      $('inspectNote').textContent=pendingKill(item)?
        t('选择「击杀」并保存可确认这一项。其他待确认击杀不会写入手动事件。',
          'Save as a kill to confirm this marker. Other unconfirmed kills stay out of manual events.'):
        markers.some(pendingKill)?
        t('手动事件不包含待确认的击杀。恢复自动事件后可重新核对。',
          'Manual events skip unconfirmed kills. Restore automatic events to review them again.'):
        t('保存后用手动事件重新选段，可恢复自动。','Manual events update suggested cuts. You can restore automatic events.');
    } else {
      const tags=key==='tagEdits';
      $('fieldName').textContent=tags?t('战斗标签'):t(labelNames[key]);
      const field=$(tags?'editTags':inputs[key]);
      fieldInput.removeAttribute('list');
      fieldInput.type=field.type;
      for(const attr of ['min','max','maxlength','list']){
        if(field.hasAttribute(attr)) fieldInput.setAttribute(attr,field.getAttribute(attr));
        else fieldInput.removeAttribute(attr);
      }
      fieldInput.value=tags?field.value:key==='rank'?t(row.value):row.value??'';
      $('inspectNote').textContent=tags?t('用空格或逗号分隔。修改后将替代自动标签。'):
        t('当前值 ','Current ')+(field.value||'—')+t(' · 仅保存到本地',' · Saved locally');
    }
  }
  function browse(next,create=false) {
    if(saving) return;
    tab=next;
    snapshot=JSON.stringify(markers);
    const events=next==='markers';
    const items=events?markers:evidence;
    $('showCandidates').setAttribute('aria-pressed',String(!events));
    $('showMarkers').setAttribute('aria-pressed',String(events));
    $('autoMarkers').hidden=!Array.isArray(active.eventEdits);
    const list=$('inspectList');
    list.replaceChildren();
    let nearest=0;
    items.forEach((row,i)=>{
      const button=document.createElement('button');
      const title=document.createElement('b'), info=document.createElement('span');
      title.textContent=displayName(row);
      info.textContent=[timed(row)?seconds(row.t):'',score(row)||source(row)].filter(Boolean).join(' · ');
      button.append(title,info);
      button.onclick=()=>inspect(row,i);
      list.append(button);
      if(timed(row) && (!timed(items[nearest]) || Math.abs(row.t-position())<Math.abs(items[nearest].t-position()))) nearest=i;
    });
    if(create) {
      const at=Math.max(0,Math.min(Number(position().toFixed(4)),duration()-.001));
      inspect({kind:'kill',t:at},-1,true);
    } else {
      inspect(items[nearest],nearest);
      list.children[nearest]?.scrollIntoView({block:'nearest',inline:'nearest'});
    }
  }
  function launch(create=false) {
    if(!active || !loaded || saving) return;
    leave();
    stopPreview();
    player.pause();
    dialog.showModal();
    browse(create || (!evidence.length && markers.length)?'markers':'evidence',create);
  }
  $('openEvidence').onclick=()=>launch();
  $('newMarker').onclick=()=>launch(true);
  $('showCandidates').onclick=()=>browse('evidence');
  $('showMarkers').onclick=()=>browse('markers');
  $('addMarker').onclick=()=>browse('markers',true);
  dialog.onclose=()=>{
    clearTimeout(frameTimer);
    frame.removeAttribute('src');
  };
  async function save(action) {
    if(!active || saving || (!selected && action!=='reset')) return;
    const target=active, eventEdit=action!=='save' || !key;
    const error=$('inspectError');
    error.textContent='';
    if(snapshot!==JSON.stringify(markers)) {
      browse(tab);
      error.textContent=t('分析结果已更新，请重新选择事件。','Analysis updated. Select the event again.');
      return;
    }
    const buttons=dialog.querySelectorAll('button');
    saving=true;
    buttons.forEach(button=>button.disabled=true);
    try {
      if(eventEdit){
        const events=markers.slice();
        if(action==='delete') events.splice(editing,1);
        else if(action!=='reset'){
          const at=markerTime.valueAsNumber;
          if(!Number.isFinite(at) || at<0 || at>=duration()) throw Error(t('请检查事件类型和时间。'));
          const original=markers[editing];
          const item={...(original?.kind===markerKind.value?original:{}),kind:markerKind.value,t:at,origin:'manual'};
          delete item.confirmed;
          if(item.kind==='kill') for(const [flag,id] of Object.entries(traitFields)) item[flag]=$(id).checked;
          if(editing==null) events.push(item);
          else events[editing]=item;
        }
        // The server treats every submitted marker as manually verified. Apply
        // the edit by index first so stacked and same-tick kills stay distinct.
        const updated=await api('events',{id:target.id,events:action==='reset'?null:events.filter(e=>!pendingKill(e))});
        if(typeof client!=='undefined')client.edited();
        const row=clips.find(c=>c.id===target.id);
        if(row) {
          const kills=$('editKills');
          if(active===target && kills.value===String(target.kills??'')) kills.value=updated.kills??'';
          Object.assign(row,updated);
          searchIndex.delete(row);
          if(!Array.isArray(updated.eventEdits)) delete row.eventEdits;
          updateSidebar();
          draw();
        }
        if(active!==target) return;
        if(selectedCut) resetTime();
      } else {
        const value=fieldInput.value.trim();
        const normalized=key==='rank'?storedRank(value):key==='kills'?(value===''?null:Number(value)):value;
        await edit(target,{[key]:normalized});
        if(active!==target) return;
        if(key==='tagEdits') combatInfo(target,true);
        else if(key==='rank') $('editRank').value=$('editRank').defaultValue=t(rankText(target));
        else $(inputs[key]).value=target[key]??'';
      }
      await loadCuts();
      if(active!==target) return;
      dialog.close();
      toast(action==='reset'?t('已恢复自动事件','Automatic events restored'):t('已保存到本地库'));
    } catch(e) {
      error.textContent=e instanceof TypeError?t('连接已中断，请重新启动 Clip Archive。'):e.message;
    } finally {
      saving=false;
      buttons.forEach(button=>button.disabled=false);
    }
  }
  dialog.oncancel=e=>{if(saving) e.preventDefault();};
  form.onsubmit=e=>{e.preventDefault();save('save');};
  $('deleteMarker').onclick=()=>save('delete');
  $('autoMarkers').onclick=()=>save('reset');
  function close() {
    if(zoom.open) zoom.close();
    if(dialog.open) dialog.close();
    request?.abort();
    request=null;
    cancelAnimationFrame(clockFrame);
    leave();
    sound=null;
    fps=0;peaks=[];beats=[];markers=[];evidence=[];
    loaded=false;
  }
  function open() {
    close();
    player.playbackRate=1;
    $('timelineRate').value='1';
    redraw();
    renderMarkers();
    audio();
  }
  window.clipTimeline={open,close,redraw,update,audio,seek,kindName};
})();
