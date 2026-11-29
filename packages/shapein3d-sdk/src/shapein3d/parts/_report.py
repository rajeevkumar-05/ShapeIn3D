"""What ``python -m shapein3d.parts check`` writes: the report lines, the STL exports and the report as JSON.

``report_lines`` gives the lines of ``report.txt``: the first is ``PASSES EVERY CHECK`` or ``FAILS: <n> findings``,
then one line per finding, in plain words, with its measured and required values. ``export_pack`` exports through
``shapein3d.exporters`` (binary STL, read back and compared before it is returned): every built part merged into one
file, ``part.stl`` when the check passes and ``part_NOT_OK.stl`` when parts were built but the check fails, and each
part and component on its own for the preview. An export that fails is itself a finding of rule ``export``, so a
design whose STL cannot be written never passes.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from shapein3d.contracts import ExportFormat
from shapein3d.exporters import ExportOptions, MeshExportError, export_mesh
from shapein3d.geometry import Mesh3D, merge_meshes
from shapein3d.parts._check import CheckReport, Finding
from shapein3d.parts._design import Design
from shapein3d.parts._measure import box_of

PASSES = "PASSES EVERY CHECK"
"""The first line of a report with no finding."""
REPORT_FILE = "report.txt"
STL_FILE = "part.stl"
"""All parts merged, written only when the design passes every check."""
NOT_OK_FILE = "part_NOT_OK.stl"
"""All built parts merged, written when parts were built but the design fails."""
PREVIEW_FILE = "preview.html"

_STRICT = ExportOptions()
_LENIENT = ExportOptions(allow_invalid=True)  # a failing part may have degenerate faces; it is still read back
_SINGULAR = {"pieces": "piece", "holes": "hole"}

Size = tuple[float, float, float]


@dataclass(frozen=True)
class PackExport:
    """The STL data of one checked design, and the findings once the export is done."""

    findings: tuple[Finding, ...]
    """The check's findings, then a finding for each export that failed."""
    stl_name: str | None
    """``part.stl``, ``part_NOT_OK.stl``, or None when no part was built or the export failed."""
    stl: bytes | None
    """The merged binary STL written as ``stl_name``."""
    parts: Mapping[str, bytes]
    """Each built part on its own as binary STL, by name, in design order (for the preview)."""
    components: Mapping[str, bytes]
    """Each component as binary STL, by name (for the preview)."""

    @property
    def ok(self) -> bool:
        """True only when there is no finding: every check passed and ``part.stl`` was exported."""
        return not self.findings


def export_pack(report: CheckReport) -> PackExport:
    """Export the parts of a checked design: merged (``part.stl`` or ``part_NOT_OK.stl``), and one by one."""
    findings = list(report.findings)
    built = report.build.parts
    stl_name: str | None = None
    stl: bytes | None = None
    if built:
        merged = merge_meshes(list(built.values()))
        if not findings:
            stl = _stl(merged, _STRICT, STL_FILE, tuple(built), findings)
            stl_name = STL_FILE if stl is not None else None
        if findings:
            stl = _stl(merged, _LENIENT, NOT_OK_FILE, tuple(built), findings)
            stl_name = NOT_OK_FILE if stl is not None else None
    parts = {name: data for name, mesh in built.items() if (data := _preview_stl(mesh)) is not None}
    components = {name: data for name, mesh in report.build.components.items() if (data := _preview_stl(mesh)) is not None}
    return PackExport(findings=tuple(findings), stl_name=stl_name, stl=stl, parts=parts, components=components)


def summary(findings: Sequence[Finding]) -> str:
    """``PASSES EVERY CHECK``, or ``FAILS: <n> findings``."""
    return f"FAILS: {len(findings)} findings" if findings else PASSES


def report_lines(findings: Sequence[Finding]) -> list[str]:
    """The lines of ``report.txt``: the summary, then each finding on its own line."""
    return [summary(findings), *(finding_line(finding) for finding in findings)]


def finding_line(finding: Finding) -> str:
    """One finding on one line: its rule, its message, and its measured and required values when it has them.

    A finding is a failure, so a measured value above the required one means the requirement is a maximum
    ("at most"), and one below it a minimum ("at least").
    """
    words = [f"{finding.rule}: {_one_line(finding.message)}"]
    values: list[str] = []
    measured, required, unit = finding.measured, finding.required, finding.unit
    if measured is not None:
        values.append(f"measured {_quantity(measured, unit)}")
    if required is not None:
        bound = "" if measured is None or measured == required else "at most " if measured > required else "at least "
        values.append(f"required {bound}{_quantity(required, unit)}")
    if values:
        words.append(f"({', '.join(values)})")
    return " ".join(words)


def size_of(mesh: Mesh3D) -> Size:
    """The size of the mesh's bounding box along x, y and z, in its unit (mm for parts)."""
    low, high = box_of(mesh)
    return (high[0] - low[0], high[1] - low[1], high[2] - low[2])


def size_text(size: Size) -> str:
    """``56.00 x 56.00 x 60.00 mm``."""
    return f"{size[0]:.2f} x {size[1]:.2f} x {size[2]:.2f} mm"


def report_json(design: Design, report: CheckReport, export: PackExport, written: Sequence[str], removed: Sequence[str]) -> dict[str, object]:
    """The report as JSON data: the summary and findings, each part's size, and the files written and removed."""
    built = report.build.parts
    parts = [
        {
            "name": part.name,
            "built": part.name in built,
            "size": [round(value, 6) for value in size_of(built[part.name])] if part.name in built else None,
        }
        for part in design.parts
    ]
    return {
        "design": design.name,
        "ok": export.ok,
        "summary": summary(export.findings),
        "findings": [finding.model_dump(mode="json") for finding in export.findings],
        "parts": parts,
        "stl": export.stl_name,
        "written": list(written),
        "removed": list(removed),
    }


def _stl(mesh: Mesh3D, options: ExportOptions, name: str, involved: tuple[str, ...], findings: list[Finding]) -> bytes | None:
    """``mesh`` as binary STL; None, with a finding added, if the exporter refuses it."""
    try:
        return export_mesh(mesh, ExportFormat.STL, options=options).data
    except MeshExportError as error:
        text = f"could not export the parts to {name}: the STL exporter reported {error.code.value} ({error})"
        findings.append(Finding(rule="export", involved=involved, message=text))
        return None


def _preview_stl(mesh: Mesh3D) -> bytes | None:
    try:
        return export_mesh(mesh, ExportFormat.STL, options=_LENIENT).data
    except MeshExportError:
        return None  # the merged export reports why; the preview lists the part as not shown


def _quantity(value: float, unit: str | None) -> str:
    if unit is None:
        return f"{value:g}"
    return f"{value:g} {_SINGULAR.get(unit, unit) if value == 1 else unit}"


def _one_line(text: str) -> str:
    """``text`` with every run of whitespace, line breaks included, as one space."""
    return " ".join(text.split())
