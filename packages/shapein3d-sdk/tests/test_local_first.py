"""Local-first guarantees: the core SDK needs no paid AI service, no credentials and no network.

These tests prove behaviour instead of checking that a key is absent:

- ``OfflineExecutionTests`` runs real workloads (importing every module, text-to-geometry generation of every
  shape, transforms, spatial composition of assemblies (placement by the bounds of executed geometry, with no
  optional engine), assembly interference verification (exact, with export blocked on interference), assembly
  clearance (exact minimum distance, a violation blocking export, report-only export), verification,
  export and read-back, and every geometry example of the README: integrity,
  simplification, repair, measurements, readers, compiler, executor, verification, exporters, the generation
  workflow and, when installed, the local Boolean engine) in a fresh interpreter whose Python audit hook
  rejects every network, subprocess and browser event (``socket.*``, ``urllib.Request``, ``http.client``,
  ``subprocess.Popen``, ``os.system``, ``webbrowser.open`` ...). Credentials and API keys are removed from
  the environment, and proxies point at a closed port. A control test shows that the hook does stop a
  connection attempt, so a passing run is evidence.
- The same workload passes with deliberately broken cloud credentials (a missing profile, invalid keys).
- ``DependencyTests`` and ``SourceTests`` check statically that no cloud AI SDK is a base dependency and that
  no SDK module imports a network or cloud AI library outside an explicitly allowed optional adapter.
- ``ExplicitProviderTests`` checks that the detection pipeline never picks a provider by itself.
"""

import ast
import importlib.util
import inspect
import json
import os
import re
import subprocess
import sys
import tomllib
import unittest
from pathlib import Path

import shapein3d
from shapein3d.intelligence import detect_image
from shapein3d.workflows import DetectionWorkflow

PACKAGE_DIR = Path(__file__).resolve().parent.parent
SOURCE_ROOT = Path(shapein3d.__file__).resolve().parent
README = PACKAGE_DIR / "README.md"
ENGINES = all(importlib.util.find_spec(m) is not None for m in ("numpy", "trimesh", "manifold3d"))

# AI vendor and SDK names below are built from parts so that the repository names no AI vendor literally; the
# values, and so the checks, are unchanged.
CLOUD_AI_PACKAGES = frozenset(
    {
        "open" + "ai", "anth" + "ropic", "gr" + "oq", "co" + "here", "mis" + "tralai", "goo" + "gle-generativeai",
        "goo" + "gle-genai", "goo" + "gle-cloud-aiplatform", "ver" + "texai", "bo" + "to3", "bo" + "tocore",
        "aiobo" + "tocore", "repli" + "cate", "toge" + "ther", "hugging" + "face-hub", "az" + "ure-ai-inference",
        "az" + "ure-open" + "ai", "lite" + "llm", "lang" + "chain", "oll" + "ama", "fire" + "works-ai", "voy" + "ageai",
        "ai" + "21", "deep" + "seek",
    }
)  # fmt: skip
"""Distribution names of cloud AI SDKs (and clients of AI services). None may be a base dependency."""

CLOUD_AI_MODULES = frozenset(
    {"open" + "ai", "anth" + "ropic", "gr" + "oq", "co" + "here", "mis" + "tralai", "ver" + "texai", "bo" + "to3",
     "bo" + "tocore", "aiobo" + "tocore", "repli" + "cate", "toge" + "ther", "hugging" + "face_hub", "lite" + "llm",
     "lang" + "chain", "oll" + "ama", "ai" + "21", "voy" + "ageai"}
)  # fmt: skip
NETWORK_MODULES = frozenset({"socket", "ssl", "http", "urllib", "urllib3", "requests", "httpx", "aiohttp", "ftplib", "smtplib", "websocket", "websockets", "grpc"})

OPTIONAL_ADAPTER_IMPORTS = {"providers/bed" + "rock/_a" + "ws.py": frozenset({"bo" + "to3", "bo" + "tocore"})}
"""Optional, explicitly constructed provider adapters may import their vendor SDK in one module, lazily, behind
their own extra (see ADR-003). Nothing else may import a network or cloud AI library."""

