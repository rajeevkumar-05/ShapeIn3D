"""Tests of the rule-based instruction parser (``shapein3d.instructions``) and ``generate_from_instructions``."""

import importlib.util
import math
import random
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from shapein3d.compiler import BoxNode, ConeNode, CylinderNode, RotateNode, ScaleNode, SphereNode, TranslateNode, TubeNode, compile_geometry  # noqa: E402
from shapein3d.contracts import LengthUnit  # noqa: E402
from shapein3d.executor import ExecutionCode  # noqa: E402
from shapein3d.geometry import TessellationSettings, mesh_signed_volume  # noqa: E402
from shapein3d.instructions import (  # noqa: E402
    CATEGORIES,
    MESSAGES,
    SHAPES,
    InstructionAction,
    InstructionError,
    InstructionErrorCategory,
    InstructionErrorCode,
    InstructionLimits,
    parse_instructions,
)
from shapein3d.workflows import GenerationFailureCode, GenerationStage, GeometryGenerationWorkflow, generate_from_instructions  # noqa: E402

Code = InstructionErrorCode
ENGINES = all(importlib.util.find_spec(m) is not None for m in ("numpy", "trimesh", "manifold3d"))
POLYGON = 16 * math.sin(2 * math.pi / 32)  # area of the default 32-gon inscribed in a unit circle


def parsed(text: str, **options: object):  # type: ignore[no-untyped-def]
    result = parse_instructions(text, **options)  # type: ignore[arg-type]
    if not result.ok:
        raise AssertionError([(d.code.value, d.found, d.detail) for d in result.diagnostics])
    return result


def node(result, node_id: str):  # type: ignore[no-untyped-def]
    return next(n for n in result.document.nodes if n.id == node_id)


