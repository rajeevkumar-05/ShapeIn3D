"""The public API inventory and its generated reference (M017, M018; docs/development/RELEASING.md).

Usage (from ``packages/shapein3d-sdk``)::

    python scripts/public_api.py              # print the inventory as JSON
    python scripts/public_api.py --check      # exit 1 if the snapshot or a generated reference page is out of date
    python scripts/public_api.py --write      # rewrite them after a deliberate, additive API change
    python scripts/public_api.py --coverage   # print how each public name is documented (reference, guides, README)

A public package is a package under ``shapein3d`` whose dotted name has no part starting with ``_``. Its public API is
its ``__all__``. The snapshot (``tests/fixtures/public_api.json``) is the reviewed record; ``tests/test_public_api.py``
fails when a name disappears (a breaking change) or appears without the snapshot being updated.

The reference is generated from the code only: ``docs/sdk/PUBLIC_API.md`` (the index, by category and by package) and
one page per package under ``docs/sdk/reference/``. Each entry shows the import, the kind, the defining module, the
signature (``inspect.signature``, with module paths shortened), the docstring as written in the source (for a constant,
the string literal that follows its assignment), enum members, public methods and properties, base classes, related
public names (those in the signature), and the guides and examples that import it. Nothing is written by hand, so an
entry says no more than the source does. A name that cannot be resolved, an anchor collision or a memory address in
the output stops generation with a message.
"""

from __future__ import annotations

import argparse
import ast
import dataclasses
import enum
import importlib
import inspect
import json
import pkgutil
import re
import sys
import typing
from collections.abc import Iterable, Mapping
from pathlib import Path

PACKAGE_DIR = Path(__file__).resolve().parent.parent
REPO = PACKAGE_DIR.parent.parent
SNAPSHOT = PACKAGE_DIR / "tests" / "fixtures" / "public_api.json"
DOCS = REPO / "docs" / "sdk"
REFERENCE = DOCS / "PUBLIC_API.md"
REFERENCE_DIR = DOCS / "reference"
GUIDES_DIR = DOCS / "guides"
EXAMPLES_DIR = REPO / "examples"
SDK_README = "../../packages/shapein3d-sdk/README.md"


class GenerationError(Exception):
    """The reference cannot be generated faithfully (an unresolvable name, a collision, unstable output)."""


# --- inventory ---------------------------------------------------------------------------------------------------


def public_packages() -> list[str]:
    import shapein3d

    names = []
    for info in pkgutil.walk_packages(shapein3d.__path__, "shapein3d."):
        if info.ispkg and not any(part.startswith("_") for part in info.name.split(".")):
            names.append(info.name)
    return sorted(names)


def collect() -> dict[str, list[str]]:
    """``{package: sorted __all__}`` for every public package that defines ``__all__``."""
    inventory: dict[str, list[str]] = {}
    for name in public_packages():
        module = importlib.import_module(name)
        exported = getattr(module, "__all__", None)
        if exported is not None:
            inventory[name] = sorted(exported)
    return inventory


def resolve(package: str, name: str) -> object:
    """The object ``package.name``; a :class:`GenerationError` naming it if it cannot be imported."""
    try:
        module = importlib.import_module(package)
    except ImportError as error:  # pragma: no cover - a broken package fails the whole suite anyway
        raise GenerationError(f"cannot import {package}: {error}") from error
    if not hasattr(module, name):
        raise GenerationError(f"{package}.__all__ lists {name!r}, which the package does not define")
    return getattr(module, name)


# --- categories --------------------------------------------------------------------------------------------------

# (key, title, documentation link relative to docs/sdk/, whether the link is a task guide)
CATEGORIES: tuple[tuple[str, str, str, bool], ...] = (
    ("geometry", "Geometry: primitives, meshes, units and measurement", "guides/geometry.md", True),
    ("transformations", "Transformations: vectors, transforms and moving meshes", "guides/transformations.md", True),
    ("assemblies", "Assemblies: composition and interference", "guides/assemblies.md", True),
    ("verification", "Verification: integrity, dimensions and clearance", "guides/verification.md", True),
    ("exchange", "Import and export of mesh files", "guides/exporting.md", True),
    ("errors", "Exceptions and error codes", "guides/error-handling.md", True),
    ("generation", "Geometry IR, compiler, executor, text instructions and generation workflows", f"{SDK_README}#geometry-compiler", False),
    ("mesh-processing", "Mesh kernels: Booleans, repair, simplification, readiness", f"{SDK_README}#meshes-and-geometry-kernels", False),
    ("media", "Media, detection, measurement and review contracts and workflows", f"{SDK_README}#contracts", False),
    ("assets", "Assets, revisions and geometry references", f"{SDK_README}#assets-and-versioning", False),
    ("core", "Configuration, logging and shared contract base", f"{SDK_README}#status", False),
)
CATEGORY_INDEX = {key: index for index, (key, *_rest) in enumerate(CATEGORIES)}

