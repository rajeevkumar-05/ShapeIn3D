"""Guard for the SDK's import boundaries and its synchronous-only design.

This module enforces two decisions of the approved intelligence
architecture (Task 005A, Revision 3) with static analysis.

The test imports the SDK root package, ``shapein3d``, only to locate its
source directory. It does not import the implementation subpackages being
checked. Their source files are read as text and parsed with Python's
``ast`` module, so no SDK implementation code is executed.

Boundaries
----------
Every Python file under ``shapein3d`` belongs to one package: the first
directory below the SDK root, or the root package itself for files that
sit directly in the root. ``ALLOWED_IMPORTS`` lists, for each package, the
other SDK packages it may import. A package may always import itself.

Approved rules (Revision 3, section 1):

- ``core`` and ``contracts`` import no other SDK package.
- ``ingestion``, ``providers`` and ``checkpoints`` may import ``core`` and
  ``contracts``.
- ``intelligence`` may also import ``providers``.
- ``workflows`` may import ``core``, ``contracts``, ``providers``,
  ``intelligence`` and ``checkpoints`` (detection), and ``compiler``, ``executor``,
  ``geometry``, ``verification`` and ``exporters`` (generation), and ``instructions`` (text to geometry).
  Nothing imports ``workflows``.
- ``instructions`` may import ``core``, ``contracts``, ``compiler`` and ``geometry``.

PROVISIONAL rules, to be revisited when the package is implemented
(``PROVISIONAL_PACKAGES``):

- ``compiler``, ``geometry``, ``assets``, ``versioning``
  are empty scaffolds. They are provisionally allowed
  ``core`` and ``contracts`` only. This is a ceiling, not a requirement.
- The root package (``<root>``) currently holds only ``__version__``. It is
  provisionally allowed no SDK package. Importing the bare root package
  (``import shapein3d`` or ``from shapein3d import x`` for a name that is
  not a package) from another package is reported as a violation.
- ``verification`` is implemented and no longer provisional. It may import ``core``, ``contracts`` and
  ``geometry``, and never the compiler or the executor.
- ``parts`` (part designs built from blocks) may import ``contracts``, ``geometry``, ``verification``
  and ``exporters`` (owner decisions: verification for its design checks, exporters for the STL export
  of its command line). Apart from ``workflows``, it is the only package that may import
  ``verification`` or ``exporters``. It never imports the compiler or the executor.

Other rules, applied to every file regardless of its package:

- No import of ``numpy``, ``trimesh`` or ``manifold3d`` anywhere except in the
  modules listed in ``ENGINE_ALLOWED_MODULES``, which is
  ``geometry/adapters/_engines.py`` only. Even there, they must be imported
  inside a function, so that importing the module never imports an engine.
  The adapters get the engine modules from that one loader.

- No import of ``partscout``, ``spacefit`` or ``apps``.
- No relative imports.
- No import of ``PIL`` anywhere except in the modules listed in
  ``PIL_ALLOWED_MODULES``, which is ``intelligence/images.py`` only. Even
  there, Pillow must be imported inside a function, so that importing the
  module never imports Pillow. A module-level import, including one inside
  ``if TYPE_CHECKING``, is reported.
- No ``async def``, no ``await`` and no import of ``asyncio``.

Scope and limits: only static ``import`` and ``from ... import``
statements are checked, wherever they appear, including inside functions
and ``if TYPE_CHECKING`` blocks. Dynamic imports such as
``importlib.import_module`` are not detected. ``async for`` and
``async with`` can appear only inside an ``async def``, which is already
reported, so they have no rule of their own.
"""

import ast
import tempfile
import unittest
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

import shapein3d

ROOT = "<root>"
"""Pseudo-package name for files that sit directly in the SDK root."""

SDK_NAME = "shapein3d"

ALLOWED_IMPORTS: dict[str, frozenset[str]] = {
    "core": frozenset(),
    "contracts": frozenset(),
    "ingestion": frozenset({"core", "contracts"}),
    "providers": frozenset({"core", "contracts"}),
    "intelligence": frozenset({"core", "contracts", "providers"}),
    "checkpoints": frozenset({"core", "contracts"}),
    "workflows": frozenset(
        {
            "core",
            "contracts",
            "providers",
            "intelligence",
            "checkpoints",
            "compiler",
            "executor",
            "geometry",
            "verification",
            "exporters",
            "instructions",
        }
    ),
    # The rule-based instruction parser builds geometry documents (compiler) and converts units exactly
    # (geometry). It never imports the executor, providers or intelligence.
    "instructions": frozenset({"core", "contracts", "compiler", "geometry"}),
    # PROVISIONAL: empty scaffolds, see the module documentation.
    "compiler": frozenset({"core", "contracts"}),
    "geometry": frozenset({"core", "contracts"}),
    # Verification measures meshes with the geometry package. It must not import the compiler or the executor.
    "verification": frozenset({"core", "contracts", "geometry"}),
    "assets": frozenset({"core", "contracts"}),
    "versioning": frozenset({"core", "contracts"}),
    # Exporters write geometry meshes, so they may import geometry (never the compiler or the executor).
    "exporters": frozenset({"core", "contracts", "geometry"}),
    # The executor runs compiled plans: it is the one package that joins the pure compiler to geometry.
    "executor": frozenset({"core", "contracts", "compiler", "geometry", "assets"}),
    # Part designs (design files built from blocks) use the geometry layer directly, verification for their design
    # checks and exporters for the STL export of their command line (owner decisions). Never the compiler or the
    # executor, which stay reserved as the tests below state.
    "parts": frozenset({"contracts", "geometry", "verification", "exporters"}),
    # PROVISIONAL: the root package.
    ROOT: frozenset(),
}
"""For each package, the other SDK packages it may import."""

