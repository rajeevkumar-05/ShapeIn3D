// The 3D view on a stand-in page with a stand-in three.js (fake_three.mjs): the camera stays valid after a click, a
// drag and the zoom step that used to break it; the axis guide snaps along each axis; the view buttons, the keyboard
// shortcuts and the full-screen button work; there is no fog; reduced motion turns the damping off; the Grid switch
// hides and shows the grid and is remembered; the grid lies under the model; the model is light in Dark; every view
// button frames the model. Offline.
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import { beforeEach, test } from 'node:test';

import { OrbitControls } from './fake_three.mjs';
import { assetsDir, loadWithFakeThree } from './load.mjs';

const view3d = await loadWithFakeThree('studio-view3d.js');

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
    const classes = new Set();
    const element = this;
    this.classList = {
      add: (name) => { classes.add(name); element.className = [...classes].join(' '); },
      remove: (name) => { classes.delete(name); element.className = [...classes].join(' '); },
      contains: (name) => classes.has(name) || element.className.split(' ').includes(name),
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
  /** Fire `type` here and on every parent, like a bubbling DOM event. */
  dispatch(type, fields = {}) {
    const event = { type, target: this, defaultPrevented: false, stopped: false, preventDefault() { this.defaultPrevented = true; }, stopPropagation() { this.stopped = true; }, stopImmediatePropagation() { this.stopped = true; }, ...fields };
    for (let node = this; node && !event.stopped; node = node.parentNode) {
      for (const fn of [...(node.listeners[type] || [])]) fn(event);
    }
    return event;
  }
  find(test) {
    if (test(this)) return this;
    for (const child of this.children) {
      const found = child.find(test);
      if (found) return found;
    }
    return null;
  }
  all(test, out = []) {
    if (test(this)) out.push(this);
    for (const child of this.children) child.all(test, out);
    return out;
  }
}

let frames = [];
let reduced = false;
let docListeners = {};
let theme = 'dark';
let stored = new Map(); // the page's local storage; kept across installPage() calls, so a new page is a reload
const storage = {
  getItem: (key) => (stored.has(key) ? stored.get(key) : null),
  setItem: (key, value) => { stored.set(key, String(value)); },
};

