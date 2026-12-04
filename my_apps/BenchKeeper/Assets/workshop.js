// BenchKeeper page. ES module, no build step.
//
// Rules this file keeps: every piece of text goes in through textContent or createTextNode (never markup strings),
// styles come from workshop.css or the CSSOM (no style attributes), every POST carries the token from the page's
// meta tag, the pure helpers are exported, and the page starts only when `document` exists, so Node can import the
// helpers.
//
// Views (hash routes): #/dashboard, #/tools, #/shelf, #/log, #/settings, #/pack/<pack>, #/pack/<pack>/version/<n>
// and #/example/<example>. `GET /api/overview` is polled every second with the open view; it carries the
// Next_Step_Line, the settings, the Tools list, the Dashboard and the events.
//
// Later tasks build on: `shared` (the one state object), `on(name, fn)` / `emit(name, ...args)` (HOOK_NAMES),
// `ui` (the fixed elements), `context()` and the CHAT HOOK below (`setKiroSender`).

export const POLL_MS = 1000;
export const DOWN_POLL_MS = 2000;
export const NOTICE_MS = 8000;
export const TOKEN_HEADER = 'X-Workshop-Token';
export const PACK_RE = /^(TL|PT)[1-9][0-9]*_[a-z0-9_]+$/;
export const VIEWS = ['dashboard', 'tools', 'shelf', 'log', 'settings'];
export const VIEW_OFFLINE_TEXT = 'The 3D view needs an internet connection to load; everything else works';
export const TICK = '\u2713';
export const CROSS = '\u2717';
export const DASH = '\u2013';
export const COPIED_TEXT = "Copied: now paste it into Kiro's chat (Ctrl+V)";
export const BY_HAND_TEXT = "Copy this text by hand (Ctrl+C), then paste it into Kiro's chat";
export const COPY_LINE = "Copies it for Kiro's chat";
export const SEND_LINE = 'Sends it to Kiro';
export const BUSY_LINE = 'Kiro is answering: press Stop to send something else';
export const BUTTON_KINDS = ['design', 'fix', 'send'];
export const REPLACEMENT_TEXT = 'Use the official replacement part';
export const EXAMPLE_LABEL = 'Example (read-only)';
export const NO_ANSWER_TEXT = 'BenchKeeper did not answer. Try again.';
export const MAX_PHOTO_BYTES = 10485760;
export const PHOTO_TYPES = ['image/jpeg', 'image/png', 'image/webp'];
export const JOB_TYPES = [
  'drilling or marking guide',
  'holder for gluing, labelling, assembly or painting',
  'sorting or counting tray',
  'tool holder or rack',
  'something else',
];
export const SOMETHING_ELSE = 'something else';
export const SETUP_ITEMS = [
  ['name', 'Workshop name'],
  ['currency', 'Currency'],
  ['printers', 'Printers (at least one)'],
  ['materials', 'Materials'],
  ['machine', 'Machine cost per hour'],
];
export const SAFETY_CATEGORIES = "gas, heat, brakes, mains electrics, food contact, or anything holding a person's weight";
export const CLEARANCE_DEFAULT = 0.3;

// --- Pure helpers (no DOM) ----------------------------------------------------------------------------------------

export function isPackName(name) {
  return typeof name === 'string' && name.length <= 80 && PACK_RE.test(name);
}

/** A hash becomes a route {name, pack, example, version}; anything unknown is the Dashboard. */
export function parseHash(hash) {
  const raw = String(hash == null ? '' : hash).replace(/^#/, '');
  const parts = raw.replace(/^\//, '').split('/');
  const dashboard = { name: 'dashboard', pack: null, example: null, version: null };
  const first = parts[0];
  if (parts.length === 1 && VIEWS.includes(first)) return { ...dashboard, name: first };
  if (first === 'pack' && isPackName(parts[1])) {
    if (parts.length === 2) return { ...dashboard, name: 'pack', pack: parts[1] };
    if (parts.length === 4 && parts[2] === 'version' && /^[0-9]{1,9}$/.test(parts[3]) && Number(parts[3]) >= 1) {
      return { ...dashboard, name: 'pack', pack: parts[1], version: Number(parts[3]) };
    }
  }
  if (first === 'example' && parts.length === 2 && isPackName(parts[1])) {
    return { ...dashboard, name: 'example', example: parts[1] };
  }
  return dashboard;
}

export function routeHash(route) {
  if (route && route.name === 'pack' && route.pack) {
    return route.version ? `#/pack/${route.pack}/version/${route.version}` : `#/pack/${route.pack}`;
  }
  if (route && route.name === 'example' && route.example) return `#/example/${route.example}`;
  if (route && VIEWS.includes(route.name)) return `#/${route.name}`;
  return '#/dashboard';
}

export function sameRoute(a, b) {
  return Boolean(a) && Boolean(b) && a.name === b.name && a.pack === b.pack && a.example === b.example && a.version === b.version;
}

/** The query string of GET /api/overview for the open view. */
export function overviewQuery({ route, since = null }) {
  const params = new URLSearchParams();
  if (route && route.name === 'pack' && route.pack) {
    params.set('view', 'object');
    params.set('pack', route.pack);
  } else if (route && route.name === 'example' && route.example) {
    params.set('view', 'object');
    params.set('example', route.example);
  } else {
    params.set('view', route && VIEWS.includes(route.name) ? route.name : 'dashboard');
  }
  if (Number.isInteger(since) && since > 0) params.set('since', String(since));
  return params.toString();
}

export function packApiPath(pack, tail, version) {
  const base = `/api/packs/${pack}`;
  if (tail === 'view') return version ? `${base}/versions/${version}` : base;
  return `${base}/${tail}`;
}

/** The path of an Object_View's data, with the person's Cost_Estimate choices (only those they changed). */
export function viewPath(target, choice) {
  const base = target.example ? `/api/examples/${target.example}` : packApiPath(target.pack, 'view', target.version);
  const params = new URLSearchParams();
  const given = choice || {};
  if (given.printer) params.set('printer', given.printer);
  if (given.material) params.set('material', given.material);
  if (given.quantity) params.set('quantity', String(given.quantity));
  const query = params.toString();
  return query ? `${base}?${query}` : base;
}

export function meshPath(target, sha) {
  return target.example ? `/api/examples/${target.example}/meshes/${sha}` : `/api/packs/${target.pack}/meshes/${sha}`;
}

/** The Next_Step_Line and the copy words say Ctrl+V; on a Mac the page shows Cmd+V. */
export function localizeKeys(text, system) {
  const value = String(text == null ? '' : text);
  return system === 'mac' ? value.replace(/Ctrl\+([VC])\b/g, 'Cmd+$1') : value;
}

export function startCommandFor(system) {
  return system === 'windows'
    ? '.venv\\Scripts\\python.exe my_apps\\BenchKeeper\\main.py'
    : '.venv/bin/python my_apps/BenchKeeper/main.py';
}

export function stoppedText(command) {
  return `BenchKeeper has stopped: start it again with ${command}`;
}

export function formatDateTime(value, locale, timeZone) {
  if (!value) return '';
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return '';
  const options = { dateStyle: 'medium', timeStyle: 'short' };
  if (timeZone) options.timeZone = timeZone;
  return new Intl.DateTimeFormat(locale, options).format(date);
}

export function markGlyph(mark) {
  return mark === 'tick' ? TICK : mark === 'cross' ? CROSS : DASH;
}

export function markWord(mark) {
  return mark === 'tick' ? 'Passed' : mark === 'cross' ? 'Failed' : 'Not checked';
}

export function errorMessage(data, fallback = 'Something went wrong. Try again.') {
  if (data && data.error && typeof data.error.message === 'string' && data.error.message) return data.error.message;
  return fallback;
}

export function errorCode(data) {
  return data && data.error && typeof data.error.code === 'string' ? data.error.code : '';
}

/** The notice for an overview event: the short text when that pack is open, the named one otherwise. */
export function noticeFor(event, openPack) {
  const open = Boolean(event) && event.pack === openPack;
  return { text: open ? event.ifOpen : event.ifOther, pack: open ? null : event.pack };
}

/** Whether the Object_View's data must be fetched again. */
export function needsViewRefresh({ force, hasView, viewRevision, revision, buildState, checking, keyChanged }) {
  return Boolean(force || !hasView || keyChanged || viewRevision !== revision || buildState === 'building' || checking);
}

/** A number from the text of a field: NaN when the text is empty or not a finite number. */
export function parseNumber(text) {
  const value = String(text == null ? '' : text).trim();
  if (value === '') return Number.NaN;
  const number = Number(value);
  return Number.isFinite(number) ? number : Number.NaN;
}

/** A whole number from a field's text, or NaN. */
export function parseWhole(text) {
  const number = parseNumber(text);
  return Number.isInteger(number) ? number : Number.NaN;
}

export function inRange(number, low, high) {
  return Number.isFinite(number) && number >= low && number <= high;
}

export function textLength(text) {
  return Array.from(String(text == null ? '' : text)).length;
}

export function chooseSlicer(slicers, saved) {
  const list = Array.isArray(slicers) ? slicers : [];
  if (saved && list.some((s) => s.id === saved)) return saved;
  return list.length ? list[0].id : null;
}

/** "a x b x c" for a size list, with each number as it is written (no trailing zeros). */
export function sizeText(values) {
  return Array.isArray(values) ? values.map((v) => String(Number(v))).join(' x ') : '?';
}

export function catalogueSizeText(entry) {
  if (!entry || !entry.sizes) return '';
  if (entry.shape === 'box') return `${sizeText(entry.sizes.size)} mm`;
  return `diameter ${Number(entry.sizes.diameter)} mm, height ${Number(entry.sizes.height)} mm`;
}

export function printerLabel(printer) {
  const name = printer.maker && !String(printer.model).includes(printer.maker) ? `${printer.maker} ${printer.model}` : printer.model;
  return `${name}: ${sizeText(printer.bed)} mm bed, ${Number(printer.nozzle)} mm nozzle`;
}

export const CHOOSE_PRINTER_TEXT = 'Choose a printer from the list first.';
export const ADD_PRINTER_TEXT = 'Add at least one printer.';

/** What "Add this printer" does with the list's choice: {problem} when nothing real is chosen, else {row} for the form. */
export function listedPrinterRow(list, id) {
  const picked = (Array.isArray(list) ? list : []).find((p) => p && id && p.id === id);
  if (!picked) return { problem: CHOOSE_PRINTER_TEXT, row: null };
  const grams = Number.isFinite(picked.gramsPerHour) ? picked.gramsPerHour : null;
  const name = picked.maker && !String(picked.model).includes(picked.maker) ? `${picked.maker} ${picked.model}` : picked.model;
  return {
    problem: null,
    row: { name, bed: picked.bed, nozzle: picked.nozzle, gramsPerHour: grams, from: picked.id },
    note: grams === null ? '' : `Grams per hour is set to ${grams}: an estimate for this kind of printer. Change it here if you know better.`,
  };
}

/** The refusal shown before the printer list is sent, or null: an empty list is never saved. */
export function printersSaveProblem(count) {
  return count < 1 ? ADD_PRINTER_TEXT : null;
}

/**
 * The buttons a shelf row shows first. `primary` is 'replacement' (safety-critical part), 'design' (no design yet),
 * 'reprint' or null (no printer saved). `canTake` is false at 0 in stock.
 */
export function shelfRowPlan(entry, hasPrinter) {
  let primary = null;
  if (entry.safetyCritical) primary = 'replacement';
  else if (hasPrinter) primary = entry.state === 'no_design' ? 'design' : 'reprint';
  return { primary, canTake: Number(entry.inStock) >= 1 };
}

/** The settings the saving card names as missing (empty when nothing is left out for want of a cost). */
export function savingMissing(saving) {
  const list = saving && Array.isArray(saving.missingSettings) ? saving.missingSettings : [];
  if (!list.length) return [];
  return saving.leftOutMissingCost > 0 || saving.covered === 0 ? list : [];
}

/**
 * Check the Make a tool answers before they are sent (the server checks them again). `values` holds the text of each
 * field. Returns null, or {field, message} naming the first answer that is missing or out of range.
 */
export function toolProblem(values) {
  const v = values || {};
  const name = String(v.name || '').trim();
  if (name.length < 1 || name.length > 80) return { field: 'name', message: 'The name must be 1 to 80 characters.' };
  if (!JOB_TYPES.includes(v.jobType)) return { field: 'jobType', message: 'Choose what kind of job the tool is for.' };
  if (v.jobType === SOMETHING_ELSE) {
    const description = String(v.description || '');
    if (!description.trim() || textLength(description) > 500) {
      return { field: 'description', message: 'Describe the job in 1 to 500 characters.' };
    }
  }
  const size = (label, field, text) =>
    inRange(parseNumber(text), 0.1, 1000) ? null : { field, message: `${label} must be from 0.1 to 1000 mm.` };
  if (v.shape === 'box') {
    const found = size('Length', 'length', v.length) || size('Width', 'width', v.width) || size('Height', 'height', v.height);
    if (found) return found;
  } else if (v.shape === 'cylinder') {
    const found = size('Diameter', 'diameter', v.diameter) || size('Height', 'cylinderHeight', v.cylinderHeight);
    if (found) return found;
  } else if (v.shape === 'catalogue') {
    if (!v.catalogueId) return { field: 'catalogue', message: 'Pick a component from the list of components.' };
  } else {
    return { field: 'shape', message: 'Choose the workpiece: a box, a cylinder or a component from the list.' };
  }
  if (!inRange(parseWhole(v.count), 1, 500)) return { field: 'count', message: 'How many it holds at once must be from 1 to 500.' };
  if (textLength(v.reachable) > 500) return { field: 'reachable', message: 'What must stay reachable must be at most 500 characters.' };
  if (!inRange(parseNumber(v.clearance), 0, 5)) return { field: 'clearance', message: 'The clearance must be from 0.0 to 5.0 mm.' };
  if (!v.printer) return { field: 'printer', message: 'Choose one of your printers.' };
  if (!v.material) return { field: 'material', message: 'Choose one of your materials.' };
  return null;
}

/** The body of POST /api/tools from values that passed `toolProblem`. */
export function toolBody(values) {
  const v = values;
  let workpiece;
  if (v.shape === 'box') {
    workpiece = { shape: 'box', size: [parseNumber(v.length), parseNumber(v.width), parseNumber(v.height)] };
  } else if (v.shape === 'cylinder') {
    workpiece = { shape: 'cylinder', diameter: parseNumber(v.diameter), height: parseNumber(v.cylinderHeight) };
  } else {
    workpiece = { shape: 'catalogue', id: v.catalogueId };
  }
  const body = {
    name: String(v.name).trim(),
    jobType: v.jobType,
    workpiece,
    count: parseWhole(v.count),
    reachable: String(v.reachable || ''),
    clearance: parseNumber(v.clearance),
    printer: v.printer,
    material: v.material,
  };
  if (v.jobType === SOMETHING_ELSE) body.description = String(v.description || '');
  return body;
}

/** Check the Add a spare part answers (Requirements 8.2, 8.3). Returns null or {field, message}. */
export function shelfProblem(values, { needSafety = true } = {}) {
  const v = values || {};
  const name = String(v.name || '').trim();
  if (name.length < 1 || name.length > 80) return { field: 'name', message: 'The name must be 1 to 80 characters.' };
  if (textLength(String(v.machine || '').trim()) > 120) return { field: 'machine', message: 'The machine or place must be at most 120 characters.' };
  if (!inRange(parseWhole(v.keep), 0, 10000)) return { field: 'keep', message: 'Keep on hand must be a whole number from 0 to 10,000.' };
  if (!inRange(parseWhole(v.inStock), 0, 10000)) return { field: 'inStock', message: 'In stock must be a whole number from 0 to 10,000.' };
  const cost = String(v.costToBuy == null ? '' : v.costToBuy).trim();
  if (cost !== '' && !(Number.isFinite(parseNumber(cost)) && parseNumber(cost) >= 0)) {
    return { field: 'costToBuy', message: 'The cost to buy must be 0 or more, or left empty.' };
  }
  if (needSafety && v.safety !== 'yes' && v.safety !== 'no') {
    return { field: 'safety', message: 'Answer the safety question first: is this part safety-critical, yes or no?' };
  }
  return null;
}

export function shelfBody(values, { withSafety = true } = {}) {
  const cost = String(values.costToBuy == null ? '' : values.costToBuy).trim();
  const body = {
    name: String(values.name).trim(),
    machine: String(values.machine || '').trim(),
    keep: parseWhole(values.keep),
    inStock: parseWhole(values.inStock),
    costToBuy: cost === '' ? null : parseNumber(cost),
  };
  if (withSafety) body.safetyCritical = values.safety === 'yes';
  return body;
}

/** A number field's value for a settings list: null when empty, the number, or the raw text (the server refuses it). */
export function numberOrText(text) {
  const value = String(text == null ? '' : text).trim();
  if (value === '') return null;
  const number = parseNumber(value);
  return Number.isNaN(number) ? value : number;
}

/** What the Reprint dialog sends: a whole quantity from 1 to the shelf's room, a Reason, a printer and a material. */
export function reprintProblem(values, maxQuantity) {
  if (!inRange(parseWhole(values.quantity), 1, Math.min(500, maxQuantity))) {
    return `The quantity must be a whole number from 1 to ${Math.min(500, maxQuantity)}.`;
  }
  if (!values.reason) return 'Choose a reason.';
  if (!values.printer) return 'Choose one of your printers.';
  if (!values.material) return 'Choose one of your materials.';
  return null;
}

/** The words beside Design it, Fix with Kiro and Send: whether the button sends, waits or copies (Req 7.2, 7.3, 18.8). */
export function buttonLine(mode) {
  if (mode === 'send') return SEND_LINE;
  if (mode === 'busy') return BUSY_LINE;
  return COPY_LINE;
}

/** The three button modes of a chat state, each `send`, `busy` or `copy`; anything unknown copies. */
export function buttonModes(buttons) {
  const given = buttons && typeof buttons === 'object' ? buttons : {};
  const modes = {};
  for (const kind of BUTTON_KINDS) modes[kind] = given[kind] === 'send' || given[kind] === 'busy' ? given[kind] : 'copy';
  return modes;
}

export function printBlockText(view) {
  if (view && view.printBlock && view.printBlock.reason && view.printBlock.reason.message) return view.printBlock.reason.message;
  if (view && view.gate && view.gate.why) return view.gate.why;
  return 'This part is not ready to print yet.';
}

export function exampleShelfInfo(view) {
  const found = view && (view.shelfEntry || view.shelf || view.exampleShelf);
  return found && typeof found === 'object' ? found : null;
}

// --- Shared state and hook points ---------------------------------------------------------------------------------

export const shared = {
  token: '',
  instance: '',
  system: 'linux',
  route: { name: 'dashboard', pack: null, example: null, version: null },
  overview: null,
  view: null,
  viewRevision: null,
  revision: null,
  lastEventId: null,
  down: false,
  slicer: null,
  intent: null,
  locale: undefined,
  chatButtons: { design: 'copy', fix: 'copy', send: 'copy' },
};

/** Hook points: `overview(data)`, `route(route)`, `objectView(view, ctx)` run on every change; `header(container)` once. */
export const HOOK_NAMES = ['overview', 'route', 'objectView', 'header'];
const ONCE_HOOKS = new Set(['header']);
const listeners = new Map(HOOK_NAMES.map((name) => [name, []]));
const latched = new Map();

function safely(fn, args) {
  try {
    fn(...args);
  } catch (error) {
    if (typeof console !== 'undefined') console.error('BenchKeeper hook failed', error);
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
  title: null,
  nextStep: null,
  notice: null,
  banner: null,
  main: null,
  content: null,
  nav: null,
  menuButton: null,
  themeButton: null,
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

function linkButton(text, href, extra) {
  return el('a', { class: 'button', href, text, ...(extra || {}) });
}

let uidCounter = 0;
function uid(prefix) {
  uidCounter += 1;
  return `${prefix}-${uidCounter}`;
}

/**
 * A labelled form field. spec: label, tag ('input', 'textarea' or 'select'), type, value, props (properties of the
 * control), options ([[value, text], ...] for a select), help. Returns {node, input, setError}.
 */
function makeField(spec) {
  const id = uid('field');
  const tag = spec.tag || 'input';
  const input = el(tag, { id, ...(spec.props || {}) });
  if (tag === 'input') input.type = spec.type || 'text';
  if (tag === 'select') {
    for (const [value, text] of spec.options || []) input.append(el('option', { value, text }));
    if (spec.value !== undefined) input.value = spec.value;
  } else if (spec.value !== undefined && spec.value !== null) input.value = String(spec.value);
  const error = el('p', { class: 'field-error', id: `${id}-error`, attrs: { role: 'alert' } });
  const help = spec.help ? el('p', { class: 'field-help small', id: `${id}-help`, text: spec.help }) : null;
  input.setAttribute('aria-describedby', help ? `${id}-help ${id}-error` : `${id}-error`);
  const node = el('div', { class: 'field' }, el('label', { htmlFor: id, text: spec.label }), input, help, error);
  return {
    node,
    input,
    setError(text) {
      error.textContent = text || '';
      if (text) input.setAttribute('aria-invalid', 'true');
      else input.removeAttribute('aria-invalid');
    },
  };
}

function formStatus() {
  return el('p', { class: 'form-status', attrs: { role: 'status', 'aria-live': 'polite' } });
}

/** Remember the controls of one form and clear every error at once. */
function clearErrors(fields) {
  for (const field of Object.values(fields)) if (field && typeof field.setError === 'function') field.setError('');
}

function plainRow(...children) {
  return el('div', { class: 'row' }, ...children);
}

function stateClass(state) {
  return String(state || '').replace(/[^a-z_]/g, '');
}

function sectionNodes(nodes) {
  return Array.isArray(nodes) ? nodes.filter(Boolean) : nodes ? [nodes] : [];
}

function newSections(names) {
  const sections = {};
  for (const name of names) sections[name] = Object.assign(el('div', { class: `section-${name}` }), { sig: null });
  return sections;
}

function setSection(ctx, name, signature, build) {
  const section = ctx.sections[name];
  const sig = JSON.stringify(signature);
  if (section.sig === sig) return false;
  section.sig = sig;
  section.replaceChildren(...sectionNodes(build()));
  return true;
}

// --- Talking to the server ----------------------------------------------------------------------------------------

async function readAnswer(response) {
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

/** GET or POST JSON. Never throws: `down` is true when the server could not be reached. */
export async function api(method, path, body) {
  const init = { method, headers: {}, cache: 'no-store', credentials: 'same-origin' };
  if (method === 'POST') {
    init.headers['Content-Type'] = 'application/json';
    init.headers[TOKEN_HEADER] = shared.token;
    init.body = JSON.stringify(body || {});
  }
  let response;
  try {
    response = await fetch(path, init);
  } catch (error) {
    return { ok: false, status: 0, data: null, down: true, message: NO_ANSWER_TEXT };
  }
  return readAnswer(response);
}

/** POST a picture as the request body (the Photo upload). */
export async function apiUpload(path, file) {
  const init = {
    method: 'POST',
    headers: { 'Content-Type': file.type, [TOKEN_HEADER]: shared.token },
    cache: 'no-store',
    credentials: 'same-origin',
    body: file,
  };
  let response;
  try {
    response = await fetch(path, init);
  } catch (error) {
    return { ok: false, status: 0, data: null, down: true, message: NO_ANSWER_TEXT };
  }
  return readAnswer(response);
}

/** Save a file the server sends (an STL). Resolves {ok, message}. */
async function downloadFile(url, filename) {
  let response;
  try {
    response = await fetch(url, { cache: 'no-store', credentials: 'same-origin' });
  } catch (error) {
    return { ok: false, message: NO_ANSWER_TEXT };
  }
  if (!response.ok) {
    let data = null;
    try {
      data = await response.json();
    } catch (error) {
      data = null;
    }
    return { ok: false, message: errorMessage(data) };
  }
  const blob = await response.blob();
  const objectUrl = URL.createObjectURL(blob);
  const link = el('a', { href: objectUrl, download: filename });
  document.body.append(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(objectUrl), 10000);
  return { ok: true, message: '' };
}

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
        location.hash = routeHash({ name: 'pack', pack: given.pack });
      }),
    );
  }
  box.append(
    button('Close', (event) => {
      event.stopPropagation();
      clearNotice();
    }),
  );
  ui.notice.append(box);
  noticeTimer = setTimeout(clearNotice, given.ms || NOTICE_MS);
}

