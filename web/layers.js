'use strict';

// All editing times refer to the final 60 Hz montage, including its title and overlaps.
(() => {
  const lanes=['keyframes','captions','effects'];
  const sounds={hit:.28,click:.10,whoosh:.46,chime:.62};
  const names={hit:['重击','Impact'],click:['按键','Click'],whoosh:['掠过','Whoosh'],chime:['叮响','Chime']};
  const soundName=id=>t(...names[id]);
  const time=item=>item.start??item.at;
  const frame=n=>Math.round(n*60);
  const snap=n=>frame(n)/60;
  function read(source={}){
    return Object.fromEntries(lanes.map(k=>[k,(source[k]||[]).map(row=>({...row}))]));
  }
  function moveAt(model,lane,index,at) {
    const last=frame(model.duration);
    const item=model[lane][index];
    const max=last-(lane==='effects'?1:lane==='captions'?frame(item.end)-frame(item.start):0);
    return Math.max(0,Math.min(frame(at),max))/60;
  }
  function replace(data,lane,index,row) {
    const layers=read(data), items=layers[lane];
    if(index>=0) items.splice(index,1);
    if(row) items.push(row);
    items.sort((a,b)=>time(a)-time(b));
    return {layers,index:row?items.indexOf(row):-1};
  }
  function move(data,lane,index,at) {
    const row={...data[lane][index]};
    if(lane==='captions') {
      row.end=(frame(at)+frame(row.end)-frame(row.start))/60;
      row.start=at;
    } else row.at=at;
    return replace(data,lane,index,row);
  }
  function mount(root,api) {
    let lane='keyframes', index=-1, audition=null, pending, dirty=false;
    const tabs=()=>({keyframes:t('关键帧','Keyframes'),captions:t('字幕','Captions'),effects:t('音效','Sounds')});
    const val=id=>$(id).value;
    const at=n=>String(+n.toFixed(4));
    const stamp=n=>Math.floor(n/60)+':'+(n%60).toFixed(2).padStart(5,'0');
    const choice=(value,title,selected)=>'<option value="'+value+'" '+(value===selected?'selected':'')+'>'+title+'</option>';
    const field=(id,title,n,min,max)=>'<label>'+title+'<input type="number" id="'+id+'" min="'+min+'" max="'+at(max)+'" step="any" value="'+at(n)+'"></label>';
    const slider=(id,title,n,min,max)=>'<label class="fx-range"><span>'+title+'</span><input type="range" id="'+id+'" min="'+min+'" max="'+max+'" step="1" value="'+n+'"><output for="'+id+'">'+n+'%</output></label>';
    function stop(){
      clearTimeout(pending);
      if(audition){audition.pause();audition.removeAttribute('src');audition=null;}
    }
    function timeChanged(sec){
      if(!root.hidden && $('fxClock')) $('fxClock').textContent=stamp(sec);
    }
    function show(kind=lane,which=-1){
      stop();
      dirty=false;
      lane=kind;
      const {data,head,duration}=api.get();
      const items=data[lane];
      index=items[which]?which:-1;
      const camera=lane==='keyframes',sub=lane==='captions';
      const last=Math.max(0,duration-(camera ? 0 : sub ? .1 : 1/60));
      const pos=Math.min(last,snap(head));
      const current=items[index]||{at:pos,start:pos,end:Math.min(duration,pos+2),
        position:'bottom',style:'classic',text:'',sound:'hit',volume:85,...window.StudioLive.camera(data.keyframes,pos)};
      const nav=lanes.map(k=>'<button type="button" data-kind="'+k+'" aria-pressed="'+(k===lane)+'">'+tabs()[k]+'</button>').join('');
      root.innerHTML='<div class="mix-segments fx-tabs">'+nav+'</div>'+
        (!duration?'<p>'+t('先在「选片」中添加主片。','Add a main clip under Sources first.')+'</p>':
        '<div class="row fx-head"><b>'+tabs()[lane]+' <small>'+items.length+' / '+(camera?32:48)+'</small></b><span class="spacer"></span>'+
        '<button type="button" id="fxHere" class="subtle">'+t('取播放头','Use playhead')+' <span id="fxClock"></span></button></div>'+
        '<div class="mix-two">'+field('fxAt',sub?t('开始（秒）','Start (s)'):t('位置（秒）','Time (s)'),time(current),0,last)+
        (camera?'<button class="subtle" id="fxReset">'+t('恢复原画面','Reset view')+'</button>':
        sub?field('fxEnd',t('结束（秒）','End (s)'),current.end,.1,duration):
        '<label>'+t('音效','Sound')+'<select id="fxSound">'+Object.keys(sounds).map(key=>choice(key,soundName(key),current.sound)).join('')+'</select></label>')+'</div>'+
        (camera?
          slider('fxZoom',t('缩放','Zoom'),Math.round(current.zoom*100),100,300)+
          slider('fxX',t('横向中心','Center X'),Math.round(current.x),0,100)+
          slider('fxY',t('纵向中心','Center Y'),Math.round(current.y),0,100)+
          '<p>'+t('先加一个原始画面关键帧，再向后移动播放头并放大。两个关键帧之间会平滑移动，首尾保持最近的设置。','Set a starting view, seek forward and zoom in. The camera moves between keyframes and holds the first and last views.')+'</p>':
        sub?'<textarea id="fxText" rows="2" maxlength="120" aria-label="'+t('字幕文字','Caption text')+'" placeholder="'+t('输入字幕，最多三行','Enter up to three lines')+'"></textarea>'+
          '<div class="mix-two"><label>'+t('位置','Position')+'<select id="fxPosition">'+
          [['top',t('上方','Top')],['middle',t('居中','Center')],['bottom',t('下方','Bottom')]].map(([k,v])=>choice(k,v,current.position)).join('')+
          '</select></label><label>'+t('样式','Style')+'<select id="fxStyle">'+
          [['classic',t('白字描边','Outlined')],['accent',t('薄荷绿','Mint')],['boxed',t('深色底','Boxed')]].map(([k,v])=>choice(k,v,current.style)).join('')+
          '</select></label></div>':
          slider('fxVolume',t('音量','Volume'),current.volume,0,150)+
          '<div class="row"><button id="fxListen" type="button" class="outline">'+icon('play')+t('试听','Listen')+'</button><p>'+t('独听最高 100%，合成时应用设置的音量。','Solo caps at 100%. Rendering uses the full level.')+'</p></div>')+
        '<div class="row fx-actions">'+(index>=0?'<button class="subtle" id="fxRemove">'+t('删除','Delete')+'</button><button class="subtle" id="fxNew">'+t('新建','New')+'</button>':'')+
        '<span class="spacer"></span><button hidden class="subtle" id="fxCancel">'+t('取消','Cancel')+'</button><button id="fxApply" class="solid">'+(index>=0?t('应用修改','Apply edit'):t('添加','Add')+' '+tabs()[lane])+'</button></div>'+
        '<div id="fxError" role="alert"></div><div id="fxItems"></div>');
      for(const b of root.querySelectorAll('[data-kind]')) b.onclick=()=>{api.cancel();show(b.dataset.kind);};
      if(!duration)return;
      timeChanged(head);
      if(sub) $('fxText').value=current.text;
      for(const [i,item] of items.entries()){
        const b=document.createElement('button');
        b.type='button';b.dataset.fxItem=i;
        b.setAttribute('aria-pressed',String(index===i));
        const title=document.createElement('span'), marker=document.createElement('small');
        title.textContent=camera?Math.round(item.zoom*100)+'%  ·  '+item.x+' / '+item.y:sub?item.text:soundName(item.sound)+' · '+item.volume+'%';
        marker.textContent=stamp(time(item))+(sub?' – '+stamp(item.end):'');
        b.append(marker,title);
        b.onclick=()=>api.select(lane,i,time(item));
        $('fxItems').append(b);
      }
      function getRow() {
        const start=snap(+val('fxAt'));
        if(camera) return {at:start,zoom:+val('fxZoom')/100,x:+val('fxX'),y:+val('fxY')};
        if(sub) return {start,end:snap(+val('fxEnd')),text:val('fxText').trim(),position:val('fxPosition'),style:val('fxStyle')};
        return {at:start,sound:val('fxSound'),volume:+val('fxVolume')};
      }
      function look(){
        dirty=true;
        $('fxCancel').hidden=false;
        if(!camera&&!sub)return;
        clearTimeout(pending);
        pending=setTimeout(()=>{
          if(root.hidden || !root.isConnected)return;
          const row=getRow();
          if(!Number.isFinite(time(row)) || time(row)>last+.0001 || time(row)<0 ||
            (sub && (!row.text || row.text.split('\n').length>3 || row.start>=row.end))) return;
          const draft=replace(data,lane,index,row);
          if(camera && draft.layers.keyframes.some((k,i,a)=>i&&frame(a[i-1].at)===frame(k.at)))return;
          api.preview(draft.layers,time(row));
        },55);
      }
      for(const el of root.querySelectorAll('input,textarea,select'))el.oninput=()=>{
        if(el.type==='range')el.nextElementSibling.textContent=el.value+'%';
        if(el.id==='fxVolume' && audition) audition.volume=Math.min(1,+el.value/100);
        $('fxError').textContent='';
        look();
      };
      $('fxHere').onclick=()=>{
        const cursor=Math.min(last,snap(api.get().head));
        if(sub)$('fxEnd').value=at(Math.min(duration,cursor+Math.max(.1,+val('fxEnd')-Number(val('fxAt')))));
        $('fxAt').value=at(cursor);
        look();
      };
      $('fxCancel').onclick=()=>{api.cancel();show(lane,index);};
      if(camera)$('fxReset').onclick=()=>{
        for(const [id,n] of [['fxZoom',100],['fxX',50],['fxY',50]]){$(id).value=n;$(id).oninput();}
      };
      if(!camera&&!sub)$('fxListen').onclick=()=>{
        stop();
        audition=new Audio('/studio-sound/'+val('fxSound'));
        audition.volume=Math.min(1,+val('fxVolume')/100);
        audition.play().catch(e=>{if(e.name!=='AbortError' && $('fxError'))$('fxError').textContent=t('无法试听音效。','Cannot play this sound.');});
      };
      if(index>=0){
        $('fxRemove').onclick=()=>api.commit(lane,replace(data,lane,index),api.get().head);
        $('fxNew').onclick=()=>{api.cancel();show(lane);};
      }
      $('fxApply').onclick=()=>{
        const row=getRow();
        if([...root.querySelectorAll('input[type=number]')].some(el=>!el.value || !el.reportValidity())) {
          $('fxError').textContent=t('请检查成片时间。','Check the timeline position.');return;
        }
        if(sub && (!row.text || row.text.split('\n').length>3 || row.end-row.start<.09999)) {
          $('fxError').textContent=t('请输入 1–3 行字幕并保留至少 0.1 秒。','Use 1–3 lines lasting at least 0.1 s.');return;
        }
        const next=replace(data,lane,index,row);
        if(camera&&next.layers.keyframes.some((k,i,a)=>i&&frame(a[i-1].at)===frame(k.at))){
          $('fxError').textContent=t('同一帧只能设置一个关键帧。');return;
        }
        if(sub&&next.layers.captions.some(c=>c!==row&&c.position===row.position&&c.start<row.end&&row.start<c.end)){
          $('fxError').textContent=t('同一位置的字幕不能重叠。');return;
        }
        stop();
        api.commit(lane,next,time(row));
      };
    }
    return {show,stop,timeChanged,get kind(){return lane;},get dirty(){return dirty && !root.hidden;}};
  }
  const exposure={read,replace,move,moveAt,sounds,soundName,lanes,mount};
  if(typeof module==='object')module.exports=exposure;
  else window.StudioLayers=exposure;
})();