PROVISIONAL_PACKAGES = frozenset(
    {"compiler", "geometry", "assets", "versioning", ROOT}
)
"""Packages whose rules are provisional and may be tightened or changed."""

APPLICATION_PACKAGES = frozenset({"partscout", "spacefit", "apps"})

PIL_ALLOWED_MODULES = frozenset({"intelligence/images.py"})
"""Source files, by path relative to the SDK root, that may import Pillow.

Pillow is an optional dependency (the ``images`` extra). A listed module may
import it only inside a function body."""

ENGINE_LIBRARIES = frozenset({"numpy", "trimesh", "manifold3d"})
"""Optional geometry engine libraries (the ``geometry-mesh`` extra)."""

ENGINE_ALLOWED_MODULES = frozenset({"geometry/adapters/_engines.py"})
"""Source files, by path relative to the SDK root, that may import an engine.

A listed module may import them only inside a function body."""

RULE_SDK_BOUNDARY = "sdk-boundary"
RULE_APPLICATION_IMPORT = "application-import"
RULE_RELATIVE_IMPORT = "relative-import"
RULE_PIL_IMPORT = "pil-import"
RULE_ENGINE_IMPORT = "engine-import"
RULE_ASYNC_DEF = "async-def"
RULE_AWAIT = "await"
RULE_ASYNCIO_IMPORT = "asyncio-import"


@dataclass(frozen=True)
class Violation:
    """One broken rule at one line of one source."""

    rule: str
    line: int
    detail: str

    def __str__(self) -> str:
        return f"line {self.line}: [{self.rule}] {self.detail}"


def _top_level(module_name: str) -> str:
    return module_name.split(".", 1)[0]


def _imported_modules(node: ast.AST) -> list[str]:
    """Return the absolute module names an import statement refers to.

    Relative imports return an empty list. For ``from x import y`` the
    module is ``x``.
    """
    if isinstance(node, ast.Import):
        return [alias.name for alias in node.names]
    if isinstance(node, ast.ImportFrom) and node.level == 0 and node.module is not None:
        return [node.module]
    return []


def _sdk_targets(node: ast.AST) -> list[str]:
    """Return the SDK packages (or ROOT) that an import statement imports.

    ``import shapein3d.core.exceptions`` and ``from shapein3d.core import x``
    both target ``core``. ``from shapein3d import core`` also targets
    ``core`` when the name is a known package, and any other name imported
    straight from the root package targets ROOT.
    """
    targets: list[str] = []
    if isinstance(node, ast.Import):
        for alias in node.names:
            parts = alias.name.split(".")
            if parts[0] == SDK_NAME:
                targets.append(parts[1] if len(parts) > 1 else ROOT)
    elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module is not None:
        parts = node.module.split(".")
        if parts[0] == SDK_NAME:
            if len(parts) > 1:
                targets.append(parts[1])
            else:
                for alias in node.names:
                    known = alias.name in ALLOWED_IMPORTS and alias.name != ROOT
                    targets.append(alias.name if known else ROOT)
    return targets


def _boundary_violations(package: str, node: ast.AST) -> Iterator[Violation]:
    allowed = ALLOWED_IMPORTS[package]
    statement = ast.unparse(node)
    for target in _sdk_targets(node):
        if target == package:
            continue
        if target == ROOT:
            yield Violation(
                RULE_SDK_BOUNDARY,
                node.lineno,  # type: ignore[attr-defined]
                f"package {package!r} imports the root package: `{statement}`",
            )
        elif target not in ALLOWED_IMPORTS:
            yield Violation(
                RULE_SDK_BOUNDARY,
                node.lineno,  # type: ignore[attr-defined]
                f"package {package!r} imports unknown SDK package {target!r}: `{statement}`",
            )
        elif target not in allowed:
            permitted = ", ".join(sorted(allowed)) or "no other SDK package"
            yield Violation(
                RULE_SDK_BOUNDARY,
                node.lineno,  # type: ignore[attr-defined]
                f"package {package!r} may not import {target!r} "
                f"(allowed: {permitted}): `{statement}`",
            )


def _module_violations(
    node: ast.AST, *, pil_module: bool = False, in_function: bool = False, engine_module: bool = False
) -> Iterator[Violation]:
    """Application, PIL and asyncio imports.

    ``pil_module`` says the source is a module listed in
    ``PIL_ALLOWED_MODULES``; ``in_function`` says the statement is inside a
    function body. Pillow is allowed only when both are true.
    """
    statement = ast.unparse(node)
    for module in _imported_modules(node):
        top = _top_level(module)
        if top in APPLICATION_PACKAGES:
            rule, reason = RULE_APPLICATION_IMPORT, "the SDK must not import an application"
        elif top == "PIL":
            if pil_module and in_function:
                continue
            rule = RULE_PIL_IMPORT
            if pil_module:
                reason = "Pillow must be imported inside a function, never at module level"
            else:
                allowed = ", ".join(sorted(PIL_ALLOWED_MODULES))
                reason = f"Pillow may be imported only in {allowed}, inside a function"
        elif top in ENGINE_LIBRARIES:
            if engine_module and in_function:
                continue
            rule = RULE_ENGINE_IMPORT
            if engine_module:
                reason = f"{top} must be imported inside a function, never at module level"
            else:
                allowed = ", ".join(sorted(ENGINE_ALLOWED_MODULES))
                reason = f"{top} may be imported only in {allowed}, inside a function"
        elif top == "asyncio":
            rule, reason = RULE_ASYNCIO_IMPORT, "the SDK is synchronous only"
        else:
            continue
        yield Violation(rule, node.lineno, f"{reason}: `{statement}`")  # type: ignore[attr-defined]