export function setBanner(text) {
  if (!ui.banner) return;
  ui.banner.textContent = text || '';
  ui.banner.hidden = !text;
}

const THEME_KEY = 'workshop-theme';

function storedTheme() {
  try {
    const value = localStorage.getItem(THEME_KEY);
    return value === 'light' || value === 'dark' ? value : null;
  } catch (error) {
    return null;
  }
}

function systemTheme() {
  try {
    return window.matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light';
  } catch (error) {
    return 'light';
  }
}

export function applyTheme(theme) {
  document.documentElement.setAttribute('data-theme', theme === 'dark' ? 'dark' : 'light');
  if (ui.themeButton) {
    const dark = theme === 'dark';
    ui.themeButton.textContent = dark ? 'Switch to light mode' : 'Switch to dark mode';
    ui.themeButton.setAttribute('aria-pressed', dark ? 'true' : 'false');
  }
}

function toggleTheme() {
  const next = document.documentElement.getAttribute('data-theme') === 'dark' ? 'light' : 'dark';
  applyTheme(next);
  try {
    localStorage.setItem(THEME_KEY, next);
  } catch (error) {
    // The choice then lasts until the page is closed.
  }
}

function setNextStep(text) {
  if (ui.nextStep) ui.nextStep.textContent = localizeKeys(text || '', shared.system);
}

function setWorkshopName(name) {
  const text = typeof name === 'string' ? name.trim() : '';
  if (ui.title) ui.title.textContent = text;
  document.title = text ? `${text} \u2013 BenchKeeper` : 'BenchKeeper';
}

// --- Polling ------------------------------------------------------------------------------------------------------

let pollTimer = null;
let polling = false;
let pollAgain = false;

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
    console.error('BenchKeeper poll failed', error);
  } finally {
    polling = false;
  }
  const again = pollAgain;
  pollAgain = false;
  clearTimeout(pollTimer);
  pollTimer = setTimeout(pollLoop, again ? 0 : ok ? POLL_MS : DOWN_POLL_MS);
}

async function pollOnce() {
  const result = await api('GET', `/api/overview?${overviewQuery({ route: shared.route, since: shared.lastEventId })}`);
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
  setNextStep(data.nextStep);
  setWorkshopName(data.settings ? data.settings.name : null);
  handleEvents(data.events || []);
  if (current && typeof current.update === 'function') await current.update(data);
  emit('overview', data);
  return true;
}

