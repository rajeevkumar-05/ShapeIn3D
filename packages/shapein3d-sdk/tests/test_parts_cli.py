"""shapein3d.parts command line: ``python -m shapein3d.parts blocks`` and ``check <folder>``. Offline, no API key.

The check tests write pack folders in a temporary directory from the designs of ``test_parts_check``: the pen holder
and the wall hook need the geometry-mesh extra (their parts need Booleans); a single box does not, so the command's
files, exit codes and errors are also covered without the engine.
"""

import base64
import contextlib
import importlib
import importlib.util
import io
import json
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

from shapein3d.contracts import LengthUnit
from shapein3d.exporters import MeshExportError, MeshExportErrorCode
from shapein3d.geometry import GeometryKernelError, GeometryKernelErrorCode, Mesh3D, MeshFileFormat, read_mesh
from shapein3d.parts import BLOCKS, RULES, Finding, _report
from shapein3d.parts._cli import blocks_json, blocks_text, main
from shapein3d.parts._preview import IMPORT_MAP, THREE_VERSION, _script_json
from shapein3d.parts._report import finding_line
from test_parts_check import BOX, design, pen_holder, wall_hook

ENGINES = all(importlib.util.find_spec(name) is not None for name in ("numpy", "trimesh", "manifold3d"))
NEEDS_ENGINES = unittest.skipUnless(ENGINES, "needs the geometry-mesh extra (numpy, trimesh, manifold3d)")
CUBE_INSIDE = [{"name": "cube", "shape": "box", "size": [2, 2, 2], "at": [0, 0, 4], "source": "test"}]
DATA = re.compile(r'<script type="application/json" id="shapein3d-meshes">(.*?)</script>', re.DOTALL)
IMPORT_MAP_TAG = re.compile(r'<script type="importmap">(.*?)</script>', re.DOTALL)


def run(*argv: str) -> tuple[int, str, str]:
    """Run the command line in this process: (exit code, stdout, stderr)."""
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = main(list(argv))
    return code, out.getvalue(), err.getvalue()


def run_module(*argv: str) -> subprocess.CompletedProcess[str]:
    """Run ``python -m shapein3d.parts`` in a fresh interpreter."""
    return subprocess.run([sys.executable, "-m", "shapein3d.parts", *argv], capture_output=True, text=True, timeout=600, check=False)


def make_pack(root: Path, name: str, content: dict[str, Any] | str) -> Path:
    folder = root / name
    folder.mkdir()
    text = content if isinstance(content, str) else json.dumps(content, indent=2)
    (folder / "design.json").write_text(text, encoding="utf-8")
    return folder


def files(folder: Path) -> set[str]:
    return {path.name for path in folder.iterdir()}


def report_of(folder: Path) -> list[str]:
    return (folder / "report.txt").read_text(encoding="utf-8").splitlines()


def page_of(folder: Path) -> tuple[str, dict[str, Any]]:
    """The preview page and the mesh data it embeds."""
    page = (folder / "preview.html").read_text(encoding="utf-8")
    match = DATA.search(page)
    assert match is not None, "the page embeds no mesh data"
    return page, json.loads(match.group(1))


def stl(data: bytes) -> Mesh3D:
    return read_mesh(data, format=MeshFileFormat.STL, unit=LengthUnit.MM)


def size(mesh: Mesh3D) -> tuple[float, float, float]:
    bounds = mesh.bounds
    assert bounds is not None
    low, high = bounds.min_corner, bounds.max_corner
    return (high.x - low.x, high.y - low.y, high.z - low.z)


class PackTestCase(unittest.TestCase):
    def setUp(self) -> None:
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)

    def assertSize(self, mesh: Mesh3D, expected: tuple[float, float, float]) -> None:
        for got, want in zip(size(mesh), expected, strict=True):
            self.assertAlmostEqual(got, want, delta=1e-4)  # binary STL stores float32

    def assertPreview(self, folder: Path, summary: str, size_line: str) -> dict[str, Any]:
        """The page loads three.js 0.160.0 from jsdelivr through the import map and needs nothing else."""
        page, data = page_of(folder)
        tag = IMPORT_MAP_TAG.search(page)
        assert tag is not None
        self.assertEqual(json.loads(tag.group(1)), IMPORT_MAP)
        self.assertEqual(
            IMPORT_MAP["imports"],
            {
                "three": "https://cdn.jsdelivr.net/npm/three@0.160.0/build/three.module.js",
                "three/addons/": "https://cdn.jsdelivr.net/npm/three@0.160.0/examples/jsm/",
            },
        )
        self.assertIn("import { STLLoader } from 'three/addons/loaders/STLLoader.js';", page)
        self.assertIn("import { OrbitControls } from 'three/addons/controls/OrbitControls.js';", page)
        self.assertEqual(set(re.findall(r"https?://[^\s\"'<>]+", page)), set(IMPORT_MAP["imports"].values()))
        self.assertNotRegex(page, r"""\s(?:src|href)\s*=""")  # no other file: the styles, the script and the meshes are inline
        verdict = "pass" if summary == "PASSES EVERY CHECK" else "fail"
        self.assertIn(f'<p id="summary" class="{verdict}">{summary}</p>', page)
        self.assertIn(f'<p id="size">{size_line}</p>', page)
        return data


