'use strict';
// The stage shares the decoded pixel coordinates of the HUD readers. No export
// crop, cover scaling or page zoom is baked into the saved fractions.
(() => {
  const dialog=document.createElement('dialog');
  dialog.id='hudStudio';
  dialog.setAttribute('aria-labelledby','hudTitle');
  document.body.append(dialog);
  const labels={
    portrait:['本人头像 / 干员','Player portrait'], health:['血量与护盾','Health & shields'],
    minimap:['小地图','Minimap'], rank:['段位徽章','Rank badge'], counter:['击杀计数栏','Kill counter'],
    damage:['累计伤害','Damage number'], weapon:['武器与弹量','Weapon & ammo'],
    feed:['破甲与击杀提示','Combat feed'], team:['双方阵容','Team lineup'],
    compass:['罗盘上方房间名','Room caption'], reward:['击杀与得分列表','Kill rewards'],
    score:['得分提示','Points'], round:['回合结果','Round banner']
  };
  let clip,stamp,info,regions,focus,chosen,original,drag,serial=0,busy=false;
  const name=k=>t(...labels[k]);
  const copy=v=>JSON.parse(JSON.stringify(v));
  const bounded=(v,a,b)=>Math.max(a,Math.min(v,b));
  const seconds=n=>Math.floor(n/60)+':'+String(Math.floor(n%60)).padStart(2,'0')+'.'+Math.floor(n*10)%10;
  function build(){
    dialog.innerHTML=`
      <div class="dialog-head">
        <b id="hudTitle">${t('HUD 校准','HUD calibration')}</b><span id="hudFacts"></span>
        <button id="hudExit" class="square" aria-label="${t('关闭','Close')}">${icon('x')}</button>
      </div>
      <div class="hud-body">
        <section class="hud-pane">
          <div class="hud-top">
            <select id="hudLayout" aria-label="${t('画面布局','HUD layout')}">
              <option value="auto">${t('自动定位','Detect layout')}</option>
              <option value="4:3">${t('4:3 原生 / 拉伸','4:3 native / stretched')}</option>
              <option value="16:9">16:9</option><option value="16:10">16:10</option><option value="21:9">21:9</option>
            </select>
            <button class="outline" id="hudUseLayout">${t('套用布局','Set layout')}</button>
            <button id="hudResetBox" class="subtle">${t('还原当前框','Reset box')}</button>
          </div>
          <div class="hud-view" id="hudView"><div id="hudBoard" tabindex="0" aria-label="${t('方向键移动，按住 Shift 缩放','Arrow keys to move. Shift and arrows to resize.')}">
            <img id="hudFrame" alt="" draggable="false"><div id="hudBoxes"></div>
          </div></div>
          <div class="hud-seek"><span id="hudTime"></span><input id="hudAt" type="range" min="0" step=".05"
            aria-label="${t('预览画面','Sample frame')}"><span id="hudLength"></span></div>
          <small>${t('拖动框或四角调整位置和大小。方向键微调，按住 Shift 调整宽高。','Drag a box or its corners. Use arrows to move by a pixel, Shift + arrows to resize.')}</small>
        </section>
        <section class="hud-side">
          <h4>${t('识别区域','Detection region')}</h4>
          <select id="hudRegion" aria-label="${t('识别区域','Detection region')}"></select>
          <div class="hud-lens"><canvas id="hudCrop" width="560" height="164"></canvas></div>
          <small id="hudDims"></small>
          <div class="hud-split"></div>
          <h4>${t('本地配置','Local profiles')}</h4>
          <div class="hud-profile"><select id="hudProfiles" aria-label="${t('选择配置','Select profile')}"></select>
            <button id="hudNew" class="outline">${t('新建','New')}</button></div>
          <input id="hudName" type="text" maxlength="48" aria-label="${t('配置名称','Profile name')}" placeholder="${t('配置名称','Profile name')}">
          <select id="hudScope" aria-label="${t('应用范围','Apply to')}">
            <option value="clip">${t('仅这条录像','Just this recording')}</option>
            <option value="format" id="hudGroup"></option>
          </select>
          <small>${t('按录像文件的宽高比匹配。同一画幅混有不同拉伸方式时，建议只应用到本片。','Matches file aspect ratios. For mixed stretch settings, apply to just this clip.')}</small>
          <div class="hud-links"><button id="hudAuto" class="subtle">${t('恢复自动定位','Restore automatic')}</button>
            <button id="hudDelete" class="subtle">${t('删除配置','Delete profile')}</button></div>
          <button id="hudInherit" class="subtle">${t('跟随同画幅配置','Use matching default')}</button>
        </section>
      </div>
      <div class="hud-bottom">
        <span id="hudNote" role="status"></span>
        <button class="outline" id="hudSave">${t('保存并应用','Save & apply')}</button>
        <button class="solid" id="hudRun">${t('保存并分析本片','Save & analyze clip')}</button>
      </div>`;
    $('hudExit').onclick=()=>dialog.close();
    $('hudRegion').onchange=()=>select($('hudRegion').value);
    $('hudProfiles').onchange=()=>loadProfile($('hudProfiles').value);
    $('hudNew').onclick=()=>{
      chosen=''; $('hudProfiles').value=''; $('hudName').value='';
      $('hudName').focus(); $('hudDelete').hidden=true;
    };
    $('hudResetBox').onclick=()=>{regions[focus]=[...original[focus]];draw();};
    $('hudUseLayout').onclick=()=>{
      regions=copy(info.presets[$('hudLayout').value]); draw();
      if(!chosen) $('hudName').value=defaultName();
    };
    $('hudAt').oninput=()=>{$('hudTime').textContent=seconds(Number($('hudAt').value));};
    $('hudAt').onchange=()=>{stamp=Number($('hudAt').value);load('load',true);};
    $('hudScope').onchange=scopeHint;
    $('hudSave').onclick=()=>load('save');
    $('hudRun').onclick=()=>load('save',false,true);
    $('hudDelete').onclick=()=>{
      if(chosen && confirm(t('删除这套配置并移除其所有关联？原录像不会改变。','Delete this profile and all its assignments? Recordings will stay intact.')))load('delete');
    };
    $('hudInherit').onclick=()=>load('inherit');
    $('hudAuto').onclick=()=>{
      if($('hudScope').value!=='format' || confirm(t('清除同游戏、同来源、同画幅的默认配置？','Clear the default for this game, recorder and file aspect ratio?')))load('reset');
    };
    const board=$('hudBoard');
    board.onpointerdown=e=>{
      if(busy || !info || e.button!==0) return;
      const box=e.target.closest('[data-region]');
      if(!box)return;
      e.preventDefault();
      const edge=e.target.dataset.edge || 'move';
      select(box.dataset.region);
      board.focus({preventScroll:true});
      const rect=board.getBoundingClientRect();
      drag={id:e.pointerId,edge,x:e.clientX,y:e.clientY,rect,start:[...regions[focus]]};
      board.setPointerCapture(e.pointerId);
    };
    board.onpointermove=e=>{
      if(!drag || drag.id!==e.pointerId)return;
      change(drag.start,drag.edge,(e.clientX-drag.x)/drag.rect.width,(e.clientY-drag.y)/drag.rect.height);
    };
    board.onpointerup=board.onlostpointercapture=board.onpointercancel=()=>{drag=null;};
    board.onkeydown=e=>{
      const v={ArrowLeft:[-1,0],ArrowRight:[1,0],ArrowUp:[0,-1],ArrowDown:[0,1]}[e.key];
      if(!v || busy || !info) return;
      e.preventDefault();
      change(regions[focus],e.shiftKey?'se':'move',v[0]/info.width,v[1]/info.height);
    };
    $('hudFrame').onload=()=>{sizeBoard();lens();};
    $('hudFrame').onerror=()=>notice(t('读取画面失败，请更换时间。','Frame unavailable. Try another time.'),true);
  }
  function change([l,u,r,b],edge,dx,dy){
    if(edge==='move'){
      dx=bounded(dx,-l,1-r); dy=bounded(dy,-u,1-b);
      l+=dx;r+=dx;u+=dy;b+=dy;
    }else{
      const x=Math.max(.004,4/info.width),y=Math.max(.005,4/info.height);
      if(edge.includes('w')) l=bounded(l+dx,0,r-x);
      if(edge.includes('e')) r=bounded(r+dx,l+x,1);
      if(edge.includes('n')) u=bounded(u+dy,0,b-y);
      if(edge.includes('s')) b=bounded(b+dy,u+y,1);
    }
    regions[focus]=[l,u,r,b].map(x=>bounded(x,0,1)); draw();
  }
  function sizeBoard(){
    if(!dialog.open || !info)return;
    const view=$('hudView'),scale=Math.min(view.clientWidth/info.width, view.clientHeight/info.height);
    Object.assign($('hudBoard').style,{width:info.width*scale+'px',height:info.height*scale+'px'});
  }
  function lens(){
    if(!info || !regions?.[focus])return;
    const frame=$('hudFrame'),canvas=$('hudCrop'),ctx=canvas.getContext('2d');
    const [x,y,x1,y1]=regions[focus];
    $('hudDims').textContent=Math.round((x1-x)*info.width)+' × '+Math.round((y1-y)*info.height)+' px    ·    X '+Math.round(x*info.width)+'   Y '+Math.round(y*info.height);
    ctx.clearRect(0,0,canvas.width,canvas.height);
    if(!frame.complete || !frame.naturalWidth)return;
    const w=frame.naturalWidth,h=frame.naturalHeight,sw=w*(x1-x),sh=h*(y1-y);
    const k=Math.min(540/sw,148/sh);
    ctx.imageSmoothingEnabled=false;
    ctx.drawImage(frame,w*x,h*y,sw,sh,(560-sw*k)/2,(164-sh*k)/2,sw*k,sh*k);
  }
  function select(key){
    focus=key;
    $('hudRegion').value=key;
    draw();
  }
  function draw(){
    const layer=$('hudBoxes');
    for(const [key,box] of Object.entries(regions)){
      let el=layer.querySelector('[data-region="'+key+'"]');
      if(!el){
        el=document.createElement('div'); el.dataset.region=key; el.title=name(key);
        for(const dir of ['nw','ne','sw','se']){
          const handle=document.createElement('i');handle.dataset.edge=dir;el.append(handle);
        }
        layer.append(el);
      }
      el.classList.toggle('selected',key===focus);
      Object.assign(el.style,{left:box[0]*100+'%',top:box[1]*100+'%',width:(box[2]-box[0])*100+'%',height:(box[3]-box[1])*100+'%'});
    }
    lens();
  }
  function notice(msg,error=false){
    $('hudNote').textContent=msg; $('hudNote').classList.toggle('error',error);
  }
  function scopeHint(){
    notice($('hudScope').value==='format'?
      t('同画幅默认配置只影响后续分析，已有结果保留。','A matching default changes future analysis only.'):
      t('只调整识别区域，原片和导出画面保持不变。','Calibration affects detection only. Video and exports stay intact.'));
  }
  function defaultName(){
    const mode=$('hudLayout').value;
    const hud=mode==='auto'?info.detected:mode;
    return (clip.game==='r6'?'R6':'Apex')+' · '+clip.source+' · '+info.ratio+(hud===info.ratio?'':' · HUD '+hud);
  }
  function loadProfile(key){
    chosen=key;
    const p=info.profiles[key];
    $('hudProfiles').value=chosen;
    $('hudDelete').hidden=!p;
    $('hudName').value=p?.name||defaultName();
    original=copy(p?.boxes||info.presets.auto);
    regions=copy(original);
    select(focus && labels[focus] && regions[focus]?focus:'portrait');
    scopeHint();
  }
  async function load(action,keep=false,analyze=false){
    if(!clip || busy)return;
    const token=++serial,id=clip.id;
    const req={action,id,t:stamp,profile:chosen,scope:$('hudScope').value};
    if(action==='save') Object.assign(req,{name:$('hudName').value.trim(),boxes:regions});
    busy=true;
    notice(t('正在读取识别区域…','Loading detection regions…'));
    const controls=dialog.querySelectorAll('button:not(#hudExit),input,select');
    controls.forEach(x=>x.disabled=true);
    try{
      const result=await api('hud',req);
      if(!dialog.open || token!==serial)return;
      info=result;
      $('hudFacts').textContent=clip.source+'  ·  '+info.width+' × '+info.height+'  ·  '+info.ratio;
      $('hudGroup').textContent=(clip.game==='r6'?'R6':'Apex')+' · '+clip.source+' · '+info.ratio+t(' 同画幅',' default');
      $('hudFrame').src='/frame/'+id+'?large=1&t='+stamp;
      sizeBoard();
      if(!keep){
        $('hudLayout').value='auto';
        $('hudLayout').options[0].text=t('自动定位','Auto')+' · HUD '+info.detected;
        $('hudRegion').replaceChildren(...Object.keys(info.presets.auto).map(k=>new Option(name(k),k)));
        $('hudScope').value=info.scope;
        $('hudProfiles').replaceChildren(new Option(t('新配置','New profile'),''),...Object.entries(info.profiles).map(([k,v])=>new Option(v.name,k)));
        $('hudInherit').hidden=!info.default || info.scope==='format';
        loadProfile(info.active==='auto'?'':info.active);
      }else scopeHint();
      if(action!=='load')notice(t('配置已更新。重新分析本片即可查看效果。','Profile updated. Analyze the clip again to see the result.'));
      if(analyze && active?.id===id){
        dialog.close();
        if($('analyze').disabled)toast(t('当前分析正在运行，完成后请重新分析。','Analysis is busy. Analyze this clip again when it finishes.'));
        else $('analyze').click();
      }
    }catch(e){if(token===serial)notice(t(e.message,'Check the selected frame, profile name and box sizes.'),true);}
    finally{
      if(token===serial){busy=false;controls.forEach(x=>x.disabled=!info);}
    }
  }
  const resize=new ResizeObserver(sizeBoard);
  $('calibrateHUD').onclick=()=>{
    if(!active?.duration)return;
    clip=active;info=null;regions=null;focus=null;chosen='';busy=false;
    $('player').pause();
    stamp=bounded($('player').currentTime || clip.duration*.35,0,Math.max(0,clip.duration-.01));
    build();
    $('hudAt').max=Math.max(0,clip.duration-.01);
    $('hudAt').value=stamp;
    $('hudTime').textContent=seconds(stamp);$('hudLength').textContent=seconds(clip.duration);
    dialog.showModal();resize.observe($('hudView'));load('load');
  };
  dialog.onclose=()=>{serial++;busy=false;drag=null;resize.disconnect();dialog.replaceChildren();};
})();
