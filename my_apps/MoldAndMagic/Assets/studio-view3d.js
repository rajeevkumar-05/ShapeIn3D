// Mold & Magic's 3D view: three.js 0.160.0 through the page's import map. Loaded with import() inside try, so a
// missing three.js leaves the rest of the page working. Millimetres, +Z up, a 10 mm grid on the bed.
//
// The camera rules (framing, the six axis views, zoom limits, the guard that keeps the camera valid) are plain
// functions on [x, y, z] arrays at the top of this file, so tests/js can check them without a browser.
//
// Why the camera is guarded: OrbitControls 0.160 works out a wheel or middle-button zoom step with
// `devicePixelRatio | 0`, which is 0 when the browser is zoomed out below 100 %. One wheel step then put the camera
// exactly on its target and the next one made it NaN, so the model vanished and dragging no longer turned it.
// The view now does its own wheel zoom (a bounded step whatever the pixel ratio), the middle button pans, the
// distance is kept between limits, and any camera that is not finite is put back to the last good one.
import * as THREE from 'three';
import { OrbitControls } from 'three/addons/controls/OrbitControls.js';

export const COMPONENT_COLOUR = '#22c55e';
export const COMPONENT_OPACITY = 0.3;
export const GRID_STEP_MM = 10;
export const FOV_DEGREES = 45;
/** Space around the model when it is framed (1 = the model's bounding sphere just touches the view's edge). */
export const FIT_MARGIN = 1.15;
/** The camera never comes closer to its target than the model's radius times this, nor further than the framed distance times MAX_ZOOM_OUT. */
export const MIN_DISTANCE_FACTOR = 1.0;
export const MAX_ZOOM_OUT = 6;
/** How far the target may be panned from the model centre, in model radii. */
export const MAX_PAN_FACTOR = 1;
export const DAMPING = 0.12;
/** The page's local storage key for the Grid switch ('on' or 'off'; anything else means on). */
export const GRID_STORAGE_KEY = 'studio-grid';
export const DEFAULT_PART_COLOUR = '#4c78a8';
/** In Dark, a part colour darker than this relative luminance is mixed with white until it reaches it. */
export const DARK_PART_LUMINANCE = 0.4;

/**
 * Colours and light levels for the theme on screen ('light' or 'dark'). The view's own background comes from the
 * page's CSS (--view-bg). Both themes have an orange bed grid and a warm lantern light: Dark under moonlight,
 * Light in soft autumn daylight. Dark has a strong white key light, so the model's edges and small details (a camera
 * bump) show on the dark background.
 */
export function lookFor(theme) {
  if (theme === 'dark') {
    return {
      gridCentre: 0xff9533, gridLine: 0x9c4f12,
      sky: 0xe6ecff, ground: 0x4a4060, hemisphere: 1.1,
      sun: 0xffffff, sunLevel: 2.4,
      lantern: 0xffa552, lanternLevel: 1.4,
    };
  }
  return {
    gridCentre: 0xc25a0c, gridLine: 0xe8a868,
    sky: 0xfff1dc, ground: 0x8a6a4a, hemisphere: 0.9,
    sun: 0xfff0d8, sunLevel: 1.4,
    lantern: 0xffa14a, lanternLevel: 1.6,
  };
}

const DARK_QUERY = '(prefers-color-scheme: dark)';
const REDUCED_QUERY = '(prefers-reduced-motion: reduce)';

/** 'light' or 'dark': the page's own choice, or the computer's when the page follows it (System). */
function pageTheme() {
  const chosen = document.documentElement.getAttribute('data-theme');
  if (chosen === 'light' || chosen === 'dark') return chosen;
  return typeof window.matchMedia === 'function' && window.matchMedia(DARK_QUERY).matches ? 'dark' : 'light';
}