def _nodes_inside_functions(tree: ast.AST) -> set[int]:
    """Return the ids of every node nested in a function body, at any depth."""
    inside: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
            for child in ast.walk(node):
                if child is not node:
                    inside.add(id(child))
    return inside


def find_violations(package: str, source: str, module: str | None = None) -> list[Violation]:
    """Return every rule violation in ``source``, which belongs to ``package``.

    ``package`` must be a key of ``ALLOWED_IMPORTS``; otherwise ValueError is
    raised, so a mistyped package name cannot pass silently. ``module`` is
    the file's path relative to the SDK root, such as
    ``intelligence/images.py``; it matters only for the Pillow rule, and
    None means a file that is not in ``PIL_ALLOWED_MODULES``. Source that is
    not valid Python raises SyntaxError. The result is sorted by line.
    """
    if package not in ALLOWED_IMPORTS:
        raise ValueError(f"unknown package {package!r}; add it to ALLOWED_IMPORTS")
    pil_module = module in PIL_ALLOWED_MODULES
    engine_module = module in ENGINE_ALLOWED_MODULES
    tree = ast.parse(source)
    inside = _nodes_inside_functions(tree)
    violations: list[Violation] = []
    for node in ast.walk(tree):
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            if isinstance(node, ast.ImportFrom) and node.level > 0:
                violations.append(
                    Violation(
                        RULE_RELATIVE_IMPORT,
                        node.lineno,
                        f"relative imports are not allowed: `{ast.unparse(node)}`",
                    )
                )
                continue
            violations.extend(_boundary_violations(package, node))
            violations.extend(
                _module_violations(
                    node, pil_module=pil_module, in_function=id(node) in inside, engine_module=engine_module
                )
            )
        elif isinstance(node, ast.AsyncFunctionDef):
            violations.append(
                Violation(RULE_ASYNC_DEF, node.lineno, f"async function {node.name!r}")
            )
        elif isinstance(node, ast.Await):
            violations.append(Violation(RULE_AWAIT, node.lineno, "await expression"))
    return sorted(violations, key=lambda item: (item.line, item.rule, item.detail))


def rules_found(package: str, source: str) -> list[str]:
    return [violation.rule for violation in find_violations(package, source)]


# Scanning a source tree.


def package_of(path: Path, root: Path) -> str:
    """Return the package a file belongs to: its first directory, or ROOT."""
    parts = path.relative_to(root).parts
    return parts[0] if len(parts) > 1 else ROOT


def discover_package_directories(root: Path) -> list[str]:
    """Return the names of all directories directly below the SDK root."""
    return sorted(
        entry.name
        for entry in root.iterdir()
        if entry.is_dir() and entry.name != "__pycache__"
    )


def scan_tree(root: Path) -> list[str]:
    """Return one message per violation in every Python file under ``root``.

    Each message starts with the file's path relative to ``root``. A file
    whose package has no table entry is reported instead of skipped.
    """
    messages: list[str] = []
    for path in sorted(root.rglob("*.py")):
        location = path.relative_to(root).as_posix()
        package = package_of(path, root)
        if package not in ALLOWED_IMPORTS:
            messages.append(f"{location}: [unlisted-package] {package!r} has no entry in ALLOWED_IMPORTS")
            continue
        source = path.read_text(encoding="utf-8")
        for violation in find_violations(package, source, location):
            messages.append(f"{location}:{violation}")
    return messages


# Tests of the table.


