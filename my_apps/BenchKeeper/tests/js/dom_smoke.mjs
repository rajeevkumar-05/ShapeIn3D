// Smoke test of Assets/workshop.js: it runs the page script against a minimal stand-in DOM and a fake server, then
// clicks through the Dashboard, example copies, Tools, Parts shelf, Print log, Settings, Object_View, Reprint and the
// stopped-server banner. Offline: no network, no browser. Run by tests/test_workshop_page_dom.py, which skips it when
// node is missing. Exit code 0 means every check passed.
import { fileURLToPath } from 'node:url';

const results = [];
function check(name, condition, extra) {
  results.push({ name, ok: Boolean(condition), extra });
  console.log(`${condition ? 'PASS' : 'FAIL'}  ${name}${condition ? '' : `   -> ${extra === undefined ? '' : String(extra)}`}`);
}
process.on('uncaughtException', (e) => { console.log('CRASH', e && e.stack); process.exit(2); });
// The fake server answers in microtasks and the page's own timers are 0 ms, so a third of each wait (at least 20 ms)
// lets every pending step finish; the waits below are the original upper bounds.
const settle = (ms = 80) => new Promise((resolve) => setTimeout(resolve, Math.max(20, Math.round(ms / 3))));

// ---- minimal DOM ---------------------------------------------------------------------------------------------------
class TextNode {
  constructor(text) { this.nodeType = 3; this.data = String(text); this.parentNode = null; }
  get textContent() { return this.data; }
}
class Element {
  constructor(tag) {
    this.nodeType = 1; this.tagName = tag.toUpperCase(); this.attributes = {}; this.listeners = {}; this._v = undefined;
    this.childNodes = []; this.parentNode = null; this.className = ''; this.hidden = false; this.id = '';
    this.checked = false; this.disabled = false; this.open = false; this._classes = new Set();
    const self = this;
    this.classList = {
      toggle(name, on) { if (on === undefined ? !self._classes.has(name) : on) self._classes.add(name); else self._classes.delete(name); },
      contains(name) { return self._classes.has(name); },
    };
  }
  get value() {
    if (this.tagName === 'SELECT') {
      const options = this.childNodes.filter((n) => n.tagName === 'OPTION');
      const found = options.find((o) => o.value === this._v);
      return found ? found.value : options[0] ? options[0].value : '';
    }
    return this._v === undefined ? '' : this._v;
  }
  set value(v) { this._v = v === undefined ? undefined : String(v); }
  get children() { return this.childNodes.filter((n) => n.nodeType === 1); }
  get firstChild() { return this.childNodes[0] || null; }
  get textContent() { return this.childNodes.map((n) => n.textContent).join(''); }
  set textContent(value) {
    for (const child of this.childNodes) child.parentNode = null;
    this.childNodes = [];
    if (value !== '' && value != null) this.append(String(value));
  }
  append(...items) {
    for (const item of items) {
      const node = typeof item === 'string' ? new TextNode(item) : item;
      if (node.parentNode) node.parentNode.removeChild(node);
      node.parentNode = this;
      this.childNodes.push(node);
    }
  }
  appendChild(node) { this.append(node); return node; }
  removeChild(node) { const at = this.childNodes.indexOf(node); if (at >= 0) this.childNodes.splice(at, 1); node.parentNode = null; }
  replaceChildren(...items) { for (const c of this.childNodes) c.parentNode = null; this.childNodes = []; this.append(...items); }
  remove() { if (this.parentNode) this.parentNode.removeChild(this); }
  replaceWith(node) { const p = this.parentNode; const at = p.childNodes.indexOf(this); p.childNodes[at] = node; node.parentNode = p; this.parentNode = null; }
  setAttribute(k, v) { this.attributes[k] = String(v); if (k === 'id') this.id = String(v); }
  getAttribute(k) { return k in this.attributes ? this.attributes[k] : null; }
  removeAttribute(k) { delete this.attributes[k]; }
  addEventListener(type, fn) { (this.listeners[type] ||= []).push(fn); }
  removeEventListener() {}
  dispatch(type, extra) {
    const event = { type, currentTarget: this, target: this, key: '', preventDefault() {}, stopPropagation() {}, ...(extra || {}) };
    for (const fn of this.listeners[type] || []) fn(event);
  }
  click() { this.dispatch('click'); }
  focus() { document.activeElement = this; }
  select() {}
  showModal() { this.open = true; }
  close() { this.open = false; this.dispatch('close'); }
  matches(sel) {
    const m = /^([a-z0-9]+)?(?:\[([\w-]+)(?:="([^"]*)")?\])?$/i.exec(sel);
    if (!m) return false;
    if (m[1] && this.tagName.toLowerCase() !== m[1].toLowerCase()) return false;
    if (m[2]) { const v = this.getAttribute(m[2]); if (v === null) return false; if (m[3] !== undefined && v !== m[3]) return false; }
    return true;
  }
  querySelectorAll(sel) { const found = []; walk(this, (n) => { if (n !== this && n.matches(sel)) found.push(n); }); return found; }
  querySelector(sel) { return this.querySelectorAll(sel)[0] || null; }
}
function walk(node, fn) { fn(node); for (const c of node.childNodes) if (c.nodeType === 1) walk(c, fn); }
const byId = new Map();
function made(tag, id, attrs) { const e = new Element(tag); if (id) { e.id = id; byId.set(id, e); } for (const [k, v] of Object.entries(attrs || {})) e.setAttribute(k, v); return e; }
const html = made('html'); const body = made('body'); html.append(body);
const header = made('header', 'workshop-header'); const title = made('p', 'workshop-title'); const nextStep = made('p', 'next-step');
const actions = made('div', 'header-actions'); const menu = made('button', 'menu-button'); const notice = made('p', 'notice');
actions.append(menu); header.append(title, nextStep, actions, notice);
const banner = made('p', 'banner'); banner.hidden = true;
const nav = made('nav', 'side-nav');
for (const name of ['dashboard', 'tools', 'shelf', 'log', 'settings']) nav.append(made('a', '', { href: `#/${name}`, 'data-route': name }));
const main = made('main', 'workshop-main');
body.append(header, banner, nav, main);
const metas = { 'workshop-token': 'TOKEN123', 'workshop-instance': 'inst1', 'workshop-system': 'windows' };
const winListeners = {};
const locationState = { _h: '#/dashboard', get hash() { return this._h; }, set hash(v) { this._h = v; queueMicrotask(() => winListeners.hashchange && winListeners.hashchange()); }, reload() { results.push({ name: 'RELOAD', ok: false }); } };
globalThis.document = {
  readyState: 'complete', documentElement: html, body, title: '', activeElement: null,
  createElement: (tag) => new Element(tag), createTextNode: (t) => new TextNode(t),
  getElementById: (id) => byId.get(id) || null,
  querySelector(sel) {
    const m = /^meta\[name="([^"]+)"\]$/.exec(sel);
    if (m) return { getAttribute: () => metas[m[1]] };
    return body.querySelector(sel);
  },
  addEventListener() {},
};
globalThis.location = locationState;
globalThis.window = { addEventListener(type, fn) { winListeners[type] = fn; }, matchMedia: () => ({ matches: false }), devicePixelRatio: 1 };
globalThis.localStorage = { _d: {}, getItem(k) { return this._d[k] ?? null; }, setItem(k, v) { this._d[k] = v; } };
let clipboardText = null;
Object.defineProperty(globalThis, 'navigator', { value: { language: 'en-GB', clipboard: { writeText: async (t) => { clipboardText = t; } } }, configurable: true });