_NAMES: dict[str, set[str]] = {
    "transformations": {"Vector3D", "MeshVertex", "Transform3D", "DeterministicTransformKernel", "MeshTransformKernel", "MeshTransformRequest", "apply_mesh_transform"},
    "geometry": {"BoundingBox3D", "LengthUnit", "COORDINATE_CONVENTION", "MILLIMETRES_PER_UNIT"},
    "exchange": {"ExportFormat", "SUPPORTED_FORMATS", "MeshFileFormat", "MeshReadLimits", "read_mesh", "read_obj", "read_ply", "read_stl"},
    "assets": {"GeometryRef", "GeometryMetadata", "GeometryRepresentation", "AssetHistory", "AssetKind", "AssetMetadata", "AssetRef", "AssetRevision", "ContentDigest", "compute_revision_sha256", "validate_against_metadata"},
    "assemblies": {"AssemblySpec", "AssemblyPairResult", "AssemblyVerificationReport", "verify_assembly", "INTERFERING_KINDS", "PointLocation", "locate_point"},
    "verification": {"ClearanceLimits", "ClearanceSession", "DistanceAnalysis", "minimum_distance", "AnalysisStatus", "IndeterminateReason", "SelfIntersectionAnalysis", "analyze_self_intersections", "validate_mesh", "MeshValidationReport", "MeshIssue", "MeshIssueCode", "analyze_topology", "MeshTopology", "non_manifold_vertices", "TolerancePolicy", "values_close"},
    "mesh-processing": {"GeometryKernel", "KernelCapability", "KernelInfo", "RESERVED_CAPABILITIES", "SOLID_REQUIREMENTS", "OperationReadinessReport", "RequirementResult", "RequirementStatus", "check_operation_readiness", "SurfaceDeviation", "measure_surface_deviation", "feature_edges"},
    "core": {"ShapeIn3DConfig", "SDK_LOGGER_NAME", "get_logger", "ContractModel"},
    "media": {"DetectionWorkflow"},
}
_PATTERNS: tuple[tuple[str, str], ...] = (
    ("assemblies", r"Interference"),
    ("verification", r"Integrity|integrity"),
    ("mesh-processing", r"Repair|repair|REPAIR|Simplification|simplification|Simplif|Boolean|boolean|Readiness|readiness|REFUSAL|ACTION_SAFETY|CONSERVATIVE_ACTIONS|DEFECT_ACTIONS|CHECK_HINTS"),
)
_PACKAGE_DEFAULTS = {
    "shapein3d.assets": "assets",
    "shapein3d.versioning": "assets",
    "shapein3d.checkpoints": "media",
    "shapein3d.ingestion": "media",
    "shapein3d.intelligence": "media",
    "shapein3d.providers": "media",
    "shapein3d.contracts": "media",
    "shapein3d.compiler": "generation",
    "shapein3d.executor": "generation",
    "shapein3d.instructions": "generation",
    "shapein3d.workflows": "generation",
    "shapein3d.parts": "generation",
    "shapein3d.exporters": "exchange",
    "shapein3d.verification": "verification",
    "shapein3d.geometry.adapters": "mesh-processing",
    "shapein3d.geometry.formats": "exchange",
    "shapein3d.geometry.repair": "mesh-processing",
    "shapein3d.geometry.simplification": "geometry",
    "shapein3d.geometry": "geometry",
    "shapein3d.core": "core",
}


def category(package: str, name: str, value: object) -> str:
    """The documentation category of ``package.name``: one fixed key from :data:`CATEGORIES`."""
    if (inspect.isclass(value) and issubclass(value, BaseException)) or name.endswith("ErrorCode"):
        return "errors"
    for key, names in _NAMES.items():
        if name in names:
            return key
    if package.startswith("shapein3d.geometry") or package == "shapein3d.verification":
        for key, pattern in _PATTERNS:
            if re.search(pattern, name):
                return key
    if package not in _PACKAGE_DEFAULTS:
        raise GenerationError(f"no documentation category for package {package}; add it to _PACKAGE_DEFAULTS")
    return _PACKAGE_DEFAULTS[package]


