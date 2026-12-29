'use strict';

// Project mixes are keyed by recording, so repeated cuts stay consistent.
// Presets are opt-in, local to this studio and never change recorder defaults.
(() => {
  const empty=()=>({duck:false,level:false,limit:false,clips:{}});
  const sources=['Medal','Outplayed','NVIDIA'];
  const clone=row=>({levels:row.levels.slice(),mic:row.mic,denoise:row.denoise});
  function preset(row,count){
    const {levels,mic,denoise}=row||{};
    return Array.isArray(levels)&&levels.length===count&&count>=1&&count<=12&&
      levels.every(n=>Number.isInteger(n)&&n>=0&&n<=150)&&Number.isInteger(mic)&&mic>=-1&&mic<count&&
      typeof denoise==='boolean'&&(!denoise||mic>=0)?clone(row):null;
  }
  function seed(tracks,choice){
    const mic=tracks.findIndex(t=>t.role==='麦克风 / 语音');
    const levels=tracks.map((item,index)=>choice.mix?.[index]??(index===choice.audio?100:0));
    return {levels,mic,denoise:false};
  }
  function peakBins(buffer,count=110){
    const output=new Float32Array(count);
    for(let channel=0;channel<buffer.numberOfChannels;channel++){
      const data=buffer.getChannelData(channel);
      for(let i=0;i<data.length;i++){
        const bin=Math.floor(i*count/data.length);
        output[bin]=Math.max(output[bin],Math.abs(data[i]));
      }
    }
    return output;
  }
  if(typeof module!=='undefined'&&module.exports){
    module.exports={seed,preset,peakBins};return;
  }
  const role=value=>({
    '麦克风 / 语音':t('麦克风 / 语音','Mic / chat'),'游戏':t('游戏','Game'),
    '系统声音':t('系统声音','System'),'疑似游戏':t('疑似游戏','Likely game'),
    '疑似语音':t('疑似语音','Likely voice'),'疑似混音':t('疑似混音','Likely mix'),
    '混音':t('混音','Mixed'),'采样近静音':t('采样近静音','Quiet sample')
  })[value]||t('未识别','Unidentified');
  const stamp=at=>Math.floor(at/60)+':'+String(Math.floor(at%60)).padStart(2,'0')+'.'+Math.floor(at*10)%10;
  const label=(node,text)=>{node.textContent=text;node.setAttribute('aria-label',text);};
  const el=(tag,cls,text)=>{
    const node=document.createElement(tag);
    if(cls)node.className=cls;
    if(text!=null)node.textContent=text;
    return node;
  };
  function btn(text,onClick,cls=''){
    const button=el('button',cls,text);button.type='button';button.onclick=onClick;return button;
  }
  function mount({current,lookup,change,pause}){
    const host=el('section','wb'),pane=$('mixSound');
    host.id='audioWorkbench';
    pane.append(host);
    let desk=empty(),active=false,stampKey='',read,model,session;
    const query=sel=>host.querySelector(sel);
    const langs=()=>document.documentElement.lang;
    function value(){
      if(!active)return;
      const out={...desk,clips:{}};
      for(const {id} of current().parts)if(desk.clips[id])out.clips[id]=clone(desk.clips[id]);
      return out;
    }
    function restore(v){
      stop();
      desk=empty();active=!!v;
      if(v){
        for(const key of ['duck','level','limit'])desk[key]=v[key]===true;
        for(const [key,row] of Object.entries(v.clips||{})){
          const saved=preset(row,row?.levels?.length);
          if(saved&&/^[0-9a-f]{24}$/.test(key))desk.clips[key]=saved;
        }
      }
      if(!pane.hidden&&pane.closest('dialog')?.open)refresh();
    }
    function stopAudio(){
      if(session){
        cancelAnimationFrame(session.tick);
        session.context.close().catch(()=>{});
        session=null;
      }
      host.style.setProperty('--wb-now','0%');
      controls();
    }
    function cancelWave(){
      read?.abort();
      read=null;
      stopAudio();
    }
    function stop(){
      cancelWave();
      stampKey='';model=null;host.replaceChildren();
    }
    function commit(row){
      if(row)desk.clips[model.id]=clone(row);
      active=true;
      change?.();
    }
    function currentGain(i){
      const volume=Number($('mixGameVolume').value)*(model.part.volume??100)/10000;
      return model.row.levels[i]*volume/100;
    }
    function controls(){
      if(!model?.channels)return;
      const {row,channels,mix}=model;
      if(!mix)return;
      const audible=row.levels.some(Boolean);
      mix.disabled=!audible||channels.some(c=>row.levels[c.i]&&!c.buffer);
      const playing=session?.solo===-1;
      label(mix,playing?t('停止试听','Stop'):t('试听原声混音','Preview stems'));
      mix.setAttribute('aria-pressed',String(playing));
      if(playing&&mix.disabled){stopAudio();return;}
      for(const {i,solo,mute,range,output,wrap,buffer} of channels){
        const n=row.levels[i];
        range.value=n;output.textContent=n+'%';
        mute.setAttribute('aria-pressed',String(n===0));
        wrap.classList.toggle('wb-off',n===0);
        solo.disabled=!buffer;
        const hearing=session?.solo===i;
        label(solo,hearing?t('停止','Stop'):t('独听','Solo'));
        solo.setAttribute('aria-pressed',String(hearing));
      }
      if(playing){
        const {context,gains}=session;
        for(const [i,g] of gains)g.gain.setTargetAtTime(currentGain(i),context.currentTime,.012);
      }
    }
    function draw(channel,buffer){
      const canvas=channel.canvas,ctx=canvas.getContext('2d'),bins=peakBins(buffer);
      channel.buffer=buffer;
      ctx.clearRect(0,0,canvas.width,canvas.height);
      ctx.fillStyle=getComputedStyle(host).getPropertyValue('--accent').trim()||'#65e9c1';
      bins.forEach((v,i)=>{
        const height=Math.min(60,Math.max(2,Math.round(Math.sqrt(v)*60)));
        ctx.fillRect(4*i,32-height/2,3,height);
      });
      controls();
    }
    async function load(){
      cancelWave();
      const controller=read=new AbortController(),m=model;
      const queue=m.channels.slice(),start=m.start,seconds=Math.min(8,m.part.end-start);
      m.times.textContent=stamp(start)+' – '+stamp(start+seconds);
      m.status.textContent=t('读取选段波形…','Loading waveforms…');
      for(const c of queue){
        c.buffer=null;
        c.canvas.getContext('2d').clearRect(0,0,440,64);
      }
      controls();
      let failed=0;
      async function worker(){
        while(queue.length&&read===controller){
          const channel=queue.shift(),i=channel.i;
          try{
            const response=await fetch('/api/audition',{method:'POST',signal:controller.signal,cache:'no-store',
              headers:{'Content-Type':'application/json'},body:JSON.stringify({
                id:m.id,track:i,start,seconds,denoise:m.row.denoise&&m.row.mic===i
              })});
            if(!response.ok)throw Error();
            const data=await response.json();
            if(read!==controller)return;
            const factory={createBuffer:(numberOfChannels,length,sampleRate)=>new AudioBuffer({numberOfChannels,length,sampleRate})};
            draw(channel,window.decodeClipPCM(factory,data,i));
          }catch{failed++;}
        }
      }
      await Promise.all([worker(),worker()]);
      if(read!==controller)return;
      m.status.textContent=failed?
        t('部分音轨无法读取。游戏运行时会暂停试听。','Some tracks unavailable. Previews pause during gameplay.'):
        t('原速试听，不含配乐。请用合成预览核对完整混音。','Original speed without music. Render a preview to check the full mix.');
    }
    async function play(solo){
      const toggle=session?.solo===solo;
      stopAudio();
      if(toggle||!model?.mix)return;
      const m=model;
      if(typeof lastStatus!=='undefined'&&lastStatus?.automation?.gamePaused){
        m.status.textContent=t('游戏运行中，音轨试听已暂停。','Audio preview paused while gaming.');return;
      }
      if(pause)pause();
      else{
        if($('mixLive')?.getAttribute('aria-pressed')==='true')$('mixLive').click();
        $('mixPreview')?.pause();
      }
      let s;
      try{
        s=session={context:new AudioContext(),gains:new Map(),solo};
        const context=s.context;
        await context.resume();
        if(session!==s)return;
        const bus=context.createDynamicsCompressor();
        bus.threshold.value=-1;bus.ratio.value=20;bus.knee.value=0;
        bus.attack.value=.001;bus.release.value=.06;
        bus.connect(context.destination);
        const begin=context.currentTime+.055;
        let duration=0;
        for(const {i,buffer} of m.channels){
          if(!buffer||(solo!==-1&&solo!==i))continue;
          const node=context.createBufferSource(),gain=context.createGain();
          node.buffer=buffer;duration=buffer.duration;
          gain.gain.value=solo===-1?currentGain(i):1;
          node.connect(gain).connect(bus);node.start(begin);s.gains.set(i,gain);
        }
        const tick=()=>{
          if(s!==session)return;
          const played=Math.max(0,context.currentTime-begin);
          if(played>=duration){stopAudio();return;}
          host.style.setProperty('--wb-now',100*played/duration+'%');
          s.tick=requestAnimationFrame(tick);
        };
        controls();tick();
      }catch{
        if(s&&s!==session)return;
        stopAudio();
        m.status.textContent=t('无法启动试听，请重试。','Could not start preview. Try again.');
      }
    }
    function channel(track,i){
      const m=model,wrap=el('section','wb-channel'),line=el('div','wb-line'),fader=el('div','wb-fader');
      const title=t('音轨 ','Track ')+(i+1)+' · '+role(track.role);
      const name=el('b','',title);
      const solo=btn(t('独听','Solo'),()=>play(i),'wb-solo'),mute=btn(t('静音','Mute'),toggle,'wb-mute');
      let previous=m.row.levels[i]||100;
      function toggle(){
        const level=m.row.levels[i];
        if(level)previous=level;
        m.row.levels[i]=level?0:previous;
        controls();commit(m.row);
      }
      const strip=el('div','wb-strip'),canvas=el('canvas');
      canvas.width=440;canvas.height=64;strip.append(canvas);
      const range=el('input'),output=el('output');
      range.type='range';range.min=0;range.max=150;range.step=1;
      range.setAttribute('aria-label',title);
      range.oninput=()=>{m.row.levels[i]=Number(range.value);controls();};
      range.onchange=()=>commit(m.row);
      line.append(name,solo,mute);fader.append(range,output);wrap.append(line,strip,fader);
      return {wrap,i,solo,mute,range,output,canvas};
    }
    function setting(key,name){
      const row=el('label','mix-check'),box=el('input');
      box.type='checkbox';box.checked=desk[key];
      box.onchange=()=>{desk[key]=box.checked;commit();};
      row.append(box,el('span','',name));return row;
    }
    function processing(){
      const effects=el('div','wb-processing');
      effects.append(setting('duck',t('语音和交火时降低配乐','Duck music under voices and action')),
        setting('level',t('响度均衡','Level audio')),setting('limit',t('峰值保护','Peak limiter')));
      host.append(effects,el('small','wb-note',t('合成预览和导出时生效。自动避让依据原声活动，环境音也可能触发。',
        'Applied in rendered previews and exports. Ducking follows audible source activity, including ambient sounds.')));
    }
    function render(){
      const m=model;
      m.content.replaceChildren();
      const {tracks,row}=m;
      if(!tracks.length||tracks.length>12){
        m.status.textContent=tracks.length?t('超过 12 轨，请使用录制来源偏好。','Over 12 tracks. Use recorder preferences.'):t('原片无音轨。','No audio streams.');
        return;
      }
      const tools=el('div','wb-line'),prev=btn('‹',()=>move(-8)),next=btn('›',()=>move(8));
      m.times=el('small');m.mix=btn('',()=>play(-1),'wb-play');
      prev.setAttribute('aria-label',t('前 8 秒','Previous 8 s'));next.setAttribute('aria-label',t('后 8 秒','Next 8 s'));
      function move(delta){
        m.start=Math.max(m.part.start,Math.min(m.part.end-8,m.start+delta));
        prev.disabled=m.start<=m.part.start;
        next.disabled=m.start+8>=m.part.end;
        load();
      }
      tools.append(m.mix,prev,m.times,next);
      m.content.append(tools);
      if(tracks.length===1||tracks.some(t=>t.role?.includes('混音'))){
        m.content.append(el('small','wb-warning',tracks.length===1?
          t('只有一条音轨，已混在一起的游戏声和语音无法分开。','One track. Voices mixed with game audio cannot be isolated.'):
          t('混音轨可能已含语音。叠加分轨可能造成重音。','A mix may include voice. Adding stems may double the sound.')));
      }
      m.channels=tracks.map(channel);
      m.content.append(...m.channels.map(c=>c.wrap));
      const mic=el('label','wb-mic'),choice=el('select');
      choice.append(new Option(t('关闭','Off'),'-1'));
      tracks.forEach((track,i)=>choice.append(new Option((i+1)+' · '+role(track.role),String(i))));
      choice.value=String(row.denoise?row.mic:-1);
      choice.onchange=()=>{
        row.mic=Number(choice.value);row.denoise=row.mic>=0;
        commit(row);load();
      };
      mic.append(el('span','',t('麦克风降噪','Mic denoise')),choice);
      m.content.append(mic);
      const actions=el('div','wb-line'),reset=btn(t('恢复默认','Use defaults'),()=>{
        delete desk.clips[m.id];m.row=seed(m.tracks,m.choice);
        commit();render();
      });
      if(sources.includes(m.source)){
        const key='cliparchive.studio.audio.1.'+m.source+'.'+tracks.length;
        const save=btn(t('保存预设','Save preset'),()=>{
          try{
            localStorage.setItem(key,JSON.stringify(clone(row)));
            apply.disabled=false;
            m.status.textContent=m.source+t(' 预设已保存。可在同来源、同轨数录像上手动套用。',' preset saved. Apply manually to recordings from this source with the same track count.');
          }catch{m.status.textContent=t('无法保存本机预设。','Local preset storage unavailable.');}
        });
        const readPreset=()=>{try{return preset(JSON.parse(localStorage.getItem(key)),tracks.length);}catch{return null;}};
        const apply=btn(t('套用预设','Apply preset'),()=>{
          const data=readPreset();
          if(!data){apply.disabled=true;return;}
          m.row=data;commit(data);render();
        });
        apply.disabled=!readPreset();
        actions.append(save,apply);
      }
      actions.append(reset);m.content.append(actions);
      move(0);
    }
    async function open(part,index,parts){
      cancelWave();
      const m=model={id:part.id,source:lookup(part.id)?.source,part,start:part.start,
        status:el('small','wb-note'),content:el('div','wb-stems')};
      const title=el('div','wb-line'),selector=el('select');
      title.append(el('b','',t('音频工作台','Audio workbench')),el('small','',m.source));
      selector.setAttribute('aria-label',t('选择试听片段','Select source excerpt'));
      parts.forEach((p,i)=>selector.append(new Option((i+1)+' · '+(p.title||lookup(p.id)?.title||'')+' / '+stamp(p.start),String(i))));
      selector.value=String(index);
      selector.onchange=()=>{
        const n=Number(selector.value);
        open(parts[n],n,parts);
      };
      m.status.setAttribute('role','status');
      m.status.textContent=t('正在读取音轨…','Loading source tracks…');
      host.replaceChildren(title,selector,m.status,m.content);
      processing();
      const controller=read=new AbortController();
      try{
        const response=await fetch('/audio-options/'+m.id+'?selection=1',{signal:controller.signal,cache:'no-store'});
        if(!response.ok)throw Error();
        const {tracks,selection}=await response.json();
        if(controller!==read)return;
        m.tracks=tracks;m.choice=selection;m.row=preset(desk.clips[m.id],tracks.length)||seed(tracks,selection);
        if(desk.clips[m.id]&&desk.clips[m.id].levels.length!==tracks.length){
          m.status.textContent=t('音轨数已改变。请重新设置并试听。','Track count has changed. Review and reset the mix.');
          m.content.append(btn(t('恢复默认','Reset'),()=>{delete desk.clips[m.id];commit();render();}));return;
        }
        render();
      }catch{
        if(controller===read)m.status.textContent=t('音轨不可用，请检查原片。','Tracks unavailable. Check the source.');
      }
    }
    function refresh(){
      if(pane.hidden){stop();return;}
      const {parts,current:index}=current();
      if(!parts?.length){stop();host.textContent=t('有选段后可单独混音。','Add footage to mix audio tracks.');return;}
      const i=index>=0&&index<parts.length?index:0;
      const key=langs()+'|'+i+'|'+parts.map(p=>[p.id,p.start,p.end,p.volume].join(':')).join('|');
      if(stampKey===key)return;
      stampKey=key;
      open(parts[i],i,parts);
    }
    $('mixGameVolume').addEventListener('input',controls);
    $('mixPreview').addEventListener('play',stopAudio);
    for(const id of ['mixLive','mixPlay','mixRender','mixExport'])$(id).addEventListener('click',stopAudio);
    return {refresh,restore,stop,value};
  }
  window.StudioWorkbench={mount};
})();
