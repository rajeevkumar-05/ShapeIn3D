// The pure helpers of studio-parts.js (the Parts inside step).
import test from 'node:test';
import assert from 'node:assert/strict';
import { installFakeDocument, loadAsset } from './load.mjs';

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

test('parts not in the library stay listed, once each, and go into the text for Kiro', () => {
  let unknown = parts.addUnknown([], ['a flux capacitor']);
  unknown = parts.addUnknown(unknown, ['a flux capacitor', ' ', 'a warp coil']);
  assert.deepEqual(unknown, ['a flux capacitor', 'a warp coil']);
  assert.ok(parts.unknownText(unknown).startsWith('Not in the library: a flux capacitor; a warp coil. Kiro will ask for their sizes'));
  assert.equal(parts.unknownText([]), '');
  const text = parts.kiroText([{ id: 'n20_motor', count: 2 }], 'box', { n20_motor: 'N20 micro gear motor' }, unknown);
  assert.ok(text.includes('2 x N20 micro gear motor (n20_motor), a flux capacitor (not in the library), a warp coil (not in the library); body: box.'));
  assert.ok(text.includes('Ask me for the sizes of the parts not in the library.'));
  const only = parts.kiroText([], 'auto', {}, ['a flux capacitor']);
  assert.ok(only.startsWith('/design-interview Build around my parts: a flux capacitor (not in the library); let Kiro choose'));
  assert.ok(!parts.kiroText([{ id: 'n20_motor', count: 1 }], 'box', {}).includes('not in the library'));
});

test('the Check the fit summary does not repeat the limits line the step already shows', async () => {
  const makeNode = installFakeDocument();
  const el = (tag, opts = {}, ...kids) => {
    const node = makeNode(tag);
    if (opts.text !== undefined) node.textContent = opts.text;
    if (opts.class) node.className = opts.class;
    for (const key of ['type', 'id', 'value', 'name', 'htmlFor']) if (opts[key] !== undefined) node[key] = opts[key];
    if (opts.on) for (const [type, fn] of Object.entries(opts.on)) node.addEventListener(type, fn);
    node.append(...kids);
    return node;
  };
  const answers = {
    'GET /api/parts/library': { ok: true, data: { parts: [{ id: 'n20_motor', name: 'N20 micro gear motor' }], problem: null } },
    'POST /api/parts/describe': { ok: true, data: { parts: [{ id: 'n20_motor', count: 1 }], unknown: ['a flux capacitor'] } },
    'POST /api/parts/plan': { ok: true, data: { ok: true, body: 'box', size: '40 x 30 x 20 mm (base)', rows: [], findings: [], notes: [], limits: parts.LIMITS_TEXT } },
    'POST /api/chat/send': { ok: true, data: {} },
  };
  const sent = [];
  const api = async (method, path, data) => { if (path === '/api/chat/send') sent.push(data.text); return answers[`${method} ${path}`]; };
  const handlers = {};
  let section = null;
  parts.init({ el, api, on: (name, fn) => { handlers[name] = fn; }, copyToClipboard: async () => false });
  handlers.listButtons({ after: (node) => { section = node; } });
  const all = (node) => [node, ...(node.children || []).flatMap((child) => (child && child.tag ? all(child) : []))];
  const button = (label) => all(section).find((n) => n.tag === 'button' && n.textContent === label);
  all(section).find((n) => n.id === 'parts-describe').value = 'an N20 motor and a flux capacitor';
  for (const label of ['Find these parts', 'Check the fit', 'Ask Kiro to build it']) {
    for (const fn of button(label).listeners.click) await fn();
  }
  const limits = all(section).filter((n) => n.className === 'small parts-limits');
  assert.equal(limits.length, 1);
  const warning = all(section).find((n) => n.className === 'small parts-unknown');
  assert.ok(warning.textContent.startsWith('Not in the library: a flux capacitor.'), 'the warning stays after Check the fit');
  assert.equal(sent.length, 1);
  assert.ok(sent[0].includes('a flux capacitor (not in the library)'));
});

test('a summary row says whether the part fits', () => {
  assert.equal(parts.rowText({ part: 'n20_motor_1', label: 'N20 micro gear motor 1', where: 'in the base, shaft through the left wall', fits: true }),
    '\u2713 N20 micro gear motor 1: in the base, shaft through the left wall');
  assert.equal(parts.rowText({ part: 'a', where: 'base', fits: true }), '\u2713 a: base');
  assert.equal(parts.rowText({ part: 'b', where: 'inside', fits: false }), '\u2717 b: inside (does not fit)');
  assert.ok(parts.LIMITS_TEXT.includes('does not simulate motion, balance or motor torque'));
  assert.deepEqual(parts.BODY_CHOICES.map((c) => c[0]), ['auto', 'box', 'cylinder', 'sphere']);
});
