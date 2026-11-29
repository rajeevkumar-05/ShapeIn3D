"""Offline checks of the component catalogue: every ``catalogue/*.json`` file has all its fields and a source URL.

The format is described in ``catalogue/README.md``. Each file is one JSON object with ``id``, ``kind``, ``label``,
``shape``, ``source`` and ``checked``, plus ``size`` for a box or ``diameter`` and ``height`` for a cylinder, in mm.
Nothing here opens a network connection: a source must be an https URL, but it is not fetched.

Run from the repository root: ``python -m pytest -q tests/test_catalogue.py``.
"""

import datetime
import json
import math
import re
import unittest
from collections import Counter
from pathlib import Path
from typing import Any, NoReturn
from urllib.parse import urlsplit

CATALOGUE = Path(__file__).resolve().parent.parent / "catalogue"
KINDS = {"PH": "phones", "BD": "boards", "EV": "everyday items"}
FILE_NAME = re.compile(r"(?P<kind>[A-Z]{2})(?P<number>[1-9][0-9]*)_[a-z0-9]+(?:_[a-z0-9]+)*\.json")
COMMON_FIELDS = frozenset({"id", "kind", "label", "shape", "source", "checked"})
SHAPE_FIELDS = {"box": frozenset({"size"}), "cylinder": frozenset({"diameter", "height"})}


def _reject_constant(name: str) -> NoReturn:
    raise ValueError(f"{name} is not a JSON number")


def _unique_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    repeated = sorted(key for key, count in Counter(key for key, _ in pairs).items() if count > 1)
    if repeated:
        raise ValueError(f"repeated keys: {', '.join(repeated)}")
    return dict(pairs)


def read_entry(path: Path) -> Any:
    """Parse one catalogue file as strict JSON: no NaN or Infinity, and no key given twice."""
    return json.loads(path.read_text(encoding="utf-8"), parse_constant=_reject_constant, object_pairs_hook=_unique_keys)


def entry_files() -> list[Path]:
    return sorted(CATALOGUE.glob("*.json"))


def is_length(value: object) -> bool:
    """A finite, positive JSON number of millimetres (``true`` and ``"10"`` are not numbers)."""
    return isinstance(value, int | float) and not isinstance(value, bool) and math.isfinite(value) and value > 0


class CatalogueTests(unittest.TestCase):
    def entries(self) -> list[tuple[Path, dict[str, Any]]]:
        """Every catalogue file with its parsed object. A file that is not one strict JSON object fails the test."""
        found: list[tuple[Path, dict[str, Any]]] = []
        for path in entry_files():
            try:
                data = read_entry(path)
            except ValueError as error:
                self.fail(f"{path.name} is not valid JSON: {error}")
            if not isinstance(data, dict):
                self.fail(f"{path.name} does not hold one JSON object")
            found.append((path, data))
        return found

    def text(self, data: dict[str, Any], name: str) -> str:
        """The value of a text field. A missing field, or one that is not a string, fails the test."""
        value = data.get(name)
        if not isinstance(value, str):
            self.fail(f"{name} must be a string, not {value!r}")
        return value

    def test_the_catalogue_has_entries(self) -> None:
        self.assertTrue(entry_files(), f"no .json files in {CATALOGUE}")

    def test_the_folder_holds_only_entries_and_the_readme(self) -> None:
        for path in sorted(CATALOGUE.iterdir()):
            with self.subTest(file=path.name):
                self.assertTrue(path.is_file(), "the catalogue has no subfolders")
                self.assertTrue(path.name == "README.md" or path.suffix == ".json", "only README.md and .json entries belong here")

    def test_every_file_is_named_by_kind_and_number(self) -> None:
        owners: dict[tuple[str, int], str] = {}
        for path in entry_files():
            with self.subTest(file=path.name):
                match = FILE_NAME.fullmatch(path.name)
                if match is None:
                    self.fail("expected <KIND><n>_<name>.json, for example PH1_galaxy_a51.json")
                self.assertIn(match["kind"], KINDS)
                key = (match["kind"], int(match["number"]))
                self.assertNotIn(key, owners, f"{match['kind']}{match['number']} is also used by {owners.get(key)}")
                owners[key] = path.name

    def test_every_file_has_all_fields_and_no_others(self) -> None:
        for path, data in self.entries():
            with self.subTest(file=path.name):
                shape = self.text(data, "shape")
                self.assertIn(shape, SHAPE_FIELDS, 'shape must be "box" or "cylinder"')
                self.assertEqual(set(data), COMMON_FIELDS | SHAPE_FIELDS[shape])

    def test_id_and_kind_match_the_file_name(self) -> None:
        for path, data in self.entries():
            with self.subTest(file=path.name):
                match = FILE_NAME.fullmatch(path.name)
                self.assertEqual(data.get("id"), path.stem)
                self.assertEqual(data.get("kind"), match["kind"] if match else None)

    def test_every_label_is_text(self) -> None:
        for path, data in self.entries():
            with self.subTest(file=path.name):
                self.assertTrue(self.text(data, "label").strip(), "the label is empty")

    def test_every_size_is_a_positive_number_of_millimetres(self) -> None:
        for path, data in self.entries():
            with self.subTest(file=path.name):
                if data.get("shape") == "box":
                    size = data.get("size")
                    if not isinstance(size, list) or len(size) != 3:
                        self.fail(f"size must be [l, w, h], not {size!r}")
                    for value in size:
                        self.assertTrue(is_length(value), f"{value!r} is not a positive number of mm")
                    self.assertEqual(size, sorted(size, reverse=True), "a box lies flat: l >= w >= h")
                elif data.get("shape") == "cylinder":
                    for name in ("diameter", "height"):
                        self.assertTrue(is_length(data.get(name)), f"{name} is not a positive number of mm")

    def test_every_entry_has_an_https_source_url(self) -> None:
        for path, data in self.entries():
            with self.subTest(file=path.name):
                source = self.text(data, "source")
                self.assertNotRegex(source, r"\s", "the URL contains whitespace")
                parts = urlsplit(source)
                self.assertEqual(parts.scheme, "https")
                self.assertIn(".", parts.hostname or "", "the URL has no host name")

    def test_every_checked_value_is_a_calendar_date(self) -> None:
        for path, data in self.entries():
            with self.subTest(file=path.name):
                checked = self.text(data, "checked")
                self.assertRegex(checked, r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$")
                try:
                    datetime.date.fromisoformat(checked)
                except ValueError:
                    self.fail(f"{checked!r} is not a calendar date")


if __name__ == "__main__":
    unittest.main()
