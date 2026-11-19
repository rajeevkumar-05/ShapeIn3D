"""The public API inventory (M017, docs/development/RELEASING.md): every public package's ``__all__``, reviewed.

``tests/fixtures/public_api.json`` is the reviewed snapshot, written by ``scripts/public_api.py --write``. A name that
disappears is a breaking change and fails here; a new name fails until the snapshot (and the generated
``docs/sdk/PUBLIC_API.md``) is updated in the same change, so every addition is a deliberate, reviewed step.
"""

import importlib
import importlib.util
import json
import subprocess
import sys
import unittest
from pathlib import Path
from types import ModuleType

PACKAGE_DIR = Path(__file__).resolve().parent.parent
SNAPSHOT = PACKAGE_DIR / "tests" / "fixtures" / "public_api.json"


def load_script() -> ModuleType:
    spec = importlib.util.spec_from_file_location("public_api", PACKAGE_DIR / "scripts" / "public_api.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class PublicApiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.script = load_script()
        cls.snapshot = json.loads(SNAPSHOT.read_text(encoding="utf-8"))
        cls.current = cls.script.collect()

    def test_no_public_name_was_removed(self) -> None:
        removed = {package: sorted(set(names) - set(self.current.get(package, []))) for package, names in self.snapshot.items()}
        removed = {package: names for package, names in removed.items() if names}
        self.assertEqual(removed, {}, "public names were removed (a breaking change; see docs/development/RELEASING.md)")

    def test_every_addition_is_recorded(self) -> None:
        added = {package: sorted(set(names) - set(self.snapshot.get(package, []))) for package, names in self.current.items()}
        added = {package: names for package, names in added.items() if names}
        self.assertEqual(added, {}, "new public names: review them and run scripts/public_api.py --write")
        self.assertEqual(self.current, self.snapshot)

    def test_every_public_package_declares_all(self) -> None:
        missing = [name for name in self.script.public_packages() if not hasattr(importlib.import_module(name), "__all__")]
        self.assertEqual(missing, [])

    def test_names_are_importable_unique_and_public(self) -> None:
        for package, names in self.current.items():
            module = importlib.import_module(package)
            with self.subTest(package=package):
                self.assertEqual(len(module.__all__), len(set(module.__all__)), "duplicate names in __all__")
                self.assertEqual([n for n in names if not hasattr(module, n)], [], "listed but not importable")
                self.assertEqual([n for n in names if n.startswith("_")], [], "private names exported")

    def test_the_root_package_exposes_only_the_version(self) -> None:
        import shapein3d

        # Imported subpackages become attributes of the root package; nothing else is defined there.
        names = [n for n, v in vars(shapein3d).items() if not n.startswith("_") and not isinstance(v, ModuleType)]
        self.assertEqual(names, [])
        self.assertRegex(shapein3d.__version__, r"^\d+\.\d+\.\d+(\.dev\d+|(a|b|rc)\d+)?$")

    def test_the_reference_page_and_snapshot_are_current(self) -> None:
        completed = subprocess.run([sys.executable, str(PACKAGE_DIR / "scripts" / "public_api.py"), "--check"], capture_output=True, text=True, timeout=300)
        self.assertEqual(completed.returncode, 0, completed.stdout + completed.stderr)

    def test_every_documented_public_package_is_inventoried(self) -> None:
        for package in ("core", "contracts", "geometry", "compiler", "executor", "verification", "exporters", "workflows", "instructions"):
            self.assertIn(f"shapein3d.{package}", self.current)


if __name__ == "__main__":
    unittest.main()
