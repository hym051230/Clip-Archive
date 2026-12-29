'use strict';

// Selection is a list of source versions, never paths. Changes to a recording
// invalidate the pick even if the file was replaced under the same name.
(() => {
  const limit=24;
  const same=(a,b)=>!!b && a.id===b.id && a.size===b.size && a.mtime===b.mtime;
  function picks(){
    const items=new Map();
    let anchor;
    function toggle(id,rows,extend=false) {
      const to=rows.findIndex(c=>c.id===id);
      if(to<0)return false;
      const from=extend?rows.findIndex(c=>c.id===anchor):-1;
      if(from<0 && items.has(id)){items.delete(id);anchor=null;return true;}
      const range=from<0?[rows[to]]:rows.slice(Math.min(from,to),Math.max(from,to)+1);
      if(items.size+range.filter(c=>!items.has(c.id)).length>limit)return false;
      for(const {id,size,mtime} of range)items.set(id,{id,size,mtime});
      anchor=id;
      return true;
    }
    return {items,toggle,clear(){items.clear();anchor=null;},
      remove(id){items.delete(id);if(anchor===id)anchor=null;},
      verify(index){
        for(const [id,record] of items) if(!same(record,index.get(id))) this.remove(id);
      }};
  }
  const criteria=['game','source','map','character','rank','kills'];
  const extraFilters={lengthFilter:['short15','short60','long180','long600'],bytesFilter:['100','500','1000','5000'],
    matchType:['ranked','unranked','unknown']};
  const allCriteria=[...criteria,...Object.keys(extraFilters)];
  function cleanView(row){
    if(!row || typeof row.name!=='string' || !row.name.trim() || row.name.length>36 ||
       !['all','apex','r6','weekly','favorite','duplicate','vision','pending','Medal','Outplayed','NVIDIA'].includes(row.section) ||
       !['recent','oldest','rating','kills','longest','shortest','size'].includes(row.sort) ||
       typeof row.query!=='string' || row.query.length>256 || !Array.isArray(row.tags) || row.tags.length>48 ||
       row.tags.some(tag=>typeof tag!=='string'||!tag||tag.length>240) ||
       criteria.some(k=>typeof row.fields?.[k]!=='string'||row.fields[k].length>240))return null;
    if(!['','apex','r6'].includes(row.fields.game) ||
       !['','Medal','Outplayed','NVIDIA','本地'].includes(row.fields.source) ||
       !['','1','2','3','4','5','unknown','none'].includes(row.fields.kills))return null;
    const fields=Object.fromEntries(criteria.map(k=>[k,row.fields[k]]));
    for(const [key,choices] of Object.entries(extraFilters)){
      if(!row.fields[key])continue;
      if(!choices.includes(row.fields[key]) || (key==='matchType' && fields.game==='r6'))return null;
      fields[key]=row.fields[key];
    }
    return {name:row.name.trim(),section:row.section,query:row.query,sort:row.sort,
      tags:[...new Set(row.tags)],fields};
  }
  if(typeof module==='object'){module.exports={picks,same,cleanView};return;}

  const shelf=picks();
  const view=$('quickView'), media=$('quickPlayer'), strip=$('selectionStrip');
  const state=document.body.classList;
  let picking=false, index=new Map(), browse=[], quick=null;
  const stored='clip-archive.compact-sidebar';
  function rail(compact){
    state.toggle('rail',compact);
    $('railToggle').setAttribute('aria-expanded',String(!compact));
    for(const b of all('aside nav button')){
      const label=[...b.childNodes].filter(n=>n.nodeType===3).map(n=>n.textContent.trim()).join('');
      if(label){b.title=label;b.setAttribute('aria-label',label);}
    }
    window.clipGrid?.measure();
  }
  try{rail(localStorage.getItem(stored)==='1');}catch{rail(false);}
  $('railToggle').onclick=()=>{
    rail(!state.contains('rail'));
    try{localStorage.setItem(stored,state.contains('rail')?'1':'0');}catch{}
  };
  const tasks=$('tasksOpen'), count=tasks.querySelector('small');
  let automatic=false;
  function activity(info){
    const a=info?.analysis, bg=info?.automation;
    const batch=a?.batch&&['running','paused'].includes(a.state)?Math.max(0,a.total-a.done):0;
    const total=batch+(bg?.pending||0);
    automatic=!batch && !!bg?.pending;
    count.hidden=!total;
    count.textContent=total>99?'99+':String(total);
    tasks.classList.toggle('paused',!!bg?.gamePaused || a?.state==='paused');
  }
  window.addEventListener('archivestatus',e=>activity(e.detail));
  tasks.onclick=()=>document.querySelector((automatic?'#preferences':'#analysisDialog')+' .queueEntry')?.click();

  function paintRows(){
    for(const row of $('cards').querySelectorAll('article[data-clip]')){
      const picked=shelf.items.has(row.dataset.clip);
      row.classList.toggle('is-picked',picked);
      row.querySelector('[data-pick]').setAttribute('aria-pressed',String(picked));
    }
  }
  function paint(){
    state.toggle('picking',picking);
    $('pickMode').setAttribute('aria-pressed',String(picking));
    $('pickMode').querySelector('span').textContent=picking?t('完成','Done'):t('多选','Select');
    $('selectionBar').hidden=!picking;
    paintRows();
    const n=shelf.items.size;
    $('chosen').textContent=n?t('已选 '+n+' / 24',n+' / 24 selected'):t('选择片段 · Shift 连选','Choose clips · Shift for a range');
    $('clearPicks').hidden=!n;
    $('removePicks').hidden=!n;
    $('sendSelection').disabled=!n;
    strip.replaceChildren();
    for(const id of shelf.items.keys()){
      const c=index.get(id);
      if(!c) continue;
      const b=document.createElement('button');
      b.title=t('移除 ','Remove ')+c.title;
      b.setAttribute('aria-label',b.title);
      const img=new Image();img.src=imageUrl(c,'thumb');img.alt='';
      b.append(img);
      b.onclick=()=>{shelf.remove(id);paint();};
      strip.append(b);
    }
  }
  function pick(id,range){
    picking=true;
    if(!shelf.toggle(id,filteredClips,range)) toast(t('一次最多选择 24 个片段。','Select up to 24 clips at a time.'));
    paint();
    strip.scrollLeft=strip.scrollWidth;
  }
  function finish(){picking=false;shelf.clear();paint();}
  $('pickMode').onclick=()=>{if(picking)finish();else{picking=true;paint();}};
  $('pickEnd').onclick=finish;
  $('clearPicks').onclick=()=>{shelf.clear();paint();};
  $('removeFiltered').onclick=()=>window.reviewRemoval(filteredClips.slice());
  $('removePicks').onclick=()=>window.reviewRemoval([...shelf.items.values()].filter(s=>same(s,index.get(s.id))).map(s=>index.get(s.id)));
  window.removalApplied=result=>{
    for(const id of result.deleted||[])shelf.remove(id);
    if(!shelf.items.size)picking=false;
    paint();
  };
  $('removeOriginal').onclick=()=>{
    const c=active;
    if(!c)return;
    $('editor').close();
    window.reviewRemoval([c]);
  };
  $('quickRemove').onclick=()=>{
    const c=quick;
    if(!c)return;
    view.close();
    window.reviewRemoval([c]);
  };
  $('sendSelection').onclick=()=>{
    const rows=[...shelf.items.keys()].map(id=>index.get(id)).filter(Boolean);
    if(rows.length) window.mixHandpicked(rows);
  };
  $('cards').addEventListener('click',e=>{
    const button=e.target.closest('button');
    if(!button)return;
    const {pick:id,peek,play}=button.dataset;
    if(peek)openView(peek);
    else if(id || (play && (picking||e.ctrlKey||e.metaKey))){
      e.preventDefault();e.stopPropagation();pick(id||play,e.shiftKey);
    }
  });

  function showHeart(){
    $('quickHeart').innerHTML=icon('heart');
    $('quickHeart').classList.toggle('saved',!!quick.favorite);
    $('quickHeart').setAttribute('aria-label',quick.favorite?t('取消收藏'):t('收藏'));
  }
  function openView(id){
    browse=filteredClips.slice();
    jump(id);
  }
  function renderQuickInfo(){
    const c=quick, i=browse.findIndex(row=>row.id===c.id);
    $('quickPrev').disabled=i<=0;
    $('quickNext').disabled=i<0 || i===browse.length-1;
    $('quickPosition').textContent=num(i+1)+' / '+num(browse.length);
    $('quickTitle').textContent=c.title;
    $('quickStats').textContent=[gameName(c),c.clipKills?clipStats(c):'',time(c.duration)].filter(Boolean).join('  ·  ');
    $('quickInfo').textContent=[date(c,true),c.character,c.map,apexQueueName(c),t(c.source),t('原片默认音轨','Default source audio')].filter(Boolean).join('  ·  ');
    showHeart();
  }
  function jump(id){
    const c=index.get(id);
    if(!c)return;
    quick=c;
    renderQuickInfo();
    $('quickFailure').hidden=true;
    if(!view.open){
      view.showModal();
      view.focus();
    }
    media.pause();
    media.muted=true;
    media.poster=imageUrl(c,'poster');
    media.src='/video/'+id;
    media.play().catch(()=>{});
  }
  function step(dir){
    const i=browse.findIndex(c=>c.id===quick?.id);
    if(i>=0 && browse[i+dir]) jump(browse[i+dir].id);
  }
  media.onerror=()=>{if(view.open)$('quickFailure').hidden=false;};
  $('quickPrev').onclick=()=>step(-1);
  $('quickNext').onclick=()=>step(1);
  $('quickHeart').onclick=async()=>{
    const id=quick?.id;
    if(!id)return;
    try{await favorite(id);if(quick?.id===id){quick=clips.find(c=>c.id===id)||quick;showHeart();}}
    catch(error){handle(error);}
  };
  function stop(){
    media.pause();media.removeAttribute('src');media.removeAttribute('poster');media.load();
    quick=null;browse=[];
  }
  view.onclose=()=>{if(!view.open)stop();};
  function full(trim){
    const id=quick?.id;
    media.pause();view.close();
    if(id)openClip(id,trim);
  }
  $('quickEdit').onclick=()=>full(true);
  $('quickFull').onclick=()=>full(false);
  view.onkeydown=e=>{
    if(e.altKey||e.ctrlKey||e.metaKey || e.target===media)return;
    if(e.key==='ArrowRight'||e.key==='ArrowLeft'){e.preventDefault();step(e.key==='ArrowLeft'?-1:1);}
    if(e.code==='Space' && e.target===view){e.preventDefault();if(media.paused) media.play().catch(()=>{});else media.pause();}
  };
  document.addEventListener('visibilitychange',()=>{if(document.hidden)media.pause();});
  document.addEventListener('keydown',e=>{
    if(e.defaultPrevented||e.isComposing||e.altKey||e.ctrlKey||e.metaKey||e.repeat||document.querySelector('dialog[open]')||
       e.target.closest('input,select,textarea,[contenteditable=true]'))return;
    if(e.key==='/'){
      e.preventDefault();window.autoWorkspace?.close();window.clipHub?.close();$('query').select();return;
    }
    if($('libraryPage').hidden)return;
    if(e.key==='Escape'&&picking){e.preventDefault();finish();return;}
    const card=e.target.closest('.card[data-play]') || (e.target===document.body && document.querySelector('#cards .card:hover'));
    if(!card)return;
    if(e.code==='Space'){e.preventDefault();openView(card.dataset.play);}
  });
  function changed(){
    index=new Map(clips.map(c=>[c.id,c]));
    shelf.verify(index);
    if(view.open && quick){
      browse=browse.filter(c=>same(c,index.get(c.id)));
      if(!same(quick,index.get(quick.id))) view.close();
      else {
        quick=index.get(quick.id);
        renderQuickInfo();
      }
    }
    paint();
  }
  window.addEventListener('librarychange',changed);
  window.addEventListener('languagechange',()=>{rail(state.contains('rail'));paint();});
  const viewKey='clip-archive.saved-views.v1';
  let views=[];
  function readViews(){
    try{
      const data=JSON.parse(localStorage.getItem(viewKey)||'[]');
      views=Array.isArray(data)?data.slice(0,20).map(cleanView).filter(Boolean):[];
    }catch{views=[];}
    $('viewShelf').hidden=!views.length;
    $('viewShelf').querySelector('small').textContent=views.length;
  }
  function writeViews(next){
    try{localStorage.setItem(viewKey,JSON.stringify(next));}
    catch{toast(t('无法保存筛选，请检查本地存储。','Cannot save filters. Check local storage.'));return false;}
    readViews();return true;
  }
  function useView(v){
    $('viewDialog').close();
    clearTimeout(searchDelay);
    navigate(v.section);
    $('query').value=v.query;
    $('sort').value=v.sort;
    $('game').value=v.fields.game;
    choices();
    for(const k of allCriteria){
      const control=$(k), value=v.fields[k]||'';
      if(control.disabled)continue;
      if(value && ![...control.options].some(o=>o.value===value))control.add(new Option(value,value));
      control.value=value;
    }
    for(const tag of v.tags)selectedTags.add(tag);
    $('filters').hidden=false;
    refreshView();
  }
  function listViews(){
    const list=$('viewList');
    list.replaceChildren();
    for(const v of views){
      const row=document.createElement('div'),open=document.createElement('button'),remove=document.createElement('button');
      row.className='row';
      open.className='view-item';
      const title=document.createElement('b'),detail=document.createElement('small');
      title.textContent=v.name;
      const labels=Object.entries(v.fields).filter(([,x])=>x && x!==v.section).map(([k,x])=>
        [...$(k).options].find(o=>o.value===x)?.textContent||x);
      detail.textContent=[t(sections[v.section]),v.query,...labels,...v.tags].filter(Boolean).join(' · ');
      open.append(title,detail);open.onclick=()=>useView(v);
      remove.className='square';remove.innerHTML=icon('x');
      remove.setAttribute('aria-label',t('移除筛选 ','Remove filter ')+v.name);
      remove.title=remove.getAttribute('aria-label');
      remove.onclick=()=>{
        readViews();
        if(writeViews(views.filter(item=>item.name!==v.name))){
          listViews();
          if(!views.length && $('viewForm').hidden)$('viewDialog').close();
        }
      };
      row.append(open,remove);list.append(row);
    }
  }
  function openViews(save){
    if(save && insightIds){toast(t('请先清除数据中心的临时范围。','Clear the temporary Insights selection first.'));return;}
    readViews();listViews();$('viewForm').hidden=!save;
    $('viewName').value='';
    $('viewDialog').showModal();
    if(save)$('viewName').focus();
  }
  $('saveView').onclick=()=>openViews(true);
  $('viewShelf').onclick=()=>openViews(false);
  $('viewForm').onsubmit=e=>{
    e.preventDefault();
    const v=cleanView({name:$('viewName').value,section,query:$('query').value.trim(),sort:$('sort').value,
      tags:[...selectedTags],fields:Object.fromEntries(allCriteria.map(k=>[k,$(k).value]))});
    if(!v)return toast(t('请填写名称并缩短搜索条件。','Enter a name and shorten the filters.'));
    readViews();
    if(views.length>=20)return toast(t('最多保存 20 组筛选。','You can save up to 20 filters.'));
    if(views.some(item=>item.name===v.name))return toast(t('该名称已存在。','That name is already used.'));
    if(writeViews([v,...views])){
      $('viewDialog').close();toast(t('筛选已保存','Filters saved'));
    }
  };
  window.addEventListener('storage',event=>{
    if(event.key===viewKey || event.key===null){
      readViews();
      if($('viewDialog').open)listViews();
    }
  });
  readViews();
  window.clipDesktop={paint,paintRows,sync:changed};
  changed();
  activity(lastStatus);
})();
