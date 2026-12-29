'use strict';

// Review only a frozen subset of library ids and file stamps. File paths are
// shown to the user, never sent back as input to a filesystem operation.
(()=>{
  const limit=500;
  function itemsFor(rows){
    const found=new Map();
    for(const row of rows){
      const {id,size,mtime}=row||{};
      if(typeof id!=='string'||!/^[a-f0-9]{24}$/.test(id)||!Number.isSafeInteger(size)||size<1||!Number.isFinite(mtime))continue;
      if(!found.has(id))found.set(id,{id,size,mtime});
    }
    return [...found.values()];
  }

  function review(items,reply,large=false){
    const known=new Map(items.map(item=>[item.id,item]));
    if(!items.length||items.length>limit||!reply||typeof reply.token!=='string'||!reply.token||
        !Number.isFinite(reply.expires)||!Array.isArray(reply.rows)||reply.rows.length!==items.length)return null;
    for(const r of reply.rows){
      const source=known.get(r?.id);
      if(!source||typeof r.reason!=='string'||typeof r.favorite!=='boolean'||typeof r.used!=='boolean'||
        (!r.reason&&(typeof r.path!=='string'||!r.path||source.size!==r.size)))return null;
      known.delete(r.id);
    }
    const rows=reply.rows;
    const ordinary=r=>!r.reason&&!r.favorite&&!r.used;
    const picked=new Set(!large&&rows.length<10?rows.filter(ordinary).map(r=>r.id):[]);
    let visible=rows, favorites=false, used=false;
    const allowed=r=>!r.reason&&(!r.favorite||favorites)&&(!r.used||used);
    function prune(){
      const keep=new Set(visible.filter(allowed).map(r=>r.id));
      for(const id of picked)if(!keep.has(id))picked.delete(id);
    }
    return {
      get visible(){return visible;},
      get selected(){return visible.filter(r=>picked.has(r.id)&&allowed(r));},
      allowed,
      has:id=>picked.has(id),
      select(id,yes){
        const row=visible.find(r=>r.id===id);
        if(yes&&row&&allowed(row))picked.add(id);else picked.delete(id);
      },
      // Even after unlocking, protected originals require a deliberate click.
      all(){for(const r of visible)if(ordinary(r))picked.add(r.id);},
      clear(){picked.clear();},
      filter(query){
        const terms=query.toLowerCase().trim().split(/\s+/);
        visible=rows.filter(r=>terms.every(term=>(r.title+' '+r.path).toLowerCase().includes(term)));
        prune();
      },
      unlock(f,u){favorites=f===true;used=u===true;prune();},
      summary(){
        const selected=this.selected;
        const count=selected.length, bytes=selected.reduce((n,r)=>n+r.size,0);
        const includeFavorites=selected.some(r=>r.favorite),includeUsed=selected.some(r=>r.used);
        return {count,bytes,includeFavorites,includeUsed,typeCount:count>=10||includeFavorites||includeUsed};
      },
      request(countText,acknowledged,now=Date.now()/1000){
        const {count,includeFavorites,includeUsed,typeCount}=this.summary();
        if(count===0||now>=reply.expires)return null;
        if(typeCount?countText!==String(count):acknowledged!==true)return null;
        return {token:reply.token,ids:this.selected.map(r=>r.id),includeFavorites,includeUsed};
      }
    };
  }
  if(typeof module==='object'){module.exports={itemsFor,review};return;}

  const why=code=>({
    changed:t('文件已更改或缺失','Changed or missing'),
    unsafe:t('不支持的位置或链接','Unsupported location or link'),
    recycle:t('回收站不可用','Recycle Bin unavailable'),
    favorite:t('收藏保护','Favorite protected'),
    used:t('作品引用保护','Used in Auto Edit')
  })[code]||t('无法处理','Unavailable');
  const message=error=>{
    const raw=error?.message||'';
    if(raw==='请选择 1 至 500 条不同的原始录像。')return t(raw,'Select 1–500 distinct originals.');
    if(raw==='确认已过期或选择已变更，请重新检查。')return t(raw,'Review expired or selection changed. Review again.');
    return error instanceof TypeError?t('连接中断，请重新扫描确认文件状态。','Connection interrupted. Rescan to verify file status.'):raw;
  };
  const pretty=bytes=>bytes>=1e6?size(bytes):bytes>=1e3?(bytes/1e3).toFixed(1)+' KB':bytes+' B';
  const total=(n,bytes)=>t(num(n)+' 条',num(n)+(n===1?' file':' files'))+' · '+pretty(bytes);
  const expired=()=>t('确认已过期，请重新检查。','This review expired. Review again.');
  window.reviewRemoval=async rows=>{
    if(document.getElementById('removalReview'))return;
    const scope=itemsFor(rows);
    if(!scope.length)return toast(t('没有可检查的录像。','No recordings to review.'));
    const dialog=document.createElement('dialog');
    dialog.id='removalReview';dialog.setAttribute('aria-labelledby','rmTitle');
    dialog.setAttribute('aria-describedby','rmWarning');
    dialog.innerHTML='<div class="dialog-head"><b id="rmTitle"></b>'+
      '<button id="rmClose" class="square" aria-label="'+t('关闭','Close')+'">'+icon('x')+'</button></div>'+
      '<div id="rmMain"><div id="rmPanel"><p id="rmWarning"></p><div id="rmOptions"></div></div>'+
      '<div id="rmList" tabindex="0"></div></div><div id="rmActions"></div>';
    document.body.append(dialog);
    const title=$('rmTitle'), warning=$('rmWarning'), controls=$('rmOptions'), list=$('rmList'), actions=$('rmActions');
    let model,batch=0,pending=false,confirming=false,reply;
    const end=()=>{if(!pending)dialog.close();};
    dialog.onclose=()=>{
      const note=dialog.querySelector('#message');
      if(note)document.body.append(note);
      dialog.remove();
    };
    dialog.oncancel=e=>{if(pending)e.preventDefault();};
    $('rmClose').onclick=end;
    dialog.showModal();

    function footer(extra='',cancel=t('取消','Cancel')){
      actions.innerHTML='<span id="rmTotal" role="status"></span><button class="outline" id="rmCancel">'+cancel+'</button>'+extra;
      $('rmCancel').onclick=end;
    }
    function finish(note,details=''){
      title.textContent=t('原片处理结果','Original files');
      warning.textContent=note;controls.replaceChildren();
      list.textContent=details;
      footer('',t('关闭','Close'));
      $('rmCancel').focus();
    }
    function update(){
      const {count,bytes}=model.summary();
      $('rmTotal').textContent=t('已选 ','Selected ')+total(count,bytes);
      $('rmApprove').disabled=count===0;
      $('rmShown').textContent=t('显示 ','Showing ')+num(model.visible.length)+' / '+num(reply.rows.length);
    }
    function draw(){
      const rows=confirming?model.selected:model.visible;
      list.innerHTML=rows.map(r=>{
        const notes=[r.favorite?t('收藏','Favorite'):'',r.used?t('作品引用','In Auto Edit'):'',r.reason?why(r.reason):''].filter(Boolean);
        const title=esc(r.title||t('录像','Recording'));
        return '<div class="rm-file" '+(r.reason?'data-blocked':'')+'>'+
          (confirming?'': '<input type="checkbox" data-id="'+r.id+'" aria-label="'+title+'" '+
            (model.allowed(r)?'':'disabled ')+(model.has(r.id)?'checked':'')+'>')+
          '<div><strong>'+title+'</strong>'+(notes.length?'<em>'+esc(notes.join(' · '))+'</em>':'')+
          '<small>'+esc(r.path)+'</small></div><span>'+pretty(r.size)+'</span></div>';
      }).join('')||'<p>'+t('没有匹配的录像。','No matching files.')+'</p>';
      list.scrollTop=0;
      if(!confirming)update();
    }
    list.onchange=e=>{
      if(confirming||!e.target.dataset.id)return;
      model.select(e.target.dataset.id,e.target.checked);
      update();
    };
    function choose(){
      confirming=false;
      title.textContent=t('删除原始录像','Remove original recordings');
      warning.textContent=t('选中的原片将移入 Windows 回收站，也会影响 Medal、Outplayed 或 NVIDIA 中的播放。请先保存并关闭其他窗口的编辑。','Selected originals will move to the Windows Recycle Bin. Recorder apps may lose playback. Save edits and close other editors first.');
      const f=reply.rows.filter(r=>r.favorite).length,u=reply.rows.filter(r=>r.used).length;
      const start=batch*limit;
      controls.innerHTML=(scope.length<=limit?'':'<div class="rm-batch"><strong>'+
        t('当前仅审核 ','Reviewing only ')+num(start+1)+'–'+num(start+reply.rows.length)+' / '+num(scope.length)+'</strong>'+
        '<span>'+t('切换批次将重置勾选。','Changing batches resets selection.')+'</span>'+
        '<button class="subtle" id="rmPrev">'+t('上一批','Previous')+'</button>'+
        '<button class="subtle" id="rmNext">'+t('下一批','Next')+'</button></div>')+
        '<div class="rm-tools"><input id="rmSearch" type="search" autocomplete="off" placeholder="'+
        t('查找名称或路径，隐藏项会取消勾选','Search files or paths. Hidden files are deselected.')+'">'+
        '<span id="rmShown"></span><button class="subtle" id="rmAll">'+t('全选普通项','Select unprotected')+'</button>'+
        '<button class="subtle" id="rmNone">'+t('清空选择','Clear')+'</button></div>'+
        '<div class="rm-protect" '+(f||u?'':'hidden')+'><label '+(f?'':'hidden')+'><input type="checkbox" id="rmFav">'+
        t('允许选择收藏','Unlock favorites')+' ('+f+')</label><label '+(u?'':'hidden')+'><input type="checkbox" id="rmUsed">'+
        t('允许选择作品原片','Unlock project sources')+' ('+u+')</label>'+
        '<span>'+t('解锁后仍需逐条勾选。','Check unlocked files one at a time.')+'</span></div>';
      footer('<button class="outline" id="rmApprove">'+t('核对已选原片','Review selected')+'</button>');
      if(scope.length>limit){
        $('rmPrev').disabled=batch===0;$('rmNext').disabled=start+limit>=scope.length;
        $('rmPrev').onclick=()=>load(batch-1);$('rmNext').onclick=()=>load(batch+1);
      }
      $('rmSearch').setAttribute('aria-label',$('rmSearch').placeholder);
      $('rmSearch').value=model.query||'';
      $('rmSearch').oninput=e=>{model.query=e.target.value;model.filter(model.query);draw();};
      $('rmFav').checked=!!model.fav;$('rmUsed').checked=!!model.used;
      $('rmFav').onchange=$('rmUsed').onchange=()=>{
        model.fav=$('rmFav').checked;model.used=$('rmUsed').checked;
        model.unlock(model.fav,model.used);draw();
      };
      $('rmAll').onclick=()=>{model.all();draw();};
      $('rmNone').onclick=()=>{model.clear();draw();};
      $('rmApprove').onclick=confirm;
      draw();
    }
    function confirm(){
      const {count,bytes,typeCount,includeUsed,includeFavorites}=model.summary();
      if(!count)return;
      confirming=true;
      title.textContent=t('确认移入回收站','Confirm move to Recycle Bin');
      warning.textContent=t('这会移走原始文件。剪辑草稿和作品可能无法继续编辑。已导出的成片会保留。','This moves the original files. Drafts and projects may no longer be editable. Existing exports stay in place.');
      const cautions=[includeFavorites?t('包含收藏','Includes favorites'):'',
        includeUsed?t('包含自动剪辑作品原片','Includes Auto Edit sources'):''].filter(Boolean);
      controls.innerHTML=(cautions.length?'<strong class="rm-alert">'+cautions.join(' · ')+'</strong>':'')+
        (typeCount?'<label class="rm-confirm">'+t('输入 '+count+' 确认原片数量','Type '+count+' to confirm the file count')+
          '<input id="rmCountConfirm" inputmode="numeric" autocomplete="off" maxlength="3"></label>':
          '<label class="rm-confirm"><input id="rmAcknowledge" type="checkbox">'+
          t('已核对文件路径，确认移走原片','I checked the paths and want to remove these originals')+'</label>');
      footer('<button id="rmBack" class="outline">'+t('返回','Back')+'</button>'+
        '<button class="solid" id="rmApply" disabled>'+t('移入回收站','Move to Recycle Bin')+'</button>');
      $('rmTotal').textContent=total(count,bytes);
      $('rmBack').onclick=choose;
      const check=$(typeCount?'rmCountConfirm':'rmAcknowledge'),apply=$('rmApply');
      draw();
      const body=()=>model.request(check.value,check.checked);
      function recheck(){
        apply.disabled=check.disabled=true;
        warning.textContent=expired();
        $('rmBack').textContent=t('重新检查','Review again');
        $('rmBack').onclick=()=>load(batch,model.selected.map(r=>r.id));
      }
      check.oninput=check.onchange=()=>{
        apply.disabled=!body();
        if(Date.now()/1000>=reply.expires)recheck();
      };
      apply.onclick=async()=>{
        if(pending||!confirming||!dialog.open)return;
        const request=body();
        if(!request){if(Date.now()/1000>=reply.expires)recheck();return;}
        // Disable every exit and the action itself before the first await.
        pending=true;
        for(const c of dialog.querySelectorAll('input,button'))c.disabled=true;
        $('rmTotal').textContent=t('正在移入回收站…','Moving to Recycle Bin…');
        let result,note,details;
        try{
          result=await api('removal-apply',request);
          note=t('已移入回收站 '+num(result.changed)+' 条，跳过 '+num(result.skipped)+' 条。',
            num(result.changed)+' moved to Recycle Bin, '+num(result.skipped)+' skipped.');
          details=Object.entries(result.reasons||{}).map(([code,n])=>why(code)+' × '+num(n)).join(' · ');
        }catch(error){
          note=message(error);
          details=t('请重新检查文件状态后再操作。','Check file status before trying again.');
        }
        try{
          await window.reloadManagedLibrary();
        }catch{details+=' '+t('列表更新失败，请重新扫描。','Library refresh failed. Please rescan.');}
        if(result){
          try{await window.removalApplied?.(result);}
          catch{details+=' '+t('请刷新当前页面。','Refresh this view.');}
        }
        pending=false;
        $('rmClose').disabled=false;
        if(!details&&!result?.skipped)dialog.close();
        else finish(note,details);
        toast(note);
      };
      if(Date.now()/1000>=reply.expires)recheck();
      else check.focus();
    }
    async function load(page,previous=null){
      batch=page;
      const items=scope.slice(batch*limit,(batch+1)*limit);
      title.textContent=t('检查原始录像','Checking original recordings');
      warning.textContent=t('正在核对文件位置与保护状态…','Checking paths and protection…');
      controls.replaceChildren();list.replaceChildren();footer();
      try{
        reply=await api('removal-review',{items});
        if(!dialog.open)return;
        model=review(items,reply,scope.length>=10);
        if(!model)return finish(t('文件清单不一致，请重新扫描。','File list mismatch. Please rescan.'));
        if(previous){
          model.clear();
          for(const id of previous)model.select(id,true);
        }
        choose();
      }catch(error){if(dialog.open)finish(message(error));}
    }
    await load(0);
  };
})();
