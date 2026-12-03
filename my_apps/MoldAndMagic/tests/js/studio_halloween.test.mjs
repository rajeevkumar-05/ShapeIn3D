import assert from 'node:assert/strict';
import { test } from 'node:test';

import { installFakeDocument, loadAsset } from './load.mjs';

const studio = await loadAsset('studio.js');

test('the Halloween words are always used, in Light and Dark', () => {
  assert.equal(studio.friendly('emptyList', studio.EMPTY_LIST_TEXT), 'No creations yet. Make something new to cast your first spell.');
  assert.equal(studio.friendly('passMoment', studio.PASS_TEXT), 'Spell complete: ready to print');
});

test('a key without Halloween words keeps the plain words', () => {
  assert.equal(studio.friendly('passes', 'PASSES'), 'PASSES');
  assert.equal(studio.friendly('toString', 'plain'), 'plain');
});

test('the failure line always says Boo', () => {
  assert.equal(studio.fixCountText(1), 'Boo! 1 thing to fix');
  assert.equal(studio.fixCountText(3), 'Boo! 3 things to fix');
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

test('the decorations have no setting and no switch', () => {
  assert.equal('decorations' in studio.shared.settings, false);
  for (const gone of ['DEFAULT_DECORATIONS', 'decorationsOn', 'applyDecorations', 'DECORATIONS_LABEL']) {
    assert.equal(gone in studio, false, gone);
  }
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

test('the header has the welcome checklist button and the sun/moon toggle, and no decorations switch', async () => {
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
  assert.equal(header.children.length, 2);
  const [welcome, toggle] = header.children;
  assert.equal(welcome.textContent, 'Welcome checklist');
  // Both are planks of the signpost: real buttons with their old classes, so they keep their actions.
  assert.equal(welcome.tag, 'button');
  assert.equal(welcome.type, 'button');
  assert.equal(welcome.className, 'welcome-toggle plank');
  assert.equal(welcome.attrs['aria-controls'], 'welcome-slot');
  assert.equal(welcome.listeners.click.length, 1);
  assert.equal(toggle.className, 'theme-toggle plank');
  assert.equal(toggle.type, 'button');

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

  assert.equal(root.getAttribute('data-deco'), null, 'the decorations need no attribute: they are always shown');

  await new Promise((resolve) => setTimeout(resolve, 0));
  assert.deepEqual(sent, [
    ['/api/settings', { theme: 'dark' }],
    ['/api/settings', { theme: 'system' }],
  ]);
});
