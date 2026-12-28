'use strict';

// Run with node --test tests/insights.test.js. No library or browser required.
const test = require('node:test');
const assert = require('node:assert/strict');
const {build} = require('../web/insights.js');

process.env.TZ = 'America/New_York';
const epoch = iso => new Date(iso).getTime() / 1000;
const clip = (id, date, extra = {}) => Object.freeze({
  id, recordedAt: epoch(date + (date.includes('T') ? '' : 'T12:00:00')), game: 'apex', source: 'Medal',
  favorite: false, duration: 20, size: 100, ...extra
});
const ids = rows => rows.map(c => c.id);

test('browser global is usable without a DOM or network', () => {
  const source = require('node:fs').readFileSync(require.resolve('../web/insights.js'), 'utf8');
  const sandbox = {window: {}};
  require('node:vm').runInNewContext(source, sandbox);
  const data = sandbox.window.ClipInsights.build([clip('one', '2025-07-01', {kills: 2})]);
  assert.equal(data.totals.kills, 2);
  assert.equal(data.trend[0].from, '2025-07-01');
});

test('empty library and unknown stats do not invent values', () => {
  const empty = build([]);
  assert.deepEqual(empty.trend, []);
  assert.deepEqual(empty.top, []);
  assert.equal(empty.previous, null);
  assert.equal(empty.bestKill, null);
  assert.equal(empty.bestDamage, null);
  assert.equal(empty.totals.avgRating, null);
  assert.equal(empty.peakDay, '');
  const data = build([null, {id: 'a', kills: null, duration: -4, size: Infinity, rating: NaN}]);
  assert.equal(data.totals.clips, 1);
  assert.equal(data.totals.activeDays, 0);
  assert.equal(data.totals.seconds + data.totals.bytes + data.totals.knownKills, 0);
  assert.equal(data.totals.maxKills, null);
});

test('summary separates zero from unknown, ignores damage on Siege, and preserves the inputs', () => {
  const a = clip('a', '2024-08-01', {rating: 80, damage: 400, damageDelta: 0, kills: 0, clipKills:0, analyzed: true});
  const b = clip('b', '2024-08-02', {game: 'r6', rating: 100, kills: 5, clipKills:5, favorite: true, damageDelta: 900});
  const c = clip('c', '2024-08-02', {game: 'r6', kills: null});
  const items = Object.freeze([a, b, c]);
  const data = build(items);
  assert.deepEqual(data.totals, {
    clips: 3, kills: 5, knownKills: 2, favorites: 1, seconds: 60, bytes: 300,
    activeDays: 2, analyzed: 1, scored: 2, avgRating: 90, maxKills: 5, maxDamage: 0, apex: 1, r6: 2
  });
  assert.equal(data.bestKill, b);
  assert.equal(data.bestDamage, a);
  assert.equal(data.peakDay, '2024-08-02');
  assert.deepEqual(ids(data.top), ['b']);
  assert.deepEqual(ids(items), ['a', 'b', 'c']);
  assert.deepEqual(ids(data.days['2024-08-02']), ['b', 'c']);
});

test('inclusive local midnight, leap day and whole prior calendar year', () => {
  const data = build([
    clip('late', '2023-12-31T23:59:59.999', {kills: 2}),
    clip('early', '2024-01-01T00:00:00'),
    clip('leap', '2024-02-29'),
    clip('last', '2024-12-31T23:59:59'),
    clip('next', '2025-01-01T00:00:00'),
    clip('older', '2022-12-31T23:59:59')
  ], {period: 'year', year: 2024});
  assert.deepEqual(data.years, [2025, 2024, 2023, 2022]);
  assert.equal(data.from, '2024-01-01');
  assert.equal(data.to, '2024-12-31');
  assert.equal(data.previous.clips, 1);
  assert.equal(data.previous.kills, 2);
  assert.equal(data.trend.length, 12);
  assert.equal(data.trend[1].to, '2024-02-29');
  assert.equal(data.trend[2].clips, 0);
  assert.deepEqual(ids(data.trend.flatMap(t => t.rows)), ['early', 'leap', 'last']);
});

