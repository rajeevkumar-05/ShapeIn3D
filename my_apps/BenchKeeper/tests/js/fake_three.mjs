// A stand-in for the parts of three.js 0.160 and its OrbitControls that workshop-view3d.js uses, so the view's camera
// rules run in Node without a browser or a GPU. The stand-in OrbitControls turns the camera around its target the
// way the real one does (Z up, 2π per view height of drag) and can also reproduce the real one's broken zoom step.
export const DoubleSide = 2;
export const MOUSE = { LEFT: 0, MIDDLE: 1, RIGHT: 2, ROTATE: 0, DOLLY: 1, PAN: 2 };
export const TOUCH = { ROTATE: 0, PAN: 1, DOLLY_PAN: 2, DOLLY_ROTATE: 3 };

export class Vector3 {
  constructor(x = 0, y = 0, z = 0) { this.x = x; this.y = y; this.z = z; }
  set(x, y, z) { this.x = x; this.y = y; this.z = z; return this; }
  copy(v) { return this.set(v.x, v.y, v.z); }
  clone() { return new Vector3(this.x, this.y, this.z); }
  toArray() { return [this.x, this.y, this.z]; }
}

export class Color {
  constructor(value) { this.value = value; }
  setHex(hex) { this.value = hex; return this; }
}

class Node3D {
  constructor() {
    this.position = new Vector3();
    this.children = [];
    this.rotation = { x: 0, y: 0, z: 0 };
    this.visible = true;
    this.renderOrder = 0;
    this.userData = {};
  }
  add(child) { this.children.push(child); }
  remove(child) { this.children = this.children.filter((c) => c !== child); }
}

export class Scene extends Node3D {
  constructor() { super(); this.fog = 'not set'; } // the real default is null; the view must set it itself
}
export class Group extends Node3D {}

class Light extends Node3D {
  constructor(colour, second, intensity) {
    super();
    this.color = new Color(colour);
    this.groundColor = new Color(second);
    this.intensity = intensity;
  }
}
export class HemisphereLight extends Light {}
export class DirectionalLight extends Light {}
export class PointLight extends Light {}

export class PerspectiveCamera extends Node3D {
  constructor(fov, aspect, near, far) {
    super();
    Object.assign(this, { fov, aspect, near, far, isPerspectiveCamera: true });
    this.up = new Vector3(0, 1, 0);
    this.projectionUpdates = 0;
  }
  updateProjectionMatrix() { this.projectionUpdates += 1; }
  lookAt() {}
}

export class BufferAttribute { constructor(array, size) { this.array = array; this.itemSize = size; } }
export class BufferGeometry {
  constructor() { this.disposed = false; }
  setAttribute(name, attribute) { this[name] = attribute; }
  setIndex(index) { this.index = index; }
  computeVertexNormals() {}
  computeBoundingBox() {}
  computeBoundingSphere() {}
  dispose() { this.disposed = true; }
}
export class MeshStandardMaterial {
  constructor(options) { Object.assign(this, options); this.disposed = false; }
  dispose() { this.disposed = true; }
}
export class Mesh extends Node3D {
  constructor(geometry, material) { super(); this.geometry = geometry; this.material = material; }
}
export class GridHelper extends Node3D {
  constructor(size, divisions) {
    super();
    this.size = size;
    this.divisions = divisions;
    this.geometry = new BufferGeometry();
    this.material = new MeshStandardMaterial({});
  }
}

export class WebGLRenderer {
  constructor() {
    this.domElement = document.createElement('canvas');
    this.frames = [];
  }
  setPixelRatio(ratio) { this.ratio = ratio; }
  setSize(width, height) { this.size = [width, height]; }
  render(scene, camera) { this.frames.push({ position: camera.position.toArray(), near: camera.near, far: camera.far }); }
  dispose() { this.disposed = true; }
}

const sub = (a, b) => [a[0] - b[0], a[1] - b[1], a[2] - b[2]];
const len = (a) => Math.hypot(a[0], a[1], a[2]);

export class OrbitControls {
  static made = [];

  constructor(camera, domElement) {
    this.object = camera;
    this.domElement = domElement;
    this.target = new Vector3();
    this.cursor = new Vector3();
    this.minDistance = 0;
    this.maxDistance = Infinity;
    this.minTargetRadius = 0;
    this.maxTargetRadius = Infinity;
    this.enableDamping = false;
    this.dampingFactor = 0.05;
    this.listeners = {};
    this.disposed = false;
    this.pending = { theta: 0, phi: 0 };
    OrbitControls.made.push(this);
  }

  static get current() { return OrbitControls.made[OrbitControls.made.length - 1]; }

  addEventListener(type, fn) { (this.listeners[type] ||= []).push(fn); }
  removeEventListener(type, fn) { this.listeners[type] = (this.listeners[type] || []).filter((f) => f !== fn); }
  dispatchEvent(event) { for (const fn of [...(this.listeners[event.type] || [])]) fn(event); }
  dispose() { this.disposed = true; this.listeners = {}; }

  /** Like the real update: turn by the pending angles around the target (Z up), keep the distance in its limits. */
  update() {
    const position = this.object.position.toArray();
    const target = this.target.toArray();
    const offset = sub(position, target);
    let radius = len(offset);
    if (!Number.isFinite(radius)) return false;
    let theta = Math.atan2(offset[1], offset[0]);
    let phi = Math.acos(Math.max(-1, Math.min(1, offset[2] / (radius || 1))));
    const share = this.enableDamping ? this.dampingFactor : 1;
    theta += this.pending.theta * share;
    phi = Math.max(1e-6, Math.min(Math.PI - 1e-6, phi + this.pending.phi * share));
    if (this.enableDamping) {
      this.pending.theta *= 1 - this.dampingFactor;
      this.pending.phi *= 1 - this.dampingFactor;
      if (Math.abs(this.pending.theta) + Math.abs(this.pending.phi) < 1e-5) this.pending = { theta: 0, phi: 0 };
    } else {
      this.pending = { theta: 0, phi: 0 };
    }
    radius = Math.max(this.minDistance, Math.min(this.maxDistance, radius));
    const next = [
      target[0] + radius * Math.sin(phi) * Math.cos(theta),
      target[1] + radius * Math.sin(phi) * Math.sin(theta),
      target[2] + radius * Math.cos(phi),
    ];
    const moved = len(sub(next, position)) > 1e-9;
    this.object.position.set(...next);
    if (moved) this.dispatchEvent({ type: 'change' });
    return moved;
  }

  // --- What a person does, as the real controls would see it -------------------------------------------------------

  /** A click: pointer down and up without moving. The real controls change nothing. */
  click() {
    this.dispatchEvent({ type: 'start' });
    this.dispatchEvent({ type: 'end' });
  }

  /** A left-button drag of dx, dy pixels in a view `height` pixels high, in `steps` pointer moves. */
  drag(dx, dy, height = 400, steps = 10) {
    this.dispatchEvent({ type: 'start' });
    for (let i = 0; i < steps; i += 1) {
      this.pending.theta -= (2 * Math.PI * (dx / steps)) / height;
      this.pending.phi -= (2 * Math.PI * (dy / steps)) / height;
      this.update();
    }
    this.dispatchEvent({ type: 'end' });
  }

  /** What 0.160's dolly does at a device pixel ratio below 1: the scale becomes 0 or Infinity and the camera NaN. */
  brokenZoom() {
    this.dispatchEvent({ type: 'start' });
    this.object.position.set(Number.NaN, Number.NaN, Number.NaN);
    this.dispatchEvent({ type: 'change' });
    this.dispatchEvent({ type: 'end' });
  }
}