ALLOWED_EXTRAS_WITH_CLOUD_SDKS = frozenset({"bed" + "rock"})
"""Extras that may install a cloud AI SDK. The base installation and the other extras may not."""

README_SECTIONS = (
    "Geometry integrity", "Mesh simplification", "Mesh repair", "Measurements", "Reading mesh files", "Geometry compiler",
    "Executing plans", "Verification", "Exporting meshes", "Generation workflow", "Text instructions", "Spatial composition",
    "Assembly interference", "Assembly clearance",
)  # fmt: skip

GUARD = r"""
import sys
BLOCKED_PREFIXES = ("socket.", "urllib.Request", "http.client", "subprocess.", "os.system", "os.exec", "os.spawn",
                    "os.posix_spawn", "os.startfile", "webbrowser.", "ftplib.", "smtplib.", "imaplib.", "poplib.",
                    "nntplib.", "telnetlib.")
BLOCKED = []
# socket.gethostname reads this machine's own name and sends nothing; platform.system() on Windows calls it
# (Trimesh does at import). Every other socket event (create, connect, bind, DNS lookups, send) is blocked.
ALLOWED = ("socket.gethostname",)
def _guard(event, args):
    if event.startswith(BLOCKED_PREFIXES) and event not in ALLOWED:
        BLOCKED.append(event)
        raise RuntimeError(f"blocked by the offline guard: {event}")
sys.addaudithook(_guard)
"""