class AllowedImportTableTests(unittest.TestCase):
    def test_approved_rules(self) -> None:
        expected = {
            "core": set(),
            "contracts": set(),
            "ingestion": {"core", "contracts"},
            "providers": {"core", "contracts"},
            "intelligence": {"core", "contracts", "providers"},
            "checkpoints": {"core", "contracts"},
            "workflows": {
                "core",
                "contracts",
                "providers",
                "intelligence",
                "checkpoints",
                "compiler",
                "executor",
                "geometry",
                "verification",
                "exporters",
                "instructions",
            },
            "instructions": {"core", "contracts", "compiler", "geometry"},
        }
        for package, allowed in expected.items():
            with self.subTest(package=package):
                self.assertEqual(set(ALLOWED_IMPORTS[package]), allowed)

    def test_provisional_scaffold_packages_allow_only_core_and_contracts(self) -> None:
        scaffolds = PROVISIONAL_PACKAGES - {ROOT}
        self.assertEqual(
            scaffolds,
            {"compiler", "geometry", "assets", "versioning"},
        )
        for package in scaffolds:
            with self.subTest(package=package):
                self.assertEqual(set(ALLOWED_IMPORTS[package]), {"core", "contracts"})

    def test_exporters_may_use_geometry_but_never_the_compiler_or_the_executor(self) -> None:
        self.assertNotIn("exporters", PROVISIONAL_PACKAGES)
        self.assertEqual(set(ALLOWED_IMPORTS["exporters"]), {"core", "contracts", "geometry"})
        # The generation workflow joins the finished stages, and parts exports its checked designs to STL (owner
        # decision); no other package may import exporters.
        for package, allowed in ALLOWED_IMPORTS.items():
            with self.subTest(package=package):
                if package in ("workflows", "parts"):
                    self.assertIn("exporters", allowed)
                else:
                    self.assertNotIn("exporters", allowed)

    def test_verification_may_use_geometry_but_never_the_compiler_or_the_executor(self) -> None:
        self.assertNotIn("verification", PROVISIONAL_PACKAGES)
        self.assertEqual(set(ALLOWED_IMPORTS["verification"]), {"core", "contracts", "geometry"})
        # The generation workflow joins the finished stages, and parts checks its designs with verification (owner
        # decision); no other package may import verification.
        for package, allowed in ALLOWED_IMPORTS.items():
            with self.subTest(package=package):
                if package in ("workflows", "parts"):
                    self.assertIn("verification", allowed)
                else:
                    self.assertNotIn("verification", allowed)

    def test_parts_may_use_geometry_verification_and_exporters_but_never_the_compiler_or_the_executor(self) -> None:
        self.assertNotIn("parts", PROVISIONAL_PACKAGES)
        self.assertEqual(set(ALLOWED_IMPORTS["parts"]), {"contracts", "geometry", "verification", "exporters"})

    def test_the_executor_is_the_one_package_joining_the_compiler_to_geometry(self) -> None:
        self.assertEqual(set(ALLOWED_IMPORTS["executor"]), {"core", "contracts", "compiler", "geometry", "assets"})
        self.assertEqual(set(ALLOWED_IMPORTS["compiler"]), {"core", "contracts"})
        # Only the generation workflow joins the finished stages; no other package may import executor.
        for package, allowed in ALLOWED_IMPORTS.items():
            with self.subTest(package=package):
                if package == "workflows":
                    self.assertIn("executor", allowed)
                else:
                    self.assertNotIn("executor", allowed)

    def test_root_package_is_provisionally_allowed_nothing(self) -> None:
        self.assertIn(ROOT, PROVISIONAL_PACKAGES)
        self.assertEqual(ALLOWED_IMPORTS[ROOT], frozenset())

    def test_provisional_packages_all_have_entries(self) -> None:
        self.assertLessEqual(PROVISIONAL_PACKAGES, set(ALLOWED_IMPORTS))

    def test_allowed_sets_name_known_packages_and_never_the_package_itself(self) -> None:
        for package, allowed in ALLOWED_IMPORTS.items():
            with self.subTest(package=package):
                self.assertLessEqual(allowed, set(ALLOWED_IMPORTS) - {ROOT})
                self.assertNotIn(package, allowed)

    def test_allowed_imports_form_no_cycle(self) -> None:
        finished: set[str] = set()

        def visit(package: str, path: tuple[str, ...]) -> None:
            if package in path:
                self.fail(f"import cycle in ALLOWED_IMPORTS: {' -> '.join((*path, package))}")
            if package in finished:
                return
            for dependency in sorted(ALLOWED_IMPORTS[package]):
                visit(dependency, (*path, package))
            finished.add(package)

        for package in sorted(ALLOWED_IMPORTS):
            visit(package, ())

    def test_nothing_may_import_workflows_or_an_application(self) -> None:
        for package, allowed in ALLOWED_IMPORTS.items():
            with self.subTest(package=package):
                self.assertNotIn("workflows", allowed)
                self.assertFalse(allowed & APPLICATION_PACKAGES)


# Tests of the helper on synthetic sources.


class BoundaryViolationTests(unittest.TestCase):
    def assertOneViolation(self, package: str, source: str, rule: str, *fragments: str) -> None:
        violations = find_violations(package, source)
        self.assertEqual([violation.rule for violation in violations], [rule], violations)
        text = str(violations[0])
        for fragment in fragments:
            self.assertIn(fragment, text)

    def test_ingestion_importing_intelligence(self) -> None:
        self.assertOneViolation(
            "ingestion",
            "from shapein3d.intelligence import analyse\n",
            RULE_SDK_BOUNDARY,
            "'ingestion'",
            "'intelligence'",
            "from shapein3d.intelligence import analyse",
        )

    def test_providers_importing_intelligence(self) -> None:
        self.assertOneViolation(
            "providers", "import shapein3d.intelligence\n", RULE_SDK_BOUNDARY, "'intelligence'"
        )

    def test_intelligence_importing_ingestion(self) -> None:
        self.assertOneViolation(
            "intelligence",
            "from shapein3d.ingestion.uploads import ingest_upload\n",
            RULE_SDK_BOUNDARY,
            "'ingestion'",
        )

    def test_contracts_importing_core(self) -> None:
        self.assertOneViolation(
            "contracts",
            "from shapein3d.core.exceptions import ShapeIn3DError\n",
            RULE_SDK_BOUNDARY,
            "'core'",
            "no other SDK package",
        )

    def test_core_importing_contracts(self) -> None:
        self.assertOneViolation(
            "core", "from shapein3d.contracts import MediaKind\n", RULE_SDK_BOUNDARY, "'contracts'"
        )

    def test_checkpoints_importing_providers_or_intelligence(self) -> None:
        source = "import shapein3d.providers\nimport shapein3d.intelligence\n"
        self.assertEqual(rules_found("checkpoints", source), [RULE_SDK_BOUNDARY] * 2)

    def test_ingestion_importing_workflows(self) -> None:
        self.assertOneViolation(
            "ingestion", "import shapein3d.workflows\n", RULE_SDK_BOUNDARY, "'workflows'"
        )

    def test_nested_module_path(self) -> None:
        self.assertOneViolation(
            "providers",
            "from shapein3d.intelligence.deep.nested.module import thing\n",
            RULE_SDK_BOUNDARY,
            "'intelligence'",
        )

    def test_aliased_imports(self) -> None:
        cases = (
            "import shapein3d.intelligence as brain\n",
            "from shapein3d.intelligence import analyse as run\n",
            "from shapein3d import intelligence as brain\n",
            "from shapein3d import intelligence\n",
            "import os, shapein3d.intelligence as brain\n",
        )
        for source in cases:
            with self.subTest(source=source):
                self.assertEqual(rules_found("providers", source), [RULE_SDK_BOUNDARY])

    def test_each_offending_name_in_one_statement_is_reported(self) -> None:
        source = "from shapein3d import contracts, intelligence, checkpoints\n"
        violations = find_violations("providers", source)
        self.assertEqual(len(violations), 2)
        self.assertIn("'intelligence'", str(violations[0]) + str(violations[1]))
        self.assertIn("'checkpoints'", str(violations[0]) + str(violations[1]))

    def test_root_package_import_from_another_package(self) -> None:
        for source in (
            "import shapein3d\n",
            "from shapein3d import __version__\n",
            "from shapein3d import *\n",
        ):
            with self.subTest(source=source):
                violations = find_violations("contracts", source)
                self.assertEqual([v.rule for v in violations], [RULE_SDK_BOUNDARY])
                self.assertIn("root package", str(violations[0]))

    def test_unknown_sdk_package(self) -> None:
        self.assertOneViolation(
            "workflows", "import shapein3d.newthing\n", RULE_SDK_BOUNDARY, "unknown SDK package"
        )

    def test_imports_inside_functions_and_type_checking_blocks_are_checked(self) -> None:
        source = (
            "from typing import TYPE_CHECKING\n"
            "if TYPE_CHECKING:\n"
            "    from shapein3d.intelligence import Thing\n"
            "def lazy():\n"
            "    import shapein3d.ingestion\n"
        )
        violations = find_violations("providers", source)
        self.assertEqual([v.rule for v in violations], [RULE_SDK_BOUNDARY] * 2)
        self.assertEqual([v.line for v in violations], [3, 5])

    def test_unknown_package_argument_is_an_error(self) -> None:
        with self.assertRaises(ValueError):
            find_violations("not_a_package", "x = 1\n")

    def test_invalid_source_is_an_error(self) -> None:
        with self.assertRaises(SyntaxError):
            find_violations("core", "def broken(:\n")


