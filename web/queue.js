'use strict';

// Static markup only. Recording names and errors always use textContent.
(() => {
  const dlg = document.createElement('dialog');
  dlg.id = 'taskManager';
  dlg.setAttribute('aria-labelledby', 'queueTitle');
  document.body.append(dlg);
  let snapshot, lane='batch', page=0, timer, request=0, saving=false;
  const perPage = 7;
  const entries=[];
  const caption = () => t('任务管理','Task manager');
  function addEntry(dialog, initial) {
    const close = document.querySelector('#'+dialog+' .dialog-head .square');
    if (!close) return;
    const entry = document.createElement('button');
    entry.className='subtle queueEntry';
    entry.textContent=caption();
    entry.onclick=()=>{
      lane=initial; page=0;
      dlg.showModal();
      refresh();
    };
    close.before(entry);
    entries.push(entry);
  }
  function layout() {
    entries.length=0;
    document.querySelectorAll('.queueEntry').forEach(el=>el.remove());
    addEntry('analysisDialog','batch');
    addEntry('preferences','automatic');
    dlg.innerHTML=`
      <div class="dialog-head"><b id="queueTitle">${caption()}</b>
        <button class="square" id="queueClose" aria-label="${t('关闭','Close')}">${icon('x')}</button>
      </div>
      <section class="qBody">
        <div class="qBar">
          <div class="qSwitch" role="group" aria-label="${t('队列','Queue')}">
            <button id="qBatch">${t('批量分析','Batch analysis')}</button>
            <button id="qAuto">${t('自动任务','Automatic')}</button>
          </div>
          <label class="qMode">${t('负载','Load')} <select id="qMode">
            <option value="low">${t('低占用','Low')}</option>
            <option value="balanced">${t('均衡','Balanced')}</option>
            <option value="performance">${t('性能优先','Performance')}</option>
          </select></label>
        </div>
        <div id="qGame" hidden></div>
        <div class="qBar qSummary">
          <div><strong id="qTitle"></strong><div id="qDetail"></div></div>
          <button class="outline" id="qPause" hidden></button>
        </div>
        <progress id="qProgress" max="1" value="0"></progress>
        <div id="qRows"></div>
        <div id="qPager" class="qBar" hidden>
          <button class="outline" id="qPrev">${t('上一页','Previous')}</button>
          <span id="qPage"></span><button class="outline" id="qNext">${t('下一页','Next')}</button>
        </div>
        <div id="qError" role="alert"></div>
        <div class="qNote">${t('队列保存在本机。重启会从未完成的任务继续，手动暂停的队列需手动恢复。取消任务不会删除原片。','Queues are saved on this PC. Unfinished tasks restart after launch unless you paused them. Cancelling keeps your recordings.')}</div>
      </section>`;
    $('queueClose').onclick=()=>dlg.close();
    $('qMode').onchange=()=>refresh({action:'mode',mode:$('qMode').value});
    $('qBatch').onclick=()=>{lane='batch'; page=0; render();};
    $('qAuto').onclick=()=>{lane='automatic'; page=0; render();};
    $('qPrev').onclick=()=>{page--;render();};
    $('qNext').onclick=()=>{page++;render();};
    $('qPause').onclick=()=>refresh({lane,action:snapshot[lane].paused?'resume':'pause'});
    if(dlg.open)render();
  }

  function eta(seconds) {
    if(!seconds) return t('正在估算时间','Estimating time');
    const minutes=Math.ceil(seconds/60);
    return seconds < 60 ? t('预计剩余不到 1 分钟','Under 1 min left') :
      t(`预计剩余 ${minutes} 分钟`,`About ${minutes} min left`);
  }
  function rowFor(item, progress) {
    const task=document.createElement('div');
    task.className='qTask';
    const label=document.createElement('div'), title=document.createElement('strong');
    title.textContent=title.title=item.title;
    const detail=document.createElement('small');
    const kind={
      quick:t('关键帧匹配','HUD match'),full:t('战斗分析','Combat analysis'),damage:t('补算片段伤害','Clip damage'),
      analyze:t('自动识别','Analyze'),export:t('自动剪辑','Export'),
      both:t('识别并剪辑','Analyze and export')
    }[item.kind];
    const issue={
      source:t('失败，请检查原片','Failed. Check the recording'),
      version:t('文件已改变或缺失，请重新扫描','File changed or missing. Rescan the folder'),
      space:t('磁盘空间不足','Low disk space')
    }[item.error];
    const state=issue || (item.current ? Math.floor(100*progress)+'%' :
      item.waiting?t('等待文件和录制标记稳定','Waiting for file and event data'):t('等待中','Queued'));
    detail.textContent=kind+' · '+state;
    detail.className=issue?'qBad':item.current?'qLive':'';
    label.append(title,detail);
    task.append(label);
    function action(name,text) {
      const button=document.createElement('button');
      button.className=name==='retry'?'subtle':'outline';
      button.textContent=text;
      button.setAttribute('aria-label',text+' · '+item.title);
      button.onclick=()=>refresh({lane,action:name,ticket:item.ticket});
      button.dataset.queueKey=item.ticket+'-'+name;
      task.append(button);
    }
    if(item.error)action('retry', t('重试','Retry'));
    action('cancel', item.error?t('移除','Dismiss'):t('取消','Cancel'));
    return task;
  }

  function render() {
    if(!snapshot) return;
    const q=snapshot[lane], batch=lane==='batch', paused=q.paused || !!snapshot.game;
    $('qBatch').setAttribute('aria-pressed',batch);
    $('qAuto').setAttribute('aria-pressed',!batch);
    $('qMode').value=snapshot.mode;
    $('qGame').hidden=!snapshot.game;
    const game=snapshot.game==='暂时无法读取游戏状态'?t('无法检测游戏状态','Game status unavailable'):snapshot.game;
    $('qGame').textContent=game+' · '+t('游戏优先，任务暂缓','Game priority. Tasks on hold');
    $('qTitle').textContent=q.lowSpace?t('磁盘空间不足','Low disk space'):
      q.paused?t('已手动暂停','Paused manually'):
      snapshot.game?t('已暂停','Paused'):q.pending?t('处理中','Processing'):
      q.failed?t('有任务需要处理','Tasks need attention'):
      q.active?(batch?t('准备分析','Preparing analysis'):t('等待新录像','Watching for new recordings')):t('暂无任务','No tasks');
    const details=[t(`待处理 ${q.pending}`,`${q.pending} pending`),t(`失败 ${q.failed}`,`${q.failed} failed`)];
    if(q.done)details.unshift(t(`已处理 ${q.done}`,`${q.done} processed`));
    if(!paused && q.pending)details.push(eta(q.eta));
    $('qDetail').textContent=details.join(' · ');
    $('qPause').hidden=!q.active && !q.paused;
    $('qPause').textContent=q.paused?t('继续','Resume'):t('暂停','Pause');
    $('qProgress').value=batch && q.total ? (q.done+q.progress)/q.total : q.progress;
    $('qProgress').hidden=!q.pending;
    const pages=Math.max(1,Math.ceil(q.rows.length/perPage));
    page=Math.min(Math.max(page,0),pages-1);
    const focus=document.activeElement?.dataset.queueKey;
    const rows=q.rows.slice(page*perPage,(page+1)*perPage);
    $('qRows').replaceChildren(...rows.map(item=>rowFor(item,q.progress)));
    if(focus) Array.from($('qRows').querySelectorAll('button')).find(b=>b.dataset.queueKey===focus)?.focus({preventScroll:true});
    $('qPager').hidden=pages===1;
    $('qPage').textContent=(page+1)+' / '+pages;
    $('qPrev').disabled=page===0;
    $('qNext').disabled=page+1===pages;
  }
  async function refresh(body) {
    if(!dlg.open || saving)return;
    clearTimeout(timer);
    const seq=++request;
    saving=!!body;
    try {
      const state=await api('queue',body);
      if(seq!==request)return;
      snapshot=state;
      $('qError').textContent='';
      render();
      if(body)schedule(100);
    } catch(e) {
      if(seq===request)$('qError').textContent=t('队列已更改或暂时不可用，请稍后重试。','The queue changed or is unavailable. Try again.');
    } finally {
      if(seq===request) {
        saving=false;
        if(dlg.open)timer=setTimeout(()=>refresh(),1800);
      }
    }
  }
  dlg.onclose=()=>{request++;clearTimeout(timer);saving=false;};
  window.addEventListener('languagechange',layout);
  layout();
})();
