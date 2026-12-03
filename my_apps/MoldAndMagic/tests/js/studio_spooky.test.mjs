import assert from 'node:assert/strict';
import { test } from 'node:test';

import { loadAsset } from './load.mjs';

const studio = await loadAsset('studio.js');

test('friendly words appear in Spooky only', () => {
  assert.equal(
    studio.friendly('emptyList', studio.EMPTY_LIST_TEXT, 'spooky'),
    'No creations yet. Make something new to cast your first spell.',
  );
  for (const theme of [null, 'light', 'dark']) {
    assert.equal(studio.friendly('emptyList', studio.EMPTY_LIST_TEXT, theme), studio.EMPTY_LIST_TEXT);
  }
});

test('a key without Spooky words keeps the plain words', () => {
  assert.equal(studio.friendly('passes', 'PASSES', 'spooky'), 'PASSES');
  assert.equal(studio.friendly('toString', 'plain', 'spooky'), 'plain');
});

test('the theme switch has four themes and Spooky is the default', () => {
  assert.deepEqual(studio.THEMES.map(([value]) => value), ['system', 'light', 'dark', 'spooky']);
  assert.equal(studio.DEFAULT_THEME, 'spooky');
  assert.equal(studio.shared.settings.theme, 'spooky');
});
