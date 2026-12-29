'use strict';

(() => {
  const entry = document.createElement('button');
  entry.className = 'square';
  entry.id = 'openPreferences';
  entry.innerHTML = '<svg class="icon" viewBox="0 0 24 24" aria-hidden="true"><path d="M4 7h5m4 0h7M4 17h9m4 0h3"/><circle cx="11" cy="7" r="2.5"/><circle cx="15" cy="17" r="2.5"/></svg>';
  document.querySelector('header').append(entry);
  const notice=document.createElement('div');
  notice.id='updateNotice';
  notice.hidden=true;
  document.querySelector('header').after(notice);
  const panel = document.createElement('dialog');
  panel.id = 'preferences';
  panel.setAttribute('aria-labelledby', 'prefHeading');
  document.body.append(panel);
  let state, saving=false, checkTimer, dismissedVersion='';
  const phrase = (zh,en) => document.documentElement.lang==='en'?en:zh;
  // A browser tab can share the desktop backend. Only the native window
  // receives the desktop capability flag, independent of update preferences.
  const isNative = info => info.desktop===true && info.upgradeReady===true;
  const controls = ['autoAnalyze','autoClip','autoUpdate','closeToTray','encoder','gpuAnalysis'];
  const switchRow = (key,label,hint) => `
    <label class="pref-row"><span><strong>${label}</strong><small>${hint}</small></span>
      <input type="checkbox" role="switch" id="${key}"></label>`;
  function layout(){
    const p=phrase;
    entry.title=p('设置与更新','Settings & updates');
    entry.setAttribute('aria-label',entry.title);
    const projectLink=(path,label)=>`<a href="https://github.com/hym051230/Clip-Archive${path}" target="_blank" rel="noopener noreferrer">${label} ↗</a>`;
    const releases=projectLink('/releases',p('查看版本','Releases'));
    const upgradeLink=(id,hint)=>`<a class="solid upgrade-link" id="${id}" aria-describedby="${hint}" hidden>${p('立即升级','Upgrade now')}</a>`;
    notice.innerHTML=`
      <div><strong role="status" id="updateTitle"></strong><small id="updateHint"></small></div>
      <button id="whatChanged" class="subtle">${p('更新内容','What’s new')}</button>
      ${releases}
      <button class="solid" id="downloadNow"></button>
      ${upgradeLink('upgradeNow','updateHint')}
      <button class="square" id="dismissUpdate" aria-label="${p('稍后提醒','Dismiss')}">${icon('x')}</button>`;
    $('dismissUpdate').onclick=()=>{dismissedVersion=state.settings.latest;notice.hidden=true;};
    $('downloadNow').onclick=installerAction;
    $('whatChanged').onclick=()=>{
      entry.onclick();
      $('releaseLog').open=true;
      $('releaseLog').scrollIntoView({block:'center'});
    };
    panel.innerHTML=`
      <div class="dialog-head"><b id="prefHeading">${entry.title}</b>
        <button class="square" id="prefClose" aria-label="${p('关闭','Close')}">${icon('x')}</button>
      </div>
      <div class="pref-content">
        <div id="prefLive" role="status"><span></span><div><strong id="prefNow"></strong><small id="prefDetail"></small></div></div>
        <button id="prefTheme" aria-haspopup="dialog">
          <span>${p('界面主题','Appearance')}</span><i></i><span id="prefThemeName"></span>${icon('right')}
        </button>
        <div id="prefWindow" hidden>
          ${switchRow('closeToTray',p('关闭窗口时最小化到托盘','Minimize to tray on close'),
            p('点击 × 后继续在后台运行。双击托盘图标可恢复窗口，右键选择「退出」可关闭程序。','Keep running in the background when you click ×. Double-click the tray icon to restore the window or right-click it and choose Quit to exit.'))}
        </div>
        <button id="prefCut" aria-haspopup="dialog">
          <span>${p('剪辑偏好','Cut preferences')}</span><span>Apex Legends · R6 Siege</span>${icon('right')}
        </button>
        <button id="prefAudio" aria-haspopup="dialog">
          <span>${p('音轨偏好','Audio preferences')}</span><span>Medal · Outplayed · NVIDIA</span>${icon('right')}
        </button>
        <h4>${p('新录像','New recordings')}</h4>
        ${switchRow('autoAnalyze',p('自动识别','Analyze automatically'),p('识别新录像的战斗事件并补全标签，保留手动修改。','Detect events and fill missing labels. Manual edits take priority.'))}
        ${switchRow('autoClip',p('自动剪辑','Export automatically'),p('只导出有可靠击杀的选段，优先多杀。默认上限 25 MB，可在录像目录中按来源调整。','Only export confirmed kills. Multi-kills come first. The default 25 MB limit can be changed for each recorder in Folders.'))}
        <p class="pref-note">${p('仅处理开启后发现的新录像。检测到 Apex 或 R6 时暂停，退出游戏后继续。','Only new recordings are processed. Tasks pause during Apex or R6 and resume when the game closes.')}</p>
        <h4>${p('性能','Performance')}</h4>
        ${switchRow('gpuAnalysis',p('GPU 加速分析','GPU acceleration for analysis'),p('自动剪辑和新录像分析优先使用显卡解码，不支持时改用 CPU。导出由下方编码器控制。','Try hardware decoding for Auto Edit and new recordings. Falls back to CPU. Exports use the encoder below.'))}
        <label class="pref-row"><span><strong>${p('视频编码器','Video encoder')}</strong><small id="prefProbe"></small></span>
          <select id="encoder" aria-label="${p('视频编码器','Video encoder')}"></select></label>
        <h4>${p('更新','Updates')} · Clip Archive v2.2.4</h4>
        ${switchRow('autoUpdate',p('自动检查更新','Check automatically'),p('启动时及运行期间每天检查 GitHub 正式版。由你决定是否下载和安装。','Check GitHub for stable releases at startup and daily while running. You choose when to download and install.'))}
        <div class="pref-row pref-update"><span id="prefVersion" role="status"></span>
          ${releases}
          <button class="outline" id="checkNow">${p('立即检查','Check now')}</button></div>
        <details id="releaseLog"><summary id="releaseLabel"></summary><div id="releaseText"></div></details>
        <div class="pref-row pref-update" id="prefDownload" hidden>
          <span id="prefDownloadHint"></span><button class="solid" id="prefDownloadNow"></button>
          ${upgradeLink('prefUpgradeNow','prefDownloadHint')}
        </div>
        <section class="pref-community" aria-labelledby="prefGithub">
          <h4 id="prefGithub">${p('反馈与贡献','Feedback & contributions')}</h4>
          <div class="pref-actions">
            ${projectLink('',p('GitHub 项目','GitHub project'))}
            ${projectLink('/issues/new?template=bug.yml',p('报告问题','Report a bug'))}
            ${projectLink('/issues/new?template=feature.yml',p('建议功能','Request a feature'))}
          </div>
          <small>${projectLink('/issues',p('查看已有反馈 · Issues','Browse issues'))}　${projectLink('/pulls',p('参与开发 · Pull requests','Pull requests'))}</small>
          <small>${p('反馈会公开显示。请隐去个人路径、账号信息和私人录像。','Feedback is public. Leave out personal file paths, account details and private videos.')}</small>
          <button class="outline" id="saveDiagnostics">${p('导出匿名诊断报告','Export anonymous diagnostics')}</button>
          <small>${p('仅写入本地导出文件夹。包含版本、编码器、任务状态与错误计数，不含录像、路径或原始日志。','Saved to Exports only. Includes versions, encoders, task states and error counts. Omits recordings, paths and raw logs.')}</small>
          <div id="diagnosticResult" hidden><small role="status">${p('报告已保存。分享前请检查内容。','Saved. Review before sharing.')}</small><pre id="diagnosticText"></pre>
            <button class="subtle" id="diagnosticFolder">${p('打开导出文件夹','Open Exports')}</button></div>
        </section>
        <div class="pref-footer" id="prefFooter"></div>
      </div>`;
    $('prefClose').onclick=()=>panel.close();
    $('prefTheme').onclick=()=>window.openThemeStudio();
    $('prefCut').onclick=()=>window.clipStyle.open();
    $('prefAudio').onclick=()=>window.audioProfiles.open();
    $('diagnosticFolder').onclick=()=>api('exports',{}).catch(handle);
    $('saveDiagnostics').onclick=async()=>{
      const button=$('saveDiagnostics');
      button.disabled=true;
      try{
        const {report}=await api('diagnostics',{});
        $('diagnosticText').textContent=JSON.stringify(report,null,2);
        $('diagnosticResult').hidden=false;
      }catch(e){handle(e);}
      finally{button.disabled=false;}
    };
    $('prefThemeName').textContent=window.themeCaption();
    $('checkNow').onclick=()=>save('updates',{});
    $('prefDownloadNow').onclick=installerAction;
    for (const key of controls){
      const input=$(key);
      input.onchange=()=>save('settings',{[key]:key==='encoder'? input.value:input.checked});
    }
    if(state) display(state);
  }
  function updateControls(info,newer){
    const p=phrase, s=info.settings, d=s.download || {}, paused=info.automation.gamePaused;
    const running=d.state==='running', done=d.state==='done', failed=d.state==='error';
    const desktop=isNative(info);
    const ready=desktop && done && s.newer===true && !s.checking &&
      typeof d.version==='string' && d.version===s.latest && /^\d{1,5}\.\d{1,5}\.\d{1,5}$/.test(d.version);
    const blocked=!!(paused || info.upgradeBusy || saving);
    // Only a user-initiated WebView2 navigation can request an upgrade. Never
    // expose a package path, execute it over HTTP or navigate automatically.
    for(const id of ['upgradeNow','prefUpgradeNow']){
      const link=$(id);
      link.hidden=!ready;
      link.setAttribute('aria-disabled',String(blocked || !ready));
      if(ready && !blocked) link.setAttribute('href','/upgrade/'+d.version);
      else link.removeAttribute('href');
    }
    const percent=d.total?Math.floor(d.bytes/d.total*100)+'%':'…';
    const action=done?p('打开文件位置','Show in folder'):
      running?p('下载中 ','Downloading ')+percent:
      failed?p('重新下载','Retry download'):p('下载安装包','Download installer');
    const hint=ready && paused?p('校验通过。请在退出游戏后升级。','Verified. Close the game before upgrading.'):
      ready && info.upgradeBusy?p('校验通过。请等当前任务结束后升级。','Verified. Wait for the current task to finish before upgrading.'):
      ready?p('SHA-256 校验通过。请先保存编辑。升级会自动退出、覆盖安装并重启，无需卸载。','SHA-256 verified. Save your edits first. Clip Archive will close, upgrade in place and restart. No uninstall needed.'):
      done?p('SHA-256 校验通过。退出 Clip Archive 后运行安装包，选择「升级」，无需卸载旧版。','SHA-256 verified. Quit Clip Archive, run the installer and select Upgrade. No uninstall needed.'):
      failed?p('下载或校验失败。请重新检查版本，或前往 GitHub 下载。','Download or verification failed. Check again or download from GitHub.'):
      running?p('下载完成后会自动校验，请保持应用开启。','Keep the app open until the installer has been verified.'):
      desktop?p('Windows x64 · 校验通过后可在这里升级。','Windows x64 · Upgrade here after verification.'):
      p('Windows x64 · 下载后由你手动安装。','Windows x64 · Run the installer when ready.');
    notice.hidden=!s.newer || paused || !s.autoUpdate || dismissedVersion===s.latest;
    const installed=p(
      'Apex 自动剪辑 · 支持中英文游戏界面，无需切换软件语言\n排位核对两名对手的击倒 ID 与失血过多播报、最后一人的直接淘汰、三条个人 RP 和灭队奖励。\n非排位无需 RP。按对手 ID 匹配你的击倒与失血过多或直接淘汰，中央提示辅助核对。明确提示灭队后才标记。队友收尾时保留交火，只计个人击杀。\n勾选「补分析缺失事件」可复查旧录像，近期合集每次最多补查 12 条。证据不足时沿用三级剪辑。测试涵盖中文实录和英文模拟画面，识别效果因布局和遮挡而异。',
      'Apex Auto Edit · Chinese and English HUDs work in either app language\nRanked checks two knockdown IDs against bleed-outs, the final direct elimination, three personal RP awards and the squad wipe bonus.\nUnranked needs no RP. Opponent IDs link your knockdowns to bleed-outs or direct eliminations. Center-screen messages help verify them. A wipe needs an explicit notification. Teammate finishes stay in the cut. Only your kills count.\nEnable Analyze missing events to recheck older clips, up to 12 per recent reel. Inconclusive footage uses the three-tier rules. Tests cover real Chinese HUD footage and simulated English HUDs. Layout and obstructions can affect results.');
    const notes=s.newer?s.releaseNotes||p('暂无说明，请查看 GitHub 正式版。','No notes available. See GitHub Releases.'):installed;
    $('releaseLabel').textContent=p('更新日志','Release notes')+' · v'+(s.newer?s.latest:'2.2.4');
    if($('releaseText').textContent!==notes) $('releaseText').textContent=notes;
    $('prefDownload').hidden=!s.newer;
    if (!s.newer) return;
    if ($('updateTitle').textContent!==newer) $('updateTitle').textContent=newer;
    $('updateHint').textContent=$('prefDownloadHint').textContent=hint;
    for(const id of ['prefDownloadNow','downloadNow']){
      $(id).className=ready?'outline':'solid';
      $(id).textContent=action;
      $(id).disabled=running || s.checking || saving;
    }
  }
  async function installerAction(){
    if(saving) return;
    const reveal=state.settings.download?.state==='done';
    saving=true;
    display(state);
    try{
      if(reveal) await api('reveal-update',{});
      else state={...state,settings:await api('download-update',{})};
    }catch(e){
      toast(phrase(e.message,'Could not access the installer. Check again or visit Releases.'));
    }finally{
      saving=false;
      display(state);
      schedule(150);
    }
  }
  function display(info){
    if (!info?.settings || !info.automation) return;
    state=info;
    const p=phrase, s=info.settings, job=info.automation;
    const label=p('设置与更新','Settings & updates');
    entry.classList.toggle('hasUpdate',s.newer && s.autoUpdate);
    entry.classList.toggle('onHold',job.gamePaused);
    const waiting=p('游戏运行中，后台任务已暂停','Game running. Background tasks paused');
    const newer=p('发现新版本','Update available')+' v'+s.latest;
    entry.title=job.gamePaused?waiting:s.newer && s.autoUpdate?newer:label;
    entry.setAttribute('aria-label',label+(entry.title===label?'':' · '+entry.title));
    updateControls(info,newer);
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
    $('prefWindow').hidden=!isNative(info);
    for(const key of controls){
      if(key==='encoder') continue;
      const group=key==='autoAnalyze' || key==='autoClip'?job:s;
      $(key).checked=group[key]===true;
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
    $('checkNow').disabled=s.checking || s.download?.state==='running' || saving;
    $('prefFooter').textContent=isNative(info)?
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
    if(state && route!=='settings') display(state);
    for(const key of [...controls,'checkNow']) $(key).disabled=true;
    try{
      state=await api(route,body);
      if('gpuAnalysis' in body)window.dispatchEvent(new CustomEvent('archivestatus',{detail:state}));
    }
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