// ---- fake server ---------------------------------------------------------------------------------------------------
const SHA = 'a'.repeat(64);
const calls = [];
const world = {
  down: false,
  name: 'Sharma Works',
  setupFinished: false,
  examples: [{ name: 'TL1_drilling_guide', kind: 'tool', title: 'Drilling guide' }, { name: 'PT1_knob', kind: 'part', title: 'Knob' }],
  exampleOk: false,
  extraEntry: false,
  cards: { count: 2, below: 2, lines: 2, text: '\u20b9100.00' },
};
const settingsDoc = () => ({
  format: 1, name: world.name, currency: '\u20b9',
  printers: [{ id: 'p1', name: 'Prusa MK4S', bed: [250, 210, 220], nozzle: 0.4, gramsPerHour: null, from: 'prusa-mk4s' }],
  materials: [{ id: 'm1', name: 'PLA', density: 1.24, densitySource: 'https://example.org/pla', densityRead: '2026-12-01', pricePerKg: null, fill: 0.5 }],
  machineCostPerHour: null, setup: { saved: ['name'] },
});
const setupDoc = () => ({ finished: world.setupFinished, saved: ['name'], items: { name: true, currency: false, printers: true, materials: false, machine: false }, hasPrinter: true, message: null });
const dashboard = () => ({
  empty: false, emptyText: null,
  belowStock: [{ pack: 'PT2_seal', name: 'Pump seal', machine: 'Coolant pump', inStock: 1, keep: 4, reprint: true, reason: null, reasonCode: null },
    { pack: 'PT3_gear', name: 'Gear', machine: 'Lathe', inStock: 0, keep: 2, reprint: false, reason: 'Use the official replacement part', reasonCode: 'safety_critical' }],
  recentPrints: [{ date: '2026-12-01', part: 'PT2_seal', name: 'Pump seal', quantity: 3, reason: 'broke', costToPrint: '37.4', currency: '\u20b9', costText: '\u20b937.40' }],
  toolsMade: { count: 1, newest: [{ pack: 'TL1_guide', name: 'Guide' }] },
  monthlySaving: { label: 'estimated', month: '2026-12', currency: '\u20b9', amount: '100.00', text: world.cards.text, how: 'Estimated: ...', covered: 1, monthLines: world.cards.lines, leftOut: 1, leftOutMissingCost: 1, leftOutOtherCurrency: 0, leftOutText: 'Left out: 1 line without a cost.' },
  shelfMessage: null, logMessage: null,
});
function overview(query) {
  const p = new URLSearchParams(query);
  return {
    instance: 'inst1', revision: 5, startCommand: '.venv\\Scripts\\python.exe my_apps\\BenchKeeper\\main.py', view: p.get('view'),
    nextStep: `Next step for ${p.get('view')}`, settings: settingsDoc(), setup: setupDoc(), printers: settingsDoc().printers,
    tools: [{ pack: 'TL1_guide', name: 'Guide', jobType: 'drilling or marking guide', state: 'passes', stateText: 'PASSES', approved: true, approvalText: 'Approved' }],
    shelf: { readable: true, message: null, count: world.cards.count, belowStock: world.cards.below }, dashboard: dashboard(), events: [], examples: world.examples,
  };
}
const packView = (over) => ({
  pack: 'TL1_guide', kind: 'tool', tip: 'Print one test piece first: the clearance is built in as sizes.', title: 'Guide', folder: 'TL1_guide',
  state: 'passes', stateText: 'PASSES', approved: false, old: false,
  status: { line: 'PASSES EVERY CHECK', kind: 'pass', spinner: false, greyed: false, note: null }, previousLabel: null,
  findings: [], otherFindings: [], problems: [],
  checks: [{ rule: 'closed', title: 'Closed shape', mark: 'tick', reason: null, more: 0, details: [], greyed: false, note: null }],
  version: { number: 2, sha256: SHA, seen: '2026-12-01T10:00:00Z' }, approval: { approved: false, text: 'Not approved yet' },
  gate: { holds: true, why: null }, maybeEarlier: false, checking: false, checkMessage: null,
  build: { sha256: SHA, state: 'ready', message: null, size: '10 x 10 x 10 mm', partSizes: [], volumes: [{ name: 'a', text: '1 cm\u00b3' }], totalVolume: '1 cm\u00b3', totalVolumeCm3: 1, notBuilt: [] },
  cost: { label: 'estimate', printers: [{ id: 'p1', name: 'Prusa MK4S' }], materials: [{ id: 'm1', name: 'PLA' }], printer: 'p1', material: 'm1', quantity: 1, currency: '\u20b9', building: false,
    steps: [{ name: 'grams', label: 'Grams', state: 'ok', text: '1 g', totalText: '1 g', how: '1 g = 1 cm\u00b3 x 1.24 x 0.5', estimate: true }, { name: 'hours', label: 'Print time', state: 'not_set', text: 'not set', totalText: null, how: 'Enter grams per hour', estimate: true }] },
  history: [{ number: 2, seen: '2026-12-01T10:00:00Z', result: 'passes', resultText: 'PASSES EVERY CHECK', maybeEarlier: false, fixed: ['Closed shape'], stillFailing: [] }, { number: 1, seen: '2026-12-01T09:00:00Z', result: 'fails', resultText: 'FAILS', maybeEarlier: false, fixed: [], stillFailing: [] }],
  historyNote: null, slicers: [{ id: 'prusaslicer', name: 'PrusaSlicer' }], slicerLink: 'https://www.prusa3d.com/page/prusaslicer_424/', reprint: null,
  printBlock: { holds: true, reason: null },
  offers: { approve: true, openInSlicer: true, downloadStl: true, reprint: false, designIt: true, fixWithKiro: false, addToShelf: false, useReplacement: false },
  ...(over || {}),
});
const partView = (over) => packView({
  pack: 'PT2_seal', kind: 'part', tip: null, title: 'Pump seal', folder: 'PT2_seal',
  reprint: { defaultQuantity: 3, maxQuantity: 500, inStock: 1, reasons: ['broke', 'restock', 'new machine'] },
  offers: { approve: true, openInSlicer: false, downloadStl: false, reprint: true, designIt: true, fixWithKiro: false, addToShelf: false, useReplacement: false },
  ...(over || {}),
});
const shelfEntries = () => [
  ...(world.extraEntry ? [{ pack: 'PT7_belt', name: 'Belt', machine: 'Mill', keep: 2, inStock: 5, costToBuy: 12, safetyCritical: false, photo: null, added: '2026-12-01', belowStock: false, safetyText: null, state: 'passes', stateText: 'PASSES' }] : []),
  { pack: 'PT2_seal', name: 'Pump seal', machine: 'Coolant pump', keep: 4, inStock: 1, costToBuy: 350, safetyCritical: false, photo: 'PT2_seal-0123456789abcdef.jpg', added: '2026-12-01', belowStock: true, safetyText: null, state: 'passes', stateText: 'PASSES' },
  { pack: 'PT3_gear', name: 'Gear', machine: 'Lathe', keep: 2, inStock: 0, costToBuy: null, safetyCritical: true, photo: null, added: '2026-12-01', belowStock: true, safetyText: 'Safety-critical', state: 'no_design', stateText: 'No design yet' },
];

