'use strict';

// Keep the scrollbar proportional to the complete filtered library while
// retaining actual DOM nodes (including a playing hover preview) across scrolls.
(() => {
  function range(total, columns, pitch, top, height) {
    const rows=Math.ceil(total/columns);
    const first=Math.min(Math.max(0,rows-1),Math.max(0,Math.floor(-top/pitch)-3));
    const last=Math.min(rows,Math.max(first+1,Math.ceil((height-top)/pitch)+3));
    return {start:first*columns, end:Math.min(total,last*columns),
      before:first*pitch, after:(rows-last)*pitch};
  }
  if(typeof module==='object') {module.exports={range};return;}
  let active, frame;
  const templates = new WeakMap();
  const observer=new ResizeObserver(()=>measure());
  function measure() {
    if(!active) return;
    const {el}=active;
    const style=getComputedStyle(el);
    const columns=Math.max(1,style.gridTemplateColumns.split(' ').length);
    const width=parseFloat(style.gridTemplateColumns);
    if(!width || !el.clientWidth) return;
    const row=el.classList.contains('list')?(innerWidth<=700?88:106):Math.ceil(width*9/16)+108;
    active.pitch=row+parseFloat(style.rowGap);
    active.columns=columns;
    el.style.gridAutoRows=row+'px';
    active.last=null;
    paint();
  }
  function paint() {
    frame=null;
    if(!active || !active.pitch) return;
    const {el,items,render,columns,pitch,last}=active;
    const bounds=range(items.length,columns,pitch,el.getBoundingClientRect().top,innerHeight);
    if(last && bounds.start===last.start && bounds.end===last.end) return;
    active.last=bounds;
    const nodes=new Map([...el.children].map(node=>[Number(node.dataset.rowIndex),node]));
    for(const [i,node] of nodes) if(i<bounds.start || i>=bounds.end) node.remove();
    let ref=el.firstElementChild;
    for(let i=bounds.start;i<bounds.end;i++) {
      const old=nodes.get(i);
      if(old && !active.changed){ref=old.nextElementSibling;continue;}
      const html=render(items[i]);
      if(old && templates.get(old)===html){
        old.setAttribute('aria-setsize',items.length);
        ref=old.nextElementSibling;
        continue;
      }
      const section=document.createElement('template');
      section.innerHTML=html;
      const node=section.content.firstElementChild;
      templates.set(node,html);
      node.dataset.rowIndex=i;
      node.setAttribute('aria-posinset',i+1);
      node.setAttribute('aria-setsize',items.length);
      if(old){old.replaceWith(node);ref=node.nextElementSibling;}
      else el.insertBefore(node,ref);
    }
    active.changed=false;
    el.style.paddingTop=bounds.before+'px';
    el.style.paddingBottom=bounds.after+'px';
    window.clipDesktop?.paintRows();
  }
  function clear(){
    if(frame) cancelAnimationFrame(frame);
    frame=null;
    if(!active) return;
    observer.disconnect();
    const {el}=active;
    el.style.paddingTop=el.style.paddingBottom=el.style.gridAutoRows='';
    el.classList.remove('windowed');
    active=null;
  }
  function show(el,items,render){
    if(active && active.el===el) {
      Object.assign(active,{items,render,changed:true});
      measure();
      return;
    }
    clear();
    active={el,items,render};
    el.replaceChildren();
    el.classList.add('windowed');
    observer.observe(el);
    measure();
  }
  addEventListener('scroll',()=>{if(active && !frame) frame=requestAnimationFrame(paint);},{passive:true});
  addEventListener('resize',measure);
  window.clipGrid={show,measure,clear};
})();
