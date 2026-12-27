'use strict';

// Load before the first paint. Only strict hex colors and known surface keys reach CSS.
(() => {
  const key = 'clip-archive.theme';
  const root = document.documentElement;
  const palettes = [
    ['#64f0c0', '薄荷绿', 'Mint'],
    ['#ff827b', 'Apex 红', 'Apex red'],
    ['#77beff', 'R6 蓝', 'R6 blue'],
    ['#bf9aff', '星云紫', 'Nebula'],
    ['#ffc470', '琥珀黄', 'Amber'],
    ['#ff91c9', '玫瑰粉', 'Rose']
  ];
  const tones = [
    ['night', '深黑', 'Night', '#060709', '#0a0c0e', '#0f1216', '#24282f'],
    ['carbon', '标准', 'Carbon', '#0c0e11', '#101216', '#14171c', '#262a31'],
    ['slate', '柔和', 'Slate', '#171b22', '#1b2027', '#21262e', '#363e49']
  ];
  const defaults = {color:palettes[0][0], tone:'carbon'};
  const hex = /^#[a-f0-9]{6}$/i;
  const channels = value => [1,3,5].map(i=>parseInt(value.slice(i,i+2),16));
  function mix(a,b,f){
    const end=channels(b);
    return '#'+channels(a).map((v,i)=>Math.round(v*(1-f)+end[i]*f).toString(16).padStart(2,'0')).join('');
  }
  function luminance(value){
    return channels(value).reduce((sum,c,i)=>{
      const n=c/255;
      return sum+[.2126,.7152,.0722][i]*(n<=.04045?n/12.92:((n+.055)/1.055)**2.4);
    },0);
  }
  function read(){
    try {
      const v=JSON.parse(localStorage.getItem(key));
      if(typeof v?.color==='string' && hex.test(v.color) && tones.some(([id])=>v.tone===id))
        return {color:v.color.toLowerCase(), tone:v.tone};
    } catch { /* Start with the standard palette if storage is unavailable. */ }
    return {...defaults};
  }
  let saved=read(), draft, panel;
  // On dark surfaces lift an excessively dark user color toward white. Test the
  // rendered tint too, since the same color labels the selected navigation row.
  function apply(theme, notify=true){
    const [, , ,bg,sidebar,surface,line]=tones.find(([id])=>id===theme.tone);
    const hover=mix(surface,'#ffffff',.055);
    let accent, soft;
    for(let step=0;step<=100;step++){
      accent=mix(theme.color,'#ffffff',step/100);
      soft=mix(surface,accent,.105);
      const background=Math.max(luminance(hover),luminance(soft));
      if((luminance(accent)+.05)/(background+.05)>=4.6) break;
    }
    const vars={bg,sidebar,panel:surface,line,accent,dim:theme.tone==='slate'?'#afb9c5':'#9fa9b7',
      'accent-soft':soft, 'accent-edge':mix(surface,accent,.46),
      'accent-hover':mix(accent,'#ffffff',.22), 'accent-muted':mix(accent,'#ffffff',.4),
      'skin-hover':hover, 'skin-field':mix(bg,surface,.48), 'skin-edge':mix(surface,'#ffffff',.16),
      'skin-trim':mix(surface,accent,.31)};
    for(const [name,value] of Object.entries(vars)) root.style.setProperty('--'+name,value);
    root.dataset.themeTone=theme.tone;
    if(notify) window.dispatchEvent(new CustomEvent('themechange',{detail:{accent,bg,panel:surface,tone:theme.tone}}));
    return accent;
  }
  apply(saved,false);
  window.themeCaption=()=>{
    const current=draft||saved;
    const swatch=palettes.find(([color])=>color===current.color);
    return swatch?t(swatch[1],swatch[2]):t('自定义','Custom');
  };

  function studio(){
    const el=document.createElement('dialog');
    el.id='themeStudio';
    el.setAttribute('aria-labelledby','themeTitle');
    el.innerHTML=`
      <div class="dialog-head">
        <b id="themeTitle">${t('界面主题','Appearance')}</b>
        <button class="square" id="themeExit" aria-label="${t('关闭','Close')}">${icon('x')}</button>
      </div>
      <div class="themeBody">
        <div class="themePreview" aria-hidden="true">
          <div class="themeSide"><b></b><b></b><b></b></div>
          <div class="themeFeature">${icon('play')}<b>Clip Archive</b><span>${t('主题预览','Theme preview')}</span></div>
          <div class="themeWave">${[5,14,9,7,20,35,23,18,27,12,14,7,16,23,18,8,4,7,15,20,8,11,6,4,8,14,21,11,6,14,24,33,17,12,20,13,15,7,5,10,6].map(h=>`<i style="height:${h}px"></i>`).join('')}</div>
        </div>
        <h3 id="themePresetTitle">${t('预设强调色','Accent presets')}</h3>
        <div class="themeSwatches" role="group" aria-labelledby="themePresetTitle">
          ${palettes.map(([color,zh,en])=>`<button data-swatch="${color}" style="--sample:${color}"><i></i>${t(zh,en)}</button>`).join('')}
        </div>
        <div class="themeCustom">
          <label for="customAccent">${t('自定义强调色','Custom accent')}</label>
          <input id="customAccent" type="color">
          <input id="customHex" type="text" maxlength="7" spellcheck="false" autocomplete="off" aria-label="${t('十六进制色值','Hex color')}" aria-describedby="themeNote">
        </div>
        <h3 id="themeToneTitle">${t('背景亮度','Background')}</h3>
        <div class="themeTones" role="group" aria-labelledby="themeToneTitle">
          ${tones.map(([id,zh,en,bg])=>`<button data-tone="${id}" style="--sample:${bg}"><i></i>${t(zh,en)}</button>`).join('')}
        </div>
        <p id="themeNote" role="status"></p>
      </div>
      <div class="themeActions">
        <button class="subtle" id="themeReset">${t('恢复默认','Reset defaults')}</button>
        <button class="outline" id="themeCancel">${t('取消','Cancel')}</button>
        <button class="solid" id="themeSave">${t('保存主题','Save theme')}</button>
      </div>`;
    document.body.append(el);
    function preview(typing=false){
      const effective=apply(draft);
      for(const b of el.querySelectorAll('[data-swatch]')) b.setAttribute('aria-pressed',String(b.dataset.swatch===draft.color));
      for(const b of el.querySelectorAll('[data-tone]')) b.setAttribute('aria-pressed',String(b.dataset.tone===draft.tone));
      $('customAccent').value=draft.color;
      if(!typing) $('customHex').value=draft.color.toUpperCase();
      $('customHex').removeAttribute('aria-invalid');
      $('themeSave').disabled=false;
      const value=effective.toUpperCase();
      $('themeNote').textContent=effective===draft.color?
        t('实时预览。保存后，此设备上的当前客户端将记住选择。','Live preview. Save to remember this theme in this app or browser.'):
        t('为确保文字清晰，强调色已自动提亮至 '+value+'。','Accent lightened to '+value+' for readable text.');
    }
    for(const b of el.querySelectorAll('[data-swatch]')) b.onclick=()=>{
      draft.color=b.dataset.swatch;
      preview();
    };
    for(const b of el.querySelectorAll('[data-tone]')) b.onclick=()=>{
      draft.tone=b.dataset.tone;
      preview();
    };
    $('customAccent').oninput=e=>{
      draft.color=e.target.value.toLowerCase();
      preview();
    };
    $('customHex').oninput=e=>{
      const value=e.target.value.replace(/^#/,'').toLowerCase();
      if(!hex.test('#'+value)){
        $('themeSave').disabled=true;
        e.target.setAttribute('aria-invalid','true');
        $('themeNote').textContent=t('请输入六位十六进制色值，例如 #64F0C0。','Enter a six-digit hex color, e.g. #64F0C0.');
        return;
      }
      draft.color='#'+value;
      preview(true);
    };
    $('themeReset').onclick=()=>{draft={...defaults};preview();};
    $('themeSave').onclick=()=>{
      try {
        localStorage.setItem(key,JSON.stringify(draft));
        saved={...draft};
        el.close();
      } catch {
        $('themeNote').textContent=t('无法写入本地设置，请检查浏览器存储权限。','Could not save. Check local storage permissions.');
      }
    };
    $('themeCancel').onclick=$('themeExit').onclick=()=>el.close();
    el.onclose=()=>{
      draft=null;
      apply(saved);
      el.remove();
      panel=null;
    };
    preview();
    el.showModal();
    el.querySelector('[data-swatch][aria-pressed=true]')?.focus();
    return el;
  }
  window.openThemeStudio=()=>{
    if(panel) return;
    draft={...saved};
    panel=studio();
  };
  window.addEventListener('storage',event=>{
    if(event.key!==key && event.key!==null) return;
    saved=read();
    if(!draft) apply(saved);
  });
})();