function respond(status, data) {
  return { ok: status >= 200 && status < 300, status, headers: { get: (k) => (k.toLowerCase() === 'content-type' ? 'application/json; charset=utf-8' : null) }, json: async () => data, blob: async () => ({}) };
}
const err = (status, message) => respond(status, { error: { code: 'x', message } });
globalThis.fetch = async (path, init) => {
  const method = (init && init.method) || 'GET';
  const body = init && init.body ? (typeof init.body === 'string' ? JSON.parse(init.body) : '<<binary>>') : null;
  calls.push({ method, path, body, headers: init && init.headers });
  if (world.down) throw new TypeError('network down');
  const [url, query = ''] = path.split('?');
  if (url === '/api/overview') return respond(200, overview(query));
  if (url === '/api/catalogue') return respond(200, { entries: [{ id: 'EV1_aa_battery', label: 'AA battery', shape: 'cylinder', sizes: { diameter: 14.5, height: 50.5 }, source: 'https://example.org/aa' }] });
  if (url === '/api/printers') return respond(200, { printers: [{ id: 'prusa-mk4s', maker: 'Prusa', model: 'Original Prusa MK4S', bed: [250, 210, 220], nozzle: 0.4, source: 'https://x', read: '2026-12-01' }] });
  if (url === '/api/shelf' && method === 'GET') return respond(200, { readable: true, entries: shelfEntries() });
  if (url === '/api/printlog') return respond(200, { readable: true, message: null, note: null, lines: dashboard().recentPrints });
  if (url === '/api/tools' && method === 'POST') return respond(200, { pack: 'TL2_new_tool' });
  if (url === '/api/shelf' && method === 'POST') return respond(200, { pack: 'PT4_new' });
  if (url === '/api/shelf/PT2_seal/take') return respond(200, { inStock: 0 });
  if (url === '/api/settings/name') { world.name = body.value; return respond(200, { settings: settingsDoc(), setup: setupDoc() }); }
  if (url.startsWith('/api/settings/')) return respond(200, { settings: settingsDoc(), setup: setupDoc() });
  if (url === '/api/examples/PT1_knob/copy') return respond(200, { pack: 'PT4_new' });
  if (url === '/api/packs/TL1_guide/meshes/' + SHA) return respond(200, { sha256: SHA, parts: [], components: [] });
  if (url === '/api/packs/TL1_guide' && query.includes('message=')) return respond(200, { message: '/design-interview Design a workshop tool ...' });
  if (url === '/api/packs/TL1_guide') return respond(200, packView());
  if (url === '/api/packs/PT2_seal') return respond(200, partView());
  if (url === '/api/packs/PT5_safe') return respond(200, partView({ pack: 'PT5_safe', offers: { approve: false, openInSlicer: false, downloadStl: false, reprint: false, designIt: true, fixWithKiro: false, addToShelf: false, useReplacement: true }, printBlock: { holds: false, reason: { code: 'safety_critical', message: 'Use the official replacement part' } } }));
  if (url === '/api/packs/PT6_orphan') return respond(200, partView({ pack: 'PT6_orphan', offers: { approve: false, openInSlicer: false, downloadStl: false, reprint: false, designIt: true, fixWithKiro: false, addToShelf: true, useReplacement: false }, printBlock: { holds: false, reason: { code: 'not_on_shelf', message: 'This part is not on the Parts shelf; add it to the shelf to print it.' } } }));
  if (url === '/api/packs/TL3_bad') return respond(200, packView({ pack: 'TL3_bad', state: 'fails', status: { line: 'FAILS: 1 finding', kind: 'fail', spinner: false, greyed: false, note: null }, findings: [{ rule: 'fits_bed', label: 'Fits the bed', text: 'Too wide', inPanel: true }], gate: { holds: false, why: 'The part fails a check.' }, printBlock: { holds: false, reason: { code: 'not_ready', message: 'The part fails a check.' } }, offers: { approve: false, openInSlicer: false, downloadStl: false, reprint: false, designIt: true, fixWithKiro: true, addToShelf: false, useReplacement: false } }));
  if (url === '/api/reprints' && method === 'POST') {
    if (world.noSlicer) return respond(200, { id: 'r1', offered: false, download: '/api/packs/PT2_seal/part.stl?reprint=r1', message: 'Download the file and open it in your slicer.' });
    return respond(200, { id: 'r1', offered: true, opening: 'PrusaSlicer' });
  }
  if (url === '/api/packs/PT2_seal/part.stl') return respond(200, {});
  if (url === '/api/reprints/r1/printed') return respond(200, { recorded: true, inStock: 4 });
  if (url === '/api/reprints/r1/cancel') return respond(200, { cancelled: true });
  if (url === '/api/packs/TL1_guide/approve') return respond(200, { approved: true, already: false, version: 2 });
  if (url === '/api/examples/TL1_drilling_guide') return world.exampleOk ? respond(200, packView({ pack: undefined, title: 'Drilling guide', folder: 'TL1_drilling_guide', readOnly: true, offers: ['copy'], history: [] })) : err(404, 'There is no such page in BenchKeeper. Go back to the Dashboard.');
  if (url === '/api/examples/TL1_drilling_guide/copy') return respond(200, { pack: 'TL3_drilling_guide' });
  if (url === '/api/examples/PT1_knob') return respond(200, partView({ pack: undefined, title: 'Knob', folder: 'PT1_knob', readOnly: true, shelfEntry: { name: 'Knob', machine: 'Lathe', keep: 2, inStock: 0, costToBuy: null }, history: [] }));
  if (url === '/api/examples/TL1_broken') {
    const reason = 'This example no longer builds: body: the body could not be built';
    return respond(200, packView({ pack: undefined, title: 'Broken guide', folder: 'TL1_broken', readOnly: true, tip: null, state: 'no_longer_builds', stateText: reason, status: { line: reason, kind: 'fail', spinner: false, greyed: false, note: null }, offers: ['copy'], history: [], approval: undefined, version: undefined }));
  }
  return err(404, 'There is no such page.');
};