class BlocksCommandTests(unittest.TestCase):
    def test_blocks_lists_every_block_and_rule_with_its_fields_and_descriptions(self) -> None:
        code, out, err = run("blocks")
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(out, blocks_text())
        lines = out.splitlines()
        for block in BLOCKS:
            with self.subTest(block=block.name):
                start = lines.index(f"{block.name} ({block.kind}): {block.description}")
                for offset, field in enumerate(block.fields, start=1):
                    need = "required" if field.required else f"default {field.default}" if field.default is not None else "optional"
                    self.assertRegex(lines[start + offset], rf"^  {re.escape(field.name)} +{re.escape(f'{field.value}, {need}. {field.description}')}$")
        for rule in RULES:
            with self.subTest(rule=rule.name):
                start = lines.index(f"{rule.name} ({rule.applies}): {rule.description}")
                for offset, field in enumerate(rule.fields, start=1):
                    need = "required" if field.required else "optional"
                    self.assertRegex(lines[start + offset], rf"^  {re.escape(field.name)} +{re.escape(f'{field.value}, {need}. {field.description}')}$")
        field_lines = [line for line in lines if line.startswith("  ")]
        self.assertEqual(len(field_lines), sum(len(block.fields) for block in BLOCKS) + sum(len(rule.fields) for rule in RULES))

    def test_blocks_json_is_the_same_list(self) -> None:
        code, out, err = run("blocks", "--json")
        self.assertEqual((code, err), (0, ""))
        data = json.loads(out)
        self.assertEqual(data, blocks_json())
        self.assertEqual(data["blocks"], [block.model_dump(mode="json") for block in BLOCKS])
        self.assertEqual(data["rules"], [rule.model_dump(mode="json") for rule in RULES])
        self.assertEqual([block["name"] for block in data["blocks"]], ["box", "cylinder", "tube", "shell", "arm", "standoff", "hole", "slot", "cutout"])
        self.assertEqual(len(data["rules"]), 9)

    def test_python_dash_m_runs_the_command_line_and_importing_it_runs_nothing(self) -> None:
        completed = run_module("blocks")
        self.assertEqual((completed.returncode, completed.stderr), (0, ""))
        self.assertEqual(completed.stdout, blocks_text())
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            importlib.import_module("shapein3d.parts.__main__")
        self.assertEqual(out.getvalue(), "")

    def test_a_usage_error_exits_with_2(self) -> None:
        for argv in ([], ["build"], ["check"]):
            with self.subTest(argv=argv), self.assertRaises(SystemExit) as caught, contextlib.redirect_stderr(io.StringIO()):
                main(argv)
            self.assertEqual(caught.exception.code, 2)


