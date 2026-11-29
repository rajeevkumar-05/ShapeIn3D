"""``preview.html``: one self-contained page that shows a checked design with three.js.

The page loads three.js 0.160.0 from cdn.jsdelivr.net through an import map (``three``, and ``three/addons/`` for
``STLLoader`` and ``OrbitControls`` from its ``examples/jsm`` folder). It holds every mesh itself, as binary STL in
base64, so it opens by double-click with no server; only three.js comes from the network. Each part has its own
colour, each component is a see-through green shape, and the mouse turns, zooms and pans the view. A panel shows the
report's first line, the design's name and each part's size in mm. Z is up, as in the SDK frame, and the grid is the
bed (z = 0) in 10 mm squares, centred on the origin.

Every value from the design is escaped for HTML. The mesh data is JSON, with ``<``, ``>`` and ``&`` escaped, in a
``<script type="application/json">`` element, which the browser never runs. The same inputs give the same page.
"""

import base64
import html
import json
from collections.abc import Mapping

from shapein3d.geometry import Mesh3D
from shapein3d.parts._design import Design
from shapein3d.parts._measure import box_of
from shapein3d.parts._report import PASSES, size_of, size_text

THREE_VERSION = "0.160.0"
"""The three.js release the page loads."""
THREE_CDN = f"https://cdn.jsdelivr.net/npm/three@{THREE_VERSION}/"
IMPORT_MAP = {"imports": {"three": f"{THREE_CDN}build/three.module.js", "three/addons/": f"{THREE_CDN}examples/jsm/"}}
"""Where the page's ``import`` statements find three.js and its addons."""
PART_COLOURS = ("#4c78a8", "#f58518", "#b279a2", "#e45756", "#eeca3b", "#9d755d", "#ff9da6", "#bab0ac")
"""The parts' colours, by position in the design, repeated after the eighth. None is green, the components' colour."""
COMPONENT_COLOUR = "#22c55e"
COMPONENT_OPACITY = 0.3

_LOADING = (
    f"Loading three.js {THREE_VERSION} from cdn.jsdelivr.net. If this message stays, the browser could not load it: "
    "the 3D view needs an internet connection; the meshes are in this page."
)

_STYLE = """\
html, body { margin: 0; height: 100%; overflow: hidden; background: #f3f4f6; color: #111827;
  font: 14px/1.45 system-ui, -apple-system, "Segoe UI", Roboto, sans-serif; }
#view { position: fixed; inset: 0; }
#panel { position: fixed; top: 12px; left: 12px; box-sizing: border-box; max-width: min(460px, calc(100% - 24px));
  max-height: calc(100% - 24px); overflow: auto; padding: 12px 14px; border-radius: 8px;
  background: rgba(255, 255, 255, 0.92); box-shadow: 0 1px 4px rgba(0, 0, 0, 0.25); }
#summary { margin: 0 0 8px; padding: 6px 10px; border-radius: 6px; font-weight: 700; }
#summary.pass { background: #dcfce7; color: #14532d; }
#summary.fail { background: #fee2e2; color: #7f1d1d; }
h1 { margin: 0 0 4px; font-size: 16px; }
p { margin: 4px 0; }
ul { margin: 6px 0; padding: 0; list-style: none; }
li { margin: 3px 0; }
.swatch { display: inline-block; width: 12px; height: 12px; margin-right: 6px; border: 1px solid rgba(0, 0, 0, 0.3);
  border-radius: 3px; vertical-align: -1px; }
.swatch.missing { background: repeating-linear-gradient(45deg, #ffffff 0 2px, #9ca3af 2px 4px); }
#note { color: #4b5563; font-size: 12px; }
"""

