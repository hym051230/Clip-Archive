'use strict';

const $ = id => document.getElementById(id);
const all = selector => [...document.querySelectorAll(selector)];
const paths = {
  trash:'M3 6h18M9 6V3h6v3M5 6l1 15h12l1-15M10 10v7m4-7v7',
  magic:'M4 17l10-10 3 3L7 20H4ZM11 10l3 3M6 2v6M3 5h6M19 14v6m-3-3h6M19 2v4m-2-2h4',
  rail:'M4 3h16q1 0 1 1v16q0 1-1 1H4q-1 0-1-1V4q0-1 1-1M9 3v18',
  command:'M9 9V6a3 3 0 1 0-3 3h12a3 3 0 1 0-3-3v12a3 3 0 1 0 3-3H6a3 3 0 1 0 3 3V9',
  checklist:'M9 6h12M9 12h12M9 18h12M2 6l1.5 1.5L6 4M2 12l1.5 1.5L6 10M2 18l1.5 1.5L6 16',
  tasks:'M3 12a9 9 0 1 0 9-9M3 4v4h4M4 8a9 9 0 0 1 8-5M12 7v5l3 2',
  peek:'M2 12Q12 -3 22 12Q12 27 2 12ZM15 12a3 3 0 1 1-6 0 3 3 0 1 1 6 0',
  bookmark:'M5 4a1 1 0 0 1 1-1h12a1 1 0 0 1 1 1v17l-7-5-7 5z',
  tick:'m4 12 5 5L20 6',
  organize:'M3 5h18v4H3z M5 9v10q0 1 1 1h12q1 0 1-1V9 M9 13h6',
  chart:'M3 3v18h18M8 16v-5m5 5V4m5 12V8',
  palette:'M12 3a9 9 0 0 0 0 18c4 0-1-5 4-5 4 0 5-2 5-5a9 9 0 0 0-9-8ZM7 11h.5M10 7h.5M15 7h.5M17 11h.5',
  film:'M5 3h14a2 2 0 0 1 2 2v14a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2ZM7 3v18M17 3v18M3 8h4m-4 8h4M17 8h4m-4 8h4M3 12h18',
  music:'M9 18V5l12-2v13M9 9l12-2M9 18a3 3 0 1 1-6 0 3 3 0 1 1 6 0ZM21 16a3 3 0 1 1-6 0 3 3 0 1 1 6 0Z',
  trophy:'M6 3h12v6a6 6 0 0 1-12 0V3ZM6 5H2v2q0 5 5 5M18 5h4v2q0 5-5 5M12 15v6M8 21h8',
  search:'M17 17l4 4 M19 11a8 8 0 1 1-16 0a8 8 0 1 1 16 0',
  folder:'M3 6q0-2 2-2h5l2 3h8q2 0 2 2v9q0 2-2 2H4q-2 0-2-2V6Z',
  folderPlus:'M2 6q0-2 2-2h6l2 3h8q2 0 2 2v9q0 2-2 2H4q-2 0-2-2V6Z M9 13.5h6 M12 10.5v6',
  drive:'M2 13l3-9h14l3 9v5a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2z M2 13h20 M6 16.5h.4 M10 16.5h.4',
  external:'M8 5H4v15h15v-4 M13 4h7v7 M20 4 10 14',
  refresh:'M20 10a8 8 0 0 0-14-4L3 9 M3 4v5h5 M4 14a8 8 0 0 0 14 4l3-3 M16 15h5v5',
  library:'M3 8q0-2 2-2h14q2 0 2 2v11q0 2-2 2H5q-2 0-2-2z M6 2.5h12 M10 10.5l5 3-5 3z',
  layers:'M12 3 2 8l10 5 10-5z M2 12l10 5 10-5 M2 16l10 5 10-5',
  heart:'M20.6 5.8a5.5 5.5 0 0 0-7.8 0l-.8.9-.9-.9a5.5 5.5 0 0 0-7.8 7.8l8.7 8 8.6-8a5.5 5.5 0 0 0 0-7.8Z',
  grid:'M3 3h7v7H3z M14 3h7v7h-7z M3 14h7v7H3z M14 14h7v7h-7z',
  list:'M3 5h2 M9 5h12 M3 12h2 M9 12h12 M3 19h2 M9 19h12',
  filter:'M3 7h4m5 0h9M3 17h9m5 0h4 M12 7a2.5 2.5 0 1 1-5 0 2.5 2.5 0 1 1 5 0 M17 17a2.5 2.5 0 1 1-5 0 2.5 2.5 0 1 1 5 0',
  sort:'M3 6h12 M3 12h9 M3 18h5 M18 9v11l-3-3 M21 17l-3 3',
  down:'m6 9 6 6 6-6', left:'m15 5-7 7 7 7',right:'m9 5 7 7-7 7', x:'M6 6l12 12 M18 6 6 18',
  play:'M6 4q0-1.5 1.5-.7l13 8q1 .7 0 1.4l-13 8Q6 21.5 6 20Z',
  cut:'M21 4 8.6 16.4M9 8.5l3 3m3 3 6 6 M10 6.5a3.5 3.5 0 1 1-7 0 3.5 3.5 0 1 1 7 0 M10 18a3.5 3.5 0 1 1-7 0 3.5 3.5 0 1 1 7 0',
  download:'M12 3v12m-5-5 5 5 5-5 M3 15v4q0 2 2 2h14q2 0 2-2v-4',
  target:'M20 12a8 8 0 1 1-16 0 8 8 0 1 1 16 0 M12 1v5m0 12v5M1 12h5m12 0h5M11 12h2',
  clock:'M21 12a9 9 0 1 1-18 0 9 9 0 1 1 18 0 M12 6v6l4 2',
  calendar:'M3 6q0-2 2-2h14q2 0 2 2v13q0 2-2 2H5q-2 0-2-2z M3 10h18M7 2v4m10-4v4',
  apex:'M12 2 1 21h7l2-3H7L12 9l5 9h-3l2 3h7z',
  nvidia:'M4 5h16v14H4z M1 9h3m-3 6h3M20 9h3m-3 6h3M9 2v3m6-3v3M9 19v3m6-3v3M10 9l5 3-5 3z',
  medal:'M3 4h6l3 5 3-5h6l-5 8a6 6 0 1 1-8 0z M14.4 16a2.4 2.4 0 1 0-4.8 0 2.4 2.4 0 1 0 4.8 0',
  outplayed:'M12 1a11 11 0 1 0 0 22 11 11 0 1 0 0-22 M10 7l7 5-7 5z',
  bolt:'M14 1 3 14h8l-1 9 11-13h-8z'
};
const icon = name => `<svg class="icon ${name}" viewBox="0 0 24 24" aria-hidden="true"><path fill-rule="evenodd" d="${paths[name]}"/></svg>`;
all('i[data-icon]').forEach(el => el.outerHTML = icon(el.dataset.icon));
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const num = n => n.toLocaleString('en-US');
const two = n => String(n).padStart(2,'0');
const gameName = c => c.game === 'r6' ? 'Rainbow Six Siege' : 'Apex Legends';
const size = bytes => bytes >= 1e9 ? `${(bytes / 1e9).toFixed(1)} GB` : `${(bytes / 1e6).toFixed(1)} MB`;
function time(n) {
  const t = Math.floor(n);
  return (t >= 3600 ? `${Math.floor(t/3600)}:` : '') + two(Math.floor(t/60)%60) + ':' + two(t%60);
}
const recorded = c => c.recordedAt || c.mtime;
function date(c, full=false) {
  const d = new Date(recorded(c)*1000);
  return (full ? d.getFullYear()+'.' : '') + `${two(d.getMonth()+1)}.${two(d.getDate())}  ${two(d.getHours())}:${two(d.getMinutes())}`;
}
async function api(route, body) {
  const r = await fetch('/api/' + route, body === undefined ? {} :
    {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(body)});
  const data = await r.json();
  if (!r.ok) throw new Error(t(data.error));
  return data;
}
let toastTimer;
function toast(text) {
  const el = $('message');
  (document.querySelector('dialog[open]') || document.body).append(el);
  el.textContent = text;
  el.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => el.hidden = true, 2900);
}
const handle = error => toast(error instanceof TypeError ? t('连接已中断，请重新启动 Clip Archive。') : error.message);
const sections = {all:'全部高光',favorite:'我的收藏',vision:'画面补全',duplicate:'重复片段',apex:'Apex Legends',r6:'Rainbow Six Siege',Medal:'Medal',Outplayed:'Outplayed',NVIDIA:'NVIDIA 即时重放'};
const recorders=['Medal','Outplayed','NVIDIA'];
sections.pending='待确认标签';
sections.weekly='每周最佳高光';
const fields = ['game','source','map','character','rank','matchType','kills','lengthFilter','bytesFilter'];
const rankTiers = ['新秀','青铜','白银','黄金','铂金','钻石','大师','猎杀者'];
// The filter groups all divisions. The editor and search keep the full rank.
const rankText = c => c.game==='apex' ? (c.rank||'') : '';
const apexQueueName = c => c.game==='apex' && c.matchType==='ranked'?t('排位'):
  c.game==='apex' && c.matchType==='unranked'?t('非排位'):'';
