"""shapein3d.parts: the design file, BLOCKS and every design problem. Offline; no mesh engine needed."""

import json
import math
import tempfile
import unittest
from decimal import Decimal, getcontext
from pathlib import Path

from shapein3d.geometry import Mesh3D
from shapein3d.parts import BLOCKS, Design, DesignError, ProblemCode, build_design, load_design
from shapein3d.parts._build import COS_HALF_SIDE
from shapein3d.parts._design import BLOCK_MODELS, block_tag

P = ProblemCode


def design(*features: dict[str, object], **extra: object) -> dict[str, object]:
    return {"name": "test", "parts": [{"name": "body", "features": list(features)}], **extra}


BOX = {"block": "box", "size": [20, 10, 5], "at": [0, 0, 0]}


def problems(data: object) -> list[tuple[str, str]]:
    with unittest.TestCase().assertRaises(DesignError) as caught:
        load_design(data)  # type: ignore[arg-type]
    return [(problem.code.value, problem.path) for problem in caught.exception.problems]


def bounds(mesh: Mesh3D) -> tuple[float, ...]:
    box = mesh.bounds
    assert box is not None
    return (*box.min_corner.to_tuple(), *box.max_corner.to_tuple())


class LoadTests(unittest.TestCase):
    def test_a_mapping_a_file_and_its_folder_give_the_same_design(self) -> None:
        data = design(BOX, components=[{"name": "pen", "shape": "cylinder", "diameter": 10, "height": 140, "at": [0, 0, 3], "source": "catalogue/EV1_pen.json"}])
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "design.json"
            path.write_text(json.dumps(data), encoding="utf-8")
            loaded = [load_design(data), load_design(path), load_design(folder), load_design(str(path))]
        self.assertTrue(all(item == loaded[0] for item in loaded))
        self.assertIsInstance(loaded[0], Design)

    def test_the_example_of_the_spec_loads(self) -> None:
        data = {
            "name": "pen_holder",
            "printer": {"bed": [250, 210, 220], "nozzle": 0.4},
            "components": [
                {"name": "pen_1", "shape": "cylinder", "diameter": 10, "height": 140, "at": [18, 0, 3], "yaw": 0, "source": "catalogue/EV1_pen.json"},
                {"name": "phone", "shape": "box", "size": [158.5, 73.6, 7.9], "at": [0, 0, 1.4], "source": "catalogue/PH1_galaxy_a51.json"},
            ],
            "parts": [{"name": "body", "features": [BOX]}, {"name": "lid", "features": [BOX]}],
            "joins": [{"parts": ["body", "lid"], "by": "screws", "screws": 4}],
            "rules": [{"rule": "strength", "force": 50, "stress": 20}],
        }
        loaded = load_design(data)
        self.assertEqual([part.name for part in loaded.parts], ["body", "lid"])
        self.assertEqual(loaded.rules[0].rule, "strength")

    def test_numbers_are_strict(self) -> None:
        self.assertEqual(problems(design({**BOX, "size": ["20", 10, 5]})), [("invalid_value", "parts[0].features[0].size[0]")])
        self.assertEqual(problems(design({**BOX, "size": [True, 10, 5]})), [("invalid_value", "parts[0].features[0].size[0]")])

    def test_a_wrong_type_raises_type_error(self) -> None:
        with self.assertRaises(TypeError):
            load_design(42)  # type: ignore[arg-type]


class BlocksTests(unittest.TestCase):
    def test_the_blocks_in_order(self) -> None:
        self.assertEqual(
            [(b.name, b.kind) for b in BLOCKS],
            [("box", "join"), ("cylinder", "join"), ("tube", "join"), ("shell", "join"), ("arm", "join"),
             ("standoff", "join"), ("hole", "cut"), ("slot", "cut"), ("cutout", "cut")],
        )  # fmt: skip

    def test_every_field_of_every_model_is_listed_with_its_requirement(self) -> None:
        for info, model in zip(BLOCKS, BLOCK_MODELS, strict=True):
            with self.subTest(block=info.name):
                self.assertEqual(info.name, block_tag(model))
                expected = {(f.alias or n): f.is_required() for n, f in model.model_fields.items() if n != "block"}
                self.assertEqual({f.name: f.required for f in info.fields}, expected)
                self.assertEqual(info.fields[-1].name, "repeat")
                self.assertTrue(info.description and all(f.description and f.value for f in info.fields))
                self.assertNotIn("\n", info.description)

    def test_defaults_are_shown(self) -> None:
        hole = next(b for b in BLOCKS if b.name == "hole")
        self.assertEqual({f.name: f.default for f in hole.fields}["axis"], '"z"')
        box = next(b for b in BLOCKS if b.name == "box")
        self.assertEqual({f.name: f.default for f in box.fields}["yaw"], "0")


