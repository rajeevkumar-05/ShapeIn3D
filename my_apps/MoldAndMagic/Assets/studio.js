// Mold & Magic page: the core (tasks 19.3). ES module, no build step.
//
// Rules this file keeps: every piece of text goes in through textContent or createTextNode (never markup strings),
// styles come from studio.css or the CSSOM (no style attributes), the pure helpers are exported, and the page
// starts only when `document` exists, so Node can import the helpers.
//
// Later tasks build on three things exported here:
//   * `shared`, the one state object (route, overview, pack view, settings, chat state, `started`);
//   * `on(name, fn)` / `emit(name, ...args)`, the hook points (see HOOK_NAMES);
//   * `ui`, the page's fixed elements, and the helpers `api`, `el`, `showNotice` and `pollNow`.
// `studio-chat.js` is loaded with a guarded import() and gets `init(context)`.

export const MAX_CHANGE_CHARS = 2000;
export const POLL_MS = 1000;
export const DOWN_POLL_MS = 2000;
export const NOTICE_MS = 8000;
export const EXAMPLE_PACK = 'OB1_galaxy_a36_case';
export const PACK_RE = /^OB[1-9][0-9]*_[a-z0-9_]+$/;
export const EMPTY_LIST_TEXT = 'No objects yet: click Make something new';
export const DEFAULT_THEME = 'system';
export const PASS_TEXT = 'Passes every check: ready to print';
export const APPROVED_TEXT = 'Approved. Ready to print.';
/**
 * The Halloween wording that goes with the decorations (always on, in Light and Dark). Check names, numbers and
 * failure messages are never here.
 */
export const HALLOWEEN_TEXT = {
  emptyList: 'No creations yet. Make something new to cast your first spell.',
  loading: 'Waking this creation\u2026',
  viewMaking: 'Conjuring the 3D view\u2026',
  viewUpdating: 'Stirring the 3D view\u2026',
  checking: 'Casting the check\u2026',
  passMoment: 'Spell complete: ready to print',
};
/** The Halloween words for `key`, or `plain` when there are none for it. */
export function friendly(key, plain) {
  return Object.prototype.hasOwnProperty.call(HALLOWEEN_TEXT, key) ? HALLOWEEN_TEXT[key] : plain;
}

/** "Boo! <n> thing(s) to fix". */
export function fixCountText(count) {
  const n = Number(count);
  return `Boo! ${n} ${n === 1 ? 'thing' : 'things'} to fix`;
}

/** True when an object's status turns to Passes every check while it is on screen (not when it is first shown). */
export function turnedToPass(before, after) {
  return before != null && before !== 'pass' && after === 'pass';
}

/** True while a design is being made or checked: a card says Kiro is working, or the open object is busy. */
export function isBusy(overview, view) {
  const packs = overview && Array.isArray(overview.packs) ? overview.packs : [];
  if (packs.some((card) => card && card.state === 'kiro_working')) return true;
  if (!view || view.old) return false;
  const kind = view.status ? view.status.kind : null;
  return Boolean(view.checking) || kind === 'working' || kind === 'checking';
}
export const VIEW_MAKING_TEXT = 'Making the 3D view\u2026';
export const VIEW_OFFLINE_TEXT = 'The 3D view needs an internet connection to load; everything else works';
export const TICK = '\u2713';
export const CROSS = '\u2717';
export const DASH = '\u2013';

// --- Pure helpers (no DOM) ----------------------------------------------------------------------------------------