function showMatchType(c,reset=false){
  const select=$('editMatchType');
  $('matchTypeField').hidden=select.disabled=c.game!=='apex';
  if(select.disabled)return;
  const manual=c.matchTypeSource==='manual';
  const reason=({recorder:t('录制信息','Recorder'),label:t('标题或文件名','Title or filename'),
    rank:t('段位'),unknown:''})[c.matchTypeSource];
  select.options[0].textContent=manual?t('恢复自动'):
    [t('自动'),apexQueueName(c)||t('未识别'),reason].filter(Boolean).join(' · ');
  const value=manual?c.matchType:'';
  if(reset || select.dataset.saved===select.value)select.value=value;
  select.dataset.saved=value;
}
const tier = c => rankText(c).normalize('NFKC').replace(/\s*(?:I{1,3}|IV|[1-4])$/i,'').trim();
const pageSize = 48;
const selectedTags=new Set();
let tagsExpanded=false;
let clips = [], roots = [], revision = -1, section = 'all', page = 1, featured = 0;
let filteredClips = [], insightIds = null;
let active, selectedEnd, currentJob = {}, dismissed = false, scanning = false;
const matchesSection = (c,key) => key === 'all' || (key === 'favorite' && c.favorite) ||
  (key === 'vision' && Object.keys(c.vision||{}).length>0) ||
  (key === 'pending' && c.pending) ||
  (key === 'weekly' && window.ClipInsights.eligible(c) && recorded(c)>0) ||
  (key === 'duplicate' && c.duplicate) || c.game === key || c.source === key;
const heart = c => `<button class="heart-btn ${c.favorite?'saved':''}" data-fav="${c.id}" aria-label="${c.favorite?t('取消收藏'):t('收藏')}" title="${c.favorite?t('取消收藏'):t('收藏')}">${icon('heart')}</button>`;
const badge = c => `<span class="game ${c.game}">${c.game === 'apex'?icon('apex'):'6'}</span>`;
const sourceIcon = c => icon(c.source === '本地'?'drive':c.source.toLowerCase());
const killLabel=n=>t(n+' 击杀',n+(n===1?' kill':' kills'));
const scoreLabel=n=>t(n+' 分',n+' pts');
const segmentLabel=n=>t(n+' 段',n+(n===1?' segment':' segments'));
const kills = c => c.kills == null ? '' : `<span class="stat">${icon('target')}${killLabel(c.kills)}</span>`;
const clipStats = c => [t('片段内 ','In clip · ')+killLabel(c.clipKills),
  c.game==='apex' && c.damageDelta!=null ? '+'+num(c.damageDelta)+t(' 伤害',' damage'):''].filter(Boolean).join(' · ');