_SCRIPT = """\
import * as THREE from 'three';
import { STLLoader } from 'three/addons/loaders/STLLoader.js';
import { OrbitControls } from 'three/addons/controls/OrbitControls.js';

const note = document.getElementById('note');
const view = document.getElementById('view');
const data = JSON.parse(document.getElementById('shapein3d-meshes').textContent);

function decode(base64) {
  const text = atob(base64);
  const bytes = new Uint8Array(text.length);
  for (let i = 0; i < text.length; i += 1) bytes[i] = text.charCodeAt(i);
  return bytes.buffer;
}

try {
  const scene = new THREE.Scene();
  scene.background = new THREE.Color(0xf3f4f6);
  const loader = new STLLoader();
  const bounds = new THREE.Box3();

  for (const part of data.parts) {
    const material = new THREE.MeshStandardMaterial({ color: part.color, roughness: 0.6, metalness: 0.0 });
    const mesh = new THREE.Mesh(loader.parse(decode(part.stl)), material);
    mesh.name = part.name;
    scene.add(mesh);
    bounds.expandByObject(mesh);
  }
  for (const component of data.components) {
    const material = new THREE.MeshStandardMaterial({
      color: data.componentColor, transparent: true, opacity: data.componentOpacity, depthWrite: false, side: THREE.DoubleSide,
    });
    const mesh = new THREE.Mesh(loader.parse(decode(component.stl)), material);
    mesh.name = component.name;
    scene.add(mesh);
    bounds.expandByObject(mesh);
  }
  if (bounds.isEmpty()) bounds.set(new THREE.Vector3(-25, -25, 0), new THREE.Vector3(25, 25, 25));

  const centre = bounds.getCenter(new THREE.Vector3());
  const radius = Math.max(bounds.getSize(new THREE.Vector3()).length() / 2, 1);

  // The SDK frame is Z up. OrbitControls turns about camera.up, so it is set before the controls are made.
  const camera = new THREE.PerspectiveCamera(40, 1, radius / 100, radius * 100);
  camera.up.set(0, 0, 1);
  const distance = (1.2 * radius) / Math.sin(THREE.MathUtils.degToRad(camera.fov / 2));
  camera.position.copy(centre).addScaledVector(new THREE.Vector3(1, -1.5, 1).normalize(), distance);

  const sky = new THREE.HemisphereLight(0xffffff, 0x9ca3af, 2.0);
  sky.position.set(0, 0, 1);  // the light's default up is +Y
  scene.add(sky);
  const sun = new THREE.DirectionalLight(0xffffff, 2.0);
  sun.position.set(1, -2, 3);
  scene.add(sun);

  // The bed (z = 0) in 10 mm squares, centred on the origin, so that its darker lines are the x and y axes.
  const reach = Math.max(Math.abs(bounds.min.x), Math.abs(bounds.max.x), Math.abs(bounds.min.y), Math.abs(bounds.max.y), 10);
  const half = 10 * Math.ceil((1.2 * reach) / 10);
  const grid = new THREE.GridHelper(2 * half, (2 * half) / 10, 0x6b7280, 0xd1d5db);
  grid.rotation.x = Math.PI / 2;  // GridHelper lies in the x-z plane; this turns it onto the x-y plane
  scene.add(grid);

  const renderer = new THREE.WebGLRenderer({ antialias: true });
  renderer.setPixelRatio(window.devicePixelRatio);
  view.appendChild(renderer.domElement);

  const controls = new OrbitControls(camera, renderer.domElement);
  controls.target.copy(centre);
  controls.minDistance = radius / 20;
  controls.maxDistance = radius * 20;
  controls.update();

  const render = () => renderer.render(scene, camera);
  const resize = () => {
    const width = Math.max(view.clientWidth, 1);
    const height = Math.max(view.clientHeight, 1);
    camera.aspect = width / height;
    camera.updateProjectionMatrix();
    renderer.setSize(width, height);
    render();
  };
  controls.addEventListener('change', render);
  window.addEventListener('resize', resize);
  resize();
  note.textContent = 'Drag to turn, scroll to zoom, right-drag to pan. Z is up; the grid is the bed (z = 0) in 10 mm squares, '
    + 'and its darker lines are the x and y axes.';
} catch (error) {
  note.textContent = 'The 3D view could not start: ' + error.message;
}
"""