# --- describing one object ---------------------------------------------------------------------------------------


def kind(value: object) -> str:
    if inspect.isclass(value):
        if issubclass(value, BaseException):
            return "exception"
        if issubclass(value, enum.Enum):
            return "enum"
        if getattr(value, "_is_protocol", False):
            return "protocol"
        return "class"
    if inspect.isfunction(value) or inspect.isbuiltin(value):
        return "function"
    if is_type_alias(value):
        return "type alias"
    return "constant"


def _docstring(value: object) -> str:
    """The object's own docstring (never one inherited from a base class), cleaned."""
    doc = value.__dict__.get("__doc__") if inspect.isclass(value) else getattr(value, "__doc__", None)
    return inspect.cleandoc(doc) if isinstance(doc, str) and doc.strip() else ""


def summary(text: str) -> str:
    """The first paragraph of ``text`` on one line."""
    return text.strip().split("\n\n", 1)[0].replace("\n", " ").strip()


_ADDRESS = re.compile(r" at 0x[0-9A-Fa-f]+")
_QUALIFIED = re.compile(r"(?<![\w.'\"])(?:[A-Za-z_]\w*\.)+(?=[A-Za-z_]\w*)")
_QUOTED = re.compile(r"('[^']*'|\"[^\"]*\")")


def _shorten(text: str) -> str:
    """``shapein3d.contracts.units.LengthUnit`` -> ``LengthUnit``, outside string literals."""
    parts = _QUOTED.split(text)
    return "".join(part if index % 2 else _QUALIFIED.sub("", part) for index, part in enumerate(parts))


_CONSTRAINTS = ("Gt", "Ge", "Lt", "Le", "MultipleOf", "MinLen", "MaxLen")


def _constraints(metadata: Iterable[object]) -> list[str]:
    """Numeric and length bounds from ``Annotated`` metadata (``annotated_types``, also inside a Pydantic FieldInfo)."""
    found: list[str] = []
    for item in metadata:
        name = type(item).__name__
        if name in _CONSTRAINTS and dataclasses.is_dataclass(item):
            (field,) = dataclasses.fields(item)
            found.append(f"{name}({value_text(getattr(item, field.name))})")
        elif hasattr(item, "metadata") and isinstance(getattr(item, "metadata", None), list):
            found += _constraints(item.metadata)
    return found


def _annotation_text(annotation: object) -> str:
    """A readable annotation: classes by name, ``Annotated`` reduced to its type and numeric or length bounds."""
    if isinstance(annotation, str):
        return annotation
    if annotation is type(None) or annotation is None:
        return "None"
    if annotation is Ellipsis:
        return "..."
    origin = typing.get_origin(annotation)
    args = typing.get_args(annotation)
    if origin is typing.Annotated:
        base = _annotation_text(args[0])
        bounds = _constraints(args[1:])
        return f"Annotated[{base}, {', '.join(bounds)}]" if bounds else base
    if origin is typing.Union or type(annotation).__name__ == "UnionType":
        return " | ".join(_annotation_text(arg) for arg in args)
    if origin is typing.Literal:
        return f"Literal[{', '.join(value_text(arg) for arg in args)}]"
    if origin is not None and args:
        name = getattr(origin, "__name__", None) or _shorten(repr(origin))
        if name == "Callable" and len(args) == 2 and isinstance(args[0], list):
            return f"Callable[[{', '.join(_annotation_text(a) for a in args[0])}], {_annotation_text(args[1])}]"
        return f"{name}[{', '.join(_annotation_text(arg) for arg in args)}]"
    if inspect.isclass(annotation):
        return annotation.__qualname__
    return _shorten(inspect.formatannotation(annotation))


def is_type_alias(value: object) -> bool:
    return typing.get_origin(value) in (typing.Annotated, typing.Union) or type(value).__name__ == "UnionType"