class CheckErrorTests(PackTestCase):
    """A missing or invalid folder or design: exit 2, one line on stderr, nothing on stdout, nothing written."""

    def assertOneLineError(self, argv: tuple[str, ...], *words: str) -> str:
        code, out, err = run(*argv)
        self.assertEqual((code, out), (2, ""))
        self.assertTrue(err.startswith("error: ") and err.endswith("\n") and err.count("\n") == 1, err)
        for word in words:
            self.assertIn(word, err)
        return err

    def test_a_missing_folder(self) -> None:
        self.assertOneLineError(("check", str(self.root / "OB9_missing")), "does not exist", "OB9_missing")

    def test_a_file_instead_of_a_folder(self) -> None:
        path = self.root / "design.json"
        path.write_text("{}", encoding="utf-8")
        self.assertOneLineError(("check", str(path)), "is not a folder")

    def test_a_folder_without_a_design(self) -> None:
        folder = self.root / "OB1_empty"
        folder.mkdir()
        self.assertOneLineError(("check", str(folder)), "has no design.json")
        self.assertEqual(files(folder), set())

    def test_a_broken_design_json(self) -> None:
        folder = make_pack(self.root, "OB1_broken", '{"name": "broken", "parts": [}')
        self.assertOneLineError(("check", str(folder)), "is not a valid design (1 problem)", "line 1, column")
        self.assertEqual(files(folder), {"design.json"})

    def test_an_invalid_design_lists_its_problems_on_one_line(self) -> None:
        features = [{"block": "sphere", "at": [0, 0, 0]}, {"block": "box", "at": [0, 0, 0]}]
        folder = make_pack(self.root, "OB1_invalid", {"name": "invalid", "parts": [{"name": "body", "features": features}]})
        err = self.assertOneLineError(("check", str(folder)), "(2 problems)", "parts[0].features[0].block:", '"sphere" is not a block')
        self.assertIn('parts[0].features[1].size: "size" is missing (in mm)', err)
        many = [{"block": "box", "size": [1, 1, 1]} for _ in range(7)]  # each misses "at"
        folder = make_pack(self.root, "OB2_many", {"name": "many", "parts": [{"name": "body", "features": many}]})
        self.assertOneLineError(("check", str(folder)), "(7 problems)", "; and 2 more")

    def test_an_error_is_never_a_traceback(self) -> None:
        broken = make_pack(self.root, "OB1_broken", "[1, 2")
        for folder in (self.root / "OB9_missing", broken):
            with self.subTest(folder=folder.name):
                completed = run_module("check", str(folder))
                self.assertEqual((completed.returncode, completed.stdout), (2, ""))
                self.assertEqual(len(completed.stderr.splitlines()), 1, completed.stderr)
                self.assertTrue(completed.stderr.startswith("error: "))
                self.assertNotIn("Traceback", completed.stderr)

    def test_an_output_that_cannot_be_written(self) -> None:
        folder = make_pack(self.root, "OB1_box", design(BOX))
        (folder / "report.txt").write_text("PASSES EVERY CHECK\n", encoding="utf-8")  # from an earlier run
        (folder / "preview.html").mkdir()  # a folder where the page should go
        self.assertOneLineError(("check", str(folder)), "cannot write", "preview.html")
        self.assertEqual(files(folder), {"design.json", "part.stl", "preview.html"})  # no report.txt: the run did not finish