class InterpretationTests(unittest.TestCase):
    def test_the_specified_example(self) -> None:
        result = parsed("Create a rectangular box with length 100 mm, width 50 mm and height 30 mm.")
        (statement,) = result.statements
        self.assertEqual((statement.action, statement.shape, statement.object), (InstructionAction.CREATE, "box", "box_1"))
        self.assertEqual([(v.name, v.value, v.unit, v.given) for v in statement.values], [
            ("length", 100.0, LengthUnit.MM, "100 mm"), ("width", 50.0, LengthUnit.MM, "50 mm"), ("height", 30.0, LengthUnit.MM, "30 mm"),
        ])  # fmt: skip
        document = result.document_or_raise()
        self.assertEqual((document.unit, document.coordinate_convention, document.ir_version), (LengthUnit.MM, "shapein3d_rh_z_up_v1", 1))
        box = node(result, "box_1")
        self.assertIsInstance(box, BoxNode)
        self.assertEqual((box.size_x, box.size_y, box.size_z), (100.0, 50.0, 30.0))
        self.assertEqual([(o.name, o.node, o.representation.value) for o in document.outputs], [("box_1", "box_1", "solid")])
        self.assertEqual(result.diagnostics, ())
        self.assertTrue(compile_geometry(document).succeeded)

    def test_every_shape(self) -> None:
        cases = {
            "a 100 x 50 x 30 mm box": (BoxNode, {"size_x": 100.0, "size_y": 50.0, "size_z": 30.0}),
            "a cuboid 80 mm long, 20 mm wide and 5 mm high": (BoxNode, {"size_x": 80.0, "size_y": 20.0, "size_z": 5.0}),
            "a 20 mm cube": (BoxNode, {"size_x": 20.0, "size_y": 20.0, "size_z": 20.0}),
            "a cube with side length 7 cm": (BoxNode, {"size_x": 7.0, "size_y": 7.0, "size_z": 7.0}),
            "a cube of size 5 mm": (BoxNode, {"size_x": 5.0, "size_y": 5.0, "size_z": 5.0}),
            "a cube of 6 mm": (BoxNode, {"size_x": 6.0, "size_y": 6.0, "size_z": 6.0}),
            "a cylinder with radius 5 mm and height 40 mm": (CylinderNode, {"radius": 5.0, "height": 40.0}),
            "a cylinder of diameter 10 mm and length 40 mm": (CylinderNode, {"radius": 5.0, "height": 40.0}),
            "a sphere with diameter 25 mm": (SphereNode, {"radius": 12.5}),
            "a ball of radius 3 in": (SphereNode, {"radius": 3.0}),
            "a cone with base diameter 30 mm and height 45 mm": (ConeNode, {"radius": 15.0, "height": 45.0}),
            "a tube with outer radius 20 mm, inner radius 15 mm and height 60 mm": (TubeNode, {"outer_radius": 20.0, "inner_radius": 15.0, "height": 60.0}),
            "a pipe with outer diameter 40 mm, inner diameter 34 mm and length 100 mm": (TubeNode, {"outer_radius": 20.0, "inner_radius": 17.0, "height": 100.0}),
            "a hollow cylinder with outer diameter 40 mm, wall thickness 3 mm and height 10 mm": (TubeNode, {"outer_radius": 20.0, "inner_radius": 17.0, "height": 10.0}),
            "a plate of 200 x 100 x 4 mm": (BoxNode, {"size_x": 200.0, "size_y": 100.0, "size_z": 4.0}),
            "a plane 100 mm long, 50 mm wide and 2 mm thick": (BoxNode, {"size_x": 100.0, "size_y": 50.0, "size_z": 2.0}),
        }
        for text, (kind, fields) in cases.items():
            with self.subTest(text=text):
                result = parsed(text)
                (built,) = result.document.nodes
                self.assertIsInstance(built, kind)
                for name, value in fields.items():
                    self.assertEqual(getattr(built, name), value, name)
        self.assertEqual(set(SHAPES), {"box", "cube", "cylinder", "sphere", "cone", "tube", "plate"})

    def test_case_spacing_and_glued_units(self) -> None:
        a = parsed("CREATE A BOX WITH LENGTH 100MM, WIDTH 50MM AND HEIGHT 30MM")
        b = parsed("  create   a box  with length=100 mm,width: 50 mm and height is 30 mm  ")
        c = parsed("a 100x50x30mm box")
        self.assertEqual(a.document, b.document)
        self.assertEqual(a.document, c.document)

    def test_units_conversion_and_defaults(self) -> None:
        result = parsed("Create a box with length 1 m, width 50 cm and height 2 in")
        self.assertEqual(result.unit, LengthUnit.M)
        box = node(result, "box_1")
        self.assertEqual((box.size_x, box.size_y, box.size_z), (1.0, 0.5, 0.0508))
        self.assertEqual([v.given for v in result.statements[0].values], ["1 m", "50 cm", "2 in"])
        forced = parsed("a box with length 1 m, width 50 cm and height 2 in", default_unit="mm")
        self.assertEqual(forced.unit, LengthUnit.MM)
        self.assertEqual((node(forced, "box_1").size_x, node(forced, "box_1").size_z), (1000.0, 50.8))
        unitless = parsed("units: inches. a cube of side 2", default_unit=None)
        self.assertEqual((unitless.unit, node(unitless, "cube_1").size_x), (LengthUnit.IN, 2.0))
        for text in ("use mm. a 10 x 10 x 10 box", "all dimensions in mm. a sphere of radius 4", "unit mm; a cone with radius 1 and height 2"):
            with self.subTest(text=text):
                self.assertEqual(parsed(text).unit, LengthUnit.MM)
        self.assertEqual(parsed("a sphere of radius 4", default_unit=LengthUnit.CM).unit, LengthUnit.CM)

    def test_transforms_follow_the_sdk_frame(self) -> None:
        result = parsed(
            "Make a 20 mm cube named brick. Move it up 10 mm and right 5 mm. Move brick back 2 mm. "
            "Move it by (1, -2, 3) mm. Move brick 4 mm along y. Translate it by x -1 mm, z 2 mm."
        )
        offsets = [(n.offset.x, n.offset.y, n.offset.z) for n in result.document.nodes if isinstance(n, TranslateNode)]
        self.assertEqual(offsets, [(5.0, 0.0, 10.0), (0.0, -2.0, 0.0), (1.0, -2.0, 3.0), (0.0, 4.0, 0.0), (-1.0, 0.0, 2.0)])
        self.assertEqual([n.id for n in result.document.nodes], ["brick", "brick.move1", "brick.move2", "brick.move3", "brick.move4", "brick.move5"])
        self.assertEqual(result.document.outputs[0].node, "brick.move5")

    def test_rotation_and_scale(self) -> None:
        result = parsed(
            "a cone with radius 5 mm and height 10 mm. rotate it 90 degrees about the x axis. "
            "rotate it by 0.5 rad around z clockwise. turn it 30° about y. scale it by 2. "
            "scale it by z 0.5. resize it by 150%."
        )
        rotations = [(n.axis.x, n.axis.y, n.axis.z, n.angle) for n in result.document.nodes if isinstance(n, RotateNode)]
        self.assertEqual(rotations, [(1.0, 0.0, 0.0, math.pi / 2), (0.0, 0.0, 1.0, -0.5), (0.0, 1.0, 0.0, math.radians(30))])
        scales = [(n.factor_x, n.factor_y, n.factor_z) for n in result.document.nodes if isinstance(n, ScaleNode)]
        self.assertEqual(scales, [(2.0, 2.0, 2.0), (1.0, 1.0, 0.5), (1.5, 1.5, 1.5)])
        self.assertEqual([s.axis for s in result.statements if s.action is InstructionAction.ROTATE], ["x", "z", "y"])

    def test_booleans_and_references(self) -> None:
        result = parsed(
            "a 100 x 50 x 30 mm box named base. add a cylinder of diameter 10 mm and height 40 mm called pin. "
            "subtract the pin from the base. a sphere of radius 20 mm. combine base and the sphere named part."
        )
        steps = [(s.action.value, s.object, s.operands) for s in result.statements]
        self.assertEqual(steps[2:], [("subtract", "base", ("base", "pin")), ("create", "sphere_1", ()), ("union", "part", ("base", "sphere_1"))])
        subtract = node(result, "base.subtract1")
        self.assertEqual((subtract.operation.value, subtract.inputs), ("difference", ("base", "pin")))
        union = node(result, "part")
        self.assertEqual((union.operation.value, union.inputs), ("union", ("base.subtract1", "sphere_1")))
        self.assertEqual([o.name for o in result.document.outputs], ["part"])
        bare = parsed("a 10 mm cube. a sphere of radius 6 mm. intersect cube with sphere")
        self.assertEqual(node(bare, "cube_1.intersect1").operation.value, "intersection")

    def test_several_outputs_and_names(self) -> None:
        result = parsed("a 10 mm cube called Port. a 10 mm cube called star-2. move port left 20 mm")
        self.assertEqual([o.name for o in result.document.outputs], ["port", "star-2"])
        self.assertEqual(node(result, "port.move1").offset.x, -20.0)
        reserved = parse_instructions("a 10 mm cube called left")
        self.assertEqual(reserved.diagnostics[0].code, Code.INVALID_NAME)
        automatic = parsed("a 1 mm cube. a 1 mm cube named cube_2. a 1 mm cube")
        self.assertEqual([o.name for o in automatic.document.outputs], ["cube_1", "cube_2", "cube_3"])