class ApplicationImportTests(unittest.TestCase):
    def test_application_imports_are_reported_in_every_form(self) -> None:
        cases = (
            "import partscout\n",
            "import partscout.catalog\n",
            "from partscout import Catalog\n",
            "from spacefit.rooms import Room\n",
            "import spacefit as sf\n",
            "import apps\n",
            "import apps.partscout as ps\n",
            "from apps.spacefit import main\n",
        )
        for source in cases:
            with self.subTest(source=source):
                self.assertEqual(rules_found("workflows", source), [RULE_APPLICATION_IMPORT])

    def test_application_imports_are_reported_for_every_package(self) -> None:
        for package in ALLOWED_IMPORTS:
            with self.subTest(package=package):
                self.assertEqual(
                    rules_found(package, "import partscout\n"), [RULE_APPLICATION_IMPORT]
                )

    def test_message_names_the_import(self) -> None:
        (violation,) = find_violations("workflows", "from spacefit.rooms import Room\n")
        self.assertIn("from spacefit.rooms import Room", str(violation))
        self.assertIn(RULE_APPLICATION_IMPORT, str(violation))


class RelativeImportTests(unittest.TestCase):
    def test_relative_imports_are_reported(self) -> None:
        cases = (
            "from . import sibling\n",
            "from .sibling import thing\n",
            "from .. import parent\n",
            "from ..contracts import MediaKind\n",
            "from ...deep.module import x\n",
        )
        for source in cases:
            with self.subTest(source=source):
                self.assertEqual(rules_found("contracts", source), [RULE_RELATIVE_IMPORT])

    def test_relative_import_is_reported_once_even_when_it_names_a_package(self) -> None:
        self.assertEqual(
            rules_found("providers", "from .. import intelligence\n"), [RULE_RELATIVE_IMPORT]
        )


class SynchronousOnlyTests(unittest.TestCase):
    def test_async_def(self) -> None:
        (violation,) = find_violations("core", "async def fetch():\n    return 1\n")
        self.assertEqual(violation.rule, RULE_ASYNC_DEF)
        self.assertIn("'fetch'", str(violation))
        self.assertEqual(violation.line, 1)

    def test_async_method(self) -> None:
        source = "class Client:\n    async def call(self):\n        return 1\n"
        self.assertEqual(rules_found("providers", source), [RULE_ASYNC_DEF])

    def test_await(self) -> None:
        source = "async def run(task):\n    return await task\n"
        self.assertEqual(rules_found("core", source), [RULE_ASYNC_DEF, RULE_AWAIT])

    def test_await_alone_in_a_nested_expression(self) -> None:
        source = "async def run(task):\n    return [await task for _ in range(2)]\n"
        self.assertIn(RULE_AWAIT, rules_found("core", source))

    def test_asyncio_imports(self) -> None:
        cases = (
            "import asyncio\n",
            "import asyncio.subprocess\n",
            "import asyncio as aio\n",
            "from asyncio import sleep\n",
            "from asyncio.tasks import gather\n",
        )
        for source in cases:
            with self.subTest(source=source):
                self.assertEqual(rules_found("workflows", source), [RULE_ASYNCIO_IMPORT])

    def test_ordinary_functions_and_generators_are_clean(self) -> None:
        source = (
            "def fetch():\n    return 1\n"
            "def gen():\n    yield 1\n"
            "result = [x for x in gen()]\n"
        )
        self.assertEqual(find_violations("core", source), [])