function handleEvents(events) {
  const openPack = shared.route.name === 'pack' ? shared.route.pack : null;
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

let current = null;

function disposeCurrent() {
  const view = current;
  current = null;
  if (view && typeof view.dispose === 'function') {
    try {
      view.dispose();
    } catch (error) {
      console.error('BenchKeeper view cleanup failed', error);
    }
  }
}

function navName(route) {
  if (route.name === 'pack') return route.pack.startsWith('PT') ? 'shelf' : 'tools';
  if (route.name === 'example') return 'dashboard';
  return route.name;
}

function updateNav(route) {
  if (!ui.nav) return;
  const active = navName(route);
  for (const link of ui.nav.querySelectorAll('a[data-route]')) {
    if (link.getAttribute('data-route') === active) link.setAttribute('aria-current', 'page');
    else link.removeAttribute('aria-current');
  }
}

function setMenu(open) {
  document.body.classList.toggle('menu-open', open);
  if (ui.menuButton) ui.menuButton.setAttribute('aria-expanded', open ? 'true' : 'false');
}

const MOUNTS = {
  dashboard: (route) => mountDashboard(route),
  tools: (route) => mountTools(route),
  shelf: (route) => mountShelf(route),
  log: (route) => mountLog(route),
  settings: (route) => mountSettings(route),
  pack: (route) => mountObject(route),
  example: (route) => mountObject(route),
};

export function applyRoute(byPerson) {
  const route = parseHash(location.hash);
  setMenu(false);
  if (current && sameRoute(route, shared.route)) return;
  disposeCurrent();
  shared.route = route;
  shared.view = null;
  shared.viewRevision = null;
  ui.content.replaceChildren();
  current = MOUNTS[route.name](route);
  updateNav(route);
  if (byPerson && current && current.heading) current.heading.focus({ preventScroll: true });
  emit('route', route);
  pollNow();
}

function pageHeading(text) {
  return el('h2', { text, attrs: { tabindex: '-1' }, class: 'page-heading' });
}

// --- Showing a copy of the text for Kiro (the fallback until the chat takes over) ------------------------------------

// ===== CHAT HOOK (task 16: workshop-chat.js) =======================================================================
// workshop-chat.js calls setKiroSender(fn). `fn({kind, pack, printer, material})` returns a promise of true when it
// sent the message to Kiro in the chat panel, or false to let the page copy the text instead. Until then, or while the
// chat is not available, Design it and Fix with Kiro copy the prepared text (the code just below).
let kiroSender = null;

export function setKiroSender(fn) {
  kiroSender = typeof fn === 'function' ? fn : null;
}

/** The words that say whether a Kiro button sends or copies; they follow the chat state (`buttons` of the chat poll). */
function kiroLine(kind) {
  return el('span', { class: 'small action-line', text: buttonLine(shared.chatButtons[kind]), attrs: { 'data-kiro-line': kind } });
}

/** workshop-chat.js calls this with the `buttons` of every chat state; the words on the page change at once. */
export function setChatButtons(buttons) {
  shared.chatButtons = buttonModes(buttons);
  if (!ui.main) return;
  for (const node of ui.main.querySelectorAll('[data-kiro-line]')) {
    const kind = node.getAttribute('data-kiro-line');
    node.textContent = buttonLine(shared.chatButtons[kind]);
  }
}
// ===================================================================================================================

/** The Copy_Helper's words, or the text to copy by hand when the clipboard refused, or the Plain_Message of a refusal. */
function showCopyHelp(host, text, copied, problem) {
  if (!host) return;
  const box = el('div', { class: 'copy-help' });
  if (problem) {
    box.append(el('p', { text: problem, attrs: { role: 'alert' } }));
    host.replaceChildren(box);
    return;
  }
  if (copied) {
    box.append(el('p', { text: localizeKeys(COPIED_TEXT, shared.system), attrs: { role: 'status' } }));
    host.replaceChildren(box);
    return;
  }
  box.append(el('p', { text: localizeKeys(BY_HAND_TEXT, shared.system), attrs: { role: 'status' } }));
  const area = el('textarea', { readOnly: true, rows: 4, value: text, attrs: { 'aria-label': 'Text to copy' } });
  box.append(area);
  host.replaceChildren(box);
  area.focus();
  area.select();
}

/** Design it and Fix with Kiro: hand the request to the chat when it is there, else copy the prepared message. */
async function askKiro({ kind, pack, printer, material, help }) {
  if (kiroSender) {
    try {
      if (await kiroSender({ kind, pack, printer, material })) return;
    } catch (error) {
      console.error('The chat could not send the message', error);
    }
  }
  const params = new URLSearchParams({ message: kind });
  if (printer) params.set('printer', printer);
  if (material) params.set('material', material);
  const result = await api('GET', `/api/packs/${pack}?${params.toString()}`);
  if (!result.ok || !result.data || typeof result.data.message !== 'string') {
    showCopyHelp(help, '', false, result.message || NO_ANSWER_TEXT);
    return;
  }
  const copied = await copyToClipboard(result.data.message);
  showCopyHelp(help, result.data.message, copied, null);
}

// --- Dialogs --------------------------------------------------------------------------------------------------------

/** A modal dialog. `d.body` is where the content goes, `d.close()` closes it, `d.onClose` runs once when it is gone. */
function openDialog(title) {
  const id = uid('dialog');
  const dialog = el('dialog', { class: 'dialog', attrs: { 'aria-labelledby': `${id}-title` } });
  const d = { dialog, body: el('div', { class: 'dialog-body' }), onClose: null, closed: false };
  dialog.append(el('h2', { id: `${id}-title`, text: title }), d.body);
  function finish() {
    if (d.closed) return;
    d.closed = true;
    dialog.remove();
    if (typeof d.onClose === 'function') d.onClose();
  }
  d.close = () => {
    if (typeof dialog.close === 'function' && dialog.open) dialog.close();
    else finish();
  };
  dialog.addEventListener('close', finish);
  document.body.append(dialog);
  if (typeof dialog.showModal === 'function') dialog.showModal();
  else dialog.setAttribute('open', '');
  return d;
}

// --- The Cost_Estimate (shared by the Object_View and the Reprint dialog) --------------------------------------------

/** The steps of a Cost_Estimate with their "how it was worked out" lines, every value labelled as an estimate. */
function costSteps(cost) {
  if (!cost) return null;
  if (cost.building) return waiting('Measuring the part\u2026');
  const steps = Array.isArray(cost.steps) ? cost.steps : [];
  if (!steps.length) return null;
  const list = el('ul', { class: 'cost-steps' });
  for (const step of steps) {
    const line = el(
      'li',
      { class: `cost-step ${stateClass(step.state)}` },
      el('span', { class: 'cost-name', text: `${step.label}: ` }),
      el('strong', { text: step.text }),
      el('span', { class: 'estimate-tag small', text: ` (${cost.label || 'estimate'})` }),
    );
    if (cost.quantity > 1 && step.totalText) line.append(el('span', { class: 'cost-total', text: ` Total for ${cost.quantity}: ${step.totalText}` }));
    if (step.how) line.append(el('p', { class: 'small cost-how', text: step.how }));
    list.append(line);
  }
  return list;
}

// --- The Dashboard --------------------------------------------------------------------------------------------------

function setupPanel(overview) {
  const setup = overview.setup || {};
  const items = setup.items || {};
  const list = el('ul', { class: 'setup-items' });
  for (const [key, label] of SETUP_ITEMS) {
    const done = Boolean(items[key]);
    list.append(
      el(
        'li',
        { class: 'setup-item' },
        el('span', { class: `mark ${done ? 'tick' : 'cross'}`, text: done ? TICK : CROSS, attrs: { role: 'img', 'aria-label': done ? 'Done' : 'Not done' } }),
        el('span', { text: label }),
      ),
    );
  }
  return el(
    'section',
    { class: 'panel setup-panel' },
    el('h3', { text: 'Finish the setup checklist' }),
    setup.message ? el('p', { text: setup.message, attrs: { role: 'status' } }) : null,
    list,
    plainRow(linkButton('Open the settings', '#/settings', { class: 'button primary' })),
  );
}

function recentTable(lines, wide) {
  const table = el('table', { class: 'data-table' });
  table.append(el('caption', { class: 'visually-hidden', text: 'Print log lines, newest first' }));
  const head = el('tr');
  const columns = ['Date', 'Part', 'Quantity', 'Reason', ...(wide ? ['Printer', 'Material'] : []), 'Cost to print (estimate)'];
  for (const name of columns) head.append(el('th', { scope: 'col', text: name }));
  table.append(el('thead', {}, head));
  const body = el('tbody');
  for (const line of lines) {
    const cost = line.costText ? line.costText : 'not set';
    const row = el(
      'tr',
      {},
      el('td', { text: line.date, attrs: { 'data-label': 'Date' } }),
      el('td', { text: line.name || line.part, attrs: { 'data-label': 'Part' } }),
      el('td', { text: String(line.quantity), attrs: { 'data-label': 'Quantity' } }),
      el('td', { text: line.reason, attrs: { 'data-label': 'Reason' } }),
    );
    if (wide) {
      row.append(
        el('td', { text: line.printer || '', attrs: { 'data-label': 'Printer' } }),
        el('td', { text: line.material || '', attrs: { 'data-label': 'Material' } }),
      );
    }
    row.append(el('td', { text: cost, attrs: { 'data-label': 'Cost to print (estimate)' } }));
    body.append(row);
  }
  table.append(body);
  return table;
}

function savingCard(saving) {
  if (!saving) return null;
  return el(
    'section',
    { class: 'panel saving' },
    el('h3', { text: `Saving in ${saving.month}` }),
    el('p', { class: 'saving-amount' }, el('strong', { text: saving.text }), el('span', { class: 'small', text: ` (${saving.label})` })),
    el('p', { class: 'small', text: saving.how }),
    el('p', { class: 'small', text: `Covers ${saving.covered} of ${saving.monthLines} ${saving.monthLines === 1 ? 'line' : 'lines'} of this month.` }),
    saving.leftOutText ? el('p', { class: 'small', text: saving.leftOutText }) : null,
    savingMissingNote(saving),
  );
}

/** "To work out the cost to print, set:" with one link to Settings per missing setting; null when none is missing. */
function savingMissingNote(saving) {
  const missing = savingMissing(saving);
  if (!missing.length) return null;
  const list = el('ul', { class: 'saving-missing' });
  for (const item of missing) list.append(el('li', {}, el('a', { href: item.link || '#/settings', text: item.text })));
  return el('div', { class: 'small saving-missing-note' }, el('p', { text: 'The cost to print cannot be worked out yet. Set these in Settings:' }), list);
}

const NO_NUMBER = '\u2013';

/**
 * The four numbers at the top of the Dashboard, from what the overview already holds: parts on the shelf, parts below
 * keep-on-hand, print log lines of this month, and this month's estimated saving. A number that cannot be read is a dash.
 */
export function summaryCards(overview) {
  const shelf = (overview && overview.shelf) || {};
  const saving = (overview && overview.dashboard && overview.dashboard.monthlySaving) || null;
  const readable = shelf.readable !== false;
  const whole = (value) => (readable && Number.isFinite(value) ? String(value) : NO_NUMBER);
  return [
    { key: 'shelf', icon: 'icon-shelf', value: whole(shelf.count), label: 'Items on the shelf' },
    { key: 'low', icon: 'icon-low', value: whole(shelf.belowStock), label: 'Items low on stock' },
    { key: 'prints', icon: 'icon-prints', value: saving && Number.isFinite(saving.monthLines) ? String(saving.monthLines) : NO_NUMBER, label: 'Prints logged this month' },
    { key: 'saved', icon: 'icon-saved', value: saving && saving.text ? saving.text : NO_NUMBER, label: saving && saving.month ? `Estimated saving in ${saving.month}` : 'Estimated saving this month' },
  ];
}

function summaryList(cards) {
  const list = el('ul', { class: 'summary-cards', attrs: { 'aria-label': 'Summary' } });
  for (const card of cards) {
    list.append(
      el(
        'li',
        { class: 'summary-card', attrs: { 'data-card': card.key } },
        el('span', { class: `summary-icon ${card.icon}`, attrs: { 'aria-hidden': 'true' } }),
        el('span', { class: 'summary-number', text: card.value }),
        el('span', { class: 'summary-label', text: card.label }),
      ),
    );
  }
  return list;
}

function mountDashboard(route) {
  const ctx = { route, sections: newSections(['cards', 'setup', 'messages', 'chooser', 'below', 'saving', 'tools', 'recent']), chooserOpen: false, heading: pageHeading('Dashboard') };
  const chooseExample = () => {
    ctx.chooserOpen = !ctx.chooserOpen;
    renderChooser(shared.overview);
  };
  const buttons = plainRow(
    button('Make a tool', () => {
      shared.intent = 'tool';
      location.hash = '#/tools';
    }, { class: 'primary' }),
    button('Add a spare part', () => {
      shared.intent = 'add';
      location.hash = '#/shelf';
    }),
    button('Open the example', chooseExample),
  );
  const s = ctx.sections;
  ui.content.append(ctx.heading, s.cards, s.setup, s.messages, buttons, s.chooser, s.below, s.saving, s.tools, s.recent);

  function renderChooser(overview) {
    const examples = overview && Array.isArray(overview.examples) ? overview.examples : [];
    setSection(ctx, 'chooser', [examples, ctx.chooserOpen], () => {
      if (!ctx.chooserOpen) return null;
      if (!examples.length) {
        return el('p', { class: 'panel', text: 'The two examples are not available in this copy of BenchKeeper.', attrs: { role: 'status' } });
      }
      const list = el('ul', { class: 'choices' });
      for (const example of examples) {
        const label = example.kind === 'part' ? 'spare part' : 'tool';
        list.append(
          el('li', {}, button(`Open ${example.title || example.name} (${label})`, () => {
            location.hash = routeHash({ name: 'example', example: example.name });
          })),
        );
      }
      return el('section', { class: 'panel' }, el('h3', { text: 'Which example?' }), list);
    });
  }

  function update(overview) {
    const dash = overview.dashboard || {};
    const setup = overview.setup || {};
    const cards = summaryCards(overview);
    setSection(ctx, 'cards', [cards], () => summaryList(cards));
    setSection(ctx, 'setup', [setup], () => (setup.finished ? null : setupPanel(overview)));
    setSection(ctx, 'messages', [dash.shelfMessage, dash.logMessage, dash.empty, dash.emptyText], () => [
      dash.shelfMessage ? el('p', { text: dash.shelfMessage, attrs: { role: 'status' } }) : null,
      dash.logMessage ? el('p', { text: dash.logMessage, attrs: { role: 'status' } }) : null,
      dash.empty ? el('p', { class: 'panel', text: dash.emptyText, attrs: { role: 'status' } }) : null,
    ]);
    renderChooser(overview);
    const below = Array.isArray(dash.belowStock) ? dash.belowStock : [];
    setSection(ctx, 'below', [below, dash.shelfMessage], () => {
      if (dash.shelfMessage) return null;
      const nodes = [el('h3', { text: 'Below keep-on-hand' })];
      if (!below.length) {
        nodes.push(el('p', { class: 'small', text: 'No spare part is below its keep-on-hand quantity.' }));
        return nodes;
      }
      const list = el('ul', { class: 'cards' });
      for (const item of below) {
        const card = el(
          'li',
          { class: 'card-item' },
          el('a', { class: 'card-title', href: routeHash({ name: 'pack', pack: item.pack }), text: item.name }),
          el('span', { class: 'small', text: item.machine || '' }),
          el('span', { text: `${item.inStock} in stock, keep ${item.keep}` }),
        );
        if (item.reprint) card.append(button('Reprint', () => openReprint(item.pack), { class: 'primary' }));
        else if (item.reason) card.append(el('span', { class: 'block-reason', text: item.reason }));
        list.append(card);
      }
      nodes.push(list);
      return nodes;
    });
    setSection(ctx, 'saving', [dash.monthlySaving], () => savingCard(dash.monthlySaving));
    const made = dash.toolsMade || { count: 0, newest: [] };
    setSection(ctx, 'tools', [made], () => {
      const nodes = [el('h3', { text: `Tools made: ${made.count}` })];
      if (made.newest && made.newest.length) {
        const list = el('ul', { class: 'links' });
        for (const tool of made.newest) {
          list.append(el('li', {}, el('a', { href: routeHash({ name: 'pack', pack: tool.pack }), text: tool.name })));
        }
        nodes.push(list);
      } else {
        nodes.push(el('p', { class: 'small', text: 'A tool counts as made when it passes every check and you have approved it.' }));
      }
      return nodes;
    });
    const lines = Array.isArray(dash.recentPrints) ? dash.recentPrints : [];
    setSection(ctx, 'recent', [lines], () => {
      const nodes = [el('h3', { text: 'Recent prints' })];
      if (!lines.length) nodes.push(el('p', { class: 'small', text: 'No spare part has been printed yet.' }));
      else nodes.push(recentTable(lines));
      return nodes;
    });
  }

  return { route, heading: ctx.heading, update };
}

// --- The Print log --------------------------------------------------------------------------------------------------

function mountLog(route) {
  const ctx = {
    route,
    sections: newSections(['body']),
    heading: pageHeading('Print log'),
    log: null,
    loadedRevision: null,
    loading: false,
    destroyed: false,
  };
  ui.content.append(ctx.heading, ctx.sections.body);

  function render() {
    const log = ctx.log;
    setSection(ctx, 'body', [log], () => {
      if (!log) return el('p', { class: 'small', text: 'Loading the print log\u2026' });
      if (log.readable === false) return el('p', { text: log.message || NO_ANSWER_TEXT, attrs: { role: 'status' } });
      const lines = Array.isArray(log.lines) ? log.lines : [];
      if (!lines.length) return el('p', { text: 'Nothing has been printed yet. Each reprint you confirm with Printed is written here.' });
      return [
        el('p', { class: 'small', text: 'The newest lines first. The whole log is the file print_log.csv in BenchKeeper folder: open it in a spreadsheet.' }),
        log.note ? el('p', { class: 'small', text: log.note, attrs: { role: 'status' } }) : null,
        recentTable(lines, true),
      ];
    });
  }

  async function load() {
    if (ctx.loading || ctx.destroyed) return;
    ctx.loading = true;
    try {
      const revision = shared.revision;
      const result = await api('GET', '/api/printlog');
      if (ctx.destroyed) return;
      if (result.ok && result.data) {
        ctx.loadedRevision = revision;
        ctx.log = result.data;
      } else if (!result.down) {
        ctx.loadedRevision = revision;
        ctx.log = { readable: false, message: result.message, lines: [] };
      } else return;
      render();
    } finally {
      ctx.loading = false;
    }
  }

  function update(overview) {
    // The log is read again whenever something changed (the revision rises).
    if (ctx.loadedRevision !== overview.revision) return load();
    return undefined;
  }

  render();
  return {
    route,
    heading: ctx.heading,
    update,
    dispose() {
      ctx.destroyed = true;
    },
  };
}

// --- Tools: the list and Make a tool ----------------------------------------------------------------------------------

function toolCard(tool) {
  const card = el(
    'a',
    { class: 'card', href: routeHash({ name: 'pack', pack: tool.pack }) },
    el('span', { class: 'card-title', text: tool.name }),
    el('span', { class: 'card-folder', text: tool.pack }),
    el('span', { class: 'small', text: tool.jobType }),
    el('span', { class: `card-state ${stateClass(tool.state)}`, text: tool.stateText }),
  );
  if (tool.approved) card.append(el('span', { class: 'card-approved', text: tool.approvalText || 'Approved' }));
  return el('li', {}, card);
}

function fillOptions(select, options, wanted) {
  const keep = wanted !== undefined ? wanted : select.value;
  select.replaceChildren(...options.map(([value, text]) => el('option', { value, text })));
  if (options.some(([value]) => value === keep)) select.value = keep;
}

function mountTools(route) {
  const ctx = { route, sections: newSections(['list']), heading: pageHeading('Tools'), catalogue: [], listSig: null };
  const f = {};
  f.name = makeField({ label: 'Name of the tool', props: { maxLength: 80, autocomplete: 'off' } });
  f.jobType = makeField({ label: 'What kind of job is it for?', tag: 'select', options: JOB_TYPES.map((t) => [t, t]), value: JOB_TYPES[0] });
  f.description = makeField({ label: 'Describe the job (up to 500 characters)', tag: 'textarea', props: { maxLength: 500, rows: 3 } });
  f.length = makeField({ label: 'Length (mm)', type: 'number', props: { min: 0.1, max: 1000, step: 'any' } });
  f.width = makeField({ label: 'Width (mm)', type: 'number', props: { min: 0.1, max: 1000, step: 'any' } });
  f.height = makeField({ label: 'Height (mm)', type: 'number', props: { min: 0.1, max: 1000, step: 'any' } });
  f.diameter = makeField({ label: 'Diameter (mm)', type: 'number', props: { min: 0.1, max: 1000, step: 'any' } });
  f.cylinderHeight = makeField({ label: 'Height (mm)', type: 'number', props: { min: 0.1, max: 1000, step: 'any' } });
  f.catalogue = makeField({ label: 'Component', tag: 'select', options: [['', 'Loading the list\u2026']] });
  f.count = makeField({ label: 'How many it holds at once (1 to 500)', type: 'number', value: 1, props: { min: 1, max: 500, step: 1 } });
  f.reachable = makeField({
    label: 'What must stay reachable? (up to 500 characters)',
    tag: 'textarea',
    props: { maxLength: 500, rows: 3 },
    help: 'For example: the centre of the top face for a 6 mm drill.',
  });
  f.clearance = makeField({
    label: 'Clearance on every side (0.0 to 5.0 mm)',
    type: 'number',
    value: CLEARANCE_DEFAULT,
    props: { min: 0, max: 5, step: 'any' },
  });
  f.printer = makeField({ label: 'Printer', tag: 'select', options: [['', 'No printer saved']] });
  f.material = makeField({ label: 'Material', tag: 'select', options: [['', 'No material saved']] });
  f.shape = { setError() {} };

  const shapeName = uid('shape');
  const radios = {};
  const radio = (value, text) => {
    const input = el('input', { type: 'radio', name: shapeName, value, checked: value === 'box' });
    radios[value] = input;
    return el('label', { class: 'choice' }, input, el('span', { text }));
  };
  const shapeError = el('p', { class: 'field-error', attrs: { role: 'alert' } });
  const boxFields = el('div', { class: 'fields' }, f.length.node, f.width.node, f.height.node);
  const cylinderFields = el('div', { class: 'fields' }, f.diameter.node, f.cylinderHeight.node);
  const catalogueFields = el('div', { class: 'fields' }, f.catalogue.node);
  const catalogueNote = el('p', { class: 'small' });
  const workpiece = el(
    'fieldset',
    { class: 'fieldset' },
    el('legend', { text: 'What does the tool hold or guide?' }),
    radio('box', 'A box (length, width, height)'),
    radio('cylinder', 'A cylinder (diameter and height)'),
    radio('catalogue', 'A component from the list'),
    boxFields,
    cylinderFields,
    catalogueFields,
    catalogueNote,
    shapeError,
  );
  const shape = () => (Object.keys(radios).find((key) => radios[key].checked) || 'box');
  const syncShape = () => {
    const now = shape();
    boxFields.hidden = now !== 'box';
    cylinderFields.hidden = now !== 'cylinder';
    catalogueFields.hidden = now !== 'catalogue';
    catalogueNote.hidden = now !== 'catalogue';
  };
  for (const input of Object.values(radios)) input.addEventListener('change', syncShape);
  syncShape();
  const syncJob = () => {
    f.description.node.hidden = f.jobType.input.value !== SOMETHING_ELSE;
  };
  f.jobType.input.addEventListener('change', syncJob);
  syncJob();
  const syncCatalogue = () => {
    const entry = ctx.catalogue.find((e) => e.id === f.catalogue.input.value);
    catalogueNote.textContent = entry ? `Size: ${catalogueSizeText(entry)}. Source: ${entry.source}` : '';
  };
  f.catalogue.input.addEventListener('change', syncCatalogue);

  const status = formStatus();
  const noPrinter = el('p', { class: 'panel', attrs: { role: 'status' } }, 'Add a printer and a material in the ', el('a', { href: '#/settings', text: 'settings' }), ' first.');
  const submit = button('Make the tool', () => make(), { class: 'primary' });
  const form = el(
    'form',
    { class: 'panel form', attrs: { novalidate: 'novalidate', 'aria-label': 'Make a tool' }, on: { submit: (event) => { event.preventDefault(); make(); } } },
    el('h3', { text: 'Make a tool' }),
    noPrinter,
    f.name.node,
    f.jobType.node,
    f.description.node,
    workpiece,
    f.count.node,
    f.reachable.node,
    f.clearance.node,
    f.printer.node,
    f.material.node,
    plainRow(submit),
    status,
  );
  ui.content.append(ctx.heading, ctx.sections.list, form);

  function values() {
    return {
      name: f.name.input.value,
      jobType: f.jobType.input.value,
      description: f.description.input.value,
      shape: shape(),
      length: f.length.input.value,
      width: f.width.input.value,
      height: f.height.input.value,
      diameter: f.diameter.input.value,
      cylinderHeight: f.cylinderHeight.input.value,
      catalogueId: f.catalogue.input.value,
      count: f.count.input.value,
      reachable: f.reachable.input.value,
      clearance: f.clearance.input.value,
      printer: f.printer.input.value,
      material: f.material.input.value,
    };
  }

  async function make() {
    clearErrors(f);
    shapeError.textContent = '';
    status.textContent = '';
    const given = values();
    const problem = toolProblem(given);
    if (problem) {
      const target = f[problem.field];
      if (problem.field === 'shape' || !target) shapeError.textContent = problem.message;
      else {
        target.setError(problem.message);
        target.input.focus();
      }
      status.textContent = problem.message;
      return;
    }
    submit.disabled = true;
    status.textContent = 'Making the tool\u2026';
    const result = await api('POST', '/api/tools', toolBody(given));
    submit.disabled = false;
    if (result.ok && result.data && result.data.pack) {
      status.textContent = '';
      location.hash = routeHash({ name: 'pack', pack: result.data.pack });
      pollNow();
      return;
    }
    status.textContent = result.message;
  }

  api('GET', '/api/catalogue').then((result) => {
    const entries = result.ok && result.data && Array.isArray(result.data.entries) ? result.data.entries : null;
    if (entries === null) {
      fillOptions(f.catalogue.input, [['', 'The list could not be read']], '');
      return;
    }
    ctx.catalogue = entries;
    fillOptions(
      f.catalogue.input,
      [['', entries.length ? 'Choose a component' : 'The list is empty'], ...entries.map((e) => [e.id, `${e.label} (${e.id})`])],
      '',
    );
    syncCatalogue();
  });

  function update(overview) {
    const tools = Array.isArray(overview.tools) ? overview.tools : [];
    setSection(ctx, 'list', [tools], () => {
      if (!tools.length) return [el('h3', { text: 'Your tools' }), el('p', { text: 'No tools yet. Fill in the form below to make one.' })];
      const list = el('ul', { class: 'cards' });
      for (const tool of tools) list.append(toolCard(tool));
      return [el('h3', { text: 'Your tools' }), list];
    });
    const settings = overview.settings || {};
    const printers = Array.isArray(settings.printers) ? settings.printers : [];
    const materials = Array.isArray(settings.materials) ? settings.materials : [];
    const sig = JSON.stringify([printers.map((p) => [p.id, p.name]), materials.map((m) => [m.id, m.name])]);
    if (sig !== ctx.listSig) {
      ctx.listSig = sig;
      fillOptions(f.printer.input, printers.length ? printers.map((p) => [p.id, p.name]) : [['', 'No printer saved']]);
      fillOptions(f.material.input, materials.length ? materials.map((m) => [m.id, m.name]) : [['', 'No material saved']]);
    }
    const ready = printers.length > 0 && materials.length > 0;
    noPrinter.hidden = ready;
    submit.disabled = !ready;
  }

  if (shared.intent === 'tool') {
    shared.intent = null;
    setTimeout(() => f.name.input.focus(), 0);
  }
  return { route, heading: ctx.heading, update };
}

// --- The Parts shelf --------------------------------------------------------------------------------------------------

/**
 * The Add a spare part form (Requirements 8.2, 8.3). options: prefill {name, machine, keep, inStock, costToBuy},
 * fromTool (a Tool_Pack name), existingPack (a Part_Pack folder with no entry: no new folder), example (an Example_Pack
 * name: Make my own copy), submitText, onDone(pack).
 */
function buildAddForm(options) {
  const given = options || {};
  const prefill = given.prefill || {};
  const f = {};
  f.name = makeField({ label: 'Name of the part (1 to 80 characters)', value: prefill.name || '', props: { maxLength: 80, autocomplete: 'off' } });
  f.machine = makeField({ label: 'Machine or place it is used (up to 120 characters)', value: prefill.machine || '', props: { maxLength: 120, autocomplete: 'off' } });
  f.keep = makeField({ label: 'Keep on hand (0 to 10,000)', type: 'number', value: prefill.keep == null ? '' : prefill.keep, props: { min: 0, max: 10000, step: 1 } });
  f.inStock = makeField({ label: 'In stock (0 to 10,000)', type: 'number', value: prefill.inStock == null ? '' : prefill.inStock, props: { min: 0, max: 10000, step: 1 } });
  f.costToBuy = makeField({
    label: 'Cost to buy one (0 or more, or leave empty)',
    type: 'number',
    value: prefill.costToBuy == null ? '' : prefill.costToBuy,
    props: { min: 0, step: 'any' },
  });
  f.photo = makeField({ label: 'Photo (optional: JPEG, PNG or WebP, up to 10 MB)', type: 'file', props: { accept: PHOTO_TYPES.join(',') } });
  const safetyName = uid('safety');
  const yes = el('input', { type: 'radio', name: safetyName, value: 'yes', checked: false });
  const no = el('input', { type: 'radio', name: safetyName, value: 'no', checked: false });
  const safetyError = el('p', { class: 'field-error', attrs: { role: 'alert' } });
  f.safety = {
    setError(text) {
      safetyError.textContent = text || '';
    },
    input: yes,
  };
  const safety = el(
    'fieldset',
    { class: 'fieldset' },
    el('legend', { text: 'Is this part safety-critical?' }),
    el('p', { class: 'small', text: `Answer yes if it is used with ${SAFETY_CATEGORIES}. A safety-critical part is never printed from BenchKeeper: you use the official replacement part.` }),
    el('label', { class: 'choice' }, yes, el('span', { text: 'Yes, it is safety-critical' })),
    el('label', { class: 'choice' }, no, el('span', { text: 'No, it is not safety-critical' })),
    safetyError,
  );
  const status = formStatus();
  const submit = button(given.submitText || 'Add the spare part', () => send(), { class: 'primary' });
  const node = el(
    'form',
    { class: 'form', attrs: { novalidate: 'novalidate' }, on: { submit: (event) => { event.preventDefault(); send(); } } },
    f.name.node,
    f.machine.node,
    f.keep.node,
    f.inStock.node,
    f.costToBuy.node,
    safety,
    f.photo.node,
    plainRow(submit),
    status,
  );

  async function send() {
    clearErrors(f);
    status.textContent = '';
    const answer = yes.checked ? 'yes' : no.checked ? 'no' : '';
    const values = {
      name: f.name.input.value,
      machine: f.machine.input.value,
      keep: f.keep.input.value,
      inStock: f.inStock.input.value,
      costToBuy: f.costToBuy.input.value,
      safety: answer,
    };
    const problem = shelfProblem(values);
    if (problem) {
      const target = f[problem.field];
      target.setError(problem.message);
      status.textContent = problem.message;
      target.input.focus();
      return;
    }
    const file = f.photo.input.files && f.photo.input.files[0] ? f.photo.input.files[0] : null;
    const photoProblem = file ? photoProblemOf(file) : null;
    if (photoProblem) {
      f.photo.setError(photoProblem);
      status.textContent = photoProblem;
      return;
    }
    const body = shelfBody(values);
    let path = '/api/shelf';
    if (given.fromTool) body.fromTool = given.fromTool;
    if (given.existingPack) body.existingPack = given.existingPack;
    if (given.example) path = `/api/examples/${given.example}/copy`;
    submit.disabled = true;
    status.textContent = 'Saving\u2026';
    const result = await api('POST', path, body);
    if (!result.ok || !result.data || !result.data.pack) {
      submit.disabled = false;
      status.textContent = result.message || NO_ANSWER_TEXT;
      return;
    }
    const pack = result.data.pack;
    if (file) {
      const uploaded = await apiUpload(`/api/shelf/${pack}/photo`, file);
      if (!uploaded.ok) showNotice(`The part was saved, but its photo was not. ${uploaded.message}`);
    }
    submit.disabled = false;
    status.textContent = '';
    pollNow();
    if (typeof given.onDone === 'function') given.onDone(pack);
  }

  return { node, focus: () => f.name.input.focus() };
}

export function photoProblemOf(file) {
  if (!PHOTO_TYPES.includes(file.type) || file.size > MAX_PHOTO_BYTES || file.size < 1) {
    return 'Use a JPEG, PNG or WebP photo of at most 10 MB.';
  }
  return null;
}

/** Save as a spare part (Requirement 8.6) and Make my own copy of the spare-part example (21.12): the form in a dialog. */
function openAddDialog(title, options) {
  const d = openDialog(title);
  const form = buildAddForm({
    ...options,
    onDone: (pack) => {
      d.close();
      if (options && typeof options.onDone === 'function') options.onDone(pack);
      else location.hash = routeHash({ name: 'pack', pack });
    },
  });
  d.body.append(form.node, plainRow(button('Cancel', () => d.close())));
  form.focus();
  return d;
}

const SHELF_COLUMNS = [
  ['Part', ''],
  ['Used on', ''],
  ['In stock', 'num'],
  ['Keep on hand', 'num'],
  ['Cost to buy', 'num'],
  ['Status', ''],
];

/** The entries whose name contains the typed text (any case, spaces at either end ignored); all of them when it is empty. */
export function filterShelf(entries, text) {
  const wanted = String(text || '').trim().toLowerCase();
  const list = Array.isArray(entries) ? entries : [];
  return wanted ? list.filter((entry) => String(entry.name || '').toLowerCase().includes(wanted)) : list;
}

/** "N of M items": how many parts the search shows out of all on the shelf. */
export function shelfCountText(shown, total) {
  return `${shown} of ${total} ${total === 1 ? 'item' : 'items'}`;
}

function entrySignature(entry, mode) {
  return JSON.stringify([entry, mode]);
}

function mountShelf(route) {
  const ctx = {
    route,
    sections: newSections(['message', 'list']),
    heading: pageHeading('Parts shelf'),
    entries: [],
    readable: true,
    message: null,
    modes: {},
    items: new Map(),
    loadedRevision: null,
    loading: false,
    destroyed: false,
    addOpen: false,
  };
  const addHost = el('section', { class: 'panel' });
  addHost.hidden = true;
  const toggleAdd = button('Add a spare part', () => setAdd(!ctx.addOpen), { class: 'primary' });
  // The shelf is one table: a header, then one tbody per part (its row, and a second row for its buttons or its form).
  const tableId = uid('shelf-table');
  const listHost = el('table', { class: 'data-table shelf-table', id: tableId });
  const tableHead = el(
    'thead',
    {},
    el('tr', {}, ...SHELF_COLUMNS.map(([name, kind]) => el('th', { scope: 'col', class: kind, text: name }))),
  );
  const searchId = uid('shelf-search');
  const search = el('input', {
    type: 'text',
    id: searchId,
    autocomplete: 'off',
    maxLength: 80,
    attrs: { 'aria-controls': tableId },
    on: {
      input: () => applyFilter(),
      keydown: (event) => {
        if (event.key === 'Escape' && search.value) {
          event.preventDefault();
          clearSearch();
        }
      },
    },
  });
  const clearButton = button('Clear search', () => clearSearch());
  clearButton.hidden = true;
  const countLine = el('p', { class: 'small shelf-count', attrs: { role: 'status', 'aria-live': 'polite' } });
  const noMatch = el('p', { class: 'small', text: 'No spare part has a name like that. Clear the search to see them all.' });
  noMatch.hidden = true;
  const toolsHost = el(
    'div',
    { class: 'shelf-tools' },
    el('label', { htmlFor: searchId, text: 'Search the shelf by name' }),
    el('div', { class: 'row search-row' }, search, clearButton),
    countLine,
    noMatch,
  );
  toolsHost.hidden = true;
  listHost.hidden = true;
  const tableFixed = [el('caption', { class: 'visually-hidden', text: 'Spare parts on the shelf' }), tableHead];
  listHost.append(...tableFixed);
  ctx.sections.list.append(toolsHost, listHost);
  const emptyNote = el('p', { text: 'No spare parts yet. Click Add a spare part.' });
  ctx.sections.list.append(emptyNote);
  ui.content.append(ctx.heading, ctx.sections.message, plainRow(toggleAdd), addHost, ctx.sections.list);

  function setAdd(open) {
    ctx.addOpen = open;
    addHost.hidden = !open;
    toggleAdd.textContent = open ? 'Close the form' : 'Add a spare part';
    if (open) {
      const form = buildAddForm({
        onDone: () => {
          setAdd(false);
          showNotice('The spare part was added.');
          load();
        },
      });
      addHost.replaceChildren(el('h3', { text: 'Add a spare part' }), form.node);
      form.focus();
    } else addHost.replaceChildren();
  }

  function settingsDefaults() {
    const settings = (shared.overview && shared.overview.settings) || {};
    const printer = Array.isArray(settings.printers) && settings.printers.length ? settings.printers[0] : null;
    const material = Array.isArray(settings.materials) && settings.materials.length ? settings.materials[0] : null;
    return { printer: printer ? printer.id : null, material: material ? material.id : null };
  }

  async function act(path, body, okText) {
    const result = await api('POST', path, body);
    if (!result.ok) showNotice(result.message);
    else if (okText) showNotice(okText);
    await load();
    return result;
  }

  function entryNode(entry) {
    const mode = ctx.modes[entry.pack] || 'view';
    const defaults = settingsDefaults();
    const hasPrinter = Boolean(defaults.printer);
    const help = el('div', { class: 'help-host' });
    const status = formStatus();
    const tbody = el('tbody', { class: 'shelf-entry' });
    const li = el('td', { class: 'detail-cell', attrs: { colspan: SHELF_COLUMNS.length } });
    const nameBox = el('div', { class: 'name-box' });
    if (entry.photo) nameBox.append(el('img', { class: 'photo photo-thumb', src: `/api/photos/${entry.photo}`, alt: `Photo of ${entry.name}`, width: 48, height: 48 }));
    nameBox.append(el('a', { class: 'card-title', href: routeHash({ name: 'pack', pack: entry.pack }), text: entry.name }));
    const statusCell = el('td', { attrs: { 'data-label': 'Status' } });
    if (entry.belowStock) statusCell.append(el('span', { class: 'badge-low', text: 'Low stock' }));
    statusCell.append(el('span', { class: `card-state ${stateClass(entry.state)}`, text: entry.stateText }));
    if (entry.safetyCritical) statusCell.append(el('span', { class: 'safety-flag', text: entry.safetyText || 'Safety-critical' }));
    tbody.append(
      el(
        'tr',
        {},
        el('td', { class: 'name-cell', attrs: { 'data-label': 'Part' } }, nameBox),
        el('td', { text: entry.machine || 'No machine or place given', attrs: { 'data-label': 'Used on' } }),
        el('td', { class: 'num', text: String(entry.inStock), attrs: { 'data-label': 'In stock' } }),
        el('td', { class: 'num', text: String(entry.keep), attrs: { 'data-label': 'Keep on hand' } }),
        el('td', { class: 'num', text: entry.costToBuy == null ? 'not set' : String(entry.costToBuy), attrs: { 'data-label': 'Cost to buy' } }),
        statusCell,
      ),
      el('tr', { class: 'detail-row' }, li),
    );
    if (mode === 'edit') {
      li.append(editForm(entry));
      return tbody;
    }
    if (mode === 'delete') {
      li.append(
        el('p', { text: `Delete ${entry.name} from the Parts shelf? Its folder and its print log lines stay.`, attrs: { role: 'alert' } }),
        plainRow(
          button('Delete it', async () => {
            await act(`/api/shelf/${entry.pack}/delete`, { confirm: true }, 'The part was removed from the Parts shelf.');
            delete ctx.modes[entry.pack];
            renderList();
          }, { class: 'danger' }),
          button('Keep it', () => setMode(entry.pack, 'view')),
        ),
      );
      return tbody;
    }
    if (mode === 'clear') {
      const typed = makeField({ label: `Type the part's name (${entry.name}) to confirm`, props: { autocomplete: 'off' } });
      li.append(
        typed.node,
        plainRow(
          button('Clear the safety flag', async () => {
            const result = await api('POST', `/api/shelf/${entry.pack}/safety`, { safetyCritical: false, confirm: typed.input.value });
            if (!result.ok) {
              typed.setError(result.message);
              typed.input.focus();
              return;
            }
            showNotice('The safety-critical flag was cleared.');
            setMode(entry.pack, 'view');
            await load();
          }, { class: 'danger' }),
          button('Keep the flag', () => setMode(entry.pack, 'view')),
        ),
      );
      return tbody;
    }
    const plan = shelfRowPlan(entry, hasPrinter);
    const row = el('div', { class: 'row' });
    if (plan.primary === 'replacement') row.append(el('strong', { class: 'replacement', text: REPLACEMENT_TEXT }));
    else if (plan.primary === 'reprint') row.append(button('Reprint', () => openReprint(entry.pack), { class: 'primary' }));
    else if (plan.primary === 'design') {
      row.append(button('Design it', () => askKiro({ kind: 'design_part', pack: entry.pack, printer: defaults.printer, material: defaults.material, help }), { class: 'primary' }));
      row.append(kiroLine('design'));
    }
    row.append(button('Take one from stock', () => act(`/api/shelf/${entry.pack}/take`, {}), { disabled: !plan.canTake }));
    row.append(button('Edit', () => setMode(entry.pack, 'edit')));
    // The less used actions wait in "More" so the row stays short.
    const more = el('details', { class: 'more-menu' }, el('summary', { text: 'More' }));
    const moreItems = el('div', { class: 'more-items' });
    moreItems.append(button('Open', () => { location.hash = routeHash({ name: 'pack', pack: entry.pack }); }));
    if (entry.safetyCritical) moreItems.append(button('Clear the safety flag\u2026', () => setMode(entry.pack, 'clear')));
    else moreItems.append(button('Mark as safety-critical', () => act(`/api/shelf/${entry.pack}/safety`, { safetyCritical: true }, 'Marked as safety-critical.')));
    moreItems.append(button('Delete\u2026', () => setMode(entry.pack, 'delete'), { class: 'danger' }));
    moreItems.append(photoControl(entry, status));
    more.append(moreItems);
    row.append(more);
    li.append(row, help, status);
    return tbody;
  }

  function photoControl(entry, status) {
    // The real file input stays (hidden) so keyboards and screen readers keep working; its label looks like a button.
    const input = el('input', { type: 'file', id: uid('photo'), accept: PHOTO_TYPES.join(','), class: 'file-input' });
    const label = el('label', { htmlFor: input.id, class: 'button file-button', text: entry.photo ? 'Replace the photo' : 'Add a photo' });
    const chosen = el('span', { class: 'small file-name', text: 'No photo chosen' });
    input.addEventListener('change', () => {
      chosen.textContent = input.files && input.files[0] ? input.files[0].name : 'No photo chosen';
    });
    const send = button('Upload the photo', async () => {
      const file = input.files && input.files[0] ? input.files[0] : null;
      if (!file) {
        status.textContent = 'Choose a photo first.';
        return;
      }
      const problem = photoProblemOf(file);
      if (problem) {
        status.textContent = problem;
        return;
      }
      status.textContent = 'Uploading\u2026';
      const result = await apiUpload(`/api/shelf/${entry.pack}/photo`, file);
      status.textContent = result.ok ? '' : result.message;
      if (result.ok) await load();
    });
    return el('div', { class: 'photo-control' }, input, label, chosen, send);
  }

  function editForm(entry) {
    const f = {};
    f.name = makeField({ label: 'Name', value: entry.name, props: { maxLength: 80 } });
    f.machine = makeField({ label: 'Machine or place', value: entry.machine, props: { maxLength: 120 } });
    f.keep = makeField({ label: 'Keep on hand (0 to 10,000)', type: 'number', value: entry.keep, props: { min: 0, max: 10000, step: 1 } });
    f.inStock = makeField({ label: 'In stock (0 to 10,000)', type: 'number', value: entry.inStock, props: { min: 0, max: 10000, step: 1 } });
    f.costToBuy = makeField({ label: 'Cost to buy (empty for not set)', type: 'number', value: entry.costToBuy == null ? '' : entry.costToBuy, props: { min: 0, step: 'any' } });
    const status = formStatus();
    const save = async () => {
      clearErrors(f);
      const values = { name: f.name.input.value, machine: f.machine.input.value, keep: f.keep.input.value, inStock: f.inStock.input.value, costToBuy: f.costToBuy.input.value };
      const problem = shelfProblem(values, { needSafety: false });
      if (problem) {
        f[problem.field].setError(problem.message);
        f[problem.field].input.focus();
        return;
      }
      const result = await api('POST', `/api/shelf/${entry.pack}`, shelfBody(values, { withSafety: false }));
      if (!result.ok) {
        status.textContent = result.message;
        return;
      }
      setMode(entry.pack, 'view');
      await load();
    };
    return el(
      'form',
      { class: 'form', attrs: { novalidate: 'novalidate' }, on: { submit: (event) => { event.preventDefault(); save(); } } },
      f.name.node,
      f.machine.node,
      f.keep.node,
      f.inStock.node,
      f.costToBuy.node,
      plainRow(button('Save the changes', save, { class: 'primary' }), button('Cancel', () => setMode(entry.pack, 'view'))),
      status,
    );
  }

  function setMode(pack, mode) {
    if (mode === 'view') delete ctx.modes[pack];
    else ctx.modes[pack] = mode;
    renderList();
  }

  function renderList() {
    const seen = new Set();
    const nodes = [];
    for (const entry of ctx.entries) {
      seen.add(entry.pack);
      const mode = ctx.modes[entry.pack] || 'view';
      const sig = entrySignature(entry, mode);
      let item = ctx.items.get(entry.pack);
      // An entry being edited keeps its form (and what was typed) while the data underneath changes.
      const keepForm = item && item.mode === mode && mode !== 'view';
      if (!item || (item.sig !== sig && !keepForm)) {
        item = { node: entryNode(entry), sig, mode };
        ctx.items.set(entry.pack, item);
      }
      nodes.push(item.node);
    }
    for (const pack of [...ctx.items.keys()]) if (!seen.has(pack)) ctx.items.delete(pack);
    listHost.replaceChildren(...tableFixed, ...nodes);
    listHost.hidden = nodes.length === 0;
    toolsHost.hidden = nodes.length === 0;
    emptyNote.hidden = nodes.length > 0 || !ctx.readable;
    applyFilter();
  }

  /** Hide the rows whose name does not contain what was typed; say how many of the parts are shown. */
  function applyFilter() {
    const shown = filterShelf(ctx.entries, search.value);
    const total = ctx.entries.length;
    let position = 0;
    for (const entry of ctx.entries) {
      const item = ctx.items.get(entry.pack);
      if (!item) continue;
      const visible = shown.includes(entry);
      item.node.hidden = !visible;
      item.node.classList.toggle('alt', visible && position % 2 === 1);
      if (visible) position += 1;
    }
    countLine.textContent = shelfCountText(shown.length, total);
    clearButton.hidden = search.value === '';
    noMatch.hidden = !(total > 0 && shown.length === 0);
  }

  function clearSearch() {
    search.value = '';
    applyFilter();
    search.focus();
  }

  async function load() {
    if (ctx.loading || ctx.destroyed) return;
    ctx.loading = true;
    try {
      const revision = shared.revision;
      const result = await api('GET', '/api/shelf');
      if (ctx.destroyed) return;
      if (result.ok && result.data) {
        ctx.loadedRevision = revision;
        ctx.readable = result.data.readable !== false;
        ctx.message = result.data.message || null;
        ctx.entries = Array.isArray(result.data.entries) ? result.data.entries : [];
      } else if (!result.down) {
        ctx.readable = false;
        ctx.message = result.message;
        ctx.entries = [];
      } else return;
      setSection(ctx, 'message', [ctx.message, ctx.readable], () => (ctx.message ? el('p', { class: 'panel', text: ctx.message, attrs: { role: 'status' } }) : null));
      renderList();
    } finally {
      ctx.loading = false;
    }
  }

  function update(overview) {
    // The entries are read again whenever something changed (the revision rises), and after each action.
    if (ctx.loadedRevision !== overview.revision) return load();
    return undefined;
  }

  if (shared.intent === 'add') {
    shared.intent = null;
    setAdd(true);
  }
  return {
    route,
    heading: ctx.heading,
    update,
    dispose() {
      ctx.destroyed = true;
    },
  };
}

// --- Reprint ------------------------------------------------------------------------------------------------------------

/** Click Reprint: read the Pack's offers, then ask for the quantity, Reason, printer and material (Requirement 13.1). */
async function openReprint(pack) {
  const result = await api('GET', packApiPath(pack, 'view', null));
  if (!result.ok || !result.data) {
    showNotice(result.message || NO_ANSWER_TEXT);
    return;
  }
  const view = result.data;
  if (view.old || !view.offers || !view.offers.reprint || !view.reprint) {
    showNotice(printBlockText(view));
    return;
  }
  buildReprintDialog(pack, view);
}

function buildReprintDialog(pack, view) {
  const info = view.reprint;
  const d = openDialog(`Reprint ${view.title || pack}`);
  const room = Math.min(500, Number(info.maxQuantity) || 0);
  if (room < 1) {
    d.body.append(
      el('p', { text: `The shelf already holds the most it can (${info.inStock} in stock), so there is nothing to add.` }),
      plainRow(button('Close', () => d.close())),
    );
    return;
  }
  const cost = view.cost || {};
  const f = {};
  f.quantity = makeField({
    label: `Quantity (1 to ${room})`,
    type: 'number',
    value: Math.min(Math.max(1, Number(info.defaultQuantity) || 1), room),
    props: { min: 1, max: room, step: 1 },
    help: `${info.inStock} in stock now.`,
  });
  f.reason = makeField({ label: 'Reason', tag: 'select', options: (info.reasons || []).map((r) => [r, r]) });
  f.printer = makeField({ label: 'Printer', tag: 'select', options: (cost.printers || []).map((p) => [p.id, p.name]) });
  f.material = makeField({ label: 'Material', tag: 'select', options: (cost.materials || []).map((m) => [m.id, m.name]) });
  if (cost.printer) f.printer.input.value = cost.printer;
  if (cost.material) f.material.input.value = cost.material;
  const slicers = Array.isArray(view.slicers) ? view.slicers : [];
  const slicerOptions = slicers.length ? slicers.map((s) => [s.id, `Open in ${s.name}`]) : [['', 'Download the STL']];
  f.slicer = makeField({ label: 'What to do with the file', tag: 'select', options: slicerOptions });
  const saved = chooseSlicer(slicers, shared.slicer);
  if (saved) f.slicer.input.value = saved;
  f.slicer.input.addEventListener('change', () => {
    shared.slicer = f.slicer.input.value || null;
  });
  const costHost = el('div', { class: 'cost-host' });
  const status = formStatus();
  const stage = el('div', { class: 'reprint-stage' });
  let pending = null;
  let finished = false;
  let sequence = 0;
  let timer = null;

  function showCost(next) {
    costHost.replaceChildren(el('h3', { text: 'Cost estimate' }), costSteps(next) || el('p', { class: 'small', text: 'Add a printer and a material in the settings to see the cost.' }));
  }
  showCost(cost);

  async function refreshCost() {
    const quantity = parseWhole(f.quantity.input.value);
    if (!inRange(quantity, 1, room)) return;
    sequence += 1;
    const mine = sequence;
    const path = viewPath({ pack }, { printer: f.printer.input.value, material: f.material.input.value, quantity });
    const answer = await api('GET', path);
    if (mine !== sequence || d.closed) return;
    if (answer.ok && answer.data) showCost(answer.data.cost);
  }
  const later = () => {
    clearTimeout(timer);
    timer = setTimeout(refreshCost, 300);
  };
  for (const field of [f.quantity, f.printer, f.material]) {
    field.input.addEventListener('input', later);
    field.input.addEventListener('change', later);
  }

  async function begin() {
    clearErrors(f);
    const values = { quantity: f.quantity.input.value, reason: f.reason.input.value, printer: f.printer.input.value, material: f.material.input.value };
    const problem = reprintProblem(values, room);
    if (problem) {
      status.textContent = problem;
      f.quantity.input.focus();
      return;
    }
    const body = { pack, quantity: parseWhole(values.quantity), reason: values.reason, printer: values.printer, material: values.material };
    if (f.slicer.input.value) body.slicer = f.slicer.input.value;
    startButton.disabled = true;
    status.textContent = 'Starting\u2026';
    const answer = await api('POST', '/api/reprints', body);
    if (!answer.ok || !answer.data) {
      startButton.disabled = false;
      status.textContent = answer.message || NO_ANSWER_TEXT;
      return;
    }
    pending = { ...answer.data, quantity: body.quantity };
    showPrinted();
  }

  function showPrinted() {
    status.textContent = '';
    form.hidden = true;
    const nodes = [];
    if (pending.offered) {
      nodes.push(el('p', { text: pending.opening
        ? `Opened in ${pending.opening}. Print it, then come back here.`
        : 'Downloaded. Open the file in your slicer, print it, then come back here.' }));
    } else {
      nodes.push(el('p', { text: pending.message || 'Download the file and open it in your slicer.' }));
      nodes.push(
        plainRow(
          button('Download STL', async (event) => {
            const target = event.currentTarget;
            target.disabled = true;
            const saved = await downloadFile(pending.download, `${pack}.stl`);
            target.disabled = false;
            if (!saved.ok) {
              status.textContent = saved.message;
              return;
            }
            pending.offered = true;
            showPrinted();
          }, { class: 'primary' }),
        ),
      );
    }
    if (pending.offered) {
      nodes.push(el('p', { class: 'ask-printed' }, el('strong', { text: 'Printed?' })));
      nodes.push(plainRow(button('Printed', recordPrinted, { class: 'primary' })));
    }
    nodes.push(plainRow(button('Cancel', cancelReprint)));
    stage.replaceChildren(...nodes);
  }

  async function recordPrinted(event) {
    const target = event.currentTarget;
    target.disabled = true;
    status.textContent = 'Recording\u2026';
    const answer = await api('POST', `/api/reprints/${pending.id}/printed`, {});
    target.disabled = false;
    if (!answer.ok) {
      status.textContent = answer.message || NO_ANSWER_TEXT;
      return;
    }
    finished = true;
    showNotice(`Recorded: ${pending.quantity} added. ${answer.data && answer.data.inStock != null ? `${answer.data.inStock} in stock now.` : ''}`.trim());
    d.close();
    pollNow();
  }

  async function cancelReprint() {
    if (pending && !finished) {
      finished = true;
      await api('POST', `/api/reprints/${pending.id}/cancel`, {});
    }
    d.close();
  }

  d.onClose = () => {
    clearTimeout(timer);
    if (pending && !finished) {
      finished = true;
      api('POST', `/api/reprints/${pending.id}/cancel`, {});
    }
  };

  const startButton = button('Start the reprint', begin, { class: 'primary' });
  const form = el(
    'form',
    { class: 'form', attrs: { novalidate: 'novalidate' }, on: { submit: (event) => { event.preventDefault(); begin(); } } },
    f.quantity.node,
    f.reason.node,
    f.printer.node,
    f.material.node,
    f.slicer.node,
    slicers.length || !view.slicerLink ? null : el('p', { class: 'small' }, 'No slicer found on this computer. ', el('a', { href: view.slicerLink, rel: 'noopener noreferrer', target: '_blank', text: 'Get a free slicer' })),
    costHost,
    plainRow(startButton, button('Cancel', () => d.close())),
  );
  d.body.append(form, stage, status);
  f.quantity.input.focus();
}

// --- The Object_View ------------------------------------------------------------------------------------------------

const OBJECT_SECTIONS = ['head', 'oldNote', 'tip', 'status', 'findings', 'facts', 'checks', 'cost', 'actions', 'history'];

function mountObject(route) {
  const target = { pack: route.pack, example: route.example, version: route.version };
  const isExample = Boolean(route.example);
  const ctx = {
    route,
    target,
    isExample,
    destroyed: false,
    sections: newSections(OBJECT_SECTIONS),
    busy: { approve: false, open: false, download: false },
    choice: {},
    slicerChoice: null,
    focusKey: null,
    viewer: null,
    wantSha: null,
    shownSha: null,
    key: null,
    fetching: false,
    heading: pageHeading('Loading\u2026'),
  };
  ctx.viewFallback = el('p', { class: 'view-fallback', text: 'Making the 3D view\u2026' });
  ctx.viewNoteText = el('span', { text: 'Updating the 3D view\u2026' });
  ctx.viewNote = el('p', { class: 'view-note', attrs: { role: 'status' } }, spinner(), ctx.viewNoteText);
  ctx.viewNote.hidden = true;
  // Only the canvas, the axis guide and the full-screen button are inside the view; the view buttons and the
  // "Updating" line sit under it. The wrapper is what goes full screen.
  ctx.viewHost = el('div', { class: 'view3d', attrs: { role: 'group', 'aria-label': '3D view of the part' } }, ctx.viewFallback);
  ctx.viewTools = el('div', { class: 'view-tools', attrs: { role: 'toolbar', 'aria-label': '3D view buttons' } });
  ctx.viewWrap = el('div', { class: 'view-wrap' }, ctx.viewHost, ctx.viewTools, ctx.viewNote);
  ctx.help = el('div', { class: 'help-host' });
  ctx.loading = waiting('Loading\u2026');
  const s = ctx.sections;
  const left = el('div', {}, ctx.viewWrap, s.facts, s.cost);
  const right = el('div', {}, s.status, s.tip, s.findings, s.checks, s.actions, ctx.help);
  ctx.grid = el('div', { class: 'object' }, left, right);
  ctx.grid.hidden = true;
  const back = linkButton('\u2190 Back', route.name === 'example' ? '#/dashboard' : route.pack.startsWith('PT') ? '#/shelf' : '#/tools');
  ui.content.append(plainRow(back), s.head, s.oldNote, ctx.loading, ctx.grid, s.history);

  async function update() {
    await refreshObject(ctx, false);
  }

  return {
    route,
    heading: ctx.heading,
    update,
    dispose() {
      ctx.destroyed = true;
      if (ctx.viewer) {
        try {
          ctx.viewer.dispose();
        } catch (error) {
          console.error('3D view cleanup failed', error);
        }
        ctx.viewer = null;
      }
    },
  };
}

async function refreshObject(ctx, force) {
  if (ctx.destroyed || ctx.fetching) return;
  const key = `${ctx.target.pack || ctx.target.example}/${ctx.target.version || ''}`;
  const need = needsViewRefresh({
    force,
    hasView: Boolean(shared.view),
    viewRevision: shared.viewRevision,
    revision: shared.revision,
    buildState: shared.view && shared.view.build ? shared.view.build.state : null,
    checking: Boolean(shared.view && shared.view.checking),
    keyChanged: ctx.key !== key,
  });
  if (!need) return;
  ctx.fetching = true;
  const revisionAtStart = shared.revision;
  try {
    const result = await api('GET', viewPath(ctx.target, ctx.choice));
    if (ctx.destroyed) return;
    ctx.key = key;
    if (!result.ok || !result.data) {
      if (result.down) return;
      if (result.status === 400 && Object.keys(ctx.choice).length) {
        ctx.choice = {};
        shared.viewRevision = null;
        return;
      }
      showObjectError(ctx, result.message);
      return;
    }
    shared.view = result.data;
    shared.viewRevision = revisionAtStart;
    renderObject(ctx, result.data);
    emit('objectView', result.data, ctx);
  } finally {
    ctx.fetching = false;
  }
}

function showObjectError(ctx, message) {
  ctx.loading.replaceChildren(el('p', { text: message, attrs: { role: 'alert' } }));
  ctx.loading.hidden = false;
  ctx.grid.hidden = true;
}

function renderObject(ctx, view) {
  ctx.loading.hidden = true;
  ctx.grid.hidden = false;
  renderHead(ctx, view);
  renderTip(ctx, view);
  renderStatus(ctx, view);
  renderFindings(ctx, view);
  renderFacts(ctx, view);
  renderChecks(ctx, view);
  renderCost(ctx, view);
  renderActions(ctx, view);
  renderHistory(ctx, view);
  syncMeshes(ctx, view);
}

function renderHead(ctx, view) {
  const shelf = ctx.isExample ? exampleShelfInfo(view) : null;
  const title = view.title || view.folder || view.pack || ctx.target.example;
  ctx.heading.textContent = title;
  setSection(ctx, 'head', [title, view.folder, view.approval, ctx.isExample, shelf], () => {
    const approval = !ctx.isExample && view.approval && view.approval.text ? ` \u00b7 ${view.approval.text}` : '';
    const nodes = [];
    if (ctx.isExample) nodes.push(el('p', { class: 'badge', text: EXAMPLE_LABEL }));
    const heading = ctx.heading;
    nodes.push(heading);
    nodes.push(el('p', { class: 'small', text: `${view.folder || view.pack || ctx.target.example}${approval}` }));
    if (shelf && (shelf.name || shelf.machine)) {
      nodes.push(el('p', { class: 'small', text: `On the example shelf: ${shelf.name || ''}${shelf.machine ? `, used on ${shelf.machine}` : ''}` }));
    }
    return nodes;
  });
  setSection(ctx, 'oldNote', [view.old, view.version && view.version.number], () => {
    if (!view.old) return null;
    const number = view.version ? view.version.number : ctx.target.version;
    return el(
      'p',
      { class: 'banner' },
      `You are looking at version ${number}, not the current one. `,
      button('Back to the current version', () => {
        location.hash = routeHash({ name: 'pack', pack: ctx.target.pack });
      }),
    );
  });
}

function renderTip(ctx, view) {
  setSection(ctx, 'tip', [view.tip], () => (view.tip ? el('p', { class: 'tip panel' }, el('strong', { text: 'Test piece: ' }), view.tip) : null));
}

function renderStatus(ctx, view) {
  const status = view.status || {};
  setSection(ctx, 'status', [status, view.previousLabel, view.checkMessage, view.state, view.stateText], () => {
    const line = el('p', { class: `status-line ${stateClass(status.kind)}${status.greyed ? ' greyed' : ''}` });
    if (status.spinner) line.append(spinner());
    line.append(el('span', { text: status.line || view.stateText || '' }));
    return [
      line,
      status.note ? el('p', { class: 'small', text: status.note }) : null,
      view.previousLabel ? el('p', { class: 'small', text: view.previousLabel }) : null,
      view.checkMessage ? el('p', { class: 'small', text: view.checkMessage }) : null,
    ];
  });
}

function renderFindings(ctx, view) {
  const grey = Boolean((view.status && view.status.greyed) || view.previousLabel);
  setSection(ctx, 'findings', [view.findings, view.otherFindings, view.problems, grey], () => {
    const findings = Array.isArray(view.findings) ? view.findings : [];
    const rows = findings.length
      ? findings.map((f) => el('li', {}, el('span', { class: 'finding-label', text: f.label ? `${f.label}: ` : '' }), f.text || ''))
      : (view.otherFindings || []).map((text) => el('li', { text }));
    const problems = (view.problems || []).map((text) => el('li', { text }));
    const nodes = [];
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
        el('span', { class: `mark ${stateClass(check.mark)}`, text: markGlyph(check.mark), attrs: { role: 'img', 'aria-label': markWord(check.mark) } }),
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

function renderCost(ctx, view) {
  const cost = view.cost;
  const rebuilt = setSection(ctx, 'cost', [cost], () => {
    if (!cost) return null;
    const nodes = [el('h3', { text: 'Cost estimate' }), el('p', { class: 'small', text: 'Every value here is an estimate, with how it was worked out beside it.' })];
    const printers = Array.isArray(cost.printers) ? cost.printers : [];
    const materials = Array.isArray(cost.materials) ? cost.materials : [];
    if (!printers.length || !materials.length) {
      nodes.push(el('p', { class: 'small' }, 'Add a printer and a material in the ', el('a', { href: '#/settings', text: 'settings' }), ' to choose them here.'));
    } else {
      const printer = makeField({ label: 'Printer', tag: 'select', options: printers.map((p) => [p.id, p.name]), value: cost.printer || printers[0].id });
      const material = makeField({ label: 'Material', tag: 'select', options: materials.map((m) => [m.id, m.name]), value: cost.material || materials[0].id });
      const quantity = makeField({ label: 'Quantity (1 to 500)', type: 'number', value: cost.quantity || 1, props: { min: 1, max: 500, step: 1 } });
      printer.input.setAttribute('data-choice', 'printer');
      material.input.setAttribute('data-choice', 'material');
      quantity.input.setAttribute('data-choice', 'quantity');
      const changed = (name, value) => {
        ctx.focusKey = name;
        ctx.choice = { ...ctx.choice, [name]: value };
        refreshObject(ctx, true);
      };
      printer.input.addEventListener('change', () => changed('printer', printer.input.value));
      material.input.addEventListener('change', () => changed('material', material.input.value));
      quantity.input.addEventListener('change', () => {
        const value = parseWhole(quantity.input.value);
        if (!inRange(value, 1, 500)) {
          quantity.setError('The quantity must be a whole number from 1 to 500.');
          return;
        }
        quantity.setError('');
        changed('quantity', value);
      });
      nodes.push(el('div', { class: 'fields' }, printer.node, material.node, quantity.node));
    }
    nodes.push(costSteps(cost) || el('p', { class: 'small', text: 'Nothing to work out yet.' }));
    return nodes;
  });
  if (rebuilt && ctx.focusKey) {
    const again = ctx.sections.cost.querySelector(`[data-choice="${ctx.focusKey}"]`);
    if (again) again.focus();
    ctx.focusKey = null;
  }
}

function renderHistory(ctx, view) {
  if (ctx.isExample) {
    setSection(ctx, 'history', ['example'], () => null);
    return;
  }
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
        line.append(
          button(entry.number === newest ? 'Back to the current version' : 'Look at this version', () => {
            location.hash = routeHash({ name: 'pack', pack: ctx.target.pack, version: target });
          }),
        );
      }
      const item = el('li', {}, line);
      if (entry.fixed && entry.fixed.length) item.append(el('p', { class: 'small', text: `Fixed: ${entry.fixed.join(', ')}` }));
      if (entry.stillFailing && entry.stillFailing.length) item.append(el('p', { class: 'small', text: `Still failing: ${entry.stillFailing.join(', ')}` }));
      list.append(item);
    }
    return [el('h3', { text: 'History' }), view.historyNote ? el('p', { class: 'small', text: view.historyNote }) : null, list];
  });
}