// ---- helpers ---------------------------------------------------------------------------------------------------------
const all = (root, pred) => { const found = []; walk(root, (n) => { if (pred(n)) found.push(n); }); return found; };
const button = (root, text) => all(root, (n) => (n.tagName === 'BUTTON' || (n.tagName === 'A' && /\bbutton\b/.test(n.className))) && n.textContent === text)[0];
const buttons = (root) => all(root, (n) => n.tagName === 'BUTTON').map((b) => b.textContent);
const has = (text) => main.textContent.includes(text);
async function go(hash, wait = 150) { locationState.hash = hash; await settle(wait); }
const lastCall = (pred) => [...calls].reverse().find(pred);

// ---- the run ---------------------------------------------------------------------------------------------------------
const page = await import(new URL('../../Assets/workshop.js', import.meta.url).href);
check('pure: parseHash pack', page.parseHash('#/pack/TL1_guide/version/3').version === 3);
check('pure: parseHash unknown is the dashboard', page.parseHash('#/nonsense').name === 'dashboard');
check('pure: overviewQuery example', page.overviewQuery({ route: page.parseHash('#/example/PT1_knob'), since: 3 }) === 'view=object&example=PT1_knob&since=3');
await settle(200);

check('title set from the workshop name', document.title === 'Sharma Works \u2013 BenchKeeper', document.title);
check('workshop name in header', title.textContent === 'Sharma Works');
check('next step line shown', nextStep.textContent === 'Next step for dashboard', nextStep.textContent);
check('dashboard heading', has('Dashboard'));
check('setup checklist shown while unfinished', has('Finish the setup checklist') && has('Workshop name') && has('Machine cost per hour'));
check('below stock reprint button', Boolean(button(main, 'Reprint')));
check('below stock reason text', has('Use the official replacement part'));
check('recent prints table', has('Pump seal') && has('Cost to print (estimate)') && has('\u20b937.40'));
check('tools made', has('Tools made: 1'));
check('monthly saving labelled estimated', has('(estimated)') && has('Covers 1 of 2 lines') && has('Left out: 1 line without a cost.'));
check('nav current page', nav.children[0].getAttribute('aria-current') === 'page');
const cardsNow = () => all(main, (n) => n.className === 'summary-card').map((c) => c.children.slice(1).map((x) => x.textContent).join(' '));
check('four summary cards with the right numbers', JSON.stringify(cardsNow()) === JSON.stringify(['2 Items on the shelf', '2 Items low on stock', '2 Prints logged this month', '\u20b9100.00 Estimated saving in 2026-12']), cardsNow().join('|'));
check('summary cards come first, each with an icon drawn by CSS', main.textContent.indexOf('Items on the shelf') < main.textContent.indexOf('Finish the setup checklist') && all(main, (n) => String(n.className).startsWith('summary-icon')).length === 4 && all(main, (n) => String(n.className).startsWith('summary-icon')).every((n) => n.getAttribute('aria-hidden') === 'true' && n.childNodes.length === 0));
world.cards = { count: 9, below: 0, lines: 12, text: '\u20b9250.00' }; page.pollNow(); await settle(200);
check('summary cards follow the data', JSON.stringify(cardsNow()) === JSON.stringify(['9 Items on the shelf', '0 Items low on stock', '12 Prints logged this month', '\u20b9250.00 Estimated saving in 2026-12']), cardsNow().join('|'));
world.cards = { count: 2, below: 2, lines: 2, text: '\u20b9100.00' }; page.pollNow(); await settle(200);

