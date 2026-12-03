// The pure helpers of studio-parts.js (the Parts inside step).
import test from 'node:test';
import assert from 'node:assert/strict';
import { loadAsset } from './load.mjs';

const parts = await loadAsset('studio-parts.js');

test('adding a part adds up counts and keeps them between 1 and 10', () => {
  let list = parts.addPart([], 'n20_motor', 2);
  list = parts.addPart(list, 'n20_motor', '1');
  list = parts.addPart(list, 'esp32_devkitc', 0);
  assert.deepEqual(list, [{ id: 'n20_motor', count: 3 }, { id: 'esp32_devkitc', count: 1 }]);
  assert.equal(parts.addPart(list, 'n20_motor', 50)[0].count, 10);
  assert.deepEqual(parts.removePart(list, 'n20_motor'), [{ id: 'esp32_devkitc', count: 1 }]);
});

test('the text for Kiro names every part with its count and the body', () => {
  const text = parts.kiroText([{ id: 'n20_motor', count: 2 }], 'box', { n20_motor: 'N20 micro gear motor' });
  assert.ok(text.startsWith('/design-interview Build around my parts: 2 x N20 micro gear motor (n20_motor)'));
  assert.ok(text.includes('body: box'));
  assert.ok(parts.kiroText([], 'auto', {}).includes('let Kiro choose'));
});

test('a summary row says whether the part fits', () => {
  assert.equal(parts.rowText({ part: 'a', where: 'base', fits: true }), '\u2713 a: base');
  assert.equal(parts.rowText({ part: 'b', where: 'inside', fits: false }), '\u2717 b: inside (does not fit)');
  assert.ok(parts.LIMITS_TEXT.includes('does not simulate motion, balance or motor torque'));
  assert.deepEqual(parts.BODY_CHOICES.map((c) => c[0]), ['auto', 'box', 'cylinder', 'sphere']);
});