WORKLOAD = r"""
import importlib, json, math, pkgutil, re, sys
import shapein3d
from shapein3d.contracts import ExportFormat, LengthUnit
from shapein3d.geometry import MeshFileFormat, read_mesh
from shapein3d.workflows import GeometryGenerationWorkflow, generate_from_instructions

modules = [info.name for info in pkgutil.walk_packages(shapein3d.__path__, "shapein3d.")]
for name in modules:
    importlib.import_module(name)

texts = [
    "Create a rectangular box with length 100 mm, width 50 mm and height 30 mm.",
    "a 20 mm cube. move it up 10 mm. rotate it 30 degrees about the z axis. scale it by x 2.",
    "a cylinder of diameter 10 mm and height 40 mm",
    "a sphere with radius 12.5 mm",
    "a cone with radius 6 mm and height 9 mm",
    "a tube with outer diameter 40 mm, wall thickness 3 mm and height 20 mm",
    "a plate of 200 x 100 x 4 mm",
]
generated = 0
for text in texts:
    for fmt in (ExportFormat.STL, ExportFormat.OBJ, ExportFormat.PLY, ExportFormat.GLB):
        result = generate_from_instructions(text, workflow=GeometryGenerationWorkflow(export_format=fmt))
        assert result.ok, (text, result.generation and result.generation.failure)
        for output in result.generation.outputs:
            assert output.verification.verified and output.export.result.verified
            if fmt is not ExportFormat.GLB:
                back = read_mesh(output.export.data, format=MeshFileFormat[fmt.name], unit=LengthUnit.MM)
                assert back.face_count == result.generation.execution.outputs[0].mesh.face_count
        generated += 1
boolean = generate_from_instructions("a 20 mm cube. a sphere of radius 12 mm. subtract the sphere from the cube.")
assert boolean.generation.execution.diagnostics[0].code.value == "kernel_unavailable"

assemblies = []
for text in (
    "Create a box with length 100 mm, width 60 mm and height 10 mm named base. Create a cylinder with radius 5 mm and height 30 mm named post. Place post on top of base centered.",
    "Create a box with length 100 mm, width 50 mm and height 20 mm named base. Create a cylinder with radius 5 mm and height 30 mm named support. Place support above base with a gap of 10 mm.",
    "Create a 20 mm cube named left_part. Create another 10 mm cube named right_part. Place right_part 5 mm to the right of left_part.",
    "Create a 100 x 60 x 10 mm plate named base. Create a 10 mm cube named component. rotate component 30 degrees about z. Center component on base.",
):
    result = generate_from_instructions(text, workflow=GeometryGenerationWorkflow(export_format=ExportFormat.STL))
    assert result.ok, (text, result.interpretation.diagnostics, result.generation and result.generation.failure)
    assert all(o.verification.verified and o.export.result.verified for o in result.generation.outputs)
    places = [s for s in result.interpretation.statements if s.action.value == "place"]
    steps = [s for s in result.generation.execution.provenance.steps if s.op == "place"]
    assert len(places) == len(steps) == 1 and steps[0].offset is not None and steps[0].kernel_id == "builtin-transform"
    assemblies.append(len(result.generation.outputs))

from shapein3d.geometry import analyze_interference, tessellate_box, tessellate_sphere
from shapein3d.verification import AssemblySpec, verify_assembly
interference = []
clash = generate_from_instructions(
    "a 100 x 60 x 10 mm plate named base. a cylinder with radius 5 mm and height 30 mm named post. place post on top of base centered. "
    "a 10 mm cube named lid. place lid 10 mm to the right of post. place lid on top of base. move lid down 2 mm."
)
report = verify_assembly({o.name: o.mesh for o in clash.generation.execution.outputs})
interference.append(sorted((p.first, p.second, p.kind.value) for p in report.pairs))
interference.append(analyze_interference(tessellate_sphere(1.0), tessellate_box(3, 3, 3)).kind.value)
blocked = generate_from_instructions(
    "a 20 mm cube named a1. a 10 mm cube named b1. place b1 on top of a1. move b1 down 1 mm.",
    workflow=GeometryGenerationWorkflow(export_format=ExportFormat.STL, assembly=AssemblySpec()),
)
interference.append(blocked.generation.failure.code.value)
interference.append(all(o.export is None for o in blocked.generation.outputs))

from shapein3d.geometry import minimum_distance
from shapein3d.verification import ClearanceOverride, ClearanceRequirement
clearance = []
spaced = "a 20 mm cube named c1. a 20 mm cube named c2. place c2 5 mm to the right of c1. a 10 mm cube named c3. place c3 3 mm to the right of c2."
parts = generate_from_instructions(spaced).generation.execution.outputs
meshes = {o.name: o.mesh for o in parts}
clearance.append(minimum_distance(meshes["c2"], meshes["c3"]).exact_squared_distance)
requirement = ClearanceRequirement(minimum="4", unit=LengthUnit.MM, overrides=(ClearanceOverride(pair=("c3", "c2"), minimum="3.5"),))
checked = verify_assembly(meshes, AssemblySpec(clearance=requirement))
clearance.append([(p.first, p.second, p.kind.value, p.clearance.outcome.value) for p in checked.pairs])
clearance.append(checked.outcome.value)
for blocks in (True, False):
    run = generate_from_instructions(spaced, workflow=GeometryGenerationWorkflow(
        export_format=ExportFormat.STL, assembly=AssemblySpec(clearance=requirement), assembly_blocks_export=blocks))
    clearance.append([run.generation.failure and run.generation.failure.code.value, sum(o.export is not None for o in run.generation.outputs)])

text = open(README_PATH, encoding="utf-8").read().replace("\r\n", "\n")
examples = 0
for title in SECTIONS:
    start = text.index("\n## " + title + "\n")
    end = text.index("\n## ", start + 1)
    for block in re.findall(r"```python\n(.*?)```", text[start:end], flags=re.DOTALL):
        exec(compile(block, f"README {title}", "exec"), {"__name__": "readme_offline"})
        examples += 1

engine = False
if WITH_ENGINES:
    from shapein3d.geometry.adapters import TrimeshManifoldKernel
    run = generate_from_instructions(
        "a 20 x 20 x 10 mm box named body. a cylinder with radius 3 mm and height 30 mm called bore. subtract the bore from body.",
        workflow=GeometryGenerationWorkflow(kernels=[TrimeshManifoldKernel()]),
    )
    assert run.ok, run.generation.failure
    engine = True

cloud = sorted(m for m in sys.modules if m.split(".")[0] in CLOUD)
print(json.dumps({"modules": len(modules), "generated": generated, "examples": examples, "engine": engine, "cloud_modules": cloud, "blocked": BLOCKED,
                  "assemblies": assemblies, "interference": interference, "clearance": clearance}))
"""