await button(main, 'Open the example').click(); await settle(30);
check('example chooser lists both', buttons(main).includes('Open Drilling guide (tool)') && buttons(main).includes('Open Knob (spare part)'), buttons(main).join('|'));
button(main, 'Open Knob (spare part)').click(); await settle(200);
check('example route', locationState.hash === '#/example/PT1_knob');
check('example label', has('Example (read-only)'), main.textContent.slice(0, 300));
check('example make my own copy only', Boolean(button(main, 'Make my own copy')) && !button(main, 'Approve') && !button(main, 'Reprint') && !button(main, 'Design it') && !button(main, 'Fix with Kiro') && !has('History'));
check('example shelf name shown', has('On the example shelf: Knob, used on Lathe'));
button(main, 'Make my own copy').click(); await settle(30);
const dialog = all(body, (n) => n.tagName === 'DIALOG')[0];
check('part copy dialog opens with example values', dialog && dialog.textContent.includes('Is this part safety-critical?'));
const radios = all(dialog, (n) => n.tagName === 'INPUT' && n.type === 'radio');
check('safety radios unselected', radios.length === 2 && radios.every((r) => r.checked === false));
const nameInput = all(dialog, (n) => n.tagName === 'INPUT' && n.type === 'text')[0];
check('example name prefilled', nameInput.value === 'Knob', nameInput.value);
button(dialog, 'Make my own copy').click(); await settle(30);
check('safety must be answered', dialog.textContent.includes('Answer the safety question first'), dialog.textContent.slice(-200));
radios[1].checked = true;
button(dialog, 'Make my own copy').click(); await settle(100);
const copyCall = lastCall((c) => c.path === '/api/examples/PT1_knob/copy');
check('copy POST body', copyCall && copyCall.body.safetyCritical === false && copyCall.body.name === 'Knob', JSON.stringify(copyCall));
check('copy POST carries the token', copyCall && copyCall.headers['X-Workshop-Token'] === 'TOKEN123');
await settle(150);
check('lands on the new pack', locationState.hash === '#/pack/PT4_new', locationState.hash);

await go('#/example/TL1_drilling_guide', 250);
check('example without data source shows the message', has('There is no such page'), main.textContent.slice(0, 200));
world.exampleOk = true; page.pollNow(); await settle(300);
check('tool example read-only view', has('Example (read-only)') && Boolean(button(main, 'Make my own copy')));
button(main, 'Make my own copy').click(); await settle(200);
check('tool copy goes to the new pack', locationState.hash === '#/pack/TL3_drilling_guide', locationState.hash);

await go('#/example/TL1_broken', 300);
check('broken example shows the reason', has('This example no longer builds: body: the body could not be built'), main.textContent.slice(0, 300));
check('broken example is still marked read-only and offers only a copy', has('Example (read-only)') && Boolean(button(main, 'Make my own copy')) && !button(main, 'Approve') && !button(main, 'Design it') && !has('History'));
check('example view asks the example route, with no pack route', Boolean(lastCall((c) => c.path === '/api/examples/TL1_broken')) && !calls.some((c) => c.path.startsWith('/api/packs/undefined')));
check('overview for an example sends the example name', Boolean(lastCall((c) => c.path.startsWith('/api/overview?') && c.path.includes('example=TL1_broken'))));

await go('#/tools', 200);
check('tools list', has('Guide') && has('drilling or marking guide') && has('PASSES') && has('Approved'));
check('make a tool form', has('Make a tool') && Boolean(button(main, 'Make the tool')));
check('no safety flag on tools', !has('safety-critical'));
button(main, 'Make the tool').click(); await settle(30);
check('tool form names the field and range', has('The name must be 1 to 80 characters.'));
const byLabelText = (label) => { const l = all(main, (n) => n.tagName === 'LABEL' && n.textContent === label)[0]; return l ? all(main, (n) => n.id === l.htmlFor)[0] : null; };
byLabelText('Name of the tool').value = 'Drill guide';
button(main, 'Make the tool').click(); await settle(30);
check('box size range message', has('Length must be from 0.1 to 1000 mm.'));
byLabelText('Length (mm)').value = '120';
byLabelText('Width (mm)').value = '40';
byLabelText('Height (mm)').value = '18';
button(main, 'Make the tool').click(); await settle(150);
const toolCall = lastCall((c) => c.path === '/api/tools');
check('tool POST body', toolCall && toolCall.body.name === 'Drill guide' && toolCall.body.workpiece.shape === 'box' && toolCall.body.workpiece.size.join() === '120,40,18' && toolCall.body.clearance === 0.3 && toolCall.body.count === 1 && toolCall.body.printer === 'p1' && toolCall.body.material === 'm1', JSON.stringify(toolCall && toolCall.body));
check('tool lands on its Object_View', locationState.hash === '#/pack/TL2_new_tool', locationState.hash);

