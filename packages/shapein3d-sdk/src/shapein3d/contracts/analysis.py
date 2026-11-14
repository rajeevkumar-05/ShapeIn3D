"""Analysis result: the complete output of one analysis, in one contract.

An AnalysisResult gathers everything an analysis produced or used: the
media inputs, the targets it is about, where those targets were detected,
and the measurement set with its references, observations, calibrations
and measurements. Each entry is a contract that validates itself, and
nested contract instances are validated again when they are placed in a
result (ContractModel uses ``revalidate_instances="always"``).

The entries refer to one another by identifier: a detection names its
target and media input, a measurement names its target, and a MediaRef
names a media input. The MeasurementSet checks its own internal links
(rules R1 to R8, see ``shapein3d.contracts.measurement_set``); the
AnalysisResult checks the links between its parts.

Cross-contract rules
--------------------
A1  Every ``id`` is unique across media inputs, targets, detections and
    the four measurement set collections.
A2  Every MediaRef names a media input: ``observation.media``,
    ``SingleViewEstimateProvenance.media`` and ``detection.media``.
A3  A ``SpecificationProvenance.input_id``, when given, names a media input.
    Provenance that cites its source only by ``citation`` needs none.
A4  A MediaRef to an image has no ``frame_index``, a MediaRef to a video
    has one, and no MediaRef names a document.
A5  A ``frame_index`` is less than the video's ``frame_count``, when the
    frame count is known.
A6  An observation's ``image_size`` equals the referenced image's
    ``image_size`` or the video's ``frame_size``, when that size is known.
A7  Every ``measurement.target_id`` names a target.
A8  Every ``detection.target_id`` names a target.
A9  Every ``target.parent_id`` names another target, and parent links form
    no cycle. A target that is its own parent is reported as such, not as
    a cycle; each longer cycle is reported once.

All checks are exact. A MediaRef whose input ID occurs more than once
among the media inputs is ambiguous: A1 reports the duplicate and A4 to A6
are skipped for it. For each MediaRef, A5 and A6 are skipped when A4 fails,
and A6 when A5 fails, so one underlying problem is not reported several
times. Parent links are followed iteratively, visiting each target once,
so deep hierarchies need no recursion.

Problems are collected and reported together as a single error of type
``analysis_result_integrity``, with the same structure as
``measurement_set_integrity``: its context holds ``count`` and ``issues``,
a list sorted by rule, collection and index. Each issue has ``rule``,
``collection``, ``index``, ``id``, ``field``, ``value`` and ``detail``, and
every value is JSON-serializable. Collections inside the measurement set
are named with a ``measurement_set.`` prefix, for example
``measurement_set.observations``.

Nested contracts are validated before these rules run. An invalid nested
contract, including a MeasurementSet that breaks its own rules, is
reported as that contract's error, and the AnalysisResult rules are not
checked until it is fixed.

Not validated here: whether a detection box lies inside the image, whether
a specification input is a document, and what parent links mean beyond
being acyclic.

Schema version
--------------
``schema_version`` identifies the structure of the serialized result. It
is required and has no default, so it is always serialized, including
with ``exclude_defaults=True``, and a document that omits it is rejected
instead of being read as version 1. Version 1 is the only version. It must
be the integer 1; ``true`` and ``1.0`` are rejected, although they compare
equal to 1.
"""

from typing import Any, Literal, Self
from uuid import UUID

from pydantic import Field, field_validator, model_validator
from pydantic_core import PydanticCustomError

from shapein3d.contracts._base import ContractModel, Identifier
from shapein3d.contracts.common import ImageSize, MediaRef, ProducerInfo
from shapein3d.contracts.measurement_set import MeasurementSet, _index_by_id, _issue
from shapein3d.contracts.measurements import (
    SingleViewEstimateProvenance,
    SpecificationProvenance,
)
from shapein3d.contracts.media import DocumentInput, ImageInput, MediaInput
from shapein3d.contracts.targets import Detection, Target

_COLLECTION_ORDER = (
    "media_inputs",
    "targets",
    "detections",
    "measurement_set.reference_definitions",
    "measurement_set.observations",
    "measurement_set.calibrations",
    "measurement_set.measurements",
)
"""Every collection holding identified entities, in issue-sorting order."""


def _size_text(size: ImageSize) -> str:
    return f"{size.width_px}x{size.height_px}"


