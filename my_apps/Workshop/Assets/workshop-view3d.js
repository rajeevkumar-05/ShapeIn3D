// The Workshop's 3D view: three.js 0.160.0 through the page's import map. Loaded with import() inside try, so a
// missing three.js leaves the rest of the page working. Millimetres, +Z up, a 10 mm grid on the bed.
//
// The parts keep the colours the server sends (the same ones preview.html uses). The Workpiece and the other
// components are see-through in the Workshop's own component colour, whatever colour the server names for them.
import * as THREE from 'three';
import { OrbitControls } from 'three/addons/controls/OrbitControls.js';

export const COMPONENT_COLOUR = '#0891b2';
export const COMPONENT_OPACITY = 0.3;
export const GRID_STEP_MM = 10;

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
  return true;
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

function partMaterial(colour) {
  return new THREE.MeshStandardMaterial({
    color: new THREE.Color(colour || '#4c78a8'),
    flatShading: true,
    metalness: 0.0,
    roughness: 0.8,
  });
}

function componentMaterial(item) {
  return new THREE.MeshStandardMaterial({
    color: new THREE.Color(COMPONENT_COLOUR),
    flatShading: true,
    transparent: true,
    opacity: typeof item.opacity === 'number' ? item.opacity : COMPONENT_OPACITY,
    depthWrite: false,
    side: THREE.DoubleSide,
  });
}

/**
 * Make the view inside `container` (an element). Returns {show, dispose, render, resize}.
 * show({parts, components}) replaces what is drawn; the old geometries and materials are disposed.
 */
export function createView(container) {
  const renderer = new THREE.WebGLRenderer({ antialias: true, alpha: true }); // transparent: the view's own background shows
  renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
  container.appendChild(renderer.domElement);

  const scene = new THREE.Scene();
  const camera = new THREE.PerspectiveCamera(45, 1, 0.1, 100000);
  camera.up.set(0, 0, 1); // before the controls are made
  camera.position.set(150, -200, 150);

  const controls = new OrbitControls(camera, renderer.domElement);
  controls.enableDamping = false;
  controls.target.set(0, 0, 0);

  const hemisphere = new THREE.HemisphereLight(0xffffff, 0x666666, 1.0);
  hemisphere.position.set(0, 0, 1);
  scene.add(hemisphere);
  const sun = new THREE.DirectionalLight(0xffffff, 2.0);
  sun.position.set(100, -150, 250);
  scene.add(sun);

  const content = new THREE.Group();
  scene.add(content);
  let grid = null;
  let frame = null; // the box of everything drawn; the camera frames it until the person moves the view
  let framedKey = '';
  let userMoved = false;
  let disposed = false;

  function render() {
    if (!disposed) renderer.render(scene, camera);
  }

  function resize() {
    if (disposed) return;
    const width = Math.max(1, container.clientWidth);
    const height = Math.max(1, container.clientHeight);
    renderer.setSize(width, height, false);
    camera.aspect = width / height;
    camera.updateProjectionMatrix();
    if (frame && !userMoved) fit(frame); // the view got another size: frame the model again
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

  function replaceGrid(size) {
    disposeGrid();
    grid = new THREE.GridHelper(size, size / GRID_STEP_MM, 0x888888, 0xbbbbbb);
    grid.rotation.x = Math.PI / 2; // GridHelper lies in XZ; turn it onto the XY bed
    scene.add(grid);
  }

  function fit(box) {
    const centre = box.getCenter(new THREE.Vector3());
    const radius = Math.max(box.getBoundingSphere(new THREE.Sphere()).radius, 5);
    // Fit the whole model in the narrower of the two view angles, so a tall or a narrow view still shows all of it.
    const vertical = (camera.fov * Math.PI) / 180;
    const horizontal = 2 * Math.atan(Math.tan(vertical / 2) * camera.aspect);
    const distance = (radius / Math.sin(Math.min(vertical, horizontal) / 2)) * 1.1;
    const direction = new THREE.Vector3(0.6, -0.9, 0.7).normalize();
    camera.position.copy(centre).addScaledVector(direction, distance);
    camera.near = Math.max(distance / 1000, 0.01);
    camera.far = distance * 100 + 1000;
    camera.updateProjectionMatrix();
    controls.target.copy(centre);
    controls.update();
  }

  function show(meshes) {
    if (disposed) return;
    clearContent();
    const box = new THREE.Box3();
    const all = new THREE.Box3();
    for (const item of (meshes && meshes.parts) || []) {
      if (!meshIsUsable(item)) continue;
      const mesh = new THREE.Mesh(makeGeometry(item), partMaterial(item.colour));
      mesh.name = String(item.name || 'part');
      content.add(mesh);
      box.union(mesh.geometry.boundingBox);
      all.union(mesh.geometry.boundingBox);
    }
    for (const item of (meshes && meshes.components) || []) {
      if (!meshIsUsable(item)) continue;
      const mesh = new THREE.Mesh(makeGeometry(item), componentMaterial(item));
      mesh.name = String(item.name || 'component');
      mesh.renderOrder = 1;
      content.add(mesh);
      all.union(mesh.geometry.boundingBox);
    }
    let extent = 0;
    if (!box.isEmpty()) {
      extent = Math.max(
        Math.abs(box.min.x), Math.abs(box.max.x), Math.abs(box.min.y), Math.abs(box.max.y));
    }
    replaceGrid(gridSize(extent));
    if (all.isEmpty()) {
      frame = null;
      framedKey = '';
    } else {
      frame = all;
      const key = [...all.min.toArray(), ...all.max.toArray()].map((n) => n.toFixed(2)).join(',');
      if (key !== framedKey) { // a new model (or a changed one): frame it; the same model keeps the person's view
        framedKey = key;
        userMoved = false;
        fit(all);
      }
    }
    render();
  }

  controls.addEventListener('change', render);
  controls.addEventListener('start', () => { userMoved = true; });
  const observer = typeof ResizeObserver === 'function' ? new ResizeObserver(resize) : null;
  if (observer) observer.observe(container);
  else window.addEventListener('resize', resize);
  resize();

  function dispose() {
    if (disposed) return;
    clearContent();
    disposeGrid();
    disposed = true;
    controls.removeEventListener('change', render);
    controls.dispose();
    if (observer) observer.disconnect();
    else window.removeEventListener('resize', resize);
    renderer.dispose();
    if (renderer.domElement.parentNode) renderer.domElement.parentNode.removeChild(renderer.domElement);
  }

  return { show, dispose, render, resize };
}