await go('#/shelf', 250);
const entryRows = () => all(main, (n) => n.tagName === 'TBODY' && String(n.className).includes('shelf-entry'));
const rowCells = (row) => all(row, (n) => n.tagName === 'TD' && n.getAttribute('data-label')).map((n) => n.textContent);
check('shelf entries', has('Pump seal') && has('Gear') && has('Safety-critical'));
check('shelf is a table with column headings', JSON.stringify(all(main, (n) => n.tagName === 'TH').map((n) => n.textContent)) === JSON.stringify(['Part', 'Used on', 'In stock', 'Keep on hand', 'Cost to buy', 'Status']));
check('shelf row cells hold the part and its numbers', entryRows().length === 2 && rowCells(entryRows()[0]).slice(0, 5).join('|') === 'Pump seal|Coolant pump|1|4|350' && rowCells(entryRows()[1]).slice(0, 5).join('|') === 'Gear|Lathe|0|2|not set', entryRows().map((r) => rowCells(r).join('|')).join(' / '));
check('shelf numbers are right-aligned columns', all(main, (n) => n.tagName === 'TH' && n.className === 'num').length === 3 && all(entryRows()[0], (n) => n.tagName === 'TD' && n.className === 'num').length === 3);
check('shelf photo', all(main, (n) => n.tagName === 'IMG').some((i) => i.src === '/api/photos/PT2_seal-0123456789abcdef.jpg'));
check('shelf buttons', buttons(main).includes('Take one from stock') && buttons(main).includes('Edit') && buttons(main).includes('Delete\u2026') && buttons(main).includes('Mark as safety-critical') && buttons(main).includes('Clear the safety flag\u2026'));
check('safety-critical part shows the replacement text, not Reprint', has('Use the official replacement part') && all(main, (n) => n.tagName === 'BUTTON' && n.textContent === 'Reprint').length === 1);
button(main, 'Add a spare part').click(); await settle(30);
check('add form open', has('Add a spare part') && has('gas, heat, brakes, mains electrics, food contact'));
const addRadios = all(main, (n) => n.tagName === 'INPUT' && n.type === 'radio');
check('add form radios unselected', addRadios.length === 2 && addRadios.every((r) => r.checked === false));
byLabelText('Name of the part (1 to 80 characters)').value = 'Belt';
byLabelText('Keep on hand (0 to 10,000)').value = '2';
byLabelText('In stock (0 to 10,000)').value = '0';
button(main, 'Add the spare part').click(); await settle(30);
check('add needs the safety answer', has('Answer the safety question first'));
all(main, (n) => n.tagName === 'INPUT' && n.type === 'radio' && n.value === 'yes')[0].checked = true;
button(main, 'Add the spare part').click(); await settle(100);
const addCall = lastCall((c) => c.path === '/api/shelf' && c.method === 'POST');
check('add POST body', addCall && addCall.body.safetyCritical === true && addCall.body.keep === 2 && addCall.body.costToBuy === null, JSON.stringify(addCall && addCall.body));
button(main, 'Take one from stock').click(); await settle(50);
check('take one POST', Boolean(lastCall((c) => c.path === '/api/shelf/PT2_seal/take')));
button(main, 'Clear the safety flag\u2026').click(); await settle(30);
check('clear flag asks for the typed name', has("Type the part's name (Gear) to confirm"));

// The search box, the count line and the low-stock badge, with a third part that is not below its keep-on-hand.
world.extraEntry = true;
await go('#/dashboard', 150); await go('#/shelf', 250);
const searchBox = all(main, (n) => n.tagName === 'INPUT' && n.getAttribute('aria-controls'))[0];
const countLine = all(main, (n) => String(n.className).includes('shelf-count'))[0];
const shownNames = () => entryRows().filter((r) => !r.hidden).map((r) => all(r, (n) => n.tagName === 'A')[0].textContent);
const typeSearch = (text) => { searchBox.value = text; searchBox.dispatch('input'); };
check('search box has a label and the count line is a live region', Boolean(searchBox) && all(main, (n) => n.tagName === 'LABEL' && n.htmlFor === searchBox.id && n.textContent.length > 0).length === 1 && countLine.getAttribute('role') === 'status' && countLine.getAttribute('aria-live') === 'polite');
check('count line starts with every part', countLine.textContent === '3 of 3 items' && shownNames().length === 3, countLine.textContent);
check('low-stock badge only on parts below keep-on-hand', all(main, (n) => n.className === 'badge-low').length === 2 && !all(entryRows()[0], (n) => n.className === 'badge-low').length && all(entryRows()[1], (n) => n.className === 'badge-low').length === 1 && all(entryRows()[2], (n) => n.className === 'badge-low').length === 1, entryRows().map((r) => rowCells(r).join('|')).join(' / '));
check('rows alternate for the zebra stripes', !entryRows()[0].classList.contains('alt') && entryRows()[1].classList.contains('alt') && !entryRows()[2].classList.contains('alt'));
check('clear button hidden while the search is empty', button(main, 'Clear search').hidden === true);
typeSearch('PUMP');
check('search filters rows by name, any case', JSON.stringify(shownNames()) === JSON.stringify(['Pump seal']) && countLine.textContent === '1 of 3 items', countLine.textContent);
check('clear button shows once there is text', button(main, 'Clear search').hidden === false);
typeSearch('zzz');
const noMatchNote = all(main, (n) => n.tagName === 'P' && n.textContent.startsWith('No spare part has a name like that'))[0];
check('no match: nothing shown and the count says so', shownNames().length === 0 && countLine.textContent === '0 of 3 items' && noMatchNote.hidden === false);
typeSearch('e');
check('search is client-side only', shownNames().length === 3 && !calls.some((c) => c.path.includes('search') || c.path.includes('q=')));
typeSearch('gear');
check('filtering restarts the zebra stripes', JSON.stringify(shownNames()) === JSON.stringify(['Gear']) && !entryRows()[2].classList.contains('alt'));
button(main, 'Clear search').click();
check('clear resets the search, the rows and the count', searchBox.value === '' && shownNames().length === 3 && countLine.textContent === '3 of 3 items' && button(main, 'Clear search').hidden === true && noMatchNote.hidden === true);
check('clear puts the focus back in the search box', document.activeElement === searchBox);
typeSearch('belt'); searchBox.dispatch('keydown', { key: 'Escape' });
check('Escape clears the search too', searchBox.value === '' && countLine.textContent === '3 of 3 items');
world.extraEntry = false;

