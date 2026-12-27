'use strict';
(() => {
  // Hovering never starts a transcode. Only one muted element can be active.
  let hover=null;
  function stopHover() {
    const h=hover;
    if(!h) return;
    hover=null;
    clearTimeout(h.timer);
    clearTimeout(h.end);
    h.card.classList.remove('previewing');
    if(h.media) {
      h.media.onerror=h.media.onloadeddata=h.media.onplaying=h.media.onload=null;
      h.media.pause?.();
      h.media.removeAttribute('src');
      h.media.load?.();
      h.media.remove();
    }
  }
  function available(h) {
    return hover===h && h.card.isConnected && h.card.matches(':hover') &&
      !lastStatus?.automation?.gamePaused && !document.hidden && !document.querySelector('dialog[open]');
  }
  function reveal(h) {
    if(!available(h)) return;
    h.card.classList.add('previewing');
    h.media.classList.add('has-picture');
  }
  function frames(h) {
    // If native playback fails, show a handful of small local timeline frames.
    // Keep one request in flight, even for expensive AV1 sources.
    if(!available(h) || h.fallback || !h.clip.duration) return;
    h.fallback=true;
    h.media.onerror=null;
    h.media.pause();
    h.media.removeAttribute('src');
    h.media.load();
    h.media.remove();
    const img=h.media=document.createElement('img');
    img.className='hover-play';
    img.alt='';
    img.onerror=()=>{if(hover===h) stopHover();};
    h.still.append(img);
    let i=0;
    function next() {
      if(!available(h) || i===5) return;
      const at=h.at+(i++ * Math.min(.6,(h.clip.duration-h.at)/5));
      img.src='/frame/'+h.clip.id+'?t='+at.toFixed(4);
    }
    img.onload=()=>{
      if(!available(h)) return;
      reveal(h);
      h.timer=setTimeout(next,480);
    };
    next();
  }
  function startHover(h) {
    if(!available(h)) return;
    const video=h.media=document.createElement('video');
    video.muted=video.defaultMuted=video.playsInline=true;
    video.disablePictureInPicture=true;
    video.className='hover-play';
    video.setAttribute('aria-hidden','true');
    video.preload='metadata';
    video.onplaying=()=>video.videoWidth ? reveal(h) : frames(h);
    video.onerror=()=>frames(h);
    video.onended=()=>{if(hover===h) stopHover();};
    h.still.append(video);
    video.src='/video/'+h.clip.id+'#t='+h.at.toFixed(2);
    video.play().catch(()=>frames(h));
    h.end=setTimeout(()=>{if(hover===h) stopHover();},4400);
  }
  document.addEventListener('pointerover',e=>{
    const card=e.target.closest?.('.card[data-play]');
    if(!card || hover?.card===card || e.pointerType!=='mouse' || e.buttons ||
       window.matchMedia('(prefers-reduced-motion: reduce)').matches || lastStatus?.automation?.gamePaused) return;
    stopHover();
    const clip=clips.find(c=>c.id===card.dataset.play), still=card.querySelector('.still');
    if(!clip || !still) return;
    const event=clip.events?.find(e=>e.kind==='kill' || e.kind==='knock');
    const at=Math.max(0,Math.min((event?.t??(clip.duration||0)*.35)-1.5,(clip.duration||0)-4));
    const h=hover={card,clip,still,at};
    h.timer=setTimeout(()=>startHover(h),430);
  });
  document.addEventListener('pointerout',e=>{
    if(hover && hover.card.contains(e.target) &&
       (!e.relatedTarget?.nodeType || !hover.card.contains(e.relatedTarget))) stopHover();
  });
  document.addEventListener('pointerdown',stopHover,true);
  document.addEventListener('scroll',stopHover,true);
  document.addEventListener('visibilitychange',stopHover);
  window.addEventListener('blur',stopHover);
  window.addEventListener('archivestatus',e=>{
    if(hover && (!hover.card.isConnected || e.detail.automation?.gamePaused)) stopHover();
  });

  // Single-clip export controls. New stems start silent until the user opts in.
  const box=document.createElement('div');
  box.id='exportPlayback';
  box.innerHTML='<label id="mixToggle" hidden><input type="checkbox" id="exportMix"><span></span></label>'+
    '<div id="stemPanel" hidden><div id="stemSliders"></div><p></p></div>'+
    '<label id="sourceRate"><input type="checkbox" id="sourceFps"><span></span></label>';
  $('normalizeOption').before(box);
  const mix=$('exportMix'), fps=$('sourceFps'), sliders=$('stemSliders');
  let tracks=[], deferred=null;
  function labels() {
    $('mixToggle').querySelector('span').textContent=t('分轨调节导出音量','Mix audio tracks on export');
    $('sourceRate').querySelector('span').textContent=t('按原始帧率导出','Keep source frame rate');
    $('sourceRate').title=t('保留高帧率。大小上限不变时，单帧细节可能减少。','Keeps high frame rates. A fixed size limit can reduce detail per frame.');
    $('stemPanel').querySelector('p').textContent=t('试听混音时可实时调节。0% 移除该轨。','Adjust live while previewing the mix. 0% omits a track.');
  }
  labels();
  function renderTracks(levels=null) {
    const selected=Number($('audio').value);
    const canMix=tracks.length>=1 && tracks.length<=12 && selected>=0 && selected<tracks.length;
    $('mixToggle').hidden=!canMix;
    if(!canMix) mix.checked=false;
    $('stemPanel').hidden=!mix.checked;
    $('audio').disabled=mix.checked;
    $('trackInfo').hidden=mix.checked;
    sliders.replaceChildren();
    if(mix.checked) for(const track of tracks) {
      const row=document.createElement('label');
      const name=document.createElement('span');
      name.textContent=t(track.label);
      name.title=t(track.reason);
      const input=document.createElement('input'), value=document.createElement('output');
      input.type='range';
      input.min='0';input.max='150';input.step='1';
      input.value=levels?.[track.index]??(track.index===selected?100:0);
      input.oninput=()=>{
        value.textContent=input.value+'%';
        input.setAttribute('aria-valuetext',value.textContent);
      };
      input.oninput();
      row.append(name,value,input);
      sliders.append(row);
    }
    window.clipAudition?.sync(tracks);
  }
  mix.addEventListener('change',()=>renderTracks());
  function options() {
    const levels=mix.checked?[...sliders.querySelectorAll('input')].map(i=>Number(i.value)):deferred;
    return {mix:levels??null,sourceFps:fps.checked,denoiseTrack:window.clipAudition?.selection()??null};
  }
  function restore(data={}) {
    fps.checked=data.sourceFps===true;
    const levels=data.mix;
    deferred=Array.isArray(levels) && levels.length>=1 && levels.length<=12 &&
      levels.every(n=>Number.isInteger(n) && n>=0 && n<=150)?levels.slice():null;
    if(tracks.length) {
      mix.checked=deferred?.length===tracks.length;
      renderTracks(deferred);
      deferred=null;
    }
    window.clipAudition?.restore(data);
  }
  function updateTracks(rows) {
    tracks=rows;
    if(tracks.length && deferred) {
      restore(options());
    } else {
      renderTracks();
    }
  }

  // Only an explicit player open can request a temporary compatibility copy.
  // Never swap a clip's export, analysis, or calibration source.
  const note=document.createElement('div');
  note.id='playbackNote';
  note.setAttribute('role','status');
  note.hidden=true;
  player.after(note);
  let session=null;
  function close() {
    if(session) clearTimeout(session.timer);
    session=null;
    note.hidden=true;
    tracks=[];
    deferred=null;
    mix.checked=fps.checked=false;
    renderTracks();
  }
  function open(clip,autoplay) {
    stopHover();
    close();
    session={id:clip.id,autoplay,requested:false,proxy:false};
  }
  async function convert(s) {
    if(session!==s) return;
    try {
      const data=await api('playback',{id:s.id});
      if(session!==s) return;
      if(data.state==='ready') {
        s.proxy=true;
        note.textContent=t('兼容预览 · H.264 · 剪辑与导出仍使用原片','H.264 preview · Editing and export still use the original');
        const at=player.currentTime || s.at;
        player.src='/compatible/'+s.id;
        if(at) player.currentTime=at;
        if(s.autoplay && !document.hidden) player.play().catch(()=>{});
        return;
      }
      if(data.state==='paused') {
        note.textContent=t('游戏运行中，结束后再生成兼容预览。','Compatibility preview will start when the game closes.');
      } else if(data.state==='busy') {
        note.textContent=t('正在等待其他预览完成…','Waiting for another preview…');
      } else if(data.state==='running') {
        note.textContent=t('正在本机生成兼容预览','Preparing a local H.264 preview')+' · '+Math.floor(data.progress*100)+'%';
      } else {
        throw Error();
      }
      s.timer=setTimeout(()=>convert(s),data.state==='paused'?3000:850);
    } catch {
      if(session!==s) return;
      note.hidden=true;
      $('videoError').hidden=false;
    }
  }
  function fallback() {
    const s=session;
    if(!s) return false;
    if(s.proxy) {
      note.hidden=true;
      return false;
    }
    if(s.requested) return true;
    s.requested=true;
    s.at=player.currentTime;
    player.pause();
    note.hidden=false;
    note.textContent=t('正在准备兼容预览…','Preparing compatibility preview…');
    convert(s);
    return true;
  }
  // Some platforms support the audio track alone and report no decode error.
  player.addEventListener('loadeddata',()=>{
    if(session && !session.requested && !player.videoWidth && player.duration>0) fallback();
  });
  window.addEventListener('languagechange',()=>{
    labels();
    renderTracks(options().mix);
  });
  window.clipPlayback={open,close,options,restore,tracks:updateTracks,fallback};
})();