def value_text(value: object) -> str:
    """A stable textual form of a default or constant value (no memory address, enum members by name)."""
    if isinstance(value, enum.Enum):
        return f"{type(value).__name__}.{value.name}"
    if inspect.isclass(value) or inspect.isfunction(value) or inspect.isbuiltin(value):
        return value.__name__
    if isinstance(value, frozenset | set):
        items = sorted(value_text(item) for item in value)
        return f"{type(value).__name__}({{{', '.join(items)}}})" if items else f"{type(value).__name__}()"
    if isinstance(value, tuple):
        items = [value_text(item) for item in value]
        return f"({', '.join(items)}{',' if len(items) == 1 else ''})"
    if isinstance(value, Mapping):
        return "{" + ", ".join(f"{value_text(k)}: {value_text(v)}" for k, v in value.items()) + "}"
    return _ADDRESS.sub("", _shorten(repr(value)))


def constant_line(value: object) -> str:
    """One line describing a constant's value, short enough to read."""
    if is_type_alias(value):
        return f"Type alias: `{_annotation_text(value)}`"
    text = value_text(value)
    if len(text) <= 300:
        return f"Value (`{type(value).__name__}`): `{text}`"
    if isinstance(value, Mapping):
        keys = ", ".join(f"`{value_text(k)}`" for k in value)
        return f"Value: a `{type(value).__name__}` of {len(value)} entries, with the keys {keys}." if len(keys) <= 1500 else f"Value: a `{type(value).__name__}` of {len(value)} entries."
    if isinstance(value, tuple | frozenset | set):
        return f"Value: a `{type(value).__name__}` of {len(value)} items."
    return f"Value: a `{type(value).__name__}` instance (described below)."


def _has_own_signature(cls: type) -> bool:
    try:
        from pydantic import BaseModel
    except ImportError:  # pragma: no cover - pydantic is a base dependency
        BaseModel = None  # type: ignore[assignment,misc]  # noqa: N806
    if BaseModel is not None and issubclass(cls, BaseModel):
        return True
    for base in cls.__mro__:
        if "__init__" in base.__dict__ or "__new__" in base.__dict__:
            return base.__module__.startswith("shapein3d")
    return False


def signature(value: object, *, drop_first: bool = False, wrap: bool = True) -> str | None:
    """``name(params) -> return`` with shortened annotations, wrapped one parameter per line when long."""
    if inspect.isclass(value) and (issubclass(value, enum.Enum) or getattr(value, "_is_protocol", False) or not _has_own_signature(value)):
        return None
    try:
        sig = inspect.signature(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None
    params = list(sig.parameters.values())
    if drop_first and params:
        params = params[1:]
    rendered: list[str] = []
    seen_keyword_only = False
    for index, param in enumerate(params):
        if param.kind is inspect.Parameter.KEYWORD_ONLY and not seen_keyword_only:
            seen_keyword_only = True
            if not any(p.kind is inspect.Parameter.VAR_POSITIONAL for p in params):
                rendered.append("*")
        if param.kind is inspect.Parameter.VAR_POSITIONAL:
            seen_keyword_only = True
        text = param.name
        if param.kind is inspect.Parameter.VAR_POSITIONAL:
            text = "*" + text
        elif param.kind is inspect.Parameter.VAR_KEYWORD:
            text = "**" + text
        if param.annotation is not inspect.Parameter.empty:
            text += f": {_annotation_text(param.annotation)}"
        if param.default is not inspect.Parameter.empty:
            text += f" = {value_text(param.default)}" if param.annotation is not inspect.Parameter.empty else f"={value_text(param.default)}"
        rendered.append(text)
        is_last_positional_only = param.kind is inspect.Parameter.POSITIONAL_ONLY and (
            index + 1 == len(params) or params[index + 1].kind is not inspect.Parameter.POSITIONAL_ONLY
        )
        if is_last_positional_only:
            rendered.append("/")
    returns = ""
    if sig.return_annotation is not inspect.Signature.empty and not inspect.isclass(value):
        returns = f" -> {_annotation_text(sig.return_annotation)}"
    name = getattr(value, "__name__", "")
    one_line = f"{name}({', '.join(rendered)}){returns}"
    if not wrap or len(one_line) <= 100:
        return one_line
    return f"{name}(\n" + "".join(f"    {item},\n" for item in rendered) + f"){returns}"


def _annotation_objects(annotation: object, namespace: dict[str, object]) -> Iterable[object]:
    if isinstance(annotation, str):
        for identifier in re.findall(r"[A-Za-z_]\w*", annotation):
            if identifier in namespace:
                yield namespace[identifier]
        return
    if inspect.isclass(annotation):
        yield annotation
    for argument in typing.get_args(annotation):
        yield from _annotation_objects(argument, namespace)


def signature_objects(value: object) -> list[object]:
    """The objects named in the annotations of ``value``'s signature (and its methods', for a class)."""
    targets: list[object] = [value]
    if inspect.isclass(value):
        targets = [member for _name, member in _methods(value)]
        if _has_own_signature(value):
            targets.append(value)
    found: list[object] = []
    for target in targets:
        function = target.fget if isinstance(target, property) else target
        function = getattr(function, "__func__", function)
        defining = sys.modules.get(getattr(function, "__module__", None) or "")
        namespace: dict[str, object] = dict(vars(defining)) if defining is not None else {}
        try:
            sig = inspect.signature(function)  # type: ignore[arg-type]
        except (TypeError, ValueError):
            continue
        for param in sig.parameters.values():
            found.extend(_annotation_objects(param.annotation, namespace))
        found.extend(_annotation_objects(sig.return_annotation, namespace))
    return found


def _methods(cls: type) -> list[tuple[str, object]]:
    """The public methods and properties that ``cls`` itself defines, in definition order."""
    members: list[tuple[str, object]] = []
    for name, member in cls.__dict__.items():
        if name.startswith("_"):
            continue
        if isinstance(member, classmethod | staticmethod) or inspect.isfunction(member) or isinstance(member, property):
            members.append((name, member))
    return members


# --- attribute docstrings and usage ------------------------------------------------------------------------------


def _module_names(package: str) -> list[str]:
    module = importlib.import_module(package)
    names = [package]
    if hasattr(module, "__path__"):
        names += [info.name for info in pkgutil.walk_packages(module.__path__, package + ".")]
    return sorted(names)


def constant_origin(package: str, name: str, value: object) -> tuple[str, str] | None:
    """``(module, docstring)`` for a constant assigned at module level under ``package``, or ``None``."""
    for module_name in _module_names(package):
        module = importlib.import_module(module_name)
        if getattr(module, name, None) is not value or module.__file__ is None:
            continue
        tree = ast.parse(Path(module.__file__).read_text(encoding="utf-8"))
        body = tree.body
        for index, node in enumerate(body):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target] if isinstance(node, ast.AnnAssign) else []
            if not any(isinstance(target, ast.Name) and target.id == name for target in targets):
                continue
            doc = ""
            if index + 1 < len(body):
                following = body[index + 1]
                if isinstance(following, ast.Expr) and isinstance(following.value, ast.Constant) and isinstance(following.value.value, str):
                    doc = inspect.cleandoc(following.value.value)
            return module_name, doc
    return None