const imageUrl = (c,kind) => `/${kind}/${c.id}?v=${c.mtime}`;
function updateSidebar() {
  all('[data-nav]').forEach(b => {
    const key = b.dataset.nav;
    b.classList.toggle('current', key === section && $('autoPage').hidden);
    const items=clips.filter(c => matchesSection(c,key));
    b.querySelector('small').textContent = num(key==='weekly'?pickCount(weeklyPicks(items)):items.length);
  });
  const bytes = clips.reduce((n,c) => n+c.size, 0);
  const hours = clips.reduce((n,c) => n+c.duration, 0)/3600;
  $('totalSize').textContent = size(bytes);
  $('used').style.width = (100*clips.filter(c => c.game === 'apex').reduce((n,c) => n+c.size,0)/(bytes||1))+'%';
  $('storageLabel').textContent = t(`${num(clips.length)} 个片段  ·  ${hours.toFixed(1)} 小时`,`${num(clips.length)} clips · ${hours.toFixed(1)} h`);
  $('storageLabel').parentElement.title = t('按体积分布 · 绿色为 Apex，蓝色为 R6');
}
function choices() {
  const game=$('game').value;
  const valid=clips.filter(c=>!game || c.game===game);
  const titles={map:'全部地图',character:'全部角色',rank:'全部段位'};
  $('rankFilter').hidden=$('rank').disabled=game==='r6';
  $('matchTypeFilter').hidden=$('matchType').disabled=game==='r6';
  for (const [key,title] of Object.entries(titles)) {
    const values = [...new Set(valid.map(c=>key==='rank'?tier(c):c[key]).filter(Boolean))].sort((a,b)=>a.localeCompare(b,'zh'));
    const select = $(key), previous = select.value;
    if (key==='rank') {
      const order=s=>rankTiers.includes(s)?rankTiers.indexOf(s):rankTiers.length;
      values.sort((a,b)=>order(a)-order(b));
    }
    select.replaceChildren(new Option(t(title),''), ...values.map(s=>new Option(key==='rank'?t(s):s,s)));
    if (key==='rank' && !select.disabled) select.add(new Option(t('未标注'),'__empty__'));
    if (!select.disabled && previous) {
      if(![...select.options].some(o=>o.value===previous))select.add(new Option(previous,previous));
      select.value=previous;
    }
  }
}
function renderHero(results) {
  const hero = $('spotlight');
  hero.hidden = !!insightIds || !results.length || page>1 || !!$('query').value.trim() || section==='duplicate' || section==='weekly' ||
    !!selectedTags.size || fields.some(k=>!$(k).disabled && $(k).value);
  if (hero.hidden) return;
  const group = window.ClipInsights.featured(results);
  if(!group.length){hero.hidden=true;hero.replaceChildren();featured=0;return;}
  featured %= group.length;
  const c = group[featured];
  const meta = [date(c,true), c.map, c.character, apexQueueName(c), t(rankText(c))].filter(Boolean).map(esc).join(' <em>·</em> ');
  hero.innerHTML = `
    <img class="cover" src="${imageUrl(c,'poster')}" alt="" fetchpriority="high">
    <div class="hero-body">
      <div class="eyebrow">${icon('bolt')}${t('高光回放')}<span></span>${sourceIcon(c)}${esc(t(c.source))}</div>
      <div class="hero-title ${c.game}">${gameName(c)}</div>
      <div class="hero-performance"><span class="stat">${icon('target')}${clipStats(c)}</span><em>·</em>${icon('clock')}${time(c.duration)}</div>
      <div class="hero-meta">${meta}</div>
      <div class="row">
        <button class="solid" data-play="${c.id}">${icon('play')}${t('播放片段')}</button>
        <button class="glass" data-trim="${c.id}">${icon('cut')}${t('裁剪导出')}</button>${heart(c)}
      </div>
    </div>
    ${group.length>1?`<div class="carousel"><div class="dots">${group.map((r,i)=>`<button aria-label="${t('第 '+(i+1)+' 条回放','Clip '+(i+1))}" class="${i===featured?'active':''}" aria-pressed="${i===featured}" title="${esc(r.title)}" data-slide="${i}"><img alt="" src="${imageUrl(r,'thumb')}"><small>${r.clipKills}K</small></button>`).join('')}</div>
      <span class="hero-index">${two(featured+1)} <em>/ ${two(group.length)}</em></span>
      <button class="glass" data-slide="${(featured+group.length-1)%group.length}" aria-label="${t('上一条')}">${icon('left')}</button>
      <button class="glass" data-slide="${(featured+1)%group.length}" aria-label="${t('下一条')}">${icon('right')}</button></div>`:''}`;
}
function card(c,place=0) {
  const labels = [t(rankText(c)), c.map, c.character].filter(s=>s && !c.title.toLowerCase().includes(s.toLowerCase())).map(esc);
  if(!labels.length && !/\d\d:\d\d/.test(c.title)) labels.push(date(c));
  const group = section==='duplicate' ? `<span>${t('组','Group')} ${esc(c.duplicate.slice(0,6))}</span>` : '';
  const tags=(c.tags||[]).filter(tag=>tag!==c.kills+'杀').map(tag=>c.tagEdits==null?t(tag):tag);
  const queue=apexQueueName(c);
  if(queue && !tags.includes(queue))tags.unshift(queue);
  const ribbon=place?`<strong class="place" aria-label="${t('当周第 '+place+' 名','Weekly rank '+place)}">#${place}</strong>`:'';
  return `<article data-clip="${c.id}">
    <button class="card" data-play="${c.id}">
      <span class="still">
        <img loading="lazy" decoding="async" src="${imageUrl(c,'thumb')}" alt="">
        <span class="source-tag">${ribbon}${sourceIcon(c)}${esc(t(c.source))}</span>
        <span class="duration">${c.rating!=null?`<em class="rating">${scoreLabel(c.rating)}</em>`:''}${Object.keys(c.vision||{}).length?icon('bolt'):''}${time(c.duration)}</span>
        <span class="play-on-hover">${icon('play')}</span>
      </span>
      <span class="caption">
        <b title="${esc(c.title)}">${badge(c)}<span>${esc(c.title)}</span></b>
        <span class="subline">${place?`<span class="stat">${icon('target')}${clipStats(c)}</span>`:group+(labels.length?`<span title="${labels.join(' · ')}">${labels.join(' · ')}</span>`:'')+kills(c)}<span>${size(c.size)}</span></span>
        ${tags.length?`<span class="tagline" title="${esc(tags.join(' · '))}">${tags.slice(0,3).map(t=>`<span>${esc(t)}</span>`).join('')}</span>`:''}
      </span>
    </button>
    ${heart(c)}
    <button class="clip-pick" data-pick="${c.id}" aria-label="${t('多选片段')}" title="${t('多选片段')}">${icon('tick')}</button>
    <button class="clip-peek" data-peek="${c.id}" title="${t('快速预览 · 空格','Quick view · Space')}" aria-label="${t('快速预览','Quick view')}">${icon('peek')}</button>
    <button class="clip-cut" data-trim="${c.id}" title="${t('裁剪导出')}" aria-label="${t('裁剪导出')}">${icon('cut')}</button>
  </article>`;
}
// Use local calendar dates, including weeks spanning a DST or year boundary.
function monday(date) {
  const d=new Date(date);
  d.setHours(0,0,0,0);
  d.setDate(d.getDate()-(d.getDay()+6)%7);
  return d.getTime();
}
function weeklyPicks(rows) {
  const groups=new Map();
  const sorted=rows.filter(window.ClipInsights.eligible).sort(window.ClipInsights.byHighlight);
  for (const c of sorted) {
    const key=monday(recorded(c)*1000);
    const group=groups.get(key)||[];
    if (group.length===3 || (c.duplicate && group.some(x=>x.duplicate===c.duplicate))) continue;
    group.push(c);
    groups.set(key,group);
  }
  return [...groups].sort(([a],[b])=>b-a);
}
const pickCount=groups=>groups.reduce((n,[,items])=>n+items.length,0);
function weekBlock([key,items]) {
  const start=new Date(key), end=new Date(key), prior=new Date();
  end.setDate(end.getDate()+6);
  prior.setDate(prior.getDate()-7);
  const stamp=d=>`${two(d.getMonth()+1)}.${two(d.getDate())}`;
  const label=key===monday(Date.now())?t('本周'):key===monday(prior)?t('上周'):start.getFullYear()+t(' 年','');
  const span=stamp(start)+' – '+(start.getFullYear()===end.getFullYear()?'':end.getFullYear()+'.')+stamp(end);
  return `<section class="week">
    <h2>${icon('calendar')}${label}<span>${span}</span></h2>
    <div class="week-grid">${items.map((c,i)=>card(c,i+1)).join('')}</div>
  </section>`;
}
function tagBar(rows) {
  const counts=new Map();
  const automatic=new Set();
  for (const c of rows) {
    for (const tag of new Set(c.tags||[])) counts.set(tag,(counts.get(tag)||0)+1);
    if (c.tagEdits==null) for(const tag of c.tags||[]) automatic.add(tag);
  }
  const more=[...counts.keys()].filter(tag=>!selectedTags.has(tag))
    .sort((a,b)=>counts.get(b)-counts.get(a) || a.localeCompare(b,'zh'));
  const tags=[...selectedTags,...(tagsExpanded?more:more.slice(0,8))];
  $('tagBar').hidden=!tags.length;
  $('expandTags').hidden=more.length<=8;
  $('expandTags').textContent=tagsExpanded?t('收起'):t('全部标签')+' · '+counts.size;
  $('expandTags').setAttribute('aria-expanded',String(tagsExpanded));
  $('clearTags').hidden=!selectedTags.size;
  $('battleTags').classList.toggle('expanded',tagsExpanded);
  $('battleTags').innerHTML=tags.map(tag=>`<button data-tag="${esc(tag)}" aria-pressed="${selectedTags.has(tag)}">
    <span>${esc(automatic.has(tag)?t(tag):tag)}</span><small>${num(counts.get(tag)||0)}</small></button>`).join('');
}
$('expandTags').onclick=()=>{tagsExpanded=!tagsExpanded;draw();};
$('clearTags').onclick=()=>{selectedTags.clear();refreshView();};
function toggleTag(tag) {
  if (selectedTags.has(tag)) selectedTags.delete(tag);
  else selectedTags.add(tag);
  refreshView();
}
const normalize=s=>s.normalize('NFKC').toLowerCase().replace(/[-_‐‑‒–—−]/g,'').replace(/(\d)vs(?=\d)/g,'$1v');
const searchIndex=new WeakMap();
function matchesSearch(c,terms) {
  if (!terms.length) return true;
  let words=searchIndex.get(c);
  if (!words) {
    words=normalize([c.title,c.map,c.character,c.game,gameName(c),c.game==='r6'?'彩虹六号 围攻 彩六 R6S':'Apex 英雄',c.source,
    c.source==='NVIDIA'?'shadowplay nvidia app instant replay 即时重放 即时回放 即时重映':'',
    c.character==='Axle'?'Overdrive':'',rankText(c).replace(/\s+/g,''),
    c.path.split(/[\\/]/).pop(), c.kills==null?'':`${c.kills}杀 ${c.kills}击杀 ${c.kills}k`,date(c,true),
    c.keywords,...(c.tags||[]),englishLabel(rankText(c)),c.kills==null?'':c.kills+' kills',
    ...(c.tagEdits==null ? [...(c.weapons||[]),...(c.tags||[]).map(englishLabel)] : [])].join(' '));
    searchIndex.set(c,words);
  }
  return terms.every(t=>{
    if (t==='apex' || t==='r6') return c.game===t;
    const queue=window.ClipLibrary.queueSearch(c,t);
    if(queue!==null)return queue;
    const count=t.match(/^(\d+)(?:k|杀|击杀)$/);
    if (count && c.kills!=null) return c.kills===Number(count[1]);
    return words.includes(t);
  });
}
function draw() {
  const weekly=section==='weekly';
  const terms=normalize($('query').value).split(/[\s,，、]+/).filter(Boolean);
  const filters=fields.map(k=>[k,$(k).value]).filter(([,v])=>v);
  const base=clips.filter(c=>{
    if (insightIds && !insightIds.has(c.id)) return false;
    if (!matchesSection(c,section)) return false;
    if (filters.some(([k,value])=>{
      if (k==='kills' && value==='none') return !c.analyzed || c.clipKills!==0;
      if (k==='lengthFilter') return !c.duration || (value.startsWith('short') ?
        c.duration>=Number(value.slice(5)) : c.duration<=Number(value.slice(4)));
      if (k==='bytesFilter') return c.size<=Number(value)*1000000;
      if (k==='kills') return value==='unknown' ? c.kills!=null : c.kills==null || c.kills<Number(value);
      if (k==='rank') return c.game!=='apex' || (value==='__empty__' ? !!rankText(c) : tier(c)!==value);
      if (k==='matchType') return !window.ClipLibrary.matchesType(c,value);
      return value!==c[k];
    })) return false;
    return matchesSearch(c,terms);
  });
  const selected=[...selectedTags];
  const rows=selected.length?base.filter(c=>selected.every(t=>c.tags?.includes(t))):base;
  tagBar(rows);
  const sorts = {
    recent:(a,b)=>recorded(b)-recorded(a),
    rating:(a,b)=>(b.rating??-1)-(a.rating??-1),
    oldest:(a,b)=>recorded(a)-recorded(b), kills:(a,b)=>(b.kills??-1)-(a.kills??-1),
    longest:(a,b)=>b.duration-a.duration, shortest:(a,b)=>a.duration-b.duration, size:(a,b)=>b.size-a.size
  };
  if (!weekly && sorts[$('sort').value]) rows.sort(sorts[$('sort').value]);
  if (section==='duplicate') rows.sort((a,b)=>a.duplicate.localeCompare(b.duplicate));
  const entries=weekly?weeklyPicks(rows):rows;
  // Keep the entire sorted result set, including rows beyond this page.
  filteredClips=weekly?entries.flatMap(([,items])=>items):entries;
  $('cleanDuplicates').hidden=section!=='duplicate';
  $('montageFiltered').disabled=!filteredClips.length;
  $('removeFiltered').disabled=revision<0||!filteredClips.length;
  $('removeFiltered').querySelector('small').textContent=num(filteredClips.length);
  const perPage=weekly?8:pageSize;
  const pages = Math.max(1,Math.ceil(entries.length/perPage));
  page = Math.max(1,Math.min(page,pages));
  const n = fields.filter(k=>!$(k).disabled && $(k).value).length;
  $('filter').querySelector('span').textContent = t('筛选')+(n?' · '+n:'');
  $('filter').classList.toggle('highlight',!!n || !$('filters').hidden);
  document.querySelector('h1').textContent = t(sections[section]);
  $('count').textContent = num(weekly?pickCount(entries):rows.length);
  $('weeklyNote').hidden=!weekly;
  $('sortLabel').hidden=weekly;
  renderHero(rows);
  $('cards').classList.toggle('weekly',weekly);
  const continuous=!weekly && entries.length>pageSize*2 && !!window.clipGrid;
  if(continuous) window.clipGrid.show($('cards'),entries,card);
  else {
    window.clipGrid?.clear();
    $('cards').innerHTML=entries.slice((page-1)*perPage,page*perPage).map(item=>weekly?weekBlock(item):card(item)).join('');
  }
  window.clipDesktop?.paint();
  $('empty').hidden = !!rows.length;
  if (!rows.length) {
    const empty = !clips.length, filtered = n || terms.length || selected.length;
    const message = empty ? (scanning?t('正在扫描录像…'):t('还没有找到录像')) : filtered ? t('没有匹配的片段') :
      weekly?t('还没有可上榜的高光'):section==='favorite'?t('还没有收藏的片段'):section==='duplicate'?t('没有发现完全相同的录像'):t('暂无片段');
    const hint=!empty && (terms.length || selected.length || weekly)?
      `<p>${weekly?t('每周榜只收录能定位到击杀的片段。请分析画面或在时间轴上标记击杀。','Weekly picks require timed kills. Analyze the footage or mark a kill on the timeline.'):t('可在播放器中分析画面，或手动补充战斗标签。')}</p>`:'';
    const action = empty || (section==='NVIDIA' && !filtered)?`<button class="outline" data-open-folders>${t('选择录像目录')}</button>`:
      filtered?`<button class="outline" data-clear>${t('清空筛选与搜索')}</button>`:`<button class="outline" data-back>${t('浏览全部高光')}</button>`;
    $('empty').innerHTML = icon('library')+`<h2>${message}</h2>${hint}${action}`;
  }
  document.querySelector('footer').hidden = continuous || pages===1;
  $('page').textContent = `${page} / ${pages}`;
  $('prevPage').disabled = page===1;
  $('nextPage').disabled = page===pages;
  window.clipHub?.refresh();
}
function resetFilters() {
  selectedTags.clear();
  tagsExpanded=false;
  fields.forEach(k=>$(k).value='');
  $('query').value='';
  $('sort').value='recent';
  $('game').disabled = ['apex','r6'].includes(section);
  $('source').disabled = recorders.includes(section);
  if ($('game').disabled) $('game').value=section;
  if ($('source').disabled) $('source').value=section;
  choices();
  refreshView();
}
function refreshView() {
  featured=0;
  page=1;
  draw();
}
function navigate(key, selection=null) {
  window.autoWorkspace?.close();
  window.clipHub?.close();
  insightIds=selection;
  $('hubReturn').hidden=!selection;
  section=key;
  $('filters').hidden=true;
  updateSidebar();
  resetFilters();
  window.scrollTo(0,0);
}
function layout(mode) {
  $('cards').classList.remove('grid','list');
  $('cards').classList.add(mode);
  $('cards').classList.toggle('weekly',section==='weekly');
  all('[data-layout]').forEach(b => b.classList.toggle('on',b.dataset.layout===mode));
  localStorage.setItem('layout',mode);
  window.clipGrid?.measure();
}
layout(localStorage.getItem('layout')==='list'?'list':'grid');
$('filter').onclick = () => {
  $('filters').hidden = !$('filters').hidden;
  draw();
};
for(const key of [...fields,'sort']) $(key).onchange = () => {
  if (key==='game') {
    for(const name of ['map','character','rank','matchType']) $(name).value='';
    choices();
  }
  refreshView();
};
let searchDelay;
$('query').oninput = () => {
  clearTimeout(searchDelay);
  const run=()=>{refreshView();window.scrollTo(0,0);};
  if(clips.length>1000) searchDelay=setTimeout(run,100); else run();
};
$('reset').onclick = resetFilters;
$('prevPage').onclick = () => {page--;draw();window.scrollTo(0,0);};
$('nextPage').onclick = () => {page++;draw();window.scrollTo(0,0);};
document.addEventListener('click', event => {
  const b = event.target.closest('button');
  if (!b) return;
  const d = b.dataset;
  if ('nav' in d) navigate(d.nav);
  if ('tag' in d) toggleTag(d.tag);
  if ('layout' in d) layout(d.layout);
  if ('back' in d) navigate('all');
  if ('clear' in d) resetFilters();
  if ('openFolders' in d) openSettings();
  if ('slide' in d) {featured=Number(d.slide);renderHero(filteredClips);}
  if ('close' in d) b.closest('dialog').close();
  if (d.fav) favorite(d.fav).catch(handle);
  if (d.play || d.trim) openClip(d.play || d.trim, !!d.trim);
});
document.addEventListener('error', e => {
  if (e.target.tagName==='IMG') {
    e.target.hidden=true;
    e.target.closest('.still')?.classList.add('missing');
  }
},true);