test('DST does not lose the first or final local day of a seven-day range', () => {
  for (const [now, first, prior, next] of [
    ['2024-03-13', '2024-03-07', '2024-03-06', '2024-03-14'],
    ['2024-11-05', '2024-10-30', '2024-10-29', '2024-11-06'],
    ['2025-01-03', '2024-12-28', '2024-12-27', '2025-01-04']
  ]) {
    const data = build([
      clip('first', first + 'T00:00:00'),
      clip('last', now + 'T23:59:59'),
      clip('prior', prior + 'T23:59:59'),
      clip('next', next + 'T00:00:00')
    ], {period: '7d', now: new Date(now + 'T00:02:00')});
    assert.deepEqual([data.from, data.to], [first, now]);
    assert.equal(data.previous.clips, 1);
    assert.deepEqual(ids(data.rows), ['last', 'first']);
    assert.deepEqual(data.trend.map(t => t.clips), [1, 0, 0, 0, 0, 0, 1]);
  }
});

test('recording date takes precedence, with modification date as fallback', () => {
  const c = clip('c', '2025-01-01', {mtime: epoch('2025-01-03T01:00:00')});
  const items = [c, {id: 'd', recordedAt: 0, mtime: c.mtime}, {id: 'no-date'}];
  const data = build(items, {period: 'custom', from: '2025-01-03', to: '2025-01-03'});
  assert.deepEqual(ids(data.rows), ['d']);
  assert.deepEqual(ids(build(items).days['2025-01-01']), ['c']);
  assert.equal(data.previous, null);
  for (const from of ['2025-01-05', '2024-02-30', '2025-1-1', '__proto__']) {
    const bad = build(items, {period: 'custom', from, to: '2025-01-04'});
    assert.equal(bad.totals.clips, 0);
    assert.equal(bad.trend.length, 0);
  }
});

test('duplicate representatives are scoped to period, game, recorder and favorites', () => {
  const source = 'Outplayed', duplicate = 'a'.repeat(64);
  const items = [
    clip('favorite', '2025-01-01', {duplicate, favorite: true}),
    clip('detailed', '2025-01-02', {duplicate, source, kills: 4, analyzed: true}),
    clip('copy', '2025-01-03', {duplicate, source}),
    clip('prior', '2024-12-27', {duplicate, source}),
    clip('different', '2023-09-30', {game: 'r6', favorite: true}),
    clip('untested', '2025-01-01', {duplicate: ''}),
    clip('untested2', '2025-01-01', {duplicate: ''})
  ];
  const period = {period: '7d', now: new Date('2025-01-07T23:00:00')};
  const data = build(items, period);
  assert.equal(data.duplicates, 2);
  assert.deepEqual(ids(data.rows), ['favorite', 'untested', 'untested2']);
  assert.equal(data.previous.clips, 1);
  const other = build(items, {...period, source});
  assert.deepEqual(ids(other.rows), ['detailed']);
  assert.deepEqual(other.years, [2025, 2024, 2023]);
  assert.deepEqual(ids(build(items, {game: 'r6', favorites: true}).rows), ['different']);
  assert.equal(build(items, {source, favorites: true}).totals.clips, 0);
});

test('all-time chart bounds exclude backup timestamps, but those years stay selectable', () => {
  const duplicate = 'd'.repeat(64);
  const items = [clip('copy', '2003-01-02', {duplicate}), clip('original', '2025-02-01', {duplicate, favorite: true})];
  const data = build(items);
  assert.deepEqual(data.years, [2025, 2003]);
  assert.equal(data.from, '2025-02-01');
  assert.equal(data.to, data.from);
  assert.equal(data.trend.length, 1);
  assert.deepEqual(ids(build(items, {period: 'year', year: 2003}).rows), ['copy']);
});