class AnalysisResult(ContractModel):
    """The media inputs, targets, detections and measurements of one analysis.

    See the module documentation for the schema version and for what is
    validated.
    """

    schema_version: Literal[1] = Field(
        description=(
            "Version of the AnalysisResult structure. Required; 1 is the only "
            "version. Consumers must reject versions they do not support."
        )
    )
    id: Identifier
    media_inputs: tuple[MediaInput, ...] = Field(
        default=(),
        description=(
            "Images, videos and documents the analysis used. Each entry's kind "
            "field selects its class."
        ),
    )
    targets: tuple[Target, ...] = Field(
        default=(), description="Physical objects and components the analysis is about."
    )
    detections: tuple[Detection, ...] = Field(
        default=(), description="Appearances of the targets in the media inputs."
    )
    measurement_set: MeasurementSet = Field(
        default_factory=MeasurementSet,
        description=(
            "Reference definitions, observations, calibrations and measurements. "
            "Defaults to an empty measurement set."
        ),
    )
    producer: ProducerInfo | None = Field(
        default=None, description="Software, model or service that produced the result."
    )

    @field_validator("schema_version", mode="before")
    @classmethod
    def _require_integer_version(cls, value: Any) -> Any:
        # Literal[1] alone accepts True and 1.0, because they equal 1. They
        # are reported with the same error type as any other wrong version.
        if isinstance(value, bool) or not isinstance(value, int):
            raise PydanticCustomError("literal_error", "Input should be 1", {"expected": "1"})
        return value

    @model_validator(mode="after")
    def _check_integrity(self) -> Self:
        media = _index_by_id(self.media_inputs)
        target_ids = {target.id for target in self.targets}

        issues = self._duplicate_id_issues()
        for collection, index, entity, path, ref, observed_size in self._media_refs():
            issues.extend(
                self._media_ref_issues(collection, index, entity, path, ref, observed_size, media)
            )
        issues.extend(self._specification_issues(media))
        issues.extend(self._target_reference_issues(target_ids))
        issues.extend(self._parent_issues(target_ids))

        if issues:
            issues.sort(
                key=lambda issue: (
                    int(issue["rule"][1:]),
                    _COLLECTION_ORDER.index(issue["collection"]),
                    issue["index"],
                )
            )
            raise PydanticCustomError(
                "analysis_result_integrity",
                "AnalysisResult has {count} integrity issue(s): {summary}",
                {
                    "count": len(issues),
                    "summary": "; ".join(
                        f"{issue['rule']} {issue['collection']}[{issue['index']}]: "
                        f"{issue['detail']}"
                        for issue in issues
                    ),
                    "issues": issues,
                },
            )
        return self

    def _collection(self, name: str) -> tuple[Any, ...]:
        if name.startswith("measurement_set."):
            return getattr(self.measurement_set, name.removeprefix("measurement_set."))
        return getattr(self, name)

    def _duplicate_id_issues(self) -> list[dict[str, Any]]:
        """A1: report every later use of an identifier already used in the result."""
        issues: list[dict[str, Any]] = []
        first_use: dict[UUID, tuple[str, int]] = {}
        for collection in _COLLECTION_ORDER:
            for index, entity in enumerate(self._collection(collection)):
                previous = first_use.get(entity.id)
                if previous is None:
                    first_use[entity.id] = (collection, index)
                    continue
                issues.append(
                    _issue(
                        "A1", collection, index, entity.id, "id", str(entity.id),
                        f"id {entity.id} is already used by {previous[0]}[{previous[1]}]",
                    )
                )
        return issues

    def _media_refs(self) -> list[tuple[str, int, Any, str, MediaRef, ImageSize | None]]:
        """Every MediaRef in the result, with its owner, field path and, for
        observations, the image size the owner reports."""
        refs: list[tuple[str, int, Any, str, MediaRef, ImageSize | None]] = []
        for index, detection in enumerate(self.detections):
            refs.append(("detections", index, detection, "media", detection.media, None))
        for index, observation in enumerate(self.measurement_set.observations):
            refs.append(
                (
                    "measurement_set.observations", index, observation, "media",
                    observation.media, observation.image_size,
                )
            )
        for index, measurement in enumerate(self.measurement_set.measurements):
            provenance = measurement.provenance
            if isinstance(provenance, SingleViewEstimateProvenance):
                refs.append(
                    (
                        "measurement_set.measurements", index, measurement,
                        "provenance.media", provenance.media, None,
                    )
                )
        return refs

    def _media_ref_issues(
        self,
        collection: str,
        index: int,
        entity: Any,
        path: str,
        ref: MediaRef,
        observed_size: ImageSize | None,
        media: dict[UUID, list[int]],
    ) -> list[dict[str, Any]]:
        """A2 and A4 to A6 for one MediaRef."""
        positions = media.get(ref.input_id)
        if positions is None:
            return [
                _issue(
                    "A2", collection, index, entity.id, f"{path}.input_id", str(ref.input_id),
                    f"input_id {ref.input_id} does not name a media input in this result",
                )
            ]
        if len(positions) > 1:
            # Ambiguous: the duplicate input ID is already reported by A1.
            return []
        position = positions[0]
        media_input = self.media_inputs[position]

        if isinstance(media_input, DocumentInput):
            return [
                _issue(
                    "A4", collection, index, entity.id, f"{path}.input_id", str(ref.input_id),
                    f"input_id {ref.input_id} names document media_inputs[{position}]; "
                    "a MediaRef must name an image or a video",
                )
            ]
        if isinstance(media_input, ImageInput):
            if ref.frame_index is not None:
                return [
                    _issue(
                        "A4", collection, index, entity.id, f"{path}.frame_index",
                        ref.frame_index,
                        f"frame_index must be None for image media_inputs[{position}]",
                    )
                ]
            media_size = media_input.image_size
            size_name = "image_size"
        else:
            if ref.frame_index is None:
                return [
                    _issue(
                        "A4", collection, index, entity.id, f"{path}.frame_index", None,
                        f"frame_index is required for video media_inputs[{position}]",
                    )
                ]
            frame_count = media_input.frame_count
            if frame_count is not None and not ref.frame_index < frame_count:
                return [
                    _issue(
                        "A5", collection, index, entity.id, f"{path}.frame_index",
                        {"frame_index": ref.frame_index, "frame_count": frame_count},
                        f"frame_index {ref.frame_index} is out of range for video "
                        f"media_inputs[{position}] with {frame_count} frame(s)",
                    )
                ]
            media_size = media_input.frame_size
            size_name = "frame_size"

        if observed_size is not None and media_size is not None and observed_size != media_size:
            return [
                _issue(
                    "A6", collection, index, entity.id, "image_size",
                    {
                        "image_size": observed_size.model_dump(),
                        "media_size": media_size.model_dump(),
                        "media_index": position,
                    },
                    f"image_size {_size_text(observed_size)} differs from {size_name} "
                    f"{_size_text(media_size)} of media_inputs[{position}]",
                )
            ]
        return []

    def _specification_issues(self, media: dict[UUID, list[int]]) -> list[dict[str, Any]]:
        """A3: a specification's input_id, when given, names a media input."""
        issues: list[dict[str, Any]] = []
        for index, measurement in enumerate(self.measurement_set.measurements):
            provenance = measurement.provenance
            if (
                isinstance(provenance, SpecificationProvenance)
                and provenance.input_id is not None
                and provenance.input_id not in media
            ):
                issues.append(
                    _issue(
                        "A3", "measurement_set.measurements", index, measurement.id,
                        "provenance.input_id", str(provenance.input_id),
                        f"input_id {provenance.input_id} does not name a media input "
                        "in this result",
                    )
                )
        return issues

    def _target_reference_issues(self, target_ids: set[UUID]) -> list[dict[str, Any]]:
        """A7 and A8: measurements and detections name existing targets."""
        issues: list[dict[str, Any]] = []
        for rule, collection, entities in (
            ("A7", "measurement_set.measurements", self.measurement_set.measurements),
            ("A8", "detections", self.detections),
        ):
            for index, entity in enumerate(entities):
                if entity.target_id not in target_ids:
                    issues.append(
                        _issue(
                            rule, collection, index, entity.id, "target_id",
                            str(entity.target_id),
                            f"target_id {entity.target_id} does not name a target "
                            "in this result",
                        )
                    )
        return issues

    def _parent_issues(self, target_ids: set[UUID]) -> list[dict[str, Any]]:
        """A9: parent links name other existing targets and form no cycle."""
        issues: list[dict[str, Any]] = []
        for index, target in enumerate(self.targets):
            if target.parent_id is None:
                continue
            if target.parent_id == target.id:
                issues.append(
                    _issue(
                        "A9", "targets", index, target.id, "parent_id", str(target.parent_id),
                        f"target {target.id} is its own parent",
                    )
                )
            elif target.parent_id not in target_ids:
                issues.append(
                    _issue(
                        "A9", "targets", index, target.id, "parent_id", str(target.parent_id),
                        f"parent_id {target.parent_id} does not name a target in this result",
                    )
                )

        # Follow parent links from each target in order. Each target is
        # entered once; a walk stops at a target without a usable parent or
        # at one already finished. Targets with a duplicated id are ambiguous
        # (reported by A1), so links through them are not followed.
        positions = _index_by_id(self.targets)
        index_of = {key: found[0] for key, found in positions.items() if len(found) == 1}
        finished: set[UUID] = set()
        for target in self.targets:
            if target.id not in index_of or target.id in finished:
                continue
            path: list[UUID] = []
            on_path: dict[UUID, int] = {}
            current = target.id
            while current not in finished:
                if current in on_path:
                    issues.append(self._cycle_issue(path[on_path[current]:], index_of))
                    break
                on_path[current] = len(path)
                path.append(current)
                parent = self.targets[index_of[current]].parent_id
                if parent is None or parent == current or parent not in index_of:
                    break
                current = parent
            finished.update(path)
        return issues

    def _cycle_issue(self, cycle: list[UUID], index_of: dict[UUID, int]) -> dict[str, Any]:
        """One A9 issue for a cycle of two or more targets, at its first target."""
        start = min(range(len(cycle)), key=lambda position: index_of[cycle[position]])
        members = cycle[start:] + cycle[:start]
        indexes = [index_of[member] for member in members]
        route = " -> ".join(f"targets[{position}]" for position in [*indexes, indexes[0]])
        return _issue(
            "A9", "targets", indexes[0], members[0], "parent_id",
            [str(member) for member in members],
            f"parent links form a cycle of {len(members)} targets: {route}",
        )
