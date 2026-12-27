'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const {range} = require('../web/virtual.js');

test('only visible rows and a small buffer are rendered in either layout', () => {
  for (const columns of [1, 3, 5, 8]) {
    for (const pitch of [94, 254.5]) {
      const total = 10004, rows = Math.ceil(total / columns), height = 800;
      for (const top of [2000, 345, 0, -7048, height - rows*pitch, -rows*pitch]) {
        const {start,end,before,after} = range(total, columns, pitch, top, height);
        assert.ok(start >= 0 && start < end && end <= total);
        assert.equal(start % columns, 0);
        assert.equal(before + Math.ceil((end-start)/columns)*pitch + after, rows*pitch);
        assert.ok(end - start <= (Math.ceil(height / pitch) + 7) * columns);
        assert.ok(top + before <= 0 || start === 0);
        assert.ok(top + rows*pitch - after >= height || end === total);
      }
    }
  }
});

test('short, empty and partially filled final rows are reachable', () => {
  assert.deepEqual(range(0,4,100,0,500), {start:0,end:0,before:0,after:0});
  assert.deepEqual(range(2,4,100,0,500), {start:0,end:2,before:0,after:0});
  const last = range(10001,4,100,-249600,500);
  assert.equal(last.end,10001);
  assert.equal(last.after,0);
});