test('board membership is per clip, game-aware and respects cleared tag lists', () => {
  const items = [
    clip('a', '2024-10-11', {character: 'Ash', map: 'Arena', rank: '钻石 IV', weapons: ['R-99', 'R-99'],
      tags: ['R-99', 'R99', '连杀', '连杀', '建议收藏'], kills: 4}),
    clip('b', '2024-10-10', {character: 'Ash', map: 'Arena', game: 'r6', rank: '钻石 IV',
      weapons: ['R-99'], tags: ['R-99', '连杀'], kills: 0}),
    clip('c', '2024-10-09', {character: 'ash', tagEdits: '', tags: [], automaticTags: ['换弹'],
      weapons: ['Wingman']}),
    clip('d', '2024-10-09', {tagEdits: '破甲', tags: ['破甲'], automaticTags: ['换弹'], weapons: ['Volt']})
  ];
  const {boards} = build(items);
  assert.equal(boards.characters.length, 2);
  assert.deepEqual(ids(boards.characters[0].rows), ['a', 'c']);
  assert.equal(boards.characters[0].knownKills, 1);
  assert.equal(boards.maps.length, 2);
  assert.equal(boards.weapons.length, 2);
  assert.equal(boards.weapons[0].count, 1);
  assert.deepEqual(boards.tags.map(t => [t.name, t.count]), [['连杀', 2], ['破甲', 1]]);
  assert.equal(boards.tags[0].knownKills, 2);
  assert.equal(boards.tags[0].kills, 4);
  assert.equal(boards.ranks[0].count, 1);
  assert.deepEqual(boards.sources[0].rows, build(items).rows);
});

test('the English and Chinese tag editors preserve built-in combat categories', () => {
  const groups = [
    ['1v2 翻盘', '1v2-翻盘', '1v2-clutch'], ['ACE 候选', 'ACE-候选', 'Possible-ace'],
    ['团灭候选', '团灭候选', 'Possible-squad-wipe'], ['残血反杀', '残血反杀', 'Low-health-clutch'],
    ['贴脸秒人', '贴脸秒人', 'Close-range'], ['爆头', '爆头', 'Headshot'],
    ['穿墙候选', '穿墙候选', 'Possible-wallbang'], ['换弹', '换弹', 'Reload'],
    ['远距候选', '远距候选', 'Possible-long-shot'], ['破甲', '破甲', 'Armor-break']
  ];
  const items = [
    clip('auto', '2024-09-01', {tags: groups.map(g => g[0])}),
    clip('zh', '2024-09-02', {tagEdits: groups.map(g => g[1]).join('，')}),
    clip('en', '2024-09-03', {tagEdits: groups.map(g => g[2]).join(', ')}),
    clip('mixed', '2024-09-04', {tags: ['1v2-clutch', '1v2 翻盘', '1v2 clutch', 'Possible ace',
      'Suggested-favorite', 'ranked-A', 'ranked A', 'my-1v2-clutch', '1v6-clutch', '1v5-CLUTCH']})
  ];
  const tags = new Map(build(items).boards.tags.map(t => [t.name, t.count]));
  for (const [name] of groups) assert.equal(tags.get(name), ['1v2 翻盘', 'ACE 候选'].includes(name) ? 4 : 3);
  assert.equal(tags.get('1v5 翻盘'), 1);
  assert.equal(tags.has('建议收藏'), false);
  for (const custom of ['ranked-A', 'ranked A', 'my-1v2-clutch', '1v6-clutch']) assert.equal(tags.get(custom), 1);
});

test('untrusted names remain inert values, including object property names', () => {
  const names = ['__proto__', 'constructor', 'toString', '<img src=x onerror=throw()>'];
  const c = clip('evil', '2026-03-01', {tags: names, map: '__proto__', character: 'constructor'});
  const {boards} = build([c]);
  assert.deepEqual(new Set(boards.tags.map(t => t.name)), new Set(names));
  assert.equal(boards.maps[0].name, '__proto__');
  assert.equal(boards.characters[0].name, 'constructor');
  assert.equal({}.count, undefined);
});