def python_blocks(path: Path) -> list[str]:
    """The fenced ``python`` code blocks of a Markdown file, in order."""
    text = path.read_text(encoding="utf-8").replace("\r\n", "\n")
    return re.findall(r"^```python\n(.*?)^```", text, flags=re.DOTALL | re.MULTILINE)


def imported_names(source: str) -> list[tuple[str, str]]:
    """``(module, name)`` for every ``from shapein3d... import name`` in ``source``."""
    found = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.ImportFrom) and node.module and node.module.split(".")[0] == "shapein3d":
            found += [(node.module, alias.name) for alias in node.names]
    return sorted(set(found))


def documentation_sources() -> list[tuple[str, str]]:
    """``(path relative to the repository, source)`` of every guide code block and example script."""
    sources = []
    for guide in sorted(GUIDES_DIR.glob("*.md")):
        sources += [(guide.relative_to(REPO).as_posix(), block) for block in python_blocks(guide)]
    for script in sorted(EXAMPLES_DIR.glob("*/*.py")):
        sources.append((script.relative_to(REPO).as_posix(), script.read_text(encoding="utf-8")))
    return sources


# --- the reference -----------------------------------------------------------------------------------------------


def anchor(name: str) -> str:
    """The GitHub heading anchor of ``### `name```."""
    return name.lower()