// Only modified fields become local overrides. The recording software may add more tags later.
async function edit(c,fields) {
  const updated = await api('edit',{id:c.id, fields});
  client.edited();
  Object.assign(c, updated);
  const row = clips.find(v=>v.id===c.id);
  if (row) {Object.assign(row,updated);searchIndex.delete(row);}
  updateSidebar();
  if ('map' in fields || 'character' in fields || 'rank' in fields) choices();
  draw();
}
const savingFavorites=new Set();
async function favorite(key) {
  const c=clips.find(v=>v.id===key);
  if (!c || savingFavorites.has(key)) return;
  savingFavorites.add(key);
  try {
    await edit(c,{favorite:!c.favorite});
    if (active?.id===key) {active.favorite=c.favorite;setHeart();}
    toast(c.favorite?t('已加入收藏'):t('已取消收藏'));
  } finally { savingFavorites.delete(key); }
}
function setHeart() {
  $('fav').innerHTML=icon('heart');
  $('fav').classList.toggle('saved',active.favorite);
  $('fav').title=active.favorite?t('取消收藏'):t('收藏');
  $('fav').setAttribute('aria-label',$('fav').title);
}
$('fav').onclick=()=>favorite(active.id).catch(handle);
$('reveal').onclick=()=>api('reveal',{id:active.id}).catch(handle);
$('openExports').onclick=()=>api('exports',{}).catch(handle);
function updateTagMode() {
  const dirty=$('editTags').value!==$('editTags').defaultValue;
  const manual=active.tagEdits!=null;
  $('tagLabel').textContent=t('战斗标签')+' · '+(dirty?t('未保存'):manual?t('手动'):t('自动'));
  $('autoTags').hidden=!(dirty || manual);
  $('tagHelp').textContent=dirty && !$('editTags').value.trim()?
    t('保存后清空战斗标签，可随时恢复自动识别。'):t('用空格或逗号分隔。修改后将替代自动标签。');
}
function combatInfo(c,reset=false) {
  const stats=[];
  if(c.clipKills>0) stats.push(clipStats(c));
  if(c.game==='apex'){
    if(c.damageDelta!=null){
      if(!c.clipKills)stats.push(t('片段伤害 ','Clip damage ')+'+'+num(c.damageDelta));
      stats.push(t('右上角 ','HUD ')+num(c.damageStart)+' → '+num(c.damageEnd));
    }else stats.push(c.damageChecked?t('片段伤害未能确认','Clip damage uncertain'):t('片段伤害待分析','Clip damage pending'));
  }
  if (c.health!=null) stats.push(t('最低血量约 ','Lowest HP ≈ ')+c.health+'%');
  if (c.weapons?.length) stats.push(t('识别武器 ','Weapons ')+ c.weapons.join(' / '));
  $('combatStats').hidden=!stats.length;
  $('combatStats').textContent=stats.join('　·　');
  const input=$('editTags');
  // A tag with spaces would be split on the next manual edit.
  const value=c.tagEdits??(c.tags||[]).map(tag=>t(tag).replace(/ /g,'-')).join(t('，',', '));
  if (reset || input.value===input.defaultValue) input.value=value;
  input.defaultValue=value;
  updateTagMode();
}
$('editTags').oninput=updateTagMode;
$('autoTags').onclick=async()=>{
  const target=active;
  $('autoTags').disabled=true;
  try {
    if (target.tagEdits!=null) await edit(target,{tagEdits:null});
    if (active!==target) return;
    combatInfo(target,true);
    toast(t('已恢复自动标签'));
  } catch(error){handle(error);}
  finally {$('autoTags').disabled=false;}
};
function storedRank(entered) {
  const known=rankTiers.find(name=>englishLabel(name).toLowerCase()===entered.split(' ')[0].toLowerCase());
  const division=known?entered.slice(englishLabel(known).length):'';
  return known && /^(?: [IVⅠⅡⅢⅣ1-4]+)?$/i.test(division)?known+division.toUpperCase():entered;
}
$('labels').onsubmit=async e=>{
  e.preventDefault();
  const target=active;
  const fields = {title:$('title').value.trim(), map:$('editMap').value.trim(),
    character:$('editCharacter').value.trim(),kills:$('editKills').value===''?null:Number($('editKills').value)};
  const rank=$('editRank');
  if (active.game==='apex' && rank.value.trim()!==rank.defaultValue) {
    fields.rank=storedRank(rank.value.trim());
  }
  const tags=$('editTags');
  if (tags.value.trim()!==tags.defaultValue) fields.tagEdits=tags.value.trim();
  for (const key of Object.keys(fields)) if (fields[key]===active[key]) delete fields[key];
  const queue=$('editMatchType');
  if (active.game==='apex' && queue.value!==queue.dataset.saved) fields.matchType=queue.value||null;
  try {
    if(Object.keys(fields).length) await edit(target,fields);
    if (active!==target) return;
    if ('tagEdits' in fields) combatInfo(target,true);
    if ('rank' in fields) rank.defaultValue=t(rankText(active));
    showMatchType(active,true);
    $('clipTitle').textContent=active.title;
    await loadCuts();
    toast(t('已保存到本地库'));
  } catch(error) {handle(error);}
};
const player=$('player');
function openClip(id, trim, focus=null) {
  active = clips.find(c=>c.id===id);
  if (!active) return;
  const c=active;
  $('clipTitle').textContent=c.title;
  $('info').innerHTML=`${badge(c)} ${gameName(c)} <span>·</span> ${esc(t(c.source))}<br><span>${date(c,true)}　·　${size(c.size)}　·　${time(c.duration)}</span>`;
  $('title').value=c.title;
  $('editMap').value=c.map;
  $('editCharacter').value=c.character;
  $('editKills').value=c.kills??'';
  combatInfo(c,true);
  const apex=c.game==='apex';
  $('characterLabel').textContent=apex?t('角色 · 左下角本人头像'):t('干员');
  $('rankField').hidden=$('editRank').disabled=!apex;
  showMatchType(c,true);
  $('editRank').value=$('editRank').defaultValue=t(rankText(c));
  if (apex) {
    const values=new Set([...rankTiers,...clips.map(rankText).filter(Boolean)].map(v=>t(v)));
    $('ranks').replaceChildren(...[...values].map(v=>new Option(v,v)));
  }
  for (const key of ['map','character']) {
    const values=[...new Set(clips.filter(x=>x.game===c.game).map(x=>x[key]).filter(Boolean))];
    $(key+'s').replaceChildren(...values.map(v=>new Option(v,v)));
  }
  $('reveal').title=c.path;
  resetAudio();
  $('clipAspect').value='source';
  $('clipFit').value='blur';
  $('clipFit').disabled=true;
  $('limit').value = lastStatus?.settings?.recorders?.[c.source]?.limit || localStorage.getItem('limit') || '10';
  setHeart();
  selectedEnd=null;
  $('videoError').hidden=true;
  player.poster=imageUrl(c,'poster');
  window.clipPlayback?.open(c, !trim);
  player.src='/video/'+id;
  $('editor').showModal();
  $('editor').scrollTop=0;
  $('clipDetails').scrollTop=0;
  resetTime();
  window.clipTimeline?.open(c,focus);
  initCuts();
  window.clipDrafts?.open(c);
  if (!trim) player.play().catch(()=>{});
  loadAudio(id);
  showJob();
}
$('editor').onclose=()=>{
  window.clipDrafts?.close();
  audioRequest++;
  loadingAudio=false;
  window.clipPlayback?.close();
  window.clipStyle?.resetSample();
  window.clipTimeline?.close();
  waiting=null;
  cutRequest++;
  clearSelection();
  active=null;
  player.pause();
  player.removeAttribute('src');
  player.removeAttribute('poster');
  player.load();
  showJob();
};
player.onerror=()=>{if(active && !window.clipPlayback?.fallback()) $('videoError').hidden=false;};
player.onloadedmetadata=()=>{
  if (active && !active.duration && Number.isFinite(player.duration)) {
    active.duration=player.duration;
    resetTime();
    window.clipTimeline?.redraw();
  }
};
function resetTime() {
  const max=Math.round(active.duration*100)/100;
  for (const k of ['start','end','inPoint','outPoint']) $(k).max=max;
  $('start').value=0;
  $('end').value=max;
  setTime('start',0,false);
}
function setTime(key, value, seek=true) {
  clearSelection();
  const max=Number($('end').max);
  const start = key==='start';
  const lower = start ? 0 : Number($('start').value)+.1;
  const upper = start ? Number($('end').value)-.1 : max;
  const val=Math.max(0,Math.min(upper,Math.max(lower,Number(value)||0)));
  $(key).value=Number(val.toFixed(2));
  const a=Number($('start').value), b=Number($('end').value);
  $('inPoint').value=a;
  $('outPoint').value=b;
  $('selection').style.left=(a/(max||1)*100)+'%';
  $('selection').style.right=((1-b/(max||1))*100)+'%';
  $('length').textContent=t('已选 ','Selected ')+(b-a).toFixed(2)+' '+t('秒');
  window.clipTimeline?.selection?.();
  selectedEnd=null;
  if (seek) {player.pause();player.currentTime=val;}
  window.clipDrafts?.changed();
}
for(const [key,range] of [['start','inPoint'],['end','outPoint']]){
  $(key).onchange=e=>setTime(key,e.target.value);
  $(range).oninput=e=>setTime(key,e.target.value);
}
$('markIn').onclick=()=>setTime('start',player.currentTime,false);
$('markOut').onclick=()=>setTime('end',player.currentTime,false);
$('allTime').onclick=resetTime;
let selectedCut=null, previewIndex=-1, mode='full', trackOptions=[], trackTouched=false, previewFrame=null;
let audioRequest=0, loadingAudio=false, sourceChoice=null;
function describeAudio(){
  const source=active?.source;
  $('sourceAudio').hidden=!['Medal','Outplayed','NVIDIA'].includes(source);
  $('useSourceAudio').hidden=loadingAudio || (!trackTouched && !!sourceChoice);
  const labels={auto:t('智能推荐','Recommended'),first:t('音轨 1','Track 1'),game:t('仅游戏声音','Game only'),
    custom:t('自定义混音','Custom mix'),mute:t('静音','Mute')};
  const caption=trackTouched?t('本片已改选','Clip override'):labels[sourceChoice?.mode];
  $('editAudioProfile').textContent=t('音轨偏好','Audio preferences')+(caption?' · '+source+' · '+caption:'');
}
function renderAudio() {
  describeAudio();
  window.clipTimeline?.audio();
  const option=trackOptions.find(o=>o.index===Number($('audio').value));
  const muted=$('audio').value==='-1';
  $('normalize').disabled=muted;
  const notes={
    noGame:t('未识别到独立游戏音轨，导出将静音。','No separate game track identified. Export will be muted.'),
    silentMix:t('可用音轨的音量均为 0%，导出将静音。','All available tracks are at 0%. Export will be muted.'),
    noAudio:t('原片没有可用音轨。','No audio tracks available.'),
    tooMany:t('超过 12 条音轨，自定义混音不适用，导出将静音。','More than 12 tracks. Custom mix is unavailable. Export will be muted.'),
    first:t('音轨 1 可能包含麦克风和队伍语音。','Track 1 may include your microphone and team chat.')
  };
  const hint=trackTouched?null:notes[sourceChoice?.reason];
  $('trackInfo').textContent=loadingAudio?t('正在分析音轨…'):hint?hint:muted?t('导出时移除所有声音。'):
    (t(option?.reason) || t('正在分析音轨…'))+' '+t('预览使用原片默认音轨。');
  window.clipPlayback?.tracks(trackOptions);
  if(loadingAudio) $('audio').disabled=true;
}
function resetAudio() {
  trackOptions=[];
  sourceChoice=null;
  loadingAudio=true;
  trackTouched=false;
  $('audio').replaceChildren(new Option(t('正在分析音轨…'),'-1'));
  $('normalize').checked=localStorage.getItem('normalize')!=='off';
  renderAudio();
}
async function loadAudio(id, reapply=false) {
  const seq=++audioRequest;
  loadingAudio=true;
  $('audio').disabled=$('export').disabled=true;
  $('exportPlayback').inert=true;
  $('useSourceAudio').hidden=true;
  const current=()=>seq===audioRequest && active?.id===id;
  try {
    const r=await fetch('/audio-options/'+id+'?selection=1');
    if(!r.ok) throw Error();
    const {tracks,selection}=await r.json();
    if(!current()) return;
    if(!tracks || !selection || !(selection.audio===-1 || tracks.some(o=>o.index===selection.audio))) throw Error();
    const sourceFps=window.clipPlayback?.options().sourceFps;
    loadingAudio=trackTouched=false;
    sourceChoice=selection;
    trackOptions=tracks;
    const items=tracks.map(item=>new Option(t(item.label)+(item.recommended?' · '+t('推荐'):''),String(item.index)));
    $('audio').replaceChildren(...items,new Option(t('静音'),'-1'));
    $('audio').value=String(selection.audio);
    renderAudio();
    window.clipPlayback?.restore({mix:selection.mix,sourceFps});
    if(reapply) window.clipDrafts?.changed();
  } catch {
    if(!current()) return;
    loadingAudio=trackTouched=false;
    trackOptions=[];
    sourceChoice=null;
    $('audio').replaceChildren(new Option(t('静音'),'-1'));
    renderAudio();
    $('trackInfo').textContent=t('无法读取音轨，已设为静音。可重试恢复来源默认。','Could not read tracks. Muted for safety. Retry with Use recorder default.');
  } finally {
    if(current()){
      $('exportPlayback').inert=false;
      $('export').disabled=currentJob.state==='running';
      window.clipDrafts?.audioReady();
    }
  }
}
$('editAudioProfile').onclick=()=>window.audioProfiles.open(active.source);
$('useSourceAudio').onclick=()=>loadAudio(active.id,true);
window.addEventListener('audioprofilesaved',e=>{
  if(active && e.detail.includes(active.source)) loadAudio(active.id,true);
});
$('editor').addEventListener('change',e=>{
  if(e.target.matches('#exportMix,#stemSliders input')){
    trackTouched=true;
    describeAudio();
  }
});
$('audio').onchange=()=>{trackTouched=true;renderAudio();};
$('normalize').onchange=()=>localStorage.setItem('normalize',$('normalize').checked?'on':'off');
function clearSelection() {
  selectedCut=null;
  $('fightReview').hidden=true;
  $('slices').replaceChildren();
  $('selection').hidden=false;
  $('cutDetail').hidden=true;
  all('#cuts .picked').forEach(b=>b.classList.remove('picked'));
  stopPreview();
}
function stopPreview() {
  selectedEnd=null;
  previewIndex=-1;
  if(previewFrame!==null) cancelAnimationFrame(previewFrame);
  previewFrame=null;
}
function previewTick() {
  if(selectedEnd===null) return;
  if(player.currentTime>=selectedEnd && !player.seeking) {
    const next=selectedCut?.ranges[previewIndex+1];
    if(!next) {player.pause();stopPreview();return;}
    previewIndex++;
    selectedEnd=next.end;
    player.currentTime=next.start;
  }
  if(!player.paused) previewFrame=requestAnimationFrame(previewTick);
}
player.onplaying=()=>{
  if(selectedEnd!==null && previewFrame===null) previewTick();
};
player.onpause=()=>{
  if(previewFrame!==null) cancelAnimationFrame(previewFrame);
  previewFrame=null;
};
player.onended=stopPreview;
$('preview').onclick=()=>{
  stopPreview();
  previewIndex=0;
  const first=selectedCut?.ranges[0];
  player.currentTime=first?.start??Number($('start').value);
  selectedEnd=first?.end??Number($('end').value);
  player.play().then(()=>{
    if(previewFrame===null) previewTick();
  }).catch(()=>{stopPreview();toast(t('无法预览此片段'));});
};
player.ontimeupdate=()=>{
  $('needle').style.left=Math.min(100,100*player.currentTime/(player.duration||1))+'%';
};
$('clipAspect').onchange=()=>{$('clipFit').disabled=$('clipAspect').value==='source';};
$('export').onclick=async()=>{
  if(loadingAudio) return;
  const body={id:active.id,start:Number($('start').value),end:Number($('end').value),limit:Number($('limit').value),audio:Number($('audio').value)};
  body.aspect=$('clipAspect').value;
  body.fit=$('clipFit').value;
  if(selectedCut?.ranges.length>1) body.ranges=selectedCut.ranges;
  body.normalize=$('normalize').checked && body.audio!==-1;
  Object.assign(body, window.clipPlayback?.options());
  window.clipStyle?.sample(body);
  if(!lastStatus?.settings?.recorders?.[active.source]?.limit) localStorage.setItem('limit',body.limit);
  $('export').disabled=true;
  try {
    currentJob=await api('export',body);
    dismissed=false;
    showJob();
    schedule(300);
  } catch(error){$('export').disabled=false;handle(error);}
};
function showJob() {
  const inside=$('insideJob'), outside=$('outsideJob'), job=currentJob;
  const proxy=job.kind==='preview';
  window.studioJob?.(job);
  $('export').disabled=loadingAudio || job.state==='running';
  const mixer=$('montage').open;
  const host=active?inside:mixer?$('mixJob'):outside;
  for (const node of [inside,outside,$('mixJob')]) if(node!==host) node.replaceChildren();
  if (mixer) $('mixExport').disabled=job.state==='running' || $('mixExport').dataset.ready!=='true';
  if (!job.state || dismissed || (mixer && !proxy && job.kind!=='montage' && job.state!=='running')) {
    host.replaceChildren();return;
  }
  const output=job.state==='running'?`<span>${proxy?t('正在合成','Rendering'):t('正在导出')} ${Math.floor(job.progress*100)}%${job.eta?' · '+t('剩余约 ','~')+time(job.eta):''}</span><progress max="1" value="${job.progress}"></progress>`:
    job.state==='done' && proxy?`<button class="subtle" data-proxy>${icon('play')}${t('播放上次预览','Play last preview')}</button>`:
    job.state==='done'?`<span>${t('导出完成')} · ${size(job.size)}</span><button class="subtle" data-result>${t('查看文件')} ${icon('external')}</button>`:
      `<span class="error">${esc(t(job.error))}</span>`;
  const name=job.state==='done' && job.path ? job.path.split(/[\\/]/).pop() : proxy || job.kind==='montage'?t(job.title):job.title;
  host.innerHTML=`<section class="job"><b title="${esc(name)}">${esc(name)}</b>${output}${job.state==='running'?'':`<button class="square" data-dismiss aria-label="${t('收起导出结果')}">${icon('x')}</button>`}</section>`;
  host.querySelector('[data-result]')?.addEventListener('click',()=>api('result',{}).catch(handle));
  host.querySelector('[data-proxy]')?.addEventListener('click',()=>window.studioJob(job,true));
  host.querySelector('[data-dismiss]')?.addEventListener('click',()=>{dismissed=true;showJob();});
}
let pendingRoots=[], rootSources={}, pendingSources=new Map();
function showRoots() {
  $('rootList').innerHTML=pendingRoots.map((s,i)=>{
    const source=pendingSources.get(s)||'';
    const options=['',...recorders].map(name=>`<option value="${name}" ${source===name?'selected':''}>${name||t('自动识别来源')}</option>`).join('');
    return `<div class="row">${icon(source?source.toLowerCase():'folder')}<span>${esc(s)}</span>
      <select data-root-index="${i}" aria-label="${t('录制来源')} · ${esc(s)}">${options}</select>
      <button data-remove="${i}" class="square" aria-label="${t('移除目录')} · ${esc(s)}">${icon('x')}</button></div>`;
  }).join('');
  all('[data-root-index]').forEach(el=>el.onchange=()=>{
    const path=pendingRoots[Number(el.dataset.rootIndex)];
    if (el.value) pendingSources.set(path,el.value);
    else pendingSources.delete(path);
    el.parentElement.querySelector('svg').outerHTML=icon(el.value?el.value.toLowerCase():'folder');
  });
  all('[data-remove]').forEach(b=>b.onclick=()=>{
    const [path]=pendingRoots.splice(Number(b.dataset.remove),1);
    pendingSources.delete(path);
    showRoots();
  });
}
function openSettings() {
  pendingRoots=[...roots];
  pendingSources=new Map(Object.entries(rootSources));
  $('rootError').textContent='';
  $('rootInput').value='';
  showRoots();
  $('settings').showModal();
  window.clipSources?.refresh();
}
function addRoot(s, recorder='', refresh=true) {
  s=s.trim().replace(/^"|"$/g,'');
  if (!s) return;
  const canonical=path=>path.replace(/\\/g,'/').replace(/\/+$/,'').toLowerCase();
  const known=pendingRoots.find(path=>canonical(path)===canonical(s));
  if (!known) pendingRoots.push(s);
  if (recorder) pendingSources.set(known||s,recorder);
  $('rootInput').value='';
  if(refresh) showRoots();
}
$('folders').onclick=openSettings;
$('add').onclick=()=>addRoot($('rootInput').value);
$('rootInput').onkeydown=e=>{if(e.key==='Enter') $('add').click();};
async function browseRoot(recorder='') {
  $('addNvidia').disabled=$('browse').disabled=true;
  try {addRoot((await api('choose',{})).path,recorder);}
  catch(error){$('rootError').textContent=error.message;}
  finally{$('addNvidia').disabled=$('browse').disabled=false;}
}
$('addNvidia').onclick=()=>browseRoot('NVIDIA');
$('browse').onclick=()=>browseRoot();
$('detect').onclick=async()=>{
  if(window.clipSources) return window.clipSources.open(false);
  try {for (const root of await api('discover',{})) addRoot(root);toast(t('已查找常用录制目录'));}
  catch(error){handle(error);}
};
$('saveRoots').onclick=async()=>{
  addRoot($('rootInput').value);
  try {
    const sources=Object.fromEntries(pendingSources);
    setStatus(await api('roots',{roots:pendingRoots,sources}));
    roots=[...pendingRoots];
    rootSources=sources;
    $('settings').close();
    schedule(200);
  } catch(error){$('rootError').textContent=error.message;}
};
$('rescan').onclick=async()=>{
  try {setStatus(await api('scan',{}));schedule(250);}
  catch(error){handle(error);}
};
let timer,lastStatus;
function schedule(ms) {clearTimeout(timer);timer=setTimeout(poll,ms);}
function setStatus(info) {
  const resumed=lastStatus?.automation?.gamePaused && !info.automation?.gamePaused;
  lastStatus=info;
  window.dispatchEvent(new CustomEvent('archivestatus',{detail:info}));
  if(resumed) draw();
  displayAnalysis(info.analysis || {state:'idle'});
  scanning=info.scanning;
  $('rescan').disabled=scanning;
  $('rescan').classList.toggle('spin',scanning);
  $('sync').textContent=info.error?t('扫描失败'):scanning?t('扫描中'):t('已同步');
  $('sync').classList.toggle('offline',!!info.error);
  $('sync').title=t(info.error)||t('每两分钟自动扫描');
  if (JSON.stringify(currentJob)!==JSON.stringify(info.job)) {
    currentJob=info.job;
    if (currentJob.state==='running') dismissed=false;
    showJob();
  }
}
const client=window.ClipLibrary.connect(api,data=>{
  clips=data.clips;
  roots=data.roots;
  rootSources=data.rootSources;
  $('openExports').title=data.exports;
  revision=data.revision;
  updateSidebar();
  choices();
  draw();
  window.dispatchEvent(new Event('librarychange'));
});
window.reloadManagedLibrary=async()=>{
  if(revision<0 && !clips.length && !lastStatus?.welcome) {
    const recent=await api('recent');
    if(revision<0 && recent.clips.length===48) {
      clips=recent.clips;
      roots=recent.roots;
      rootSources=recent.rootSources;
      draw();
      window.clipDesktop?.sync();
      await new Promise(done=>setTimeout(done,20));
    }
  }
  await client.refresh();
};
$('cleanDuplicates').onclick=()=>window.openManager('clean');
async function poll() {
  try {
    const info=await api('status');
    const finished=scanning && !info.scanning;
    setStatus(info);
    if (client.stale(info)) await window.reloadManagedLibrary();
    else if (finished && !clips.length) draw();
    schedule(scanning || info.autoEdit?.state==='running' || currentJob.state==='running' || info.renderQueue?.items.length || waiting || info.settings?.download?.state==='running' || info.settings?.checking ? 500 :
      analysisState.state==='running' ? 1600 : 5000);
  } catch(error) {
    lastStatus=null;
    $('sync').textContent=t('连接中断');
    $('sync').classList.add('offline');
    $('sync').title=t('请重新启动 Clip Archive');
    schedule(5000);
  }
}
let analysisState={state:'idle'}, waiting=null, cutRequest=0;
const labelNames={character:'角色',map:'地图',rank:'段位',kills:'击杀'};
const inputs={character:'editCharacter',map:'editMap',rank:'editRank',kills:'editKills'};
const seconds=n=>`${time(Math.round(n*100)/100)}.${two(Math.round(n*100)%100)}`;
function activateMode(next) {
  mode=next;
  all('[data-mode]').forEach(b=>b.setAttribute('aria-pressed',String(b.dataset.mode===mode)));
}
function initCuts() {
  waiting=null;
  $('cutStatus').textContent='';
  $('cuts').replaceChildren();
  $('suggest').hidden=true;
  $('cutHint').textContent=t('正在读取选段…');
  window.clipStyle.init(active.game);
  $('analyze').disabled=false;
  $('analyze').textContent=active.analyzed?t('重新分析'):t('分析画面');
  loadCuts().catch(handle);
}
function applyCut(range, node) {
  player.pause();
  $('end').value=$('end').max;
  setTime('start',range.start,false);
  setTime('end',range.end,false);
  player.currentTime=range.start;
  selectedCut=range;
  window.clipTimeline?.selection?.();
  const pieces=range.ranges;
  const skip=range.end-range.start-range.kept;
  if (pieces.length>1) {
    $('selection').hidden=true;
    $('length').textContent=`${segmentLabel(pieces.length)} · ${range.kept.toFixed(2)} ${t('秒')}`;
    for (const piece of pieces) {
      const slice=document.createElement('div');
      const duration=Number($('end').max)||1;
      slice.style.left=100*piece.start/duration+'%';
      slice.style.width=100*(piece.end-piece.start)/duration+'%';
      slice.title=`${seconds(piece.start)} – ${seconds(piece.end)}`;
      $('slices').append(slice);
    }
  }
  const detail=range.tags.map(tag=>t(tag));
  if(range.favoriteCandidate && !active.favorite) detail.push(t('建议收藏'));
  if(skip>.05) detail.push(t(`跳过 ${skip.toFixed(1)} 秒空档，手动调整后改为连续选段`,`Skips ${skip.toFixed(1)} s. Manual edits switch to a continuous range.`));
  $('cutDetail').textContent=detail.join('　·　');
  $('cutDetail').hidden=!detail.length;
  all('#cuts button').forEach(b=>b.classList.toggle('picked',b===node));
  node?.scrollIntoView({block:'nearest',inline:'nearest'});
  window.clipStyle?.picked(range);
  window.clipDrafts?.changed();
}
function showLabels(data) {
  const holder=$('suggest');
  holder.replaceChildren();
  for (const [key,result] of Object.entries(data.labels)) {
    if (key==='rank' && data.clip.game!=='apex') continue;
    const auto=key in (data.clip.vision||{});
    if (!(key in inputs) || (!auto && data.clip[key]!==null && data.clip[key]!=='')) continue;
    const row=document.createElement('div');
    row.className='row';
    const tag=document.createElement('span');
    tag.textContent=`${auto?t('已补全'):t('待确认')} · ${t(labelNames[key])} ${key==='rank'?t(result.value):result.value}`;
    const detail=key==='kills'?t('画面提示'):key==='rank'?t('右上角段位徽章'):t('相似度 ','Similarity ')+Math.round(100*result.score)+'%';
    tag.title=`${detail} · ${t(result.reason)}`;
    const action=document.createElement('button');
    action.className='subtle';
    action.textContent=auto?t('撤销'):t('采用');
    action.onclick=async()=>{
      const target=active;
      action.disabled=true;
      try {
        const value=auto?(key==='kills'?null:''):result.value;
        await edit(target,{[key]:value});
        if(active?.id!==target.id) return;
        $(inputs[key]).value=key==='rank'?t(value):value??'';
        if (key==='rank') $('editRank').defaultValue=t(rankText(target));
        await loadCuts();
      } catch(error){handle(error);action.disabled=false;}
    };
    row.append(tag,action);
    holder.append(row);
  }
  holder.hidden=!holder.childElementCount;
}
async function loadCuts(pick=false, compare=null) {
  const seq=++cutRequest;
  const data=await api('cuts',{id:active.id,mode,before:Number($('before').value),after:Number($('after').value),
    personalize:window.clipStyle.personalize()});
  if(seq!==cutRequest || active?.id!==data.clip.id) return;
  for (const [key,field] of Object.entries(inputs)) {
    const input=$(field);
    if (key==='rank') {
      // Keep in-progress edits when analysis finishes and only save explicit changes.
      if (input.value===input.defaultValue) input.value=t(rankText(data.clip));
      input.defaultValue=t(rankText(data.clip));
    } else if (input.value===String(active[key]??'')) input.value=data.clip[key]??'';
  }
  Object.assign(active,data.clip);
  showMatchType(active);
  if(!Array.isArray(data.clip.eventEdits)) delete active.eventEdits;
  combatInfo(active);
  showLabels(data);
  window.clipScoring?.breakdown(data.battleScore);
  window.clipTimeline?.update(data);
  $('cuts').replaceChildren();
  const ranges=data.cuts.filter(c=>c.end-c.start>=.1);
  window.clipStyle.syncComparison(ranges);
  for (const cut of ranges){
    cut.profile=data.profile;
    if(!cut.ranges){$('cutHint').textContent=t('请重新启动新版 Clip Archive。');return;}
    const b=document.createElement('button');
    b.className='range';
    const star=cut.favoriteCandidate && !active.favorite?'<em class="suggest-star">★ '+t('建议收藏')+'</em>':'';
    b.innerHTML=`<b><em class="rating" title="${t('选段评分，满分 100','Cut score out of 100')}">${scoreLabel(cut.rating)}</em>${seconds(cut.start)} – ${seconds(cut.end)}</b><span>${esc(t(cut.reason))}${cut.roundSummary?' · '+cut.kills+'K':''}${star}</span>`;
    b.title=[...(cut.tags||[]).map(tag=>t(tag)),t('成片 ','Output ')+cut.kept.toFixed(2)+' '+t('秒')].join(' · ');
    b.onclick=()=>applyCut(cut,b);
    $('cuts').append(b);
  }
  if(pick && ranges.length){
    const best=compare && ranges.find(c=>c.scene===compare.scene && c.start<compare.end && c.end>compare.start)
      || ranges.reduce((a,b)=>b.kills>a.kills || (b.kills===a.kills && b.rating>a.rating)?b:a);
    applyCut(best,$('cuts').children[ranges.indexOf(best)]);
  } else if (selectedCut) {
    const i=ranges.findIndex(c=>JSON.stringify(c.ranges)===JSON.stringify(selectedCut.ranges));
    if(i>=0) {
      $('cuts').children[i].classList.add('picked');
      selectedCut=ranges[i];
      window.clipStyle.picked(selectedCut);
    } else {
      clearSelection();
      window.clipStyle.resetSample();
    }
  }
  $('cutStatus').textContent=ranges.length?segmentLabel(ranges.length):'';
  $('analyze').textContent=active.analyzed?t('重新分析'):t('分析画面');
  const basics={
    full:t('从首次伤害追踪到交战结束，保留中途前压。'),
    highlights:t('保留交火和击杀前后，跳过长时间空档。'),
    clutch:t('按高光评分优先展示连杀、残血等片段。')
  };
  const r6Hint=data.profile?.merge===false?t('每次击杀单独选段。','Each kill gets a separate cut.'):ranges.some(c=>c.favoriteCandidate)?
    t('同回合 ACE 或翻盘候选可跨越较长间隔，请预览确认。','Potential aces and clutches can span longer gaps within a round. Preview before saving.'):
    mode==='full'?t('同一回合内保留更长的接敌过程，合并相隔不超过 14 秒的连杀。','Keep a longer lead-in and group kills up to 14 seconds apart within the same round.'):
    t('同回合连杀通常在 8 秒内合并。接敌和交火迹象吻合时可延至 12 秒。','Streaks usually merge within 8 s in the same round. Approach and fire cues can extend this to 12 s.');
  const timed=active.game==='apex'&&ranges.some(c=>c.preserved&&c.decisions?.includes('uncertain')&&c.kills);
  const basic=timed?t('此处保留原片。自动剪辑优先回溯击倒过程，无法确认起点时按击杀时间选段。','The editor keeps the original. Auto Edit looks for the lead-in to a knockdown and uses confirmed kill times if the start is unclear.'):
    ranges.some(c=>c.preserved)?t('证据不足，保留原片。后台不会自动导出这条录像。','Not enough evidence. Keeping the original and skipping automatic export.'):
    active.game==='r6'?r6Hint:basics[mode];
  const hint=ranges.length?basic+(selectedCut?'':' '+t('点击选段可调整。')):
    !active.clipKills?t('未确认片段内击杀，已跳过自动剪辑。可分析画面、在时间轴标记击杀或手动选区导出。','No confirmed kills. Automatic cuts skipped. Analyze the footage, mark kills on the timeline or export a manual range.'):
    active.analyzed?t('没有合适的战斗选段，可切换模式或手动标记起止点。'):t('没有可用的录制标记，点击「分析画面」查找战斗。');
  $('cutHint').textContent=[hint,...(ranges.length?data.warnings:data.warnings.filter(w=>w.includes('排除'))).map(w=>t(w))].join(' ');
}
function updateMode(next) {
  window.clipStyle?.resetSample();
  activateMode(next);
  if(selectedCut) resetTime();
  loadCuts(true).catch(handle);
}
for (const b of all('[data-mode]')) b.onclick=()=>updateMode(b.dataset.mode);
for(const key of ['before','after']) $(key).onchange=()=>updateMode(mode);
$('analyze').onclick=async()=>{
  const id=active.id;
  $('analyze').disabled=true;
  try {
    const state=await api('analyze',{id});
    if(active?.id!==id) return;
    waiting=id;
    displayAnalysis(state);
    schedule(340);
  } catch(error){handle(error);$('analyze').disabled=false;}
};
function displayAnalysis(s) {
  analysisState=s;
  const busy=s.state==='running';
  const fraction=s.done/Math.max(1,s.total||0);
  $('aiOpen').classList.toggle('busy',busy);
  $('aiOpen').title=s.gamePaused?t('游戏运行中，已暂停分析'):t('本地画面分析');
  $('aiOpen').querySelector('span').textContent=s.gamePaused?t('已暂停'):busy?
    `${t('分析中','Analyzing')} ${Math.floor(100*(s.batch&&s.total?fraction:s.progress))}%`:t('画面分析');
  if (waiting && active?.id===waiting) {
    const current=s.id===waiting;
    if(busy && (current || s.priority===waiting)){
      $('cutStatus').textContent=s.gamePaused?t('游戏运行中，已暂停分析'):current?`${t(s.phase)} ${Math.floor(100*s.progress)}%`:t('已优先排队');
    } else {
      const failed=s.failedId===waiting || s.state==='error';
      waiting=null;
      $('analyze').disabled=false;
      $('cutStatus').textContent='';
      if(failed) toast(t(s.error)||t('未能分析此片段'));
      else if(s.state==='paused') toast(t('已暂停'));
      else loadCuts(true).catch(handle);
    }
  }
  if(!$('analysisDialog').open) return;
  $('phase').textContent=busy?t(s.phase):({done:t('已完成'),paused:t('已暂停'),error:t('分析中断')}[s.state]||t('准备就绪'));
  $('totalProgress').textContent=s.total?`${num(s.done)} / ${num(s.total)} ${t('项','tasks')}`:'';
  $('taskProgress').value=busy?(s.batch && s.total?fraction:s.progress):(s.state==='done'?1:fraction||0);
  $('taskName').textContent=busy?(s.title||t('正在建立本机参考库…')):t(`本次新补全 ${s.filled||0} 个字段，失败 ${s.failed||0} 项`,`${s.filled||0} fields filled, ${s.failed||0} failed`);
  $('figures').innerHTML=Object.keys(inputs).map(k=>{
    const n=clips.filter(c=>k in (c.vision||{})).length;
    return `<div><b>${num(n)}</b>${t(labelNames[k]+'补全',t(labelNames[k]))}</div>`;
  }).join('');
  $('aiError').textContent=t(s.error)||'';
  const pending=clips.filter(c=>c.pending).length;
  $('seePending').hidden=!pending;
  $('seePending').textContent=t(`查看 ${num(pending)} 条待确认片段`,`Review pending clips · ${num(pending)}`);
  const missing=clips.reduce((n,c)=>n+Number(c.game==='apex' && c.clipKills>0 && c.duration>0 && !c.damageChecked),0);
  $('damageOption').hidden=busy || s.state==='paused' || !missing;
  if(!missing)$('damageOnly').checked=false;
  $('damageCount').textContent=t('仅补算 Apex 击杀片段伤害','Only analyze damage in Apex clips with kills')+' · '+num(missing);
  $('combatOption').hidden=$('retryOption').hidden=busy || s.state==='paused' || $('damageOnly').checked;
  $('runBatch').textContent=busy?t('暂停分析'):s.state==='paused'?t('继续补全'):t('补全缺失标签');
  if(!busy && !$('damageOption').hidden && $('damageOnly').checked)
    $('runBatch').textContent=t('补算片段伤害','Analyze clip damage');
}
$('damageOnly').onchange=()=>displayAnalysis(analysisState);
$('aiOpen').onclick=()=>{
  $('analysisDialog').showModal();
  displayAnalysis(analysisState);
  schedule(80);
};
$('seeLabels').onclick=()=>{$('analysisDialog').close();navigate('vision');};
$('seePending').onclick=()=>{$('analysisDialog').close();navigate('pending');};
$('runBatch').onclick=async()=>{
  $('runBatch').disabled=true;
  try {
    const busy=analysisState.state==='running';
    const damageOnly=!$('damageOption').hidden && $('damageOnly').checked;
    displayAnalysis(await api(busy?'pause':'analyze',{batch:true,damageOnly,rematch:$('rematch').checked,indexAll:$('indexAll').checked}));
    $('damageOnly').checked=false;
    $('rematch').checked=false;
    schedule(220);
  } catch(error){handle(error);}
  finally {$('runBatch').disabled=false;}
};
window.addEventListener('languagechange',()=>{
  if(active)showMatchType(active);
  if(revision>=0) {updateSidebar();choices();draw();}
  if(lastStatus) {
    $('sync').textContent=lastStatus.error?t('扫描失败'):scanning?t('扫描中'):t('已同步');
    $('sync').title=t(lastStatus.error)||t('每两分钟自动扫描');
  } else if(lastStatus===null) {
    $('sync').textContent=t('连接中断');
    $('sync').title=t('请重新启动 Clip Archive');
  }
  displayAnalysis(analysisState);
  showJob();
  $('message').hidden=true;
});
poll();