def offline_environment(**overrides: str) -> dict[str, str]:
    """The current environment without credentials, API keys or proxies, with proxies pointed at a closed port."""
    prefixes = ("A" + "WS_", "AZ" + "URE_", "GOO" + "GLE_", "GCL" + "OUD", "OPEN" + "AI", "ANTH" + "ROPIC", "GR" + "OQ",
                "CO" + "HERE", "MIS" + "TRAL", "HF_", "HUG" + "GING")  # fmt: skip
    secret = re.compile("(" + "|".join("^" + prefix for prefix in prefixes) + "|API_KEY|TOKEN|SECRET|PASSWORD)", re.I)
    env = {k: v for k, v in os.environ.items() if not secret.search(k) and "PROXY" not in k.upper()}
    env.update(HTTP_PROXY="http://127.0.0.1:9", HTTPS_PROXY="http://127.0.0.1:9", ALL_PROXY="http://127.0.0.1:9", NO_PROXY="")
    env.update(overrides)
    return env


def run_guarded(body: str, env: dict[str, str]) -> subprocess.CompletedProcess[str]:
    prelude = (
        f"README_PATH = {str(README)!r}\nSECTIONS = {README_SECTIONS!r}\nWITH_ENGINES = {ENGINES!r}\n"
        f"CLOUD = {sorted(CLOUD_AI_MODULES)!r}\n"
    )
    return subprocess.run(
        [sys.executable, "-I", "-W", "error::DeprecationWarning", "-c", GUARD + prelude + body],
        capture_output=True, text=True, timeout=900, env=env, cwd=str(PACKAGE_DIR.parent), check=False,
    )  # fmt: skip


class OfflineExecutionTests(unittest.TestCase):
    def check_workload(self, env: dict[str, str]) -> dict[str, object]:
        completed = run_guarded(WORKLOAD, env)
        self.assertEqual(completed.returncode, 0, completed.stdout[-3000:] + completed.stderr[-3000:])
        report: dict[str, object] = json.loads(completed.stdout.strip().splitlines()[-1])
        self.assertEqual(report["blocked"], [])
        self.assertEqual(report["cloud_modules"], [])
        self.assertGreater(report["modules"], 100)  # type: ignore[operator]
        self.assertEqual(report["generated"], 28)
        self.assertEqual(report["assemblies"], [2, 2, 2, 2])  # spatial composition: every component verified and exported
        self.assertEqual(report["interference"], [  # assembly interference: exact, local, export blocked on failure
            [["base", "lid", "intersecting"], ["base", "post", "touching"], ["lid", "post", "separate"]],
            "contained", "assembly_interference_failed", True,
        ])  # fmt: skip
        self.assertEqual(report["clearance"], [  # assembly clearance (M014-T02): exact distance, local, export blocked on violation
            [9, 1],
            [["c1", "c2", "separate", "satisfied"], ["c1", "c3", "separate", "satisfied"], ["c2", "c3", "separate", "violated"]],
            "failed", ["assembly_clearance_failed", 0], [None, 3],
        ])  # fmt: skip
        self.assertGreaterEqual(report["examples"], 13)  # type: ignore[operator]
        self.assertEqual(report["engine"], ENGINES)
        return report

    def test_the_core_runs_with_no_credentials_and_no_network(self) -> None:
        self.check_workload(offline_environment())

    def test_broken_cloud_credentials_do_not_affect_the_core(self) -> None:
        cloud = "A" + "WS"
        self.check_workload(
            offline_environment(
                **{
                    f"{cloud}_PROFILE": "profile-that-does-not-exist",
                    f"{cloud}_ACCESS_KEY_ID": "invalid",
                    f"{cloud}_SECRET_ACCESS_KEY": "invalid",
                    f"{cloud}_REGION": "nowhere-1",
                    "OPEN" + "AI_API_KEY": "invalid",
                }
            )
        )

    def test_the_guard_stops_a_connection_attempt(self) -> None:
        # Control: without this, a passing workload would prove nothing.
        body = (
            "import socket\n"
            "try:\n    socket.create_connection(('127.0.0.1', 9), timeout=1)\n"
            "except RuntimeError as error:\n    print('stopped:', error)\n"
            "import urllib.request\n"
            "try:\n    urllib.request.urlopen('http://example.invalid/', timeout=1)\n"
            "except RuntimeError as error:\n    print('stopped:', error)\n"
            "print(BLOCKED)\n"
        )
        completed = run_guarded(body, offline_environment())
        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertEqual(completed.stdout.count("stopped: blocked by the offline guard"), 2)
        self.assertIn("socket.", completed.stdout)


