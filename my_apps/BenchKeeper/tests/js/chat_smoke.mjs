// Smoke test of Assets/workshop-chat.js: the page script and the chat script run against a minimal stand-in DOM and a
// fake poll/send server. It checks the three buttons (Design it, Fix with Kiro and Send) in each mode (send, busy and
// copy), the install and login help with its Copy button, the streamed reply with its Credits_Line, the saved-rules
// line, text inserted as text, Stop and New chat. Offline: no network, no browser, no Kiro CLI. Run by
// tests/test_workshop_page_chat.py, which skips it when node is missing. Exit code 0 means every check passed.
import { fileURLToPath } from 'node:url';

const results = [];
function check(name, condition, extra) {
  results.push({ name, ok: Boolean(condition), extra });
  console.log(`${condition ? 'PASS' : 'FAIL'}  ${name}${condition ? '' : `   -> ${extra === undefined ? '' : String(extra)}`}`);
}
process.on('uncaughtException', (e) => { console.log('CRASH', e && e.stack); process.exit(2); });
// The fake server answers in microtasks, so a third of each wait (at least 20 ms) lets every pending step finish.
const settle = (ms = 80) => new Promise((resolve) => setTimeout(resolve, Math.max(20, Math.round(ms / 3))));
async function until(condition, ms = 4000) {
  const end = Date.now() + ms;
  while (Date.now() < end) {
    if (condition()) return true;
    await settle(20);
  }
  return condition();
}