class PillowImportTests(unittest.TestCase):
    def test_pil_imports_are_reported_in_every_form(self) -> None:
        cases = (
            "import PIL\n",
            "import PIL.Image\n",
            "import PIL.Image as pil_image\n",
            "from PIL import Image\n",
            "from PIL.Image import open\n",
        )
        for source in cases:
            with self.subTest(source=source):
                self.assertEqual(rules_found("intelligence", source), [RULE_PIL_IMPORT])

    def test_lazy_pil_import_inside_a_function_is_still_reported(self) -> None:
        source = "def prepare():\n    from PIL import Image\n    return Image\n"
        self.assertEqual(rules_found("intelligence", source), [RULE_PIL_IMPORT])

    def test_the_allowlist_is_exactly_intelligence_images(self) -> None:
        self.assertEqual(PIL_ALLOWED_MODULES, frozenset({"intelligence/images.py"}))

    def test_a_lazy_import_in_the_allowed_module_is_clean(self) -> None:
        cases = (
            "def prepare():\n    from PIL import Image\n    return Image\n",
            "def prepare():\n    import PIL.Image\n    return PIL.Image\n",
            "def prepare():\n    from PIL import Image, ImageOps\n    return Image, ImageOps\n",
            "class Preparer:\n    def prepare(self):\n        from PIL import Image\n        return Image\n",
            "def outer():\n    def inner():\n        from PIL import Image\n        return Image\n    return inner\n",
            "def prepare():\n    try:\n        from PIL import Image\n    except ImportError:\n        return None\n    return Image\n",
        )
        for source in cases:
            with self.subTest(source=source):
                self.assertEqual(find_violations("intelligence", source, "intelligence/images.py"), [])

    def test_a_module_level_import_in_the_allowed_module_is_reported(self) -> None:
        cases = (
            "from PIL import Image\n",
            "import PIL\n",
            "import PIL.Image as pil_image\n",
            "try:\n    from PIL import Image\nexcept ImportError:\n    Image = None\n",
            "from typing import TYPE_CHECKING\nif TYPE_CHECKING:\n    from PIL import Image\n",
            "class Preparer:\n    from PIL import Image\n",
        )
        for source in cases:
            with self.subTest(source=source):
                violations = find_violations("intelligence", source, "intelligence/images.py")
                self.assertEqual([item.rule for item in violations], [RULE_PIL_IMPORT])
                self.assertIn("inside a function", violations[0].detail)

    def test_every_other_module_is_still_refused_even_inside_functions(self) -> None:
        source = "def prepare():\n    from PIL import Image\n    return Image\n"
        others = (
            ("intelligence", "intelligence/__init__.py"),
            ("intelligence", "intelligence/detect.py"),
            ("intelligence", "intelligence/images/__init__.py"),
            ("intelligence", "intelligence/sub/images.py"),
            ("intelligence", "intelligence/Images.py"),
            ("intelligence", "images.py"),
            ("intelligence", None),
            ("providers", "providers/images.py"),
            ("ingestion", "ingestion/images.py"),
            ("contracts", "contracts/images.py"),
            ("workflows", "workflows/images.py"),
            (ROOT, "images.py"),
        )
        for package, module in others:
            with self.subTest(module=module):
                violations = find_violations(package, source, module)
                self.assertEqual([item.rule for item in violations], [RULE_PIL_IMPORT])
                self.assertIn("intelligence/images.py", violations[0].detail)

    def test_the_allowance_covers_only_pillow(self) -> None:
        source = (
            "def prepare():\n"
            "    import asyncio\n"
            "    import partscout\n"
            "    from shapein3d.workflows import run\n"
            "    from PIL import Image\n"
            "    return Image\n"
        )
        rules = sorted(item.rule for item in find_violations("intelligence", source, "intelligence/images.py"))
        self.assertEqual(rules, sorted([RULE_ASYNCIO_IMPORT, RULE_APPLICATION_IMPORT, RULE_SDK_BOUNDARY]))

    def test_the_scanner_passes_the_file_path(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "intelligence").mkdir()
            lazy = "def prepare():\n    from PIL import Image\n    return Image\n"
            (root / "intelligence" / "images.py").write_text(lazy, encoding="utf-8")
            (root / "intelligence" / "other.py").write_text(lazy, encoding="utf-8")
            (root / "providers").mkdir()
            (root / "providers" / "images.py").write_text(lazy, encoding="utf-8")
            messages = scan_tree(root)
        self.assertEqual(len(messages), 2)
        self.assertTrue(any(message.startswith("intelligence/other.py:") for message in messages))
        self.assertTrue(any(message.startswith("providers/images.py:") for message in messages))
        self.assertFalse(any(message.startswith("intelligence/images.py:") for message in messages))

    def test_a_module_level_import_in_the_real_file_would_be_found(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "intelligence").mkdir()
            (root / "intelligence" / "images.py").write_text("from PIL import Image\n", encoding="utf-8")
            messages = scan_tree(root)
        self.assertEqual(len(messages), 1)
        self.assertIn("[pil-import]", messages[0])


