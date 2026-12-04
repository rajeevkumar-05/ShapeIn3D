// Mold & Magic: Build around my parts. The "Parts inside" step on the My objects page (pick parts from the library
// with a quantity, or describe them), the body shape, a fit preview, and the "Parts inside" summary next to the
// checks of an object made from a parts list. Loaded by studio.js with import() and started with init(context).
// Text goes in through textContent only; the pure helpers are exported for tests/js.

export const BODY_CHOICES = [
  ['auto', 'Let Kiro choose'],
  ['box', 'Box'],
  ['cylinder', 'Cylinder'],
  ['sphere', 'Sphere'],
];
export const LIMITS_TEXT =
  'Mold & Magic designs printable parts that fit your components. It does not simulate motion, balance or motor torque: whether a robot drives, rolls or tips over is for you to test.';
export const MAX_COUNT = 10;

/** The chosen list after adding `count` of part `id` (counts add up, at most MAX_COUNT each). */
export function addPart(list, id, count) {
  const n = Math.max(1, Math.min(MAX_COUNT, Math.floor(Number(count) || 1)));
  const out = list.map((item) => ({ ...item }));
  const found = out.find((item) => item.id === id);
  if (found) found.count = Math.min(MAX_COUNT, found.count + n);
  else out.push({ id, count: n });
  return out;
}

export function removePart(list, id) {
  return list.filter((item) => item.id !== id);
}

/** The parts not in the library after adding `found` (each once, in the order first described). */
export function addUnknown(unknown, found) {
  const out = [...unknown];
  for (const item of found || []) {
    const text = String(item).trim();
    if (text && !out.includes(text)) out.push(text);
  }
  return out;
}

/** The warning for parts not in the library, or '' when there are none. */
export function unknownText(unknown) {
  return unknown.length
    ? `Not in the library: ${unknown.join('; ')}. Kiro will ask for their sizes (you can measure them with a ruler or calipers).`
    : '';
}

/** The text sent to Kiro's chat: the design interview, told to build around these parts, and to ask for the sizes
 * of the parts not in the library. */
export function kiroText(list, body, names, unknown = []) {
  const known = list.map((item) => `${item.count} x ${names[item.id] || item.id} (${item.id})`);
  const parts = [...known, ...unknown.map((text) => `${text} (not in the library)`)].join(', ');
  const shape = body === 'auto' ? 'let Kiro choose the body (Box or Cylinder)' : `body: ${body}`;
  const ask = unknown.length ? ' Ask me for the sizes of the parts not in the library.' : '';
  return `/design-interview Build around my parts: ${parts}; ${shape}.${ask} Use the Mold & Magic parts library (my_apps/MoldAndMagic/Assets/parts_library.json) and the Build around my parts flow.`;
}

/** One line per summary row: "✓ N20 micro gear motor 1: in the base, shaft through the left wall". */
export function rowText(row) {
  return `${row.fits ? '\u2713' : '\u2717'} ${row.label || row.part}: ${row.where}${row.fits ? '' : ' (does not fit)'}`;
}

let ctx = null;

/** The summary's nodes; `limits` is false where the step already shows the limits line. */
function summaryNodes(info, { limits = true } = {}) {
  const { el } = ctx;
  const nodes = [el('h3', { text: 'Parts inside' })];
  if (info.problem) nodes.push(el('p', { class: 'small', text: info.problem }));
  if (info.batchesText) nodes.push(el('p', { class: 'small', text: `${info.batchesText}. Each part is its own print job.` }));
  if (Array.isArray(info.rows) && info.rows.length) {
    nodes.push(el('ul', { class: 'parts-rows' }, ...info.rows.map((row) => el('li', { class: row.fits ? 'fits' : 'no-fit', text: rowText(row) }))));
  }
  const findings = Array.isArray(info.findings) ? info.findings : [];
  if (findings.length) nodes.push(el('ul', { class: 'findings' }, ...findings.map((f) => el('li', { text: f.text }))));
  for (const note of info.notes || []) nodes.push(el('p', { class: 'small', text: note }));
  if (limits) nodes.push(el('p', { class: 'small parts-limits', text: info.limits || LIMITS_TEXT }));
  return nodes;
}