await go('#/log', 200);
check('print log table', has('Print log') && has('Pump seal') && has('print_log.csv'));
check('print log read from its own route', Boolean(lastCall((c) => c.path === '/api/printlog')));

await go('#/settings', 250);
check('settings sections', has('Setup checklist') && has('Workshop name') && has('Currency') && has('Printers') && has('Materials') && has('Machine cost per hour'));
check('materials show their density source', has('Density from https://example.org/pla, read 2026-12-01.'));
const nameField = byLabelText('Workshop name (1 to 80 characters)'); nameField.value = 'New Name';
button(main, 'Save the name').click(); await settle(100);
const saveCall = lastCall((c) => c.path === '/api/settings/name');
check('settings POST', saveCall && saveCall.body.value === 'New Name');
check('saved text', has('Saved.'));
check('header follows the saved name', title.textContent === 'New Name', title.textContent);
button(main, 'Save the printers').click(); await settle(100);
const printersCall = lastCall((c) => c.path === '/api/settings/printers');
check('printers POST value', printersCall && printersCall.body.value[0].id === 'p1' && printersCall.body.value[0].gramsPerHour === null && printersCall.body.value[0].bed.join() === '250,210,220', JSON.stringify(printersCall && printersCall.body));

await go('#/pack/TL1_guide', 300);
check('object: title and folder', has('Guide') && has('TL1_guide'));
check('object: test piece tip', has('Test piece: Print one test piece first'));
check('object: status', has('PASSES EVERY CHECK'));
check('object: facts', has('Size') && has('10 x 10 x 10 mm'));
check('object: checks', has('The checks') && has('Closed shape'));
check('object: cost estimate', has('Cost estimate') && has('Grams: ') && has('(estimate)') && has('1 g = 1 cm\u00b3 x 1.24 x 0.5') && has('not set'));
check('object: print actions as offered', ['Approve', 'Open in PrusaSlicer', 'Download STL', 'Design it', 'Save as a spare part'].every((t) => buttons(main).includes(t)), buttons(main).join('|'));
check('object: no Reprint/Fix for a passing tool', !buttons(main).includes('Reprint') && !buttons(main).includes('Fix with Kiro'));
check('object: history', has('History') && has('Version 2') && has('Look at this version') && has('Fixed: Closed shape'));
button(main, 'Design it').click(); await settle(100);
check('Design it copies the prepared message', clipboardText === '/design-interview Design a workshop tool ...', String(clipboardText));
check('Design it tells where to paste', has("Copied: now paste it into Kiro's chat (Ctrl+V)"));
button(main, 'Approve').click(); await settle(150);
check('approve POST has sha', lastCall((c) => c.path === '/api/packs/TL1_guide/approve').body.sha256 === SHA);
const changed = all(main, (n) => n.tagName === 'SELECT' && n.getAttribute('data-choice') === 'material')[0];
check('cost choices exist', Boolean(changed));
changed.value = 'm1'; changed.dispatch('change'); await settle(150);
check('cost choice refetches with the choice', Boolean(lastCall((c) => c.path.startsWith('/api/packs/TL1_guide?') && c.path.includes('material=m1'))));
const qty = all(main, (n) => n.tagName === 'INPUT' && n.getAttribute('data-choice') === 'quantity')[0];
qty.value = '0'; qty.dispatch('change'); await settle(30);
check('quantity range message', has('The quantity must be a whole number from 1 to 500.'));

await go('#/pack/TL3_bad', 300);
check('failing part: Fix with Kiro, no print actions', buttons(main).includes('Fix with Kiro') && !buttons(main).includes('Approve') && !buttons(main).includes('Download STL') && has('The part fails a check.'));

await go('#/pack/PT5_safe', 300);
check('safety-critical part: replacement text, no print buttons', has('Use the official replacement part') && !buttons(main).includes('Approve') && !buttons(main).includes('Reprint') && !buttons(main).some((t) => t.startsWith('Open in')) && !buttons(main).includes('Download STL'), buttons(main).join('|'));

