'use strict';

// The palette shares the library search index. It never scans the filesystem
// or asks the backend for recordings that are not already in the library.
(() => {
  const storageKey='cliparchive.recent.1';
  const validID=id=>typeof id==='string' && /^[0-9a-f]{24}$/.test(id);
  const recentLimit=4, matchLimit=10;
  function recent(ids, opened, available){
    const list=[opened,...(Array.isArray(ids)?ids:[])];
    return [...new Set(list.filter(id=>validID(id) && (!available || available.has(id))))].slice(0,recentLimit);
  }
  function shortcut(event){
    const target=event.target;
    return (event.ctrlKey || event.metaKey) && !event.altKey && !event.shiftKey &&
      !event.defaultPrevented && !event.repeat && !event.isComposing && event.keyCode!==229 &&
      event.key?.toLowerCase()==='k' && !target?.isContentEditable &&
      !target?.closest?.('input,textarea,select,video,audio,[role="textbox"],[role="combobox"]');
  }
  const commands=[
    ['autoOpen','magic','自动剪辑','Auto Edit','近期合集 配乐 我的作品 auto clip recent highlights bilibili'],
    ['favorite','heart','我的收藏','Favorites','喜欢 星标 starred saved'],
    ['montageOpen','film','集锦工作室','Montage Studio','合集 剪辑 特效 字幕 reel edit'],
    ['openDrafts','cut','剪辑草稿','Drafts','恢复 resume'],
    ['hubOpen','chart','数据中心','Data center','统计 stats insights analytics'],
    ['folders','folderPlus','录像目录','Recording folders','来源 自动查找 录制 导入 import sources'],
    ['openPreferences','filter','设置与更新','Settings & updates','偏好 preferences 升级 upgrade'],
    ['tasksOpen','tasks','任务管理','Tasks','队列 排队 queue'],
    ['weekly','trophy','每周最佳高光','Weekly picks','本周 周榜 weekly highlights'],
    ['aiOpen','bolt','画面分析','Analyze footage','识别 补算 伤害 analysis'],
    ['manageOpen','organize','智能管理','Manage library','相似 备份 清理 迁移 backup cleanup'],
    ['all','library','全部高光','All clips','片段库 录像库 library']
  ];
  function actions(terms,allowed){
    return commands.filter(([key,,zh,en,alias])=>{
      const words=zh+' '+en.toLowerCase()+' '+alias;
      return allowed(key) && terms.every(term=>words.includes(term));
    });
  }

  // Yield between bounded slices on a cold index. Only keep the first ten
  // matches in library order plus a sentinel for the full-search action.
  function find(rows,matches,emit,now=()=>performance.now(),next=fn=>requestAnimationFrame(fn)){
    let index=0, cancelled=false;
    const found=[];
    function step(){
      if(cancelled)return;
      const start=now();
      while(index<rows.length && found.length<=matchLimit){
        const row=rows[index++];
        if(matches(row))found.push(row);
        if(index%64===0 && now()-start>=6)break;
      }
      if(index<rows.length && found.length<=matchLimit)next(step);
      else emit(found.slice(0,matchLimit),found.length>matchLimit);
    }
    step();
    return ()=>{cancelled=true;};
  }

  if(typeof module==='object' && module.exports){
    module.exports={recent,shortcut,actions,find};
    return;
  }

  const trigger=$('commandOpen');
  if(!trigger)return;
  const dialog=document.createElement('dialog');
  dialog.id='commandPalette';
  dialog.innerHTML='<div class="cmd-search">'+icon('search')+
    '<input id="cmdQuery" role="combobox" aria-autocomplete="list" aria-expanded="true" aria-controls="cmdOptions" autocomplete="off" spellcheck="false" autofocus>'+
    '<button id="cmdClose" type="button"><kbd>Esc</kbd></button></div>'+
    '<div id="cmdOptions" role="listbox"></div>'+
    '<div class="cmd-foot"><span id="cmdStatus" role="status"></span><button type="button" id="cmdClear"></button>'+
    '<span class="spacer"></span><span id="cmdKeys"></span></div>';
  document.body.append(dialog);
  const input=$('cmdQuery'), list=$('cmdOptions'), status=$('cmdStatus'), clear=$('cmdClear');
  trigger.setAttribute('aria-haspopup','dialog');
  trigger.setAttribute('aria-keyshortcuts','Control+k Meta+k');
  let options=[], selected=-1, cancel=null, returnTo=null;
  function labels(){
    const title=t('快速查找','Quick find');
    trigger.title=title+' · Ctrl+K';
    trigger.setAttribute('aria-label',trigger.title);
    dialog.setAttribute('aria-label',title);
    input.placeholder=t('查找片段、角色、地图或功能','Find clips, characters, maps or actions');
    input.setAttribute('aria-label',input.placeholder);
    list.setAttribute('aria-label',t('查找结果','Results'));
    $('cmdClose').setAttribute('aria-label',t('关闭','Close'));
    clear.textContent=t('清空最近','Clear recent');
    $('cmdKeys').innerHTML='<kbd>↑</kbd><kbd>↓</kbd> '+t('选择','Select')+
      ' <kbd>Enter</kbd> '+t('打开','Open');
  }
  function readIDs(){
    try{
      const raw=localStorage.getItem(storageKey);
      return raw===null?null:raw.length<1024 && (JSON.parse(raw)??false);
    }catch{return false;}
  }
  function writeIDs(ids){
    try{
      if(ids.length)localStorage.setItem(storageKey,JSON.stringify(ids));
      else localStorage.removeItem(storageKey);
    }catch{} // History is optional, including when storage is unavailable.
  }
  function recentClips(){
    const stored=readIDs(), ids=recent(stored);
    const map=new Map();
    if(ids.length)for(const row of clips){
      if(ids.includes(row.id))map.set(row.id,row);
      if(map.size===ids.length)break;
    }
    const valid=recent(ids,null,map);
    // The first paint can contain a partial library of just 48 clips.
    if(revision>=0 && stored!==null && JSON.stringify(valid)!==JSON.stringify(stored))writeIDs(valid);
    return valid.map(id=>map.get(id));
  }
  // Record only a bounded list of opaque IDs. Loading a thumbnail or pointing
  // at a card does not change recent history.
  const editor=$('editor');
  new MutationObserver(()=>{
    if(editor.open && validID(active?.id))writeIDs(recent(readIDs(),active.id));
  }).observe(editor,{attributes:true,attributeFilter:['open']});

  const navKeys=new Set(['favorite','weekly','all']);
  const allowed=key=>navKeys.has(key) || !!$(key) && !$(key).hidden && !$(key).disabled;
  function choose(index,scroll=true){
    if(!options.length)return;
    options[selected]?.node.setAttribute('aria-selected','false');
    selected=(index+options.length)%options.length;
    const {node}=options[selected];
    node.setAttribute('aria-selected','true');
    input.setAttribute('aria-activedescendant',node.id);
    if(scroll)node.scrollIntoView({block:'nearest'});
  }
  function group(title){
    const heading=document.createElement('div');
    heading.className='cmd-group';
    heading.setAttribute('role','presentation');
    heading.textContent=title;
    list.append(heading);
  }
  function option(html,action){
    const node=document.createElement('div');
    node.id='cmdOption'+options.length;
    node.className='cmd-option';
    node.setAttribute('role','option');
    node.setAttribute('aria-selected','false');
    node.dataset.option=options.length;
    node.innerHTML=html+icon('right');
    options.push({node,action});
    list.append(node);
  }
  function reset(){
    options=[];
    selected=-1;
    input.removeAttribute('aria-activedescendant');
    list.replaceChildren();
    list.scrollTop=0;
    clear.hidden=true;
    status.textContent='';
  }
  function paint(rows,choices,more,query,previous){
    reset();
    if(rows.length){
      group(query?t('片段','Clips'):t('最近打开','Recently opened'));
      clear.hidden=!!query;
      for(const clip of rows){
        const details=[clip.game==='apex'?'Apex Legends':'R6 Siege',clip.character,clip.map,date(clip,true)].filter(Boolean);
        option('<div class="cmd-thumb">'+icon('play')+'<img alt="" loading="lazy" src="'+esc(imageUrl(clip,'thumb'))+'"></div>'+
          '<div class="cmd-label"><strong>'+esc(clip.title)+'</strong><small>'+esc(details.join(' · '))+'</small></div>'+
          '<small>'+esc(time(clip.duration))+'</small>',{id:clip.id});
      }
      if(more)option(icon('search')+'<strong>'+t('在片段库查看全部结果','See all results in library')+'</strong>',{query});
    }
    if(choices.length){
      group(t('快捷操作','Actions'));
      for(const [key,symbol,zh,en] of choices)option(icon(symbol)+'<strong>'+t(zh,en)+'</strong>',{key});
    }
    if(!options.length){
      const empty=document.createElement('p');
      empty.textContent=t('没有匹配项，试试其他关键词。','No matches. Try another search.');
      list.append(empty);
    }
    status.textContent=clear.hidden?t(options.length+' 项',options.length+(options.length===1?' result':' results')):'';
    const selectedKey=previous && Object.keys(previous)[0];
    const same=selectedKey?options.findIndex(o=>o.action[selectedKey]===previous[selectedKey]):-1;
    choose(Math.max(0,same),same>0);
  }
  function update(preserve=false){
    cancel?.();
    const previous=preserve && options[selected]?.action;
    const query=input.value.trim();
    const terms=normalize(query).split(/[\s,，、]+/).filter(Boolean);
    const choices=actions(terms,allowed);
    if(!terms.length)return paint(recentClips(),choices,false,'',previous);
    reset();
    status.textContent=t('查找中…','Searching…');
    cancel=find(clips,c=>matchesSearch(c,terms),(rows,more)=>paint(rows,choices,more,query,previous));
  }
  function close(){
    cancel?.();
    dialog.close();
    input.value='';
    reset();
    if(returnTo?.isConnected)returnTo.focus({preventScroll:true});
    returnTo=null;
  }
  function run(){
    const action=options[selected]?.action;
    if(!action)return;
    if((action.id && !clips.some(c=>c.id===action.id)) || (action.key && !allowed(action.key)))return update();
    close();
    if(action.id)return openClip(action.id,false);
    if(action.query){
      navigate('all');
      $('query').value=action.query;
      $('query').dispatchEvent(new Event('input'));
      return;
    }
    if(navKeys.has(action.key))navigate(action.key);
    else $(action.key).click();
  }
  function open(){
    if(document.querySelector('dialog[open]') || !player.paused)return;
    returnTo=document.activeElement;
    dialog.showModal();
    input.focus();
    update();
  }
  input.addEventListener('input',e=>{if(!e.isComposing)update();});
  input.addEventListener('compositionend',()=>update());
  input.addEventListener('keydown',e=>{
    if(e.isComposing || e.keyCode===229 || e.altKey || e.ctrlKey || e.metaKey)return;
    if(e.key==='ArrowDown' || e.key==='ArrowUp'){
      e.preventDefault();
      choose(selected+(e.key==='ArrowDown'?1:-1));
    }else if(e.key==='Enter'){
      e.preventDefault();
      if(!e.repeat)run();
    }
  });
  const rowIndex=e=>Number(e.target.closest('[data-option]')?.dataset.option);
  list.onpointermove=e=>{
    const i=rowIndex(e);
    if(e.pointerType==='mouse' && options[i] && selected!==i)choose(i,false);
  };
  list.onclick=e=>{
    const i=rowIndex(e);
    if(options[i]){choose(i,false);run();}
  };
  dialog.oncancel=e=>{e.preventDefault();close();};
  dialog.onclick=e=>{
    if(e.target!==dialog)return;
    const box=dialog.getBoundingClientRect();
    if(e.clientX<box.left || e.clientX>box.right || e.clientY<box.top || e.clientY>box.bottom)close();
  };
  $('cmdClose').onclick=close;
  clear.onclick=()=>{writeIDs([]);input.focus();update();};
  trigger.onclick=open;
  document.addEventListener('keydown',event=>{
    if(!shortcut(event) || document.querySelector('dialog[open]') || !player.paused)return;
    event.preventDefault();
    open();
  });
  window.addEventListener('librarychange',()=>{if(dialog.open)update(true);else recentClips();});
  window.addEventListener('languagechange',()=>{labels();if(dialog.open)update(true);});
  labels();
})();