function mountStep(container) {
  const { el, api } = ctx;
  const state = { list: [], unknown: [], body: 'auto', library: [], names: {} };
  const section = el('section', { class: 'parts-step', attrs: { 'aria-label': 'Parts inside' } });
  const select = el('select', { id: 'parts-pick', attrs: { 'aria-label': 'Part from the library' } });
  const count = el('input', { type: 'number', id: 'parts-count', min: 1, max: MAX_COUNT, step: 1, value: '1', attrs: { 'aria-label': 'How many' } });
  const chosen = el('ul', { class: 'parts-chosen' });
  const describe = el('textarea', { id: 'parts-describe', rows: 2, maxLength: 2000 });
  const status = el('p', { class: 'small', attrs: { role: 'status', 'aria-live': 'polite' } });
  const missing = el('p', { class: 'small parts-unknown' });
  const result = el('div', { class: 'parts-result' });
  const shapes = el('div', { class: 'row', attrs: { role: 'radiogroup', 'aria-label': 'Body shape' } });
  for (const [value, label] of BODY_CHOICES) {
    const id = `parts-body-${value}`;
    const radio = el('input', { type: 'radio', name: 'parts-body', id, value, checked: value === state.body });
    radio.addEventListener('change', () => { state.body = value; });
    shapes.append(el('span', {}, radio, el('label', { htmlFor: id, text: ` ${label}` })));
  }
  const drawList = () => {
    chosen.replaceChildren(
      ...state.list.map((item) => el('li', {},
        `${item.count} x ${state.names[item.id] || item.id} `,
        el('button', { type: 'button', text: 'Remove', on: { click: () => { state.list = removePart(state.list, item.id); drawList(); } } }))),
      ...state.unknown.map((text) => el('li', {},
        `${text} (not in the library) `,
        el('button', { type: 'button', text: 'Remove', on: { click: () => { state.unknown = state.unknown.filter((u) => u !== text); drawList(); } } }))),
    );
    missing.textContent = unknownText(state.unknown);
  };
  const add = el('button', { type: 'button', text: 'Add', on: { click: () => {
    if (!select.value) return;
    state.list = addPart(state.list, select.value, count.value);
    drawList();
  } } });
  const find = el('button', { type: 'button', text: 'Find these parts', on: { click: async () => {
    const text = describe.value.trim();
    if (!text) { status.textContent = 'Describe your parts first, for example: a Pi 4B with a 3.5-inch LCD on top.'; return; }
    const answer = await api('POST', '/api/parts/describe', { text });
    if (!answer.ok) { status.textContent = answer.message; return; }
    for (const part of answer.data.parts) state.list = addPart(state.list, part.id, part.count);
    const unknown = answer.data.unknown || [];
    state.unknown = addUnknown(state.unknown, unknown);
    drawList();
    status.textContent = unknown.length ? '' : 'Every part was found in the library.';
  } } });
  const check = el('button', { type: 'button', text: 'Check the fit', on: { click: async () => {
    if (!state.list.length) { status.textContent = 'Add at least one part first.'; return; }
    const answer = await api('POST', '/api/parts/plan', { body: state.body, parts: state.list });
    if (!answer.ok) { status.textContent = answer.message; return; }
    const fits = answer.data.ok ? `It fits: ${answer.data.body}, ${answer.data.size}.` : 'It does not fit yet: see below.';
    status.textContent = state.unknown.length ? `${fits} The parts not in the library are not checked yet.` : fits;
    result.replaceChildren(...summaryNodes(answer.data, { limits: false }));
  } } });
  const ask = el('button', { type: 'button', class: 'primary', text: 'Ask Kiro to build it', on: { click: async () => {
    if (!state.list.length && !state.unknown.length) { status.textContent = 'Add at least one part first.'; return; }
    const text = kiroText(state.list, state.body, state.names, state.unknown);
    const sent = await api('POST', '/api/chat/send', { kind: 'message', text });
    if (sent.ok) { status.textContent = 'Sent to Kiro in the chat panel.'; return; }
    const copied = await ctx.copyToClipboard(text);
    status.textContent = copied ? "Copied: paste it into Kiro's chat (Ctrl+V)." : `Copy this into Kiro's chat: ${text}`;
  } } });
  section.append(
    el('h3', { text: 'Parts inside' }),
    el('p', { class: 'small', text: 'Build around my parts: list the electronic and mechanical parts you own, and Kiro designs a printable body around them.' }),
    el('div', { class: 'row' }, select, count, add),
    chosen,
    el('label', { htmlFor: 'parts-describe', text: 'Or describe them' }),
    describe,
    el('div', { class: 'row' }, find),
    el('p', { class: 'small', text: 'Body shape' }),
    shapes,
    el('div', { class: 'row' }, check, ask),
    status,
    missing,
    result,
    el('p', { class: 'small parts-limits', text: LIMITS_TEXT }),
  );
  container.after(section);
  api('GET', '/api/parts/library').then((answer) => {
    if (!answer.ok || !answer.data) { status.textContent = answer.message || 'The parts library could not be read.'; return; }
    if (answer.data.problem) { status.textContent = answer.data.problem; return; }
    state.library = answer.data.parts;
    for (const part of state.library) state.names[part.id] = part.name;
    select.replaceChildren(...state.library.map((part) => el('option', { value: part.id, text: part.name })));
  });
}

function showSummary(view, objectCtx) {
  const info = view && view.partsInside;
  const anchor = objectCtx && objectCtx.sections ? objectCtx.sections.checks : null;
  if (!anchor) return;
  if (!objectCtx.partsBox) {
    objectCtx.partsBox = ctx.el('div', { class: 'section-parts' });
    anchor.after(objectCtx.partsBox);
  }
  const sig = JSON.stringify(info || null);
  if (objectCtx.partsBox.sig === sig) return;
  objectCtx.partsBox.sig = sig;
  objectCtx.partsBox.replaceChildren(...(info ? summaryNodes(info) : []));
}

export function init(context) {
  ctx = context;
  ctx.on('listButtons', (container) => mountStep(container));
  ctx.on('objectView', (view, objectCtx) => showSummary(view, objectCtx));
  if (typeof ctx.remount === 'function') ctx.remount();
}