class Model:
    """Everything the pages need, computed once from the inventory."""

    def __init__(self, inventory: dict[str, list[str]]) -> None:
        self.inventory = inventory
        self.values = {(package, name): resolve(package, name) for package, names in inventory.items() for name in names}
        exporters: dict[int, list[tuple[str, str]]] = {}
        for key, value in self.values.items():
            if inspect.isclass(value) or inspect.isfunction(value):
                exporters.setdefault(id(value), []).append(key)
        self.exporters = exporters
        self.canonical: dict[tuple[str, str], tuple[str, str]] = {}
        for key, value in self.values.items():
            self.canonical[key] = self._canonical(key, value)
        self.categories = {key: category(*key, value) for key, value in self.values.items()}
        self.usage: dict[tuple[str, str], list[str]] = {}
        for path, source in documentation_sources():
            for module, name in imported_names(source):
                key = (module, name)
                if key not in self.values:
                    continue  # tests/test_docs.py reports imports of non-public names
                target = self.canonical[key]
                self.usage.setdefault(target, [])
                if path not in self.usage[target]:
                    self.usage[target].append(path)
        for package in inventory:
            anchors = [anchor(name) for name in inventory[package]]
            if len(anchors) != len(set(anchors)):
                raise GenerationError(f"two names in {package} have the same anchor")

    def _canonical(self, key: tuple[str, str], value: object) -> tuple[str, str]:
        candidates = self.exporters.get(id(value), [key]) if (inspect.isclass(value) or inspect.isfunction(value)) else [key]
        module = getattr(value, "__module__", "") or ""
        own_name = getattr(value, "__name__", None)

        def rank(candidate: tuple[str, str]) -> tuple[int, int, int, str, str]:
            package, name = candidate
            return (0 if name == own_name else 1, 0 if module.startswith(package + ".") or module == package else 1, len(package), package, name)

        return min(candidates, key=rank)

    def link(self, key: tuple[str, str], *, from_package: str | None) -> str:
        package, name = key
        page = "" if from_package == package else (f"{package}.md" if from_package is not None else f"reference/{package}.md")
        return f"[`{name}`]({page}#{anchor(name)})"

    def defined_in(self, key: tuple[str, str]) -> str | None:
        value = self.values[key]
        if inspect.isclass(value) or inspect.isfunction(value):
            return getattr(value, "__module__", None)
        origin = constant_origin(key[0], key[1], value)
        return origin[0] if origin else None

    def description(self, key: tuple[str, str]) -> str:
        value = self.values[key]
        if inspect.isclass(value) or inspect.isfunction(value):
            return _docstring(value)
        origin = constant_origin(key[0], key[1], value)
        return origin[1] if origin else ""


_SECTION = re.compile(r"^(Args|Arguments|Parameters|Returns|Raises|Yields|Attributes|Fields|Example|Examples|Note|Notes|Warning|Warnings):$")
_SECTION_ITEM = re.compile(r"^    (\S[^:]*?):\s+(.*)$")


def _markdown(text: str) -> str:
    """A docstring as Markdown, without changing its words.

    Google-style sections (``Raises:`` followed by indented ``Name: text`` items) become a bold label and a list, so
    the items do not run together; nothing else is reflowed. ``<`` is escaped and a leading ``#`` cannot start a
    heading.
    """
    out: list[str] = []
    in_section = False
    for raw in text.split("\n"):
        line = raw.replace("<", "&lt;")
        if line.lstrip().startswith("#"):
            line = line.replace("#", "\\#", 1)
        if _SECTION.match(line):
            out += ["", f"**{line[:-1]}:**", ""]
            in_section = True
            continue
        if in_section:
            item = _SECTION_ITEM.match(line)
            if item:
                out.append(f"- `{item.group(1)}`: {item.group(2)}")
                continue
            if line.startswith("        ") and out and out[-1].startswith("- "):
                out[-1] += " " + line.strip()
                continue
            if line.startswith("    ") and line.strip():
                out.append(f"- {line.strip()}")
                continue
            in_section = False
            if line.strip():
                out.append("")
        out.append(line)
    return "\n".join(out).replace("::\n", ":\n").strip("\n")


def _guide_link(key: str, *, depth: str) -> str:
    """A link to the category's documentation; ``depth`` is the path from the page to ``docs/sdk/``."""
    _key, title, target, _is_guide = CATEGORIES[CATEGORY_INDEX[key]]
    return f"[{title}]({depth}{target})"


