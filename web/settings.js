'use strict';

(() => {
  const entry = document.createElement('button');
  entry.className = 'square';
  entry.id = 'openPreferences';
  entry.innerHTML = '<svg class="icon" viewBox="0 0 24 24" aria-hidden="true"><path d="M4 7h5m4 0h7M4 17h9m4 0h3"/><circle cx="11" cy="7" r="2.5"/><circle cx="15" cy="17" r="2.5"/></svg>';
  document.querySelector('header').append(entry);
  const panel = document.createElement('dialog');
  panel.id = 'preferences';
  panel.setAttribute('aria-labelledby', 'prefHeading');
  document.body.append(panel);
  let state, saving=false, checkTimer;
  const phrase = (zh,en) => document.documentElement.lang==='en'?en:zh;
  const switchRow = (key,label,hint) => `
    <label class="pref-row"><span><strong>${label}</strong><small>${hint}</small></span>
      <input type="checkbox" role="switch" id="${key}"></label>`;
  function layout(){
    const p=phrase;
    entry.title=p('设置与更新','Settings & updates');
    entry.setAttribute('aria-label',entry.title);
    panel.innerHTML=`
      <div class="dialog-head"><b id="prefHeading">${entry.title}</b>
        <button class="square" id="prefClose" aria-label="${p('关闭','Close')}">${icon('x')}</button>
      </div>
      <div class="pref-content">
        <div id="prefLive" role="status"><span></span><div><strong id="prefNow"></strong><small id="prefDetail"></small></div></div>
        <button id="prefTheme" aria-haspopup="dialog">
          <span>${p('界面主题','Appearance')}</span><i></i><span id="prefThemeName"></span>${icon('right')}
        </button>
        <h4>${p('新录像','New recordings')}</h4>
        ${switchRow('autoAnalyze',p('自动识别','Analyze automatically'),p('识别新录像的战斗事件并补全标签，保留手动修改。','Detect events and fill missing labels. Manual edits take priority.'))}
        ${switchRow('autoClip',p('自动剪辑','Export automatically'),p('有合适选段时导出评分最高的一段，原画幅，最大 25 MB。仅开启此项时也会按需分析选段。','Save the best detected play at its original aspect ratio, up to 25 MB. This can analyze video on demand.'))}
        <p class="pref-note">${p('仅处理开启后发现的新录像。检测到 Apex 或 R6 时暂停，退出游戏后继续。','Only new recordings are processed. Tasks pause during Apex or R6 and resume when the game closes.')}</p>
        <h4>${p('性能','Performance')}</h4>
        <label class="pref-row"><span><strong>${p('视频编码器','Video encoder')}</strong><small id="prefProbe"></small></span>
          <select id="encoder" aria-label="${p('视频编码器','Video encoder')}"></select></label>
        <h4>${p('更新','Updates')} · Clip Archive v0.7.0</h4>
        ${switchRow('autoUpdate',p('自动检查更新','Check automatically'),p('每天查询一次 GitHub 正式版。仅提示，由你决定是否下载。','Check GitHub once a day for stable releases. Downloads stay manual.'))}
        <div class="pref-row pref-update"><span id="prefVersion" role="status"></span>
          <a href="https://github.com/hym051230/Clip-Archive/releases" target="_blank" rel="noopener noreferrer" id="releaseLink">${p('查看版本 ↗','Releases ↗')}</a>
          <button class="outline" id="checkNow">${p('立即检查','Check now')}</button></div>
        <div class="pref-footer" id="prefFooter"></div>
      </div>`;
    $('prefClose').onclick=()=>panel.close();
    $('prefTheme').onclick=()=>window.openThemeStudio();
    $('prefThemeName').textContent=window.themeCaption();
    $('checkNow').onclick=()=>save('updates',{});
    for (const key of ['autoAnalyze','autoClip','autoUpdate','encoder']){
      const input=$(key);
      input.onchange=()=>save('settings',{[key]:key==='encoder'? input.value:input.checked});
    }
    if(state) display(state);
  }
  function display(info){
    if (!info?.settings || !info.automation) return;
    state=info;
    const p=phrase, s=info.settings, job=info.automation;
    const label=p('设置与更新','Settings & updates');
    entry.classList.toggle('hasUpdate',s.newer);
    entry.classList.toggle('onHold',job.gamePaused);
    const waiting=p('游戏运行中，后台任务已暂停','Game running. Background tasks paused');
    const newer=p('发现新版本','Update available')+' v'+s.latest;
    entry.title=job.gamePaused?waiting:s.newer?newer:label;
    entry.setAttribute('aria-label',label+(entry.title===label?'':' · '+entry.title));
    if (!panel.open) return;
    const busy=['analyzing','exporting'].includes(job.state), watching=job.autoAnalyze || job.autoClip;
    $('prefLive').classList.toggle('paused',job.gamePaused || ['error','paused'].includes(job.state));
    const game=job.game==='暂时无法读取游戏状态'?p('游戏状态未知','Game status unavailable'):job.game;
    $('prefNow').textContent=job.gamePaused?game+' · '+p('已暂停','Paused'):
      job.state==='paused'?p('已手动暂停','Paused manually'):
      job.state==='error'?p('后台任务未完成','Task failed'):
      busy?(job.state==='analyzing'?p('正在识别','Analyzing'):p('正在剪辑','Exporting'))+' · '+Math.floor(job.progress*100)+'%':
      watching?p('正在留意新录像','Watching for new recordings'):p('自动任务已关闭','Automatic tasks are off');
    $('prefDetail').textContent=job.gamePaused?p('游戏结束后自动恢复。','Tasks resume when the game closes.'):
      job.error?p(job.error,'Check the recording and available disk space.'):
      job.pending?p('队列中有 '+job.pending+' 项',job.pending+' queued'):
      job.last?p('上次导出 · ','Last export · ')+job.last:
      p('后台低优先级运行，每次处理一条。','One recording at a time, at low priority.');
    for(const key of ['autoAnalyze','autoClip','autoUpdate']){
      $(key).checked=key==='autoUpdate'?s.autoUpdate:job[key];
      $(key).disabled=saving;
    }
    const enc=$('encoder'), caps=s.capabilities;
    const names={auto:p('自动','Automatic'),cpu:'CPU · x264',nvenc:'NVIDIA NVENC',qsv:'Intel QSV',amf:'AMD AMF'};
    const options=['auto','nvenc','qsv','amf','cpu'];
    const key=JSON.stringify([caps,document.documentElement.lang]);
    if(enc.dataset.options!==key){
      enc.dataset.options=key;
      enc.replaceChildren(...options.map(code=>{
        const o=new Option(names[code],code);
        o.disabled=!['auto','cpu'].includes(code) && !caps?.available.includes(code);
        return o;
      }));
    }
    enc.value=s.encoder;
    enc.disabled=saving;
    $('prefProbe').textContent=job.gamePaused?p('游戏期间暂缓硬件检测。','Hardware checks wait until the game closes.'):
      s.probing?p('正在试编…','Testing encoders…'):
      caps?(s.encoder==='auto'?p('当前自动选择 ','Automatic selection · ')+names[caps.auto]:
        !caps.available.includes(s.encoder)?p('当前不可用，将使用 CPU。','Unavailable, using CPU.'):
        p('编码失败时自动改用 CPU。','Falls back to CPU on failure.')):
        p('未检测硬件，请重新打开设置。','Reopen settings to test hardware.');
    $('prefVersion').textContent=s.checking?p('检查中…','Checking…'):s.updateError?
      p('暂时无法检查，请稍后重试。','Could not check. Try later.'):s.newer?newer:
      s.latest?p('已是最新版本','Up to date'):p('尚未检查','Not checked');
    $('checkNow').disabled=s.checking || saving;
    $('prefFooter').textContent=info.desktop?
      p('最小化至托盘可继续工作。退出会保存队列，下次启动时恢复。','Minimize to keep working. The queue is saved on exit and restored on startup.'):
      p('浏览器模式 · 关闭自动任务后可让本机服务空闲退出。','Browser mode · Turn off automatic tasks to allow idle shutdown.');
    clearTimeout(checkTimer);
    if(s.probing || s.checking || busy){
      checkTimer=setTimeout(async()=>{
        if(!panel.open || saving)return;
        try{const latest=await api('status'); if(!saving)display(latest);}catch(e){handle(e);}
      },850);
    }
  }
  async function save(route,body){
    if(saving) return;
    saving=true;
    for(const key of ['autoAnalyze','autoClip','autoUpdate','encoder','checkNow']) $(key).disabled=true;
    try{state=await api(route,body);}
    catch(e){toast(phrase(e.message,'Could not save or refresh settings.'));}
    finally{saving=false;display(state);}
  }
  entry.onclick=()=>{
    panel.showModal();
    if(state)display(state);
    save('encoders',{});
  };
  panel.onclose=()=>clearTimeout(checkTimer);
  window.addEventListener('themechange',()=>{$('prefThemeName').textContent=window.themeCaption();});
  window.addEventListener('languagechange',layout);
  window.addEventListener('archivestatus',e=>{if(!saving) display(e.detail);});
  layout();
})();
