'use strict';
(() => {
  // Audio track numbers in API requests and saved mixes are zero-based.
  function profile(audio, mix, previous) {
    if (mix) return {mode:'custom', levels:mix.length===1 ? [...mix,0] : mix.slice()};
    if (audio>0) {
      const levels=Array(audio+1).fill(0);
      levels[audio]=100;
      return {mode:'custom',levels};
    }
    return {mode:audio<0?'mute':'first',levels:previous?.levels?.slice() || [100,0]};
  }

  function decode(context, data, track) {
    if (data.track!==track || data.rate!==24000 || !Number.isInteger(data.frames) ||
        data.frames<1 || data.frames>8*data.rate || data.pcm.length!==4*Math.ceil(data.frames*4/3)) {
      throw Error('Invalid preview');
    }
    const raw=atob(data.pcm);
    if (raw.length!==data.frames*4) throw Error('Incomplete preview');
    const buffer=context.createBuffer(2,data.frames,data.rate);
    for (let channel=0;channel<2;channel++) {
      const samples=buffer.getChannelData(channel);
      for (let i=0,p=channel*2;i<samples.length;i++,p+=4) {
        const n=raw.charCodeAt(p) | raw.charCodeAt(p+1)<<8;
        samples[i]=(n<<16>>16)/32768;
      }
    }
    return buffer;
  }

  // Pre-fader meter: even a muted track can be identified before enabling it.
  function peak(buffer, time) {
    const end=Math.min(buffer.length,Math.floor(time*buffer.sampleRate));
    let n=0;
    for (let c=0;c<2;c++) {
      const samples=buffer.getChannelData(c);
      for (let i=Math.max(end-1200,0);i<end;i++) n=Math.max(n,Math.abs(samples[i]));
    }
    return n;
  }
  if (typeof module!=='undefined' && module.exports) {
    module.exports={profile,decode,peak};
    return;
  }

  const panel=document.createElement('details');
  window.decodeClipPCM=decode;
  panel.id='audition';
  panel.hidden=true;
  panel.innerHTML='<summary><span></span><small></small></summary>'+
    '<div class="listen-body"><button id="listenMix" class="outline" type="button"></button>'+
    '<progress max="1" value="0"></progress><div id="listenTracks"></div>'+
    '<label><span id="listenMic"></span><select id="denoiseTrack"></select></label>'+
    '<p id="listenHint"></p><button id="listenSave" type="button" class="subtle"></button>'+
    '<p id="listenStatus" role="status"></p></div>';
  $('mixToggle').before(panel);
  const warning=document.createElement('p');
  warning.id='listenWarning';
  warning.hidden=true;
  $('export').before(warning);
  const listen=$('listenMix'), list=$('listenTracks'), noise=$('denoiseTrack');
  const progress=panel.querySelector('progress'), save=$('listenSave'), note=$('listenStatus');
  const canSave=()=>['Medal','Outplayed','NVIDIA'].includes(active?.source);
  const mixing=()=>$('exportMix').checked;
  let rows=[], session=null, saving=false;

  function levels() {
    return mixing() ? [...$('stemSliders').querySelectorAll('input')].map(i=>Number(i.value)) :
      rows.map(({index})=>index===Number($('audio').value)?100:0);
  }
  function selection() {
    const index=Number(noise.value);
    return noise.value!=='' && levels()[index]>0 ? index : null;
  }

  function draw() {
    const volume=levels();
    const live=session && session.solo===null;
    listen.textContent=live?t('停止试听','Stop preview'):mixing()?t('试听混音','Preview mix'):t('试听所选音轨','Preview selected track');
    listen.disabled=!live && !mixing() && !volume.some(Boolean);
    listen.setAttribute('aria-pressed',String(!!live));
    panel.querySelector('small').textContent=selection()===null?'8 s':t('降噪 · ','Denoise · ')+(selection()+1);
    for (const {index,button,label,output} of rows) {
      const solo=index===session?.solo;
      button.setAttribute('aria-pressed',String(solo));
      button.setAttribute('aria-label',(solo?t('停止试听','Stop preview'):t('单独试听','Solo'))+' · '+label);
      output.textContent=solo?t('独听','Solo'):volume[index]+'%';
    }
    save.hidden=!canSave();
    save.disabled=saving;
    save.textContent=t('保存为 ','Save as ')+active?.source+t(' 默认音轨',' audio default');
    warning.hidden=!volume.some(Boolean);
    warning.textContent=t('分享前请试听，确认是否保留麦克风和队伍语音。','Before sharing, check the mix for microphone and team chat.');
    $('listenHint').textContent=noise.value!=='' && selection()===null ?
      t('所选降噪轨未启用，仅独听时降噪。','Selected mic is muted. Noise reduction applies to solo only.') :
      t('从播放位置试听最多 8 秒。点音轨可独听原音量，电平显示调节前的声音。响度均衡仅用于导出。','Preview up to 8 s from the playhead. Click a track to solo at full volume. Meters show input levels. Loudness leveling runs on export.');
  }

  function stop() {
    const s=session;
    if (!s) return;
    session=null;
    s.abort.abort();
    cancelAnimationFrame(s.frame);
    for (const {node} of s.stems) {
      node.onended=null;
      node.disconnect();
    }
    s.context.close().catch(()=>{});
    for (const row of rows) row.meter.style.transform='scaleX(0)';
    progress.value=0;
    note.textContent='';
    draw();
  }

  function applyGains() {
    const s=session;
    const volume=levels();
    if (s) for (const {index,gain} of s.stems) {
      const level=s.solo===null ? volume[index]/100 : 1;
      gain.gain.setTargetAtTime(level,s.context.currentTime,.006);
    }
    draw();
  }

  function tick(s) {
    if (s!==session) return;
    const time=Math.max(0,s.context.currentTime-s.at);
    progress.value=time/s.stems[0].node.buffer.duration;
    for (const {index,node} of s.stems) {
      const level=peak(node.buffer,time);
      const width=Math.max(0,1+20*Math.log10(level || .0001)/60);
      rows[index].meter.style.transform='scaleX('+width+')';
    }
    s.frame=requestAnimationFrame(()=>tick(s));
  }

  async function play(solo) {
    const toggle=session?.solo===solo;
    stop();
    if (toggle || !active || !rows.length) return;
    if (lastStatus?.automation?.gamePaused) {
      note.textContent=t('游戏运行中，音轨试听已暂停。','Audio preview paused while gaming.');
      return;
    }
    const start=Math.max(0,player.currentTime||0);
    if (start>=active.duration-.01) {
      note.textContent=t('请先将播放位置移到片段内。','Move the playhead inside the clip to listen.');
      return;
    }
    const id=active.id;
    // Request only the chosen stem for a solo. A live mix also needs silent
    // stems so raising a slider never restarts or desynchronizes playback.
    const queue=rows.filter(({index})=>solo===null ? mixing() || levels()[index]>0 : index===solo);
    if (!queue.length) return;
    player.pause();
    const s={solo,abort:new AbortController(),stems:[]};
    try {
      s.context=new AudioContext();
      session=s;
      draw();
      note.textContent=t('正在本机准备试听…','Preparing local preview…');
      await s.context.resume();
      if (s!==session) return;
      const bus=s.context.createDynamicsCompressor();
      bus.threshold.value=-.3;
      bus.ratio.value=20;
      bus.knee.value=0;
      bus.attack.value=.001;
      bus.release.value=.05;
      bus.connect(s.context.destination);
      async function prepare() {
        while (s===session && queue.length) {
          const {index}=queue.shift();
          const response=await fetch('/api/audition',{
            method:'POST',signal:s.abort.signal,cache:'no-store',headers:{'Content-Type':'application/json'},
            body:JSON.stringify({id,track:index,start,seconds:8,denoise:noise.value===String(index)})
          });
          if (!response.ok) throw Error('Unavailable');
          const data=await response.json();
          if (s!==session) return;
          const node=s.context.createBufferSource(), gain=s.context.createGain();
          node.buffer=decode(s.context,data,index);
          node.connect(gain).connect(bus);
          s.stems.push({index,node,gain});
        }
      }
      await Promise.all([prepare(),prepare()]);
      if (s!==session) return;
      note.textContent='';
      const volume=levels();
      s.at=s.context.currentTime+.05;
      s.stems[0].node.onended=()=>{if(s===session) stop();};
      for (const {index,node,gain} of s.stems) {
        gain.gain.value=solo===null ? volume[index]/100 : 1;
        node.start(s.at);
      }
      tick(s);
    } catch {
      if (session!==s && s.context) return;
      stop();
      note.textContent=t('无法试听，请检查音轨或更换播放位置重试。','Cannot preview. Check the tracks or try another playhead position.');
    }
  }

  function sync(tracks) {
    stop();
    const previous=noise.value;
    panel.hidden=!tracks.length || tracks.length>12;
    list.replaceChildren();
    noise.replaceChildren(new Option(t('关闭','Off'),''));
    note.textContent='';
    warning.hidden=true;
    rows=[];
    if (panel.hidden) {
      panel.open=false;
      return;
    }
    panel.querySelector('summary span').textContent=t('音轨试听与降噪','Listen & denoise');
    $('listenMic').textContent=t('麦克风降噪 · 仅本片','Mic noise reduction · This clip');
    save.title=t('保存音轨与音量，应用于此来源后续的自动剪辑和手动导出。','Save tracks and levels for future automatic and manual exports from this recorder.');
    for (const track of tracks) {
      const {index}=track;
      const label=t(track.label);
      const button=document.createElement('button');
      button.type='button';
      button.innerHTML='<span></span><output></output><i aria-hidden="true"><b></b></i>';
      button.querySelector('span').textContent=label;
      button.title=t(track.reason);
      button.onclick=()=>play(index);
      rows.push({index,label,button,meter:button.querySelector('b'),output:button.querySelector('output')});
      list.append(button);
      noise.add(new Option(label,String(index)));
    }
    noise.value=previous;
    draw();
  }

  save.onclick=async()=>{
    if (saving || !canSave()) return;
    const {source,id}=active;
    const prefs=profile(Number($('audio').value),mixing()?levels():null,lastStatus?.settings?.audioProfiles?.[source]);
    saving=true;
    draw();
    try {
      const info=await api('audio-profiles',{profiles:{[source]:prefs}});
      setStatus(info);
      if (active?.id===id) note.textContent=source+t(' 音轨偏好已保存，将用于后续自动剪辑和手动导出。',' audio saved for future automatic and manual exports.');
    } catch {
      if (active?.id===id) note.textContent=t('保存失败，请重试。','Could not save. Please try again.');
    } finally {
      saving=false;
      if (rows.length) draw();
    }
  };
  listen.onclick=()=>play(null);
  noise.onchange=()=>{stop();draw();window.clipDrafts?.changed();};
  $('stemSliders').addEventListener('input',applyGains);
  panel.addEventListener('toggle',()=>{if(!panel.open) stop();});
  for (const event of ['play','seeking','emptied']) player.addEventListener(event,stop);
  $('editor').addEventListener('close',stop);
  document.addEventListener('visibilitychange',()=>{if(document.hidden) stop();});
  window.addEventListener('pagehide',stop);
  window.addEventListener('archivestatus',e=>{if(e.detail.automation?.gamePaused) stop();});
  window.clipAudition={sync,selection,restore({denoiseTrack}) {
    noise.value=Number.isInteger(denoiseTrack)?String(denoiseTrack):'';
    if (rows.length) draw();
  }};
})();