class CheckCommandTests(PackTestCase):
    """The files and exit codes of check. These designs need no Boolean, so the engine is not needed."""

    def test_a_passing_design(self) -> None:
        folder = make_pack(self.root, "OB1_box", design(BOX))
        (folder / "part_NOT_OK.stl").write_bytes(b"from an earlier run")
        code, out, err = run("check", str(folder))
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(files(folder), {"design.json", "report.txt", "part.stl", "preview.html"})
        self.assertEqual(report_of(folder), ["PASSES EVERY CHECK"])
        self.assertEqual(out.splitlines(), ["PASSES EVERY CHECK", f"Wrote report.txt, part.stl and preview.html in {folder}. Removed the old part_NOT_OK.stl."])
        part = (folder / "part.stl").read_bytes()
        self.assertSize(stl(part), (20, 20, 10))
        data = self.assertPreview(folder, "PASSES EVERY CHECK", "Size: 20.00 x 20.00 x 10.00 mm")
        self.assertEqual([(p["name"], p["color"]) for p in data["parts"]], [("body", "#4c78a8")])
        self.assertEqual(base64.b64decode(data["parts"][0]["stl"]), part)  # one part: the same mesh as part.stl
        self.assertEqual(data["components"], [])

    def test_a_failing_design(self) -> None:
        folder = make_pack(self.root, "OB1_box", design(BOX, components=CUBE_INSIDE))
        (folder / "part.stl").write_bytes(b"from an earlier run")
        code, out, err = run("check", str(folder))
        self.assertEqual((code, err), (1, ""))
        self.assertEqual(files(folder), {"design.json", "report.txt", "part_NOT_OK.stl", "preview.html"})
        expected = [
            "FAILS: 1 findings",
            'no_collision: component "cube" collides with part "body": it is inside it or they share volume (more than 0.001 mm); give it room',
        ]
        self.assertEqual(report_of(folder), expected)
        self.assertEqual(out.splitlines()[:2], expected)
        self.assertIn("Removed the old part.stl.", out)
        self.assertSize(stl((folder / "part_NOT_OK.stl").read_bytes()), (20, 20, 10))
        data = self.assertPreview(folder, "FAILS: 1 findings", "Size: 20.00 x 20.00 x 10.00 mm")
        (component,) = data["components"]
        self.assertEqual(component["name"], "cube")
        self.assertSize(stl(base64.b64decode(component["stl"])), (2, 2, 2))
        self.assertEqual((data["componentColor"], data["componentOpacity"]), ("#22c55e", 0.3))
        self.assertIn("1 component(s), see-through green: cube", (folder / "preview.html").read_text(encoding="utf-8"))

    def test_each_part_has_its_own_colour(self) -> None:
        lid = {"name": "lid", "features": [{"block": "box", "size": [20, 20, 2], "at": [30, 0, 0]}]}
        folder = make_pack(self.root, "OB1_two_boxes", {"name": "two_boxes", "parts": [{"name": "body", "features": [BOX]}, lid]})
        code, _, err = run("check", str(folder))
        self.assertEqual((code, err), (0, ""))
        merged = stl((folder / "part.stl").read_bytes())
        self.assertEqual(merged.face_count, 24)  # both boxes, merged
        self.assertSize(merged, (50, 20, 10))
        data = self.assertPreview(folder, "PASSES EVERY CHECK", "Size of all 2 parts as placed: 50.00 x 20.00 x 10.00 mm")
        self.assertEqual([(p["name"], p["color"]) for p in data["parts"]], [("body", "#4c78a8"), ("lid", "#f58518")])
        self.assertSize(stl(base64.b64decode(data["parts"][1]["stl"])), (20, 20, 2))
        page = (folder / "preview.html").read_text(encoding="utf-8")
        self.assertIn("part body: 20.00 x 20.00 x 10.00 mm", page)
        self.assertIn("part lid: 20.00 x 20.00 x 2.00 mm", page)

    def test_json_prints_the_report_as_well(self) -> None:
        folder = make_pack(self.root, "OB1_box", design(BOX, components=CUBE_INSIDE))
        code, out, err = run("check", str(folder), "--json")
        self.assertEqual((code, err), (1, ""))
        report = json.loads(out)  # stdout is the JSON report and nothing else
        self.assertEqual(report["summary"], report_of(folder)[0])
        self.assertEqual(
            {key: report[key] for key in ("design", "ok", "summary", "stl", "written", "removed")},
            {
                "design": "test",
                "ok": False,
                "summary": "FAILS: 1 findings",
                "stl": "part_NOT_OK.stl",
                "written": ["report.txt", "part_NOT_OK.stl", "preview.html"],
                "removed": [],
            },
        )
        (finding,) = report["findings"]
        self.assertEqual(
            {key: finding[key] for key in ("rule", "involved", "measured", "required", "unit")},
            {"rule": "no_collision", "involved": ["cube", "body"], "measured": None, "required": None, "unit": None},
        )
        self.assertEqual(report["parts"], [{"name": "body", "built": True, "size": [20.0, 20.0, 10.0]}])

    def test_the_same_design_gives_the_same_files(self) -> None:
        folder = make_pack(self.root, "OB1_box", design(BOX, components=CUBE_INSIDE))
        run("check", str(folder))
        first = {name: (folder / name).read_bytes() for name in files(folder)}
        run("check", str(folder))
        self.assertEqual({name: (folder / name).read_bytes() for name in files(folder)}, first)

    def test_a_design_with_no_part_built(self) -> None:
        folder = make_pack(self.root, "OB1_holed", design(BOX, {"block": "hole", "diameter": 3, "depth": 10, "at": [0, 0, 0]}))
        for name in ("part.stl", "part_NOT_OK.stl"):
            (folder / name).write_bytes(b"from an earlier run")
        unavailable = GeometryKernelError(GeometryKernelErrorCode.KERNEL_UNAVAILABLE)
        with mock.patch("shapein3d.parts._build.TrimeshManifoldKernel", side_effect=unavailable):
            code, out, err = run("check", str(folder))
        self.assertEqual((code, err), (1, ""))
        self.assertEqual(files(folder), {"design.json", "report.txt", "preview.html"})  # neither STL: nothing was built
        lines = report_of(folder)
        self.assertEqual(lines[0], "FAILS: 1 findings")
        self.assertTrue(lines[1].startswith('build: could not verify part "body": it was not built (engine_unavailable'), lines[1])
        self.assertIn("Removed the old part.stl and part_NOT_OK.stl.", out)
        data = self.assertPreview(folder, "FAILS: 1 findings", "No part was built, so there is no size to show.")
        self.assertEqual(data["parts"], [])
        self.assertIn('<span class="swatch missing"></span>part body: not built', (folder / "preview.html").read_text(encoding="utf-8"))

    def test_an_export_that_fails_is_a_finding(self) -> None:
        folder = make_pack(self.root, "OB1_box", design(BOX))
        export = _report.export_mesh

        def refuse_strict(mesh: Any, fmt: Any, *, options: Any = None, limits: Any = None) -> Any:
            if options is None or not options.allow_invalid:
                raise MeshExportError(MeshExportErrorCode.INVALID_MESH)
            return export(mesh, fmt, options=options, limits=limits)

        with mock.patch.object(_report, "export_mesh", refuse_strict):
            code, _, _ = run("check", str(folder))
        self.assertEqual(code, 1)
        self.assertEqual(files(folder), {"design.json", "report.txt", "part_NOT_OK.stl", "preview.html"})
        lines = report_of(folder)
        self.assertEqual(lines[0], "FAILS: 1 findings")
        self.assertTrue(lines[1].startswith("export: could not export the parts to part.stl: the STL exporter reported invalid_mesh"), lines[1])