def entry(model: Model, package: str, name: str) -> list[str]:
    key = (package, name)
    value = model.values[key]
    canonical = model.canonical[key]
    lines = [f"### `{name}`", ""]
    if canonical != key:
        lines += [f"{kind(value).capitalize()} `from {package} import {name}`: the same object as {model.link(canonical, from_package=package)}.", ""]
        return lines
    facts = [kind(value), f"`from {package} import {name}`"]
    defined = model.defined_in(key)
    if defined and defined != package:
        facts.append(f"defined in `{defined}`")
    lines += [" · ".join(facts), ""]
    sig = signature(value)
    if sig:
        lines += ["```python", sig, "```", ""]
    if not (inspect.isclass(value) or inspect.isfunction(value)):
        lines += [constant_line(value), ""]
    description = model.description(key)
    lines += [_markdown(description) if description else "_No docstring in the source._", ""]
    if inspect.isclass(value):
        bases = [base for base in value.__bases__ if base is not object]
        if bases:
            rendered = []
            for base in bases:
                public = model.exporters.get(id(base))
                rendered.append(model.link(model.canonical[public[0]], from_package=package) if public else f"`{_shorten(base.__module__ + '.' + base.__qualname__)}`")
            lines += ["Bases: " + ", ".join(rendered), ""]
        if issubclass(value, enum.Enum):
            lines += ["| Member | Value |", "|---|---|"]
            lines += [f"| `{member.name}` | `{value_text(member.value)}` |" for member in value]
            lines.append("")
        methods = _methods(value)
        if methods:
            lines += ["Members:", ""]
            for method_name, member in methods:
                if isinstance(member, property):
                    returns = signature(member.fget, wrap=False) if member.fget else None
                    annotation = returns.rsplit(" -> ", 1)[1] if returns and " -> " in returns else ""
                    text = f"`{method_name}`" + (f" (property, `{annotation}`)" if annotation else " (property)")
                    doc = summary(_docstring(member.fget)) if member.fget else ""
                else:
                    function = getattr(member, "__func__", member)
                    is_static = isinstance(member, staticmethod)
                    sig_text = signature(function, drop_first=not is_static, wrap=False)
                    prefix = "classmethod " if isinstance(member, classmethod) else "staticmethod " if is_static else ""
                    text = f"{prefix}`{sig_text or method_name + '(...)'}`"
                    doc = summary(_docstring(function))
                lines.append(f"- {text}" + (f": {_markdown(doc)}" if doc else ""))
            lines.append("")
    related = []
    for obj in (list(_annotation_objects(value, {})) if is_type_alias(value) else signature_objects(value)):
        public = model.exporters.get(id(obj))
        if public:
            target = model.canonical[public[0]]
            if target != key and target not in related:
                related.append(target)
    if related:
        lines += ["Related: " + ", ".join(model.link(target, from_package=package) for target in sorted(related)), ""]
    also = [other for other in model.exporters.get(id(value), []) if other != key] if (inspect.isclass(value) or inspect.isfunction(value)) else []
    if also:
        lines += ["Also exported as: " + ", ".join(f"`{p}.{n}`" for p, n in sorted(also)), ""]
    used = model.usage.get(key, [])
    guide = _guide_link(model.categories[key], depth="../")
    lines += [f"Documentation: {guide}" + ("" if not used else "; used in " + ", ".join(f"[{Path(path).name if path.startswith('docs/') else path}](../../../{path})" for path in used)), ""]
    return lines


def package_page(model: Model, package: str) -> str:
    import shapein3d

    names = model.inventory[package]
    module = importlib.import_module(package)
    lines = [
        f"# `{package}`",
        "",
        f"Generated by `packages/shapein3d-sdk/scripts/public_api.py --write` for version {shapein3d.__version__}. Do not edit by hand.",
        "",
    ]
    doc = _docstring(module)
    if doc:
        lines += [_markdown(summary(doc)), ""]
    lines += [f"{len(names)} public names. Back to the [index](../PUBLIC_API.md).", ""]
    for name in names:
        lines += entry(model, package, name)
    return "\n".join(lines).rstrip("\n") + "\n"


