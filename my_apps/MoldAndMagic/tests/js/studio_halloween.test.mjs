import assert from 'node:assert/strict';
import { test } from 'node:test';

import { installFakeDocument, loadAsset } from './load.mjs';

const studio = await loadAsset('studio.js');

test('friendly words appear only while the decorations are on', () => {
  assert.equal(
    studio.friendly('emptyList', studio.EMPTY_LIST_TEXT, true),
    'No creations yet. Make something new to cast your first spell.',
  );
  assert.equal(studio.friendly('passMoment', studio.PASS_TEXT, true), 'Spell complete: ready to print');
  for (const off of [false, undefined, null, 'dark']) {
    assert.equal(studio.friendly('emptyList', studio.EMPTY_LIST_TEXT, off), studio.EMPTY_LIST_TEXT);
    assert.equal(studio.friendly('passMoment', studio.PASS_TEXT, off), studio.PASS_TEXT);
  }
});

test('a key without Halloween words keeps the plain words', () => {
  assert.equal(studio.friendly('passes', 'PASSES', true), 'PASSES');
  assert.equal(studio.friendly('toString', 'plain', true), 'plain');
});

test('the failure line says Boo only with the decorations on', () => {
  assert.equal(studio.fixCountText(1, true), 'Boo! 1 thing to fix');
  assert.equal(studio.fixCountText(3, true), 'Boo! 3 things to fix');
  assert.equal(studio.fixCountText(1, false), '1 thing to fix');
  assert.equal(studio.fixCountText(2, false), '2 things to fix');
});

test('the pass moment comes only when the status turns to pass', () => {
  assert.equal(studio.turnedToPass('checking', 'pass'), true);
  assert.equal(studio.turnedToPass('fail', 'pass'), true);
  assert.equal(studio.turnedToPass(null, 'pass'), false, 'not when the object is first shown');
  assert.equal(studio.turnedToPass('pass', 'pass'), false);
  assert.equal(studio.turnedToPass('checking', 'fail'), false);
});

test('the lantern is busy while a design is being made or checked', () => {
  assert.equal(studio.isBusy(null, null), false);
  assert.equal(studio.isBusy({ packs: [{ state: 'passes' }] }, null), false);
  assert.equal(studio.isBusy({ packs: [{ state: 'kiro_working' }] }, null), true);
  assert.equal(studio.isBusy({ packs: [] }, { status: { kind: 'checking' } }), true);
  assert.equal(studio.isBusy({ packs: [] }, { status: { kind: 'working' } }), true);
  assert.equal(studio.isBusy({ packs: [] }, { checking: true, status: { kind: 'pass' } }), true);
  assert.equal(studio.isBusy({ packs: [] }, { old: true, checking: true }), false);
});

test('only System, Light and Dark remain, and a saved spooky is read as Dark', () => {
  assert.deepEqual(studio.THEMES.map(([value]) => value), ['system', 'light', 'dark']);
  assert.equal(studio.DEFAULT_THEME, 'system');
  assert.equal(studio.shared.settings.theme, 'system');
  assert.equal(studio.normalizeTheme('spooky'), 'dark');
  assert.equal(studio.shownTheme('spooky', false), 'dark');
  for (const odd of [undefined, null, '', 'pink', 'system']) assert.equal(studio.normalizeTheme(odd), 'system');
  assert.equal(studio.normalizeTheme('light'), 'light');
});

test('the sun/moon button flips Light and Dark and returns to System', () => {
  for (const prefersDark of [false, true]) {
    let theme = 'system';
    const seen = [];
    for (let press = 0; press < 4; press += 1) {
      theme = studio.toggledTheme(theme, prefersDark);
      seen.push(studio.shownTheme(theme, prefersDark));
    }
    const first = prefersDark ? 'light' : 'dark';
    const second = prefersDark ? 'dark' : 'light';
    assert.deepEqual(seen, [first, second, first, second]);
    assert.equal(theme, 'system', 'two presses come back to following the computer');
  }
  assert.equal(studio.toggledTheme('spooky', false), 'system', 'a saved spooky shows Dark, so a press shows Light');
  assert.equal(studio.toggledTheme('spooky', true), 'light');
  assert.deepEqual(studio.themeToggleLook('dark'), { label: 'Switch to light theme', icon: 'sun' });
  assert.deepEqual(studio.themeToggleLook('light'), { label: 'Switch to dark theme', icon: 'moon' });
});

test('decorations are on unless the person turned them off', () => {
  assert.equal(studio.DEFAULT_DECORATIONS, true);
  assert.equal(studio.shared.settings.decorations, true);
  assert.equal(studio.decorationsOn({}), true);
  assert.equal(studio.decorationsOn(null), true);
  assert.equal(studio.decorationsOn({ decorations: true }), true);
  assert.equal(studio.decorationsOn({ decorations: false }), false);
});

function fakeRoot() {
  const attrs = {};
  return {
    attrs,
    setAttribute(name, value) { attrs[name] = String(value); },
    getAttribute(name) { return name in attrs ? attrs[name] : null; },
    removeAttribute(name) { delete attrs[name]; },
  };
}

test('the header switches: the theme toggle and the decorations setting, both saved', async () => {
  installFakeDocument();
  const root = fakeRoot();
  globalThis.document.documentElement = root;
  const sent = [];
  globalThis.fetch = async (path, init) => {
    const body = JSON.parse(init.body);
    sent.push([path, body]);
    return { ok: true, status: 200, headers: { get: () => 'application/json' }, json: async () => body };
  };
  const header = { children: [], append(...items) { this.children.push(...items); } };
  studio.emit('header', header);
  const [welcome, deco, toggle] = header.children;
  assert.equal(welcome.textContent, 'Welcome checklist');

  // The sun/moon button: one button with an aria-label, no dropdown.
  assert.equal(toggle.tag, 'button');
  assert.equal(toggle.attrs['aria-label'], 'Switch to dark theme');
  assert.equal(studio.ui.themeIcon.className, 'icon icon-moon');
  toggle.listeners.click[0]();
  assert.equal(root.getAttribute('data-theme'), 'dark');
  assert.equal(toggle.attrs['aria-label'], 'Switch to light theme');
  assert.equal(studio.ui.themeIcon.className, 'icon icon-sun');
  toggle.listeners.click[0]();
  assert.equal(root.getAttribute('data-theme'), null, 'back to System, which follows the computer');
  studio.applyTheme('spooky');
  assert.equal(root.getAttribute('data-theme'), 'dark', 'a saved spooky shows as Dark');

  // The decorations switch: a toggle button, on by default.
  assert.equal(deco.textContent, 'Halloween decorations');
  assert.equal(deco.attrs['aria-pressed'], 'true');
  deco.listeners.click[0]();
  assert.equal(root.getAttribute('data-deco'), 'off');
  assert.equal(deco.attrs['aria-pressed'], 'false');
  assert.equal(studio.shared.settings.decorations, false);
  deco.listeners.click[0]();
  assert.equal(root.getAttribute('data-deco'), 'on');
  assert.equal(deco.attrs['aria-pressed'], 'true');

  await new Promise((resolve) => setTimeout(resolve, 0));
  assert.deepEqual(sent, [
    ['/api/settings', { theme: 'dark' }],
    ['/api/settings', { theme: 'system' }],
    ['/api/settings', { decorations: false }],
    ['/api/settings', { decorations: true }],
  ]);
});