class EngineImportTests(unittest.TestCase):
    """numpy, trimesh and manifold3d are optional: only the loader may import them, lazily."""

    def test_engine_imports_are_reported_in_every_form(self) -> None:
        for library in sorted(ENGINE_LIBRARIES):
            for source in (
                f"import {library}\n",
                f"import {library}.sub\n",
                f"import {library} as alias\n",
                f"from {library} import thing\n",
                f"from {library}.sub import thing\n",
            ):
                with self.subTest(source=source):
                    self.assertEqual(rules_found("geometry", source), [RULE_ENGINE_IMPORT])
                    self.assertEqual(rules_found("contracts", source), [RULE_ENGINE_IMPORT])

    def test_a_lazy_engine_import_outside_the_loader_is_still_reported(self) -> None:
        source = "def load():\n    import numpy\n    return numpy\n"
        self.assertEqual(rules_found("geometry", source), [RULE_ENGINE_IMPORT])
        self.assertEqual(
            [v.rule for v in find_violations("geometry", source, "geometry/adapters/trimesh_manifold.py")],
            [RULE_ENGINE_IMPORT],
        )

    def test_the_allowlist_is_exactly_the_engine_loader(self) -> None:
        self.assertEqual(ENGINE_ALLOWED_MODULES, frozenset({"geometry/adapters/_engines.py"}))
        self.assertEqual(ENGINE_LIBRARIES, frozenset({"numpy", "trimesh", "manifold3d"}))

    def test_lazy_imports_in_the_loader_are_clean(self) -> None:
        cases = (
            "def load():\n    import numpy\n    import trimesh\n    import manifold3d\n    return numpy\n",
            "def load():\n    try:\n        import trimesh\n    except ImportError:\n        return None\n",
            "class Loader:\n    def load(self):\n        from manifold3d import Manifold\n        return Manifold\n",
        )
        for source in cases:
            with self.subTest(source=source):
                self.assertEqual(find_violations("geometry", source, "geometry/adapters/_engines.py"), [])

    def test_module_level_imports_in_the_loader_are_reported(self) -> None:
        cases = (
            "import numpy\n",
            "from trimesh import Trimesh\n",
            "try:\n    import manifold3d\nexcept ImportError:\n    manifold3d = None\n",
            "from typing import TYPE_CHECKING\nif TYPE_CHECKING:\n    import numpy\n",
            "class Loader:\n    import numpy\n",
        )
        for source in cases:
            with self.subTest(source=source):
                violations = find_violations("geometry", source, "geometry/adapters/_engines.py")
                self.assertEqual([item.rule for item in violations], [RULE_ENGINE_IMPORT])
                self.assertIn("inside a function", violations[0].detail)

    def test_the_allowance_covers_only_the_engines(self) -> None:
        source = "def load():\n    import asyncio\n    import partscout\n    from PIL import Image\n    import numpy\n"
        rules = sorted(item.rule for item in find_violations("geometry", source, "geometry/adapters/_engines.py"))
        self.assertEqual(rules, sorted([RULE_ASYNCIO_IMPORT, RULE_APPLICATION_IMPORT, RULE_PIL_IMPORT]))

    def test_similar_names_are_not_engines(self) -> None:
        source = "import numpyish\nimport trimesh_utils\nimport manifold\nfrom numpy_like import x\n"
        self.assertEqual(find_violations("geometry", source), [])

    def test_the_scanner_passes_the_file_path(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "geometry" / "adapters").mkdir(parents=True)
            lazy = "def load():\n    import numpy\n    return numpy\n"
            (root / "geometry" / "adapters" / "_engines.py").write_text(lazy, encoding="utf-8")
            (root / "geometry" / "adapters" / "other.py").write_text(lazy, encoding="utf-8")
            messages = scan_tree(root)
        self.assertEqual(len(messages), 1)
        self.assertTrue(messages[0].startswith("geometry/adapters/other.py:"))
        self.assertIn("[engine-import]", messages[0])

    def test_the_real_tree_imports_engines_only_in_the_loader(self) -> None:
        root = Path(shapein3d.__file__).resolve().parent
        engine_files = []
        for path in sorted(root.rglob("*.py")):
            tree = ast.parse(path.read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                if any(_top_level(m) in ENGINE_LIBRARIES for m in _imported_modules(node)):
                    engine_files.append(path.relative_to(root).as_posix())
        self.assertEqual(sorted(set(engine_files)), ["geometry/adapters/_engines.py"])


class CleanSourceTests(unittest.TestCase):
    def test_standard_library_and_third_party_imports_are_clean(self) -> None:
        source = (
            "import hashlib\n"
            "import json\n"
            "import unicodedata\n"
            "from collections.abc import Mapping\n"
            "from typing import Annotated, Protocol\n"
            "import idna\n"
            "from pydantic import BaseModel, Field\n"
            "from pydantic_core import PydanticCustomError\n"
        )
        for package in ALLOWED_IMPORTS:
            with self.subTest(package=package):
                self.assertEqual(find_violations(package, source), [])

    def test_allowed_sdk_imports_are_clean(self) -> None:
        for package, allowed in ALLOWED_IMPORTS.items():
            lines = [f"from shapein3d.{name}.module import thing_{name}" for name in sorted(allowed)]
            lines += [f"import shapein3d.{name} as alias_{name}" for name in sorted(allowed)]
            lines += [f"from shapein3d import {name}" for name in sorted(allowed)]
            with self.subTest(package=package):
                self.assertEqual(find_violations(package, "\n".join(lines) + "\n"), [])

    def test_a_package_may_import_itself(self) -> None:
        for package in ALLOWED_IMPORTS:
            if package == ROOT:
                source = "import shapein3d\nfrom shapein3d import __version__\n"
            else:
                source = (
                    f"import shapein3d.{package}\n"
                    f"from shapein3d.{package}.module import thing\n"
                    f"from shapein3d import {package}\n"
                )
            with self.subTest(package=package):
                self.assertEqual(find_violations(package, source), [])

    def test_lookalike_names_are_not_reported(self) -> None:
        source = (
            "import shapein3d_extras\n"
            "import partscout_utils\n"
            "import spacefit2\n"
            "import apps_helper\n"
            "import pillow\n"
            "import PILx\n"
            "import asyncio_helpers\n"
            "from asynciox import thing\n"
            "from shapein3d_contracts import thing\n"
        )
        self.assertEqual(find_violations("core", source), [])

    def test_names_in_strings_comments_and_attributes_are_not_imports(self) -> None:
        source = (
            '"""Mentions import asyncio and from PIL import Image."""\n'
            "# import partscout\n"
            "text = 'import shapein3d.intelligence'\n"
            "class Holder:\n"
            "    asyncio = None\n"
            "    PIL = None\n"
            "value = Holder.asyncio\n"
            "async_value = 1\n"
        )
        self.assertEqual(find_violations("core", source), [])

    def test_empty_source_is_clean(self) -> None:
        self.assertEqual(find_violations("core", ""), [])

    def test_violations_are_sorted_by_line(self) -> None:
        source = "import asyncio\nimport partscout\nfrom . import x\n"
        self.assertEqual([v.line for v in find_violations("core", source)], [1, 2, 3])


# Tests of the tree scanner on synthetic trees.


class ScanTreeTests(unittest.TestCase):
    def write(self, root: Path, relative: str, source: str) -> None:
        path = root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(source, encoding="utf-8")

    def test_messages_name_the_file_line_and_rule(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            self.write(root, "__init__.py", "")
            self.write(root, "ingestion/__init__.py", "")
            self.write(
                root,
                "ingestion/uploads.py",
                "import hashlib\nfrom shapein3d.intelligence import analyse\n",
            )
            messages = scan_tree(root)
        self.assertEqual(len(messages), 1)
        self.assertTrue(messages[0].startswith("ingestion/uploads.py:line 2: [sdk-boundary]"))
        self.assertIn("from shapein3d.intelligence import analyse", messages[0])

    def test_nested_files_belong_to_their_top_level_package(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            self.write(root, "contracts/deep/er/module.py", "import shapein3d.core\n")
            messages = scan_tree(root)
        self.assertEqual(len(messages), 1)
        self.assertTrue(messages[0].startswith("contracts/deep/er/module.py:"))

    def test_root_files_are_checked_as_the_root_package(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            self.write(root, "__init__.py", "import shapein3d.core\n")
            self.write(root, "version.py", "__version__ = '1'\n")
            messages = scan_tree(root)
        self.assertEqual(len(messages), 1)
        self.assertTrue(messages[0].startswith("__init__.py:"))

    def test_a_file_in_an_unlisted_package_is_reported_not_skipped(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            self.write(root, "newpackage/__init__.py", "")
            messages = scan_tree(root)
        self.assertEqual(len(messages), 1)
        self.assertIn("[unlisted-package]", messages[0])
        self.assertIn("newpackage", messages[0])

    def test_every_file_is_scanned(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for index in range(3):
                self.write(root, f"workflows/m{index}.py", "import asyncio\n")
            self.assertEqual(len(scan_tree(root)), 3)

    def test_clean_tree_has_no_messages(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            self.write(root, "__init__.py", "__version__ = '1'\n")
            self.write(root, "core/__init__.py", "import logging\n")
            self.write(root, "ingestion/uploads.py", "from shapein3d.contracts import X\n")
            self.assertEqual(scan_tree(root), [])

    def test_package_discovery_ignores_caches_and_files(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            self.write(root, "__init__.py", "")
            self.write(root, "core/__init__.py", "")
            self.write(root, "assets/data.txt", "")
            (root / "__pycache__").mkdir()
            self.assertEqual(discover_package_directories(root), ["assets", "core"])


# Tests of the real SDK source tree.


class SourceTreeTests(unittest.TestCase):
    root = Path(shapein3d.__file__).resolve().parent

    def test_sdk_root_is_found(self) -> None:
        self.assertEqual(self.root.name, SDK_NAME)
        self.assertTrue((self.root / "__init__.py").is_file())
        self.assertTrue((self.root / "core" / "exceptions.py").is_file())

    def test_every_package_directory_has_an_entry_in_the_table(self) -> None:
        unlisted = sorted(set(discover_package_directories(self.root)) - set(ALLOWED_IMPORTS))
        self.assertEqual(
            unlisted, [], f"add these packages to ALLOWED_IMPORTS with an explicit rule: {unlisted}"
        )

    def test_the_table_has_no_entry_for_a_missing_package(self) -> None:
        stale = sorted(set(ALLOWED_IMPORTS) - {ROOT} - set(discover_package_directories(self.root)))
        self.assertEqual(stale, [], f"remove or restore these packages: {stale}")

    def test_every_python_file_belongs_to_a_package_with_a_rule(self) -> None:
        files = sorted(self.root.rglob("*.py"))
        self.assertTrue(files)
        for path in files:
            with self.subTest(file=path.relative_to(self.root).as_posix()):
                self.assertIn(package_of(path, self.root), ALLOWED_IMPORTS)

    def test_every_package_with_python_files_is_scanned(self) -> None:
        scanned = {package_of(path, self.root) for path in self.root.rglob("*.py")}
        self.assertLessEqual(set(discover_package_directories(self.root)), scanned)

    def test_source_tree_obeys_import_and_synchronous_rules(self) -> None:
        messages = scan_tree(self.root)
        self.assertEqual(messages, [], "\n" + "\n".join(messages))


if __name__ == "__main__":
    unittest.main()
