'use strict';

// The command is ephemeral. Only the reviewed source ranges, speeds, mix
// levels and actual soundtrack offset are stored in a project or draft.
(() => {
  const get=id=>document.getElementById(id);
  const p=(zh,en)=>document.documentElement.lang==='en'?en:zh;
  const presets={
    competitive:['竞技','Competitive','直接切换 · 突出游戏原声','Cuts · Game sound first'],
    montage:['踩点','Montage','直接切换 · 突出鼓点','Cuts · Emphasize beats'],
    cinematic:['电影感','Cinematic','交叉溶解 · 突出配乐','Dissolves · Music first'],
    funny:['娱乐','Funny','淡入淡出 · 保留原声响度','Fades · Full original volume'],
    minimal:['极简','Minimal','直接切换 · 轻配乐','Cuts · Light backing']
  };
  const timestamp=t=>Math.floor(t/60)+':'+String(Math.floor(t)%60).padStart(2,'0');
  let plan, host, track=null, style='montage', locked=true;
  function layout(){
    if(!host)return;
    host.innerHTML=`<div class="rh-head"><strong>${p('智能踩点 2.0','Smart beat sync 2.0')}</strong>
      <span id="rhStats"></span></div>
      <canvas id="rhStrip" width="640" height="58" aria-hidden="true" hidden></canvas>
      <small id="rhTrack"></small>
      <label>${p('成片风格','Editing style')}<select id="rhStyle">
        ${Object.entries(presets).map(([id,[zh,en]])=>`<option value="${id}">${p(zh,en)}</option>`).join('')}
      </select></label>
      <small id="rhDescription"></small>
      <label class="mix-check" id="rhAutoLabel"><input type="checkbox" id="rhPeak" checked>
        ${p('自动选取乐段，优先对齐高潮','Choose music offset for the highlight')}</label>
      <label class="mix-check" id="rhSlowLabel"><input type="checkbox" id="rhSlow">
        <span id="rhSpeed"></span></label>
      <button type="button" class="solid" id="rhApply"></button>
      <div id="rhReport" role="status" hidden></div>
      <small>${p('应用到当前选段，可撤销。配乐循环播放，原片和已静音的轨道保持不变。',
        'Applies to current cuts. Undo is available. Music loops. Original files and muted tracks are preserved.')}</small>`;
    get('rhStyle').value=style;
    get('rhStyle').onchange=e=>{
      style=e.target.value;
      get('rhReport').hidden=true;
      update();
    };
    get('rhApply').onclick=()=>{
      if(locked)return;
      plan({style,peak:get('rhPeak').checked,slow:get('rhSlow').checked});
    };
    showTrack();
  }
  function showTrack(){
    if(!host)return;
    get('rhReport').hidden=true;
    const strip=get('rhStrip'), stats=get('rhStats');
    const accents=track?.accents||[], climax=track?.climax;
    stats.textContent=track?.beats?.length?accents.length+p(' 个重拍',' accents'):'';
    strip.hidden=!track?.peaks?.length;
    if(!strip.hidden){
      const g=strip.getContext('2d'),w=strip.width,h=strip.height;
      const end=track.analyzed||track.peakDuration||track.duration;
      const peaks=track.overview||track.peaks;
      g.clearRect(0,0,w,h);
      g.fillStyle='#8aa5b4';
      for(let x=0;x<w;x+=4){
        const begin=Math.floor(x*peaks.length/w);
        const right=Math.ceil((x+4)*peaks.length/w);
        const size=Math.max(2,h*Math.max(...peaks.slice(begin,right))*.76);
        g.fillRect(x,(h-size)/2,2,size);
      }
      if(climax){
        g.fillStyle='#ffc86d66';g.fillRect(climax.start/end*w,0,Math.max(4,(climax.end-climax.start)/end*w),h);
      }
      g.fillStyle=getComputedStyle(host).getPropertyValue('--accent');
      for(const t of accents)g.fillRect(t/end*w,0,2,9);
    }
    get('rhTrack').textContent=!track?p('导入配乐后可将击杀对齐重拍。','Import music to align kills to accents.'):
      !track.beats?.length?p('未找到稳定节奏，保留原时间。','No stable pulse. Original timing kept.'):
      (climax?p('高能乐段 ','Energy peak ')+timestamp(climax.start)+' – '+timestamp(climax.end):
        p('未发现明显高潮，使用邻近重拍。','No distinct peak. Using nearby accents.'))+
      (track.duration>900?p(' 仅分析前 15 分钟。',' First 15 minutes analyzed.'):'');
    update();
  }
  function update(){
    if(!host)return;
    const enabled=!!track?.beats?.length && get('mixSync').checked;
    get('rhAutoLabel').hidden=!enabled;
    get('rhSlowLabel').hidden=!enabled||!['montage','cinematic'].includes(style);
    get('rhSpeed').textContent=(style==='cinematic'?'0.5×':'0.75×')+
      p(' 慢放高光短片段（时长允许时）',' slow motion for a short highlight if it fits');
    get('rhDescription').textContent=p(...presets[style].slice(2));
    get('rhApply').disabled=locked;
    get('rhApply').textContent=enabled?p('应用风格并踩点','Apply style and sync'):p('应用风格','Apply style');
  }
  function applied(report){
    if(!host)return;
    const status=get('rhReport');
    status.hidden=!report;
    if(!report)return;
    get('mixMusicStart').value=report.musicStart;
    for(const key of ['Game','Music']){
      const level=report[key.toLowerCase()+'Volume'];
      get('mix'+key+'Volume').value=level;
      get('mix'+key+'Value').textContent=level+'%';
    }
    get('mixTransition').value=report.transition;
    for(const button of get('mixTemplates').querySelectorAll('[data-effect]')){
      button.setAttribute('aria-pressed',String(button.dataset.effect===report.transition));
    }
    const messages=[];
    if(track?.beats?.length && get('mixSync').checked){
      messages.push(p('击杀踩点 ','Kills on beat ')+report.aligned+' / '+report.hits,
          report.accents+p(' 次重拍',' on accents'));
      if(report.peak)messages.push(p('高潮已对齐 ','Peak synced at ')+timestamp(report.anchor));
      if(report.slowed)messages.push(p('慢放第 '+report.slowed+' 段','Slow motion on cut '+report.slowed));
    }else messages.push(p('风格已应用','Style applied'));
    if(report.fixed)messages.push(p('已有图层，保留原剪辑时序','Layer timing preserved'));
    status.textContent=messages.join(' · ');
  }
  window.clipRhythm={
    mount(run){
      plan=run;host=get('mixRhythm');
      if(!host)return;
      layout();
      get('mixSync').addEventListener('change',()=>{get('rhReport').hidden=true;update();});
      window.addEventListener('languagechange',layout);
    },
    lock(value){locked=value;if(host)get('rhApply').disabled=value;},
    music(file){track=file;showTrack();},
    applied
  };
})();