await go('#/pack/PT6_orphan', 300);
check('part without an entry: add to shelf, no print actions', buttons(main).includes('Add it to the parts shelf') && !buttons(main).includes('Approve') && !buttons(main).includes('Reprint'));
button(main, 'Add it to the parts shelf').click(); await settle(30);
const orphanDialog = all(body, (n) => n.tagName === 'DIALOG')[0];
const orphanName = orphanDialog && all(orphanDialog, (n) => n.tagName === 'INPUT' && n.type === 'text')[0];
check('add-to-shelf form opens prefilled', Boolean(orphanName) && orphanName.value === 'Pump seal', orphanName && orphanName.value);
const inDialog = (label) => { const l = all(orphanDialog, (n) => n.tagName === 'LABEL' && n.textContent === label)[0]; return l ? all(orphanDialog, (n) => n.id === l.htmlFor)[0] : null; };
inDialog('Keep on hand (0 to 10,000)').value = '2';
inDialog('In stock (0 to 10,000)').value = '0';
all(orphanDialog, (n) => n.tagName === 'INPUT' && n.type === 'radio' && n.value === 'no')[0].checked = true;
button(orphanDialog, 'Add it to the parts shelf').click(); await settle(100);
const orphanCall = lastCall((c) => c.path === '/api/shelf' && c.method === 'POST' && c.body && c.body.existingPack);
check('add-to-shelf sends existingPack', orphanCall && orphanCall.body.existingPack === 'PT6_orphan' && orphanCall.body.safetyCritical === false, JSON.stringify(orphanCall && orphanCall.body));

await go('#/pack/PT2_seal', 300);
check('part: Reprint offered, no Open in slicer or Download STL', buttons(main).includes('Reprint') && !buttons(main).includes('Download STL') && !buttons(main).some((t) => t.startsWith('Open in')));
button(main, 'Reprint').click(); await settle(150);
const rd = all(body, (n) => n.tagName === 'DIALOG')[0];
check('reprint dialog', rd && rd.textContent.includes('Quantity (1 to 500)') && rd.textContent.includes('Reason') && rd.textContent.includes('Cost estimate'), rd && rd.textContent.slice(0, 300));
const qInput = all(rd, (n) => n.tagName === 'INPUT' && n.type === 'number')[0];
check('reprint default quantity', qInput.value === '3', qInput.value);
button(rd, 'Start the reprint').click(); await settle(100);
const rp = lastCall((c) => c.path === '/api/reprints');
check('reprint POST body', rp && rp.body.pack === 'PT2_seal' && rp.body.quantity === 3 && rp.body.reason === 'broke' && rp.body.printer === 'p1' && rp.body.material === 'm1' && rp.body.slicer === 'prusaslicer', JSON.stringify(rp && rp.body));
check('Printed? asked after the slicer started', rd.textContent.includes('Printed?') && Boolean(button(rd, 'Printed')) && Boolean(button(rd, 'Cancel')));
button(rd, 'Printed').click(); await settle(100);
check('Printed POST', Boolean(lastCall((c) => c.path === '/api/reprints/r1/printed')));
check('dialog closed after recording', all(body, (n) => n.tagName === 'DIALOG').length === 0);

// Reprint without a slicer: Download STL, then the dialog must not say "Opened in undefined".
world.noSlicer = true;
URL.createObjectURL = () => 'blob:test';
URL.revokeObjectURL = () => {};
button(main, 'Reprint').click(); await settle(150);
const rdn = all(body, (n) => n.tagName === 'DIALOG')[0];
button(rdn, 'Start the reprint').click(); await settle(100);
check('no slicer: asks for the download first', Boolean(button(rdn, 'Download STL')) && !rdn.textContent.includes('Opened in'), rdn.textContent);
button(rdn, 'Download STL').click(); await settle(150);
check('no slicer: downloaded text', rdn.textContent.includes('Downloaded. Open the file in your slicer, print it, then come back here.'), rdn.textContent);
check('no slicer: never says undefined', !rdn.textContent.includes('undefined') && !rdn.textContent.includes('Opened in'), rdn.textContent);
check('no slicer: Printed? asked', Boolean(button(rdn, 'Printed')));
button(rdn, 'Printed').click(); await settle(100);
world.noSlicer = false;

await go('#/dashboard', 200);
button(main, 'Reprint').click(); await settle(200);
check('dashboard Reprint opens the dialog too', all(body, (n) => n.tagName === 'DIALOG').length === 1);
const d2 = all(body, (n) => n.tagName === 'DIALOG')[0];
button(d2, 'Cancel').click(); await settle(50);
check('closing a dialog without Printed sends no cancel when nothing was started', !lastCall((c) => c.path.endsWith('/cancel')));

// the stopped-server banner
world.down = true; locationState.hash = '#/dashboard'; page.pollNow(); await settle(300);
check('banner when the server stops', banner.hidden === false && banner.textContent === 'BenchKeeper has stopped: start it again with .venv\\Scripts\\python.exe my_apps\\BenchKeeper\\main.py', banner.textContent);
world.down = false; page.pollNow(); await settle(300);
check('banner clears on reconnect', banner.hidden === true, banner.textContent);

// theme switch
const themeButton = byId.get('header-actions').children.find((c) => c.id === 'theme-button');
check('theme button exists', Boolean(themeButton) && html.getAttribute('data-theme') === 'light');
themeButton.click();
check('theme switches to dark', html.getAttribute('data-theme') === 'dark' && themeButton.textContent === 'Switch to light mode');

// no style attributes
let styled = 0; walk(html, (n) => { if (n.getAttribute && n.getAttribute('style') !== null) styled += 1; });
check('no style attributes', styled === 0);

let failed = 0;
for (const r of results) { if (!r.ok) failed += 1; }
console.log(`${results.length - failed} passed, ${failed} failed (${fileURLToPath(import.meta.url).split(/[\\/]/).pop()})`);
process.exit(failed ? 1 : 0);
