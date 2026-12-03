// BenchKeeper's 3D view on a stand-in page with a stand-in three.js (fake_three.mjs): the camera stays valid after a
// click, a drag and the zoom step that used to break it; the axis guide snaps along each axis; the view buttons, the
// keyboard shortcuts and the full-screen button work; there is no fog; reduced motion turns the damping off; the Grid
// switch hides and shows the grid and is remembered; the grid lies under the part; the part is light in Dark; every
// view button frames the part. Offline.
import assert from 'node:assert/strict';
import { mkdtempSync, readFileSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { dirname, join } from 'node:path';
import { beforeEach, test } from 'node:test';
import { fileURLToPath, pathToFileURL } from 'node:url';

import { OrbitControls } from './fake_three.mjs';

const here = dirname(fileURLToPath(import.meta.url));

/** The view module with 'three' and 'three/addons/...' pointed at fake_three.mjs (the page uses the CDN). */
async function loadView() {
  const fake = pathToFileURL(join(here, 'fake_three.mjs')).href;
  const source = readFileSync(join(here, '..', '..', 'Assets', 'workshop-view3d.js'), 'utf8')
    .replace(/from '(three|three\/addons\/[\w/.-]+)'/g, `from '${fake}'`);
  if (/from 'three/.test(source)) throw new Error('workshop-view3d.js still imports three');
  const target = join(mkdtempSync(join(tmpdir(), 'workshop-view-')), 'workshop-view3d.mjs');
  writeFileSync(target, source);
  return import(pathToFileURL(target).href);
}

const view3d = await loadView();

// --- A stand-in page ----------------------------------------------------------------------------------------------

class FakeElement {
  constructor(tag) {
    this.tagName = tag.toUpperCase();
    this.attrs = {};
    this.children = [];
    this.parentNode = null;
    this.listeners = {};
    this.className = '';
    this.focused = 0;
    this._text = '';
    this.clientWidth = 0;
    this.clientHeight = 0;
    this.style = {};
    const classes = new Set();
    const element = this;
    this.classList = {
      contains: (name) => classes.has(name),
      toggle: (name, force) => {
        const on = force === undefined ? !classes.has(name) : Boolean(force);
        if (on) classes.add(name); else classes.delete(name);
        element.className = [...classes].join(' ');
        return on;
      },
    };
  }

  get textContent() { return this._text + this.children.map((c) => c.textContent).join(''); }
  set textContent(value) { this._text = String(value); this.children = []; }
  setAttribute(name, value) { this.attrs[name] = String(value); }
  getAttribute(name) { return name in this.attrs ? this.attrs[name] : null; }
  appendChild(child) {
    if (child.parentNode) child.parentNode.removeChild(child);
    child.parentNode = this;
    this.children.push(child);
    return child;
  }
  append(...items) { for (const item of items) this.appendChild(item); }
  removeChild(child) { this.children = this.children.filter((c) => c !== child); child.parentNode = null; }
  addEventListener(type, fn) { (this.listeners[type] ||= []).push(fn); }
  removeEventListener(type, fn) { this.listeners[type] = (this.listeners[type] || []).filter((f) => f !== fn); }
  focus() { this.focused += 1; }
  dispatch(type, fields = {}) {
    const event = { type, target: this, defaultPrevented: false, stopped: false, preventDefault() { this.defaultPrevented = true; }, stopPropagation() { this.stopped = true; }, stopImmediatePropagation() { this.stopped = true; }, ...fields };
    for (let node = this; node && !event.stopped; node = node.parentNode) {
      for (const fn of [...(node.listeners[type] || [])]) fn(event);
    }
    return event;
  }
  find(check) {
    if (check(this)) return this;
    for (const child of this.children) {
      const found = child.find(check);
      if (found) return found;
    }
    return null;
  }
  all(check, out = []) {
    if (check(this)) out.push(this);
    for (const child of this.children) child.all(check, out);
    return out;
  }
}

let frames = [];
let reduced = false;
let docListeners = {};
let theme = 'light';
let stored = new Map(); // the page's local storage; kept across installPage() calls, so a new page is a reload
const storage = {
  getItem: (key) => (stored.has(key) ? stored.get(key) : null),
  setItem: (key, value) => { stored.set(key, String(value)); },
};

function flush() {
  for (let i = 0; i < 2000 && frames.length; i += 1) frames.shift()();
  assert.equal(frames.length, 0, 'the view stops drawing once the camera is still');
}

function fireDocument(type, fields = {}) {
  const event = { type, defaultPrevented: false, preventDefault() { this.defaultPrevented = true; }, stopImmediatePropagation() {}, ...fields };
  for (const fn of [...(docListeners[type] || [])]) fn(event);
  return event;
}

function installPage() {
  frames = [];
  docListeners = {};
  globalThis.requestAnimationFrame = (fn) => frames.push(fn);
  globalThis.window = {
    devicePixelRatio: 0.9, // below 1: the setting that broke the old view
    matchMedia: (query) => ({ matches: query.includes('reduced-motion') ? reduced : false, addEventListener() {}, removeEventListener() {} }),
    addEventListener() {},
    removeEventListener() {},
    localStorage: storage,
  };
  globalThis.document = {
    body: new FakeElement('body'),
    fullscreenElement: null,
    documentElement: { getAttribute: (name) => (name === 'data-theme' ? theme : null) },
    createElement: (tag) => new FakeElement(tag),
    createElementNS: (ns, tag) => new FakeElement(tag),
    addEventListener(type, fn) { (docListeners[type] ||= []).push(fn); },
    removeEventListener(type, fn) { docListeners[type] = (docListeners[type] || []).filter((f) => f !== fn); },
    exitFullscreen() {
      globalThis.document.fullscreenElement = null;
      fireDocument('fullscreenchange');
      return Promise.resolve();
    },
  };
  const wrap = new FakeElement('div');
  const host = new FakeElement('div');
  host.clientWidth = 600;
  host.clientHeight = 400;
  const tools = new FakeElement('div');
  wrap.append(host, tools);
  return { wrap, host, tools };
}

/** A 60 x 30 x 15 mm box standing on the bed, and a see-through workpiece beside it. */
function meshes() {
  const box = (sx, sy, sz, x0) => {
    const vertices = [];
    for (const x of [x0, x0 + sx]) for (const y of [-sy / 2, sy / 2]) for (const z of [0, sz]) vertices.push(x, y, z);
    return vertices;
  };
  const triangles = [0, 1, 2, 1, 3, 2, 4, 6, 5, 5, 6, 7, 0, 4, 1, 1, 4, 5, 2, 3, 6, 3, 7, 6, 0, 2, 4, 2, 6, 4, 1, 5, 3, 3, 5, 7];
  return {
    parts: [{ name: 'guide', vertices: box(60, 30, 15, -30), triangles, colour: '#4c78a8' }],
    components: [{ name: 'workpiece', vertices: box(20, 20, 40, 40), triangles, colour: '#ff0000' }],
  };
}

function makeView(drawn = meshes()) {
  const page = installPage();
  const view = view3d.createView(page.host, { frame: page.wrap, toolbar: page.tools });
  view.show(drawn);
  flush();
  return { ...page, view };
}

function assertValidAndInView(view, host, why) {
  const state = view.inspect();
  assert.ok(view3d.isFiniteVector(state.position) && view3d.isFiniteVector(state.target), `${why}: finite (${state.position})`);
  assert.ok(view3d.cameraIsValid(state.position, state.target), `${why}: not on its target`);
  assert.ok(view3d.modelInView(state.position, state.target, state.frame, view3d.FOV_DEGREES, host.clientWidth / host.clientHeight), `${why}: the model is in view`);
  const distance = Math.hypot(...state.position.map((n, i) => n - state.target[i]));
  assert.ok(state.camera.near > 0 && distance + state.frame.radius < state.camera.far, `${why}: the planes do not cut the model`);
}

const direction = (state) => {
  const d = state.position.map((n, i) => n - state.target[i]);
  const n = Math.hypot(...d);
  return d.map((v) => v / n);
};
const close = (a, b, eps = 1e-3) => a.every((v, i) => Math.abs(v - b[i]) < eps);

beforeEach(() => { reduced = false; theme = 'light'; stored = new Map(); OrbitControls.made.length = 0; });

test('framing is always finite and the zoom step is bounded', () => {
  for (const box of [null, { min: [0, 0, 0], max: [0, 0, 0] }, { min: [Infinity, 0, 0], max: [1, 1, 1] }]) {
    for (const aspect of [0, 2, Number.NaN]) {
      const frame = view3d.frameFor(box, 45, aspect, view3d.VIEWS.iso);
      assert.ok(view3d.isFiniteVector(frame.position) && view3d.isFiniteVector(frame.target));
      assert.ok(frame.minDistance < frame.distance && frame.distance < frame.maxDistance);
    }
  }
  assert.ok(view3d.wheelZoomFactor(1e9) < 2 && view3d.wheelZoomFactor(-1e9) > 0.5);
  assert.equal(view3d.zoomedDistance(100, 0, 10, 500), 100);
  assert.equal(view3d.zoomedDistance(100, Number.NaN, 10, 500), 100);
});

test('the keyboard shortcuts and the axis-end views', () => {
  const key = (k, extra = {}) => view3d.shortcutFor({ key: k, target: { tagName: 'CANVAS' }, ...extra });
  assert.deepEqual(['1', '3', '7', '0', 'f', 'F', 'g', 'G'].map((k) => key(k)), ['front', 'right', 'top', 'reset', 'fullscreen', 'fullscreen', 'grid', 'grid']);
  assert.equal(key('g', { target: { tagName: 'TEXTAREA' } }), null);
  assert.equal(key('1', { altKey: true }), null);
  assert.equal(key('1', { target: { tagName: 'INPUT' } }), null);
  assert.deepEqual([1, -1].map((s) => view3d.viewForAxisEnd('x', s)), ['right', 'left']);
  assert.deepEqual([1, -1].map((s) => view3d.viewForAxisEnd('y', s)), ['back', 'front']);
  assert.deepEqual([1, -1].map((s) => view3d.viewForAxisEnd('z', s)), ['top', 'bottom']);
  const front = Object.fromEntries(view3d.axisGuideLayout([0, -100, 0], [0, 0, 0]).map((e) => [`${e.axis}${e.sign}`, e]));
  assert.ok(close([front.x1.x, front.x1.y], [1, 0]) && close([front.z1.x, front.z1.y], [0, 1]), 'X right, Z up from the front');
});

test('no fog, and only the canvas, the axis guide and the full-screen button over the view', () => {
  const { view, host, wrap, tools } = makeView();
  assert.equal(view.inspect().scene.fog, null);
  assert.equal(wrap.find((n) => /fog/i.test(`${n.className} ${n.getAttribute('class') || ''}`)), null);
  assert.deepEqual(host.children.map((n) => n.className || n.getAttribute('class')), ['view-canvas', 'axis-guide', 'view-full']);
  assert.deepEqual(tools.children.map((b) => b.textContent), ['Front', 'Top', 'Side', '3D', 'Reset view', 'Grid']);
  for (const node of tools.children) assert.ok(node.getAttribute('aria-label') && node.type === 'button');
  assert.match(host.children[0].getAttribute('aria-label'), /F full screen, G grid/);
});

test('a click and a drag leave the camera finite and the model in view', () => {
  const { view, host } = makeView();
  const before = view.inspect().position;
  OrbitControls.current.click();
  flush();
  assertValidAndInView(view, host, 'after a click');
  assert.ok(close(view.inspect().position, before, 1e-9), 'a click does not move the camera');
  OrbitControls.current.drag(150, 50);
  flush();
  assertValidAndInView(view, host, 'after a drag');
  assert.ok(!close(view.inspect().position, before, 1e-6), 'the drag turned the model');
  assert.ok(close(view.inspect().target, view.inspect().frame.target), 'around the model centre');
});

test('a NaN camera from the old zoom step is put back, and the wheel stays within its limits', () => {
  const { view, host } = makeView();
  const good = view.inspect().position;
  OrbitControls.current.brokenZoom();
  flush();
  assertValidAndInView(view, host, 'after a NaN camera');
  assert.ok(close(view.inspect().position, good));
  OrbitControls.current.drag(-90, 20);
  flush();
  assert.ok(!close(view.inspect().position, good, 1e-6), 'dragging works again');
  const canvas = view.inspect().canvas;
  for (let i = 0; i < 100; i += 1) canvas.dispatch('wheel', { deltaY: -1e6 });
  flush();
  assertValidAndInView(view, host, 'zoomed in');
  for (let i = 0; i < 100; i += 1) canvas.dispatch('wheel', { deltaY: 1e6 });
  flush();
  assertValidAndInView(view, host, 'zoomed out');
});

test('the axis ends, the view buttons and the keys snap the view; Reset view frames the model again', () => {
  const { view, host, tools } = makeView();
  const expected = { right: [1, 0, 0], left: [-1, 0, 0], back: [0, 1, 0], front: [0, -1, 0], top: [0, 0, 1], bottom: [0, 0, -1] };
  const ends = view.inspect().guide.all((n) => n.getAttribute('data-view'));
  assert.equal(ends.length, 6);
  assert.deepEqual(ends.map((n) => n.textContent).filter(Boolean).sort(), ['X', 'Y', 'Z'], 'labelled ends');
  for (const end of ends) {
    assert.equal(end.tagName, 'BUTTON');
    assert.match(end.getAttribute('aria-label'), /view\)$/);
    assert.match(end.style.transform, /^translate\(-?[\d.]+px, -?[\d.]+px\)$/, 'the guide turns with the camera');
    end.dispatch('click');
    assert.ok(close(direction(view.inspect()), expected[end.getAttribute('data-view')]), end.getAttribute('data-view'));
    assertValidAndInView(view, host, end.getAttribute('data-view'));
  }
  const press = (text) => tools.children.find((b) => b.textContent === text).dispatch('click');
  press('Front');
  assert.ok(close(direction(view.inspect()), [0, -1, 0]));
  press('Side');
  assert.ok(close(direction(view.inspect()), [1, 0, 0]));
  press('Top');
  assert.ok(direction(view.inspect())[2] > 0.999);
  press('3D');
  assert.ok(close(direction(view.inspect()), view3d.VIEWS.iso));
  const canvas = view.inspect().canvas;
  canvas.dispatch('keydown', { key: '1' });
  assert.ok(close(direction(view.inspect()), [0, -1, 0]), 'key 1');
  canvas.dispatch('keydown', { key: '3' });
  assert.ok(close(direction(view.inspect()), [1, 0, 0]), 'key 3');
  canvas.dispatch('keydown', { key: '7' });
  assert.ok(direction(view.inspect())[2] > 0.999, 'key 7');
  OrbitControls.current.drag(400, -300);
  OrbitControls.current.brokenZoom();
  flush();
  canvas.dispatch('keydown', { key: '0' });
  flush();
  const reset = view.inspect();
  assert.ok(close(reset.position, reset.frame.position) && close(direction(reset), view3d.VIEWS.iso), 'key 0 resets');
  press('Reset view');
  assertValidAndInView(view, host, 'after Reset view');
});

test('full screen: the API on the view and its buttons, the words, and the in-page fallback with Esc', async () => {
  const page = installPage();
  page.wrap.requestFullscreen = () => {
    globalThis.document.fullscreenElement = page.wrap;
    page.host.clientWidth = 1400;
    page.host.clientHeight = 800;
    fireDocument('fullscreenchange');
    return Promise.resolve();
  };
  const view = view3d.createView(page.host, { frame: page.wrap, toolbar: page.tools });
  view.show(meshes());
  flush();
  const button = view.inspect().fullButton;
  assert.equal(button.textContent, 'Full screen');
  button.dispatch('click');
  await Promise.resolve();
  assert.equal(button.textContent, 'Exit full screen');
  assert.equal(button.getAttribute('aria-label'), 'Exit full screen');
  assert.ok(page.wrap.classList.contains('is-full'));
  assert.equal(view.inspect().camera.aspect, 1400 / 800, 'the canvas follows the new size');
  assertValidAndInView(view, page.host, 'in full screen');
  button.dispatch('click');
  await Promise.resolve();
  assert.equal(button.textContent, 'Full screen');

  const refused = installPage();
  refused.wrap.requestFullscreen = () => Promise.reject(new Error('refused'));
  const other = view3d.createView(refused.host, { frame: refused.wrap, toolbar: refused.tools });
  other.show(meshes());
  const second = other.inspect().fullButton;
  second.dispatch('click');
  await new Promise((resolve) => setTimeout(resolve, 0));
  assert.equal(second.textContent, 'Exit full screen');
  assert.ok(refused.wrap.classList.contains('view-expanded'));
  assert.ok(fireDocument('keydown', { key: 'Escape' }).defaultPrevented);
  assert.equal(second.textContent, 'Full screen');
  assert.equal(refused.wrap.classList.contains('view-expanded'), false);
});

test('damping is on, and off under prefers-reduced-motion', () => {
  makeView();
  assert.equal(OrbitControls.current.enableDamping, true);
  reduced = true;
  makeView();
  assert.equal(OrbitControls.current.enableDamping, false);
});

test('the controls: left turns, right and middle pan, one finger turns, two fingers pinch and pan', () => {
  makeView();
  const controls = OrbitControls.current;
  assert.deepEqual(controls.mouseButtons, { LEFT: 0, MIDDLE: 2, RIGHT: 2 });
  assert.deepEqual(controls.touches, { ONE: 0, TWO: 2 });
  assert.ok(controls.minDistance > 0 && Number.isFinite(controls.maxDistance) && Number.isFinite(controls.maxTargetRadius));
});

test('the components keep BenchKeeper\'s own see-through colour', () => {
  const { view } = makeView();
  const content = view.inspect().scene.children.find((c) => c.children.some((m) => m.name === 'workpiece'));
  const workpiece = content.children.find((m) => m.name === 'workpiece');
  assert.equal(workpiece.material.color.value, view3d.COMPONENT_COLOUR);
  assert.equal(workpiece.material.transparent, true);
});

// --- The Grid switch ----------------------------------------------------------------------------------------------

const gridOf = (view) => view.inspect().scene.children.find((c) => c.constructor.name === 'GridHelper');
const gridButtonOf = (tools) => tools.children.find((b) => b.textContent === 'Grid');

function assertGrid(view, tools, on, why) {
  const button = gridButtonOf(tools);
  assert.equal(gridOf(view).visible, on, `${why}: the grid is ${on ? 'shown' : 'hidden'}`);
  assert.equal(button.getAttribute('aria-pressed'), on ? 'true' : 'false', `${why}: aria-pressed`);
  assert.equal(button.getAttribute('aria-label'), on ? 'Hide grid' : 'Show grid', `${why}: aria-label`);
}

test('the Grid button sits in the row of view buttons, is on by default, and hides and shows the grid', () => {
  const { view, tools } = makeView();
  const button = gridButtonOf(tools);
  assert.equal(tools.children.at(-1), button, 'after Reset view');
  assert.equal(button.tagName, 'BUTTON');
  assert.equal(button.type, 'button');
  assert.equal(button.className, 'view-button view-grid', 'the same class as the other view buttons');
  assert.equal(button.getAttribute('aria-keyshortcuts'), 'G');
  assertGrid(view, tools, true, 'by default');
  button.dispatch('click');
  assertGrid(view, tools, false, 'after one click');
  assert.equal(stored.get(view3d.GRID_STORAGE_KEY), 'off');
  button.dispatch('click');
  assertGrid(view, tools, true, 'after two clicks');
  assert.equal(stored.get(view3d.GRID_STORAGE_KEY), 'on');
  button.dispatch('click');
  view.show(meshes()); // a new version of the part makes a new grid: it stays hidden
  assertGrid(view, tools, false, 'after a new part');
});

test('the Grid choice survives a reload, and a storage that refuses is ignored', () => {
  const first = makeView();
  gridButtonOf(first.tools).dispatch('click');
  first.view.dispose();
  const second = makeView(); // a new page with the same local storage
  assertGrid(second.view, second.tools, false, 'after a reload');
  gridButtonOf(second.tools).dispatch('click');
  second.view.dispose();
  const third = makeView();
  assertGrid(third.view, third.tools, true, 'after the next reload');

  assert.equal(view3d.readGridChoice({ getItem() { throw new Error('denied'); } }), true);
  assert.equal(view3d.readGridChoice(null), true);
  assert.doesNotThrow(() => view3d.saveGridChoice({ setItem() { throw new Error('full'); } }, false));
});

test('the G key toggles the grid from the view and from its buttons; typing a g is left alone', () => {
  const { view, tools, wrap } = makeView();
  const event = view.inspect().canvas.dispatch('keydown', { key: 'g' });
  assert.ok(event.defaultPrevented);
  assertGrid(view, tools, false, 'G on the canvas');
  gridButtonOf(tools).dispatch('keydown', { key: 'G' });
  assertGrid(view, tools, true, 'G on the Grid button');
  tools.children[0].dispatch('keydown', { key: 'g' });
  assertGrid(view, tools, false, 'G on the Front button');
  const typed = new FakeElement('input');
  wrap.appendChild(typed);
  typed.dispatch('keydown', { key: 'g' });
  assertGrid(view, tools, false, 'typing a g in a text box');
});

test('the Grid switch works in full screen, by button and by key', async () => {
  const page = installPage();
  page.wrap.requestFullscreen = () => {
    globalThis.document.fullscreenElement = page.wrap;
    fireDocument('fullscreenchange');
    return Promise.resolve();
  };
  const view = view3d.createView(page.host, { frame: page.wrap, toolbar: page.tools });
  view.show(meshes());
  flush();
  view.inspect().fullButton.dispatch('click');
  await Promise.resolve();
  assert.equal(view.isFullscreen(), true);
  assert.ok(page.wrap.children.includes(page.tools), 'the Grid button goes full screen with the view');
  gridButtonOf(page.tools).dispatch('click');
  assertGrid(view, page.tools, false, 'button in full screen');
  view.inspect().canvas.dispatch('keydown', { key: 'g' });
  assertGrid(view, page.tools, true, 'key in full screen');
});

test('the grid lies under the part at z = 0, is drawn before it and keeps its depth test', () => {
  const { view } = makeView();
  const grid = gridOf(view);
  const state = view.inspect();
  assert.equal(grid.position.z, 0, 'at the part base');
  assert.ok(grid.position.z <= state.bounds.min[2], 'not above the bottom of the part');
  for (const material of [grid.material].flat()) {
    assert.equal(material.depthTest, true, 'the depth test stays on');
    assert.notEqual(material.depthWrite, false);
  }
  const drawn = state.content.children;
  assert.ok(drawn.length > 0);
  for (const mesh of drawn) assert.ok(grid.renderOrder < mesh.renderOrder, `the grid is drawn before ${mesh.name}`);
  const part = drawn.find((m) => m.name === 'guide');
  assert.equal(part.material.polygonOffset, true, 'where the base touches the grid, the part wins');
  assert.ok(part.material.polygonOffsetFactor < 0 && part.material.polygonOffsetUnits < 0);

  const below = meshes();
  below.parts[0].vertices = below.parts[0].vertices.map((n, i) => (i % 3 === 2 ? n - 4 : n));
  view.show(below);
  assert.equal(gridOf(view).position.z, -4, 'a part reaching below the bed keeps the grid under it');
});

test('the view code never turns the depth test off', () => {
  const source = readFileSync(join(here, '..', '..', 'Assets', 'workshop-view3d.js'), 'utf8');
  assert.doesNotMatch(source, /depthTest\s*[:=]\s*false/);
});

// --- The part's colour and light in Dark ---------------------------------------------------------------------------

const partOf = (view) => view.inspect().content.children.find((m) => m.name === 'guide');
const lightsOf = (view) => view.inspect().scene.children.filter((c) => /Light$/.test(c.constructor.name));

test('in Dark the part is a light colour and the light is brighter; Light keeps the server colour and its light', () => {
  for (const colour of [undefined, '#4c78a8', '#111111', '#000', '#9d755d', 'not a colour']) {
    const drawn = meshes();
    drawn.parts[0].colour = colour;
    theme = 'dark';
    const dark = makeView(drawn).view;
    const shown = partOf(dark).material.color.value;
    assert.ok(view3d.relativeLuminance(shown) >= 0.35, `${colour} in Dark is ${shown}, not near-black`);
    theme = 'light';
    const light = makeView(drawn).view;
    assert.equal(partOf(light).material.color.value, colour || view3d.DEFAULT_PART_COLOUR, `${colour} in Light`);
  }
  assert.equal(view3d.partColourFor('#eeca3b', 'dark'), '#eeca3b', 'a colour that is already light stays as it is');
  const blue = view3d.partColourFor('#4c78a8', 'dark');
  const [r, g, b] = [1, 3, 5].map((i) => parseInt(blue.slice(i, i + 2), 16));
  assert.ok(b > r && b > g, `the blue part stays blue (${blue})`);

  theme = 'light';
  const lightLevels = lightsOf(makeView().view).map((l) => l.intensity);
  assert.deepEqual(lightLevels, [1.0, 2.0], 'Light keeps its light');
  theme = 'dark';
  const darkLevels = lightsOf(makeView().view).map((l) => l.intensity);
  assert.ok(darkLevels[0] > lightLevels[0] && darkLevels[1] > lightLevels[1], `Dark is brighter (${darkLevels})`);
});

// --- Framing ------------------------------------------------------------------------------------------------------

/** A sx x sy x sz mm box standing on the bed, centred on the origin in X and Y. */
function boxItem(name, sx, sy, sz) {
  const vertices = [];
  for (const x of [-sx / 2, sx / 2]) for (const y of [-sy / 2, sy / 2]) for (const z of [0, sz]) vertices.push(x, y, z);
  return { name, vertices, triangles: meshes().parts[0].triangles };
}

/** The drawn box as the camera sees it, in -1..1 view coordinates (x right, y up). */
function projectedBox(view) {
  const state = view.inspect();
  const { min, max } = state.bounds;
  const tanV = Math.tan((state.camera.fov * Math.PI) / 360);
  const tanH = tanV * state.camera.aspect;
  const forward = direction(state).map((n) => -n);
  const { right, up } = view3d.screenAxes(forward);
  const dotp = (a, b) => a[0] * b[0] + a[1] * b[1] + a[2] * b[2];
  const xs = [];
  const ys = [];
  for (const x of [min[0], max[0]]) for (const y of [min[1], max[1]]) for (const z of [min[2], max[2]]) {
    const o = [x - state.position[0], y - state.position[1], z - state.position[2]];
    const depth = dotp(o, forward);
    assert.ok(depth > state.camera.near, 'every corner is in front of the camera');
    xs.push(dotp(o, right) / (depth * tanH));
    ys.push(dotp(o, up) / (depth * tanV));
  }
  return { minX: Math.min(...xs), maxX: Math.max(...xs), minY: Math.min(...ys), maxY: Math.max(...ys) };
}

function assertFramed(view, why) {
  const box = projectedBox(view);
  const centreX = (box.minX + box.maxX) / 4; // as a share of the view's width, from its middle
  const centreY = (box.minY + box.maxY) / 4;
  assert.ok(Math.abs(centreX) <= 0.1 && Math.abs(centreY) <= 0.1, `${why}: centred (${centreX.toFixed(3)}, ${centreY.toFixed(3)})`);
  const width = (box.maxX - box.minX) / 2;
  const height = (box.maxY - box.minY) / 2;
  assert.ok(width >= 0.5 || height >= 0.5, `${why}: fills the view (${width.toFixed(2)} x ${height.toFixed(2)})`);
  assert.ok(width <= 1 && height <= 1, `${why}: all of it is in view (${width.toFixed(2)} x ${height.toFixed(2)})`);
}

test('each view button frames the part centred with about 15 % to spare, the thin A36 test frame too', () => {
  const models = {
    'part and workpiece': meshes(),
    'A36 test frame (166.7 x 82 x 11.1 mm)': { parts: [boxItem('frame', 166.7, 82, 11.1)], components: [] },
    'tall post': { parts: [boxItem('post', 10, 10, 120)], components: [] },
  };
  for (const [name, drawn] of Object.entries(models)) {
    for (const [width, height] of [[600, 400], [300, 700], [1600, 900]]) {
      const page = installPage();
      page.host.clientWidth = width;
      page.host.clientHeight = height;
      const view = view3d.createView(page.host, { frame: page.wrap, toolbar: page.tools });
      view.show(drawn);
      flush();
      for (const text of ['Front', 'Top', 'Side', '3D', 'Reset view']) {
        page.tools.children.find((b) => b.textContent === text).dispatch('click');
        flush();
        assertFramed(view, `${name} at ${width} x ${height}, ${text}`);
        const state = view.inspect();
        assert.ok(close(state.target, state.bounds.min.map((n, i) => (n + state.bounds.max[i]) / 2)), `${text}: aimed at the box centre`);
      }
    }
  }
});

test('the part is framed again when the view is resized and when it enters or leaves full screen', async () => {
  const page = installPage();
  page.wrap.requestFullscreen = () => {
    globalThis.document.fullscreenElement = page.wrap;
    page.host.clientWidth = 1600;
    page.host.clientHeight = 900;
    fireDocument('fullscreenchange');
    return Promise.resolve();
  };
  globalThis.document.exitFullscreen = () => {
    globalThis.document.fullscreenElement = null;
    page.host.clientWidth = 600;
    page.host.clientHeight = 400;
    fireDocument('fullscreenchange');
    return Promise.resolve();
  };
  const view = view3d.createView(page.host, { frame: page.wrap, toolbar: page.tools });
  view.show({ parts: [boxItem('frame', 166.7, 82, 11.1)], components: [] });
  flush();
  page.tools.children.find((b) => b.textContent === 'Front').dispatch('click');
  page.host.clientWidth = 250;
  page.host.clientHeight = 600;
  view.resize();
  assertFramed(view, 'after a resize');
  assert.ok(close(direction(view.inspect()), [0, -1, 0]), 'the view stays the front view');
  view.inspect().fullButton.dispatch('click');
  await Promise.resolve();
  assertFramed(view, 'in full screen');
  view.inspect().fullButton.dispatch('click');
  await Promise.resolve();
  assert.equal(view.isFullscreen(), false);
  assertFramed(view, 'after full screen');

  OrbitControls.current.drag(120, -40); // the person turns the part: a resize frames it from there
  flush();
  const turned = direction(view.inspect());
  page.host.clientWidth = 900;
  view.resize();
  assertFramed(view, 'after a turn and a resize');
  assert.ok(close(direction(view.inspect()), turned, 1e-6), 'from where the person turned it');
});
