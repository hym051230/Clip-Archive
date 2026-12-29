'use strict';

(() => {
  let key=null, image=null;
  const p=(z,e)=>document.documentElement.lang==='en'?e:z;
  function paint(ctx,token,w,h){
    if(!token||key!==token||!image?.naturalWidth)return false;
    const s=Math.max(w/image.naturalWidth,h/image.naturalHeight);
    const x=image.naturalWidth*s,y=image.naturalHeight*s;
    ctx.drawImage(image,(w-x)/2,(h-y)/2,x,y);
    return true;
  }
  function jpeg(canvas) {
    for(const q of [.92,.8,.65,.5]) {
      const raw=canvas.toDataURL('image/jpeg',q).split(',')[1];
      if(raw?.length<980000)return raw;
    }
    throw Error(p('图片过大。','Picture too large.'));
  }
  const dialog=document.createElement('dialog');
  dialog.id='studioExtras';
  dialog.setAttribute('aria-labelledby','extraTitle');
  document.body.append(dialog);
  const show=(title,html)=>{
    dialog.innerHTML=`<div class="dialog-head"><b id="extraTitle">${title}</b><button id="extraClose" class="square" aria-label="${p('关闭','Close')}">${icon('x')}</button></div>
      <div class="extras-body">${html}<small role="status" id="extraNote"></small></div>`;
    $('extraClose').onclick=()=>dialog.close();dialog.showModal();
  };
  function cover(model) {
    const {parts,lookup,head}=model();
    if(!parts.length)return;
    const sets=new Map(),candidates=[],chapters=[];
    let total=0;
    for(const part of parts){
      const clip=lookup(part.id),raw=part.killMarks;
      if(raw)sets.set(part.id,raw);
      const marks=(sets.get(part.id)||[]).filter(t=>part.start<=t&&t<part.end);
      const count=marks.length;
      total+=count;
      const g=clip.game==='apex'?'Apex Legends':'R6 Siege';
      const detail=[g,clip.character,count&&count+'K'].filter(Boolean).join(' · ');
      chapters.push(time(Math.floor(part.offset))+'  '+detail);
      const at=marks.at(-1)??(part.end+part.start)/2;
      candidates.push({detail,g,id:part.id,at:Math.max(part.start,at-.2),rank:count*100+(clip.rating||0)});
      if(head>=part.offset&&head<part.offset+part.frames/60)
        candidates.push({detail,g,id:part.id,at:Math.min(part.end-.01,part.start+(head-part.offset)*part.speed),rank:1e6});
    }
    const games=[...new Set(candidates.map(c=>c.g))];
    candidates.sort((x,y)=>y.rank-x.rank);
    const choices=candidates.filter((v,i,a)=>i===a.findIndex(x=>x.id===v.id&&Math.abs(x.at-v.at)<.12)).slice(0,5);
    show(p('封面与投稿','Cover & publishing'),`<div class="cover-layout"><div>
      <canvas id="studioArt" width="1600" height="900"></canvas><div id="coverPicks"></div>
      <small>${p('先选视频帧，再调整标题。保存在导出文件夹，不会自动投稿。','Pick a frame and edit the title. Saves locally in Exports. Nothing is posted.')}</small>
      </div><div class="cover-meta"><label>${p('视频标题','Video title')}<input id="coverTitle" maxlength="70"></label>
      <label>${p('个人署名','Byline')}<input id="coverAuthor" maxlength="36"></label>
      <div class="row"><select aria-label="${p('模板','Template')}" id="coverStyle"><option>Mint</option><option>Ember</option><option>Ice</option></select>
      <select aria-label="${p('字体','Font')}" id="coverFont"><option>Segoe UI</option><option>Microsoft YaHei UI</option><option>Georgia</option><option>Arial Black</option></select></div>
      <label>${p('简介、标签与章节','Description, tags & chapters')}<textarea id="coverDesc" rows="6" maxlength="12000"></textarea></label>
      <div class="row"><button class="subtle" id="coverTemplate">${p('记住模板','Save style')}</button>
      <button class="solid" id="coverWrite" disabled>${p('保存封面和文案','Save JPG + TXT')}</button></div>
      </div></div>`);
    const canvas=$('studioArt'),ctx=canvas.getContext('2d'),save=$('coverWrite'),note=$('extraNote');
    const title=$('coverTitle'),author=$('coverAuthor'),desc=$('coverDesc'),font=$('coverFont'),style=$('coverStyle');
    const gamesLabel=games.join(' × ');
    title.value=gamesLabel+p('｜高光时刻',' · Highlights');
    desc.value=[gamesLabel+' · '+segmentLabel(parts.length)+' · '+total+p(' 次击杀画面',' kill moments'),games.map(g=>'#'+g.replaceAll(' ','')).join(' '),'',...chapters].join('\n');
    try{
      const stored=JSON.parse(localStorage.getItem('ca.art.style')||'{}');
      if(typeof stored.author==='string')author.value=stored.author.slice(0,36);
      if(Number.isInteger(stored.font)&&font.options[stored.font])font.selectedIndex=stored.font;
      if(Number.isInteger(stored.style)&&style.options[stored.style])style.selectedIndex=stored.style;
    }catch{}
    let selected, active=-1;
    function draw(){
      if(!selected?.naturalWidth)return;
      const accent=['#63f3c0','#ff9068','#88c6ff'][style.selectedIndex];
      const factor=Math.max(1600/selected.naturalWidth,900/selected.naturalHeight);
      const w=selected.naturalWidth*factor,h=selected.naturalHeight*factor;
      ctx.drawImage(selected,(1600-w)/2,(900-h)/2,w,h);
      const grad=ctx.createLinearGradient(0,255,0,900);
      grad.addColorStop(0,'rgba(5,10,18,0)');grad.addColorStop(1,'rgba(5,10,18,.96)');
      ctx.fillStyle=grad;ctx.fillRect(0,0,1600,900);
      ctx.fillStyle=accent;ctx.fillRect(76,567,104,9);
      ctx.font='800 34px "Segoe UI", sans-serif';ctx.fillText(choices[active].detail.toUpperCase(),76,636);
      const line=title.value.trim()||gamesLabel;
      ctx.font=`900 92px "${font.value}", sans-serif`;
      const size=Math.min(92,92*1448/Math.max(1,ctx.measureText(line).width));
      ctx.fillStyle='white';ctx.font=`900 ${size}px "${font.value}", sans-serif`;
      ctx.fillText(line,72,752,1448);
      ctx.font=`600 35px "${font.value}", sans-serif`;
      ctx.fillText(author.value.trim(),76,834,1100);
      ctx.textAlign='right';ctx.fillStyle=accent;ctx.fillText(total+'K',1524,834);ctx.textAlign='left';
      save.disabled=false;
    }
    for(const node of [title,author,style,font])node.oninput=draw;
    $('coverTemplate').onclick=()=>{
      localStorage.setItem('ca.art.style',JSON.stringify({author:author.value,font:font.selectedIndex,style:style.selectedIndex}));
      note.textContent=p('已在本机保存署名、字体和配色。','Byline, font and colors saved locally.');
    };
    choices.forEach(({id,at},i)=>{
      const btn=document.createElement('button'),img=document.createElement('img');
      img.alt=seconds(at);btn.title=seconds(at);btn.append(img);
      $('coverPicks').append(btn);
      btn.onclick=()=>{
        for(const b of btn.parentNode.children)b.setAttribute('aria-pressed',String(b===btn));
        active=i;selected=img;save.disabled=true;
        ctx.clearRect(0,0,1600,900);note.textContent='';draw();
      };
      img.onload=()=>{if(active===i)draw();};
      img.onerror=()=>{if(active===i)note.textContent=p('无法读取该画面，请换一帧。','Frame unavailable. Try another.');};
      img.src='/frame/'+encodeURIComponent(id)+'?t='+at.toFixed(5)+'&large=1';
      if(!i)btn.click();
    });
    save.onclick=async()=>{
      save.disabled=true;
      try{
        const result=await api('studio-cover',{jpeg:jpeg(canvas),copy:title.value+'\n'+author.value+'\n\n'+desc.value});
        note.textContent=p('已写入导出文件夹 · ','Saved to Exports · ')+result.file;
      }catch(e){note.textContent=e.message;}
      finally{save.disabled=false;}
    };
  }
  function mount({model,draw,replan,enqueue,restore}){
    const host=$('mixFraming');
    const make=(id,cls)=>{const b=document.createElement('button');b.id=id;b.className=cls;return b;};
    const q=make('mixJobs','outline'),art=make('mixCover','outline');
    art.onclick=()=>cover(model);
    $('mixRender').before(q);$('mixVisuals').append(art);
    let state={items:[],recent:[]}, job={}, mode='balanced', blocked=true;
    try{const v=localStorage.getItem('ca.export.mode');if(['fast','quiet'].includes(v))mode=v;}catch{}
    function caption(){q.textContent=p('导出队列','Queue')+(state.items.length?' · '+state.items.length:'');}
    function layout(){
      caption();art.textContent=p('封面与投稿文案','Cover & publishing kit');
      host.innerHTML=`<div id="bgTools" hidden>
        <input type="file" accept="image/png,image/jpeg,image/webp" id="bgFile" hidden>
        <button class="outline" id="pickImage">${p('选择本地背景','Choose picture')}</button>
        <button class="outline" id="bgMint" aria-label="Mint"></button><button class="outline" id="bgFire" aria-label="Ember"></button>
        </div><p id="fitHelp"></p>
        <label>${p('渲染负载','Render load')}<select id="renderMode"><option value="quiet">${p('静音 · 限速','Quiet · paced')}</option>
        <option value="balanced">${p('均衡','Balanced')}</option><option value="fast">${p('性能','Performance')}</option></select></label>
        <button id="versionPicker" class="subtle" hidden>${p('恢复历史版本','Restore a version')}</button>`;
      $('renderMode').value=mode;
      $('renderMode').onchange=e=>{mode=e.target.value;try{localStorage.setItem('ca.export.mode',mode);}catch{}};
      $('versionPicker').onclick=async()=>{
        const {id,revision}=model().project;
        try{
          const list=await api('auto-project',{action:'versions',id,revision});
          show(p('工程历史','Version history'),`<p>${p('保留最近 8 次修改。恢复后会另存为新版本，配乐需重新选择。','Up to eight previous edits. Restoring creates a new revision. Reconnect local music.')}</p><div id="versionList"></div>`);
          if(!list.length)$('extraNote').textContent=p('还没有历史版本。','No earlier versions.');
          for(const row of list){
            const b=make('revision'+row.revision,'outline');
            b.textContent='V'+row.revision+' · '+new Date(row.updated*1000).toLocaleString()+' · '+segmentLabel(row.parts)+' · '+time(row.duration);
            b.onclick=async()=>{try{b.disabled=true;await restore(row.revision);dialog.close();}catch(e){b.disabled=false;$('extraNote').textContent=e.message;}};
            $('versionList').append(b);
          }
        }catch(e){toast(e.message);}
      };
      async function background(bitmap,theme){
        const c=document.createElement('canvas'),ctx=c.getContext('2d');
        if(bitmap){
          const s=Math.min(1,1600/Math.max(bitmap.width,bitmap.height));
          c.width=Math.max(1,Math.round(s*bitmap.width));c.height=Math.max(1,Math.round(s*bitmap.height));
          ctx.drawImage(bitmap,0,0,c.width,c.height);bitmap.close();
        }else{
          c.width=1280;c.height=720;
          const g=ctx.createLinearGradient(0,0,1280,720);
          g.addColorStop(0,theme);g.addColorStop(.5,'#090e18');g.addColorStop(1,theme);
          ctx.fillStyle=g;ctx.fillRect(0,0,1280,720);
          ctx.fillStyle='#ffffff12';ctx.transform(1,0,-.45,1,0,0);
          for(let i=0;i<1800;i+=38)ctx.fillRect(i,0,6,720);
        }
        const res=await api('studio-background',{jpeg:jpeg(c)});
        setKey(res.key);$('mixFit').value='image';sync();replan();
      }
      $('bgMint').onclick=()=>background(null,'#167d72').catch(handle);
      $('bgFire').onclick=()=>background(null,'#ae3c35').catch(handle);
      $('pickImage').onclick=()=>$('bgFile').click();
      $('bgFile').onchange=async e=>{
        const file=e.target.files?.[0];e.target.value='';
        if(!file)return;
        try{
          if(file.size>32*1024*1024||!/^image\/(jpeg|png|webp)$/.test(file.type))throw Error();
          await background(await createImageBitmap(file));
        }catch{toast(p('请选择小于 32 MB 的 JPG、PNG 或 WebP。','Select a JPG, PNG or WebP under 32 MB.'));}
      };
    }
    function sync(){
      const fit=$('mixFit').value;
      $('bgTools').hidden=fit!=='image';
      $('versionPicker').hidden=!model().project;
      $('fitHelp').textContent=fit==='image'?key?p('背景保存在本机，仅填充画面两侧或上下。','Saved locally. Fills empty areas only.'):p('请选择背景图片。','Choose a background image.'):
        fit==='hud'?p('竖屏保留上下 HUD，中央跟随准星附近的动作。请用合成预览核对跟随效果。','Vertical output keeps both HUD rails. Render a preview to check motion near the reticle.'):
        fit==='stretch'?p('4:3 会拉伸至目标画幅，保留四角。','Stretches 4:3 to fill the frame and keeps all corners.'):
        fit==='cover'?p('居中裁剪可能切掉 HUD。','Center cropping may hide the HUD.'):'';
    }
    function setKey(next){
      key=/^[a-f0-9]{64}$/.test(next)?next:null;image=null;
      if(key){image=new Image();image.onload=draw;image.src='/studio-bg/'+key;}
    }
    function jobs(){
      const list=$('renderList');
      if(!list)return;
      list.replaceChildren();
      const line=(text,action)=>{
        const row=document.createElement('div'),title=document.createElement('span');
        row.className='row';title.textContent=text;row.append(title);
        if(action){
          const b=document.createElement('button');b.textContent=p('移除','Remove');b.className='subtle';
          b.onclick=action;row.append(b);
        }
        list.append(row);
      };
      if(job.state==='running')line(p('正在导出','Rendering')+' · '+job.title+' · '+Math.round(100*job.progress)+'%'+(job.eta?' · ~'+time(job.eta):''));
      for(const row of state.items)line(p('等待','Waiting')+' · '+row.title+' · '+segmentLabel(row.parts),async()=>{
        try{state=await api('studio-queue',{action:'remove',id:row.id});caption();jobs();}catch(e){$('extraNote').textContent=e.message;}
      });
      for(const row of state.recent)line((row.failed?p('失败','Failed'):p('完成','Done'))+' · '+(row.file||row.title)+(row.error?' · '+t(row.error):''));
      if(!list.children.length)line(p('暂无任务','No tasks yet'));
    }
    q.onclick=()=>{
      show(p('导出队列','Export queue'),`<p>${p('本次运行最多等待 12 个工程，逐一导出。退出应用会清空等待项。长合集再次导出时复用已完成的分段。','Queue up to 12 projects this session. Closing the app clears waiting items. Retrying long exports reuses completed blocks.')}</p>
        <div id="renderList"></div><button id="renderAdd" class="solid">${p('当前工程加入队列','Queue current project')}</button>`);
      $('renderAdd').disabled=blocked;
      $('renderAdd').onclick=()=>{dialog.close();enqueue();};
      jobs();
    };
    window.addEventListener('archivestatus',e=>{
      if(e.detail.renderQueue)state=e.detail.renderQueue;job=e.detail.job||{};
      caption();if(dialog.open)jobs();
    });
    layout();window.addEventListener('languagechange',layout);
    $('mixFit').addEventListener('change',sync);
    return {sync,key:()=>key,restore:next=>{setKey(next);sync();},performance:()=>mode,
      lock:no=>{blocked=no;art.disabled=no;},queued:value=>{state=value;caption();q.click();}};
  }
  window.StudioPlus={mount,paint};
})();