def index_page(model: Model) -> str:
    import shapein3d

    inventory = model.inventory
    total = sum(len(names) for names in inventory.values())
    lines = [
        "# ShapeIn3D SDK public API",
        "",
        f"Generated by `packages/shapein3d-sdk/scripts/public_api.py --write` for version {shapein3d.__version__}. Do not edit by hand.",
        "",
        f"Every name below is importable from the package it is listed under ({total} names in {len(inventory)} packages).",
        "Anything else, including every module or name that starts with `_`, is internal and can change without notice.",
        "The stability policy is in [docs/development/RELEASING.md](../development/RELEASING.md). Task-oriented guides are",
        "listed in the [SDK documentation index](README.md), and the full usage reference is the",
        f"[SDK README]({SDK_README}).",
        "",
        "Each name links to its entry in the per-package reference: import, signature, docstring, members, related names",
        "and the guides and examples that use it, all generated from the source.",
        "",
        "## By category",
        "",
        "| Category | Documentation | Names |",
        "|---|---|---|",
    ]
    for category_key, title, target, is_guide in CATEGORIES:
        keys = sorted(k for k, v in model.categories.items() if v == category_key and model.canonical[k] == k)
        kind_of_link = "guide" if is_guide else "SDK README"
        lines.append(f"| {title} | [{kind_of_link}]({target}) | {len(keys)} |")
    lines += ["", "A class or function exported by several packages is counted once, under its main package.", ""]
    lines += ["## By package", ""]
    for package, names in inventory.items():
        lines += [f"### [`{package}`](reference/{package}.md)", "", "| Name | Kind | Summary |", "|---|---|---|"]
        for name in names:
            key = (package, name)
            value = model.values[key]
            description = summary(model.description(model.canonical[key])).replace("|", "\\|").replace("<", "&lt;")
            lines.append(f"| {model.link(key, from_package=None)} | {kind(value)} | {description} |")
        lines.append("")
    return "\n".join(lines)


def pages(inventory: dict[str, list[str]]) -> dict[Path, str]:
    """Every generated page, by path."""
    model = Model(inventory)
    generated = {REFERENCE: index_page(model)}
    for package in inventory:
        generated[REFERENCE_DIR / f"{package}.md"] = package_page(model, package)
    for path, text in generated.items():
        if re.search(r"0x[0-9A-Fa-f]{6,}", text):
            raise GenerationError(f"{path.name} would contain a memory address; give the value a stable textual form")
    return generated


def coverage(inventory: dict[str, list[str]]) -> dict[str, dict[str, object]]:
    """How each canonical public name is documented: by docstring, in a guide, in the SDK README."""
    model = Model(inventory)
    guides = "\n".join(path.read_text(encoding="utf-8") for path in sorted(GUIDES_DIR.glob("*.md")))
    readme = (PACKAGE_DIR / "README.md").read_text(encoding="utf-8")
    result: dict[str, dict[str, object]] = {}
    for key in sorted(k for k in model.values if model.canonical[k] == k):
        name = key[1]
        pattern = re.compile(rf"(?<![\w.]){re.escape(name)}(?!\w)")
        result[f"{key[0]}.{name}"] = {
            "category": model.categories[key],
            "described": bool(model.description(key)),
            "guide": bool(pattern.search(guides)),
            "readme": bool(pattern.search(readme)),
            "used_in_examples": model.usage.get(key, []),
        }
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--check", action="store_true", help="Fail if the snapshot or a reference page is out of date.")
    group.add_argument("--write", action="store_true", help="Rewrite the snapshot and the reference pages.")
    group.add_argument("--coverage", action="store_true", help="Print how every public name is documented, as JSON.")
    args = parser.parse_args()
    inventory = collect()
    text = json.dumps(inventory, indent=2) + "\n"
    try:
        if args.coverage:
            sys.stdout.write(json.dumps(coverage(inventory), indent=2) + "\n")
            return 0
        generated = pages(inventory) if (args.write or args.check) else {}
    except GenerationError as error:
        print(f"error: {error}", file=sys.stderr)
        return 2
    if args.write:
        SNAPSHOT.write_text(text, encoding="utf-8", newline="\n")
        REFERENCE_DIR.mkdir(parents=True, exist_ok=True)
        for stale in sorted(REFERENCE_DIR.glob("*.md")):
            if stale not in generated:
                stale.unlink()
        for path, page in generated.items():
            path.write_text(page, encoding="utf-8", newline="\n")
        print(f"wrote {SNAPSHOT.name} and {len(generated)} reference pages: {sum(map(len, inventory.values()))} names")
        return 0
    if args.check:
        stale_paths = []
        if not SNAPSHOT.exists() or json.loads(SNAPSHOT.read_text(encoding="utf-8")) != inventory:
            stale_paths.append(str(SNAPSHOT))
        for path, page in generated.items():
            if not path.exists() or path.read_text(encoding="utf-8").replace("\r\n", "\n") != page:
                stale_paths.append(str(path))
        stale_paths += [str(path) for path in sorted(REFERENCE_DIR.glob("*.md")) if path not in generated]
        if stale_paths:
            print("out of date (run scripts/public_api.py --write after reviewing the change):\n  " + "\n  ".join(stale_paths))
            return 1
        print("public API inventory and reference are current")
        return 0
    sys.stdout.write(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
