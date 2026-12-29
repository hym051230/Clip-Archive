'use strict';

// The plan is already on the exporter's 60 Hz clock. Decode only the visible
// layers and (while playing) the next shot. No preview file is produced.
(() => {
  const clamp=(v,lo=0,hi=1)=>Math.max(lo,Math.min(hi,v));
  const tr=(zh,en)=>typeof t==='function'?t(zh,en):en;
  const font=' "Microsoft YaHei", "Segoe UI", sans-serif';

  function camera(keys,time) {
    if(!keys?.length) return {zoom:1,x:50,y:50};
    let left=null,right=null;
    for(const key of keys) {
      if(key.at<=time && (!left || key.at>left.at)) left=key;
      if(key.at>=time && (!right || key.at<right.at)) right=key;
    }
    left??=right;
    right??=left;
    const u=right.at===left.at?0:(time-left.at)/(right.at-left.at);
    const value=(field,fallback)=>(left[field]??fallback)*(1-u)+(right[field]??fallback)*u;
    return {zoom:clamp(value('zoom',1),1,3),x:clamp(value('x',50),0,100),y:clamp(value('y',50),0,100)};
  }
  function crop({zoom,x,y},w,h) {
    return {x:clamp(x*w*zoom/100-w/2,0,w*(zoom-1)),
      y:clamp(y*h*zoom/100-h/2,0,h*(zoom-1)),zoom};
  }
  function plan(model) {
    const parts=model.parts.map((p,index)=>({...p,key:'main'+index,rate:p.speed||1,
      transition:p.transition||model.transition||'cut',stop:p.offset+p.frames/60}));
    const overlays=(model.overlays||[]).map((p,index)=>({...p,key:'pip'+index,rate:1,
      offset:p.at,stop:p.at+p.frames/60}));
    return {...model,parts,overlays,duration:parts.at(-1)?.stop||0};
  }
  function scene(model,time) {
    const at=Math.min(Math.floor(time*60+1e-6),Math.round(model.duration*60)-1)/60;
    const {parts,overlays}=model;
    const intro=at<parts[0].offset;
    const pip=overlays.find(o=>o.offset<=at && o.stop>at+1e-7);
    const layers=[];
    const fade=Math.round((model.transitionMs??350)*.06)/60;
    for(let i=0;i<parts.length;i++) {
      const p=parts[i];
      if(!intro && (p.offset>at+1e-7 || p.stop<=at+1e-7)) continue;
      const length=Math.min(fade,Math.floor(p.frames/2)/60);
      let opacity=1;
      if(length && i && p.transition==='fade') opacity=clamp((at-p.offset)/length);
      if(length && parts[i+1]?.transition==='fade') opacity=Math.min(opacity,clamp((p.stop-at)/length));
      layers.push({p,opacity});
      if(intro) break;
    }
    const incoming=layers[1]?.p;
    const u=incoming?clamp((at-incoming.offset)*60/incoming.overlap):0;
    return {at,intro,pip,layers,u,style:incoming?.transition};
  }
  const sourceTime=(part,t)=>clamp(part.start+(t-part.offset)*part.rate,part.start,Math.max(part.start,part.end-.001));

  function dimensions(video,w,h,cover=false) {
    const scale=(cover?Math.max:Math.min)(w/video.videoWidth,h/video.videoHeight);
    return [video.videoWidth*scale,video.videoHeight*scale];
  }
  function render(canvas) {
    const output=canvas.getContext('2d',{alpha:false});
    const blend=document.createElement('canvas');
    let ctx=output;
    const small=document.createElement('canvas');
    const scratch=small.getContext('2d',{alpha:false});
    let w,h,short;
    function tint(color) {
      ctx.fillStyle=color;
      ctx.fillRect(0,0,w,h);
    }
    function blur(video,cover) {
      // Downsample before applying blur, avoiding repeated large 4K filters.
      const [a,b]=dimensions(video,small.width,small.height,cover);
      scratch.fillStyle='#000';
      scratch.fillRect(0,0,small.width,small.height);
      scratch.drawImage(video,(small.width-a)/2,(small.height-b)/2,a,b);
      ctx.save();
      ctx.filter='blur('+Math.round(short*.035)+'px) saturate(80%)';
      ctx.drawImage(small,-w*.08,-h*.08,w*1.16,h*1.16);
      ctx.restore();
    }
    function units(text,caption=false) {
      return [...text].reduce((sum,ch)=>sum+(ch.charCodeAt(0)>255 || (caption && 'WM@%'.includes(ch)) ? 1 : .73),0);
    }
    function label(text,title) {
      text=text.trim().replace(/\s+/g,' ');
      if(!text) return;
      ctx.save();
      const size=Math.min(short*(title ? .079 : .031),w*(title ? .85 : .42)/units(text));
      ctx.font='bold '+size+'px'+font;
      ctx.textAlign=title?'center':'right';
      ctx.textBaseline=title?'middle':'bottom';
      ctx.shadowColor='rgba(0,0,0,.65)';
      ctx.shadowOffsetY=1;
      ctx.fillStyle='rgba(255,255,255,.94)';
      ctx.fillText(text,title?w/2:w-short/28,title?h/2:h-short/28,w*(title ? .85 : .42));
      ctx.restore();
    }
    function caption(item) {
      const lines=item.text.split(/\r?\n/).slice(0,3);
      ctx.save();
      const width=Math.max(1,...lines.map(line=>units(line,true)));
      const size=Math.min(short*.062,w*.88/width);
      const center=({top:.15,middle:.50,bottom:.85}[item.position]??.85)*h;
      ctx.font='bold '+size+'px'+font;
      ctx.textAlign='center';
      ctx.textBaseline='middle';
      ctx.lineJoin='round';
      ctx.lineWidth=Math.max(1,size*.12);
      ctx.strokeStyle='rgba(0,0,0,.9)';
      if(item.style==='boxed') {
        const box=Math.max(...lines.map(line=>ctx.measureText(line).width))+size*.48;
        const height=(lines.length*1.18+.30)*size;
        ctx.fillStyle='rgba(8,16,27,.8)';
        ctx.fillRect((w-box)/2,center-height/2,box,height);
      }
      for(const [i,line] of lines.entries()) {
        const y=center+(i-(lines.length-1)/2)*size*1.18;
        if(item.style!=='boxed') ctx.strokeText(line,w/2,y);
        ctx.fillStyle=item.style==='accent'?'#69efbf':'#fff';
        ctx.fillText(line,w/2,y);
      }
      ctx.restore();
    }
    function draw(model,frame,source,ratio) {
      ctx=output;
      const {at,intro,layers,style,u,pip}=frame;
      if(model.aspect!=='source') {
        const [x,y]=(model.aspect||'16:9').split(':').map(Number);
        ratio=x/y;
      }
      ratio=clamp(ratio||16/9,.2,5);
      w=Math.round(Math.min(ratio>1?960:540,(ratio>1?540:960)*ratio));
      h=Math.round(w/ratio);
      short=Math.min(w,h);
      if(canvas.width!==w || canvas.height!==h) {
        canvas.width=w;canvas.height=h;
      }
      if(small.width!==Math.ceil(w/4) || small.height!==Math.ceil(h/4)) {
        small.width=Math.ceil(w/4);small.height=Math.ceil(h/4);
      }
      tint('#000');
      const view=crop(camera(model.keyframes,at),w,h);
      ctx.save();
      ctx.translate(-view.x,-view.y);
      ctx.scale(view.zoom,view.zoom);
      if(intro) {
        blur(source(layers[0].p),model.fit!=='contain');
        tint('rgba(9,21,38,.7)');
        label(model.intro||'',true);
        ctx.fillStyle='#69efbf';
        ctx.fillRect((w-short/9)/2,h*.59,short/9,Math.max(2,short/270));
        ctx.globalAlpha=1-clamp(Math.min(at*60/13,(2-at)*60/18));
        tint('#000');
      } else {
        for(const [i,{p,opacity}] of layers.entries()) {
          const video=source(p);
          ctx.save();
          if(style==='slideright') {
            ctx.translate(w*(u-i),0);
            ctx.beginPath();ctx.rect(0,0,w,h);ctx.clip();
          }
          if(i && (style==='wipeleft' || style==='circleopen')) {
            ctx.beginPath();
            if(style==='wipeleft') ctx.rect(w*(1-u),0,w*u,h);
            else ctx.arc(w/2,h/2,Math.hypot(w,h)*u/2,0,Math.PI*2);
            ctx.clip();
          }
          // Composite the incoming shot's background and foreground before
          // dissolving it over the outgoing shot, so opacity applies once.
          const dissolving=i && ['crossfade','fadeblack','fadewhite'].includes(style);
          if(dissolving) {
            if(blend.width!==w || blend.height!==h) {blend.width=w;blend.height=h;}
            ctx=blend.getContext('2d',{alpha:false});
          }
          const [fw,fh]=model.fit==='stretch'?[w,h]:dimensions(video,w,h,model.fit==='cover');
          if(fw<w-.5 || fh<h-.5) {
            if(model.fit==='blur') {tint('#000');blur(video,true);tint('rgba(0,0,0,.15)');}
            else if(model.fit==='image'&&window.StudioPlus?.paint(ctx,model.backdrop,w,h)){}
            else tint('#000');
          }
          if(model.fit==='hud'&&w<h&&video.videoWidth>video.videoHeight){
            const sw=video.videoWidth,sh=video.videoHeight,band=Math.round(w*sh/sw*.265),mid=h-band*2;
            const dw=mid*sw/sh;
            ctx.drawImage(video,(w-dw)/2,band,dw,mid);
            ctx.drawImage(video,0,0,sw,sh*.265,0,0,w,band);
            ctx.drawImage(video,0,sh*.735,sw,sh*.265,0,h-band,w,band);
          }else ctx.drawImage(video,(w-fw)/2,(h-fh)/2,fw,fh);
          if(dissolving) {
            ctx=output;
            ctx.globalAlpha=u;
            ctx.drawImage(blend,0,0);
          }
          if(opacity<1) {ctx.globalAlpha=1-opacity;tint('#000');}
          ctx.restore();
        }
        if(style==='fadeblack' || style==='fadewhite') {
          ctx.globalAlpha=1-Math.abs(u*2-1);
          tint(style==='fadewhite'?'#fff':'#000');
          ctx.globalAlpha=1;
        }
        if(model.intro && at<2.1) {
          ctx.globalAlpha=clamp((2.1-at)*10);
          tint('#000');
        }
      }
      ctx.restore();
      if(pip) {
        const video=source(pip);
        const [a,b]=dimensions(video,w*pip.width/100,h*.95);
        ctx.drawImage(video,pip.corner[1]==='l'?w*.025:w*.975-a,pip.corner[0]==='t'?h*.025:h*.975-b,a,b);
      }
      if(!intro && model.watermark) label(model.watermark,false);
      for(const item of model.captions||[]) if(item.start<=at && at<item.end) caption(item);
    }
    draw.close=()=>{blend.width=small.width=0;};
    return draw;
  }

  // Only enable an audible browser stream when it can be tied to the
  // recorder preference. A multi-track mix requires the rendered preview.
  function gameGain(video,{tracks,selection},override) {
    if(override){
      if(override.levels.length!==tracks.length)return null;
      selection={audio:0,mix:override.levels};
    }
    let index=selection.audio,gain=1;
    if(index<0 || !tracks.length) return 0;
    if(selection.mix) {
      const enabled=selection.mix.filter(n=>n>0);
      if(!enabled.length) return 0;
      if(enabled.length!==1) return null;
      index=selection.mix.indexOf(enabled[0]);
      gain=enabled[0]/100;
    }
    if(index>=tracks.length) return null;
    if(tracks.length>1) {
      const channels=video.audioTracks;
      if(!channels || channels.length!==tracks.length) return null;
      for(let i=0;i<channels.length;i++) channels[i].enabled=i===index;
      if(!channels[index].enabled) return null;
    }
    return gain;
  }
  function release(media) {
    media.pause();
    media.removeAttribute('src');
    media.load();
  }
  function effects(warn,signal) {
    let context;
    const buffers=new Map(),nodes=new Map(),requests=new Map();
    const unavailable=()=>warn(tr('音效试听不可用，请使用合成预览。','Sound effects unavailable. Try a rendered preview.'));
    function preload(items) {
      for(const {sound} of items||[]) if(!requests.has(sound)) {
        requests.set(sound,fetch('/studio-sound/'+encodeURIComponent(sound),{signal})
          .then(r=>r.ok?r.arrayBuffer():null).catch(()=>null));
      }
    }
    function prepare(items) {
      if(!items?.length) return;
      try {
        context??=new AudioContext();
        if(context.state==='suspended') context.resume().catch(unavailable);
        for(const {sound} of items) if(!buffers.has(sound)) {
          buffers.set(sound,null);
          requests.get(sound)
            .then(raw=>{if(!raw || signal.aborted) throw Error();return context.decodeAudioData(raw);})
            .then(buffer=>{if(!signal.aborted) buffers.set(sound,buffer);})
            .catch(()=>{if(!signal.aborted) unavailable();});
        }
      } catch {unavailable();}
    }
    function sync(items,head) {
      if(context?.state!=='running') return;
      for(const item of items||[]) {
        const delta=item.at-head,buffer=buffers.get(item.sound);
        if(!buffer || delta>.15 || delta<=-buffer.duration || nodes.has(item) || item.volume===0) continue;
        const node=context.createBufferSource(),gain=context.createGain();
        node.buffer=buffer;
        gain.gain.value=(item.volume??100)/100;
        node.connect(gain).connect(context.destination);
        node.start(context.currentTime+Math.max(0,delta),Math.max(0,-delta));
        nodes.set(item,node);
      }
    }
    function stop() {
      for(const node of nodes.values()) {node.stop();node.disconnect();}
      nodes.clear();
    }
    function close() {
      stop();
      buffers.clear();
      requests.clear();
      context?.close().catch(()=>{});
    }
    return {preload,prepare,sync,stop,close};
  }

  function create({canvas,onTime=()=>{},onState=()=>{},onError=()=>{}}) {
    const draw=render(canvas);
    let model=null,head=0,intent=false,state='paused',clock=null,pending=0,waiting=null;
    let ratio=0,ratioId=null,music=null,painted=null;
    const pool=new Map(),notices=new Set(),preferences=new Map();
    const controller=new AbortController();
    function warn(text) {
      if(!controller.signal.aborted && !notices.has(text)) {notices.add(text);onError(text);}
    }
    const fx=effects(warn,controller.signal);
    function status(value) {
      if(value!==state) {state=value;onState(value);}
    }
    function halt() {
      clock=null;
      for(const {media} of pool.values()) media.pause();
      music?.media.pause();
      fx.stop();
    }
    function pause() {
      intent=false;
      halt();
      status('paused');
    }
    function fail() {
      intent=false;
      halt();
      waiting=null;
      canvas.width=canvas.width;
      status('error');
      warn(tr('当前素材无法实时播放，请使用合成预览。','This source could not play live. Try a rendered preview.'));
    }
    function schedule() {
      if(!pending && model?.parts.length && !controller.signal.aborted) pending=requestAnimationFrame(now=>{
        try {update(now);} catch {fail();}
      });
    }
    function slot(p) {
      let row=pool.get(p.key);
      if(row?.id===p.id) return row;
      if(row) release(row.media);
      const media=document.createElement('video');
      media.playsInline=true;
      media.muted=true;
      media.preload='auto';
      media.src='/video/'+encodeURIComponent(p.id);
      row={id:p.id,media};
      pool.set(p.key,row);
      return row;
    }
    function volume(p,row) {
      const data=p.volume??100;
      if(!data || !model.gameVolume) return 0;
      if(!preferences.has(p.id)) {
        const response=fetch('/audio-options/'+encodeURIComponent(p.id)+'?selection=1',{signal:controller.signal})
          .then(r=>{if(!r.ok) throw Error();return r.json();}).catch(()=>null);
        preferences.set(p.id,response);
      }
      const override=model.audioDesk?.clips[p.id];
      if(row.override!==override){
        row.override=override;
        row.checking=false;
        row.level=undefined;
      }
      if(!row.checking && row.media.readyState>=1) {
        row.checking=true;
        preferences.get(p.id).then(info=>{
          if(pool.get(p.key)!==row || row.override!==override) return;
          row.level=info?gameGain(row.media,info,override):null;
        }).catch(()=>{if(row.override===override)row.level=null;});
      }
      if(row.level===null) warn(tr('无法匹配来源音轨，该段实时预览已静音。请用合成预览核对混音。','Track selection cannot be matched. This segment is muted live. Check the rendered mix.'));
      return (row.level||0)*data*model.gameVolume/10000;
    }
    function align(row,pos,rate) {
      const v=row.media;
      if(!v.readyState) return false;
      const to=Math.min(pos,Number.isFinite(v.duration)?Math.max(0,v.duration-.001):pos);
      if(v.playbackRate!==rate) v.playbackRate=rate;
      if(v.seeking) return false;
      if(Math.abs(v.currentTime-to)>(v.paused ? .021 : .15*rate+.025) && row.target!==to) {
        row.target=to;
        v.currentTime=to;
        return false;
      }
      row.target=null;
      return v.readyState>=2;
    }
    function run(row,level) {
      const v=row.media;
      v.volume=clamp(level);
      v.muted=!level || !!row.silent;
      if(v.paused && !v.ended && !row.pending) {
        row.pending=true;
        v.play().catch(error=>{
          if(error.name==='AbortError' || !intent || controller.signal.aborted) return;
          if(error.name==='NotAllowedError' && !v.muted) {
            row.silent=true;
            warn(tr('实时预览的声音被浏览器阻止。','The browser blocked live preview audio.'));
          } else row.failed=true;
        }).finally(()=>{row.pending=false;});
      }
    }
    function soundtrack() {
      if(!music || !intent) return;
      const m=music.media;
      if(m.error || music.failed) {
        m.pause();
        warn(tr('该配乐格式无法实时播放，请用合成预览核对。','Music playback unavailable. Check the rendered preview.'));
        return;
      }
      const at=model.musicAt||0;
      const elapsed=head-at;
      if(elapsed<0 || !model.musicVolume) {m.pause();return;}
      const length=m.duration || model.music.duration;
      if(!length) return;
      if(align(music,(elapsed+(model.musicStart||0))%length,1)) {
        const fade=Math.min(1,(model.duration-at)/4);
        const rise=model.sync?clamp(elapsed/Math.min(.35,(model.duration-at)/8)):1;
        run(music,model.musicVolume/100*rise*clamp((model.duration-head)/fade));
      }
    }
    function update(now) {
      pending=0;
      if(!model?.parts.length) return;
      if(intent && clock!==null) head=Math.min(model.duration,head+(now-clock)/1000);
      clock=null;
      const frame=scene(model,head);
      // High-refresh monitors can invoke RAF several times per output
      // frame. Do not redraw an unchanged 60 Hz sample.
      if(intent && painted===frame.at && head<model.duration && state==='playing') {
        clock=now;
        schedule();
        return;
      }
      const visible=frame.layers.map(l=>l.p);
      if(frame.pip) visible.push(frame.pip);
      const keep=new Set(visible.map(p=>p.key));
      // Prime incoming decoders just before the seam. A paused scrub
      // needs only the visible layers, regardless of the project length.
      const next=intent && model.parts.find(p=>p.offset>frame.at && p.offset-head<.65 && !keep.has(p.key));
      const inset=intent && !frame.pip && model.overlays.find(p=>p.offset>frame.at && p.offset-head<.45);
      if(next) keep.add(next.key);
      if(inset) keep.add(inset.key);
      if(model.aspect==='source' && !ratio) keep.add(model.parts[0].key);
      for(const [key,row] of pool) if(!keep.has(key)) {
        pool.delete(key);release(row.media);
      }
      for(const item of [next,inset]) if(item) {
        const row=slot(item);
        row.media.pause();
        if(!row.media.error) align(row,item.start,item.rate);
        if(item===next && !row.compatible) volume(item,row);
      }
      let ready=true;
      if(model.aspect==='source' && !ratio) {
        const first=slot(model.parts[0]).media;
        if(first.videoWidth) ratio=first.videoWidth/first.videoHeight;
        else if(first.error) ratio=16/9;
        else ready=false;
      }
      for(const p of visible) {
        const row=slot(p), v=row.media;
        if(intent && p!==frame.pip && !row.compatible) volume(p,row);
        if(row.failed) return fail();
        if(v.error || (v.readyState>=2 && !v.videoWidth)) {
          if(row.compatible) return fail();
          // Use an existing compatibility copy only, never start an encode.
          row.compatible=true;
          row.level=0;
          row.target=null;
          v.muted=true;
          v.src='/compatible/'+encodeURIComponent(p.id);
          warn(tr('兼容画面仅供实时查看，声音请用合成预览核对。','Compatibility preview is muted. Check audio in the rendered preview.'));
          ready=false;
        } else if(!align(row,sourceTime(p,frame.at),p.rate)) ready=false;
      }
      if(!ready) {
        waiting??=now;
        if(now-waiting>9000) return fail();
        if(intent) {halt();status('buffering');}
        schedule();
        return;
      }
      waiting=null;
      draw(model,frame,p=>pool.get(p.key).media,ratio);
      painted=frame.at;
      onTime(head);
      if(!intent) return;
      if(head>=model.duration) {
        intent=false;
        halt();
        status('ended');
        return;
      }
      for(const [i,{p,opacity}] of frame.layers.entries()) {
        const row=pool.get(p.key);
        if(frame.intro) row.media.pause();
        else {
          const level=row.compatible?0:volume(p,row);
          run(row,level*opacity*(i?frame.u:1-frame.u));
        }
      }
      if(frame.pip) run(pool.get(frame.pip.key),0);
      soundtrack();
      fx.sync(model.effects,head);
      clock=now;
      status('playing');
      schedule();
    }
    function seek(seconds) {
      if(!model?.parts.length) return;
      halt();
      waiting=null;
      painted=null;
      head=clamp(Number(seconds)||0,0,model.duration);
      if(!intent) status('paused');
      schedule();
    }
    function play() {
      if(!model?.parts.length || intent || controller.signal.aborted) return;
      if(head>=model.duration) seek(0);
      intent=true;
      const desk=model.audioDesk;
      if(desk&&(desk.duck||desk.level||desk.limit||Object.values(desk.clips).some(c=>c.denoise)))
        warn(tr('实时预览不含音频处理，请用合成预览核对。','Live preview omits audio processing. Render a preview to check the mix.'));
      fx.prepare(model.effects);
      status('buffering');
      schedule();
    }
    function load(data) {
      if(controller.signal.aborted) return;
      model=plan({gameVolume:100,musicVolume:20,...data});
      if(ratioId!==model.parts[0]?.id) {
        ratioId=model.parts[0]?.id;
        ratio=0;
      }
      const token=model.parts.length?model.music?.token:undefined;
      if(token!==music?.token) {
        if(music) release(music.media);
        music=null;
        if(token) {
          const media=document.createElement('audio');
          media.preload='auto';
          media.loop=true;
          media.src='/studio-music/'+encodeURIComponent(token);
          music={media,token};
        }
      }
      if(!model.parts.length) {
        pause();
        for(const {media} of pool.values()) release(media);
        pool.clear();
        canvas.width=canvas.width;
        head=0;
        return;
      }
      fx.preload(model.effects);
      if(intent) fx.prepare(model.effects);
      seek(data.head??head);
    }
    const hidden=()=>{if(document.hidden && intent) pause();};
    document.addEventListener('visibilitychange',hidden);
    function close() {
      if(controller.signal.aborted) return;
      controller.abort();
      document.removeEventListener('visibilitychange',hidden);
      cancelAnimationFrame(pending);
      intent=false;
      for(const {media} of pool.values()) release(media);
      pool.clear();
      if(music) release(music.media);
      preferences.clear();
      fx.close();
      draw.close();
      model=music=null;
      state='paused';
      canvas.width=canvas.width;
    }
    return {load,seek,play,pause,close,get time(){return head;},get state(){return state;},get playing(){return intent;}};
  }

  if(typeof module!=='undefined' && module.exports) {
    module.exports={camera,crop,plan,scene,sourceTime,gameGain,create};
  } else window.StudioLive={create,camera};
})();
