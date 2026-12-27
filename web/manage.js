'use strict';

(() => {
  const dlg=$('manager'), review=document.createElement('dialog');
  review.id='manageReview';
  review.setAttribute('aria-labelledby','mgReviewTitle');
  document.body.append(review);
  const cap=100;
  const caption=()=>t('智能录像管理','Library manager');
  const count=n=>t(`${num(n)} 条`,`${num(n)} clip${n===1?'':'s'}`);
  const bytes=n=>n<1e5 ? `${Math.ceil(n/1000)} KB` : size(n);
  const stamp=when=>new Date(when*1000).toLocaleString(document.documentElement.lang,{dateStyle:'medium',timeStyle:'short'});
  const busyScan=()=>['running','paused'].includes(scan?.state);
  const disabled=condition=>condition?' disabled':'';
  const chosen=new Map(), keepers=new Map();
  const keeper=group=>keepers.get(group.keep)||group.keep;
  let snapshot, scan, pendingBackup, panel='similar', mode='exact', scope='all';
  let generation=0, check=0, timer, working=false, pageNo=0, pairNo=0, approved;
  let library=new Map();
  function setNote(text='',error=false) {
    $('mgNotice').textContent=text;
    $('mgNotice').classList.toggle('mg-error',error);
  }
  function fail(error) {
    setNote(error instanceof TypeError?t('连接已中断，请重新启动 Clip Archive。'):error.message,true);
  }
  function shell() {
    dlg.setAttribute('aria-labelledby','mgTitle');
    const panels=[
      ['similar','search',t('相似检测','Similar clips')],
      ['clean','layers',t('智能清理','Smart cleanup')],
      ['backup','drive',t('备份迁移','Backup & migration')]
    ];
    dlg.innerHTML=`<div class="dialog-head">${icon('library')}<b id="mgTitle">${caption()}</b>
        <button class="square" data-mg="refresh" title="${t('刷新管理数据','Refresh library data')}" aria-label="${t('刷新管理数据','Refresh library data')}">${icon('refresh')}</button>
        <button class="square" data-close aria-label="${t('关闭','Close')}">${icon('x')}</button></div>
      <div class="mg-tabs" role="group" aria-label="${caption()}">${panels.map(([key,glyph,label])=>
        `<button data-mg="${key}" aria-pressed="${panel===key}">${icon(glyph)}${label}</button>`).join('')}</div>
      <div id="mgNotice" role="status"></div>
      <section id="mgPane"></section><div id="mgFoot"></div>`;
  }
  function empty(glyph,title,detail='') {
    return `<div class="mg-empty">${icon(glyph)}<h2>${title}</h2>${detail?`<p>${detail}</p>`:''}</div>`;
  }
  function actions(items='') {
    $('mgFoot').innerHTML=items;
  }
  function releasePlayers() {
    for(const v of dlg.querySelectorAll('video')) {
      v.pause();v.onloadedmetadata=v.onerror=null;
      v.removeAttribute('src');v.load();
    }
  }
  function showPanel(key) {
    releasePlayers();
    panel=key;
    for(const b of dlg.querySelectorAll('.mg-tabs button')) b.setAttribute('aria-pressed',String(b.dataset.mg===key));
    library=new Map(clips.map(c=>[c.id,c]));
    $('mgPane').scrollTop=0;
    actions();
    if(!snapshot) return;
    if(panel==='similar') similar();
    if(panel==='clean') cleanup();
    if(panel==='backup') backups();
  }
  function toggleWork(value) {
    working=value;
    dlg.setAttribute('aria-busy',String(value));
    for(const s of ['.mg-tabs','#mgPane','#mgFoot','[data-mg="refresh"]']) dlg.querySelector(s).inert=value;
  }
  async function load() {
    clearTimeout(timer);
    const ticket=++check;
    const [inventory,result]=await Promise.all([api('manage'),api('similarity')]);
    if(ticket!==check || !dlg.open) return;
    snapshot=inventory;scan=result;
    chosen.clear();keepers.clear();showPanel(panel);
    scheduleScan();
  }
  async function run(message,fn) {
    if(working) return;
    const seq=generation;
    toggleWork(true);setNote(message);
    try {
      const text=await fn(seq);
      if(seq===generation) setNote(text);
    } catch(error) {
      if(seq===generation) {
        if(panel==='similar' && dlg.querySelector('video:not([src])')) showPanel(panel);
        fail(error);
      }
    } finally {
      if(seq===generation) toggleWork(false);
    }
  }
  function reload() {
    return run(t('正在读取本机索引与缓存…','Reading the local index and cache…'),()=>load());
  }
  window.openManager=(initial='similar')=>{
    if(dlg.open) return;
    panel=initial;mode='exact';pendingBackup=null;keepers.clear();
    scope=filteredClips.length>=2 && filteredClips.length<clips.length?'filtered':'all';
    pairNo=pageNo=0;snapshot=scan=null;
    shell();dlg.showModal();reload();
  };
  $('manageOpen').onclick=()=>window.openManager();
  dlg.onclose=()=>{
    generation++;check++;clearTimeout(timer);
    releasePlayers();
    pendingBackup=null;working=false;
    if(review.open) review.close();
  };

  // Poll only the lightweight scan endpoint. Never rebuild a playing comparison.
  function scheduleScan() {
    clearTimeout(timer);
    if(!busyScan() || !dlg.open) return;
    const ticket=check;
    timer=setTimeout(async()=>{
      try {
        const result=await api('similarity');
        if(ticket!==check || !dlg.open) return;
        scan=result;
        if(panel==='similar') similar();
        scheduleScan();
      } catch(error) {
        if(ticket===check) {fail(error);scheduleScan();}
      }
    },1050);
  }
  async function control(action) {
    clearTimeout(timer);
    const ticket=++check, body={action};
    if(action==='start' && scope==='filtered') body.ids=filteredClips.map(c=>c.id);
    try {
      const result=await api('similarity',body);
      if(ticket!==check || !dlg.open) return;
      scan=result;pairNo=0;
      showPanel('similar');
    } finally {if(ticket===check) scheduleScan();}
  }
  const pairs=()=>(scan.pairs||[]).filter(p=>library.has(p.a) && library.has(p.b));
  function similar() {
    const running=busyScan(), paused=scan.state==='paused';
    const total=scope==='filtered'?filteredClips.length:clips.length;
    const result=pairs();
    const info=[];
    if(scan.state==='done') {
      info.push(t(`已检查 ${num(scan.processed)} 条`,`Checked ${count(scan.processed)}`));
      if(scan.cached) info.push(t(`复用 ${num(scan.cached)} 条指纹`,`${num(scan.cached)} cached`));
      if(scan.skipped) info.push(t(`跳过 ${num(scan.skipped)} 条`,`${num(scan.skipped)} skipped`));
    }
    const top=`<div class="mg-bar">
      <div class="mg-wide"><h2>${running?(scan.gamePaused?t('游戏运行中，检测已暂停','On hold while gaming'):paused?t('已暂停','Paused'):t('正在比对录像画面…','Comparing video frames…')):
        scan.state==='done'?t(`发现 ${result.length} 对相似录像`,`${result.length} possible match${result.length===1?'':'es'}`):t('查找相似画面','Find similar footage')}</h2>
        <p>${running?`${num(scan.done)} / ${num(scan.total)} · `+t('关闭面板后仍可在后台运行','Continues when this panel closes'):
          info.join(' · ')||t('比对同一游戏的不同录制版本和重叠片段。','Compare versions and overlapping clips from the same game.')}</p></div>
      ${running?`<button class="outline" data-mg="${paused?'resume':'pause'}"${disabled(paused && scan.gamePaused)}>${paused?t('继续','Resume'):t('暂停','Pause')}</button>
        <button class="outline" data-mg="cancel">${t('取消检测','Cancel scan')}</button>`:
        `<select id="mgScope" aria-label="${t('检测范围','Scan scope')}">
          <option value="all">${t('全部录像','All clips')} · ${num(clips.length)}</option>
          <option value="filtered"${scope==='filtered'?' selected':''}>${t('当前筛选','Current results')} · ${num(filteredClips.length)}</option>
        </select>
        <button class="solid" data-mg="start"${disabled(total<2)}>${icon('search')}${scan.state==='done'?t('重新检测','Scan again'):t('开始检测','Start scan')}</button>`}
      </div>`;
    let content='';
    if(running) {
      content=`<progress aria-label="${t('检测进度','Scan progress')}" value="${scan.done||0}" max="${scan.total||1}"></progress>`+
        empty('film',t('本机画面比对','Local frame comparison'),t('检测结果仅供核对。不会自动移动或删除录像。','The scan only finds candidates. All files stay in place.'));
    } else if(scan.state==='error') {
      content=empty('refresh',t('检测失败','Scan failed'),esc(t(scan.error||'')||t('请检查录像并重试。','Check the recordings and try again.')));
    } else if(result.length) {
      pairNo=Math.min(result.length-1,Math.max(0,pairNo));
      content=compare(result[pairNo],result.length);
    } else {
      const title=scan.state==='done'?t('未发现相似录像','No similar clips found'):
        scan.state==='cancelled'?t('检测已取消','Scan cancelled'):t('从两条或更多录像开始','Start with two or more clips');
      content=empty('layers',title,t('相似画面可能来自不同对局。逐对核对后，可手动暂存其中一个版本。','Similar scenes may come from different matches. Review each pair before choosing a copy to move.'));
    }
    const focused=dlg.querySelector(':focus')?.dataset.mg;
    $('mgPane').innerHTML=top+content;
    if(!running && result.length) {
      preparePlayers();
      actions(`<span>${scan.truncated?t('仅显示分数最高的部分结果。可缩小范围重试。','Showing top matches only. Narrow the scan for more.') :
        t('相似度仅供参考，请核对画面和声音。收藏已保护。','Compare both video and audio before acting. Favorites are protected.')}</span>
        <button class="outline" data-mg="prev"${disabled(!pairNo)}>${icon('left')}${t('上一对','Previous')}</button>
        <strong>${pairNo+1} / ${result.length}</strong>
        <button class="outline" data-mg="next"${disabled(pairNo===result.length-1)}>${t('下一对','Next')}${icon('right')}</button>`);
    } else {
      actions(`<span>${t('文件内容完全相同的副本可在智能清理中查看。','Find byte-identical copies in Smart cleanup.')}</span>
        <button class="subtle" data-mg="clean">${t('查看完全重复','Review exact copies')} ${icon('right')}</button>`);
    }
    if(focused) dlg.querySelector(`#mgPane [data-mg="${focused}"]`)?.focus({preventScroll:true});
  }

  function fileInfo(c) {
    return `<div class="mg-wide">
      <strong class="mg-cut" title="${esc(c.title)}">${esc(c.title)}</strong>
      <p>${[gameName(c),t(c.source),date(c,true),time(c.duration),bytes(c.size)].map(esc).join(' · ')}</p>
      <small class="mg-path" title="${esc(c.path)}">${esc(c.path)}</small></div>`;
  }
  function compare(pair,total) {
    return `<div class="mg-bar mg-compare">
      <span class="mg-score">${pair.score}%</span>
      <div class="mg-wide"><strong>${t(`相似度 · ${pair.matches} 帧匹配`,`Similarity · ${pair.matches} matching frames`)}</strong>
        <p>${t(`第 ${pairNo+1} / ${total} 对`,`Pair ${pairNo+1} of ${total}`)}</p></div>
      <button class="outline" data-mg="evidence">${icon('target')}${t('定位匹配帧','Match frames')}</button>
      <button class="outline" data-mg="sync">${icon('play')}${t('同时播放','Play both')}</button>
    </div><div class="mg-columns">
      ${['a','b'].map(side=>{
        const c=library.get(pair[side]), letter=side.toUpperCase(), at=pair['at'+letter];
        return `<div class="mg-side">
          <video preload="metadata" muted controls playsinline data-at="${at}" aria-label="${esc(letter+' · '+c.title)}"
            poster="/frame/${c.id}?t=${at}&amp;large=1" src="/video/${c.id}"></video>
          <div class="mg-bar"><strong class="mg-letter">${letter}</strong><p>${t('匹配位置','Match at')} ${seconds(at)}</p>
          <button class="subtle" data-mg="move-${side}"${disabled(c.favorite)}>${c.favorite?icon('heart')+t('收藏已保护','Protected favorite'):t(`暂存 ${letter}`,`Move ${letter} to holding`)}</button></div>
          ${fileInfo(c)}</div>`;
      }).join('')}</div>`;
  }
  function preparePlayers() {
    for(const v of dlg.querySelectorAll('video')) {
      v.muted=true;
      const seek=()=>{v.currentTime=+v.dataset.at;};
      if(v.readyState) seek();
      else v.onloadedmetadata=seek;
      v.onerror=()=>{
        if(v.hasAttribute('src')) setNote(t('此格式无法播放，请在本地播放器中核对原片。','Unsupported format. Check the recording in a local player.'),true);
      };
    }
  }
  function controlPlayers(play) {
    const videos=[...dlg.querySelectorAll('video')], button=dlg.querySelector('[data-mg="sync"]');
    const prompt=()=>{button.textContent=t('同时播放','Play both');};
    const pause=play && videos.some(v=>!v.paused);
    videos.forEach(v=>{v.pause();v.onended=null;});
    prompt();
    if(pause) return;
    for(const v of videos) {
      v.onloadedmetadata=null;v.currentTime=+v.dataset.at;
    }
    if(!play) return;
    button.textContent=t('同时暂停','Pause both');
    for(const v of videos) v.onended=()=>{videos.forEach(player=>player.pause());prompt();};
    Promise.all(videos.map(v=>v.play())).catch(e=>{
      if(!button.isConnected || e.name==='AbortError') return;
      videos.forEach(v=>v.pause());prompt();
      setNote(t('同时播放失败，请分别检查两个视频。','Could not play both clips together. Check them individually.'),true);
    });
  }

  function restoreRow(record) {
    return `<div class="mg-record">
      <input type="checkbox" aria-label="${esc(record.title)}" data-choose="${record.id}"${disabled(!record.available)}${chosen.has(record.id)?' checked':''}>
      <div class="mg-wide"><strong class="mg-cut" title="${esc(record.title)}">${esc(record.title)}</strong>
        <p>${gameName(record)} · ${bytes(record.size)} · ${esc(stamp(record.when))}</p></div>
      <button class="square" data-mg="locate" data-id="${record.id}" title="${t('定位暂存文件','Show held file')}" aria-label="${t('定位暂存文件','Show held file')}">${icon('folder')}</button>
      ${record.available?`<button class="outline" data-mg="single" data-id="${record.id}">${t('还原','Restore')}</button>`:
        `<span class="mg-protected">${t('暂不可还原','Unavailable')}</span>`}
    </div>`;
  }
  function duplicateGroup(group,index) {
    const retained=keeper(group), reason=retained!==group.keep?t('手动指定','Your choice'):{
      favorite:t('已收藏','Favorite'),edited:t('有编辑记录','Edited'),recent:t('较新版本','Most recent')
    }[group.reason];
    const rows=group.ids.map(id=>library.get(id)).filter(Boolean);
    if(!library.has(retained) || rows.length<2) return '';
    return `<div class="mg-group">
      <div class="mg-bar"><h3>${t(`第 ${index+1} 组`,`Group ${index+1}`)}</h3>
      <span>${count(rows.length)} · ${bytes(rows[0].size)} ${t('每条','each')}</span></div>
      ${rows.map(c=>{
        const keep=c.id===retained, locked=keep || c.favorite;
        const why=keep?t('保留','Keep')+' · '+reason:c.favorite?t('收藏已保护','Protected favorite'):
          group.recommended.includes(c.id)?t('推荐暂存','Suggested'):t('请核对','Review');
        return `<div class="mg-record">
          <input type="checkbox" aria-label="${esc(c.title+' · '+c.path)}" data-choose="${c.id}" data-keep="${retained}"${disabled(locked)}${chosen.has(c.id)?' checked':''}>
          <img loading="lazy" alt="" src="${imageUrl(c,'thumb')}">
          ${fileInfo(c)}<div class="mg-choice">
            <span class="${locked?'mg-protected':'mg-suggestion'}">${why}</span>
            ${locked || group.reason==='favorite'?'':`<button class="subtle" data-mg="keep" data-id="${c.id}" data-group="${index}">${t('改为保留','Keep this copy')}</button>`}
          </div>
        </div>`;
      }).join('')}</div>`;
  }
  function suggestions() {
    const result=new Map();
    for(const group of snapshot.groups) {
      const retained=keeper(group);
      if(!library.has(retained)) continue;
      for(const id of group.recommended) {
        const c=library.get(id);
        if(c && !c.favorite && id!==retained) result.set(id,retained);
      }
    }
    return result;
  }
  function cleanup() {
    const exact=mode==='exact', list=exact?snapshot.groups:snapshot.held;
    const limit=exact?6:25, pages=Math.ceil(list.length/limit);
    pageNo=Math.max(0,Math.min(pageNo,pages-1));
    const start=pageNo*limit, cache=snapshot.cache, recommended=exact?suggestions():null;
    const rows=list.slice(start,start+limit).map((item,i)=>exact?duplicateGroup(item,start+i):restoreRow(item)).join('');
    const select=exact?t('选择推荐项','Select suggested'):t('选择可还原项','Select available');
    $('mgPane').innerHTML=`
      <div class="mg-bar mg-cache">
        ${icon('drive')}<div class="mg-wide">
          <h2>${t('可再生缓存','Regenerable cache')} · ${bytes(cache.bytes)}</h2>
          <p>${t('清理后按需重新生成，原片和导出文件不受影响。','Regenerated on demand. Original recordings and exports stay intact.')}</p>
        </div>
        <button class="outline" data-mg="cache"${disabled(!cache.count)}>${t('清理缓存','Clear cache')}</button>
      </div>
      <div class="mg-bar mg-tools">
        <div class="mg-switch">
          <button data-mg="exact" aria-pressed="${exact}">${t('完全重复','Exact copies')} · ${num(snapshot.groups.length)}</button>
          <button data-mg="held" aria-pressed="${!exact}">${t('暂存区','Holding area')} · ${num(snapshot.held.length)}</button>
        </div>
        <button class="subtle" data-mg="suggest"${disabled(!(exact?recommended.size:list.some(c=>c.available)))}>${select}</button>
      </div>
      <p>${exact?
        t('只推荐文件内容完全相同的副本，每组保留一条。收藏已保护。','Only byte-identical copies are suggested. One copy per group and all favorites are protected.'):
        t('还原到录像原目录。文件缺失、磁盘未连接或原位置已被占用时，请检查原目录并刷新。','Restore to the original folder. For missing files, disconnected drives or occupied paths, check the original folder and refresh.')}</p>
      ${rows||empty(exact?'layers':'folder',exact?t('没有可核对的完全重复文件','No exact copies to review'):t('暂存区为空','Holding area is empty'))}
      ${pages>1?`<div class="mg-bar mg-pages">
        <button class="outline" data-mg="prev"${disabled(!pageNo)}>${t('上一页','Previous')}</button>
        <span>${pageNo+1} / ${pages}</span><button class="outline" data-mg="next"${disabled(pageNo===pages-1)}>${t('下一页','Next')}</button>
      </div>`:''}`;
    selectionInfo();
  }
  function selectionInfo() {
    const exact=mode==='exact', list=selectedRows();
    const amount=list.reduce((sum,c)=>sum+c.size,0);
    actions(`<span>
      <strong>${t(`已选 ${chosen.size} 条`,`${chosen.size} selected`)} · ${bytes(amount)}</strong>
      <small>${t('每次最多 100 条。暂存不释放磁盘空间。','Up to 100 per batch. Holding files does not free space.')}</small>
      </span>
      <button class="subtle" data-mg="unselect"${disabled(!chosen.size)}>${t('清空选择','Clear selection')}</button>
      <button class="solid" data-mg="${exact?'hold':'restore'}"${disabled(!chosen.size)}>${exact?t('核对并暂存','Review and move'):t('还原所选','Restore selected')}</button>`);
  }
  function selectedRows() {
    return mode==='exact'?[...chosen.keys()].map(id=>library.get(id)).filter(Boolean):snapshot.held.filter(c=>chosen.has(c.id));
  }
  function pickAll(select) {
    chosen.clear();
    const eligible=mode==='exact'?suggestions():new Map(snapshot.held.filter(c=>c.available).map(c=>[c.id,true]));
    if(select) for(const [id,key] of eligible) {
      if(chosen.size===cap) break;
      chosen.set(id,key);
    }
    setNote(select && eligible.size>cap?t('本次已选前 100 条。','Selected the first 100 items.'):'');
    for(const box of dlg.querySelectorAll('[data-choose]')) box.checked=chosen.has(box.dataset.choose);
    selectionInfo();
  }

  function backups() {
    const records=snapshot.backups;
    $('mgPane').innerHTML=`<div class="mg-columns mg-cards">
      <div class="mg-box">
        ${icon('drive')}<h2>${t('备份本机资料','Back up library data')}</h2>
        <p>${t('备份当前已连接的录像资料，含收藏、手动标签、事件纠错、分析和 HUD 配置。请先还原需要备份的暂存录像。','Include favorites, edits, event corrections, analysis and HUD profiles for available clips. Restore any held clips you want to include first.')}</p>
        <button class="solid" data-mg="create">${icon('download')}${t('创建本地备份','Create local backup')}</button>
      </div>
      <div class="mg-box">
        ${icon('folderPlus')}<h2>${t('迁移到此库','Migrate to this library')}</h2>
        <p>${t('先将原片复制到新电脑或硬盘，在录像目录中添加新路径并扫描。随后选择备份，预览成功匹配的资料。','Copy videos to the new PC or drive, add their folders and scan. Then select a backup to preview matches.')}</p>
        <input type="file" id="mgImport" accept=".cliparchive" hidden>
        <button class="outline" data-mg="import">${icon('folder')}${t('选择备份文件','Choose backup file')}</button>
      </div>
    </div>
    <p class="mg-caption">${t('仅包含资料，未包含录像、配乐及导出成片。请将 .cliparchive 文件另存至安全位置。','Backups contain data only. Copy recordings, music and exports separately. Store .cliparchive files in a safe place.')}</p>
    ${pendingBackup?importSummary():''}
    <div class="mg-bar mg-tools">
      <h2>${t('本机备份','Local backups')} · ${records.length}</h2>
      <button class="subtle" data-mg="folder">${icon('external')}${t('打开备份目录','Open backup folder')}</button>
    </div>
    ${records.map(r=>`<div class="mg-record">
        ${icon('library')}<div class="mg-wide"><strong class="mg-cut" title="${esc(r.name)}">${esc(r.name)}</strong>
        <p>${esc(stamp(r.when))}${r.count!=null?' · '+count(r.count):''}</p></div><span>${bytes(r.size)}</span></div>`).join('')
      ||`<p>${t('此电脑还没有本地备份。','No backups on this PC yet.')}</p>`}`;
    if(pendingBackup) {
      actions(`<span>${t('导入前将自动创建本机备份。','A local safety backup is created before import.')}</span>
        <button class="subtle" data-mg="dismiss">${t('取消','Cancel')}</button>
        <button class="solid" data-mg="apply"${disabled(!pendingBackup.matched && !pendingBackup.profiles)}>${t('核对并导入','Review import')}</button>`);
      $('mgSummary').scrollIntoView({block:'nearest'});
    }
  }
  function importSummary() {
    const p=pendingBackup;
    const metrics=[[t('共计','Total'),p.total],[t('已匹配','Matched'),p.matched],[t('路径变化','Moved'),p.moved],
      [t('有冲突','Conflicts'),p.conflicts],[t('未匹配','Unmatched'),p.unmatched],[t('匹配不唯一','Ambiguous'),p.ambiguous],
      [t('HUD 配置','HUD profiles'),p.profiles],[t('分析记录','Analyses'),p.analyses],[t('事件纠错','Corrections'),p.corrections]];
    return `<section id="mgSummary" class="mg-box">
      <h2>${t('导入预览','Import preview')} · ${esc(p.name)}</h2>
      <div class="mg-metrics">${metrics.map(([k,n])=>`<div><small>${k}</small><b>${num(n)}</b></div>`).join('')}</div>
      <p>${t('未匹配和匹配不唯一的资料将跳过。默认仅补缺，保留本地冲突值。','Unmatched and ambiguous entries are skipped. By default only missing data is filled and local values are kept.')}</p>
      <label class="mg-check"><input type="checkbox" id="mgOverwrite">${t('覆盖匹配条目的本地资料，包含空白字段','Replace matched local data, including blank fields')}</label>
    </section>`;
  }
  async function inspectBackup(file,seq) {
    pendingBackup=null;showPanel('backup');
    if(!file.size || file.size>64*1024*1024) throw Error(t('请选择有效的备份文件，最大 64 MiB。','Choose a valid backup up to 64 MiB.'));
    const response=await fetch('/api/backup-preview',{method:'POST',headers:{'Content-Type':'application/octet-stream'},body:file});
    const result=await response.json();
    if(!response.ok) throw Error(t(result.error));
    if(seq!==generation) return;
    pendingBackup={...result,name:file.name};showPanel('backup');
    return t('预览已生成，尚未写入资料。','Preview ready. No data has been imported.');
  }
  function ask(title,message,detail,label,action) {
    approved=action;
    review.innerHTML=`<div class="dialog-head"><b id="mgReviewTitle">${title}</b>
        <button class="square" data-close aria-label="${t('关闭','Close')}">${icon('x')}</button>
      </div>
      <div class="mg-review-body"><p>${message}</p>${detail}</div>
      <div class="mg-bar mg-review-buttons"><button class="outline" autofocus data-close>${t('取消','Cancel')}</button>
        <button class="solid" id="mgConfirm">${label}</button></div>`;
    $('mgConfirm').onclick=()=>{const accept=approved;approved=null;review.close();accept?.();};
    review.showModal();
  }
  review.onclose=()=>{approved=null;};
  function reviewRows(rows) {
    return `<div class="mg-review-list">${rows.map(c=>`<div>
       <strong>${esc(c.title)}</strong> · ${bytes(c.size)}
       ${c.path?`<small>${esc(c.path)}</small>`:''}</div>`).join('')}</div>`;
  }
  async function updateLibrary(seq,message) {
    if(seq===generation) {pendingBackup=null;pageNo=0;pairNo=0;}
    try {
      await window.reloadManagedLibrary();
      if(seq===generation) await load();
    } catch {
      throw Error(message+' '+t('刷新失败，请重新打开智能管理。','Refresh failed. Reopen the library manager.'));
    }
    return message;
  }
  function skipped(result) {
    const why={
      occupied:t('目标位置被占用','Destination occupied'),
      changed:t('文件或匹配结果已变，请重新扫描','File or match changed, scan again'),
      favorite:t('收藏已保护','Favorite protected'),
      unavailable:t('目录不可用或文件被占用','Folder unavailable or file in use')
    };
    return Object.entries(result.reasons||{}).map(([key,n])=>' · '+why[key]+' × '+n).join('');
  }
  function move(items) {
    const rows=items.map(i=>library.get(i.id));
    if(!items.length || rows.some(c=>!c || c.favorite)) return;
    const total=bytes(rows.reduce((n,c)=>n+c.size,0));
    const related=items[0].kind==='similar';
    if(related) for(const v of dlg.querySelectorAll('video')) v.pause();
    const warning=related?t('画面相似的录像可能含有不同的片段或声音。','Similar videos may contain different footage or audio.')+' ':'';
    const text=t('文件将移至原目录下的 .clip-archive-hold 文件夹，原路径会失效，录制软件可能无法找到它们。在此处的暂存区可还原。此操作不释放磁盘空间。',
      'Files move into .clip-archive-hold in their original folders. Recorders may lose track of the old paths. Restore them from the holding area. Moving files does not free disk space.');
    ask(t(`暂存 ${rows.length} 条录像 · ${total}`,`Move ${rows.length} to holding · ${total}`),
      warning+text,reviewRows(rows),t('确认移入暂存区','Move to holding'),()=>{
        releasePlayers();
        run(t('正在核对并移动文件…','Verifying and moving files…'),async seq=>{
          const r=await api('hold',{items});
          return updateLibrary(seq,t(`已暂存 ${r.changed} 条，跳过 ${r.skipped} 条。`,`Moved ${r.changed} to holding. Skipped ${r.skipped}.`)+skipped(r));
        });
      });
  }
  function restore(rows) {
    if(!rows.length) return;
    ask(t('还原暂存录像','Restore held recordings'),t(`将 ${rows.length} 条录像还原到原位置，跳过已有文件。`,
      `Restore ${count(rows.length)} to the original location. Existing files are skipped.`),
      reviewRows(rows),t('确认还原','Restore'),()=>run(t('正在还原文件…','Restoring files…'),async seq=>{
        const r=await api('restore-held',{ids:rows.map(c=>c.id)});
        return updateLibrary(seq,t(`已还原 ${r.changed} 条，跳过 ${r.skipped} 条。`,`Restored ${r.changed}. Skipped ${r.skipped}.`)+skipped(r));
      }));
  }
  function applyBackup() {
    const p=pendingBackup, overwrite=$('mgOverwrite').checked;
    const text=overwrite?t('备份将整体替换匹配条目的手动编辑、事件纠错、分析与 HUD 绑定，备份中的空白会清除本地相应字段。冲突的 HUD 配置也会被覆盖。',
      'The backup replaces edits, corrections, analysis and HUD bindings on matched entries. Blank fields in the backup clear the corresponding local values. Conflicting HUD profiles will also be replaced.'):
      t('仅补充缺失资料。存在冲突时保留本地值。','Fill missing data only. Keep local values in conflicts.');
    ask(t('确认导入资料','Confirm import'),text,
      `<div class="mg-box"><strong>${esc(p.name)}</strong><p>${t(`匹配 ${p.matched} 条，冲突 ${p.conflicts} 条。导入前会自动备份当前资料。`,
        `${p.matched} matched. ${p.conflicts} conflicts. Current data will be backed up before import.`)}</p></div>`,
      overwrite?t('确认覆盖','Replace matched data'):t('确认补缺','Fill missing data'),()=>{
        run(t('正在备份本机资料并导入，请稍候…','Backing up and importing. Please wait…'),async seq=>{
          const r=await api('backup-apply',{token:p.token,overwrite});
          return updateLibrary(seq,t(`已更新 ${r.updated} 条录像、${r.profiles} 个 HUD 配置。导入前备份为 ${r.safety}`,
            `Updated ${count(r.updated)} and ${r.profiles} HUD profile${r.profiles===1?'':'s'}. Safety backup saved as ${r.safety}`));
        });
      });
  }

  dlg.onchange=e=>{
    const el=e.target;
    if(el.id==='mgScope') {scope=el.value;similar();}
    if(el.id==='mgImport' && el.files[0]) {
      const file=el.files[0];
      run(t('正在验证备份并匹配本机录像…','Checking the backup and matching local clips…'),seq=>inspectBackup(file,seq));
    }
    if(el.dataset.choose) {
      if(el.checked && chosen.size>=cap) {
        el.checked=false;
        return setNote(t('每次最多选择 100 条。','Select up to 100 clips at once.'),true);
      }
      if(el.checked) chosen.set(el.dataset.choose,el.dataset.keep||true);
      else chosen.delete(el.dataset.choose);
      setNote();selectionInfo();
    }
  };
  dlg.onclick=e=>{
    const b=e.target.closest('[data-mg]');
    if(!b || working) return;
    const key=b.dataset.mg;
    setNote();
    if(key==='refresh') return reload();
    if(['similar','clean','backup'].includes(key)) {
      if(!snapshot) {panel=key;return reload();}
      chosen.clear();pageNo=0;
      if(key==='clean' && panel==='similar') mode='exact';
      showPanel(key);
    }
    if(['start','pause','resume','cancel'].includes(key)) {
      run(t('正在更新检测任务…','Updating scan…'),()=>control(key));
    }
    if(key==='next' || key==='prev') {
      const step=key==='next'?1:-1;
      if(panel==='similar') pairNo+=step;
      else pageNo+=step;
      showPanel(panel);
    }
    if(key==='sync' || key==='evidence') controlPlayers(key==='sync');
    if(key==='move-a' || key==='move-b') {
      const pair=pairs()[pairNo], first=key==='move-a';
      move([{id:first?pair.a:pair.b,keep:first?pair.b:pair.a,kind:'similar'}]);
    }
    if(key==='exact' || key==='held') {
      mode=key;chosen.clear();pageNo=0;showPanel('clean');
    }
    if(key==='suggest' || key==='unselect') pickAll(key==='suggest');
    if(key==='keep') {
      const group=snapshot.groups[Number(b.dataset.group)];
      if(!group || group.reason==='favorite' || !group.ids.includes(b.dataset.id)) return;
      keepers.set(group.keep,b.dataset.id);
      group.ids.forEach(id=>chosen.delete(id));
      const top=$('mgPane').scrollTop;
      cleanup();$('mgPane').scrollTop=top;
      setNote(t('已更改保留项，请重新核对本组选择。','Kept copy changed. Review this group again.'));
    }
    if(key==='hold') move([...chosen].map(([id,keep])=>({id,keep,kind:'exact'})));
    if(key==='single') {
      e.preventDefault();
      restore(snapshot.held.filter(c=>c.id===b.dataset.id));
    }
    if(key==='restore') restore(selectedRows());
    if(key==='locate') run('',async()=>{await api('reveal-held',{id:b.dataset.id});});
    if(key==='cache') {
      ask(t('清理可再生缓存','Clear regenerable cache'),
        t(`预计释放 ${bytes(snapshot.cache.bytes)}，不会删除原片、导出文件或用户资料。`,
          `Estimated savings of ${bytes(snapshot.cache.bytes)}. This keeps your originals, exports and library data.`),'',
        t('确认清理','Clear cache'),()=>run(t('正在清理缓存…','Clearing cache…'),async seq=>{
          const r=await api('clear-cache',{});
          if(seq===generation) await load();
          return t(`已清理 ${r.count} 个缓存文件，释放 ${bytes(r.bytes)}。`,`Removed ${r.count} cache files. Freed ${bytes(r.bytes)}.`);
        }));
    }
    if(key==='create') run(t('正在备份，请等待本机资料写入完成…','Creating a backup. Large libraries may take a while…'),async seq=>{
      const r=await api('backup',{});
      if(seq===generation) await load();
      const warning=r.unavailable?t(` · ${r.unavailable} 条原片暂不可用，可能无法匹配。`,
        ` · ${r.unavailable} originals unavailable for matching.`):'';
      return t(`已备份 ${r.count} 条录像的资料 · ${r.name} · ${bytes(r.size)}`,
        `Backed up data for ${count(r.count)} · ${r.name} · ${bytes(r.size)}`)+warning;
    });
    if(key==='folder') run('',async()=>{await api('backups-folder',{});});
    if(key==='import') $('mgImport').click();
    if(key==='dismiss') {pendingBackup=null;showPanel('backup');}
    if(key==='apply') applyBackup();
  };
})();