class DeterminismTests(unittest.TestCase):
    TEXT = (
        "a 100 x 50 x 30 mm box named base. add a tube with outer diameter 20 mm, wall thickness 2 mm and height 40 mm called sleeve. "
        "move the sleeve right 25 mm. rotate it 45 degrees about z. a cone with radius 5 mm and height 8 mm. scale it by 150%."
    )
    # Compilation of instructions uses only exact arithmetic, the IEEE basic operations of math.radians and
    # float repr, so this digest is the same on every platform.
    PINNED = "1cb406818c496e90189f637e805daaa04ef74b31c45b0068a396386c00c07b6e"

    def test_identical_text_gives_identical_results(self) -> None:
        first, second = parse_instructions(self.TEXT), parse_instructions(self.TEXT)
        self.assertEqual(first, second)
        self.assertEqual(first.model_dump_json(), second.model_dump_json())

    def test_the_plan_digest_is_pinned(self) -> None:
        plan = compile_geometry(parsed(self.TEXT).document).plan_or_raise()
        self.assertEqual(plan.digest.value, self.PINNED)


class GenerationTests(unittest.TestCase):
    def test_every_shape_generates_and_verifies_without_any_engine(self) -> None:
        cases = {
            "a box with length 100 mm, width 50 mm and height 30 mm": 150_000.0,
            "a 20 mm cube": 8000.0,
            "a plate of 200 x 100 x 4 mm": 80_000.0,
            "a cylinder with radius 5 mm and height 40 mm": POLYGON * 25 * 40,
            "a cone with radius 6 mm and height 9 mm": POLYGON * 36 * 9 / 3,
            "a tube with outer radius 20 mm, inner radius 15 mm and height 60 mm": POLYGON * (400 - 225) * 60,
        }
        for text, volume in cases.items():
            with self.subTest(text=text):
                result = generate_from_instructions(text)
                self.assertTrue(result.ok, result.generation and result.generation.failure)
                (output,) = result.generation.outputs
                self.assertTrue(output.verification.verified)
                mesh = result.generation.execution.outputs[0].mesh
                self.assertTrue(math.isclose(mesh_signed_volume(mesh), volume, rel_tol=1e-12), (mesh_signed_volume(mesh), volume))
        sphere = generate_from_instructions("a sphere with radius 10 mm")
        self.assertTrue(sphere.ok)

    def test_transforms_run_in_pure_python_and_export(self) -> None:
        from shapein3d.contracts import ExportFormat

        workflow = GeometryGenerationWorkflow(export_format=ExportFormat.STL)
        result = generate_from_instructions("a 10 mm cube. move it up 5 mm. rotate it 45 degrees about z. scale it by 2.", workflow=workflow)
        self.assertTrue(result.ok)
        (output,) = result.generation.outputs
        self.assertTrue(output.export.result.verified)
        mesh = result.generation.execution.outputs[0].mesh
        self.assertTrue(math.isclose(mesh_signed_volume(mesh), 8000.0, rel_tol=1e-12))
        bounds = mesh.bounds
        self.assertTrue(math.isclose(bounds.min_corner.z, 0.0, abs_tol=1e-9) and math.isclose(bounds.max_corner.z, 20.0, rel_tol=1e-12))

    def test_a_boolean_without_a_kernel_is_a_structured_failure(self) -> None:
        result = generate_from_instructions("a 20 mm cube. a sphere of radius 12 mm. subtract the sphere from the cube.")
        self.assertTrue(result.interpretation.ok)
        failure = result.generation.failure
        self.assertEqual((failure.stage, failure.code), (GenerationStage.EXECUTE, GenerationFailureCode.EXECUTION_FAILED))
        self.assertEqual(result.generation.execution.diagnostics[0].code, ExecutionCode.KERNEL_UNAVAILABLE)
        self.assertFalse(result.ok)

    @unittest.skipUnless(ENGINES, "needs the geometry-mesh extra (numpy, trimesh, manifold3d)")
    def test_a_boolean_with_the_local_engine(self) -> None:
        from shapein3d.geometry.adapters import TrimeshManifoldKernel

        workflow = GeometryGenerationWorkflow(kernels=[TrimeshManifoldKernel()])
        result = generate_from_instructions(
            "a 20 x 20 x 10 mm box named slab1. a cylinder with radius 3 mm and height 30 mm called bore. subtract the bore from slab1.",
            workflow=workflow,
        )
        self.assertTrue(result.ok, result.generation.failure)
        mesh = result.generation.execution.outputs[0].mesh
        self.assertTrue(math.isclose(mesh_signed_volume(mesh), 4000 - 10 * 9 * POLYGON, abs_tol=1e-6))

    def test_rejected_text_is_not_generated(self) -> None:
        result = generate_from_instructions("make me a gear")
        self.assertIsNone(result.generation)
        self.assertFalse(result.ok)
        with self.assertRaises(TypeError):
            generate_from_instructions("a 1 mm cube", workflow=object())  # type: ignore[arg-type]

    def test_tessellation_settings_apply(self) -> None:
        from shapein3d.executor import ExecutionSettings

        workflow = GeometryGenerationWorkflow(settings=ExecutionSettings(tessellation=TessellationSettings(cylinder_segments=8)))
        result = generate_from_instructions("a tube with outer radius 2 mm, inner radius 1 mm and height 1 mm", workflow=workflow)
        self.assertEqual(result.generation.execution.outputs[0].mesh.face_count, 64)