// --- The actions of an Object_View (exactly the ones `offers` allows) ------------------------------------------------------

function renderActions(ctx, view) {
  const offers = view.offers || {};
  const slicers = Array.isArray(view.slicers) ? view.slicers : [];
  if (!slicers.some((slicer) => slicer.id === ctx.slicerChoice)) ctx.slicerChoice = chooseSlicer(slicers, shared.slicer);
  const signature = [offers, view.printBlock, view.approved, view.old, view.checking, view.kind, ctx.busy, ctx.slicerChoice, slicers, view.slicerLink, view.version, view.cost && [view.cost.printer, view.cost.material], ctx.isExample, exampleShelfInfo(view)];
  setSection(ctx, 'actions', signature, () => {
    if (ctx.isExample) return exampleActions(ctx, view);
    if (view.old) return [el('p', { class: 'print-gate', text: 'This is an older version. Go back to the current version to approve, print or change it.' })];
    const nodes = [];
    const printRow = el('div', { class: 'row' });
    const printable = Boolean(offers.approve || offers.openInSlicer || offers.downloadStl || offers.reprint);
    if (view.checking) {
      nodes.push(waiting('Checking\u2026'));
    } else if (offers.useReplacement) {
      printRow.append(el('strong', { class: 'replacement', text: REPLACEMENT_TEXT }));
    } else if (printable || (view.approved && view.printBlock && view.printBlock.holds)) {
      // Approve is offered until this version is approved; after that the page says so.
      if (offers.approve) printRow.append(button('Approve', () => approve(ctx, view), { class: 'primary', disabled: ctx.busy.approve }));
      else if (view.approved) printRow.append(el('p', { class: 'small', text: 'Approved: this version is ready to print.' }));
    } else if (view.printBlock && view.printBlock.reason) {
      nodes.push(el('p', { class: 'print-gate', text: view.printBlock.reason.message }));
    } else if (view.gate && !view.gate.holds && view.gate.why) {
      nodes.push(el('p', { class: 'print-gate', text: view.gate.why }));
    }
    if (printRow.childNodes.length) nodes.push(printRow);
    if (!view.checking && !offers.useReplacement) {
      if (offers.openInSlicer) nodes.push(slicerRow(ctx, view, slicers));
      if (offers.downloadStl && !offers.openInSlicer) nodes.push(plainRow(button('Download STL', () => downloadStl(ctx), { disabled: ctx.busy.download })));
      if (offers.reprint) nodes.push(plainRow(button('Reprint', () => openReprint(ctx.target.pack), { class: 'primary' })));
    }
    const kiroRow = el('div', { class: 'row' });
    if (offers.designIt) {
      const part = view.kind === 'part';
      kiroRow.append(
        button('Design it', () =>
          askKiro({
            kind: part ? 'design_part' : 'design_tool',
            pack: ctx.target.pack,
            printer: view.cost ? view.cost.printer : null,
            material: view.cost ? view.cost.material : null,
            help: ctx.help,
          }),
        ),
      );
    }
    if (offers.fixWithKiro) kiroRow.append(button('Fix with Kiro', () => askKiro({ kind: 'fix', pack: ctx.target.pack, help: ctx.help })));
    if (kiroRow.childNodes.length) {
      kiroRow.append(kiroLine(offers.designIt ? 'design' : 'fix'));
      nodes.push(kiroRow);
    }
    const shelfRow = el('div', { class: 'row' });
    if (offers.addToShelf) {
      shelfRow.append(
        button('Add it to the parts shelf', () =>
          openAddDialog('Add it to the parts shelf', {
            existingPack: ctx.target.pack,
            submitText: 'Add it to the parts shelf',
            prefill: { name: view.title || '' },
            onDone: () => showNotice('The part is on the Parts shelf.'),
          }),
        ),
      );
    }
    if (view.kind === 'tool' && view.version) {
      shelfRow.append(button('Save as a spare part', () => openAddDialog('Save as a spare part', { fromTool: ctx.target.pack, submitText: 'Save as a spare part', prefill: { name: view.title || '' } })));
    }
    if (shelfRow.childNodes.length) nodes.push(shelfRow);
    return nodes;
  });
}

