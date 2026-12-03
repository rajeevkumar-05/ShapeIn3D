// The pure parts of the Dashboard cards and the shelf search (Assets/workshop.js): which four numbers the cards show
// and how the search text filters parts and words the "N of M items" line. The rendered page is checked in
// dom_smoke.mjs. Offline: no DOM, no network.
import assert from 'node:assert/strict';
import { test } from 'node:test';
import { filterShelf, shelfCountText, summaryCards } from '../../Assets/workshop.js';

const overview = (over) => ({
  shelf: { readable: true, message: null, count: 7, belowStock: 2 },
  dashboard: { monthlySaving: { month: '2026-12', text: '\u20b9100.00', monthLines: 5 } },
  ...(over || {}),
});

test('the four cards carry the numbers the overview holds', () => {
  const cards = summaryCards(overview());
  assert.deepEqual(cards.map((c) => c.key), ['shelf', 'low', 'prints', 'saved']);
  assert.deepEqual(cards.map((c) => c.value), ['7', '2', '5', '\u20b9100.00']);
  assert.deepEqual(cards.map((c) => c.label), ['Items on the shelf', 'Items low on stock', 'Prints logged this month', 'Estimated saving in 2026-12']);
});

test('zero is a number, a missing value is a dash', () => {
  const zero = summaryCards(overview({ shelf: { readable: true, count: 0, belowStock: 0 } }));
  assert.deepEqual(zero.slice(0, 2).map((c) => c.value), ['0', '0']);
  const unreadable = summaryCards(overview({ shelf: { readable: false, count: 0, belowStock: 0 }, dashboard: {} }));
  assert.deepEqual(unreadable.map((c) => c.value), ['\u2013', '\u2013', '\u2013', '\u2013']);
});

const entries = [{ name: 'Pump seal' }, { name: 'Gear' }, { name: 'Belt (spare)' }];

test('the search keeps the names that contain the text, in any case', () => {
  assert.deepEqual(filterShelf(entries, 'SEAL').map((e) => e.name), ['Pump seal']);
  assert.deepEqual(filterShelf(entries, '  e').map((e) => e.name), ['Pump seal', 'Gear', 'Belt (spare)']);
  assert.deepEqual(filterShelf(entries, 'zzz'), []);
});

test('an empty search shows everything', () => {
  assert.equal(filterShelf(entries, '').length, 3);
  assert.equal(filterShelf(entries, '   ').length, 3);
  assert.equal(filterShelf(entries, undefined).length, 3);
});

test('the count line reads N of M items', () => {
  assert.equal(shelfCountText(2, 5), '2 of 5 items');
  assert.equal(shelfCountText(0, 5), '0 of 5 items');
  assert.equal(shelfCountText(1, 1), '1 of 1 item');
});