/** [r, g, b] in 0..255 for '#rgb' or '#rrggbb', or null. */
function parseHex(colour) {
  const match = typeof colour === 'string' ? colour.trim().match(/^#([0-9a-f]{3}|[0-9a-f]{6})$/i) : null;
  if (!match) return null;
  const hex = match[1].length === 3 ? match[1].replace(/./g, (c) => c + c) : match[1];
  return [0, 2, 4].map((i) => parseInt(hex.slice(i, i + 2), 16));
}

const toHex = (rgb) => `#${rgb.map((n) => Math.round(Math.max(0, Math.min(255, n))).toString(16).padStart(2, '0')).join('')}`;

/** The WCAG relative luminance of a '#rgb' or '#rrggbb' colour (0 black .. 1 white), or NaN for anything else. */
export function relativeLuminance(colour) {
  const rgb = parseHex(colour);
  if (!rgb) return Number.NaN;
  const [r, g, b] = rgb.map((n) => {
    const c = n / 255;
    return c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;
  });
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
}

/**
 * The colour a part is drawn in. Light keeps the server's colour (preview.html's). Dark mixes a dark colour with
 * white, keeping its hue, until it reaches DARK_PART_LUMINANCE, so the model stands out on the night background.
 */
export function partColourFor(colour, theme) {
  if (theme !== 'dark') return colour || DEFAULT_PART_COLOUR;
  const rgb = parseHex(colour) || parseHex(DEFAULT_PART_COLOUR);
  for (let step = 0; step <= 20; step += 1) {
    const t = step / 20;
    const mixed = toHex(rgb.map((n) => n + (255 - n) * t));
    if (relativeLuminance(mixed) >= DARK_PART_LUMINANCE) return mixed;
  }
  return '#ffffff';
}

/** The Grid button's aria-label: what pressing it does. */
export function gridLabel(on) {
  return on ? 'Hide grid' : 'Show grid';
}

/** The saved Grid choice: on unless the storage says 'off'. A storage that cannot be read counts as on. */
export function readGridChoice(storage) {
  try {
    return !storage || storage.getItem(GRID_STORAGE_KEY) !== 'off';
  } catch (error) {
    return true;
  }
}

/** Save the Grid choice; a storage that refuses (private mode, full) is ignored. */
export function saveGridChoice(storage, on) {
  try {
    if (storage) storage.setItem(GRID_STORAGE_KEY, on ? 'on' : 'off');
  } catch (error) {
    // the choice then lasts until the page is reloaded
  }
}

function pageStorage() {
  try {
    return typeof window !== 'undefined' && window.localStorage ? window.localStorage : null;
  } catch (error) {
    return null;
  }
}

/** The grid's side in mm: a whole number of 10 mm squares, centred on the origin, big enough for the object. */
export function gridSize(maxExtent) {
  const needed = Math.max(100, 2 * (Number.isFinite(maxExtent) ? maxExtent : 0));
  return Math.ceil(needed / GRID_STEP_MM) * GRID_STEP_MM;
}

/** True when a mesh payload item has whole triangles that point at existing vertices. */
export function meshIsUsable(item) {
  if (!item || !Array.isArray(item.vertices) || !Array.isArray(item.triangles)) return false;
  const count = item.vertices.length;
  if (count === 0 || count % 3 !== 0 || item.triangles.length === 0 || item.triangles.length % 3 !== 0) return false;
  const top = count / 3;
  for (const index of item.triangles) {
    if (!Number.isInteger(index) || index < 0 || index >= top) return false;
  }
  for (const value of item.vertices) {
    if (typeof value !== 'number' || !Number.isFinite(value)) return false;
  }
  return true;
}

// --- Camera rules (plain functions on [x, y, z] arrays) -------------------------------------------------------------

const add = (a, b) => [a[0] + b[0], a[1] + b[1], a[2] + b[2]];
const sub = (a, b) => [a[0] - b[0], a[1] - b[1], a[2] - b[2]];
const scale = (a, s) => [a[0] * s, a[1] * s, a[2] * s];
const dot = (a, b) => a[0] * b[0] + a[1] * b[1] + a[2] * b[2];
const cross = (a, b) => [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]];
const length = (a) => Math.sqrt(dot(a, a));
function normalize(a) {
  const n = length(a);
  return n > 0 && Number.isFinite(n) ? scale(a, 1 / n) : [0, 0, 0];
}

/** True when every value is a finite number. */
export function isFiniteVector(v) {
  return Array.isArray(v) && v.length === 3 && v.every((n) => typeof n === 'number' && Number.isFinite(n));
}

/** The camera is usable: position and target are finite and apart. */
export function cameraIsValid(position, target) {
  return isFiniteVector(position) && isFiniteVector(target) && length(sub(position, target)) > 1e-6;
}

/**
 * The direction from the model centre to the camera for each named view. Z is up as in 3D printing; the front of
 * the bed faces -Y. Top and bottom lean a hair towards the front, so "up" on screen is +Y and never undefined.
 */
export const VIEWS = Object.freeze({
  front: [0, -1, 0],
  back: [0, 1, 0],
  left: [-1, 0, 0],
  right: [1, 0, 0],
  top: normalize([0, -1e-4, 1]),
  bottom: normalize([0, -1e-4, -1]),
  iso: normalize([0.6, -0.9, 0.7]),
});

/** The view an axis end of the axis guide snaps to: +X right, -X left, +Y back, -Y front, +Z top, -Z bottom. */
export function viewForAxisEnd(axis, sign) {
  const views = { x: ['right', 'left'], y: ['back', 'front'], z: ['top', 'bottom'] };
  const pair = views[axis];
  return pair ? pair[sign > 0 ? 0 : 1] : null;
}

/** The view buttons under the view: [action, text, aria-label, key]. Side is the view from the right (+X). */
export const VIEW_BUTTONS = Object.freeze([
  ['front', 'Front', 'Front view', '1'],
  ['top', 'Top', 'Top view', '7'],
  ['right', 'Side', 'Side view', '3'],
  ['iso', '3D', '3D angled view', ''],
  ['reset', 'Reset view', 'Reset view', '0'],
]);

/** The words on the full-screen button. */
export function fullscreenText(on) {
  return on ? 'Exit full screen' : 'Full screen';
}

const KEY_ACTIONS = { 1: 'front', 3: 'right', 7: 'top', 0: 'reset', f: 'fullscreen', F: 'fullscreen', g: 'grid', G: 'grid' };
const CODE_ACTIONS = { Numpad1: 'front', Numpad3: 'right', Numpad7: 'top', Numpad0: 'reset' };

/**
 * The view action for a keydown (1 front, 3 side, 7 top, 0 reset, F full screen, G grid), or null. Typing is left
 * alone.
 */
