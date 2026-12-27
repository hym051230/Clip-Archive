'use strict';

(() => {
  const dialog=document.createElement('dialog');
  dialog.id='audioProfileDialog';
  dialog.setAttribute('aria-labelledby','apTitle');
  document.body.append(dialog);

  // Keep edits separate from the status snapshots refreshed by the background poll.
  const names=['Medal','Outplayed','NVIDIA'];
  const modes=['auto','first','game','mute','custom'];
  let source, saved, edits, busy=false;
  const labels={
    auto:['智能推荐','Recommended'],
    first:['音轨 1','Track 1'],
    game:['仅游戏声音','Game only'],
    mute:['静音','Mute'],
    custom:['自定义混音','Custom mix']
  };
  const hints={
    auto:['优先使用推荐轨道，未识别时选音轨 1。','Prefer the recommended track. Otherwise use track 1.'],
    first:['始终使用第一条音轨，可能包含麦克风和队伍语音。','Always use the first track. It may include your mic and team chat.'],
    game:['只选识别出的游戏轨，找不到时静音。游戏内语音可能仍在。','Mute if no game track is detected. In-game chat may still be audible.'],
    mute:['导出无声视频。','Export video without audio.'],
    custom:['按音轨编号混音，未设置的音轨静音，缺失的音轨跳过。','Mix by track number. Unconfigured tracks stay silent. Missing tracks are skipped.']
  };

  function changed(name){
    const a=edits[name], b=saved[name];
    return a.mode!==b.mode || a.levels.length!==b.levels.length || a.levels.some((n,i)=>n!==b.levels[i]);
  }
  function refresh(){
    for(const name of names){
      $('ap'+name).setAttribute('aria-pressed',String(source===name));
      $('apSummary'+name).textContent=t(...labels[edits[name].mode])+(changed(name)?' •':'');
    }
    $('apSave').disabled=!names.some(changed);
    $('apSilent').hidden=edits[source].levels.some(n=>n>0);
    $('apError').textContent='';
  }
  function sliders(){
    const levels=edits[source].levels;
    $('apMinus').disabled=levels.length<=2;
    $('apPlus').disabled=levels.length>=12;
    $('apCount').textContent=t(levels.length+' 条音轨',levels.length+' tracks');
    $('apLevels').innerHTML=levels.map((_,i)=>`
      <div class="ap-level">
        <label for="apTrack${i+1}">${t('音轨 ','Track ')}${i+1}</label>
        <input id="apTrack${i+1}" type="range" min="0" max="150" step="1">
        <output id="apGain${i+1}" for="apTrack${i+1}"></output>
      </div>`).join('');
    levels.forEach((level,i)=>{
      const slider=$('apTrack'+(i+1)), gain=$('apGain'+(i+1));
      const display=()=>{
        gain.textContent=slider.value+'%';
        slider.setAttribute('aria-valuetext',gain.textContent);
      };
      slider.value=level;
      display();
      slider.oninput=()=>{
        levels[i]=Number(slider.value);
        display();
        refresh();
      };
    });
  }
  function select(){
    const mode=edits[source].mode;
    $('apMode-'+mode).checked=true;
    $('apMixer').hidden=mode!=='custom';
    if(mode==='custom') sliders();
    refresh();
  }
  function layout(){
    dialog.innerHTML=`<form id="apForm">
      <div class="dialog-head"><b id="apTitle">${t('音轨偏好','Audio preferences')}</b>
        <button type="button" class="square" id="apClose" aria-label="${t('关闭','Close')}">${icon('x')}</button>
      </div>
      <div id="apSources" role="group" aria-label="${t('录制来源','Recorder')}">
        ${names.map(name=>`<button type="button" id="ap${name}">
          <span>${icon(name.toLowerCase())}${name}</span><small id="apSummary${name}"></small></button>`).join('')}
      </div>
      <div id="apScroll">
        <p>${t('分别设置各来源的自动剪辑和手动导出默认音频。单片导出时仍可改选。','Choose a default for automatic and manual exports from each recorder. You can override it per clip.')}</p>
        <div id="apModes" role="radiogroup" aria-label="${t('导出音频','Export audio')}">
          ${modes.map(key=>`<label><input type="radio" name="apMode" id="apMode-${key}" value="${key}">
            <span><strong>${t(...labels[key])}</strong><small>${t(...hints[key])}</small></span></label>`).join('')}
        </div>
        <section id="apMixer" hidden>
          <div class="row"><b id="apCount"></b><span class="spacer"></span>
            <button type="button" id="apMinus" class="outline" aria-label="${t('移除最后一轨','Remove last track')}">−</button>
            <button type="button" id="apPlus" class="outline" aria-label="${t('添加一条音轨','Add track')}">＋</button>
          </div>
          <div id="apLevels"></div>
          <small>${t('0% 为静音，100% 为原音量。混音轨和独立音轨同时开启可能出现回声。原片超过 12 轨时静音导出。','0% mutes a track. 100% keeps its original level. Mixing combined and separate tracks may duplicate sounds. Clips with more than 12 tracks export silently.')}</small>
          <small id="apSilent" role="status">${t('所有音轨均为静音。','All tracks are muted.')}</small>
        </section>
      </div>
      <small id="apError" role="alert"></small>
      <div id="apActions" class="row">
        <button type="button" class="subtle" id="apReset">${t('重置当前来源','Reset recorder')}</button>
        <span class="spacer"></span><button class="solid" type="submit" id="apSave">${t('保存偏好','Save preferences')}</button>
      </div>
    </form>`;
    $('apClose').onclick=()=>dialog.close();
    for(const name of names) $('ap'+name).onclick=()=>{
      source=name;
      select();
      $('apScroll').scrollTop=0;
    };
    for(const mode of modes) $('apMode-'+mode).onchange=()=>{
      edits[source].mode=mode;
      select();
      if(mode==='custom') $('apMixer').scrollIntoView({block:'nearest'});
    };
    $('apReset').onclick=()=>{
      edits[source]={mode:'auto',levels:[100,0]};
      select();
      $('apScroll').scrollTop=0;
    };
    $('apPlus').onclick=()=>{
      const levels=edits[source].levels;
      if(levels.length<12) levels.push(0);
      sliders();
      refresh();
      $('apTrack'+levels.length).scrollIntoView({block:'nearest'});
    };
    $('apMinus').onclick=()=>{
      const levels=edits[source].levels;
      if(levels.length>2) levels.pop();
      sliders();
      refresh();
    };
    $('apForm').onsubmit=save;
    select();
  }

  async function save(event){
    event.preventDefault();
    const changes=Object.fromEntries(names.filter(changed).map(name=>[name,edits[name]]));
    if(busy || !Object.keys(changes).length) return;
    busy=true;
    $('apForm').inert=true;
    try{
      const info=await api('audio-profiles',{profiles:changes});
      setStatus(info);
      dialog.close();
      window.dispatchEvent(new CustomEvent('audioprofilesaved',{detail:Object.keys(changes)}));
      toast(t('已保存音轨偏好','Audio preferences saved'));
    }catch{
      $('apError').textContent=t('未能保存，请检查本机连接和磁盘空间后重试。','Could not save. Check the app connection and available disk space, then try again.');
    }finally{
      busy=false;
      $('apForm').inert=false;
    }
  }
  dialog.oncancel=e=>{if(busy)e.preventDefault();};
  async function open(recorder='Medal'){
    if(busy || dialog.open) return;
    busy=true;
    try{
      const info=await api('status');
      setStatus(info);
      saved=info.settings.audioProfiles;
      edits=Object.fromEntries(names.map(name=>[name,{mode:saved[name].mode,levels:[...saved[name].levels]}]));
      source=names.includes(recorder)?recorder:'Medal';
      layout();
      dialog.showModal();
    }catch(e){handle(e);}
    finally{busy=false;}
  }
  window.audioProfiles={open};
})();