@NEEDS_ENGINES
class EverydayPackTests(PackTestCase):
    """The pen holder (passes) and the wall hook with a weak arm (fails), as pack folders."""

    def test_the_pen_holder_passes(self) -> None:
        folder = make_pack(self.root, "OB1_pen_holder", pen_holder(11))
        code, out, err = run("check", str(folder))
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(files(folder), {"design.json", "report.txt", "part.stl", "preview.html"})
        self.assertEqual(report_of(folder), ["PASSES EVERY CHECK"])
        self.assertEqual(out.splitlines()[0], "PASSES EVERY CHECK")
        part = (folder / "part.stl").read_bytes()
        self.assertSize(stl(part), (56, 56, 60))
        data = self.assertPreview(folder, "PASSES EVERY CHECK", "Size: 56.00 x 56.00 x 60.00 mm")
        self.assertEqual(base64.b64decode(data["parts"][0]["stl"]), part)
        self.assertEqual([component["name"] for component in data["components"]], [f"pen_{k}" for k in range(1, 7)])
        for component in data["components"]:
            self.assertSize(stl(base64.b64decode(component["stl"])), (10, 10, 140))

    def test_the_weak_wall_hook_fails(self) -> None:
        folder = make_pack(self.root, "OB2_wall_hook", wall_hook(4))
        (folder / "part.stl").write_bytes(b"from an earlier run")
        code, out, err = run("check", str(folder))
        self.assertEqual((code, err), (1, ""))
        self.assertEqual(files(folder), {"design.json", "report.txt", "part_NOT_OK.stl", "preview.html"})
        lines = report_of(folder)
        self.assertEqual(len(lines), 2)
        self.assertEqual(lines[0], "FAILS: 1 findings")
        self.assertTrue(lines[1].startswith('strength: the arm (parts[0].features[2]) of part "hook" is too weak for rules[0]: 50 N'), lines[1])
        self.assertTrue(lines[1].endswith("(measured 50 MPa, required at most 20 MPa)"), lines[1])
        self.assertEqual(out.splitlines()[:2], lines)
        self.assertSize(stl((folder / "part_NOT_OK.stl").read_bytes()), (30, 42, 60))
        self.assertPreview(folder, "FAILS: 1 findings", "Size: 30.00 x 42.00 x 60.00 mm")


class ReportTextTests(unittest.TestCase):
    """How a finding reads on its line, and how the page keeps its data inert."""

    @staticmethod
    def finding(measured: float | None, required: float | None, unit: str | None, message: str = "too much") -> Finding:
        return Finding(rule="test", involved=(), message=message, measured=measured, required=required, unit=unit)

    def test_measured_and_required_values(self) -> None:
        cases = [
            ((50.0, 20.0, "MPa"), "test: too much (measured 50 MPa, required at most 20 MPa)"),
            ((0.43, 0.8, "mm"), "test: too much (measured 0.43 mm, required at least 0.8 mm)"),
            ((2.0, 1.0, "pieces"), "test: too much (measured 2 pieces, required at most 1 piece)"),
            ((0.0, 4.0, "holes"), "test: too much (measured 0 holes, required at least 4 holes)"),
            ((None, 0.05, "mm"), "test: too much (required 0.05 mm)"),
            ((None, None, None), "test: too much"),
        ]
        for (measured, required, unit), line in cases:
            with self.subTest(line=line):
                self.assertEqual(finding_line(self.finding(measured, required, unit)), line)

    def test_a_finding_stays_on_one_line(self) -> None:
        self.assertEqual(finding_line(self.finding(None, None, None, "cannot read\r\nC:\\a\nb\tc")), "test: cannot read C:\\a b c")

    def test_the_page_data_cannot_end_its_script_element(self) -> None:
        text = _script_json({"name": "</script><!-- & -->"})
        self.assertFalse({"<", ">", "&"} & set(text))
        self.assertEqual(json.loads(text), {"name": "</script><!-- & -->"})
        self.assertEqual(THREE_VERSION, "0.160.0")


if __name__ == "__main__":
    unittest.main()
