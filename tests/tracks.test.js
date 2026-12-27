'use strict';
// Run with node --test tests/tracks.test.js. Fixed 1000px viewport, no media files.
const test = require('node:test');
const assert = require('node:assert/strict');

class Element {
  constructor(tag) {
    this.tag = tag;
    this.children = [];
    this.draws = [];
    this.style = {setProperty() {}};
    this.dataset = {};
    this.scrollLeft = 0;
    this.classes = new Set();
    this.classList = {
      add: c => this.classes.add(c), remove: c => this.classes.delete(c),
      contains: c => this.classes.has(c) || this.className?.split(' ').includes(c)
    };
  }
  append(el) { el.parent = this; this.children.push(el); }
  replaceChildren() { this.children = []; }
  remove() { this.parent.children = this.parent.children.filter(e => e !== this); }
  get clientWidth() { return (parseFloat(this.style.width) || 100) * (this.parent?.clientWidth || 1000) / 100; }
  getBoundingClientRect() { return {left: 0, right: this.clientWidth}; }
  getContext() { return {fillRect: (...args) => this.draws.push(args)}; }
  setAttribute(k, v) { this[k] = v; }
  addEventListener(k, v) { this[k] = v; }
  removeEventListener(k) { delete this[k]; }
  setPointerCapture() {}
  hasPointerCapture() { return false; }
  closest(q) { return this.tag === q || this.classList.contains(q.slice(1)) ? this : this.parent?.closest(q); }
  all(name) { return [this, ...this.children.flatMap(el => el.all(name))].filter(el => el.classList.contains('trk-' + name)); }
}

global.window = {};
global.document = {createElement: tag => new Element(tag)};
global.t = (_, en) => en;
global.ResizeObserver = class { observe() {} };
global.getComputedStyle = () => ({color: 'red'});
global.requestAnimationFrame = () => 1;
global.cancelAnimationFrame = () => {};
require('../web/tracks.js');

function fixture(overrides = {}) {
  const events = [], root = new Element('div');
  const handlers = {
    wave: async id => {
      if (id !== 'a') throw Error('No stream');
      return {duration: 8, peaks: [0, 1, .5, 1, 0, 0, 0, 0]};
    }
  };
  for (const action of ['seek','select','move','reorder','add'])
    handlers[action] = (...args) => events.push([action, ...args]);
  const tracks = window.StudioTracks.mount(root, handlers);
  tracks.render({
    duration: 10, time: 1, intro: true, gameVolume: 50, musicVolume: 50,
    parts: [
      {id: 'a', start: 2, end: 4, offset: 1, speed: .5, volume: 50, frames: 240, title: '<img>'},
      {id: 'b', start: 0, end: 5.5, offset: 4.5, frames: 330, overlap: 30, title: 'Second'}
    ],
    overlays: [{id: 'b', at: 4, start: 10, end: 11, title: 'Overlay'}],
    musicAt: 2, musicStart: 1,
    music: {name: 'Sound', duration: 3, peakDuration: 3, peaks: [.25, .5, 1], beats: [0, 1]},
    ...overrides
  });
  function drag(target, from, to) {
    const [view] = root.all('view');
    const event = {target, button: 0, pointerId: 1, isPrimary: true, clientX: from, preventDefault() {}};
    view.onpointerdown(event);
    if (from !== to) view.pointermove({...event, clientX: to});
    view.pointerup({...event, clientX: to, type: 'pointerup'});
  }
  return {tracks, root, events, drag};
}

test('trimmed slow motion covers four seconds, combines gains, and never fakes missing audio', async () => {
  const {root} = fixture();
  await Promise.resolve();
  const [part] = root.all('block');
  assert.equal(part.style.left, '10%');
  assert.equal(part.style.width, '40%');
  assert.equal(root.all('title')[0].textContent, '1 · 0.5× · <img>');
  const [original, song] = root.all('wave');
  assert.equal(original.draws[0][3], 4);
  assert.equal(original.draws.at(-1)[3], 8);
  assert.equal(root.all('empty')[0].textContent, 'No waveform');
  assert.equal(song.draws[0][3], 8);
  assert.deepEqual(song.draws.filter(rect => rect[3] === 32).map(rect => rect[0]).sort((a,b) => a-b),
    [0, 200, 300, 500, 600]);
});

test('external seeks are silent, pointer actions notify once, and zoom keeps the playhead', () => {
  const {root, tracks, events, drag} = fixture();
  tracks.seek(5);
  assert.equal(root.all('cursor')[0].style.left, '50%');
  assert.deepEqual(events, []);
  drag(root.all('cover')[0], 180, 180);
  drag(root.all('block')[0], 180, 950);
  drag(root.all('cursor')[0], 500, 700);
  assert.deepEqual(events, [['select','main',0], ['seek',1.8], ['reorder',0,1], ['seek',5], ['seek',7]]);
  root.all('zoom')[2].onclick();
  assert.equal(root.all('sheet')[0].style.width, '200%');
  assert.equal(root.all('cursor')[0].style.left, '70%');
  tracks.clear();
  assert.equal(root.children.length, 0);
});

test('overlay drops respect occupied intervals and the end of the film, music moves separately', () => {
  const {root, events, drag} = fixture({overlays: [
    {id: 'a', at: 2, start: 0, end: 1}, {id: 'b', at: 5, start: 0, end: 2}
  ]});
  const blocks = root.all('block');
  drag(blocks[2], 220, 530);
  drag(blocks[3], 530, 990);
  drag(blocks.at(-1), 270, 120);
  assert.deepEqual(events, [['move','overlay',0,4], ['move','overlay',1,8], ['move','music',0,.5]]);
});