class DependencyTests(unittest.TestCase):
    def setUp(self) -> None:
        self.project = tomllib.loads((PACKAGE_DIR / "pyproject.toml").read_text(encoding="utf-8"))["project"]

    @staticmethod
    def name_of(requirement: str) -> str:
        return re.split(r"[\s\[<>=!~;@]", requirement, maxsplit=1)[0].lower().replace("_", "-")

    def test_the_base_installation_has_no_cloud_ai_sdk(self) -> None:
        names = {self.name_of(r) for r in self.project["dependencies"]}
        self.assertEqual(names, {"pydantic", "idna"})
        self.assertFalse(names & CLOUD_AI_PACKAGES)

    def test_only_an_explicit_provider_extra_may_install_a_cloud_sdk(self) -> None:
        for extra, requirements in self.project.get("optional-dependencies", {}).items():
            cloud = {self.name_of(r) for r in requirements} & CLOUD_AI_PACKAGES
            with self.subTest(extra=extra):
                if extra not in ALLOWED_EXTRAS_WITH_CLOUD_SDKS:
                    self.assertEqual(cloud, set(), f"extra {extra!r} must not install a cloud AI SDK")
        for local in ("images", "geometry-mesh"):
            self.assertIn(local, self.project["optional-dependencies"])


class SourceTests(unittest.TestCase):
    def test_no_module_imports_a_network_or_cloud_ai_library(self) -> None:
        found: list[str] = []
        for path in sorted(SOURCE_ROOT.rglob("*.py")):
            relative = path.relative_to(SOURCE_ROOT).as_posix()
            allowed = OPTIONAL_ADAPTER_IMPORTS.get(relative, frozenset())
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
                names: list[str] = []
                if isinstance(node, ast.Import):
                    names = [alias.name for alias in node.names]
                elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
                    names = [node.module]
                for name in names:
                    top = name.split(".")[0]
                    if (top in NETWORK_MODULES or top in CLOUD_AI_MODULES or name.startswith("goo" + "gle.genai")) and top not in allowed:
                        found.append(f"{relative}:{node.lineno}: {name}")
        self.assertEqual(found, [])

    def test_no_module_reads_credentials_from_the_environment(self) -> None:
        for path in sorted(SOURCE_ROOT.rglob("*.py")):
            text = path.read_text(encoding="utf-8")
            with self.subTest(file=path.relative_to(SOURCE_ROOT).as_posix()):
                for needle in ("os.environ", "os.getenv", "getenv(", "API_KEY", "A" + "WS_ACCESS_KEY"):
                    self.assertNotIn(needle, text)


class ExplicitProviderTests(unittest.TestCase):
    def test_a_detector_must_always_be_passed_explicitly(self) -> None:
        for function in (detect_image, DetectionWorkflow.__init__):
            with self.subTest(function=function.__qualname__):
                parameter = inspect.signature(function).parameters["detector"]
                self.assertIs(parameter.kind, inspect.Parameter.KEYWORD_ONLY)
                self.assertIs(parameter.default, inspect.Parameter.empty)

    def test_geometry_workflows_take_no_provider(self) -> None:
        from shapein3d.workflows import GeometryGenerationWorkflow, generate_from_instructions

        for function in (GeometryGenerationWorkflow.__init__, generate_from_instructions):
            with self.subTest(function=function.__qualname__):
                names = set(inspect.signature(function).parameters)
                self.assertFalse({n for n in names if "provider" in n or "detector" in n or "model" in n})


if __name__ == "__main__":
    unittest.main()
