"""The "Parts inside" routes and the pack view's "Parts inside" summary.

``GET /api/parts/library`` gives the parts library (or the plain reason it is off), ``POST /api/parts/describe``
maps words to library parts, and ``POST /api/parts/plan`` places the chosen parts in a body and gives the summary.
None of them writes anything: Kiro writes the pack's ``parts_inside.json`` and runs ``studio_body.py make``.

``pack_parts_inside`` gives the summary of a pack that has a ``parts_inside.json``; the app's own checks of it (by
dimensions: room for every part, port and shaft; pins, screws and holes) turn the matching marks to a cross.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

import studio_body as body
from studio_files import StrictJSONError, parse_strict_json, read_bounded
from studio_parts_library import Library, library_or_error, match_description
from studio_server import ApiRequest, ApiResponse

MSG_NO_LIBRARY = "Parts inside is off because the parts library has a problem."
MSG_BAD = "The Mold & Magic page sent something it should not have. Reload it."
MAX_SPEC_BYTES = 200_000


class PartsRoutes:
    """``/api/parts/...``. The library is read once, when Mold & Magic starts; a bad file never stops it."""

    def __init__(self, saved_printer: Callable[[], Mapping[str, Any] | None], library_path: Path | None = None) -> None:
        self.library, self.problem = library_or_error(library_path) if library_path else library_or_error()
        self._printer = saved_printer

    def __call__(self, request: ApiRequest) -> ApiResponse:
        seg = request.segments
        if len(seg) != 3 or seg[2] not in ("library", "describe", "plan"):
            return ApiResponse.error(404, "no_such_page", "There is no such page in Mold & Magic. Go back to My objects.")
        wanted = "GET" if seg[2] == "library" else "POST"
        if request.method != wanted:
            return ApiResponse.error(405, "method_not_allowed", "This action is not available here.")
        if seg[2] == "library":
            return self._library()
        if self.library is None:
            return ApiResponse.error(503, "library_broken", self.problem or MSG_NO_LIBRARY)
        body_in = request.body or {}
        if seg[2] == "describe":
            text = body_in.get("text")
            if not isinstance(text, str) or set(body_in) - {"text"}:
                return ApiResponse.error(400, "bad_body", MSG_BAD)
            found, unknown = match_description(text, self.library)
            return ApiResponse(200, {
                "parts": [{"id": part.id, "name": part.name, "count": count} for part, count in found],
                "unknown": unknown,
            })
        return self._plan(body_in)

    def _library(self) -> ApiResponse:
        if self.library is None:
            return ApiResponse(200, {"parts": [], "problem": self.problem, "limits": body.LIMITS_TEXT})
        return ApiResponse(200, {
            "parts": [part.as_dict() for part in self.library.parts.values()],
            "problem": None,
            "bodies": list(body.BODIES),
            "limits": body.LIMITS_TEXT,
        })

    def _plan(self, data: Mapping[str, Any]) -> ApiResponse:
        assert self.library is not None
        spec_in = {"format": 1, "name": "preview", **{k: v for k, v in data.items() if k in ("body", "parts", "style", "diameter")}}
        if set(data) - {"body", "parts", "style", "diameter"}:
            return ApiResponse.error(400, "bad_body", MSG_BAD)
        try:
            spec = body.parse_spec(spec_in, self.library)
        except body.SpecError as error:
            return ApiResponse.error(400, "bad_parts", "; ".join(error.problems))
        plan = body.plan_body(spec, self._printer())
        return ApiResponse(200, plan_view(plan))


def plan_view(plan: body.Plan) -> dict[str, Any]:
    info = body.summary(plan)
    first = plan.design["parts"][0]["features"][0]
    if first["block"] == "shell":
        info["size"] = " x ".join(f"{v:g}" for v in first["size"]) + " mm (base)"
    elif "diameter" in first:
        info["size"] = f"{first['diameter']:g} mm across"
    else:
        info["size"] = f"{first['outer']:g} mm across"
    return info


def pack_parts_inside(folder: Path, library: Library | None, printer: Mapping[str, Any] | None) -> dict[str, Any] | None:
    """The pack's "Parts inside" summary, or None when the pack was not made from a parts list."""
    path = folder / body.SPEC_NAME
    if not path.is_file():
        return None
    if library is None:
        return {"problem": MSG_NO_LIBRARY, "rows": [], "findings": [], "notes": [], "ok": False, "limits": body.LIMITS_TEXT}
    try:
        data = parse_strict_json(read_bounded(path, MAX_SPEC_BYTES))
        spec = body.parse_spec(data, library)
    except (OSError, StrictJSONError, ValueError) as error:
        problems = error.problems if isinstance(error, body.SpecError) else (f"{body.SPEC_NAME} cannot be read",)
        return {"problem": "; ".join(problems), "rows": [], "findings": [], "notes": [], "ok": False, "limits": body.LIMITS_TEXT}
    plan = body.plan_body(spec, printer)
    info = plan_view(plan)
    try:
        on_disk = parse_strict_json(read_bounded(folder / "design.json"))
    except (OSError, StrictJSONError, ValueError):
        on_disk = None
    info["designMatches"] = on_disk == json.loads(json.dumps(plan.design))
    if not info["designMatches"]:
        info["notes"].append("design.json was changed after it was made from the parts list; this summary is for the parts list")
    return info


def merge_marks(marks: list[dict[str, Any]], info: Mapping[str, Any] | None) -> list[dict[str, Any]]:
    """The app's own findings turn the matching marks into crosses (never a cross into a tick)."""
    if not info:
        return marks
    by_rule: dict[str, list[str]] = {}
    for finding in info.get("findings", []):
        by_rule.setdefault(str(finding["rule"]), []).append(str(finding["text"]))
    out = []
    for mark in marks:
        extra = by_rule.get(str(mark.get("rule")), [])
        if extra:
            details = [*mark.get("details", []), *extra]
            reason = extra[0] if mark.get("mark") != "cross" else mark.get("reason", extra[0])
            mark = {**mark, "mark": "cross", "reason": reason, "details": details, "more": max(0, len(details) - 1)}
        out.append(mark)
    return out


def blocked_reason(info: Mapping[str, Any] | None) -> str | None:
    """Why the part may not be approved or printed although the SDK's checks pass, or None."""
    if not info or info.get("ok", True):
        return None
    findings = info.get("findings") or []
    if findings:
        return f"Parts inside: {findings[0]['text']}"
    return f"Parts inside: {info.get('problem') or 'the parts list cannot be used'}"