test('top five use timed kills, then rating and recency without changing the timeline', () => {
  const items = Array.from({length: 8}, (_, i) => clip(i, '2024-03-0' + (i + 1),
    {rating: i < 6 ? 70 : null, clipKills: i === 1 ? 5 : 1}));
  const data = build(items);
  assert.deepEqual(ids(data.top), [1, 5, 4, 3, 2]);
  assert.equal(data.totals.scored, 6);
  assert.equal(data.peakDay, '2024-03-08');
  assert.deepEqual(ids(data.trend.flatMap(t => t.rows)), ids(items));
});

test('replay ignores cumulative damage, unverified totals and an impressive zero-kill score',()=>{
  const make=(id,extra)=>clip(id,'2024-05-01',extra);
  const first=make('before',{clipKills:2,damage:2200,damageDelta:25,rating:94});
  const second=make('during',{clipKills:2,damage:400,damageDelta:315,rating:10});
  const top=make('multi',{clipKills:3,damage:5500,rating:2});
  const old=make('legacy',{clipKills:2,damage:7000,rating:99});
  const zero=make('zero',{clipKills:0,damageDelta:400,kills:9,rating:100,favorite:true});
  const data=build([first,second,old,zero,top,make('title',{kills:99})]);
  assert.deepEqual(ids(data.top),['multi','during','before','legacy']);
  assert.equal(data.bestKill,top);
  assert.equal(data.totals.maxKills,3);
  assert.equal(data.bestScore,zero);
  assert.equal(data.bestDamage,zero);
  assert.equal(build([old]).totals.maxDamage,null);
  assert.equal(build([old,first,second]).totals.maxDamage,315);
});

test('R6 timed kills outrank favorites and score, duplicates do not fill missing slots',()=>{
  const make=(id,n,rating,extra={})=>clip(id,'2024-01-01',{game:'r6',clipKills:n,rating,...extra});
  const {featured}=require('../web/insights.js');
  const clips=[make('one',1,100,{favorite:true}),make('two',2,20,{duplicate:'abc'}),
    make('three',3,2),make('two-copy',2,21,{duplicate:'abc'}),make('none',0,99)];
  assert.deepEqual(ids(featured(clips)),['three','two-copy','one']);
  assert.deepEqual(ids(build(clips).top),ids(featured(clips)));
  assert.deepEqual(featured([clips[4]]),[]);
});

test('bounded buckets partition short and long date ranges including empty bins', () => {
  const items = [
    clip('a', '2024-01-01'), clip('b', '2024-02-23', {game: 'r6', kills: 1}),
    clip('c', '2024-02-29', {kills: 0})
  ];
  for (const options of [
    {period: '30d', now: new Date('2024-03-01T01:00:00')},
    {period: '90d', now: new Date('2024-03-01T01:00:00')},
    {period: 'custom', from: '2023-12-08', to: '2025-07-12'},
    {period: 'custom', from: '1000-01-01', to: '9999-12-31'}
  ]) {
    const {trend, rows, totals, from, to} = build(items, options);
    assert.ok(trend.length >= 2 && trend.length <= 48);
    assert.equal(trend[0].from, from);
    assert.equal(trend.at(-1).to, to);
    assert.equal(trend.flatMap(t => t.rows).length, rows.length);
    for (const key of ['clips', 'apex', 'r6', 'kills', 'knownKills']) {
      assert.equal(trend.reduce((n, t) => n + t[key], 0), totals[key]);
    }
    for (const [i, t] of trend.entries()) {
      if (i > 0) assert.equal(Date.parse(t.from) - Date.parse(trend[i - 1].to), 86400000);
    }
  }
});
