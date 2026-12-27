'use strict';

// Build a shareable image from numeric summaries. Never draw clip titles,
// filenames, map/character labels, screenshots or user-supplied free text.
window.makeRecapPoster = (data, year) => {
  if (!Number.isInteger(year) || year < 1000 || year > 9999) throw Error(t('年度回顾图片无效。'));
  const canvas = document.createElement('canvas');
  canvas.width = 1080;
  canvas.height = 1440;
  canvas.setAttribute('role', 'img');
  canvas.setAttribute('aria-label', year + t(' 年度回顾',' year in review'));
  const g = canvas.getContext('2d', {alpha:false});
  const ink = '#f7f9fd', dim = '#b6bfd1', rule = '#303849', base = '#0d111a';
  const accent = getComputedStyle(document.documentElement).getPropertyValue('--accent').trim() || '#64f0c0';
  const apexColor = '#ff8579', r6Color = '#80b6ff';
  const natural = n => Number.isSafeInteger(n) && n >= 0 ? n : 0;
  const fmt = n => natural(n).toLocaleString('en-US');
  const totals = data.totals;
  const clips = natural(totals.clips), known = natural(totals.knownKills);
  const apex = natural(totals.apex), r6 = natural(totals.r6);
  const months = Array(12).fill(0);
  for (const [day, entries] of Object.entries(data.days)) {
    if (!/^\d{4}-(0[1-9]|1[0-2])-\d{2}$/.test(day) || +day.slice(0,4) !== year) continue;
    if (Array.isArray(entries)) months[+day.slice(5,7)-1] += entries.length;
  }
  const strongest = Math.max(...months);
  const focus = months.indexOf(strongest);
  const stamp = ['Jan','Feb','Mar','Apr','May','Jun','Jul','Aug','Sep','Oct','Nov','Dec'];
  const monthName = i => t((i+1)+' 月',stamp[i]);
  const text = (value,x,y,px,weight=600,color=ink,width=952,align='left') => {
    g.fillStyle = color;
    g.textAlign = align;
    const font = size => weight+' '+size+'px "Segoe UI","Microsoft YaHei UI",sans-serif';
    g.font = font(px);
    const length = g.measureText(value).width;
    if (length > width) g.font = font(Math.max(16,Math.floor(px*width/length)));
    g.fillText(value,x,y,width);
  };
  function box(x,y,w,h,color,r=0,opacity=1) {
    g.globalAlpha = opacity;
    g.fillStyle = color;
    g.beginPath();
    g.roundRect(x,y,w,h,r);
    g.fill();
    g.globalAlpha = 1;
  }
  function dot(x,y,color) {
    g.fillStyle = color;
    g.beginPath();
    g.arc(x,y,9,0,Math.PI*2);
    g.fill();
  }

  box(0,0,1080,1440,base);
  const glow = g.createRadialGradient(939,230,0,939,230,465);
  glow.addColorStop(0,accent);
  glow.addColorStop(1,base);
  box(0,0,1080,705,glow,0,.17);
  // Scaled vector mark and a stack of offset playheads.
  const mark = new Path2D('M5 7a4 4 0 0 1 6-3.4L37 18a2.3 2.3 0 0 1 0 4L11 36.4a4 4 0 0 1-6-3.5V26l8-4.4v4L23.5 20 13 14.2v3.5L5 22z');
  g.save();
  g.translate(57,54);
  g.scale(1.4,1.4);
  g.fillStyle = accent;
  g.fill(mark);
  g.restore();
  text('Clip Archive',129,96,41,700);
  text(t('年度高光回顾','YEAR IN REVIEW'),1016,95,30,700,accent,430,'right');
  text(String(year),52,336,244,900,ink,636);
  g.save();
  g.translate(746,139);
  g.scale(5.8,5.8);
  for (const opacity of [.17,.38,1]) {
    g.globalAlpha = opacity;
    g.fillStyle = accent;
    g.fill(mark);
    g.translate(6,0);
  }
  g.restore();

  // Never present unknown kills as a confirmed zero.
  const hours = Number.isFinite(totals.seconds) && totals.seconds > 0 ? totals.seconds/3600 : 0;
  const duration = hours>0 && hours<1/60 ? fmt(Math.max(1,Math.round(hours*3600)))+t(' 秒',' sec') : hours < 1 ? fmt(Math.round(hours*60))+t(' 分钟',' min') :
    hours.toLocaleString('en-US',{maximumFractionDigits:1})+t(' 小时',' h');
  box(64,402,952,252,'#181f2b',32);
  for (const x of [372,697]) box(x,450,2,156,rule);
  const metric = (x,title,value,hint,color) => {
    text(title,x,468,30,600,dim,243);
    text(value,x,550,78,700,color,247);
    text(hint,x,604,25,500,dim,247);
  };
  metric(101,t('片段数','Clips'),fmt(clips),t('收藏 ','Favorites  ')+fmt(totals.favorites),accent);
  metric(412,t('已知击杀','Known kills'),known ? fmt(totals.kills) : '—',
    t(fmt(known)+' 条有记录',fmt(known)+(known===1?' clip counted':' clips counted')),ink);
  metric(738,t('活跃天数','Active days'),fmt(totals.activeDays),t('录制 ','Footage  ')+duration,ink);

  text(t('游戏分布','Game mix'),64,739,38,700);
  text(t('按片段数','By clip count'),1016,737,26,500,dim,385,'right');
  const ratio = apex/(apex+r6 || 1);
  g.save();
  g.beginPath();
  g.roundRect(64,775,952,22,11);
  g.clip();
  box(64,775,952,22,apex+r6 ? r6Color : rule);
  if (apex) box(64,775,952*ratio,22,apexColor);
  if (apex && r6) box(64+952*ratio-2,775,4,22,base);
  g.restore();
  const game = (x,label,value,percent,color) => {
    dot(x+9,856,color);
    text(label,x+36,866,31,600,ink,410);
    text(apex+r6 ? percent+'%' : '—',x,941,58,700,color,173);
    text(fmt(value)+t(' 条',value===1?' clip':' clips'),x+186,938,29,500,dim,267);
  };
  const share = Math.round(ratio*100);
  game(64,'Apex Legends',apex,share,apexColor);
  game(551,'Rainbow Six Siege',r6,100-share,r6Color);

  text(t('每月片段','Monthly clips'),64,1041,38,700);
  if (strongest) text(t('最高  ','Peak  ')+monthName(focus)+'  ·  '+fmt(strongest),
    1016,1038,28,600,accent,495,'right');
  for (let i=0;i<=3;i++) box(64,1087+i*54,952,2,rule);
  months.forEach((n,i) => {
    const x = 102+i*79.5;
    if (n) {
      const h = Math.max(5,162*n/strongest);
      box(x-23,1250-h,46,h,accent,Math.min(8,h/2),i===focus?1:.55);
    }
    text(t(String(i+1),stamp[i]),x,1298,25,600,n ? ink : dim,63,'center');
  });

  box(64,1343,952,2,rule);
  text(t('统计范围为本机录像库','Based on clips in this library'),64,1401,25,500,dim,549);
  text(t('开发者  ','By  ')+'往事却寻',1016,1401,26,600,ink,352,'right');
  return canvas;
};