/** '#/', '#/object/<pack>' and '#/object/<pack>/version/<n>' become a route; anything else is the list. */
export function parseHash(hash) {
  const raw = String(hash == null ? '' : hash).replace(/^#/, '');
  const empty = raw === '';
  const parts = raw.replace(/^\//, '').split('/');
  if (parts[0] === 'object' && typeof parts[1] === 'string' && PACK_RE.test(parts[1]) && parts[1].length <= 255) {
    if (parts.length === 2) return { name: 'object', pack: parts[1], version: null, empty: false };
    if (parts.length === 4 && parts[2] === 'version' && /^[0-9]{1,9}$/.test(parts[3]) && Number(parts[3]) >= 1) {
      return { name: 'object', pack: parts[1], version: Number(parts[3]), empty: false };
    }
  }
  return { name: 'list', pack: null, version: null, empty };
}

export function routeHash(route) {
  if (route && route.name === 'object' && route.pack) {
    return route.version ? `#/object/${route.pack}/version/${route.version}` : `#/object/${route.pack}`;
  }
  return '#/';
}

export function sameRoute(a, b) {
  return Boolean(a) && Boolean(b) && a.name === b.name && a.pack === b.pack && a.version === b.version;
}

/** The query string of GET /api/overview. `old` is the version number shown when it is not the current one. */
export function overviewQuery({ route, old = null, started = null, since = null }) {
  const params = new URLSearchParams();
  if (route && route.name === 'object' && route.pack) {
    params.set('view', 'object');
    params.set('pack', route.pack);
    if (Number.isInteger(old) && old > 0) params.set('old', String(old));
  } else {
    params.set('view', 'list');
  }
  if (Number.isInteger(started) && started > 0) params.set('started', String(started));
  if (Number.isInteger(since) && since > 0) params.set('since', String(since));
  return params.toString();
}

export function packApiPath(pack, route, version) {
  const base = `/api/packs/${pack}`;
  if (route === 'view') return version ? `${base}/versions/${version}` : base;
  return `${base}/${route}`;
}

/** The Next_Step_Line says Ctrl+V; on a Mac the page shows Cmd+V. */
export function localizeKeys(text, system) {
  const value = String(text == null ? '' : text);
  return system === 'mac' ? value.replace(/Ctrl\+([VC])\b/g, 'Cmd+$1') : value;
}

export function startCommandFor(system) {
  return system === 'windows'
    ? '.venv\\Scripts\\python.exe my_apps\\MoldAndMagic\\main.py'
    : '.venv/bin/python my_apps/MoldAndMagic/main.py';
}

export function stoppedText(command) {
  return `Mold & Magic has stopped: start it again with ${command}`;
}

/** The report's date in the person's own format (the browser's locale). Empty when the value is not a date. */
export function formatDateTime(value, locale, timeZone) {
  if (!value) return '';
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return '';
  const options = { dateStyle: 'medium', timeStyle: 'short' };
  if (timeZone) options.timeZone = timeZone;
  return new Intl.DateTimeFormat(locale, options).format(date);
}

export function cardDateText(card, locale, timeZone) {
  const text = card && card.reportTime ? formatDateTime(card.reportTime, locale, timeZone) : '';
  return text ? `Checked ${text}` : '';
}

export function markGlyph(mark) {
  return mark === 'tick' ? TICK : mark === 'cross' ? CROSS : DASH;
}

export function markWord(mark) {
  return mark === 'tick' ? 'Passed' : mark === 'cross' ? 'Failed' : 'Not checked';
}

export function highestPackNumber(overview) {
  const packs = overview && Array.isArray(overview.packs) ? overview.packs : [];
  return packs.reduce((top, card) => (Number.isInteger(card.number) && card.number > top ? card.number : top), 0);
}

export function clampText(text, limit = MAX_CHANGE_CHARS) {
  const value = String(text == null ? '' : text);
  return value.length > limit ? value.slice(0, limit) : value;
}

export function counterText(length, limit = MAX_CHANGE_CHARS) {
  return `${length} / ${limit}`;
}

export function chooseSlicer(slicers, saved) {
  const list = Array.isArray(slicers) ? slicers : [];
  if (saved && list.some((s) => s.id === saved)) return saved;
  return list.length ? list[0].id : null;
}

/** What the actions section shows for a pack view: nothing, a message, or the buttons. */
export function gatePlan(view, savedSlicer) {
  if (!view) return { kind: 'none' };
  if (view.old) {
    return { kind: 'old', message: 'This is an older version. Go back to the current version to approve or print it.' };
  }
  const gate = view.gate || {};
  if (!gate.holds) {
    return { kind: 'blocked', message: gate.why || 'The part is not ready to print yet.' };
  }
  const slicers = Array.isArray(view.slicers) ? view.slicers : [];
  return {
    kind: 'ready',
    approved: Boolean(view.approval && view.approval.approved),
    slicers,
    chosen: chooseSlicer(slicers, savedSlicer),
    link: view.slicerLink || null,
    version: view.version ? view.version.number : null,
  };
}

/** The notice for an overview event: the short text when that object is open, the named one otherwise. */
export function noticeFor(event, openPack) {
  const open = Boolean(event) && event.pack === openPack;
  return { text: open ? event.ifOpen : event.ifOther, pack: open ? null : event.pack };
}

/** Whether the pack view must be fetched again. */
export function needsViewRefresh({ force, hasView, viewRevision, revision, buildState, keyChanged }) {
  return Boolean(force || !hasView || keyChanged || viewRevision !== revision || buildState === 'building');
}

export function fixedFindingText(finding) {
  if (!finding) return '';
  const label = finding.label ? `${finding.label}: ` : '';
  return `${label}${finding.text || ''}`;
}

export function exampleMissingText() {
  return `The example object (${EXAMPLE_PACK}) is not in the packs folder. Ask Kiro to restore it, or click Make something new.`;
}

export function errorMessage(data, fallback = 'Something went wrong. Try again.') {
  if (data && data.error && typeof data.error.message === 'string' && data.error.message) return data.error.message;
  return fallback;
}

// --- Shared state and hook points ---------------------------------------------------------------------------------

/** The one state object. Later tasks read and add to it; `chat` is filled by studio-chat.js. */
export const shared = {
  token: '',
  instance: '',
  system: 'linux',
  route: { name: 'list', pack: null, version: null, empty: true },
  overview: null,
  view: null,
  viewRevision: null,
  revision: null,
  settings: { theme: DEFAULT_THEME, slicer: null, lastPack: null },
  welcome: null,
  started: 0,
  lastEventId: null,
  down: false,
  chat: null,
  chatControl: null,
  locale: undefined,
};

/**
 * Hook points. `overview(data)`, `route(route)`, `objectView(view, ctx)` run on every change;
 * `header(container)`, `welcome(container)`, `chatPanel(container)` run once (late listeners are called at once);
 * `listButtons(container)` runs when the list is built; `askActions(container, ask)` when an object is opened.
 */
export const HOOK_NAMES = ['overview', 'route', 'objectView', 'header', 'welcome', 'chatPanel', 'listButtons', 'askActions'];
const ONCE_HOOKS = new Set(['header', 'welcome', 'chatPanel']);
const listeners = new Map(HOOK_NAMES.map((name) => [name, []]));
const latched = new Map();

function safely(fn, args) {
  try {
    fn(...args);
  } catch (error) {
    if (typeof console !== 'undefined') console.error('Mold & Magic hook failed', error);
  }
}

export function on(name, fn) {
  if (!listeners.has(name) || typeof fn !== 'function') return () => {};
  listeners.get(name).push(fn);
  if (latched.has(name)) safely(fn, latched.get(name));
  return () => {
    const list = listeners.get(name);
    const at = list.indexOf(fn);
    if (at >= 0) list.splice(at, 1);
  };
}

export function emit(name, ...args) {
  if (!listeners.has(name)) return;
  if (ONCE_HOOKS.has(name)) latched.set(name, args);
  for (const fn of [...listeners.get(name)]) safely(fn, args);
}

/** The page's fixed elements, set when the page starts. */
export const ui = {
  header: null,
  headerActions: null,
  nextStep: null,
  notice: null,
  banner: null,
  page: null,
  main: null,
  welcomeSlot: null,
  content: null,
  chatPanel: null,
  logo: null,
  themeToggle: null,
  themeIcon: null,
  welcomeToggle: null,
};

// --- DOM helpers (textContent only) -------------------------------------------------------------------------------

/**
 * Make an element. options: class, text, attrs (setAttribute), on ({event: handler}); any other key is set as a
 * property (type, disabled, hidden, href, rel, id, value, ...). Style attributes and handlers by attribute are refused.
 */
export function el(tag, options, ...children) {
  const node = document.createElement(tag);
  const given = options || {};
  for (const key of Object.keys(given)) {
    const value = given[key];
    if (key === 'class') node.className = value;
    else if (key === 'text') node.textContent = value;
    else if (key === 'attrs') {
      for (const name of Object.keys(value)) {
        const lower = name.toLowerCase();
        if (lower === 'style' || lower.startsWith('on')) continue;
        node.setAttribute(name, String(value[name]));
      }
    } else if (key === 'on') {
      for (const type of Object.keys(value)) node.addEventListener(type, value[type]);
    } else if (key !== 'style') node[key] = value;
  }
  for (const child of children) {
    if (child == null || child === false) continue;
    node.append(typeof child === 'string' ? document.createTextNode(child) : child);
  }
  return node;
}

export function spinner() {
  return el('span', { class: 'spinner', attrs: { 'aria-hidden': 'true' } });
}

export function waiting(text) {
  return el('div', { class: 'waiting', attrs: { role: 'status' } }, spinner(), el('span', { text }));
}

function button(text, onClick, extra) {
  return el('button', { type: 'button', text, on: { click: onClick }, ...(extra || {}) });
}

// --- Talking to the server ----------------------------------------------------------------------------------------

/** GET or POST JSON. Never throws: `down` is true when the server could not be reached. */
export async function api(method, path, body) {
  const init = { method, headers: {}, cache: 'no-store', credentials: 'same-origin' };
  if (method === 'POST') {
    init.headers['Content-Type'] = 'application/json';
    init.headers['X-Studio-Token'] = shared.token;
    init.body = JSON.stringify(body || {});
  }
  let response;
  try {
    response = await fetch(path, init);
  } catch (error) {
    return { ok: false, status: 0, data: null, down: true, message: 'Mold & Magic did not answer.' };
  }
  let data = null;
  const type = response.headers.get('Content-Type') || '';
  if (type.includes('json')) {
    try {
      data = await response.json();
    } catch (error) {
      data = null;
    }
  }
  return { ok: response.ok, status: response.status, data, down: false, message: response.ok ? '' : errorMessage(data) };
}

export function saveSettings(change) {
  return api('POST', '/api/settings', change).then((result) => {
    if (result.ok && result.data) shared.settings = { ...shared.settings, ...result.data };
    return result;
  });
}

// --- Notices, banner, theme, next step ----------------------------------------------------------------------------

let noticeTimer = null;

export function clearNotice() {
  if (noticeTimer !== null) clearTimeout(noticeTimer);
  noticeTimer = null;
  if (ui.notice) ui.notice.replaceChildren();
}

/** One Notice at a time in the fixed slot; a newer one replaces it; it goes after 8 s or when clicked. */
export function showNotice(text, options) {
  if (!ui.notice || !text) return;
  clearNotice();
  const given = options || {};
  const box = el('div', { class: 'notice', on: { click: clearNotice } }, el('span', { class: 'notice-text', text, attrs: { title: text } }));
  if (given.pack) {
    box.append(
      button('Open', (event) => {
        event.stopPropagation();
        clearNotice();
        location.hash = routeHash({ name: 'object', pack: given.pack, version: null });
      }),
    );
  }
  box.append(button('Close', (event) => {
    event.stopPropagation();
    clearNotice();
  }));
  ui.notice.append(box);
  noticeTimer = setTimeout(clearNotice, given.ms || NOTICE_MS);
}

export function setBanner(text) {
  if (!ui.banner) return;
  ui.banner.textContent = text || '';
  ui.banner.hidden = !text;
}

/** A saved theme as 'system', 'light' or 'dark'. The removed Spooky theme is read as Dark. */
export function normalizeTheme(theme) {
  if (theme === 'spooky') return 'dark';
  return theme === 'light' || theme === 'dark' ? theme : 'system';
}

/** The theme the person sees: System follows the computer. */
export function shownTheme(theme, prefersDark) {
  const saved = normalizeTheme(theme);
  if (saved !== 'system') return saved;
  return prefersDark ? 'dark' : 'light';
}

/**
 * The theme to save when the sun/moon button is pressed: the other one of Light and Dark. When that is what the
 * computer shows anyway, System is saved, so the page follows the computer again.
 */
export function toggledTheme(theme, prefersDark) {
  const next = shownTheme(theme, prefersDark) === 'dark' ? 'light' : 'dark';
  return next === (prefersDark ? 'dark' : 'light') ? 'system' : next;
}

/** The sun/moon button's aria-label and icon for the theme on screen. */
export function themeToggleLook(shown) {
  return shown === 'dark'
    ? { label: 'Switch to light theme', icon: 'sun' }
    : { label: 'Switch to dark theme', icon: 'moon' };
}

let darkQuery = null;

function computerPrefersDark() {
  if (darkQuery === null && typeof window !== 'undefined' && typeof window.matchMedia === 'function') {
    darkQuery = window.matchMedia('(prefers-color-scheme: dark)');
    if (typeof darkQuery.addEventListener === 'function') darkQuery.addEventListener('change', refreshThemeToggle);
  }
  return Boolean(darkQuery && darkQuery.matches);
}

function refreshThemeToggle() {
  const button = ui.themeToggle;
  if (!button) return;
  const look = themeToggleLook(shownTheme(shared.settings.theme, computerPrefersDark()));
  button.setAttribute('aria-label', look.label);
  button.title = look.label;
  if (ui.themeIcon) ui.themeIcon.className = `icon icon-${look.icon}`;
}

export function applyTheme(theme) {
  const root = document.documentElement;
  const saved = normalizeTheme(theme);
  if (saved === 'system') root.removeAttribute('data-theme');
  else root.setAttribute('data-theme', saved);
  refreshThemeToggle();
}

/** The lantern logo glows gently while a design is being made or checked. */
function updateLantern() {
  if (ui.logo) ui.logo.classList.toggle('busy', isBusy(shared.overview, shared.view));
}

let lanternTimer = null;

/** Approve lights the lantern up for a moment. */
function lightLantern() {
  if (!ui.logo) return;
  ui.logo.classList.add('lit');
  clearTimeout(lanternTimer);
  lanternTimer = setTimeout(() => ui.logo.classList.remove('lit'), 3000);
}

function setNextStep(text) {
  if (ui.nextStep) ui.nextStep.textContent = localizeKeys(text || '', shared.system);
}

/** Record that Make something new or Fix something broken was sent or copied (the next overview carries it). */
export function markStarted() {
  shared.started = highestPackNumber(shared.overview);
  pollNow();
}

// --- Polling ------------------------------------------------------------------------------------------------------

let pollTimer = null;
let polling = false;
let pollAgain = false;
let reopened = false;
let lastPackSent = null;

export function pollNow() {
  if (typeof document === 'undefined') return;
  if (polling) {
    pollAgain = true;
    return;
  }
  clearTimeout(pollTimer);
  pollTimer = setTimeout(pollLoop, 0);
}

async function pollLoop() {
  polling = true;
  let ok = false;
  try {
    ok = await pollOnce();
  } catch (error) {
    console.error('Mold & Magic poll failed', error);
  } finally {
    polling = false;
  }
  const again = pollAgain;
  pollAgain = false;
  clearTimeout(pollTimer);
  pollTimer = setTimeout(pollLoop, again ? 0 : ok ? POLL_MS : DOWN_POLL_MS);
}

async function pollOnce() {
  const route = shared.route;
  const old = objectCtx && shared.view && shared.view.old ? route.version : null;
  const query = overviewQuery({ route, old, started: shared.started, since: shared.lastEventId });
  const result = await api('GET', `/api/overview?${query}`);
  if (!result.ok || !result.data) {
    shared.down = true;
    const command = (shared.overview && shared.overview.startCommand) || startCommandFor(shared.system);
    setBanner(result.down || result.status >= 500 ? stoppedText(command) : result.message);
    return false;
  }
  const data = result.data;
  if (shared.instance && data.instance && data.instance !== shared.instance) {
    location.reload();
    return false;
  }
  shared.down = false;
  setBanner('');
  shared.overview = data;
  shared.revision = data.revision;
  shared.settings = { ...shared.settings, ...(data.settings || {}) };
  shared.welcome = data.welcome || null;
  applyTheme(shared.settings.theme);
  updateLantern();
  setNextStep(data.nextStep);
  handleEvents(data.events || []);
  if (!reopened) {
    reopened = true;
    if (shared.route.empty && shared.settings.lastPack && PACK_RE.test(shared.settings.lastPack)) {
      history.replaceState(null, '', routeHash({ name: 'object', pack: shared.settings.lastPack, version: null }));
      applyRoute();
      pollNow();
    }
  }
  if (shared.route.name === 'list') renderList();
  emit('overview', data);
  if (shared.route.name === 'object') await refreshObject(false);
  return true;
}

function handleEvents(events) {
  const openPack = shared.route.name === 'object' ? shared.route.pack : null;
  if (shared.lastEventId === null) {
    shared.lastEventId = events.reduce((top, event) => Math.max(top, event.id || 0), 0);
    return;
  }
  for (const event of events) {
    if (!(event.id > shared.lastEventId)) continue;
    shared.lastEventId = event.id;
    const notice = noticeFor(event, openPack);
    showNotice(notice.text, { pack: notice.pack });
  }
}

// --- Routing ------------------------------------------------------------------------------------------------------

let listCtx = null;
let objectCtx = null;

export function applyRoute() {
  const route = parseHash(location.hash);
  if (listCtx || objectCtx) {
    if (sameRoute(route, shared.route) && ((route.name === 'list' && listCtx) || (route.name === 'object' && objectCtx))) {
      shared.route = route;
      return;
    }
  }
  shared.route = route;
  disposeObject();
  listCtx = null;
  shared.view = null;
  shared.viewRevision = null;
  ui.content.replaceChildren();
  if (route.name === 'object') mountObject(route);
  else mountList();
  emit('route', route);
  if (route.name === 'object' && !route.version && shared.settings.lastPack !== route.pack && lastPackSent !== route.pack) {
    lastPackSent = route.pack;
    saveSettings({ lastPack: route.pack });
  }
  pollNow();
}

// --- The Objects_List ---------------------------------------------------------------------------------------------

function mountList() {
  const message = el('p', { attrs: { role: 'status' } });
  message.hidden = true;
  const buttons = el('div', { class: 'row' });
  const skipped = el('p', { class: 'small' });
  skipped.hidden = true;
  const cards = el('div', {}, waiting('Loading your objects\u2026'));
  listCtx = { message, buttons, skipped, cards, sig: null };
  buttons.append(button('Try an example', tryExample));
  ui.content.append(el('h2', { text: 'My objects' }), buttons, message, skipped, cards);
  emit('listButtons', buttons);
  renderList();
}

function tryExample() {
  const packs = shared.overview && Array.isArray(shared.overview.packs) ? shared.overview.packs : [];
  if (packs.some((card) => card.pack === EXAMPLE_PACK)) {
    if (listCtx) listCtx.message.hidden = true;
    location.hash = routeHash({ name: 'object', pack: EXAMPLE_PACK, version: null });
    return;
  }
  if (listCtx) {
    listCtx.message.textContent = exampleMissingText();
    listCtx.message.hidden = false;
  }
}

function renderList() {
  const overview = shared.overview;
  if (!listCtx || !overview) return;
  const sig = JSON.stringify([overview.packs, overview.skipped]);
  if (listCtx.sig === sig) return;
  listCtx.sig = sig;
  const skippedText = overview.skipped && overview.skipped.text ? overview.skipped.text : '';
  listCtx.skipped.textContent = skippedText;
  listCtx.skipped.hidden = !skippedText;
  const packs = Array.isArray(overview.packs) ? overview.packs : [];
  if (!packs.length) {
    listCtx.cards.replaceChildren(
      el('div', { class: 'empty-state' }, el('p', { class: 'empty-text', text: friendly('emptyList', EMPTY_LIST_TEXT) })),
    );
    return;
  }
  const list = el('ul', { class: 'cards' });
  for (const card of packs) {
    const date = cardDateText(card, shared.locale);
    const inner = [
      el('span', { class: 'card-title', text: card.title || card.folder || card.pack }),
      el('span', { class: 'card-folder', text: card.folder || card.pack }),
      el('span', { class: `card-state ${card.state || ''}`, text: card.stateText || '' }),
    ];
    if (card.approved) inner.push(el('span', { class: 'card-approved', text: 'Approved' }));
    if (date) inner.push(el('span', { class: 'small', text: date }));
    list.append(
      el(
        'li',
        {},
        el('button', {
          type: 'button',
          class: 'card',
          on: { click: () => { location.hash = routeHash({ name: 'object', pack: card.pack, version: null }); } },
        }, ...inner),
      ),
    );
  }
  listCtx.cards.replaceChildren(list);
}

// --- The Object_View ----------------------------------------------------------------------------------------------

const SECTION_NAMES = ['head', 'oldNote', 'status', 'findings', 'facts', 'checks', 'actions', 'history'];

function mountObject(route) {
  const ctx = {
    pack: route.pack,
    version: route.version,
    destroyed: false,
    sections: {},
    busy: { approve: false, open: false, check: false, download: false },
    slicerChoice: null,
    viewer: null,
    viewHost: null,
    viewFallback: null,
    viewNote: null,
    viewNoteText: null,
    wantSha: null,
    shownSha: null,
    viewFailed: false,
    ask: null,
    loading: null,
    fetching: false,
  };
  objectCtx = ctx;
  ctx.loading = waiting(friendly('loading', 'Loading this object\u2026'));

  const back = el('a', { class: 'button', href: '#/', text: '\u2190 My objects' });
  ctx.viewFallback = el('p', { class: 'view-fallback', text: friendly('viewMaking', VIEW_MAKING_TEXT) });
  ctx.viewNoteText = el('span', { text: friendly('viewUpdating', 'Updating the 3D view\u2026') });
  ctx.viewNote = el('p', { class: 'view-note', attrs: { role: 'status' } }, spinner(), ctx.viewNoteText);
  ctx.viewNote.hidden = true;
  // Only the canvas, the axis guide and the full-screen button are inside the view; the view buttons and the
  // "Updating" line sit under it. The wrapper is what goes full screen.
  ctx.viewHost = el('div', { class: 'view3d', attrs: { role: 'group', 'aria-label': '3D view of the object' } }, ctx.viewFallback);
  ctx.viewTools = el('div', { class: 'view-tools', attrs: { role: 'toolbar', 'aria-label': '3D view buttons' } });
  ctx.viewWrap = el('div', { class: 'view-wrap' }, ctx.viewHost, ctx.viewTools, ctx.viewNote);

  for (const name of SECTION_NAMES) ctx.sections[name] = Object.assign(el('div', { class: `section-${name}` }), { sig: null });
  const s = ctx.sections;
  ctx.moment = el('div', { class: 'moment-host' });
  ctx.lastKind = null;
  const left = el('div', {}, ctx.viewWrap, s.facts);
  const right = el('div', {}, s.status, ctx.moment, s.findings, s.checks, s.actions);
  const grid = el('div', { class: 'object' }, left, right);
  grid.hidden = true;
  ctx.grid = grid;
  ctx.askBox = buildAsk(ctx);
  ctx.askBox.hidden = true;
  ui.content.append(el('div', { class: 'row' }, back), s.head, s.oldNote, ctx.loading, grid, ctx.askBox, s.history);
}

function buildAsk(ctx) {
  const textarea = el('textarea', { id: 'ask-text', maxLength: MAX_CHANGE_CHARS, rows: 4 });
  const counter = el('span', { class: 'char-count', text: counterText(0), attrs: { 'aria-live': 'off' } });
  const note = el('p', { class: 'small', attrs: { role: 'status', 'aria-live': 'polite' } });
  const actions = el('div', { class: 'row' });
  const copyArea = el('div', {});
  textarea.addEventListener('input', () => {
    const clamped = clampText(textarea.value);
    if (clamped !== textarea.value) textarea.value = clamped;
    counter.textContent = counterText(textarea.value.length);
  });
  ctx.ask = {
    pack: ctx.pack,
    textarea,
    actions,
    note,
    copyArea,
    getText: () => textarea.value,
    clear: () => {
      textarea.value = '';
      counter.textContent = counterText(0);
    },
    setNote: (text) => {
      note.textContent = text || '';
    },
    getView: () => shared.view,
  };
  const box = el(
    'section',
    { class: 'ask' },
    el('h3', { text: 'Ask for a change' }),
    el('label', { htmlFor: 'ask-text', text: `Tell Kiro what to change (up to ${MAX_CHANGE_CHARS} characters)` }),
    textarea,
    counter,
    actions,
    note,
    copyArea,
  );
  emit('askActions', actions, ctx.ask);
  return box;
}

function disposeObject() {
  const ctx = objectCtx;
  objectCtx = null;
  if (!ctx) return;
  ctx.destroyed = true;
  if (ctx.viewer) {
    try {
      ctx.viewer.dispose();
    } catch (error) {
      console.error('3D view cleanup failed', error);
    }
    ctx.viewer = null;
  }
}

function setSection(ctx, name, signature, build) {
  const section = ctx.sections[name];
  const sig = JSON.stringify(signature);
  if (section.sig === sig) return;
  section.sig = sig;
  const nodes = build();
  section.replaceChildren(...(Array.isArray(nodes) ? nodes.filter(Boolean) : nodes ? [nodes] : []));
}

async function refreshObject(force) {
  const ctx = objectCtx;
  if (!ctx || ctx.fetching) return;
  const route = shared.route;
  const key = `${route.pack}/${route.version || ''}`;
  const need = needsViewRefresh({
    force,
    hasView: Boolean(shared.view),
    viewRevision: shared.viewRevision,
    revision: shared.revision,
    buildState: shared.view && shared.view.build ? shared.view.build.state : null,
    keyChanged: ctx.key !== key,
  });
  if (!need) return;
  ctx.fetching = true;
  const revisionAtStart = shared.revision;
  try {
    const result = await api('GET', packApiPath(ctx.pack, 'view', ctx.version));
    if (objectCtx !== ctx) return;
    ctx.key = key;
    if (!result.ok || !result.data) {
      if (result.down) return;
      showObjectError(ctx, result.message);
      return;
    }
    shared.view = result.data;
    shared.viewRevision = revisionAtStart;
    renderObject(ctx, result.data);
    updateLantern();
    emit('objectView', result.data, ctx);
  } finally {
    ctx.fetching = false;
  }
}

function showObjectError(ctx, message) {
  ctx.loading.replaceChildren(el('p', { text: message }));
  ctx.loading.hidden = false;
  ctx.grid.hidden = true;
  ctx.askBox.hidden = true;
}

function renderObject(ctx, view) {
  ctx.loading.hidden = true;
  ctx.grid.hidden = false;
  ctx.askBox.hidden = Boolean(view.old);
  renderHead(ctx, view);
  renderStatus(ctx, view);
  renderMoment(ctx, view);
  renderFindings(ctx, view);
  renderFacts(ctx, view);
  renderChecks(ctx, view);
  renderActions(ctx, view);
  renderHistory(ctx, view);
  syncMeshes(ctx, view);
}

function renderHead(ctx, view) {
  setSection(ctx, 'head', [view.title, view.folder, view.approval], () => {
    const approval = view.approval && view.approval.text ? ` \u00b7 ${view.approval.text}` : '';
    return [el('h2', { text: view.title || view.folder || view.pack }), el('p', { class: 'small', text: `${view.folder || view.pack}${approval}` })];
  });
  setSection(ctx, 'oldNote', [view.old, view.version && view.version.number], () => {
    if (!view.old) return null;
    const number = view.version ? view.version.number : ctx.version;
    return el(
      'p',
      { class: 'banner' },
      `You are looking at version ${number}, not the current one. `,
      button('Back to the current version', () => {
        location.hash = routeHash({ name: 'object', pack: ctx.pack, version: null });
      }),
    );
  });
}

function renderStatus(ctx, view) {
  const status = view.status || {};
  setSection(ctx, 'status', [status, view.previousLabel], () => {
    const line = el('p', { class: `status-line ${status.kind || ''}${status.greyed ? ' greyed' : ''}` });
    if (status.spinner) line.append(spinner());
    line.append(el('span', { text: status.line || '' }));
    return [line, status.note ? el('p', { class: 'small', text: status.note }) : null, view.previousLabel ? el('p', { class: 'small', text: view.previousLabel }) : null];
  });
}

/** The Passes every check moment: a short sparkle and one line, shown when the status turns to pass. */
function renderMoment(ctx, view) {
  const kind = view.old ? null : view.status ? view.status.kind : null;
  if (turnedToPass(ctx.lastKind, kind)) showPassMoment(ctx);
  else if (kind !== 'pass') clearMoment(ctx);
  ctx.lastKind = kind;
}

function showPassMoment(ctx) {
  const line = el('p', { class: 'moment', attrs: { role: 'status' } });
  const sparkle = el('span', { class: 'deco sparkle', attrs: { 'aria-hidden': 'true' } });
  line.append(sparkle);
  setTimeout(() => sparkle.remove(), 1600);
  ctx.momentText = el('span', { text: friendly('passMoment', PASS_TEXT) });
  line.append(ctx.momentText);
  ctx.moment.replaceChildren(line);
}

function clearMoment(ctx) {
  ctx.momentText = null;
  ctx.moment.replaceChildren();
}

function renderFindings(ctx, view) {
  const grey = Boolean((view.status && view.status.greyed) || view.previousLabel);
  const failing = Boolean(view.status && view.status.kind === 'fail') && !grey;
  setSection(ctx, 'findings', [view.findings, view.otherFindings, view.problems, grey, failing], () => {
    const findings = Array.isArray(view.findings) ? view.findings : [];
    const rows = findings.length
      ? findings.map((f) => el('li', {}, el('span', { class: 'finding-label', text: f.label ? `${f.label}: ` : '' }), f.text || ''))
      : (view.otherFindings || []).map((text) => el('li', { text }));
    const problems = (view.problems || []).map((text) => el('li', { text }));
    const nodes = [];
    if (failing && rows.length) {
      nodes.push(el('p', { class: 'boo' }, el('span', { text: fixCountText(rows.length) })));
    }
    if (rows.length) nodes.push(el('ul', { class: `findings${grey ? ' greyed' : ''}` }, ...rows));
    if (problems.length) nodes.push(el('ul', { class: 'findings' }, ...problems));
    return nodes;
  });
}

function renderFacts(ctx, view) {
  const build = view.build || {};
  setSection(ctx, 'facts', [build, view.maybeEarlier], () => {
    const dl = el('dl', { class: 'facts' });
    const add = (term, ...value) => dl.append(el('dt', { text: term }), el('dd', {}, ...value));
    if (build.state === 'ready') {
      if (build.size) add('Size', build.size);
      for (const part of build.partSizes || []) add(`Size of ${part.name}`, part.text);
      const volumes = build.volumes || [];
      if (volumes.length === 1) add('Volume', volumes[0].text);
      else if (volumes.length > 1) {
        if (build.totalVolume) add('Volume (all parts)', build.totalVolume);
        for (const part of volumes) add(`Volume of ${part.name}`, part.text);
      }
      for (const part of build.notBuilt || []) add(`Not built: ${part.name}`, part.text);
      for (const text of build.problems || []) add('Note', text);
    } else if (build.state === 'building') {
      dl.append(waiting('Measuring the part\u2026'));
    } else if (build.message) {
      add('3D view', build.message);
    }
    return dl.childNodes.length ? dl : null;
  });
}

function renderChecks(ctx, view) {
  setSection(ctx, 'checks', [view.checks], () => {
    const checks = Array.isArray(view.checks) ? view.checks : [];
    if (!checks.length) return null;
    const list = el('ul', { class: 'checks' });
    for (const check of checks) {
      const head = el(
        'div',
        { class: 'check-head' },
        el('span', { class: `mark ${check.mark}`, text: markGlyph(check.mark), attrs: { role: 'img', 'aria-label': markWord(check.mark) } }),
        el('span', { class: 'check-title', text: check.title }),
      );
      const item = el('li', { class: check.greyed ? 'greyed' : '' }, head);
      if (check.reason) item.append(el('p', { class: 'check-reason', text: check.reason }));
      if (check.note) item.append(el('p', { class: 'check-note', text: check.note }));
      if (Array.isArray(check.details) && check.details.length) {
        item.append(el('details', {}, el('summary', { text: 'Details' }), el('ul', {}, ...check.details.map((text) => el('li', { text })))));
      }
      list.append(item);
    }
    return [el('h3', { text: 'The checks' }), list];
  });
}

function renderActions(ctx, view) {
  const plan = gatePlan(view, shared.settings.slicer);
  if (plan.kind === 'ready' && !ctx.slicerChoice) ctx.slicerChoice = plan.chosen;
  if (plan.kind === 'ready' && !plan.slicers.some((s) => s.id === ctx.slicerChoice)) ctx.slicerChoice = plan.chosen;
  setSection(ctx, 'actions', [plan, view.offerCheck, view.checking, ctx.busy, ctx.slicerChoice, view.version], () => {
    const nodes = [];
    if (plan.kind === 'old' || plan.kind === 'blocked') {
      nodes.push(el('p', { class: 'print-gate', text: plan.message }));
    } else if (plan.kind === 'ready') {
      nodes.push(...readyButtons(ctx, view, plan));
    }
    if (!view.old) {
      if (view.checking) nodes.push(el('div', { class: 'row' }, el('button', { type: 'button', disabled: true }, spinner(), friendly('checking', 'Checking\u2026'))));
      else if (view.offerCheck) {
        nodes.push(el('div', { class: 'row' }, button(ctx.busy.check ? 'Checking\u2026' : 'Check it now', () => checkNow(ctx), { disabled: ctx.busy.check })));
      }
    }
    return nodes;
  });
}

function readyButtons(ctx, view, plan) {
  const nodes = [];
  const row = el('div', { class: 'row' });
  if (plan.approved) row.append(el('p', { class: 'small', text: 'Approved: this version is ready to print.' }));
  else row.append(button('Approve', () => approve(ctx, view), { class: 'primary', disabled: ctx.busy.approve }));
  nodes.push(row);
  const slicerRow = el('div', { class: 'row' });
  if (!plan.slicers.length) {
    slicerRow.append(el('p', { text: 'No slicer found on this computer. ' }));
    if (plan.link) slicerRow.append(el('a', { href: plan.link, rel: 'noopener noreferrer', target: '_blank', text: 'Get a free slicer' }));
  } else {
    if (plan.slicers.length > 1) {
      const select = el('select', { attrs: { 'aria-label': 'Slicer' } });
      for (const slicer of plan.slicers) select.append(el('option', { value: slicer.id, text: slicer.name, selected: slicer.id === ctx.slicerChoice }));
      select.addEventListener('change', () => {
        ctx.slicerChoice = select.value;
        saveSettings({ slicer: select.value });
      });
      slicerRow.append(select);
    }
    const chosen = plan.slicers.find((s) => s.id === ctx.slicerChoice) || plan.slicers[0];
    slicerRow.append(button(`Open in ${chosen.name}`, () => openInSlicer(ctx, chosen.id), { class: 'primary', disabled: ctx.busy.open }));
  }
  slicerRow.append(button('Download STL', () => downloadStl(ctx), { disabled: ctx.busy.download }));
  nodes.push(slicerRow);
  return nodes;
}

function renderHistory(ctx, view) {
  const items = Array.isArray(view.history) ? view.history : [];
  const shown = view.version ? view.version.number : null;
  setSection(ctx, 'history', [items, shown, view.historyNote], () => {
    if (!items.length) return null;
    const newest = items[0].number;
    const list = el('ul', { class: 'history' });
    for (const entry of items) {
      const line = el('div', { class: 'history-line' }, el('strong', { text: `Version ${entry.number}` }));
      const seen = formatDateTime(entry.seen, shared.locale);
      if (seen) line.append(el('span', { class: 'small', text: seen }));
      line.append(el('span', { text: entry.resultText || '' }));
      if (entry.maybeEarlier) line.append(el('span', { class: 'small', text: 'maybe for an earlier version' }));
      if (entry.number === shown) line.append(el('span', { class: 'small', text: entry.number === newest ? '(on screen, current)' : '(on screen)' }));
      else {
        const target = entry.number === newest ? null : entry.number;
        line.append(button(entry.number === newest ? 'Back to the current version' : 'Look at this version', () => {
          location.hash = routeHash({ name: 'object', pack: ctx.pack, version: target });
        }));
      }
      const item = el('li', {}, line);
      if (entry.fixed && entry.fixed.length) item.append(el('p', { class: 'small', text: `Fixed: ${entry.fixed.join(', ')}` }));
      if (entry.stillFailing && entry.stillFailing.length) item.append(el('p', { class: 'small', text: `Still failing: ${entry.stillFailing.join(', ')}` }));
      list.append(item);
    }
    return [el('h3', { text: 'History' }), view.historyNote ? el('p', { class: 'small', text: view.historyNote }) : null, list];
  });
}

// --- Buttons on an object -----------------------------------------------------------------------------------------

async function runAction(ctx, key, task) {
  if (ctx.busy[key]) return;
  ctx.busy[key] = true;
  if (shared.view) renderActions(ctx, shared.view);
  try {
    await task();
  } finally {
    ctx.busy[key] = false;
    if (objectCtx === ctx && shared.view) renderActions(ctx, shared.view);
  }
}

function checkNow(ctx) {
  return runAction(ctx, 'check', async () => {
    const result = await api('POST', packApiPath(ctx.pack, 'check'), {});
    if (!result.ok) showNotice(result.message);
    await refreshObject(true);
    pollNow();
  });
}

function approve(ctx, view) {
  return runAction(ctx, 'approve', async () => {
    const sha = view.version && view.version.sha256;
    const result = await api('POST', packApiPath(ctx.pack, 'approve'), { sha256: sha });
    if (result.ok && result.data) {
      const number = result.data.version;
      if (result.data.already) showNotice(`Version ${number} was already approved.`);
      else {
        showNotice(APPROVED_TEXT);
        lightLantern();
      }
    } else showNotice(result.message);
    await refreshObject(true);
    pollNow();
  });
}

function openInSlicer(ctx, slicerId) {
  return runAction(ctx, 'open', async () => {
    const result = await api('POST', packApiPath(ctx.pack, 'open-in-slicer'), { slicer: slicerId });
    if (result.ok && result.data) showNotice(`Opening in ${result.data.opening}\u2026`);
    else showNotice(result.message);
    await refreshObject(true);
  });
}

function downloadStl(ctx) {
  return runAction(ctx, 'download', async () => {
    let response;
    try {
      response = await fetch(packApiPath(ctx.pack, 'part.stl'), { cache: 'no-store', credentials: 'same-origin' });
    } catch (error) {
      showNotice('Mold & Magic did not answer. Try again.');
      return;
    }
    if (!response.ok) {
      let data = null;
      try {
        data = await response.json();
      } catch (error) {
        data = null;
      }
      showNotice(errorMessage(data));
      await refreshObject(true);
      return;
    }
    const blob = await response.blob();
    const url = URL.createObjectURL(blob);
    const link = el('a', { href: url, download: `${ctx.pack}.stl` });
    document.body.append(link);
    link.click();
    link.remove();
    setTimeout(() => URL.revokeObjectURL(url), 10000);
  });
}

// --- The 3D view --------------------------------------------------------------------------------------------------

let viewModule = null;

function loadViewModule() {
  if (!viewModule) viewModule = import('/assets/studio-view3d.js');
  return viewModule;
}

function setViewMessage(ctx, text) {
  ctx.viewFallback.textContent = text || '';
  ctx.viewFallback.hidden = !text;
}

function setViewUpdating(ctx, on) {
  ctx.viewNote.hidden = !on;
}

function syncMeshes(ctx, view) {
  const build = view.build || {};
  if (build.state === 'cannot_show') {
    ctx.wantSha = null;
    setViewUpdating(ctx, false);
    if (!ctx.viewer) setViewMessage(ctx, build.message || 'The 3D view could not be made for this version.');
    return;
  }
  if (!build.sha256 || (build.state !== 'ready' && build.state !== 'building')) return;
  if (ctx.wantSha === build.sha256) return;
  ctx.wantSha = build.sha256;
  loadMeshes(ctx, build.sha256);
}

async function loadMeshes(ctx, sha) {
  if (ctx.shownSha !== sha) {
    if (ctx.viewer) setViewUpdating(ctx, true);
    else setViewMessage(ctx, friendly('viewMaking', VIEW_MAKING_TEXT));
  }
  let missing = 0;
  for (;;) {
    if (ctx.destroyed || ctx.wantSha !== sha) return;
    const result = await api('GET', `/api/packs/${ctx.pack}/meshes/${sha}`);
    if (ctx.destroyed || ctx.wantSha !== sha) return;
    if (result.ok && result.status === 200 && result.data) {
      await showMeshes(ctx, sha, result.data);
      return;
    }
    if (result.down || result.status === 202 || (result.status === 404 && ++missing <= 5)) {
      await new Promise((resolve) => setTimeout(resolve, result.down ? DOWN_POLL_MS : POLL_MS));
      continue;
    }
    setViewUpdating(ctx, false);
    if (!ctx.viewer) setViewMessage(ctx, result.message || 'The 3D view could not be made for this version.');
    return;
  }
}

async function showMeshes(ctx, sha, meshes) {
  try {
    const module = await loadViewModule();
    if (ctx.destroyed || ctx.wantSha !== sha) return;
    if (!ctx.viewer) ctx.viewer = module.createView(ctx.viewHost, { frame: ctx.viewWrap, toolbar: ctx.viewTools });
    ctx.viewer.show(meshes);
    ctx.shownSha = sha;
    setViewMessage(ctx, '');
    setViewUpdating(ctx, false);
  } catch (error) {
    console.info('The 3D view could not start', error);
    viewModule = null;
    setViewUpdating(ctx, false);
    if (!ctx.viewer) setViewMessage(ctx, VIEW_OFFLINE_TEXT);
  }
}

// --- The three buttons and the Copy_Helper (task 19.5) ------------------------------------------------------------

export const MAKE_TEXT = '/design-interview';
export const REPAIR_TEXT = '/design-interview repair: ';
export const EMPTY_CHANGE_TEXT = 'Type what you want to change first.';
export const EMPTY_MESSAGE_TEXT = 'Type what you want to say to Kiro first.';
export const NO_PACK_TEXT = 'Choose an object first.';
export const BUSY_CLICK_TEXT = 'Kiro is still answering: press Stop to send something else';
export const CHAT_STOPPED_TEXT = 'Kiro chat stopped just now; click again to copy it';
export const COPIED_TEXT = "Copied: now paste it into Kiro's chat (Ctrl+V)";
export const BY_HAND_TEXT = "Copy this text by hand (Ctrl+C), then paste it into Kiro's chat";
export const PICTURE_ALT =
  "Kiro's chat is the panel on the right of the Kiro window (Ctrl+Alt+B opens it); paste into the message box at its bottom.";
export const MODE_LINES = {
  send: 'Sends it to Kiro in the chat panel',
  busy: 'Kiro is answering: press Stop first',
  copy: "Copies it for Kiro's chat",
};
export const BUTTON_LABELS = { make: 'Make something new', repair: 'Fix something broken' };
/** The icon on each of the two list buttons (always shown, in both themes). */
export const BUTTON_ICONS = { make: 'wand', repair: 'bandage' };
const TYPE_NEXT = {
  make: ['what you want to make', 'a holder for two AA batteries'],
  repair: ['what is broken', 'the broken hinge of a cupboard door'],
};

/** The number of characters the way the server counts them (code points). */
export function textLength(text) {
  return Array.from(String(text == null ? '' : text)).length;
}

export function tooLongText(length) {
  return `That message is ${Number(length)} characters long. Please keep it to ${Number(
    MAX_CHANGE_CHARS,
  ).toLocaleString('en-US')} characters or fewer.`;
}

function typedText(kind, text) {
  if (typeof text !== 'string' || !text.trim()) {
    return { ok: false, code: 'empty_message', line: kind === 'change' ? EMPTY_CHANGE_TEXT : EMPTY_MESSAGE_TEXT };
  }
  const length = textLength(text);
  if (length > MAX_CHANGE_CHARS) return { ok: false, code: 'message_too_long', line: tooLongText(length) };
  return { ok: true, text };
}

/** The text the Copy_Helper copies (mirror of `copy_text` in studio_chat.py). */
export function copyText(kind, pack, text) {
  if (kind === 'make') return { ok: true, text: `${MAKE_TEXT} ` };
  if (kind === 'repair') return { ok: true, text: REPAIR_TEXT };
  if (kind === 'change') {
    const typed = typedText(kind, text);
    if (!typed.ok) return typed;
    if (typeof pack !== 'string' || !pack) return { ok: false, code: 'no_such_pack', line: NO_PACK_TEXT };
    return { ok: true, text: `In packs/${pack}: ${typed.text}` };
  }
  return { ok: false, code: 'bad_kind', line: 'That button is not known.' };
}

/** The text the server sends to Kiro for a button or the chat box (mirror of `message_text`). */
export function messageText(kind, pack, text) {
  if (kind === 'make') return { ok: true, text: MAKE_TEXT };
  if (kind === 'repair') return { ok: true, text: REPAIR_TEXT };
  if (kind === 'change' || kind === 'message') {
    const typed = typedText(kind, text);
    if (!typed.ok) return typed;
    if (kind === 'message') return typed;
    if (typeof pack !== 'string' || !pack) return { ok: false, code: 'no_such_pack', line: NO_PACK_TEXT };
    return { ok: true, text: `In packs/${pack}: ${typed.text}` };
  }
  return { ok: false, code: 'bad_kind', line: 'That button is not known.' };
}

/** `send`, `busy` or `copy` for a button, from the chat state the server sent. Without chat state: copy. */
export function buttonMode(chat, kind) {
  const mode = chat && chat.state && chat.state.buttons ? chat.state.buttons[kind] : null;
  return mode === 'send' || mode === 'busy' ? mode : 'copy';
}

export function modeLine(mode) {
  return MODE_LINES[mode] || MODE_LINES.copy;
}

/** The label of the Ask for a change button: Send or Copy to match (Req 28.8). */
export function askLabel(mode) {
  return mode === 'copy' ? 'Copy' : 'Send';
}

/** What to type next, once Make something new or Fix something broken was sent. */
export function sentHint(kind) {
  const words = TYPE_NEXT[kind];
  if (!words) return '';
  return `Kiro will ask ${words[0]}. Answer in the chat panel's box, for example: ${words[1]}`;
}

/** What to type next after a copy (the Copy_Helper's words). */
export function copiedHint(kind) {
  const words = TYPE_NEXT[kind];
  return words ? `After you paste it, Kiro will ask ${words[0]}. Type, for example: ${words[1]}` : '';
}

export function errorCode(data) {
  return data && data.error && typeof data.error.code === 'string' ? data.error.code : '';
}

/** Copy text with the clipboard API. Resolves false when the browser refuses. */
export async function copyToClipboard(text) {
  try {
    if (typeof navigator === 'undefined' || !navigator.clipboard || typeof navigator.clipboard.writeText !== 'function') {
      return false;
    }
    await navigator.clipboard.writeText(text);
    return true;
  } catch (error) {
    return false;
  }
}

const actions = new Set();

function openChat() {
  if (shared.chatControl && typeof shared.chatControl.open === 'function') shared.chatControl.open();
}

function refreshActions() {
  for (const action of [...actions]) {
    if (!action.button.isConnected) actions.delete(action);
    else action.refresh();
  }
}

/** Called by studio-chat.js with each chat poll answer's state; the buttons and the checklist follow it. */
export function setChatState(chat) {
  shared.chat = chat || null;
  refreshActions();
  if (typeof document !== 'undefined' && shared.overview) renderWelcome(shared.overview);
}

/** Start chat again / New chat. Resolves with the API result. */
export async function newChat() {
  const result = await api('POST', '/api/chat/new', {});
  if (!result.ok) showNotice(result.message);
  if (shared.chatControl && typeof shared.chatControl.poll === 'function') shared.chatControl.poll();
  return result;
}

/**
 * One of the three buttons. `spec`: kind, label (text or function of the mode), host (where the button and its line go),
 * help (where the Copy_Helper's words go), getPack, getText, clear.
 */
function mountAction(spec) {
  const state = { override: null, note: '', lastMode: null };
  const line = el('span', { class: 'small action-line', attrs: { role: 'status' } });
  const btn = el('button', { type: 'button', class: spec.primary ? 'primary' : '' });
  const label = spec.icon ? el('span', {}) : btn; // with an icon, only the words' span is rewritten
  if (spec.icon) btn.append(el('span', { class: `icon icon-${spec.icon}`, attrs: { 'aria-hidden': 'true' } }), label);
  const help = spec.help;
  const action = {
    button: btn,
    mode() {
      return state.override || buttonMode(shared.chat, spec.kind);
    },
    refresh() {
      const real = buttonMode(shared.chat, spec.kind);
      if (state.override && real !== 'send') state.override = null;
      const mode = state.override || real;
      if (state.lastMode !== null && state.lastMode !== mode && !state.override) state.note = '';
      state.lastMode = mode;
      label.textContent = typeof spec.label === 'function' ? spec.label(mode) : spec.label;
      btn.setAttribute('data-mode', mode);
      line.textContent = state.note || modeLine(mode);
    },
    note(text) {
      state.note = text || '';
      action.refresh();
    },
  };
  btn.addEventListener('click', () => clickAction(spec, state, action, help));
  spec.host.append(btn, line);
  actions.add(action);
  action.refresh();
  return action;
}

async function clickAction(spec, state, action, help) {
  const mode = action.mode();
  const kind = spec.kind;
  if (mode === 'busy') {
    action.note(BUSY_CLICK_TEXT);
    return;
  }
  const pack = spec.getPack();
  const text = spec.getText();
  if (mode === 'send') {
    const made = messageText(kind, pack, text);
    if (!made.ok) {
      action.note(made.line);
      return;
    }
    const body = { kind };
    if (kind === 'change') {
      body.pack = pack;
      body.text = text;
    }
    action.button.disabled = true;
    const result = await api('POST', '/api/chat/send', body);
    action.button.disabled = false;
    if (result.ok) {
      help.replaceChildren();
      spec.clear();
      action.note(kind === 'change' ? '' : sentHint(kind));
      if (kind !== 'change') markStarted();
      openChat();
      if (shared.chatControl && typeof shared.chatControl.poll === 'function') shared.chatControl.poll();
      return;
    }
    const code = errorCode(result.data);
    if (code === 'chat_not_available') {
      state.override = 'copy';
      action.note(CHAT_STOPPED_TEXT);
    } else if (code === 'turn_running') action.note(BUSY_CLICK_TEXT);
    else action.note(result.down ? 'Mold & Magic did not answer. Try again.' : result.message);
    return;
  }
  const made = copyText(kind, pack, text);
  if (!made.ok) {
    help.replaceChildren();
    action.note(made.line);
    return;
  }
  const copied = await copyToClipboard(made.text);
  showCopyHelp(help, made.text, copied, kind);
  action.note(copied ? copiedHint(kind) : '');
  if (kind !== 'change') markStarted();
}

/** The Copy_Helper's words, the picture and the text to copy by hand when the clipboard refused. */
function showCopyHelp(host, text, copied, kind) {
  const box = el('div', { class: 'copy-help' });
  if (copied) {
    box.append(el('p', { text: localizeKeys(COPIED_TEXT, shared.system), attrs: { role: 'status' } }));
    box.append(el('img', { src: '/assets/kiro-chat.svg', alt: PICTURE_ALT, width: 320, height: 200 }));
    const hint = copiedHint(kind);
    if (hint) box.append(el('p', { text: hint }));
  } else {
    box.append(el('p', { text: localizeKeys(BY_HAND_TEXT, shared.system), attrs: { role: 'status' } }));
    const area = el('textarea', { readOnly: true, rows: 3, value: text, attrs: { 'aria-label': 'Text to copy' } });
    box.append(area);
    box.append(el('img', { src: '/assets/kiro-chat.svg', alt: PICTURE_ALT, width: 320, height: 200 }));
    host.replaceChildren(box);
    area.focus();
    area.select();
    return;
  }
  host.replaceChildren(box);
}

on('listButtons', (container) => {
  for (const kind of ['make', 'repair']) {
    const group = el('div', { class: 'action' });
    const help = el('div', { class: 'help-host' });
    container.append(group);
    mountAction({
      kind, label: BUTTON_LABELS[kind], icon: BUTTON_ICONS[kind], host: group, help, primary: kind === 'make',
      getPack: () => null, getText: () => '', clear: () => {},
    });
    container.append(help);
  }
});

on('askActions', (container, ask) => {
  const group = el('div', { class: 'action' });
  mountAction({
    kind: 'change',
    label: askLabel,
    host: group,
    help: ask.copyArea,
    primary: true,
    getPack: () => ask.pack,
    getText: () => ask.getText(),
    clear: () => ask.clear(),
  });
  container.append(group);
});

// --- The welcome checklist, the printer choice and the theme (task 19.4) -----------------------------------------

export const RANGES_TEXT = 'Each bed side must be from 50 to 1000 mm, and the nozzle from 0.1 to 2 mm.';
export const DEFAULT_PRINTER_TEXT = "220 x 220 x 250 mm bed and a 0.4 mm nozzle (the design interview's default). Print a small fit test first.";
export const THEMES = [
  ['system', 'System'],
  ['light', 'Light'],
  ['dark', 'Dark'],
];
export const WELCOME_LABEL = 'Welcome checklist';
export const WELCOME_DONE_LABEL = `Setup ${TICK}`;

function sizeText(value) {
  return String(Number(value));
}

export function bedText(bed) {
  return Array.isArray(bed) ? bed.map(sizeText).join(' x ') : '?';
}

export function printerLabel(printer) {
  const name = printer.maker && !String(printer.model).includes(printer.maker) ? `${printer.maker} ${printer.model}` : printer.model;
  return `${name}: ${bedText(printer.bed)} mm bed, ${sizeText(printer.nozzle)} mm nozzle`;
}

/** Check the custom printer fields before they are sent (the server checks them again). */
export function validateCustomPrinter(fields) {
  const read = (value) => (typeof value === 'string' && value.trim() !== '' ? Number(value) : Number.NaN);
  const bed = [read(fields.length), read(fields.width), read(fields.height)];
  const nozzle = read(fields.nozzle);
  if (bed.some((v) => !Number.isFinite(v)) || !Number.isFinite(nozzle)) {
    return { ok: false, message: `Sizes must be numbers. ${RANGES_TEXT}` };
  }
  if (bed.some((v) => v < 50 || v > 1000)) return { ok: false, message: `A bed side is out of range. ${RANGES_TEXT}` };
  if (nozzle < 0.1 || nozzle > 2) return { ok: false, message: `The nozzle is out of range. ${RANGES_TEXT}` };
  return { ok: true, bed, nozzle };
}

/** The four checklist rows from the overview's `welcome`: key, mark (tick, cross, spin or box), text and action. */
export function welcomePlan(welcome) {
  if (!welcome) return [];
  const engine = welcome.engine || {};
  const login = welcome.kiroLogin || {};
  const printer = welcome.printer || {};
  const action = login.action || (login.mode === 'manual' ? 'box' : null);
  let loginMark = login.ticked ? 'tick' : 'cross';
  if (action === 'box') loginMark = 'box';
  else if (action === 'checking') loginMark = 'spin';
  else if (action === 'login' || action === 'reason') loginMark = 'cross';
  return [
    { key: 'engine', mark: engine.state === 'ready' ? 'tick' : engine.state === 'failed' ? 'cross' : 'spin', text: engine.text || 'Checking the design engine.' },
    { key: 'studio', mark: welcome.studio && welcome.studio.ticked === false ? 'spin' : 'tick', text: 'Mold & Magic is running' },
    { key: 'kiroLogin', mark: loginMark, text: login.text || 'Log in to Kiro', action, ticked: Boolean(login.ticked) },
    { key: 'printer', mark: printer.saved ? 'tick' : 'cross', text: printer.text || 'Choose your printer', saved: Boolean(printer.saved) },
  ];
}

/** True when every item of the checklist is done (ticked, or the sign-in box is ticked by hand). */
export function welcomeDone(welcome) {
  const plan = welcomePlan(welcome);
  return plan.length === 4 && plan.every((item) => item.mark === 'tick' || (item.mark === 'box' && item.ticked));
}

/**
 * Whether the checklist is on screen. `choice` is the person's last click on the header button (true open, false
 * closed, null none yet): it wins over the server's `show`, so the button always answers at once.
 */
export function welcomeShown(welcome, choice) {
  if (!welcome) return false;
  if (choice === true || choice === false) return choice;
  return Boolean(welcome.show);
}

/** The header button's words and accessible name: "Setup ✓" once every item is done. */
export function welcomeToggleLook(welcome) {
  return welcomeDone(welcome)
    ? { text: WELCOME_DONE_LABEL, label: `${WELCOME_DONE_LABEL} Welcome checklist, all done` }
    : { text: WELCOME_LABEL, label: WELCOME_LABEL };
}

const welcomeUi = { sig: null, choice: null, printerOpen: false, printerPanel: null, printers: null, loading: false, note: '' };

function refreshWelcomeToggle(welcome) {
  const toggle = ui.welcomeToggle;
  if (!toggle) return;
  const look = welcomeToggleLook(welcome);
  if (toggle.textContent !== look.text) toggle.textContent = look.text;
  toggle.setAttribute('aria-label', look.label);
  toggle.setAttribute('aria-expanded', welcomeShown(welcome, welcomeUi.choice) ? 'true' : 'false');
}

function prefersReducedMotion() {
  return typeof window !== 'undefined' && typeof window.matchMedia === 'function'
    && window.matchMedia('(prefers-reduced-motion: reduce)').matches;
}

/** Open or close the checklist from the header button (or its Close button). Saved, so a reload keeps the choice. */
export function setWelcomeOpen(open) {
  welcomeUi.choice = Boolean(open);
  if (!open) welcomeUi.printerOpen = false;
  renderWelcome(shared.overview);
  if (open && ui.welcomeSlot) {
    const section = ui.welcomeSlot.firstChild;
    if (typeof ui.welcomeSlot.scrollIntoView === 'function') {
      ui.welcomeSlot.scrollIntoView({ block: 'start', behavior: prefersReducedMotion() ? 'auto' : 'smooth' });
    }
    if (section && typeof section.focus === 'function') section.focus({ preventScroll: true });
  }
  return saveSettings({ welcome: open ? { reopened: true } : { skipped: true, reopened: false } });
}

function toggleWelcome() {
  const welcome = shared.overview ? shared.overview.welcome : null;
  return setWelcomeOpen(!welcomeShown(welcome, welcomeUi.choice));
}

function markNode(mark) {
  if (mark === 'spin') return spinner();
  return el('span', { class: `mark ${mark === 'tick' ? 'tick' : 'cross'}`, text: mark === 'tick' ? TICK : CROSS, attrs: { role: 'img', 'aria-label': mark === 'tick' ? 'Done' : 'Not done' } });
}

function renderWelcome(overview) {
  const slot = ui.welcomeSlot;
  const welcome = overview ? overview.welcome : null;
  refreshWelcomeToggle(welcome);
  if (!slot) return;
  if (!welcomeShown(welcome, welcomeUi.choice)) {
    if (slot.firstChild) slot.replaceChildren();
    welcomeUi.sig = null;
    return;
  }
  const sig = JSON.stringify([welcome, shared.chat && shared.chat.state ? shared.chat.state.phase : null, welcomeUi.printerOpen, welcomeUi.note]);
  if (sig === welcomeUi.sig && slot.firstChild) return;
  welcomeUi.sig = sig;
  const list = el('ul', { class: 'welcome-items' });
  for (const item of welcomePlan(welcome)) {
    const row = el('li', { class: 'welcome-item' });
    if (item.mark === 'box') {
      const box = el('input', { type: 'checkbox', id: 'welcome-login', checked: item.ticked });
      box.addEventListener('change', async () => {
        await saveSettings({ welcome: { kiroLogin: box.checked } });
        pollNow();
      });
      row.append(box, el('label', { htmlFor: 'welcome-login', text: ` ${item.text}` }));
    } else {
      row.append(markNode(item.mark), el('span', { text: ` ${item.text}` }));
    }
    if (item.key === 'kiroLogin' && (item.action === 'login' || item.action === 'reason')) {
      row.append(button('Start chat again', () => newChat()));
    }
    if (item.key === 'printer') {
      row.append(button(item.saved ? 'Change my printer' : 'Choose my printer', toggleChoosePrinter));
    }
    list.append(row);
  }
  const children = [el('h2', { text: 'Welcome checklist' }), el('p', { text: welcome.finished ? 'Everything is ready.' : 'Four things to get ready:' }), list];
  if (welcomeUi.note) children.push(el('p', { class: 'small', text: welcomeUi.note, attrs: { role: 'status' } }));
  if (welcomeUi.printerOpen) children.push(printerPanel());
  children.push(
    el(
      'div',
      { class: 'row' },
      button('Close checklist', () => {
        setWelcomeOpen(false);
        if (ui.welcomeToggle && typeof ui.welcomeToggle.focus === 'function') ui.welcomeToggle.focus();
      }),
    ),
  );
  slot.replaceChildren(el('section', { class: 'welcome', attrs: { 'aria-label': 'Welcome checklist', tabindex: '-1' } }, ...children));
}

function toggleChoosePrinter() {
  welcomeUi.printerOpen = !welcomeUi.printerOpen;
  welcomeUi.note = '';
  if (welcomeUi.printerOpen && !welcomeUi.printers && !welcomeUi.loading) loadPrinters();
  if (shared.overview) renderWelcome(shared.overview);
}

async function loadPrinters() {
  welcomeUi.loading = true;
  const result = await api('GET', '/api/printers');
  welcomeUi.loading = false;
  if (result.ok && result.data) {
    welcomeUi.printers = result.data;
    fillPrinterSelect();
  } else if (welcomeUi.printerPanel) {
    welcomeUi.printerPanel.status.textContent = result.message || 'The list of printers could not be read.';
  }
}

function fillPrinterSelect() {
  const panel = welcomeUi.printerPanel;
  if (!panel || !welcomeUi.printers) return;
  const list = welcomeUi.printers.printers || [];
  const saved = welcomeUi.printers.saved;
  const options = list.map((p) => {
    const chosen = Boolean(saved && saved.model === p.model && (saved.maker || '') === (p.maker || ''));
    return el('option', { value: p.id, text: printerLabel(p), selected: chosen });
  });
  panel.select.replaceChildren(...options);
  panel.status.textContent = list.length ? '' : 'The list of printers is empty. Use My printer is not in the list.';
}

async function savePrinter(body) {
  const panel = welcomeUi.printerPanel;
  panel.status.textContent = 'Saving\u2026';
  const result = await api('POST', '/api/printer', body);
  if (!result.ok) {
    panel.status.textContent = result.down ? 'Mold & Magic did not answer. Try again.' : result.message;
    return;
  }
  welcomeUi.printerOpen = false;
  welcomeUi.printers = null;
  welcomeUi.note = `Saved your printer: ${printerLabel(result.data)}`;
  pollNow();
  if (shared.overview) renderWelcome(shared.overview);
}

/** The printer choice: built once, so what the person typed stays while the checklist redraws. */
function printerPanel() {
  if (welcomeUi.printerPanel) return welcomeUi.printerPanel.root;
  const select = el('select', { id: 'printer-list', attrs: { 'aria-label': 'Printer' } });
  const status = el('p', { class: 'small', attrs: { role: 'status' } });
  const field = (id, label, min, max, step) => {
    const input = el('input', { type: 'number', id, min, max, step, inputMode: 'decimal' });
    return { input, node: el('div', { class: 'field' }, el('label', { htmlFor: id, text: label }), input) };
  };
  const length = field('printer-length', 'Bed length (mm)', 50, 1000, 'any');
  const width = field('printer-width', 'Bed width (mm)', 50, 1000, 'any');
  const height = field('printer-height', 'Bed height (mm)', 50, 1000, 'any');
  const nozzle = field('printer-nozzle', 'Nozzle (mm)', 0.1, 2, 'any');
  const root = el(
    'div',
    { class: 'printer-panel' },
    el('h3', { text: 'Your printer' }),
    el('label', { htmlFor: 'printer-list', text: 'Choose from the list' }),
    el('div', { class: 'row' }, select, button('Use this printer', () => {
      if (select.value) savePrinter({ choice: 'list', id: select.value });
    }, { class: 'primary' })),
    el(
      'details',
      {},
      el('summary', { text: 'My printer is not in the list' }),
      el('p', { class: 'small', text: RANGES_TEXT }),
      el('div', { class: 'fields' }, length.node, width.node, height.node, nozzle.node),
      button('Save my printer', () => {
        const checked = validateCustomPrinter({ length: length.input.value, width: width.input.value, height: height.input.value, nozzle: nozzle.input.value });
        if (!checked.ok) {
          status.textContent = checked.message;
          return;
        }
        savePrinter({ choice: 'custom', bed: checked.bed, nozzle: checked.nozzle });
      }),
    ),
    el('div', { class: 'row' }, button("I don't know", () => savePrinter({ choice: 'unknown' })), el('span', { class: 'small', text: `Uses ${DEFAULT_PRINTER_TEXT}` })),
    status,
  );
  welcomeUi.printerPanel = { root, select, status };
  if (welcomeUi.printers) fillPrinterSelect();
  return root;
}

function buildThemeControls(container) {
  // The welcome checklist button: opens the checklist (and scrolls to it), a second click closes it.
  const welcome = el('button', {
    type: 'button',
    class: 'welcome-toggle plank',
    text: WELCOME_LABEL,
    attrs: { 'aria-controls': 'welcome-slot', 'aria-expanded': 'false' },
  });
  welcome.addEventListener('click', toggleWelcome);
  ui.welcomeToggle = welcome;
  refreshWelcomeToggle(shared.overview ? shared.overview.welcome : null);
  // One sun/moon button: it switches between Light and Dark (System when that is what the computer shows).
  ui.themeIcon = el('span', { class: 'icon icon-moon', attrs: { 'aria-hidden': 'true' } });
  const toggle = el('button', { type: 'button', class: 'theme-toggle plank' }, ui.themeIcon);
  toggle.addEventListener('click', () => {
    const theme = toggledTheme(shared.settings.theme, computerPrefersDark());
    shared.settings = { ...shared.settings, theme };
    applyTheme(theme);
    saveSettings({ theme });
  });
  ui.themeToggle = toggle;
  container.append(welcome, toggle);
  refreshThemeToggle();
}

on('header', buildThemeControls);
on('overview', renderWelcome);

// --- Start --------------------------------------------------------------------------------------------------------

function metaContent(name) {
  const node = document.querySelector(`meta[name="${name}"]`);
  return node ? node.getAttribute('content') || '' : '';
}

/** Everything the later modules need, in one object (passed to studio-chat.js `init`). */
export function context() {
  return {
    shared, ui, on, emit, api, el, spinner, waiting, showNotice, clearNotice, setBanner, saveSettings, pollNow,
    markStarted, refreshObject, applyTheme, applyRoute, localizeKeys, formatDateTime, HOOK_NAMES,
    setChatState, newChat, copyToClipboard, copyText, messageText, errorCode, textLength, MAX_CHANGE_CHARS,
  };
}

async function loadChat() {
  let module = null;
  try {
    module = await import('/assets/studio-chat.js');
  } catch (error) {
    console.info('Chat with Kiro is not loaded (studio-chat.js is missing or failed).');
    return;
  }
  try {
    if (module && typeof module.init === 'function') module.init(context());
  } catch (error) {
    console.error('Chat with Kiro could not start', error);
  }
}

/** Build the current page again (used once by studio-parts.js after it adds its hooks). */
export function remount() {
  if (!ui.content) return;
  disposeObject();
  listCtx = null;
  applyRoute();
}

async function loadParts() {
  let module = null;
  try {
    module = await import('/assets/studio-parts.js');
  } catch (error) {
    console.info('Parts inside is not loaded (studio-parts.js is missing or failed).');
    return;
  }
  try {
    if (module && typeof module.init === 'function') module.init({ ...context(), remount });
  } catch (error) {
    console.error('Parts inside could not start', error);
  }
}

export function start() {
  shared.token = metaContent('studio-token');
  shared.instance = metaContent('studio-instance');
  shared.system = metaContent('studio-system') || 'linux';
  shared.locale = typeof navigator !== 'undefined' ? navigator.language : undefined;

  const header = document.getElementById('studio-header');
  const main = document.getElementById('studio-main');
  const notice = document.getElementById('notice');
  ui.header = header;
  ui.main = main;
  ui.notice = notice;
  ui.nextStep = document.getElementById('next-step');
  ui.logo = document.getElementById('studio-logo');
  // The signpost menu: its planks are the header buttons (studio.css draws the post and the weathered wood).
  ui.headerActions = el('div', { class: 'header-actions signpost', attrs: { role: 'group', 'aria-label': 'Menu' } });
  // Three small bats fly away from the menu (Dark only; decoration, hidden from assistive technology).
  for (const name of ['m1', 'm2', 'm3']) {
    ui.headerActions.append(el('span', { class: `deco only-dark bat menu-bat ${name}`, attrs: { 'aria-hidden': 'true' } }));
  }
  header.insertBefore(ui.headerActions, notice);

  ui.banner = el('p', { class: 'banner', attrs: { role: 'alert' } });
  ui.banner.hidden = true;
  header.after(ui.banner);

  ui.page = el('div', { class: 'page' });
  main.before(ui.page);
  ui.chatPanel = el('aside', { id: 'chat-panel', attrs: { 'aria-label': 'Chat with Kiro' } });
  ui.chatPanel.hidden = true;
  ui.page.append(main, ui.chatPanel);
  ui.welcomeSlot = el('div', { id: 'welcome-slot' });
  ui.content = el('div', { id: 'object-area' });
  main.append(ui.welcomeSlot, ui.content);

  emit('header', ui.headerActions);
  emit('welcome', ui.welcomeSlot);
  emit('chatPanel', ui.chatPanel);

  window.addEventListener('hashchange', applyRoute);
  applyRoute();
  pollNow();
  loadChat();
  loadParts();
}

if (typeof document !== 'undefined' && typeof document.getElementById === 'function') {
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', start, { once: true });
  else start();
}