function exampleActions(ctx, view) {
  const shelf = exampleShelfInfo(view);
  const copy = async () => {
    if (view.kind === 'part' || ctx.target.example.startsWith('PT')) {
      openAddDialog('Make my own copy', {
        example: ctx.target.example,
        submitText: 'Make my own copy',
        prefill: { name: shelf && shelf.name, machine: shelf && shelf.machine, keep: shelf && shelf.keep, inStock: shelf && shelf.inStock, costToBuy: shelf && shelf.costToBuy },
      });
      return;
    }
    const result = await api('POST', `/api/examples/${ctx.target.example}/copy`, {});
    if (result.ok && result.data && result.data.pack) {
      location.hash = routeHash({ name: 'pack', pack: result.data.pack });
      return;
    }
    showNotice(result.message);
  };
  return [
    el('p', { class: 'print-gate', text: 'This is an example. Click Make my own copy to change or print it.' }),
    plainRow(button('Make my own copy', copy, { class: 'primary' })),
  ];
}

function slicerRow(ctx, view, slicers) {
  const row = el('div', { class: 'row' });
  if (!slicers.length) {
    row.append(el('p', { text: 'No slicer found on this computer. ' }));
    if (view.slicerLink) row.append(el('a', { href: view.slicerLink, rel: 'noopener noreferrer', target: '_blank', text: 'Get a free slicer' }));
  } else {
    if (slicers.length > 1) {
      const select = el('select', { attrs: { 'aria-label': 'Slicer' } });
      for (const slicer of slicers) select.append(el('option', { value: slicer.id, text: slicer.name, selected: slicer.id === ctx.slicerChoice }));
      select.addEventListener('change', () => {
        ctx.slicerChoice = select.value;
        shared.slicer = select.value;
      });
      row.append(select);
    }
    const chosen = slicers.find((s) => s.id === ctx.slicerChoice) || slicers[0];
    row.append(button(`Open in ${chosen.name}`, () => openInSlicer(ctx, chosen.id), { class: 'primary', disabled: ctx.busy.open }));
  }
  row.append(button('Download STL', () => downloadStl(ctx), { disabled: ctx.busy.download }));
  return row;
}