def preview_html(
    design: Design, summary: str, built: Mapping[str, Mesh3D], parts: Mapping[str, bytes], components: Mapping[str, bytes]
) -> str:
    """The preview page of a checked design.

    Args:
        design: The design that was checked; its part names give the order and the colours.
        summary: The report's first line.
        built: Each part that was built, by name (their sizes).
        parts: Each part to show, by name, as binary STL.
        components: Each component to show, by name, as binary STL.
    """
    rows: list[str] = []
    shown: list[dict[str, str]] = []
    for index, part in enumerate(design.parts):
        colour, name = PART_COLOURS[index % len(PART_COLOURS)], part.name
        if name not in built:
            rows.append(f'<li><span class="swatch missing"></span>part {_text(name)}: not built</li>\n')
            continue
        missing = "" if name in parts else " (not shown: it could not be exported)"
        swatch = f'<span class="swatch" style="background:{colour}"></span>'
        rows.append(f"<li>{swatch}part {_text(name)}: {_text(size_text(size_of(built[name])))}{missing}</li>\n")
        if name in parts:
            shown.append({"name": name, "color": colour, "stl": _base64(parts[name])})
    if components:
        swatch = f'<span class="swatch" style="background:{COMPONENT_COLOUR};opacity:0.5"></span>'
        names = ", ".join(_text(name) for name in components)
        rows.append(f"<li>{swatch}{len(components)} component(s), see-through green: {names}</li>\n")
    data = {
        "componentColor": COMPONENT_COLOUR,
        "componentOpacity": COMPONENT_OPACITY,
        "parts": shown,
        "components": [{"name": name, "stl": _base64(stl)} for name, stl in components.items()],
    }
    verdict = "pass" if summary == PASSES else "fail"
    return (
        "<!DOCTYPE html>\n"
        '<html lang="en">\n'
        "<head>\n"
        '<meta charset="utf-8">\n'
        '<meta name="viewport" content="width=device-width, initial-scale=1">\n'
        f"<title>{_text(design.name)}: {_text(summary)}</title>\n"
        f"<style>\n{_STYLE}</style>\n"
        f'<script type="importmap">\n{json.dumps(IMPORT_MAP, indent=2)}\n</script>\n'
        "</head>\n"
        "<body>\n"
        '<div id="view"></div>\n'
        '<div id="panel">\n'
        f'<p id="summary" class="{verdict}">{_text(summary)}</p>\n'
        f"<h1>{_text(design.name)}</h1>\n"
        f'<p id="size">{_text(_size_line(built))}</p>\n'
        f'<ul id="legend">\n{"".join(rows)}</ul>\n'
        f'<p id="note">{_text(_LOADING)}</p>\n'
        "</div>\n"
        f'<script type="application/json" id="shapein3d-meshes">{_script_json(data)}</script>\n'
        f'<script type="module">\n{_SCRIPT}</script>\n'
        "</body>\n"
        "</html>\n"
    )


def _size_line(built: Mapping[str, Mesh3D]) -> str:
    """The size of the one built part, or of all built parts as placed."""
    if not built:
        return "No part was built, so there is no size to show."
    if len(built) == 1:
        (mesh,) = built.values()
        return f"Size: {size_text(size_of(mesh))}"
    boxes = [box_of(mesh) for mesh in built.values()]
    low = [min(box[0][axis] for box in boxes) for axis in range(3)]
    high = [max(box[1][axis] for box in boxes) for axis in range(3)]
    overall = (high[0] - low[0], high[1] - low[1], high[2] - low[2])
    return f"Size of all {len(built)} parts as placed: {size_text(overall)}"


def _text(value: str) -> str:
    return html.escape(value, quote=True)


def _base64(data: bytes) -> str:
    return base64.b64encode(data).decode("ascii")


def _script_json(data: object) -> str:
    """JSON that cannot end its ``<script>`` element or start a comment or an entity in it."""
    text = json.dumps(data, separators=(",", ":"))
    return text.replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")
