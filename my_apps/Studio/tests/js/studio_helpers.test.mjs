import assert from 'node:assert/strict';
import { test } from 'node:test';

import { installFakeDocument, loadAsset } from './load.mjs';

const studio = await loadAsset('studio.js');

test('copy templates are exactly the clipboard texts of Requirement 11', () => {
  assert.deepEqual(studio.copyText('make', null, ''), { ok: true, text: '/design-interview ' });
  assert.deepEqual(studio.copyText('repair', null, ''), { ok: true, text: '/design-interview repair: ' });
  assert.deepEqual(studio.copyText('change', 'OB1_case', 'make it 2 mm thicker'), {
    ok: true,
    text: 'In packs/OB1_case: make it 2 mm thicker',
  });
});

test('the typed text is checked before it is copied or sent', () => {
  assert.equal(studio.copyText('change', 'OB1_case', '   ').line, 'Type what you want to change first.');
  assert.equal(studio.messageText('message', null, '').line, 'Type what you want to say to Kiro first.');
  const long = studio.copyText('change', 'OB1_case', 'x'.repeat(2001));
  assert.equal(long.ok, false);
  assert.equal(long.line, 'That message is 2001 characters long. Please keep it to 2,000 characters or fewer.');
  assert.equal(studio.copyText('change', '', 'text').line, 'Choose an object first.');
  assert.equal(studio.copyText('nope', null, 'x').ok, false);
});

test('a sent message differs from a copied one only where the design says', () => {
  assert.equal(studio.messageText('make', null, '').text, '/design-interview');
  assert.equal(studio.messageText('repair', null, '').text, '/design-interview repair: ');
  assert.equal(studio.messageText('change', 'OB2_x', 'hello').text, 'In packs/OB2_x: hello');
  assert.equal(studio.messageText('message', null, ' as typed ').text, ' as typed ');
});

test('characters are counted as code points, like the server does', () => {
  assert.equal(studio.textLength('a\u{1F600}b'), 3);
});

test('the next step line shows Cmd on a Mac and Ctrl elsewhere', () => {
  const line = "Paste it into Kiro's chat (Ctrl+V) or copy (Ctrl+C)";
  assert.equal(studio.localizeKeys(line, 'mac'), "Paste it into Kiro's chat (Cmd+V) or copy (Cmd+C)");
  assert.equal(studio.localizeKeys(line, 'windows'), line);
  assert.equal(studio.localizeKeys(null, 'mac'), '');
});

test('dates use the given locale and zone, and an empty value gives nothing', () => {
  const text = studio.formatDateTime('2026-11-30T17:20:00Z', 'en-GB', 'UTC');
  assert.match(text, /30 Nov 2026/);
  assert.match(text, /17:20/);
  assert.equal(studio.formatDateTime('', 'en-GB', 'UTC'), '');
  assert.equal(studio.formatDateTime('not a date', 'en-GB', 'UTC'), '');
  assert.equal(studio.cardDateText({}, 'en-GB'), '');
  assert.match(studio.cardDateText({ reportTime: '2026-11-30T17:20:00Z' }, 'en-GB', 'UTC'), /^Checked 30 Nov 2026/);
});

test('routes round-trip through the hash', () => {
  for (const route of [
    { name: 'list', pack: null, version: null },
    { name: 'object', pack: 'OB3_aa_holder', version: null },
    { name: 'object', pack: 'OB3_aa_holder', version: 4 },
  ]) {
    const parsed = studio.parseHash(studio.routeHash(route));
    assert.equal(parsed.name, route.name);
    assert.equal(parsed.pack, route.pack);
    assert.equal(parsed.version, route.version);
  }
  assert.equal(studio.parseHash('#/object/../etc').name, 'list');
});