class ProblemTests(unittest.TestCase):
    def test_unknown_block(self) -> None:
        self.assertEqual(problems(design({"block": "sphere", "radius": 3})), [("unknown_block", "parts[0].features[0].block")])
        self.assertEqual(problems(design({"size": [1, 1, 1]})), [("unknown_block", "parts[0].features[0].block")])

    def test_unknown_component_shape(self) -> None:
        data = design(BOX, components=[{"name": "ball", "shape": "sphere", "at": [0, 0, 0], "source": "x"}])
        self.assertEqual(problems(data), [("unknown_shape", "components[0].shape")])

    def test_missing_size(self) -> None:
        cases = {
            "parts[0].features[0].size": {"block": "box", "size": [1, 2], "at": [0, 0, 0]},
            "parts[0].features[0].diameter": {"block": "hole", "depth": 3, "at": [0, 0, 0]},
            "parts[0].features[0].wall": {"block": "shell", "size": [10, 10, 10], "at": [0, 0, 0]},
        }
        for path, feature in cases.items():
            with self.subTest(path=path):
                self.assertEqual(problems(design(feature)), [("missing_size", path)])

    def test_non_positive_size(self) -> None:
        cases = {
            "parts[0].features[0].diameter": {"block": "cylinder", "diameter": -2, "height": 3, "at": [0, 0, 0]},
            "parts[0].features[0].size[2]": {"block": "box", "size": [1, 1, 0], "at": [0, 0, 0]},
            "parts[0].features[0].inner": {"block": "tube", "outer": 5, "inner": 5, "height": 3, "at": [0, 0, 0]},
            "parts[0].features[0].wall": {"block": "shell", "size": [10, 4, 10], "wall": 2, "at": [0, 0, 0]},
            "parts[0].features[0].hole": {"block": "standoff", "outer": 3, "hole": 4, "height": 3, "at": [0, 0, 0]},
            "parts[0].features[0].length": {"block": "slot", "length": 4, "width": 4, "depth": 3, "at": [0, 0, 0]},
            "parts[0].features[0].to": {"block": "arm", "from": [1, 1], "to": [1, 1], "width": 1, "height": 1},
        }
        for path, feature in cases.items():
            with self.subTest(path=path):
                self.assertEqual(problems(design(feature)), [("non_positive_size", path)])

    def test_missing_and_invalid_values(self) -> None:
        self.assertEqual(problems(design({"block": "box", "size": [1, 1, 1]})), [("missing_value", "parts[0].features[0].at")])
        self.assertEqual(problems(design({**BOX, "colour": "red"})), [("invalid_value", "parts[0].features[0].colour")])
        self.assertEqual(problems(design({**BOX, "repeat": {"count": 2}})), [("invalid_value", "parts[0].features[0].repeat")])
        self.assertEqual(problems(design({**BOX, "at": [0, 0, 20000]})), [("invalid_value", "parts[0].features[0].at[2]")])
        self.assertEqual(problems({"name": "test", "parts": []}), [("invalid_value", "parts")])

    def test_every_problem_is_reported_at_once(self) -> None:
        found = problems(design({"block": "sphere"}, {"block": "box", "size": [1, 2], "at": [0, 0, 0]}, {**BOX, "yaw": "x"}))
        self.assertEqual([code for code, _ in found], ["unknown_block", "missing_size", "invalid_value"])

    def test_names_must_be_unique_and_joins_must_name_parts(self) -> None:
        data = {
            "name": "test",
            "parts": [{"name": "body", "features": [BOX]}, {"name": "body", "features": [BOX]}],
            "joins": [{"parts": ["body", "lid"], "by": "screws"}],
        }
        self.assertEqual(problems(data), [("duplicate_name", "parts[1].name"), ("unknown_part", "joins[0].parts[1]")])

    def test_file_problems(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            self.assertEqual(problems(root / "missing.json"), [("unreadable_file", "")])
            cases = {"broken.json": "{", "twice.json": '{"name": "a", "name": "b"}', "nan.json": '{"name": NaN}', "list.json": "[]"}
            for name, text in cases.items():
                (root / name).write_text(text, encoding="utf-8")
                with self.subTest(file=name):
                    self.assertEqual(problems(root / name), [("invalid_json", "")])
            (root / "big.json").write_bytes(b" " * 1_000_001)
            self.assertEqual(problems(root / "big.json"), [("unreadable_file", "")])

    def test_problems_have_plain_words(self) -> None:
        with self.assertRaises(DesignError) as caught:
            load_design(design({"block": "tube", "outer": 5, "inner": 6, "height": 3, "at": [0, 0, 0]}))
        (problem,) = caught.exception.problems
        self.assertEqual(problem.text, "inner (6 mm) must be smaller than outer (5 mm) so the tube has a wall")
        self.assertIn(problem.text, str(caught.exception))


class BuildWithoutEngineTests(unittest.TestCase):
    def test_an_invalid_design_builds_nothing(self) -> None:
        result = build_design(design({"block": "sphere"}))
        self.assertFalse(result.ok)
        self.assertEqual(dict(result.parts), {})
        self.assertEqual([p.code for p in result.problems], [P.UNKNOWN_BLOCK])

    def test_a_design_object_is_cross_checked_too(self) -> None:
        data = design(BOX)
        data["parts"] = [data["parts"][0], data["parts"][0]]  # type: ignore[index]
        result = build_design(Design.model_validate(data))
        self.assertEqual([p.code for p in result.problems], [P.DUPLICATE_NAME])

    def test_a_part_without_joins_is_empty(self) -> None:
        result = build_design(design({"block": "hole", "diameter": 3, "depth": 3, "at": [0, 0, 0]}))
        self.assertEqual([(p.code, p.path) for p in result.problems], [(P.EMPTY_PART, "parts[0].features")])

    def test_one_box_needs_no_boolean_and_is_exact(self) -> None:
        result = build_design(design({"block": "box", "size": [20, 10, 5], "at": [1, 2, 3]}))
        self.assertTrue(result.ok, result.problems)
        self.assertEqual(bounds(result.parts["body"]), (-9.0, -3.0, 3.0, 11.0, 7.0, 8.0))

    def test_components_are_plain_meshes(self) -> None:
        components = [
            {"name": "phone", "shape": "box", "size": [158.5, 73.6, 7.9], "at": [0, 0, 1.4], "source": "catalogue/PH1.json"},
            {"name": "pen", "shape": "cylinder", "diameter": 10, "height": 140, "at": [18, 0, 3], "source": "catalogue/EV1.json"},
            {"name": "turned", "shape": "box", "size": [10, 4, 2], "at": [0, 0, 0], "yaw": 90, "source": "measured"},
        ]
        result = build_design(design(BOX, components=components))
        self.assertTrue(result.ok, result.problems)
        self.assertEqual(list(result.components), ["phone", "pen", "turned"])
        expected = {"phone": (-79.25, -36.8, 1.4, 79.25, 36.8, 9.3), "pen": (13, -5, 3, 23, 5, 143), "turned": (-2, -5, 0, 2, 5, 2)}
        for name, box in expected.items():
            with self.subTest(component=name):
                for got, want in zip(bounds(result.components[name]), box, strict=True):
                    self.assertAlmostEqual(got, want, delta=1e-9)
        self.assertEqual(result.components["pen"].vertex_count, 2 * 64 + 2)


class PolygonTests(unittest.TestCase):
    def test_cos_half_side_is_correctly_rounded(self) -> None:
        getcontext().prec = 60
        pi = Decimal("3.14159265358979323846264338327950288419716939937510582097494")
        x, term, total = pi / 64, Decimal(1), Decimal(1)
        for n in range(1, 30):
            term *= -x * x / ((2 * n - 1) * (2 * n))
            total += term
        self.assertEqual(COS_HALF_SIDE, float(total))
        self.assertAlmostEqual(COS_HALF_SIDE, math.cos(math.pi / 64), delta=1e-15)


if __name__ == "__main__":
    unittest.main()