export function shortcutFor(event) {
  if (!event || event.ctrlKey || event.metaKey || event.altKey) return null;
  const target = event.target;
  const tag = target && typeof target.tagName === 'string' ? target.tagName.toUpperCase() : '';
  if (tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT' || (target && target.isContentEditable)) return null;
  if (Object.prototype.hasOwnProperty.call(KEY_ACTIONS, event.key)) return KEY_ACTIONS[event.key];
  if (Object.prototype.hasOwnProperty.call(CODE_ACTIONS, event.code)) return CODE_ACTIONS[event.code];
  return null;
}

/** The box around every usable item ({min, max} arrays), or null when there is none. */
export function boundsOf(items) {
  let min = null;
  let max = null;
  for (const item of items || []) {
    if (!meshIsUsable(item)) continue;
    const v = item.vertices;
    for (let i = 0; i < v.length; i += 3) {
      if (min === null) {
        min = [v[i], v[i + 1], v[i + 2]];
        max = [v[i], v[i + 1], v[i + 2]];
        continue;
      }
      for (let k = 0; k < 3; k += 1) {
        if (v[i + k] < min[k]) min[k] = v[i + k];
        if (v[i + k] > max[k]) max[k] = v[i + k];
      }
    }
  }
  return min === null ? null : { min, max };
}

/** How far off the middle a framed box may look, as a share of the view's width or height. */
export const CENTRE_TOLERANCE = 0.08;

/**
 * How far off the middle of the view a box with half sizes `half` looks, as a share of the view's width or height
 * (the larger of the two), from a camera `distance` along `dir` from its centre and aimed at it.
 */
function offCentre(half, dir, axes, distance, tanH, tanV) {
  let minX = Infinity;
  let maxX = -Infinity;
  let minY = Infinity;
  let maxY = -Infinity;
  for (const sx of [-1, 1]) {
    for (const sy of [-1, 1]) {
      for (const sz of [-1, 1]) {
        const corner = [sx * half[0], sy * half[1], sz * half[2]];
        const depth = distance - dot(corner, dir);
        if (!(depth > 0)) return Infinity;
        const x = dot(corner, axes.right) / (depth * tanH);
        const y = dot(corner, axes.up) / (depth * tanV);
        minX = Math.min(minX, x);
        maxX = Math.max(maxX, x);
        minY = Math.min(minY, y);
        maxY = Math.max(maxY, y);
      }
    }
  }
  return Math.max(Math.abs(minX + maxX), Math.abs(minY + maxY)) / 4;
}

/** The camera's right and up on screen when it looks along `forward` with +Z up (as three.js's lookAt works them out). */
export function screenAxes(forward, up = [0, 0, 1]) {
  let right = normalize(cross(forward, up));
  if (length(right) === 0) right = normalize(cross(forward, [0, 1, 0]));
  return { right, up: cross(right, forward) };
}

/**
 * Where the camera goes to show the whole box from `direction`, and the limits that keep it in view.
 * Returns {target, position, direction, distance, radius, near, far, minDistance, maxDistance}. Always finite: a
 * missing or broken box is read as a 100 mm cube on the bed, a zero-size box as a 5 mm ball.
 *
 * The camera aims at the centre of the box, and stands just far enough back that every corner of the box is inside
 * the view with FIT_MARGIN to spare, in both the width and the height. So a thin part (a frame 11 mm high and 167 mm
 * long) fills the view from the front instead of sitting small in the middle of its bounding sphere.
 */
export function frameFor(bounds, fovDegrees, aspect, direction) {
  const box = bounds && isFiniteVector(bounds.min) && isFiniteVector(bounds.max) ? bounds : { min: [-50, -50, 0], max: [50, 50, 100] };
  const target = scale(add(box.min, box.max), 0.5);
  let half = scale(sub(box.max, box.min), 0.5).map(Math.abs);
  if (length(half) < 5) half = [5 / Math.sqrt(3), 5 / Math.sqrt(3), 5 / Math.sqrt(3)];
  const radius = length(half);
  const fov = Number.isFinite(fovDegrees) && fovDegrees > 1 && fovDegrees < 170 ? fovDegrees : FOV_DEGREES;
  const ratio = Number.isFinite(aspect) && aspect > 0 ? aspect : 1;
  const tanV = Math.tan((fov * Math.PI) / 360);
  const tanH = tanV * ratio;
  const dir = isFiniteVector(direction) && length(direction) > 0 ? normalize(direction) : VIEWS.iso;
  const axes = screenAxes(scale(dir, -1));
  let distance = 0;
  let deepest = 0;
  for (const sx of [-1, 1]) {
    for (const sy of [-1, 1]) {
      for (const sz of [-1, 1]) {
        const corner = [sx * half[0], sy * half[1], sz * half[2]];
        const towards = dot(corner, dir); // how much nearer the camera this corner is than the box centre
        deepest = Math.max(deepest, towards);
        distance = Math.max(
          distance,
          towards + (FIT_MARGIN * Math.abs(dot(corner, axes.right))) / tanH,
          towards + (FIT_MARGIN * Math.abs(dot(corner, axes.up))) / tanV,
        );
      }
    }
  }
  distance = Math.max(distance, deepest + radius * 0.01, 1e-3);
  // Up close, perspective draws the near corners bigger, so a flat box seen at an angle looks off-centre. Step back
  // a little at a time until the box looks centred.
  for (let step = 0; step < 60 && offCentre(half, dir, axes, distance, tanH, tanV) > CENTRE_TOLERANCE; step += 1) {
    distance *= 1.04;
  }
  const minDistance = Math.min(radius * MIN_DISTANCE_FACTOR, distance * 0.9);
  const maxDistance = distance * MAX_ZOOM_OUT;
  return {
    target,
    position: add(target, scale(dir, distance)),
    direction: dir,
    distance,
    radius,
    minDistance,
    maxDistance,
    ...clippingFor(distance, radius, length(target)),
  };
}

/** Near and far planes for a camera `distance` from its target that keep the model and the grid uncut. */
export function clippingFor(distance, radius, centreOffset = 0, gridHalf = 0) {
  const d = Number.isFinite(distance) && distance > 0 ? distance : 1;
  const r = Number.isFinite(radius) && radius > 0 ? radius : 5;
  const reach = Math.max(r + (Number.isFinite(centreOffset) ? centreOffset : 0), (Number.isFinite(gridHalf) ? gridHalf : 0) * Math.SQRT2);
  return { near: Math.max(0.01, d / 500), far: (d + reach) * 2 + 10 };
}

/** One wheel step as a distance factor: above 1 zooms out. Bounded, and the same at any device pixel ratio. */
export function wheelZoomFactor(deltaY, deltaMode = 0) {
  if (typeof deltaY !== 'number' || !Number.isFinite(deltaY) || deltaY === 0) return 1;
  const pixels = deltaY * (deltaMode === 1 ? 16 : deltaMode === 2 ? 400 : 1);
  const step = Math.max(-400, Math.min(400, pixels));
  return Math.exp(step * 0.0015);
}

/** `distance` times `factor`, kept between the limits; a broken value keeps the distance it had. */
export function zoomedDistance(distance, factor, minDistance, maxDistance) {
  const next = distance * factor;
  if (!Number.isFinite(next) || next <= 0) return distance;
  return Math.max(minDistance, Math.min(maxDistance, next));
}

/**
 * True when the model is on screen: the camera is valid, its distance to the target is within the limits, and the
 * model's bounding sphere reaches into the narrower view angle.
 */
export function modelInView(position, target, frame, fovDegrees = FOV_DEGREES, aspect = 1) {
  if (!frame || !cameraIsValid(position, target)) return false;
  const distance = length(sub(position, target));
  if (distance < frame.minDistance * 0.999 || distance > frame.maxDistance * 1.001) return false;
  const toCentre = sub(frame.target, position);
  const away = length(toCentre);
  if (away <= frame.radius) return true; // the camera is inside the model's sphere: the model is all around it
  const forward = normalize(sub(target, position));
  const angle = Math.acos(Math.max(-1, Math.min(1, dot(toCentre, forward) / away)));
  const vertical = (fovDegrees * Math.PI) / 180;
  const horizontal = 2 * Math.atan(Math.tan(vertical / 2) * aspect);
  return angle - Math.asin(frame.radius / away) <= Math.min(vertical, horizontal) / 2;
}

/**
 * The axis guide's six ends as seen by the camera: {axis, sign, view, x, y, depth}, x right and y up on screen in
 * -1..1, depth towards the viewer. Sorted back to front, so drawing them in order puts the nearest on top.
 */
export function axisGuideLayout(position, target, up = [0, 0, 1]) {
  const forward = normalize(sub(target, position));
  let right = normalize(cross(forward, up));
  if (length(right) === 0) right = normalize(cross(forward, [0, 1, 0]));
  const screenUp = cross(right, forward);
  const ends = [];
  for (const [axis, unit] of [['x', [1, 0, 0]], ['y', [0, 1, 0]], ['z', [0, 0, 1]]]) {
    for (const sign of [1, -1]) {
      const v = scale(unit, sign);
      ends.push({ axis, sign, view: viewForAxisEnd(axis, sign), x: dot(v, right), y: dot(v, screenUp), depth: -dot(v, forward) });
    }
  }
  return ends.sort((a, b) => a.depth - b.depth);
}

// --- The view -------------------------------------------------------------------------------------------------------

const SVG_NS = 'http://www.w3.org/2000/svg';
const AXIS_REACH = 34; // the axis guide's arrows, in its 100-unit box
const VIEW_WORDS = { front: 'front', back: 'back', left: 'left', right: 'right', top: 'top', bottom: 'bottom' };

function svg(tag, attrs) {
  const node = document.createElementNS(SVG_NS, tag);
  for (const name of Object.keys(attrs || {})) node.setAttribute(name, String(attrs[name]));
  return node;
}

function makeButton(text, label, className) {
  const node = document.createElement('button');
  node.type = 'button';
  node.className = className;
  node.textContent = text;
  node.setAttribute('aria-label', label);
  return node;
}

function makeGeometry(item) {
  const geometry = new THREE.BufferGeometry();
  geometry.setAttribute('position', new THREE.BufferAttribute(Float32Array.from(item.vertices), 3));
  geometry.setIndex(new THREE.BufferAttribute(Uint32Array.from(item.triangles), 1));
  geometry.computeVertexNormals();
  geometry.computeBoundingBox();
  geometry.computeBoundingSphere();
  return geometry;
}

/**
 * A part's material. The polygon offset pulls the part's faces a hair towards the camera, so where the part's base
 * lies on the grid (both at z = 0) the part wins the depth test and hides the grid.
 */
function partMaterial(colour, theme) {
  return new THREE.MeshStandardMaterial({
    color: new THREE.Color(partColourFor(colour, theme)),
    flatShading: true,
    metalness: 0.0,
    roughness: 0.8,
    polygonOffset: true,
    polygonOffsetFactor: -1,
    polygonOffsetUnits: -1,
  });
}

function componentMaterial(item) {
  return new THREE.MeshStandardMaterial({
    color: new THREE.Color(item.colour || COMPONENT_COLOUR),
    flatShading: true,
    transparent: true,
    opacity: typeof item.opacity === 'number' ? item.opacity : COMPONENT_OPACITY,
    depthWrite: false,
    side: THREE.DoubleSide,
  });
}

function mediaQuery(query) {
  return typeof window !== 'undefined' && typeof window.matchMedia === 'function' ? window.matchMedia(query) : null;
}

/**
 * Make the view inside `container` (the .view3d element). options.frame is the element that goes full screen (the
 * view and its buttons; default the container) and options.toolbar is where the view buttons and the Grid switch go
 * (default: none).
 * Returns {show, dispose, render, resize, snap, reset, toggleFullscreen, isFullscreen, setGrid, toggleGrid, inspect}.
 * show({parts, components}) replaces what is drawn; the old geometries and materials are disposed.
 */
export function createView(container, options = {}) {
  const frameHost = options.frame || container;
  const toolbar = options.toolbar || null;
  const raf = typeof requestAnimationFrame === 'function' ? requestAnimationFrame : (fn) => setTimeout(fn, 16);

  const renderer = new THREE.WebGLRenderer({ antialias: true, alpha: true }); // transparent: the view's own background shows
  renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
  const canvas = renderer.domElement;
  canvas.className = 'view-canvas';
  canvas.setAttribute('tabindex', '0');
  canvas.setAttribute(
    'aria-label',
    '3D view. Drag to turn, right-drag or Shift+drag to move, wheel or pinch to zoom. Keys: 1 front, 3 side, 7 top, 0 reset, F full screen, G grid.',
  );
  container.appendChild(canvas);
  let gridOn = readGridChoice(pageStorage());

  const scene = new THREE.Scene();
  scene.fog = null; // nothing in the scene hides the model
  const camera = new THREE.PerspectiveCamera(FOV_DEGREES, 1, 0.1, 100000);
  camera.up.set(0, 0, 1); // before the controls are made: OrbitControls keeps this axis up

  // The wheel is handled here, before OrbitControls sees it (see the note at the top of this file).
  const onWheel = (event) => {
    event.preventDefault();
    event.stopImmediatePropagation();
    zoomBy(wheelZoomFactor(event.deltaY, event.deltaMode));
  };
  canvas.addEventListener('wheel', onWheel, { passive: false });
  // The middle button pans; without this the browser would also start scrolling the page (autoscroll).
  const onMouseDown = (event) => { if (event.button === 1) event.preventDefault(); };
  canvas.addEventListener('mousedown', onMouseDown);

  const reducedQuery = mediaQuery(REDUCED_QUERY);
  let controls = null;
  let dragging = false;
  let userMoved = false;

  function makeControls() {
    const made = new OrbitControls(camera, canvas);
    made.enableDamping = !(reducedQuery && reducedQuery.matches);
    made.dampingFactor = DAMPING;
    made.screenSpacePanning = true;
    made.zoomToCursor = false;
    made.mouseButtons = { LEFT: THREE.MOUSE.ROTATE, MIDDLE: THREE.MOUSE.PAN, RIGHT: THREE.MOUSE.PAN };
    made.touches = { ONE: THREE.TOUCH.ROTATE, TWO: THREE.TOUCH.DOLLY_PAN };
    made.addEventListener('change', requestFrame);
    made.addEventListener('start', onStart);
    made.addEventListener('end', onEnd);
    return made;
  }

  function onStart() {
    userMoved = true;
    dragging = true;
    if (typeof canvas.focus === 'function') canvas.focus({ preventScroll: true });
    requestFrame();
  }

  function onEnd() {
    dragging = false;
    requestFrame();
  }

  const hemisphere = new THREE.HemisphereLight(0xffffff, 0x666666, 1.0);
  hemisphere.position.set(0, 0, 1);
  scene.add(hemisphere);
  const sun = new THREE.DirectionalLight(0xffffff, 2.0);
  sun.position.set(100, -150, 250);
  scene.add(sun);
  const lantern = new THREE.PointLight(0xffffff, 0, 0, 0); // no fall-off: a soft, even warm glow
  lantern.position.set(60, -90, 140);
  scene.add(lantern);
  let look = lookFor(pageTheme());
  let gridMm = gridSize(0);
  let gridZ = 0; // the grid's height: the model's base

  function applyLook() {
    look = lookFor(pageTheme());
    hemisphere.color.setHex(look.sky);
    hemisphere.groundColor.setHex(look.ground);
    hemisphere.intensity = look.hemisphere;
    sun.color.setHex(look.sun);
    sun.intensity = look.sunLevel;
    lantern.color.setHex(look.lantern);
    lantern.intensity = look.lanternLevel;
  }
  applyLook();

  const content = new THREE.Group();
  scene.add(content);
  let grid = null;
  let bounds = null; // the box of everything drawn
  let framedKey = '';
  let frame = frameFor(null, FOV_DEGREES, 1, VIEWS.iso);
  let viewName = 'iso';
  let lastGood = { position: frame.position, target: frame.target };
  let disposed = false;
  let scheduled = false;
  let expanded = false; // the in-page full view, when the browser refuses full screen

  // --- The axis guide (top-right corner) ---------------------------------------------------------------------------
  const guide = svg('svg', { class: 'axis-guide', viewBox: '-50 -50 100 100', width: 88, height: 88, role: 'group', 'aria-label': 'Axis guide: click an axis end to look along it' });
  const guideParts = {};
  const lines = {};
  for (const axis of ['x', 'y', 'z']) {
    lines[axis] = svg('line', { class: `axis-line axis-${axis}`, x1: 0, y1: 0, x2: 0, y2: 0 });
    guide.appendChild(lines[axis]);
  }
  for (const axis of ['x', 'y', 'z']) {
    for (const sign of [1, -1]) {
      const view = viewForAxisEnd(axis, sign);
      const name = `${sign > 0 ? '+' : '-'}${axis.toUpperCase()}`;
      const end = svg('g', {
        class: `axis-end axis-${axis} ${sign > 0 ? 'positive' : 'negative'}`,
        role: 'button',
        tabindex: '0',
        'aria-label': `Look from ${name} (${VIEW_WORDS[view]} view)`,
        'data-view': view,
      });
      end.appendChild(svg('circle', { r: sign > 0 ? 10 : 7 }));
      if (sign > 0) {
        const label = svg('text', { 'text-anchor': 'middle', 'dominant-baseline': 'central', 'aria-hidden': 'true' });
        label.textContent = axis.toUpperCase();
        end.appendChild(label);
      }
      end.addEventListener('click', (event) => {
        event.preventDefault();
        snap(view);
      });
      end.addEventListener('keydown', (event) => {
        if (event.key === 'Enter' || event.key === ' ') {
          event.preventDefault();
          event.stopPropagation();
          snap(view);
        }
      });
      guideParts[`${axis}${sign}`] = end;
      guide.appendChild(end);
    }
  }
  container.appendChild(guide);

  function updateGuide() {
    const ends = axisGuideLayout(camera.position.toArray(), controls.target.toArray(), [0, 0, 1]);
    for (const end of ends) {
      const x = end.x * AXIS_REACH;
      const y = -end.y * AXIS_REACH;
      const node = guideParts[`${end.axis}${end.sign}`];
      node.setAttribute('transform', `translate(${x.toFixed(2)} ${y.toFixed(2)})`);
      node.setAttribute('data-depth', end.depth.toFixed(3));
      if (end.sign > 0) {
        lines[end.axis].setAttribute('x2', x.toFixed(2));
        lines[end.axis].setAttribute('y2', y.toFixed(2));
      }
      guide.appendChild(node); // back to front: the nearest end ends up on top
    }
  }

  // --- The full-screen button (top-left corner) and the view buttons -----------------------------------------------
  const fullButton = makeButton(fullscreenText(false), fullscreenText(false), 'view-full');
  fullButton.setAttribute('aria-keyshortcuts', 'F');
  fullButton.addEventListener('click', () => toggleFullscreen());
  container.appendChild(fullButton);

  const viewButtons = [];
  if (toolbar) {
    for (const [action, text, label, key] of VIEW_BUTTONS) {
      const node = makeButton(text, label, `view-button view-${action}`);
      if (key) node.setAttribute('aria-keyshortcuts', key);
      node.addEventListener('click', () => snap(action));
      toolbar.appendChild(node);
      viewButtons.push(node);
    }
  }

  // The Grid switch: a toggle button after the view buttons, with the same look and focus ring.
  const gridButton = makeButton('Grid', gridLabel(gridOn), 'view-button view-grid');
  gridButton.setAttribute('aria-keyshortcuts', 'G');
  gridButton.addEventListener('click', () => toggleGrid());
  if (toolbar) {
    toolbar.appendChild(gridButton);
    viewButtons.push(gridButton);
  }

  function refreshGridButton() {
    gridButton.setAttribute('aria-pressed', gridOn ? 'true' : 'false');
    gridButton.setAttribute('aria-label', gridLabel(gridOn));
  }
  refreshGridButton();

  /** Show or hide the floor grid, and remember the choice in the page's local storage. */
  function setGrid(on) {
    if (disposed) return;
    gridOn = Boolean(on);
    saveGridChoice(pageStorage(), gridOn);
    if (grid) grid.visible = gridOn;
    refreshGridButton();
    requestFrame();
  }

  function toggleGrid() {
    setGrid(!gridOn);
  }

  // --- Drawing -----------------------------------------------------------------------------------------------------

  function cameraState() {
    return { position: camera.position.toArray(), target: controls.target.toArray() };
  }

  /** Put back the last good camera when the current one is not finite; fresh controls drop any broken inner state. */
  function guard() {
    const now = cameraState();
    if (cameraIsValid(now.position, now.target)) {
      lastGood = now;
      return true;
    }
    const good = cameraIsValid(lastGood.position, lastGood.target) ? lastGood : frame;
    controls.dispose();
    controls = makeControls();
    applyLimits();
    camera.position.set(...good.position);
    controls.target.set(...good.target);
    controls.update();
    return false;
  }

  function applyLimits() {
    controls.minDistance = frame.minDistance;
    controls.maxDistance = frame.maxDistance;
    controls.cursor.set(...frame.target);
    controls.maxTargetRadius = frame.radius * MAX_PAN_FACTOR;
  }

  function updateClipping() {
    const distance = length(sub(camera.position.toArray(), controls.target.toArray()));
    const clip = clippingFor(distance, frame.radius, length(frame.target), gridMm / 2);
    if (clip.near !== camera.near || clip.far !== camera.far) {
      camera.near = clip.near;
      camera.far = clip.far;
      camera.updateProjectionMatrix();
    }
  }

  function draw() {
    if (disposed) return false;
    let moving = false;
    if (controls.enableDamping) moving = controls.update();
    guard();
    updateClipping();
    renderer.render(scene, camera);
    updateGuide();
    return moving;
  }

  function tick() {
    scheduled = false;
    if (draw() || dragging) requestFrame();
  }

  function requestFrame() {
    if (scheduled || disposed) return;
    scheduled = true;
    raf(tick);
  }

  /** Draw now (and keep drawing while the damping still moves the camera). */
  function render() {
    if (draw()) requestFrame();
  }

  function zoomBy(factor) {
    const now = cameraState();
    if (!cameraIsValid(now.position, now.target)) {
      guard();
      return;
    }
    const offset = sub(now.position, now.target);
    const distance = zoomedDistance(length(offset), factor, frame.minDistance, frame.maxDistance);
    camera.position.set(...add(now.target, scale(normalize(offset), distance)));
    userMoved = true;
    controls.update();
    requestFrame();
  }

  /** Frame the model from the named view (or the current one), with the limits that keep it in view. */
  function fit(name) {
    viewName = Object.prototype.hasOwnProperty.call(VIEWS, name) ? name : viewName;
    fitAlong(VIEWS[viewName]);
  }

  /** Frame the model, centred, looking along `direction` (from the model towards the camera). */
  function fitAlong(direction) {
    frame = frameFor(bounds, camera.fov, camera.aspect, direction);
    applyLimits();
    camera.position.set(...frame.position);
    controls.target.set(...frame.target);
    camera.near = frame.near;
    camera.far = frame.far;
    camera.updateProjectionMatrix();
    controls.update();
    lastGood = cameraState();
    lantern.position.set(...add(frame.target, scale(normalize([0.4, -0.6, 1]), frame.radius * 2)));
  }

  function snap(name) {
    if (disposed) return;
    if (name === 'reset') {
      reset();
      return;
    }
    if (!Object.prototype.hasOwnProperty.call(VIEWS, name)) return;
    userMoved = false; // a new size keeps this view framed
    fit(name);
    render();
  }

  /** Back to the angled view with the whole model framed, whatever happened before. */
  function reset() {
    if (disposed) return;
    controls.dispose();
    controls = makeControls();
    userMoved = false;
    fit('iso');
    render();
  }

  function resize() {
    if (disposed) return;
    const width = Math.max(1, container.clientWidth || 0);
    const height = Math.max(1, container.clientHeight || 0);
    renderer.setSize(width, height, false);
    camera.aspect = width / height;
    camera.updateProjectionMatrix();
    // The view got another size (a resize, or full screen on or off): frame the model again. After the person turned
    // the model, it is framed from where they turned it to.
    if (!userMoved) {
      fit(viewName);
    } else {
      const now = cameraState();
      if (cameraIsValid(now.position, now.target)) fitAlong(normalize(sub(now.position, now.target)));
      else fit(viewName);
    }
    render();
  }

  function clearContent() {
    for (const child of [...content.children]) {
      content.remove(child);
      if (child.geometry) child.geometry.dispose();
      if (child.material) child.material.dispose();
    }
  }

  function disposeGrid() {
    if (!grid) return;
    scene.remove(grid);
    grid.geometry.dispose();
    for (const m of Array.isArray(grid.material) ? grid.material : [grid.material]) m.dispose();
    grid = null;
  }

  /**
   * The floor grid lies at the model's base (z = 0 for a part on the bed; lower if the model reaches below it), is
   * drawn first (renderOrder -1) and keeps the depth test, so the model hides every grid line behind or under it.
   */
  function replaceGrid(size, baseZ = gridZ) {
    disposeGrid();
    gridMm = size;
    gridZ = Number.isFinite(baseZ) ? baseZ : 0;
    grid = new THREE.GridHelper(size, size / GRID_STEP_MM, look.gridCentre, look.gridLine);
    grid.rotation.x = Math.PI / 2; // GridHelper lies in XZ; turn it onto the XY bed
    grid.position.set(0, 0, gridZ);
    grid.renderOrder = -1;
    for (const m of Array.isArray(grid.material) ? grid.material : [grid.material]) {
      m.depthTest = true;
      m.depthWrite = true;
    }
    grid.visible = gridOn;
    scene.add(grid);
  }

  /** New part colours for the theme on screen (Light keeps the server's, Dark lightens them). */
  function recolourParts() {
    const theme = pageTheme();
    for (const child of content.children) {
      if (!child.userData || !child.userData.isPart) continue;
      if (child.material) child.material.dispose();
      child.material = partMaterial(child.userData.colour, theme);
    }
  }

  function show(meshes) {
    if (disposed) return;
    clearContent();
    const parts = ((meshes && meshes.parts) || []).filter(meshIsUsable);
    const components = ((meshes && meshes.components) || []).filter(meshIsUsable);
    const theme = pageTheme();
    for (const item of parts) {
      const mesh = new THREE.Mesh(makeGeometry(item), partMaterial(item.colour, theme));
      mesh.name = String(item.name || 'part');
      mesh.userData = { isPart: true, colour: item.colour };
      content.add(mesh);
    }
    for (const item of components) {
      const mesh = new THREE.Mesh(makeGeometry(item), componentMaterial(item));
      mesh.name = String(item.name || 'component');
      mesh.renderOrder = 1;
      content.add(mesh);
    }
    const partBox = boundsOf(parts);
    const extent = partBox ? Math.max(...partBox.min.slice(0, 2).map(Math.abs), ...partBox.max.slice(0, 2).map(Math.abs)) : 0;
    bounds = boundsOf([...parts, ...components]);
    replaceGrid(gridSize(extent), bounds ? Math.min(0, bounds.min[2]) : 0);
    const key = bounds ? [...bounds.min, ...bounds.max].map((n) => n.toFixed(2)).join(',') : '';
    if (key !== framedKey) { // a new model (or a changed one): frame it; the same model keeps the person's view
      framedKey = key;
      userMoved = false;
      fit('iso');
    }
    render();
  }

  // --- Full screen ---------------------------------------------------------------------------------------------------

  function nativeFullscreen() {
    return document.fullscreenElement === frameHost || document.webkitFullscreenElement === frameHost;
  }

  function isFullscreen() {
    return nativeFullscreen() || expanded;
  }

  function refreshFullscreen() {
    const on = isFullscreen();
    const text = fullscreenText(on);
    fullButton.textContent = text;
    fullButton.setAttribute('aria-label', text);
    if (frameHost.classList) {
      frameHost.classList.toggle('is-full', on);
      frameHost.classList.toggle('view-expanded', expanded);
    }
    if (document.body && document.body.classList) document.body.classList.toggle('view-expanded-open', expanded);
    resize();
  }

  function setExpanded(on) {
    expanded = Boolean(on);
    refreshFullscreen();
    if (expanded && typeof fullButton.focus === 'function') fullButton.focus({ preventScroll: true });
  }

  function toggleFullscreen() {
    if (disposed) return;
    if (nativeFullscreen()) {
      const exit = document.exitFullscreen || document.webkitExitFullscreen;
      if (exit) Promise.resolve(exit.call(document)).catch(() => {});
      return;
    }
    if (expanded) {
      setExpanded(false);
      return;
    }
    const request = frameHost.requestFullscreen || frameHost.webkitRequestFullscreen;
    if (typeof request !== 'function') {
      setExpanded(true);
      return;
    }
    try {
      Promise.resolve(request.call(frameHost)).catch(() => setExpanded(true));
    } catch (error) {
      setExpanded(true);
    }
  }

  const onFullscreenChange = () => refreshFullscreen();
  const onFullscreenError = () => { if (!nativeFullscreen()) setExpanded(true); };
  for (const name of ['fullscreenchange', 'webkitfullscreenchange']) document.addEventListener(name, onFullscreenChange);
  for (const name of ['fullscreenerror', 'webkitfullscreenerror']) document.addEventListener(name, onFullscreenError);
  const onEscape = (event) => {
    if (event.key === 'Escape' && expanded) {
      event.preventDefault();
      event.stopImmediatePropagation();
      setExpanded(false);
    }
  };
  document.addEventListener('keydown', onEscape, true);

  // --- Keyboard: 1 front, 3 side, 7 top, 0 reset, F full screen, G grid (while the view or its buttons have the focus)
  const onKey = (event) => {
    const action = shortcutFor(event);
    if (!action) return;
    event.preventDefault();
    if (action === 'fullscreen') toggleFullscreen();
    else if (action === 'grid') toggleGrid();
    else snap(action);
  };
  frameHost.addEventListener('keydown', onKey);

  // --- Watching the page ----------------------------------------------------------------------------------------------
  controls = makeControls();
  // A theme change while the view is open: new light, grid and part colours at once.
  const relook = () => { applyLook(); replaceGrid(gridMm); recolourParts(); requestFrame(); };
  const themeWatch = typeof MutationObserver === 'function' ? new MutationObserver(relook) : null;
  if (themeWatch) themeWatch.observe(document.documentElement, { attributes: true, attributeFilter: ['data-theme'] });
  // System follows the computer: a change there changes the view too.
  const darkQuery = mediaQuery(DARK_QUERY);
  if (darkQuery && typeof darkQuery.addEventListener === 'function') darkQuery.addEventListener('change', relook);
  // Reduced motion: no damping, so the model stops the moment the pointer does.
  const onMotion = () => { controls.enableDamping = !(reducedQuery && reducedQuery.matches); };
  if (reducedQuery && typeof reducedQuery.addEventListener === 'function') reducedQuery.addEventListener('change', onMotion);
  const observer = typeof ResizeObserver === 'function' ? new ResizeObserver(() => resize()) : null;
  if (observer) observer.observe(container);
  else window.addEventListener('resize', resize);
  fit('iso');
  resize();

  function dispose() {
    if (disposed) return;
    if (nativeFullscreen()) {
      const exit = document.exitFullscreen || document.webkitExitFullscreen;
      if (exit) Promise.resolve(exit.call(document)).catch(() => {});
    }
    if (expanded) setExpanded(false);
    clearContent();
    disposeGrid();
    disposed = true;
    if (themeWatch) themeWatch.disconnect();
    if (darkQuery && typeof darkQuery.removeEventListener === 'function') darkQuery.removeEventListener('change', relook);
    if (reducedQuery && typeof reducedQuery.removeEventListener === 'function') reducedQuery.removeEventListener('change', onMotion);
    for (const name of ['fullscreenchange', 'webkitfullscreenchange']) document.removeEventListener(name, onFullscreenChange);
    for (const name of ['fullscreenerror', 'webkitfullscreenerror']) document.removeEventListener(name, onFullscreenError);
    document.removeEventListener('keydown', onEscape, true);
    frameHost.removeEventListener('keydown', onKey);
    canvas.removeEventListener('wheel', onWheel);
    canvas.removeEventListener('mousedown', onMouseDown);
    controls.dispose();
    if (observer) observer.disconnect();
    else window.removeEventListener('resize', resize);
    renderer.dispose();
    for (const node of [canvas, guide, fullButton, ...viewButtons]) {
      if (node.parentNode) node.parentNode.removeChild(node);
    }
  }

  /** For tests and debugging: the live objects and the current framing. */
  function inspect() {
    return { scene, camera, controls, canvas, guide, fullButton, gridButton, grid, gridOn, content, bounds, viewButtons, frame, viewName, ...cameraState() };
  }

  return { show, dispose, render, resize, snap, reset, toggleFullscreen, isFullscreen, setGrid, toggleGrid, inspect };
}