test('button modes follow the chat state and fall back to copy', () => {
  const chat = { state: { buttons: { make: 'send', repair: 'busy', change: 'copy' } } };
  assert.equal(studio.buttonMode(chat, 'make'), 'send');
  assert.equal(studio.buttonMode(chat, 'repair'), 'busy');
  assert.equal(studio.buttonMode(chat, 'change'), 'copy');
  assert.equal(studio.buttonMode(null, 'make'), 'copy');
  assert.equal(studio.buttonMode({ state: {} }, 'make'), 'copy');
  assert.equal(studio.askLabel('send'), 'Send');
  assert.equal(studio.askLabel('copy'), 'Copy');
  assert.equal(studio.modeLine('send'), 'Sends it to Kiro in the chat panel');
  assert.equal(studio.modeLine('busy'), 'Kiro is answering: press Stop first');
  assert.equal(studio.modeLine('copy'), "Copies it for Kiro's chat");
  assert.match(studio.sentHint('make'), /for example: a holder for two AA batteries$/);
  assert.match(studio.sentHint('repair'), /for example: the broken hinge of a cupboard door$/);
});

test('custom printer fields are checked against the ranges', () => {
  const good = studio.validateCustomPrinter({ length: '250', width: '210', height: '220', nozzle: '0.4' });
  assert.deepEqual(good, { ok: true, bed: [250, 210, 220], nozzle: 0.4 });
  assert.equal(studio.validateCustomPrinter({ length: '49', width: '210', height: '220', nozzle: '0.4' }).ok, false);
  assert.equal(studio.validateCustomPrinter({ length: '250', width: '1001', height: '220', nozzle: '0.4' }).ok, false);
  assert.equal(studio.validateCustomPrinter({ length: '250', width: '210', height: '220', nozzle: '2.1' }).ok, false);
  assert.equal(studio.validateCustomPrinter({ length: '', width: '210', height: '220', nozzle: '0.4' }).ok, false);
  assert.match(studio.validateCustomPrinter({ length: 'x', width: '1', height: '1', nozzle: '1' }).message, /numbers/);
  assert.equal(
    studio.printerLabel({ maker: 'Prusa', model: 'MK4S', bed: [250, 210, 220], nozzle: 0.4 }),
    'Prusa MK4S: 250 x 210 x 220 mm bed, 0.4 mm nozzle',
  );
});

test('the welcome checklist has four rows that follow the chat', () => {
  const welcome = {
    show: true,
    engine: { state: 'ready', text: 'The design engine works.' },
    studio: { ticked: true },
    kiroLogin: { mode: 'automatic', action: 'login', ticked: false, text: 'Run kiro-cli login' },
    printer: { saved: false, text: 'Choose your printer' },
  };
  const plan = studio.welcomePlan(welcome);
  assert.deepEqual(plan.map((row) => row.key), ['engine', 'studio', 'kiroLogin', 'printer']);
  assert.deepEqual(plan.map((row) => row.mark), ['tick', 'tick', 'cross', 'cross']);
  const manual = studio.welcomePlan({ ...welcome, kiroLogin: { mode: 'manual', action: 'box', ticked: true, text: 'Tick' } });
  assert.equal(manual[2].mark, 'box');
  assert.equal(studio.welcomePlan({ ...welcome, kiroLogin: { action: 'checking', ticked: false } })[2].mark, 'spin');
  assert.equal(studio.welcomePlan({ ...welcome, kiroLogin: { ticked: true } })[2].mark, 'tick');
  assert.deepEqual(studio.welcomePlan(null), []);
});

test('text goes in through textContent only, and style and handler attributes are refused', () => {
  installFakeDocument();
  const node = studio.el('p', { text: '<img src=x onerror=alert(1)>', attrs: { style: 'color:red', onclick: 'x()', title: 't' } }, 'child <b>');
  assert.equal(node.textContent, '<img src=x onerror=alert(1)>');
  assert.equal(node.attrs.style, undefined);
  assert.equal(node.attrs.onclick, undefined);
  assert.equal(node.attrs.title, 't');
  assert.equal(node.children[0].text, 'child <b>');
  assert.throws(() => {
    node.innerHTML = 'x';
  });
});

test('hooks run late listeners at once for the once-only names', () => {
  const seen = [];
  studio.emit('welcome', 'slot');
  studio.on('welcome', (value) => seen.push(value));
  assert.deepEqual(seen, ['slot']);
  assert.ok(studio.HOOK_NAMES.includes('askActions'));
});