async function runAction(ctx, key, task) {
  if (ctx.busy[key]) return;
  ctx.busy[key] = true;
  if (shared.view) renderActions(ctx, shared.view);
  try {
    await task();
  } finally {
    ctx.busy[key] = false;
    if (!ctx.destroyed && shared.view) renderActions(ctx, shared.view);
  }
}

function approve(ctx, view) {
  return runAction(ctx, 'approve', async () => {
    const sha = view.version && view.version.sha256;
    const result = await api('POST', packApiPath(ctx.target.pack, 'approve'), { sha256: sha });
    if (result.ok && result.data) {
      const number = result.data.version;
      showNotice(result.data.already ? `Version ${number} was already approved.` : `Approved: version ${number} is ready to print.`);
    } else showNotice(result.message);
    await refreshObject(ctx, true);
    pollNow();
  });
}

function openInSlicer(ctx, slicerId) {
  return runAction(ctx, 'open', async () => {
    shared.slicer = slicerId;
    const result = await api('POST', packApiPath(ctx.target.pack, 'open-in-slicer'), { slicer: slicerId });
    if (result.ok && result.data) showNotice(`Opening in ${result.data.opening}\u2026`);
    else showNotice(result.message);
    await refreshObject(ctx, true);
  });
}

function downloadStl(ctx) {
  return runAction(ctx, 'download', async () => {
    const saved = await downloadFile(packApiPath(ctx.target.pack, 'part.stl'), `${ctx.target.pack}.stl`);
    if (!saved.ok) {
      showNotice(saved.message);
      await refreshObject(ctx, true);
    }
  });
}