class DiagnosticTests(unittest.TestCase):
    def rejected(self, text: str, code: InstructionErrorCode, **options: object):  # type: ignore[no-untyped-def]
        result = parse_instructions(text, **options)  # type: ignore[arg-type]
        self.assertIsNone(result.document, text)
        self.assertIn(code, [d.code for d in result.diagnostics], [(d.code.value, d.detail) for d in result.diagnostics])
        diagnostic = next(d for d in result.diagnostics if d.code is code)
        self.assertEqual((diagnostic.category, diagnostic.message), (CATEGORIES[code], MESSAGES[code]))
        if diagnostic.start is not None:
            self.assertEqual(text[diagnostic.start : diagnostic.end][:40], diagnostic.found)
        with self.assertRaises(InstructionError) as caught:
            result.document_or_raise()
        self.assertEqual(caught.exception.diagnostics, result.diagnostics)
        return diagnostic

    def test_unsupported_instructions(self) -> None:
        for text in ("please make me something nice", "draw a box and a sphere with radius 2 mm", "a box with length 10 mm (please)", "hello"):
            with self.subTest(text=text):
                diagnostic = self.rejected(text, Code.UNSUPPORTED_INSTRUCTION)
                self.assertIs(diagnostic.category, InstructionErrorCategory.UNSUPPORTED)

    def test_unsupported_shapes_and_parameters(self) -> None:
        self.rejected("create a torus with radius 5 mm", Code.UNSUPPORTED_SHAPE)
        self.rejected("create a gear", Code.UNSUPPORTED_SHAPE)
        self.rejected("create a hollow box", Code.UNSUPPORTED_SHAPE)
        depth = self.rejected("a box with length 1 mm, width 1 mm, height 1 mm and depth 1 mm", Code.UNSUPPORTED_PARAMETER)
        self.assertIn("length for X", depth.detail)
        self.rejected("a sphere with height 5 mm", Code.UNSUPPORTED_PARAMETER)
        self.rejected("a 10 x 10 x 10 mm sphere", Code.UNSUPPORTED_PARAMETER)

    def test_missing_and_conflicting_parameters(self) -> None:
        self.assertIn("height", self.rejected("a box with length 10 mm and width 5 mm", Code.MISSING_PARAMETER).detail)
        plane = self.rejected("a plane of 100 x 50 mm", Code.MISSING_PARAMETER)
        self.assertIn("thickness", plane.detail)
        self.rejected("a sphere with radius 5 mm and diameter 10 mm", Code.CONFLICTING_PARAMETER)
        self.rejected("a cube with side 2 mm and side 3 mm", Code.CONFLICTING_PARAMETER)
        self.rejected("a 10 mm cube of size 5 mm", Code.CONFLICTING_PARAMETER)
        self.rejected("a sphere of size 5 mm", Code.UNSUPPORTED_INSTRUCTION)  # only a cube has a single unnamed value
        self.rejected("a 5 mm cube. move it up 1 mm and down 2 mm", Code.CONFLICTING_PARAMETER)
        self.rejected("a 5 mm cube. rotate it 90 degrees", Code.MISSING_PARAMETER)
        self.rejected("a 5 mm cube. rotate it about z", Code.MISSING_PARAMETER)
        self.rejected("a 5 mm cube. move it", Code.MISSING_PARAMETER)
        self.rejected("a 5 mm cube. scale it", Code.MISSING_PARAMETER)
        self.rejected("a 5 mm cube. scale it by 2 and by x 3", Code.CONFLICTING_PARAMETER)
        self.rejected("a 5 mm cube. union it", Code.MISSING_PARAMETER)

    def test_invalid_dimensions(self) -> None:
        for text in (
            "a box with length 0 mm, width 5 mm and height 5 mm",
            "a cube with side -3 mm",
            "a tube with outer radius 5 mm, inner radius 5 mm and height 1 mm",
            "a tube with outer radius 5 mm, wall thickness 6 mm and height 1 mm",
            "a 5 mm cube. scale it by 0",
            "a cube with side " + "9" * 400 + " mm",
        ):
            with self.subTest(text=text[:60]):
                self.assertIs(self.rejected(text, Code.INVALID_DIMENSION).category, InstructionErrorCategory.INVALID)

    def test_only_ascii_digits_are_numbers(self) -> None:
        # str.isdigit() accepts these: "5²" made float() raise, and "٣" and "５" were read as 3 and 5.
        self.rejected("a cube with side 5\u00b2 mm", Code.MISSING_UNIT)
        for text in ("a cube with side \u0663 mm", "a cube with side \uff15 mm", "a \u0661\u0660 mm cube", "a 5 mm cube. move it up \u00b2 mm"):
            with self.subTest(text=text):
                self.rejected(text, Code.UNSUPPORTED_INSTRUCTION)

    def test_units(self) -> None:
        self.rejected("a cylinder with radius 5 and height 10 mm", Code.MISSING_UNIT)
        self.rejected("a 5 mm cube. rotate it 90 about z", Code.MISSING_UNIT)
        self.rejected("a 5 mm cube. rotate it 90 mm about z", Code.INVALID_UNIT)
        self.rejected("a 5 mm cube. scale it by 2 mm", Code.INVALID_UNIT)
        self.rejected("a cube with side 5 degrees", Code.INVALID_UNIT)
        with self.assertRaises(ValueError):
            parse_instructions("a 1 mm cube", default_unit="parsec")

    def test_names_and_references(self) -> None:
        self.rejected("a 5 mm cube named box", Code.INVALID_NAME)
        self.rejected("a 5 mm cube named 3d", Code.INVALID_NAME)
        self.rejected("a 5 mm cube named aa. a 5 mm cube named aa", Code.DUPLICATE_NAME)
        self.rejected("rotate it 90 degrees about z", Code.UNKNOWN_REFERENCE)
        self.rejected("a 5 mm cube. move wheel up 1 mm", Code.UNKNOWN_REFERENCE)
        self.rejected("a 5 mm cube. move the sphere up 1 mm", Code.UNKNOWN_REFERENCE)
        self.rejected("a 5 mm cube. a 6 mm cube. move the cube up 1 mm", Code.AMBIGUOUS_REFERENCE)
        self.rejected("a 5 mm cube. a sphere of radius 1 mm named s. subtract s from the cube. move s up 1 mm", Code.CONSUMED_REFERENCE)
        self.rejected("a 5 mm cube named c. subtract c from c", Code.CONFLICTING_PARAMETER)
        self.rejected("a 5 mm cube. move it to (0, 0, 1) mm", Code.UNSUPPORTED_INSTRUCTION)

    def test_a_failed_object_does_not_cascade(self) -> None:
        result = parse_instructions("a torus named ring2. move ring2 up 5 mm. a 5 mm cube. move it up 1 mm")
        self.assertEqual([d.code for d in result.diagnostics], [Code.UNSUPPORTED_SHAPE])
        self.assertEqual([d.statement for d in result.diagnostics], [0])
        self.assertEqual([s.action for s in result.statements], [InstructionAction.CREATE, InstructionAction.MOVE])

    def test_every_problem_is_reported(self) -> None:
        result = parse_instructions("a torus. a box with length 1 mm. a 2 mm cube. scale it by 0")
        self.assertEqual([(d.code, d.statement) for d in result.diagnostics], [
            (Code.UNSUPPORTED_SHAPE, 0), (Code.MISSING_PARAMETER, 1), (Code.INVALID_DIMENSION, 3),
        ])  # fmt: skip

    def test_empty_no_geometry_and_specification_errors(self) -> None:
        self.rejected("   \n ", Code.EMPTY_INPUT)
        self.rejected("units: mm", Code.NO_GEOMETRY)
        too_big = parse_instructions("a cube with side 2000000 m", default_unit="mm")  # 2e9 mm, above max_length
        self.assertEqual(too_big.diagnostics[0].code, Code.INVALID_SPECIFICATION)
        self.assertTrue(too_big.compiler_diagnostics)
        self.assertEqual(too_big.compiler_diagnostics[0].limit, "max_length")

    def test_limits(self) -> None:
        self.rejected("a 1 mm cube. " * 3, Code.LIMIT_EXCEEDED, limits=InstructionLimits(max_statements=2))
        self.rejected("a 1 mm cube", Code.LIMIT_EXCEEDED, limits=InstructionLimits(max_characters=5))
        self.rejected("a 1 mm cube. a 1 mm cube. a 1 mm cube", Code.LIMIT_EXCEEDED, limits=InstructionLimits(max_objects=2))
        with self.assertRaises(TypeError):
            parse_instructions(b"a 1 mm cube")  # type: ignore[arg-type]
        with self.assertRaises(TypeError):
            parse_instructions("a 1 mm cube", limits={})  # type: ignore[arg-type]

    def test_every_code_has_a_category_and_message(self) -> None:
        self.assertEqual(set(CATEGORIES), set(InstructionErrorCode))
        self.assertEqual(set(MESSAGES), set(InstructionErrorCode))


