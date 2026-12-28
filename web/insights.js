'use strict';

// Calendar maths uses UTC ordinals *after* converting timestamps to local
// dates. Adjacent days therefore stay adjacent even on a 23- or 25-hour day.
(() => {
  const DAY = 86400000;
  const MAX_STAMP = new Date(10000, 0, 1).getTime() / 1000;
  const ordinal = (year, month, date) => Date.UTC(year, month, date) / DAY;
  const localDay = d => ordinal(d.getFullYear(), d.getMonth(), d.getDate());
  const iso = day => new Date(day * DAY).toISOString().slice(0, 10);
  const yearOf = day => new Date(day * DAY).getUTCFullYear();
  function parseDay(text) {
    if (typeof text !== 'string' || !/^[1-9]\d{3}-\d{2}-\d{2}$/.test(text)) return null;
    const day = Date.parse(text + 'T00:00:00Z') / DAY;
    return Number.isFinite(day) && iso(day) === text ? day : null;
  }
  function stamp(c) {
    for (const value of [c.recordedAt, c.mtime]) {
      if (Number.isFinite(value) && value > 0 && value < MAX_STAMP) return value;
    }
    return 0;
  }
  const text = s => typeof s === 'string' ? s.trim() : '';
  const list = items => Array.isArray(items) ? items.map(text).filter(Boolean) : [];
  const number = v => Number.isFinite(v) && v >= 0;
  const hasKills = c => Number.isSafeInteger(c.kills) && c.kills >= 0;
  const scored = c => number(c.rating) && c.rating <= 100;
  const damage = c => c.game === 'apex' && number(c.damageDelta);
  const newest = (a, b) => stamp(b) - stamp(a) || text(a.id).localeCompare(text(b.id));
  const byScore = (a, b) => (scored(b) ? b.rating : -1) - (scored(a) ? a.rating : -1)
    || (hasKills(b) ? b.kills : -1) - (hasKills(a) ? a.kills : -1) || newest(a, b);
  // A clip can have a title, match total or bonus score without a single
  // confirmed kill. Only the backend's reconciled timestamps qualify.
  const eligible = c => Number.isSafeInteger(c.clipKills) && c.clipKills > 0;
  const byHighlight = (a, b) => b.clipKills - a.clipKills
    || (damage(b) ? b.damageDelta : 0) - (damage(a) ? a.damageDelta : 0)
    || (scored(b) ? b.rating : 0) - (scored(a) ? a.rating : 0)
    || Number(!!b.favorite) - Number(!!a.favorite) || newest(a, b);
  function featured(rows, limit=5) {
    const picked=[], seen=new Set();
    for(const c of rows.filter(eligible).sort(byHighlight)){
      const key=text(c.duplicate).toLowerCase() || c.id;
      if(seen.has(key)) continue;
      seen.add(key);
      picked.push(c);
      if(picked.length===limit) break;
    }
    return picked;
  }

  // Choose one actual recording per known byte-identical group, after all
  // filters. Combining fields from several copies would invent a new clip.
  function quality(c) {
    return [c.analyzed, hasKills(c), scored(c), damage(c), text(c.character), text(c.map), text(c.rank),
      c.tags?.length, c.eventEdits != null].filter(Boolean).length;
  }
  function preferred(a, b) {
    if (!!a.favorite !== !!b.favorite) return !!a.favorite;
    const diff = quality(a) - quality(b);
    return diff ? diff > 0 : newest(a, b) < 0;
  }
  function unique(clips) {
    const chosen = new Map(), rows = [];
    for (const clip of clips) {
      const hash = text(clip.duplicate).toLowerCase();
      if (!hash) {
        rows.push(clip);
        continue;
      }
      const other = chosen.get(hash);
      if (!other || preferred(clip, other)) chosen.set(hash, clip);
    }
    return rows.concat([...chosen.values()]).sort(newest);
  }
  function count(group, c) {
    if (hasKills(c)) {
      group.kills += c.kills;
      group.knownKills++;
    }
  }
  const empty = () => ({clips: 0, kills: 0, knownKills: 0, apex: 0, r6: 0});
  function addClip(group, c) {
    group.clips++;
    if (c.game === 'apex' || c.game === 'r6') group[c.game]++;
    count(group, c);
  }
  function summarize(rows, dates) {
    const totals = {...empty(), favorites: 0, seconds: 0, bytes: 0, analyzed: 0, scored: 0,
      avgRating: null, maxKills: null, maxDamage: null};
    const days = {};
    let ratings = 0, bestKill = null, bestDamage = null, bestScore = null;
    for (const c of rows) {
      addClip(totals, c);
      if (c.favorite) totals.favorites++;
      if (c.analyzed) totals.analyzed++;
      if (number(c.duration)) totals.seconds += c.duration;
      if (number(c.size)) totals.bytes += c.size;
      if (scored(c)) {
        ratings += c.rating; totals.scored++;
        if (!bestScore || byScore(c, bestScore)<0) bestScore=c;
      }
      if (eligible(c) && (!bestKill || byHighlight(c, bestKill) < 0)) bestKill = c;
      if (damage(c) && (!bestDamage || c.damageDelta > bestDamage.damageDelta ||
          (c.damageDelta === bestDamage.damageDelta && byScore(c, bestDamage) < 0))) bestDamage = c;
      const day = dates.get(c);
      if (day != null) (days[iso(day)] ??= []).push(c);
    }
    totals.maxKills = bestKill?.clipKills ?? null;
    totals.maxDamage = bestDamage?.damageDelta ?? null;
    if (totals.scored) totals.avgRating = ratings / totals.scored;
    const keys = Object.keys(days); // already newest first, also the tiebreaker
    totals.activeDays = keys.length;
    const peakDay = keys.reduce((best, key) => !best || days[key].length > days[best].length ? key : best, '');
    return {totals, days, peakDay, bestKill, bestDamage, bestScore};
  }

  function range(options) {
    const {period, now = new Date()} = options;
    if (['7d','30d','90d'].includes(period)) {
      if (!Number.isFinite(now?.getTime?.())) return [];
      const end = localDay(now), n = parseInt(period, 10);
      return [end - n + 1, end, end - 2 * n + 1];
    }
    if (period === 'year') {
      const y = options.year ?? now?.getFullYear?.();
      if (!Number.isInteger(y) || y < 1000 || y > 9999) return [];
      return [ordinal(y, 0, 1), ordinal(y, 11, 31), ordinal(y - 1, 0, 1)];
    }
    if (period === 'custom') {
      const start = parseDay(options.from), end = parseDay(options.to);
      if (start == null || end == null || start > end) return [];
      return [start, end, start - (end - start + 1)];
    }
    return [];
  }
  function timeline(start, end, days) {
    if (start == null) return [];
    const first = new Date(start * DAY), last = new Date(end * DAY);
    const years = last.getUTCFullYear() - first.getUTCFullYear() + 1;
    const months = (years - 1) * 12 + last.getUTCMonth() - first.getUTCMonth() + 1;
    const span = end - start + 1;
    const trend = [];
    for (let day = start; day <= end;) {
      const from = iso(day), current = new Date(day * DAY), y = current.getUTCFullYear();
      let next, label;
      if (span <= 315) {
        next = day + (span <= 45 ? 1 : 7);
        label = from.slice(5);
      } else if (months <= 48) {
        next = ordinal(y, current.getUTCMonth() + 1, 1);
        label = years === 1 ? from.slice(5, 7) : from.slice(2, 7);
      } else {
        next = ordinal(y + Math.ceil(years / 48), 0, 1);
        label = String(y);
      }
      const to = iso(Math.min(end, next - 1));
      trend.push({...empty(), label, from, to, rows: []});
      day = next;
    }
    // Iterate only populated dates, even on a wide user-selected range.
    let i = trend.length - 1;
    for (const [day, clips] of Object.entries(days)) {
      while (i > 0 && day < trend[i].from) i--;
      for (const c of clips) {
        addClip(trend[i], c);
        trend[i].rows.push(c);
      }
    }
    return trend;
  }

  const key = name => name.normalize('NFKC').toLowerCase();
  const weaponKey = name => key(name).replace(/[\s.\-‐‑–—_]/g, '');
  // The tag editor replaces spaces with hyphens. Fold only the built-in
  // combat labels and their exact editor spellings, never arbitrary user text.
  const tagNames = new Map();
  for (const [zh, en] of [
    ['穿墙','Wallbang'], ['远距','Long shot'], ['穿墙候选','Possible wallbang'],
    ['远距候选','Possible long shot'], ['破甲','Armor break'], ['换弹','Reload'],
    ['拉扯','Reposition'], ['团灭','Squad wipe'], ['团灭候选','Possible squad wipe'],
    ['ACE 候选','Possible ace'], ['建议收藏','Suggested favorite'], ['低血量','Low health'],
    ['快速连杀','Rapid streak'], ['连杀','Kill streak'], ['多次击杀','Multi-kill'],
    ['爆头','Headshot'], ['多次击倒','Multi-knock'], ['击倒','Knockdown'], ['连续命中','Repeated hits'],
    ['助攻','Assist'], ['前压','Push'], ['单次击杀','Single kill'], ['首次命中','First hit'],
    ['胜利','Win'], ['失败','Loss'], ['贴脸秒人','Close range'], ['残血反杀','Low-health clutch'],
    ...[1,2,3,4,5].map(n => ['1v'+n+' 翻盘', '1v'+n+' clutch'])
  ]) {
    for (const name of [zh, en]) {
      tagNames.set(key(name), zh);
      tagNames.set(key(name.replace(/ /g, '-')), zh);
    }
  }
  function boards(rows) {
    const groups = {characters: new Map(), maps: new Map(), weapons: new Map(),
      tags: new Map(), ranks: new Map(), sources: new Map()};
    function add(type, c, name, game = '') {
      if (!name) return;
      const board = groups[type], id = game + '/' + (type === 'weapons' ? weaponKey(name) : key(name));
      let entry = board.get(id);
      if (!entry) {
        entry = {name, game, count: 0, kills: 0, knownKills: 0, rows: []};
        board.set(id, entry);
      }
      if (entry.rows[entry.rows.length - 1] === c) return;
      entry.rows.push(c);
      entry.count++;
      count(entry, c);
    }
    for (const c of rows) {
      const game = text(c.game);
      add('characters', c, text(c.character), game);
      add('maps', c, text(c.map), game);
      add('sources', c, text(c.source));
      if (c.game === 'apex') add('ranks', c, text(c.rank), 'apex');
      // The server's effective tags already reflect manual replacements. A
      // manually removed weapon must not reappear from the automatic list.
      const manual = c.tagEdits != null;
      const tags = list(c.tags ?? (manual ? text(c.tagEdits).split(/[，,、;；\s]+/) : c.automaticTags));
      const weapons = new Map(list(c.weapons).map(s => [weaponKey(s), s]));
      if (!manual) for (const name of weapons.values()) add('weapons', c, name, game);
      for (const name of tags) {
        const weapon = weapons.get(weaponKey(name));
        if (weapon) add('weapons', c, weapon, game);
        else {
          const label = tagNames.get(key(name)) ?? name;
          if (!/^(建议收藏|推荐收藏|favorite[ -]candidate)$/i.test(label)) add('tags', c, label);
        }
      }
    }
    return Object.fromEntries(Object.entries(groups).map(([type, group]) => [type,
      [...group.values()].sort((a, b) => b.count - a.count || a.name.localeCompare(b.name, 'zh') ||
        a.game.localeCompare(b.game))]));
  }

  function build(clips, options = {}) {
    const dates = new Map(), years = new Set(), selected = [];
    for (const c of clips) {
      if (!c || typeof c !== 'object') continue;
      const time = stamp(c), day = time ? localDay(new Date(time * 1000)) : null;
      if (day != null) years.add(yearOf(day));
      if ((options.game && options.game !== 'all' && options.game !== c.game) ||
          (options.source && options.source !== 'all' && options.source !== c.source) ||
          (options.favorites && !c.favorite)) continue;
      dates.set(c, day);
      selected.push(c);
    }
    let [start, end, prior] = range(options);
    const all = !options.period || options.period === 'all';
    const inRange = (a, b) => selected.filter(c => dates.get(c) != null && dates.get(c) >= a && dates.get(c) <= b);
    const matched = all ? selected : start == null ? [] : inRange(start, end);
    const rows = unique(matched), summary = summarize(rows, dates);
    const earlier = prior == null ? [] : unique(inRange(prior, start - 1));
    // In the all-time view even the bounds use the retained copies. A stale
    // backup date mustn't add years of empty buckets to a short library.
    if (all) {
      const keys = Object.keys(summary.days);
      start = parseDay(keys[keys.length - 1]);
      end = parseDay(keys[0]);
    }
    return {rows, duplicates: matched.length - rows.length, years: [...years].sort((a, b) => b - a),
      from: start == null ? '' : iso(start), to: end == null ? '' : iso(end), ...summary,
      previous: earlier.length ? summarize(earlier, dates).totals : null,
      trend: timeline(start, end, summary.days),
      boards: boards(rows), top: featured(matched)};
  }
  const insights = Object.freeze({build,eligible,byHighlight,featured});
  if (typeof module !== 'undefined' && module.exports) module.exports = insights;
  else window.ClipInsights = insights;
})();