// --- The 3D view --------------------------------------------------------------------------------------------------

let viewModule = null;

function loadViewModule() {
  if (!viewModule) viewModule = import('/assets/workshop-view3d.js');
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
    else setViewMessage(ctx, 'Making the 3D view\u2026');
  }
  let missing = 0;
  for (;;) {
    if (ctx.destroyed || ctx.wantSha !== sha) return;
    const result = await api('GET', meshPath(ctx.target, sha));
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

// --- Settings and the Setup_Checklist ----------------------------------------------------------------------------------

function settingsCard(title, ...children) {
  return el('section', { class: 'panel settings-item' }, el('h3', { text: title }), ...children);
}

function rowField(label, input) {
  const id = uid('cell');
  input.id = id;
  return el('div', { class: 'field' }, el('label', { htmlFor: id, text: label }), input);
}

function mountSettings(route) {
  const ctx = { route, sections: newSections(['checklist']), heading: pageHeading('Settings'), cards: {}, dirty: {}, sigs: {}, printerList: [], destroyed: false };
  const host = el('div', { class: 'settings-items' });
  ui.content.append(ctx.heading, ctx.sections.checklist, host);

  function currentSettings() {
    return (shared.overview && shared.overview.settings) || {};
  }

  function sigOf(item, settings) {
    return JSON.stringify(item === 'printers' ? [settings.printers, ctx.printerList.length] : settings[item === 'machine' ? 'machineCostPerHour' : item]);
  }

  /** Save one item (Requirement 3.8): its own request; a refusal keeps the old value and shows the range. */
  async function save(item, value, status, saveButton) {
    status.textContent = 'Saving\u2026';
    saveButton.disabled = true;
    const result = await api('POST', `/api/settings/${item}`, { value });
    saveButton.disabled = false;
    if (!result.ok || !result.data) {
      status.textContent = result.message || NO_ANSWER_TEXT;
      return;
    }
    ctx.dirty[item] = false;
    if (shared.overview) {
      shared.overview.settings = result.data.settings;
      shared.overview.printers = result.data.settings.printers;
      shared.overview.setup = result.data.setup;
    }
    ctx.sigs[item] = sigOf(item, result.data.settings);
    setWorkshopName(result.data.settings.name);
    rebuild(item);
    renderChecklist(shared.overview);
    const card = ctx.cards[item];
    if (card) card.status.textContent = 'Saved.';
    pollNow();
  }

  function simpleCard(item, title, field, parse, buttonText) {
    const status = formStatus();
    const saveButton = button(buttonText, () => save(item, parse(field.input.value), status, saveButton), { class: 'primary' });
    field.input.addEventListener('input', () => {
      ctx.dirty[item] = true;
    });
    const form = el(
      'form',
      { class: 'form', attrs: { novalidate: 'novalidate' }, on: { submit: (event) => { event.preventDefault(); saveButton.click(); } } },
      field.node,
      plainRow(saveButton),
      status,
    );
    return { node: settingsCard(title, form), status };
  }

  function nameCard(settings) {
    const field = makeField({ label: 'Workshop name (1 to 80 characters)', value: settings.name || '', props: { maxLength: 80, autocomplete: 'off' } });
    return simpleCard('name', 'Workshop name', field, (text) => text, 'Save the name');
  }

  function currencyCard(settings) {
    const field = makeField({ label: 'Currency symbol or code (1 to 5 characters)', value: settings.currency || '', props: { maxLength: 5, autocomplete: 'off' } });
    return simpleCard('currency', 'Currency', field, (text) => text, 'Save the currency');
  }

  function machineCard(settings) {
    const field = makeField({
      label: 'Machine cost per hour (0 or more; empty for not set)',
      type: 'number',
      value: settings.machineCostPerHour == null ? '' : settings.machineCostPerHour,
      props: { min: 0, step: 'any' },
    });
    return simpleCard('machine', 'Machine cost per hour', field, numberOrText, 'Save the machine cost');
  }

  function printersCard(settings) {
    const rows = [];
    const rowsHost = el('div', { class: 'rows' });
    const status = formStatus();
    const markDirty = () => {
      ctx.dirty.printers = true;
    };
    function addRow(data) {
      const row = {
        id: data.id,
        from: data.from || 'the person',
        name: el('input', { type: 'text', value: data.name || '', maxLength: 80 }),
        bed: [0, 1, 2].map((i) => el('input', { type: 'number', value: data.bed && data.bed[i] != null ? data.bed[i] : '', min: 50, max: 1000, step: 'any' })),
        nozzle: el('input', { type: 'number', value: data.nozzle == null ? '' : data.nozzle, min: 0.1, max: 2, step: 'any' }),
        grams: el('input', { type: 'number', value: data.gramsPerHour == null ? '' : data.gramsPerHour, min: 0.1, max: 1000, step: 'any' }),
      };
      const node = el(
        'div',
        { class: 'item-row' },
        rowField('Name', row.name),
        el('div', { class: 'fields' }, rowField('Bed length (mm)', row.bed[0]), rowField('Bed width (mm)', row.bed[1]), rowField('Bed height (mm)', row.bed[2]), rowField('Nozzle (mm)', row.nozzle), rowField('Grams per hour (empty for not set)', row.grams)),
        button('Remove this printer', () => {
          rows.splice(rows.indexOf(row), 1);
          node.remove();
          markDirty();
        }),
      );
      row.node = node;
      for (const input of [row.name, ...row.bed, row.nozzle, row.grams]) input.addEventListener('input', markDirty);
      rows.push(row);
      rowsHost.append(node);
    }
    for (const printer of Array.isArray(settings.printers) ? settings.printers : []) addRow(printer);
    const listSelect = el('select', { id: uid('list'), attrs: { 'aria-label': 'Printer from the list' } });
    listSelect.append(el('option', { value: '', text: ctx.printerList.length ? 'Choose a printer from the list' : 'Loading the list\u2026' }));
    for (const printer of ctx.printerList) listSelect.append(el('option', { value: printer.id, text: printerLabel(printer) }));
    const addFromList = button('Add this printer', () => {
      const chosen = listedPrinterRow(ctx.printerList, listSelect.value);
      if (chosen.problem) {
        status.textContent = chosen.problem;
        listSelect.focus();
        return;
      }
      addRow(chosen.row);
      markDirty();
      status.textContent = chosen.note;
    });
    const addOwn = button('Add my own printer', () => {
      addRow({ name: '', bed: ['', '', ''], nozzle: 0.4, gramsPerHour: null, from: 'the person' });
      markDirty();
    });
    const saveButton = button('Save the printers', () => {
      const refusal = printersSaveProblem(rows.length);
      if (refusal) {
        status.textContent = refusal;
        return undefined;
      }
      const value = rows.map((row) => {
        const entry = {
          name: row.name.value,
          bed: row.bed.map((input) => numberOrText(input.value)),
          nozzle: numberOrText(row.nozzle.value),
          gramsPerHour: numberOrText(row.grams.value),
          from: row.from,
        };
        if (row.id) entry.id = row.id;
        return entry;
      });
      return save('printers', value, status, saveButton);
    }, { class: 'primary' });
    const node = settingsCard(
      'Printers',
      el('p', { class: 'small', text: 'Bed sides 50 to 1000 mm, nozzle 0.1 to 2.0 mm, grams per hour 0.1 to 1000. A printer from the list starts with an estimated grams per hour: change it to what your printer really uses. For a printer of your own, until you enter it, print time and machine cost show "not set".' }),
      rowsHost,
      plainRow(listSelect, addFromList),
      plainRow(addOwn, saveButton),
      status,
    );
    return { node, status };
  }

  function materialsCard(settings) {
    const rows = [];
    const rowsHost = el('div', { class: 'rows' });
    const status = formStatus();
    const markDirty = () => {
      ctx.dirty.materials = true;
    };
    function addRow(data) {
      const row = {
        id: data.id,
        density: data.density,
        source: data.densitySource || 'the person',
        read: data.densityRead || 'the person',
        name: el('input', { type: 'text', value: data.name || '', maxLength: 40 }),
        densityInput: el('input', { type: 'number', value: data.density == null ? '' : data.density, min: 0.5, max: 3, step: 'any' }),
        price: el('input', { type: 'number', value: data.pricePerKg == null ? '' : data.pricePerKg, min: 0, step: 'any' }),
        fill: el('input', { type: 'number', value: data.fill == null ? 0.5 : data.fill, min: 0.05, max: 1, step: 'any' }),
      };
      const sourceText = row.source === 'the person' ? 'Density: set by you.' : `Density from ${row.source}, read ${row.read}.`;
      const node = el(
        'div',
        { class: 'item-row' },
        rowField('Name (1 to 40 characters)', row.name),
        el('div', { class: 'fields' }, rowField('Density (g/cm\u00b3, 0.5 to 3.0)', row.densityInput), rowField('Price per kg (empty for not set)', row.price), rowField('Fill (0.05 to 1.0)', row.fill)),
        el('p', { class: 'small', text: sourceText }),
        button('Remove this material', () => {
          rows.splice(rows.indexOf(row), 1);
          node.remove();
          markDirty();
        }),
      );
      row.node = node;
      for (const input of [row.name, row.densityInput, row.price, row.fill]) input.addEventListener('input', markDirty);
      rows.push(row);
      rowsHost.append(node);
    }
    for (const material of Array.isArray(settings.materials) ? settings.materials : []) addRow(material);
    const addOne = button('Add a material', () => {
      addRow({ name: '', density: '', pricePerKg: null, fill: 0.5 });
      markDirty();
    });
    const saveButton = button('Save the materials', () => {
      const value = rows.map((row) => {
        const density = numberOrText(row.densityInput.value);
        const unchanged = row.id && density === row.density;
        const entry = {
          name: row.name.value,
          density,
          densitySource: unchanged ? row.source : 'the person',
          densityRead: unchanged ? row.read : 'the person',
          pricePerKg: numberOrText(row.price.value),
          fill: numberOrText(row.fill.value),
        };
        if (row.id) entry.id = row.id;
        return entry;
      });
      return save('materials', value, status, saveButton);
    }, { class: 'primary' });
    const node = settingsCard(
      'Materials',
      el('p', { class: 'small', text: 'Price per kg has no default: until you enter it, filament cost shows "not set".' }),
      rowsHost,
      plainRow(addOne, saveButton),
      status,
    );
    return { node, status };
  }

  const builders = { name: nameCard, currency: currencyCard, printers: printersCard, materials: materialsCard, machine: machineCard };
  const order = ['name', 'currency', 'printers', 'materials', 'machine'];

  function rebuild(item) {
    const card = builders[item](currentSettings());
    const old = ctx.cards[item];
    ctx.cards[item] = card;
    if (old && old.node.parentNode) old.node.replaceWith(card.node);
    else host.append(card.node);
  }

  function renderChecklist(overview) {
    const setup = (overview && overview.setup) || {};
    const items = setup.items || {};
    setSection(ctx, 'checklist', [setup], () => {
      const list = el('ul', { class: 'setup-items' });
      for (const [key, label] of SETUP_ITEMS) {
        const done = Boolean(items[key]);
        list.append(
          el(
            'li',
            { class: 'setup-item' },
            el('span', { class: `mark ${done ? 'tick' : 'cross'}`, text: done ? TICK : CROSS, attrs: { role: 'img', 'aria-label': done ? 'Saved' : 'Not saved yet' } }),
            el('span', { text: label }),
          ),
        );
      }
      return el(
        'section',
        { class: 'panel setup-panel' },
        el('h3', { text: 'Setup checklist' }),
        setup.message ? el('p', { text: setup.message, attrs: { role: 'status' } }) : null,
        el('p', { class: 'small', text: setup.finished ? 'The setup is finished. You can change every value below at any time.' : 'Save each item below. Printing needs at least one printer.' }),
        list,
      );
    });
  }

  let started = false;
  function update(overview) {
    renderChecklist(overview);
    const settings = overview.settings || {};
    for (const item of order) {
      const sig = sigOf(item, settings);
      if (!started || (ctx.sigs[item] !== sig && !ctx.dirty[item])) {
        ctx.sigs[item] = sig;
        rebuild(item);
      }
    }
    started = true;
  }

  api('GET', '/api/printers').then((result) => {
    if (ctx.destroyed || !result.ok || !result.data || !Array.isArray(result.data.printers)) return;
    ctx.printerList = result.data.printers;
    if (!ctx.dirty.printers && ctx.cards.printers) rebuild('printers');
  });

  return {
    route,
    heading: ctx.heading,
    update,
    dispose() {
      ctx.destroyed = true;
    },
  };
}

// --- Start --------------------------------------------------------------------------------------------------------

function metaContent(name) {
  const node = document.querySelector(`meta[name="${name}"]`);
  return node ? node.getAttribute('content') || '' : '';
}

/** Everything the later modules (workshop-chat.js) need, in one object. */
export function context() {
  return {
    shared, ui, on, emit, api, el, spinner, waiting, showNotice, clearNotice, setBanner, pollNow, applyTheme, applyRoute,
    localizeKeys, formatDateTime, copyToClipboard, setKiroSender, setChatButtons, buttonLine, errorCode, textLength, HOOK_NAMES,
    texts: { COPIED_TEXT, BY_HAND_TEXT, BUSY_LINE },
  };
}

/** Load the chat panel script; the page works without it (every Kiro button then copies). */
function loadChat() {
  import('/assets/workshop-chat.js')
    .then((module) => module.init(context()))
    .catch((error) => console.info('Kiro chat could not start in the page', error));
}

export function start() {
  shared.token = metaContent('workshop-token');
  shared.instance = metaContent('workshop-instance');
  shared.system = metaContent('workshop-system') || 'linux';
  shared.locale = typeof navigator !== 'undefined' ? navigator.language : undefined;

  ui.header = document.getElementById('workshop-header');
  ui.title = document.getElementById('workshop-title');
  ui.nextStep = document.getElementById('next-step');
  ui.notice = document.getElementById('notice');
  ui.banner = document.getElementById('banner');
  ui.headerActions = document.getElementById('header-actions');
  ui.menuButton = document.getElementById('menu-button');
  ui.nav = document.getElementById('side-nav');
  ui.main = document.getElementById('workshop-main');
  ui.content = el('div', { id: 'view-area' });
  ui.main.append(ui.content);

  ui.themeButton = button('Switch to dark mode', toggleTheme, { id: 'theme-button', attrs: { 'aria-pressed': 'false' } });
  ui.headerActions.append(ui.themeButton);
  applyTheme(storedTheme() || systemTheme());
  ui.menuButton.addEventListener('click', () => setMenu(!document.body.classList.contains('menu-open')));
  document.addEventListener('keydown', (event) => {
    if (event.key === 'Escape' && document.body.classList.contains('menu-open')) {
      setMenu(false);
      ui.menuButton.focus();
    }
  });
  emit('header', ui.headerActions);

  window.addEventListener('hashchange', () => applyRoute(true));
  applyRoute(false);
  pollNow();
  loadChat();
}

if (typeof document !== 'undefined' && typeof document.getElementById === 'function') {
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', start, { once: true });
  else start();
}
