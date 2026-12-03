// The header's Welcome checklist button on a stand-in page: it opens the checklist and scrolls to it, a second
// click closes it, aria-expanded follows, and once every item is done it reads "Setup ✓" and still opens it.
import assert from 'node:assert/strict';
import { test } from 'node:test';

import { installFakeDocument, loadAsset } from './load.mjs';

const studio = await loadAsset('studio.js');

function welcome(overrides = {}) {
  return {
    show: false,
    finished: false,
    engine: { state: 'ready', text: 'The design engine works.' },
    studio: { ticked: true },
    kiroLogin: { mode: 'automatic', action: null, ticked: true, text: 'Signed in to Kiro' },
    printer: { saved: false, text: 'Choose your printer' },
    ...overrides,
  };
}

const DONE = { printer: { saved: true, text: 'Prusa MK4S: 250 x 210 x 220 mm bed, 0.4 mm nozzle' }, finished: true };

function textOf(node) {
  if (!node) return '';
  if (node.tag === '#text') return node.text;
  return `${node._text || ''}${(node.children || []).map(textOf).join('')}`;
}

function findButton(node, words) {
  if (!node || !node.children) return null;
  if (node.tag === 'button' && textOf(node) === words) return node;
  for (const child of node.children) {
    const found = findButton(child, words);
    if (found) return found;
  }
  return null;
}

function setUpPage() {
  installFakeDocument();
  const attrs = {};
  globalThis.document.documentElement = {
    setAttribute(name, value) { attrs[name] = String(value); },
    getAttribute(name) { return name in attrs ? attrs[name] : null; },
    removeAttribute(name) { delete attrs[name]; },
  };
  const sent = [];
  globalThis.fetch = async (path, init) => {
    const body = JSON.parse(init.body);
    sent.push([path, body]);
    return { ok: true, status: 200, headers: { get: () => 'application/json' }, json: async () => ({ theme: 'system' }) };
  };
  const slot = globalThis.document.createElement('div');
  studio.ui.welcomeSlot = slot;
  const header = { children: [], append(...items) { this.children.push(...items); } };
  studio.emit('header', header);
  const [button] = header.children;
  return { button, slot, sent };
}

function showOverview(data) {
  studio.shared.overview = { welcome: data };
  studio.emit('overview', studio.shared.overview);
}

test('the done state needs every item ticked', () => {
  assert.equal(studio.welcomeDone(welcome()), false);
  assert.equal(studio.welcomeDone(welcome(DONE)), true);
  assert.equal(studio.welcomeDone(welcome({ ...DONE, kiroLogin: { action: 'login', ticked: false } })), false);
  assert.equal(studio.welcomeDone(welcome({ ...DONE, kiroLogin: { mode: 'manual', action: 'box', ticked: true } })), true);
  assert.equal(studio.welcomeDone(welcome({ ...DONE, kiroLogin: { mode: 'manual', action: 'box', ticked: false } })), false);
  assert.equal(studio.welcomeDone(null), false);
  assert.deepEqual(studio.welcomeToggleLook(welcome()), { text: 'Welcome checklist', label: 'Welcome checklist' });
  assert.equal(studio.welcomeToggleLook(welcome(DONE)).text, 'Setup \u2713');
  assert.equal(studio.welcomeShown(welcome({ show: true }), null), true);
  assert.equal(studio.welcomeShown(welcome({ show: true }), false), false, 'a click to close wins');
  assert.equal(studio.welcomeShown(welcome({ show: false }), true), true, 'a click to open wins');
  assert.equal(studio.welcomeShown(null, true), false);
});

test('the button opens the checklist, scrolls to it, closes it again, and aria-expanded follows', async () => {
  const { button, slot, sent } = setUpPage();
  assert.equal(button.tag, 'button');
  assert.equal(button.attrs['aria-controls'], 'welcome-slot');
  showOverview(welcome({ show: false }));
  assert.equal(slot.children.length, 0, 'closed at first: the server says not to show it');
  assert.equal(button.attrs['aria-expanded'], 'false');

  button.listeners.click[0]();
  assert.equal(slot.children.length, 1, 'the first click opens it');
  assert.equal(slot.children[0].attrs['aria-label'], 'Welcome checklist');
  assert.equal(button.attrs['aria-expanded'], 'true');
  assert.equal(slot.scrolled.length, 1, 'and scrolls it into view');
  assert.equal(slot.scrolled[0].block, 'start');
  assert.equal(slot.children[0].focused, 1, 'the checklist gets the focus');

  showOverview(welcome({ show: false })); // a poll that has not seen the click yet keeps it open
  assert.equal(slot.children.length, 1);

  button.listeners.click[0]();
  assert.equal(slot.children.length, 0, 'the second click closes it');
  assert.equal(button.attrs['aria-expanded'], 'false');
  showOverview(welcome({ show: true }));
  assert.equal(slot.children.length, 0, 'and it stays closed');

  button.listeners.click[0]();
  assert.equal(slot.children.length, 1, 'a third click opens it again');
  const close = findButton(slot.children[0], 'Close checklist');
  assert.ok(close, 'the checklist has its own Close button');
  close.listeners.click[0]();
  assert.equal(slot.children.length, 0);
  assert.equal(button.attrs['aria-expanded'], 'false');
  assert.equal(button.focused, 1, 'Close puts the focus back on the header button');

  await new Promise((resolve) => setTimeout(resolve, 0));
  assert.deepEqual(sent, [
    ['/api/settings', { welcome: { reopened: true } }],
    ['/api/settings', { welcome: { skipped: true, reopened: false } }],
    ['/api/settings', { welcome: { reopened: true } }],
    ['/api/settings', { welcome: { skipped: true, reopened: false } }],
  ]);
});

test('when every item is done the button reads Setup ✓ and still opens the checklist to change the printer', () => {
  const { button, slot } = setUpPage();
  studio.setWelcomeOpen(false);
  showOverview(welcome({ ...DONE, show: false }));
  assert.equal(button.textContent, 'Setup \u2713');
  assert.match(button.attrs['aria-label'], /^Setup \u2713 /);
  assert.equal(slot.children.length, 0);
  button.listeners.click[0]();
  assert.equal(slot.children.length, 1);
  assert.equal(button.attrs['aria-expanded'], 'true');
  assert.equal(button.textContent, 'Setup \u2713', 'still done while open');
  assert.ok(findButton(slot.children[0], 'Change my printer'), 'the printer can be changed from here');
  showOverview(welcome({ ...DONE, printer: { saved: false, text: 'Choose your printer' } }));
  assert.equal(button.textContent, 'Welcome checklist', 'an item that is no longer done brings the old words back');
});