function flush() {
  for (let i = 0; i < 2000 && frames.length; i += 1) frames.shift()();
  assert.equal(frames.length, 0, 'the view stops drawing once the camera is still');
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
  const body = new FakeElement('body');
  globalThis.document = {
    body,
    fullscreenElement: null,
    documentElement: { getAttribute: () => theme },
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
  body.appendChild(wrap);
  return { wrap, host, tools };
}

function fireDocument(type, fields = {}) {
  const event = { type, defaultPrevented: false, preventDefault() { this.defaultPrevented = true; }, stopImmediatePropagation() {}, ...fields };
  for (const fn of [...(docListeners[type] || [])]) fn(event);
  return event;
}

/** A 40 x 20 x 10 mm box standing on the bed, as the server sends it. */
function boxMeshes() {
  const vertices = [];
  for (const x of [-20, 20]) for (const y of [-10, 10]) for (const z of [0, 10]) vertices.push(x, y, z);
  const triangles = [0, 1, 2, 1, 3, 2, 4, 6, 5, 5, 6, 7, 0, 4, 1, 1, 4, 5, 2, 3, 6, 3, 7, 6, 0, 2, 4, 2, 6, 4, 1, 5, 3, 3, 5, 7];
  return { parts: [{ name: 'box', vertices, triangles }], components: [] };
}

function makeView(options = {}, meshes = boxMeshes()) {
  const page = installPage();
  const view = view3d.createView(page.host, { frame: page.wrap, toolbar: page.tools, ...options });
  view.show(meshes);
  flush();
  return { ...page, view };
}

function assertValidAndInView(view, host, why) {
  const state = view.inspect();
  assert.ok(view3d.isFiniteVector(state.position), `${why}: the camera position is finite (${state.position})`);
  assert.ok(view3d.isFiniteVector(state.target), `${why}: the target is finite (${state.target})`);
  assert.ok(view3d.cameraIsValid(state.position, state.target), `${why}: the camera is not on its target`);
  assert.ok(view3d.modelInView(state.position, state.target, state.frame, view3d.FOV_DEGREES, host.clientWidth / host.clientHeight), `${why}: the model is in view`);
  assert.ok(state.camera.near > 0 && state.camera.far > state.camera.near, `${why}: the clipping planes are sane`);
  const distance = Math.hypot(...state.position.map((n, i) => n - state.target[i]));
  assert.ok(distance + state.frame.radius < state.camera.far, `${why}: the far plane does not cut the model`);
}

const direction = (state) => {
  const d = state.position.map((n, i) => n - state.target[i]);
  const n = Math.hypot(...d);
  return d.map((v) => v / n);
};

const close = (a, b, eps = 1e-3) => a.every((v, i) => Math.abs(v - b[i]) < eps);

beforeEach(() => { reduced = false; theme = 'dark'; stored = new Map(); OrbitControls.made.length = 0; });

// --- Pure camera rules --------------------------------------------------------------------------------------------

test('framing is always finite, and frames the model', () => {
  for (const box of [null, { min: [0, 0, 0], max: [0, 0, 0] }, { min: [NaN, 0, 0], max: [1, 1, 1] }, { min: [-20, -10, 0], max: [20, 10, 10] }]) {
    for (const aspect of [0, 0.3, 1.5, Number.NaN, Infinity]) {
      const frame = view3d.frameFor(box, 45, aspect, view3d.VIEWS.iso);
      for (const key of ['target', 'position']) assert.ok(view3d.isFiniteVector(frame[key]), `${key} for ${JSON.stringify(box)} at ${aspect}`);
      for (const key of ['distance', 'radius', 'near', 'far', 'minDistance', 'maxDistance']) assert.ok(Number.isFinite(frame[key]) && frame[key] > 0, key);
      assert.ok(frame.minDistance < frame.distance && frame.distance < frame.maxDistance);
      assert.ok(view3d.modelInView(frame.position, frame.target, frame, 45, Number.isFinite(aspect) && aspect > 0 ? aspect : 1));
    }
  }
});

test('the wheel zoom step is bounded at any pixel ratio, and the distance stays in its limits', () => {
  assert.equal(view3d.wheelZoomFactor(0), 1);
  assert.equal(view3d.wheelZoomFactor(Number.NaN), 1);
  assert.ok(view3d.wheelZoomFactor(-100) < 1 && view3d.wheelZoomFactor(100) > 1);
  assert.ok(view3d.wheelZoomFactor(1e9) < 2 && view3d.wheelZoomFactor(-1e9) > 0.5);
  assert.equal(view3d.zoomedDistance(100, 0, 10, 500), 100, 'a zero factor keeps the distance');
  assert.equal(view3d.zoomedDistance(100, Infinity, 10, 500), 100);
  assert.equal(view3d.zoomedDistance(100, Number.NaN, 10, 500), 100);
  assert.equal(view3d.zoomedDistance(100, 0.01, 10, 500), 10);
  assert.equal(view3d.zoomedDistance(100, 100, 10, 500), 500);
});

test('each axis end snaps to its view', () => {
  const expected = { x: ['right', 'left'], y: ['back', 'front'], z: ['top', 'bottom'] };
  for (const [axis, [plus, minus]] of Object.entries(expected)) {
    assert.equal(view3d.viewForAxisEnd(axis, 1), plus);
    assert.equal(view3d.viewForAxisEnd(axis, -1), minus);
  }
  assert.deepEqual(view3d.VIEWS.front, [0, -1, 0]);
  assert.deepEqual(view3d.VIEWS.right, [1, 0, 0]);
  assert.ok(view3d.VIEWS.top[2] > 0.999 && view3d.VIEWS.bottom[2] < -0.999);
});

test('the axis guide turns with the camera: X right and Z up from the front, Y right from the left', () => {
  const ends = (position) => Object.fromEntries(view3d.axisGuideLayout(position, [0, 0, 0]).map((e) => [`${e.axis}${e.sign}`, e]));
  const front = ends([0, -100, 0]);
  assert.ok(close([front.x1.x, front.x1.y], [1, 0]), 'X points right');
  assert.ok(close([front.z1.x, front.z1.y], [0, 1]), 'Z points up');
  assert.ok(front.y1.depth < 0 && front['y-1'].depth > 0, 'Y goes into the screen');
  const left = ends([-100, 0, 0]);
  assert.ok(close([left.y1.x, left.y1.y], [-1, 0]), 'from the left, +Y points left');
  const top = ends(view3d.VIEWS.top.map((n) => n * 100));
  assert.ok(close([top.x1.x, top.x1.y], [1, 0]) && close([top.y1.x, top.y1.y], [0, 1], 1e-2), 'from the top, X right and Y up');
  const layout = view3d.axisGuideLayout([0, -100, 0], [0, 0, 0]);
  assert.deepEqual(layout.map((e) => e.depth), [...layout.map((e) => e.depth)].sort((a, b) => a - b), 'drawn back to front');
});

test('the keyboard shortcuts: 1 front, 3 side, 7 top, 0 reset, F full screen; typing is left alone', () => {
  const key = (k, extra = {}) => view3d.shortcutFor({ key: k, target: { tagName: 'CANVAS' }, ...extra });
  assert.equal(key('1'), 'front');
  assert.equal(key('3'), 'right');
  assert.equal(key('7'), 'top');
  assert.equal(key('0'), 'reset');
  assert.equal(key('f'), 'fullscreen');
  assert.equal(key('F'), 'fullscreen');
  assert.equal(key('g'), 'grid');
  assert.equal(key('G'), 'grid');
  assert.equal(key('g', { target: { tagName: 'INPUT' } }), null);
  assert.equal(view3d.shortcutFor({ key: 'End', code: 'Numpad1', target: null }), 'front');
  assert.equal(key('2'), null);
  assert.equal(key('1', { ctrlKey: true }), null);
  assert.equal(key('f', { metaKey: true }), null);
  for (const tag of ['INPUT', 'TEXTAREA', 'SELECT']) assert.equal(key('1', { target: { tagName: tag } }), null, tag);
  assert.equal(key('f', { target: { tagName: 'DIV', isContentEditable: true } }), null);
  assert.equal(view3d.fullscreenText(false), 'Full screen');
  assert.equal(view3d.fullscreenText(true), 'Exit full screen');
});

// --- The view on the stand-in page --------------------------------------------------------------------------------

test('the view has no fog element and the scene has no fog', () => {
  const { view, wrap } = makeView();
  assert.equal(view.inspect().scene.fog, null);
  assert.equal(wrap.find((n) => /fog/i.test(n.className) || /fog/i.test(n.getAttribute('class') || '')), null);
});

test('over the view sit only the canvas, the axis guide and the full-screen button', () => {
  const { host, tools } = makeView();
  const names = host.children.map((n) => n.className || n.getAttribute('class'));
  assert.deepEqual(names, ['view-canvas', 'axis-guide', 'view-full']);
  assert.equal(host.children[0].getAttribute('tabindex'), '0', 'the canvas takes the focus for the shortcuts');
  assert.match(host.children[0].getAttribute('aria-label'), /1 front, 3 side, 7 top, 0 reset, F full screen, G grid/);
  assert.deepEqual(tools.children.map((b) => b.textContent), ['Front', 'Top', 'Side', '3D', 'Reset view', 'Grid']);
  for (const node of tools.children) {
    assert.equal(node.tagName, 'BUTTON');
    assert.equal(node.type, 'button');
    assert.ok(node.getAttribute('aria-label'), `${node.textContent} has an aria-label`);
  }
});

test('a click in the view leaves the camera valid and the model in view', () => {
  const { view, host } = makeView();
  const before = view.inspect();
  assertValidAndInView(view, host, 'after loading');
  OrbitControls.current.click();
  flush();
  const after = view.inspect();
  assertValidAndInView(view, host, 'after a click');
  assert.ok(close(after.position, before.position, 1e-9), 'a click does not move the camera');
  assert.ok(close(after.target, before.target, 1e-9), 'nor the target');
  view.resize(); // the framing code does not re-run and move the view after the person touched it
  assert.ok(close(view.inspect().position, before.position, 1e-9));
});

test('a drag turns the model and keeps the camera valid, the distance and the model in view', () => {
  const { view, host } = makeView();
  const before = view.inspect();
  OrbitControls.current.drag(160, 60);
  flush();
  const after = view.inspect();
  assertValidAndInView(view, host, 'after a drag');
  assert.ok(!close(after.position, before.position, 1e-6), 'the camera moved around the model');
  assert.ok(close(after.target, before.target, 1e-9), 'it turns around the model centre');
  const dist = (s) => Math.hypot(...s.position.map((n, i) => n - s.target[i]));
  assert.ok(Math.abs(dist(after) - dist(before)) < 1e-6);
  assert.ok(close(after.target, after.frame.target), 'the target is the model centre');
});

test('the zoom step that broke the old view cannot lose the model: the camera is put back and dragging still works', () => {
  const { view, host } = makeView();
  OrbitControls.current.drag(80, 0);
  flush();
  const good = view.inspect().position;
  OrbitControls.current.brokenZoom();
  flush();
  assertValidAndInView(view, host, 'after a NaN camera');
  assert.ok(close(view.inspect().position, good), 'the last good camera is back');
  const controls = OrbitControls.current;
  assert.equal(OrbitControls.made.length, 2, 'fresh controls replace the broken ones');
  controls.drag(-120, 30);
  flush();
  assertValidAndInView(view, host, 'after a drag that follows');
  assert.ok(!close(view.inspect().position, good, 1e-6), 'dragging turns the model again');
});

test('the wheel zooms in bounded steps and never past the limits, at a pixel ratio below 1', () => {
  const { view, host } = makeView();
  const canvas = view.inspect().canvas;
  const dist = () => { const s = view.inspect(); return Math.hypot(...s.position.map((n, i) => n - s.target[i])); };
  const start = dist();
  const event = canvas.dispatch('wheel', { deltaY: -100, deltaMode: 0 });
  assert.ok(event.defaultPrevented, 'the page does not scroll');
  assert.ok(dist() < start && dist() > start * 0.7, 'one notch zooms in a little');
  for (let i = 0; i < 200; i += 1) canvas.dispatch('wheel', { deltaY: -1e6 });
  flush();
  assertValidAndInView(view, host, 'zoomed all the way in');
  assert.ok(Math.abs(dist() - view.inspect().frame.minDistance) < 1e-6);
  for (let i = 0; i < 200; i += 1) canvas.dispatch('wheel', { deltaY: 1e6, deltaMode: 2 });
  flush();
  assertValidAndInView(view, host, 'zoomed all the way out');
  assert.ok(Math.abs(dist() - view.inspect().frame.maxDistance) < 1e-6);
});

test('clicking each axis end of the guide snaps the view along that axis, framed', () => {
  const { view, host } = makeView();
  const guide = view.inspect().guide;
  const expected = { right: [1, 0, 0], left: [-1, 0, 0], back: [0, 1, 0], front: [0, -1, 0], top: [0, 0, 1], bottom: [0, 0, -1] };
  const ends = guide.all((n) => n.getAttribute('data-view'));
  assert.equal(ends.length, 6);
  for (const end of ends) {
    const name = end.getAttribute('data-view');
    assert.equal(end.getAttribute('role'), 'button');
    assert.match(end.getAttribute('aria-label'), new RegExp(`${name} view`));
    end.dispatch('click');
    flush();
    assert.ok(close(direction(view.inspect()), expected[name], 1e-3), `${name}: ${direction(view.inspect())}`);
    assertValidAndInView(view, host, name);
    end.dispatch('keydown', { key: 'Enter' });
    assert.ok(close(direction(view.inspect()), expected[name], 1e-3), `${name} by keyboard`);
  }
  const labels = guide.all((n) => n.tagName === 'TEXT').map((n) => n.textContent);
  assert.deepEqual(labels.sort(), ['X', 'Y', 'Z']);
  assert.equal(guide.getAttribute('class'), 'axis-guide');
});

test('the view buttons and the keys snap the view, and Reset view always brings the model back framed', () => {
  const { view, host, wrap, tools } = makeView();
  const press = (text) => tools.children.find((b) => b.textContent === text).dispatch('click');
  press('Front');
  assert.ok(close(direction(view.inspect()), [0, -1, 0]));
  press('Top');
  assert.ok(direction(view.inspect())[2] > 0.999);
  press('Side');
  assert.ok(close(direction(view.inspect()), [1, 0, 0]));
  press('3D');
  assert.ok(close(direction(view.inspect()), view3d.VIEWS.iso));
  const canvas = view.inspect().canvas;
  for (const [key, want] of [['1', [0, -1, 0]], ['3', [1, 0, 0]], ['7', view3d.VIEWS.top]]) {
    const event = canvas.dispatch('keydown', { key });
    assert.ok(event.defaultPrevented, key);
    assert.ok(close(direction(view.inspect()), want), `key ${key}`);
  }
  const typed = new FakeElement('textarea');
  wrap.appendChild(typed);
  typed.dispatch('keydown', { key: '1' });
  assert.ok(close(direction(view.inspect()), view3d.VIEWS.top), 'typing a 1 in a text box does not move the view');

  OrbitControls.current.drag(300, -200);
  for (let i = 0; i < 50; i += 1) canvas.dispatch('wheel', { deltaY: 400 });
  OrbitControls.current.brokenZoom();
  flush();
  press('Reset view');
  flush();
  const reset = view.inspect();
  assertValidAndInView(view, host, 'after Reset view');
  assert.ok(close(reset.position, reset.frame.position) && close(reset.target, reset.frame.target), 'framed again');
  assert.ok(close(direction(reset), view3d.VIEWS.iso));
  canvas.dispatch('keydown', { key: '1' });
  canvas.dispatch('keydown', { key: '0' });
  assert.ok(close(direction(view.inspect()), view3d.VIEWS.iso), 'key 0 resets');
  for (const button of tools.children) assert.ok(button.getAttribute('aria-label'));
  assert.equal(tools.children.find((b) => b.textContent === 'Reset view').getAttribute('aria-keyshortcuts'), '0');
});

test('the full-screen button uses the Fullscreen API on the view and its buttons, and changes its words', async () => {
  const page = installPage();
  page.wrap.requestFullscreen = () => {
    globalThis.document.fullscreenElement = page.wrap;
    page.host.clientWidth = 1600;
    page.host.clientHeight = 900;
    fireDocument('fullscreenchange');
    return Promise.resolve();
  };
  const view = view3d.createView(page.host, { frame: page.wrap, toolbar: page.tools });
  view.show(boxMeshes());
  flush();
  const button = view.inspect().fullButton;
  assert.equal(button.textContent, 'Full screen');
  assert.equal(button.getAttribute('aria-label'), 'Full screen');
  button.dispatch('click');
  await Promise.resolve();
  assert.equal(button.textContent, 'Exit full screen');
  assert.equal(view.isFullscreen(), true);
  assert.ok(page.wrap.classList.contains('is-full'));
  assert.ok(page.wrap.children.includes(page.tools) && page.host.children.includes(view.inspect().guide), 'the buttons and the guide go full screen too');
  assertValidAndInView(view, page.host, 'in full screen');
  assert.equal(view.inspect().camera.aspect, 1600 / 900, 'the canvas follows the new size');
  view.inspect().canvas.dispatch('keydown', { key: 'f' }); // F leaves full screen too
  await Promise.resolve();
  assert.equal(button.textContent, 'Full screen');
  assert.equal(page.wrap.classList.contains('is-full'), false);
});

test('when the browser refuses full screen the view is enlarged in the page with the same Exit button; Esc leaves', async () => {
  for (const refuse of ['reject', 'missing']) {
    const page = installPage();
    if (refuse === 'reject') page.wrap.requestFullscreen = () => Promise.reject(new Error('not allowed'));
    const view = view3d.createView(page.host, { frame: page.wrap, toolbar: page.tools });
    view.show(boxMeshes());
    flush();
    const button = view.inspect().fullButton;
    button.dispatch('click');
    await new Promise((resolve) => setTimeout(resolve, 0));
    assert.equal(button.textContent, 'Exit full screen', refuse);
    assert.ok(page.wrap.classList.contains('view-expanded') && page.wrap.classList.contains('is-full'), refuse);
    assert.ok(globalThis.document.body.classList.contains('view-expanded-open'), 'the page behind does not scroll');
    const escape = fireDocument('keydown', { key: 'Escape' });
    assert.ok(escape.defaultPrevented);
    assert.equal(button.textContent, 'Full screen');
    assert.equal(page.wrap.classList.contains('view-expanded'), false);
    button.dispatch('click');
    await new Promise((resolve) => setTimeout(resolve, 0));
    button.dispatch('click');
    assert.equal(button.textContent, 'Full screen', 'the Exit button leaves the enlarged view');
    assertValidAndInView(view, page.host, refuse);
  }
});

test('damping is on, and off under prefers-reduced-motion', () => {
  makeView();
  assert.equal(OrbitControls.current.enableDamping, true);
  reduced = true;
  makeView();
  assert.equal(OrbitControls.current.enableDamping, false);
});

test('with damping the view keeps drawing until the camera is still, then stops', () => {
  const { view, host } = makeView();
  OrbitControls.current.drag(200, 0);
  assert.ok(frames.length > 0, 'frames are asked for while it moves');
  flush();
  assertValidAndInView(view, host, 'after the damping settles');
});

test('the controls rotate with the left button, pan with the right and middle buttons, and pinch on touch', () => {
  makeView();
  const controls = OrbitControls.current;
  assert.deepEqual(controls.mouseButtons, { LEFT: 0, MIDDLE: 2, RIGHT: 2 });
  assert.deepEqual(controls.touches, { ONE: 0, TWO: 2 });
  assert.equal(controls.zoomToCursor, false);
  assert.ok(Number.isFinite(controls.minDistance) && controls.minDistance > 0);
  assert.ok(Number.isFinite(controls.maxDistance) && controls.maxDistance > controls.minDistance);
  assert.ok(Number.isFinite(controls.maxTargetRadius), 'panning cannot take the model away');
});

test('dispose removes what the view added', () => {
  const { view, host, tools } = makeView();
  view.dispose();
  assert.equal(host.children.length, 0);
  assert.equal(tools.children.length, 0);
  assert.equal(OrbitControls.current.disposed, true);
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
  view.show(boxMeshes()); // a new version of the model makes a new grid: it stays hidden
  assertGrid(view, tools, false, 'after a new model');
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
  const canvas = view.inspect().canvas;
  const event = canvas.dispatch('keydown', { key: 'g' });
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
  view.show(boxMeshes());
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

test('the grid lies under the model at z = 0, is drawn before it and keeps its depth test', () => {
  const { view } = makeView();
  const grid = gridOf(view);
  const state = view.inspect();
  assert.equal(grid.position.z, 0, 'at the model base');
  assert.ok(grid.position.z <= state.bounds.min[2], 'not above the bottom of the model');
  for (const material of [grid.material].flat()) {
    assert.equal(material.depthTest, true, 'the depth test stays on');
    assert.notEqual(material.depthWrite, false);
  }
  const meshes = state.content.children;
  assert.ok(meshes.length > 0);
  for (const mesh of meshes) assert.ok(grid.renderOrder < mesh.renderOrder, `the grid is drawn before ${mesh.name}`);
  const part = meshes.find((m) => m.name === 'box');
  assert.equal(part.material.polygonOffset, true, 'where the base touches the grid, the model wins');
  assert.ok(part.material.polygonOffsetFactor < 0 && part.material.polygonOffsetUnits < 0);

  const below = boxMeshes();
  below.parts[0].vertices = below.parts[0].vertices.map((n, i) => (i % 3 === 2 ? n - 4 : n));
  view.show(below);
  assert.equal(gridOf(view).position.z, -4, 'a model reaching below the bed keeps the grid under it');
});

test('the view code never turns the depth test off', () => {
  const source = readFileSync(join(assetsDir, 'studio-view3d.js'), 'utf8');
  assert.doesNotMatch(source, /depthTest\s*[:=]\s*false/);
});

// --- The model's colour and light in Dark --------------------------------------------------------------------------

const partOf = (view, name = 'box') => view.inspect().content.children.find((m) => m.name === name);

test('in Dark the model is a light colour and the light is brighter; Light keeps the server colour and its light', () => {
  for (const colour of [undefined, '#4c78a8', '#111111', '#000', '#9d755d', 'not a colour']) {
    const meshes = boxMeshes();
    if (colour !== undefined) meshes.parts[0].colour = colour;
    theme = 'dark';
    const dark = makeView({}, meshes).view;
    const drawn = partOf(dark).material.color.value;
    assert.ok(view3d.relativeLuminance(drawn) >= 0.35, `${colour} in Dark is ${drawn}, not near-black`);
    theme = 'light';
    const light = makeView({}, meshes).view;
    assert.equal(partOf(light).material.color.value, colour || view3d.DEFAULT_PART_COLOUR, `${colour} in Light`);
  }
  assert.equal(view3d.partColourFor('#eeca3b', 'dark'), '#eeca3b', 'a colour that is already light stays as it is');
  const blue = view3d.partColourFor('#4c78a8', 'dark');
  const [r, g, b] = [1, 3, 5].map((i) => parseInt(blue.slice(i, i + 2), 16));
  assert.ok(b > r && b > g, `the blue part stays blue (${blue})`);

  const dark = view3d.lookFor('dark');
  assert.ok(dark.sunLevel >= 2 && dark.hemisphere >= 1, 'the Dark light shows the edges and the details');
  assert.deepEqual(view3d.lookFor('light'), {
    gridCentre: 0xc25a0c, gridLine: 0xe8a868,
    sky: 0xfff1dc, ground: 0x8a6a4a, hemisphere: 0.9,
    sun: 0xfff0d8, sunLevel: 1.4,
    lantern: 0xffa14a, lanternLevel: 1.6,
  }, 'Light is unchanged');
});

// --- Framing ------------------------------------------------------------------------------------------------------

/** A sx x sy x sz mm box standing on the bed, centred on the origin in X and Y. */
function boxItem(name, sx, sy, sz) {
  const vertices = [];
  for (const x of [-sx / 2, sx / 2]) for (const y of [-sy / 2, sy / 2]) for (const z of [0, sz]) vertices.push(x, y, z);
  return { name, vertices, triangles: boxMeshes().parts[0].triangles };
}

/** The model's box as the camera sees it, in -1..1 view coordinates (x right, y up). */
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

test('each view button frames the model centred with about 15 % to spare, the thin A36 test frame too', async () => {
  const models = {
    box: boxMeshes(),
    'A36 test frame (166.7 x 82 x 11.1 mm)': { parts: [boxItem('frame', 166.7, 82, 11.1)], components: [] },
    'tall post': { parts: [boxItem('post', 10, 10, 120)], components: [] },
  };
  for (const [name, meshes] of Object.entries(models)) {
    for (const [width, height] of [[600, 400], [300, 700], [1600, 900]]) {
      const page = installPage();
      page.host.clientWidth = width;
      page.host.clientHeight = height;
      const view = view3d.createView(page.host, { frame: page.wrap, toolbar: page.tools });
      view.show(meshes);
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
  const frame = view3d.frameFor({ min: [-83.35, -41, 0], max: [83.35, 41, 11.1] }, 45, 1.5, view3d.VIEWS.front);
  const across = 2 * (frame.distance - 41) * Math.tan((45 * Math.PI) / 360) * 1.5;
  assert.ok(Math.abs(166.7 / across - 1 / view3d.FIT_MARGIN) < 0.01, 'the front of the frame fills the width but for the margin');
});

test('the model is framed again when the view is resized and when it enters or leaves full screen', async () => {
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

  OrbitControls.current.drag(120, -40); // the person turns the model: a resize frames it from there
  flush();
  const turned = direction(view.inspect());
  page.host.clientWidth = 900;
  view.resize();
  assertFramed(view, 'after a turn and a resize');
  assert.ok(close(direction(view.inspect()), turned, 1e-6), 'from where the person turned it');
});