// ---- minimal DOM ---------------------------------------------------------------------------------------------------
class TextNode {
  constructor(text) { this.nodeType = 3; this.data = String(text); this.parentNode = null; }
  get textContent() { return this.data; }
}
class Element {
  constructor(tag) {
    this.nodeType = 1; this.tagName = tag.toUpperCase(); this.attributes = {}; this.listeners = {}; this._v = undefined;
    this.childNodes = []; this.parentNode = null; this.className = ''; this.hidden = false; this.id = '';
    this.checked = false; this.disabled = false; this._classes = new Set();
    const self = this;
    this.classList = {
      toggle(name, on) { if (on === undefined ? !self._classes.has(name) : on) self._classes.add(name); else self._classes.delete(name); },
      contains(name) { return self._classes.has(name); },
    };
  }
  get value() { return this._v === undefined ? '' : this._v; }
  set value(v) { this._v = v === undefined ? undefined : String(v); }
  get children() { return this.childNodes.filter((n) => n.nodeType === 1); }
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
  select() { this.selected = true; }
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
let clipboardWorks = true;
Object.defineProperty(globalThis, 'navigator', {
  value: { language: 'en-GB', clipboard: { writeText: async (t) => { if (!clipboardWorks) throw new Error('refused'); clipboardText = t; } } },
  configurable: true,
});

// ---- the fake server: the page's own routes and the four chat routes ------------------------------------------------
const SHA = 'a'.repeat(64);
const calls = [];
const COPY_ALL = { design: 'copy', fix: 'copy', send: 'copy' };
const SEND_ALL = { design: 'send', fix: 'send', send: 'send' };
const BUSY_ALL = { design: 'busy', fix: 'busy', send: 'busy' };
const INSTALL = 'winget install Kiro.KiroCli';
function chatState(phase, over) {
  const base = {
    phase, reason: null, available: false, line: `line for ${phase}`, spinner: false,
    offer: { send: false, stop: false, newChat: null }, fix: null, buttons: COPY_ALL,
  };
  return { ...base, ...(over || {}) };
}
const chat = { conversation: 'c1', seq: 1, events: [], messages: [], nextMessage: 1, state: chatState('starting', { spinner: true }) };
function emitEvent(type, data) { chat.events.push({ seq: chat.seq, type, ...data }); chat.seq += 1; }
function setState(state) { chat.state = state; emitEvent('state', { state }); }
function addMessage(wire) { const message = { id: chat.nextMessage, ...wire }; chat.nextMessage += 1; chat.messages.push(message); emitEvent('message', { message }); return message; }
function addAction(text, allowed) {
  const message = { id: chat.nextMessage, role: 'action', text, allowed };
  chat.nextMessage += 1;
  chat.messages.push(message);
  emitEvent('action', { message: message.id, allowed, text });
}
function addChunk(id, text) { chat.messages.find((m) => m.id === id).text += text; emitEvent('chunk', { message: id, text }); }
function finish(id, credits) {
  const message = chat.messages.find((m) => m.id === id);
  Object.assign(message, { status: 'complete', note: null, credits });
  emitEvent('done', { message: id, status: 'complete', note: null, credits });
}
const READY = chatState('ready', { available: true, line: 'Kiro chat is ready.', offer: { send: true, stop: false, newChat: 'New chat' }, buttons: SEND_ALL });
const IN_TURN = chatState('in_turn', { available: true, line: 'Kiro is thinking\u2026', spinner: true, offer: { send: false, stop: true, newChat: null }, buttons: BUSY_ALL });

const settingsDoc = () => ({
  format: 1, name: 'Sharma Works', currency: '\u20b9',
  printers: [{ id: 'p1', name: 'Prusa MK4S', bed: [250, 210, 220], nozzle: 0.4, gramsPerHour: null, from: 'prusa-mk4s' }],
  materials: [{ id: 'm1', name: 'PLA', density: 1.24, densitySource: 'https://example.org/pla', densityRead: '2026-12-01', pricePerKg: null, fill: 0.5 }],
  machineCostPerHour: null, setup: { saved: ['name'] },
});
const overview = (query) => ({
  instance: 'inst1', revision: 5, startCommand: 'start', view: new URLSearchParams(query).get('view'), nextStep: 'Print one test piece first (Ctrl+V)',
  settings: settingsDoc(), setup: { finished: true, saved: [], items: {}, hasPrinter: true, message: null }, printers: settingsDoc().printers,
  tools: [], shelf: { readable: true, message: null, count: 0, belowStock: 0 }, dashboard: {}, events: [], examples: [],
});
const packView = (over) => ({
  pack: 'TL1_guide', kind: 'tool', tip: 'Print one test piece first.', title: 'Guide', folder: 'TL1_guide', state: 'passes', stateText: 'PASSES', approved: false, old: false,
  status: { line: 'PASSES EVERY CHECK', kind: 'pass', spinner: false, greyed: false, note: null }, previousLabel: null, findings: [], otherFindings: [], problems: [],
  checks: [], version: { number: 2, sha256: SHA, seen: '2026-12-01T10:00:00Z' }, approval: { approved: false, text: 'Not approved yet' }, gate: { holds: true, why: null },
  maybeEarlier: false, checking: false, checkMessage: null,
  build: { sha256: SHA, state: 'cannot_show', message: 'No 3D view in this test.', size: null, partSizes: [], volumes: [], totalVolume: null, totalVolumeCm3: null, notBuilt: [] },
  cost: { label: 'estimate', printers: [{ id: 'p1', name: 'Prusa MK4S' }], materials: [{ id: 'm1', name: 'PLA' }], printer: 'p1', material: 'm1', quantity: 1, currency: '\u20b9', building: false, steps: [] },
  history: [], historyNote: null, slicers: [], slicerLink: null, reprint: null, printBlock: { holds: true, reason: null },
  offers: { approve: false, openInSlicer: false, downloadStl: false, reprint: false, designIt: true, fixWithKiro: false, addToShelf: false, useReplacement: false },
  ...(over || {}),
});

function respond(status, data) {
  return { ok: status >= 200 && status < 300, status, headers: { get: (k) => (k.toLowerCase() === 'content-type' ? 'application/json; charset=utf-8' : null) }, json: async () => data, blob: async () => ({}) };
}
const err = (status, message, code = 'x') => respond(status, { error: { code, message } });
globalThis.fetch = async (path, init) => {
  const method = (init && init.method) || 'GET';
  const requestBody = init && init.body ? JSON.parse(init.body) : null;
  calls.push({ method, path, body: requestBody, headers: init && init.headers });
  const [url, query = ''] = path.split('?');
  if (url === '/api/overview') return respond(200, overview(query));
  if (url === '/api/chat/poll') {
    const known = requestBody.conversation === chat.conversation && Number.isInteger(requestBody.after);
    return respond(200, {
      conversation: chat.conversation, next: chat.seq, state: chat.state,
      snapshot: known ? null : { messages: chat.messages.map((m) => ({ ...m })) },
      events: known ? chat.events.filter((e) => e.seq > requestBody.after) : [],
    });
  }
  if (url === '/api/chat/send') {
    if (chat.state.phase === 'in_turn') return err(409, 'Kiro is still answering: press Stop to send something else', 'turn_running');
    if (chat.state.phase !== 'ready') return err(409, 'Kiro chat is not available.', 'chat_not_available');
    const sent = addMessage({ role: 'person', text: requestBody.kind === 'message' ? requestBody.text : `(${requestBody.kind} for ${requestBody.pack})` });
    chat.reply = addMessage({ role: 'kiro', text: '', status: 'streaming', note: null, credits: null });
    setState(IN_TURN);
    return respond(200, { turn: 1, message: sent.id });
  }
  if (url === '/api/chat/stop') { setState(READY); return respond(200, { stopping: true }); }
  if (url === '/api/chat/new') { chat.newChats = (chat.newChats || 0) + 1; return respond(200, { started: true }); }
  if (url === '/api/packs/TL1_guide' && query.includes('message=')) return respond(200, { message: '/design-interview Design a workshop tool ...' });
  if (url === '/api/packs/TL3_bad' && query.includes('message=')) return respond(200, { message: 'In my_apps/BenchKeeper/tools/TL3_bad/: fix every finding of the last check.' });
  if (url === '/api/packs/TL1_guide') return respond(200, packView());
  if (url === '/api/packs/TL3_bad') {
    return respond(200, packView({ pack: 'TL3_bad', state: 'fails', findings: [{ rule: 'fits_bed', label: 'Fits the bed', text: 'Too wide', inPanel: true }], gate: { holds: false, why: 'The part fails a check.' },
      printBlock: { holds: false, reason: { code: 'not_ready', message: 'The part fails a check.' } },
      offers: { approve: false, openInSlicer: false, downloadStl: false, reprint: false, designIt: false, fixWithKiro: true, addToShelf: false, useReplacement: false } }));
  }
  return err(404, 'There is no such page.');
};

// ---- helpers ---------------------------------------------------------------------------------------------------------
const all = (root, pred) => { const found = []; walk(root, (n) => { if (pred(n)) found.push(n); }); return found; };
const button = (root, text) => all(root, (n) => n.tagName === 'BUTTON' && n.textContent === text)[0];
const lastCall = (pred) => [...calls].reverse().find(pred);
const sends = () => calls.filter((c) => c.path === '/api/chat/send');
const kiroLines = (root) => all(root, (n) => n.getAttribute && n.getAttribute('data-kiro-line') !== null).map((n) => n.textContent);
async function go(hash, wait = 200) { locationState.hash = hash; await settle(wait); }

// ---- the run ---------------------------------------------------------------------------------------------------------
const page = await import(new URL('../../Assets/workshop.js', import.meta.url).href);
const chatModule = await import(new URL('../../Assets/workshop-chat.js', import.meta.url).href);
await settle(200);

// pure helpers
check('pure: modeOf falls back to copy', chatModule.modeOf(null, 'send') === 'copy' && chatModule.modeOf({ buttons: { send: 'bogus' } }, 'send') === 'copy' && chatModule.modeOf({ buttons: { fix: 'busy' } }, 'fix') === 'busy');
check('pure: typedProblem', chatModule.typedProblem('  ') === 'Type a message first.' && chatModule.typedProblem('x'.repeat(2001)).includes('2,000') && chatModule.typedProblem(' hi ') === null);
check('pure: the three words', page.buttonLine('send') === 'Sends it to Kiro' && page.buttonLine('copy') === "Copies it for Kiro's chat" && page.buttonLine('busy').includes('press Stop'));
check('pure: applyAnswer snapshot then events', (() => {
  const t = chatModule.emptyTranscript();
  chatModule.applyAnswer(t, { conversation: 'c', next: 3, state: { phase: 'ready' }, snapshot: { messages: [{ id: 1, role: 'person', text: 'a' }] }, events: [] });
  const r = chatModule.applyAnswer(t, { conversation: 'c', next: 5, state: { phase: 'ready' }, snapshot: null, events: [{ seq: 3, type: 'chunk', message: 1, text: 'b' }, { seq: 4, type: 'done', message: 1, status: 'complete', credits: '1.00 credits' }] });
  return t.messages[0].text === 'ab' && t.messages[0].credits === '1.00 credits' && t.cursor === 4 && r.replied === true;
})());

// the chat starts: the page's own script could not load it from node, so the test starts it with the page's context
chatModule.init(page.context());
await until(() => byId.get('header-actions').children.some((c) => c.id === 'chat-toggle'));
const toggle = byId.get('header-actions').children.find((c) => c.id === 'chat-toggle');
const panel = all(body, (n) => n.id === 'chat-panel')[0];
check('header button and hidden panel exist', Boolean(toggle) && Boolean(panel) && panel.hidden === true);
await until(() => toggle.textContent.includes('starting'));
check('header button names the state', toggle.textContent === 'Chat with Kiro (starting\u2026)', toggle.textContent);

// --- copy mode: the chat is starting, so every button copies ---
await go('#/pack/TL1_guide', 400);
check('Design it shows that it copies', kiroLines(main).join('|') === "Copies it for Kiro's chat", kiroLines(main).join('|'));
button(main, 'Design it').click(); await settle(150);
check('Design it copies and does not send', clipboardText === '/design-interview Design a workshop tool ...' && sends().length === 0, clipboardText);
check('Design it says where to paste (Ctrl+V on Windows)', main.textContent.includes("Copied: now paste it into Kiro's chat (Ctrl+V)"));
page.shared.system = 'mac';
clipboardText = null;
button(main, 'Design it').click(); await settle(150);
check('Cmd+V on a Mac', main.textContent.includes("Copied: now paste it into Kiro's chat (Cmd+V)") && !main.textContent.includes('Ctrl+V'), main.textContent.slice(-300));
page.shared.system = 'windows';
const textarea = all(panel, (n) => n.tagName === 'TEXTAREA')[0];
textarea.value = '  What is a jig?  ';
const sendButton = button(panel, 'Send');
const noteOf = () => all(panel, (n) => n.getAttribute && n.getAttribute('role') === 'status').map((n) => n.textContent).join('|');
check('Send shows that it copies', panel.textContent.includes("Copies it for Kiro's chat"));
sendButton.click(); await settle(100);
check('Send copies the typed text (trimmed) and says where to paste', clipboardText === 'What is a jig?' && noteOf().includes("Copied: now paste it into Kiro's chat (Ctrl+V)") && sends().length === 0, `${clipboardText} / ${noteOf()}`);
clipboardWorks = false;
sendButton.click(); await settle(100);
check('refused clipboard: copy by hand and select the text', noteOf().includes('Copy this text by hand') && textarea.selected === true, noteOf());
clipboardWorks = true;
textarea.value = '   ';
sendButton.click(); await settle(60);
check('an empty message is refused', noteOf().includes('Type a message first.'), noteOf());
textarea.value = '';

// --- the Kiro CLI is not installed: install command, with Copy ---
setState(chatState('not_found', { line: 'Kiro chat needs the Kiro CLI. Install it with this command.', fix: { kind: 'install', command: INSTALL }, offer: { send: false, stop: false, newChat: 'Start chat again' } }));
await until(() => panel.textContent.includes('Install the Kiro CLI with this command in a terminal:'));
check('install help shows the command', panel.textContent.includes('Install the Kiro CLI with this command in a terminal:') && panel.textContent.includes(INSTALL));
check('header says not installed', toggle.textContent === 'Chat with Kiro (not installed)', toggle.textContent);
check('Start chat again is offered', Boolean(button(panel, 'Start chat again')));
clipboardText = null;
button(panel, 'Copy').click(); await settle(100);
check('Copy puts the command on the clipboard', clipboardText === INSTALL && panel.textContent.includes('Copied. Paste it into a terminal and press Enter.'), clipboardText);
button(panel, 'Start chat again').click(); await settle(100);
check('Start chat again posts to /api/chat/new', Boolean(lastCall((c) => c.path === '/api/chat/new')) && lastCall((c) => c.path === '/api/chat/new').body && Object.keys(lastCall((c) => c.path === '/api/chat/new').body).length === 0);

// --- signed out: kiro-cli login ---
setState(chatState('signed_out', { line: 'Sign in to Kiro: run `kiro-cli login` in a terminal.', fix: { kind: 'login', command: 'kiro-cli login' }, offer: { send: false, stop: false, newChat: 'Start chat again' } }));
await until(() => panel.textContent.includes('Run this in a terminal:'));
check('signed-out help shows kiro-cli login', panel.textContent.includes('Run this in a terminal:') && panel.textContent.includes('kiro-cli login') && !panel.textContent.includes(INSTALL));
await go('#/pack/TL3_bad', 300);
check('Fix with Kiro copies while signed out', kiroLines(main).join('|') === "Copies it for Kiro's chat");
button(main, 'Fix with Kiro').click(); await settle(150);
check('Fix with Kiro copy', String(clipboardText).startsWith('In my_apps/BenchKeeper/tools/TL3_bad/: fix every finding') && sends().length === 0, clipboardText);

// --- ready: the buttons send, and the saved-rules line is shown ---
addMessage({ role: 'workshop', text: "Kiro has saved permission rules BenchKeeper can't see" });
setState(READY);
await until(() => panel.textContent.includes("Kiro has saved permission rules BenchKeeper can't see") && kiroLines(main)[0] === 'Sends it to Kiro');
check('saved-rules line is in the transcript', panel.textContent.includes("Kiro has saved permission rules BenchKeeper can't see"));
check('Fix with Kiro now shows that it sends', kiroLines(main).join('|') === 'Sends it to Kiro', kiroLines(main).join('|'));
check('the fix box is gone when chat is ready', all(panel, (n) => n.className === 'chat-fix')[0].hidden === true);
button(main, 'Fix with Kiro').click(); await settle(250);
const fixCall = lastCall((c) => c.path === '/api/chat/send');
check('Fix with Kiro sends the pack and the kind, with the token', fixCall && fixCall.body.kind === 'fix' && fixCall.body.pack === 'TL3_bad' && fixCall.headers['X-Workshop-Token'] === 'TOKEN123', JSON.stringify(fixCall && fixCall.body));
check('the panel opens when a message is sent (Req 7.2)', panel.hidden === false && toggle.getAttribute('aria-expanded') === 'true');

// --- a streamed reply with its Credits_Line, in text only ---
await until(() => panel.textContent.includes('(fix for TL3_bad)'));
check('the sent message is in the transcript as "You"', panel.textContent.includes('You') && panel.textContent.includes('(fix for TL3_bad)'));
check('Kiro is shown as answering with Stop offered', panel.textContent.includes('Kiro is thinking') && Boolean(button(panel, 'Stop')) && button(panel, 'Stop').hidden === false);
addChunk(chat.reply.id, 'Hello <b>there</b>');
addChunk(chat.reply.id, ', from Kiro');
await until(() => panel.textContent.includes('from Kiro'));
const replyRow = all(panel, (n) => n.tagName === 'LI' && n.className === 'kiro')[0];
check('the reply streams in as text, markup shown as typed', replyRow && replyRow.textContent.includes('Hello <b>there</b>, from Kiro') && all(replyRow, (n) => n.tagName === 'B').length === 0, replyRow && replyRow.textContent);
check('no credits line before the reply ends', !replyRow.textContent.includes('credits'));
finish(chat.reply.id, '0.04 credits');
setState(READY);
await until(() => replyRow.textContent.includes('0.04 credits'));
check('the Credits_Line shows when the reply ends', replyRow.textContent.includes('0.04 credits'), replyRow.textContent);
addAction('Kiro saves my_apps/BenchKeeper/tools/TL3_bad/design.json', true);
addAction('Kiro asked to save shelf.json. BenchKeeper refused: from here Kiro may save only inside an existing tool\'s or spare part\'s folder.', false);
await until(() => panel.textContent.includes('Kiro saves my_apps/BenchKeeper/tools/TL3_bad/design.json') && panel.textContent.includes('BenchKeeper refused'));
check('action lines are drawn with a tick or a cross', panel.textContent.includes('\u2713') && panel.textContent.includes('\u2717'));

// --- Design it and Send while ready ---
await go('#/pack/TL1_guide', 300);
button(main, 'Design it').click(); await settle(250);
const designCall = lastCall((c) => c.path === '/api/chat/send');
check('Design it sends the kind, pack, printer and material', designCall && designCall.body.kind === 'design_tool' && designCall.body.pack === 'TL1_guide' && designCall.body.printer === 'p1' && designCall.body.material === 'm1', JSON.stringify(designCall && designCall.body));

// --- busy: Kiro is answering ---
const BUSY_TEXT = 'Kiro is answering: press Stop to send something else';
await until(() => chat.state.phase === 'in_turn' && kiroLines(main)[0] === BUSY_TEXT);
check('while Kiro answers, the buttons say to press Stop', kiroLines(main).join('|') === BUSY_TEXT, kiroLines(main).join('|'));
const before = sends().length;
button(main, 'Design it').click(); await settle(150);
check('busy: Design it sends and copies nothing, and tells the person', sends().length === before && notice.textContent.includes('press Stop'), notice.textContent);
check('busy: Send is disabled', button(panel, 'Send').disabled === true);
button(panel, 'Stop').click(); await settle(300);
check('Stop posts to /api/chat/stop', Boolean(lastCall((c) => c.path === '/api/chat/stop')));
await until(() => chat.state.phase === 'ready' && button(panel, 'Send').disabled === false);

// --- typed Send while ready ---
textarea.value = 'How wide is the hole?';
button(panel, 'Send').click(); await settle(250);
const typedCall = lastCall((c) => c.path === '/api/chat/send');
check('typed Send posts the message', typedCall && typedCall.body.kind === 'message' && typedCall.body.text === 'How wide is the hole?', JSON.stringify(typedCall && typedCall.body));
check('the box is emptied after a send', textarea.value === '');

// --- a send that fails because the chat just stopped copies instead ---
setState(chatState('failed', { line: 'Kiro chat stopped unexpectedly.', offer: { send: false, stop: false, newChat: 'Start chat again' } }));
await until(() => chat.state.phase === 'failed' && panel.textContent.includes('stopped unexpectedly'));
check('failed: the buttons copy again', (await until(() => kiroLines(main)[0] === "Copies it for Kiro's chat")) === true, kiroLines(main).join('|'));

// no style attributes, no markup built from text
let styled = 0; walk(html, (n) => { if (n.getAttribute && n.getAttribute('style') !== null) styled += 1; });
check('no style attributes', styled === 0);

let failed = 0;
for (const r of results) { if (!r.ok) failed += 1; }
console.log(`${results.length - failed} passed, ${failed} failed (${fileURLToPath(import.meta.url).split(/[\\/]/).pop()})`);
process.exit(failed ? 1 : 0);