class ExampleTests(unittest.TestCase):
    EXAMPLE = Path(__file__).resolve().parents[3] / "examples" / "text-to-geometry" / "generate_from_text.py"

    def run_example(self, *arguments: str) -> tuple[subprocess.CompletedProcess[str], list[str]]:
        with tempfile.TemporaryDirectory() as directory:
            completed = subprocess.run(
                [sys.executable, "-W", "error", str(self.EXAMPLE), *arguments, "-o", directory],
                capture_output=True, text=True, timeout=300, check=False,
            )  # fmt: skip
            return completed, sorted(p.name for p in Path(directory).iterdir())

    def test_the_built_in_example_writes_verified_files(self) -> None:
        completed, files = self.run_example()
        self.assertEqual(completed.returncode, 0, completed.stdout + completed.stderr)
        self.assertEqual(files, ["base.stl", "cone_1.stl", "sleeve.stl"])
        self.assertEqual(completed.stdout.count("verified: True"), 3)

    def test_rejected_instructions_and_booleans(self) -> None:
        rejected, files = self.run_example("make a gear")
        self.assertEqual((rejected.returncode, files), (1, []))
        self.assertIn("unsupported_shape", rejected.stdout)
        boolean, files = self.run_example("a 20 mm cube. a sphere of radius 12 mm. subtract the sphere from the cube.", "--format", "obj")
        if ENGINES:
            self.assertEqual((boolean.returncode, files), (0, ["cube_1.obj"]), boolean.stdout + boolean.stderr)
        else:
            self.assertEqual((boolean.returncode, files), (1, []))
            self.assertIn("kernel_unavailable", boolean.stdout)


class RobustnessTests(unittest.TestCase):
    WORDS = (
        "a an the box cube cylinder sphere cone tube plate plane with of and radius diameter height length width "
        "thickness side outer inner wall mm cm in m x - ( ) , . ; named called it move rotate scale by up down "
        "left right degrees about z y subtract from combine intersect 0 1 2.5 10 100 -3 % ° units use"
    ).split()

    def test_random_word_salad_never_raises(self) -> None:
        rng = random.Random(20261118)
        for _ in range(2000):
            text = " ".join(rng.choice(self.WORDS) for _ in range(rng.randint(1, 25)))
            result = parse_instructions(text)
            self.assertEqual(result.ok, result.document is not None and not result.diagnostics, text)
            for diagnostic in result.diagnostics:
                self.assertIn(diagnostic.code, set(InstructionErrorCode))

    def test_arbitrary_characters_never_raise(self) -> None:
        rng = random.Random(7)
        alphabet = "abcxyz019.,;:()-+=%°×\"'\n\t éü漢\u202e\x00\u00b2\u0663\uff15"
        for _ in range(1000):
            parse_instructions("".join(rng.choice(alphabet) for _ in range(rng.randint(0, 80))))

    def test_large_inputs_are_fast(self) -> None:
        start = time.perf_counter()
        parse_instructions("a" * 20_000)
        parse_instructions("x" * 19_999)
        parse_instructions("a 1 mm cube. move it up 1 mm. " * 600)
        parse_instructions("(" * 20_000)
        self.assertLess(time.perf_counter() - start, 10.0)

    def test_text_is_never_executed(self) -> None:
        marker = Path(__file__).resolve().parent / "INSTRUCTION_EXECUTED"
        text = f"__import__('pathlib').Path({str(marker)!r}).write_text('x'); a cube named {'{'}x{'}'}"
        result = parse_instructions(text)
        self.assertFalse(result.ok)
        self.assertFalse(marker.exists())


if __name__ == "__main__":
    unittest.main()
