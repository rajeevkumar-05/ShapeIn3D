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
A1  Every ``id`` is unique across media inputs, targets, detections,
    operations, candidates, review requests, reviews and the four
    measurement set collections.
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
A10 Every operation input and output names exactly one record, in a
    collection that the operation kind may use. A detection operation reads
    one image from ``media_inputs`` and writes ``targets``, ``detections``,
    ``candidates`` and ``review_requests``. A review operation reads
    ``candidates``, ``detections`` and ``review_requests`` and writes
    ``candidates``, ``detections`` and ``reviews``. When the image has a known
    ``image_size``, it equals the size of the operation's rendition. The
    Operation contract itself guarantees that the rendition names the input
    image. A review operation's inputs are exactly the subjects of the
    reviews it produced and the requests they cite, with nothing missing and
    nothing extra. Every candidate and detection a review operation produced
    is named as the ``replacement_id`` of exactly one review it produced, and
    every ``replacement_id`` of its reviews is one of its outputs.
A11 A record is the output of at most one operation. A candidate, a review
    request and a review are each the output of exactly one. A10 already
    limits review requests to detection operations and reviews to review
    operations. Every detection and every candidate that a detection
    operation produced names a target that the same operation produced.
    Targets, detections and measurements that no operation produced stay
    valid.
A12 Provenance has no cycle. A record depends on the inputs of the operation
    that produced it, and a candidate also depends on its evidence
    detections. Following those links never returns to a record. Cycles are
    found by a depth-first search; each link that closes a cycle is reported
    once, as one issue on the operation that produced the first record of
    the cycle, or on the first operation of the cycle when that record has
    no producer.
A13 Candidates. Each names a target. Each evidence id names a detection of
    the same target. The producing operation decides the rest. A candidate
    produced by a detection operation (a machine candidate) has a ``rank``
    and at least one evidence id. Within one target and one operation the
    ranks are unique and run from 1 without gaps, and the rank-1 label
    equals the label of the target. A candidate produced by a review
    operation (a human candidate) has neither ``rank`` nor ``confidence``,
    and its evidence is optional. Confidence is never compared or changed.
A14 Review requests and reviews.

    A review request names a target. Each of its subjects is a candidate or
    a detection of that target, and all of them are of one record type. Its
    reasons fit that type: ``low_detection_confidence``,
    ``missing_detection_confidence`` and ``missing_location`` for
    detections; ``low_identity_confidence``, ``missing_identity_confidence``
    and ``ambiguous_candidates`` for candidates; ``no_confidence_policy``
    for both.

    A review's subject is a candidate or a detection. When it cites a
    request, that request lists the subject, and each (request, subject)
    pair is answered at most once. A request is resolved once every subject
    has a review that cites it; a review without ``request_id`` resolves
    nothing. An ``ambiguous_candidates`` request may confirm at most one
    candidate.

    ``confirmed`` is allowed only for a record that a detection operation
    produced. A record that a review operation produced, or that no
    operation produced, can only be rejected. ``replacement_id`` is allowed
    only with ``rejected``. The replacement is a different record of the
    same type, for the same target and, for a detection, on the same media.
    A review that names a replacement is the last review of its subject:
    once a subject is replaced it is not reviewed again. Repeated rejections
    without a replacement are allowed. Nothing is ever deleted: rejected
    records, replaced records and earlier reviews all stay in the result.

    The latest review of a record is the last one in ``reviews``;
    ``reviewed_at`` never decides it. A candidate is selected when a review
    operation produced it and its latest review is not ``rejected``, or when
    a detection operation produced it and its latest review is
    ``confirmed``. Each target has at most one selected candidate.

A review never creates or changes a measurement, and no decision makes a
measurement verified.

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
from shapein3d.contracts.candidates import Candidate
from shapein3d.contracts.common import ImageSize, MediaRef, ProducerInfo
from shapein3d.contracts.measurement_set import MeasurementSet, _index_by_id, _issue
from shapein3d.contracts.measurements import (
    SingleViewEstimateProvenance,
    SpecificationProvenance,
)
from shapein3d.contracts.media import DocumentInput, ImageInput, MediaInput
from shapein3d.contracts.operations import Operation
from shapein3d.contracts.provenance import _find_cycles, record_origin
from shapein3d.contracts.reviews import Review, ReviewRequest
from shapein3d.contracts.targets import Detection, Target
from shapein3d.contracts.units import (
    OperationKind,
    RecordOrigin,
    ReviewDecision,
    ReviewReason,
)

_COLLECTION_ORDER = (
    "media_inputs",
    "targets",
    "detections",
    "measurement_set.reference_definitions",
    "measurement_set.observations",
    "measurement_set.calibrations",
    "measurement_set.measurements",
    "operations",
    "candidates",
    "review_requests",
    "reviews",
)
"""Every collection holding identified entities, in issue-sorting order.

New collections are appended, so issues about existing collections keep their
order."""

_OPERATION_COLLECTIONS: dict[OperationKind, tuple[tuple[str, ...], tuple[str, ...]]] = {
    OperationKind.DETECTION: (
        ("media_inputs",),
        ("targets", "detections", "candidates", "review_requests"),
    ),
    OperationKind.REVIEW: (
        ("candidates", "detections", "review_requests"),
        ("candidates", "detections", "reviews"),
    ),
}
"""Collections an operation kind may read and write, as (inputs, outputs)."""

_REVIEW_SUBJECT_COLLECTIONS = ("candidates", "detections")
"""Collections whose records can be reviewed and replaced."""

_REASONS_BY_SUBJECT: dict[str, frozenset[ReviewReason]] = {
    "detections": frozenset(
        {
            ReviewReason.LOW_DETECTION_CONFIDENCE,
            ReviewReason.MISSING_DETECTION_CONFIDENCE,
            ReviewReason.MISSING_LOCATION,
            ReviewReason.NO_CONFIDENCE_POLICY,
        }
    ),
    "candidates": frozenset(
        {
            ReviewReason.LOW_IDENTITY_CONFIDENCE,
            ReviewReason.MISSING_IDENTITY_CONFIDENCE,
            ReviewReason.AMBIGUOUS_CANDIDATES,
            ReviewReason.NO_CONFIDENCE_POLICY,
        }
    ),
}
"""Review reasons that fit each subject record type."""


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
    operations: tuple[Operation, ...] = Field(
        default=(),
        description=(
            "The processing steps that produced records in this result, each "
            "naming the records it read and wrote. Empty when no step is recorded."
        ),
    )
    candidates: tuple[Candidate, ...] = Field(
        default=(),
        description=(
            "Hypotheses about what the targets are. Each candidate is produced by "
            "exactly one operation, which decides whether it is a machine or a "
            "human candidate. Empty when none are recorded."
        ),
    )
    review_requests: tuple[ReviewRequest, ...] = Field(
        default=(),
        description=(
            "Requests that a person review some candidates or detections of a "
            "target, each produced by exactly one detection operation. Empty when "
            "none are recorded."
        ),
    )
    reviews: tuple[Review, ...] = Field(
        default=(),
        description=(
            "Decisions people made about candidates and detections, each produced "
            "by exactly one review operation. The last review of a record is its "
            "latest one. Empty when none are recorded."
        ),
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
        issues.extend(self._operation_issues())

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

    def _record_locations(self) -> dict[UUID, list[tuple[str, int]]]:
        """Map each identifier to the (collection, index) places that use it."""
        locations: dict[UUID, list[tuple[str, int]]] = {}
        for collection in _COLLECTION_ORDER:
            for index, entity in enumerate(self._collection(collection)):
                locations.setdefault(entity.id, []).append((collection, index))
        return locations

    def _operation_issues(self) -> list[dict[str, Any]]:
        """A10 to A14 for the operations, candidates, review requests and reviews.

        A11 and A12 look only at links that A10 accepted, and A12 only at
        outputs that A11 accepted, so one underlying problem is not reported
        by several rules. A13 and A14 skip a record whose id is ambiguous (A1),
        and A13 and the selection rule of A14 skip a candidate that has several
        producers (A11).
        """
        if not (self.operations or self.candidates or self.review_requests or self.reviews):
            return []
        locations = self._record_locations()
        issues: list[dict[str, Any]] = []
        inputs: list[list[tuple[int, UUID]]] = []
        outputs: list[list[tuple[int, UUID]]] = []
        for index, operation in enumerate(self.operations):
            valid_inputs, found = self._link_issues(index, operation, "input", locations)
            issues.extend(found)
            valid_outputs, found = self._link_issues(index, operation, "output", locations)
            issues.extend(found)
            issues.extend(self._rendition_issues(index, operation, valid_inputs, locations))
            inputs.append(valid_inputs)
            outputs.append(valid_outputs)
        first_producer, repeated, found = self._producer_issues(outputs, locations)
        issues.extend(found)
        issues.extend(self._unproduced_issues(first_producer, locations))
        issues.extend(self._detection_target_issues(outputs, first_producer, locations))
        issues.extend(self._review_operation_issues(inputs, outputs, locations))
        issues.extend(self._candidate_issues(first_producer, repeated, locations))
        issues.extend(self._review_request_issues(locations))
        issues.extend(self._review_issues(locations))
        issues.extend(self._selection_issues(repeated, locations))
        issues.extend(self._cycle_issues(inputs, outputs, first_producer, locations))
        return issues

    def _link_issues(
        self,
        index: int,
        operation: Operation,
        direction: str,
        locations: dict[UUID, list[tuple[str, int]]],
    ) -> tuple[list[tuple[int, UUID]], list[dict[str, Any]]]:
        """A10: every input or output id names one record in an allowed collection.

        Returns the (position, id) pairs that are valid and the issues for the
        others. An id used by several records is ambiguous: A1 reports the
        duplicate and the id is skipped here.
        """
        reading = direction == "input"
        ids = operation.input_ids if reading else operation.output_ids
        allowed = _OPERATION_COLLECTIONS[operation.kind][0 if reading else 1]
        valid: list[tuple[int, UUID]] = []
        issues: list[dict[str, Any]] = []
        for position, record_id in enumerate(ids):
            field = f"{direction}_ids[{position}]"
            found = locations.get(record_id)
            if found is None:
                issues.append(
                    _issue(
                        "A10", "operations", index, operation.id, field, str(record_id),
                        f"{direction} id {record_id} does not name a record in this result",
                    )
                )
                continue
            if len(found) > 1:
                continue
            collection, where = found[0]
            if collection not in allowed:
                issues.append(
                    _issue(
                        "A10", "operations", index, operation.id, field, str(record_id),
                        f"{direction} id {record_id} names {collection}[{where}], which a "
                        f"{operation.kind.value} operation cannot use as an {direction}; "
                        f"allowed: {', '.join(allowed)}",
                    )
                )
                continue
            if reading and collection == "media_inputs":
                media_input = self.media_inputs[where]
                if not isinstance(media_input, ImageInput):
                    issues.append(
                        _issue(
                            "A10", "operations", index, operation.id, field, str(record_id),
                            f"input id {record_id} names {media_input.kind.value} "
                            f"media_inputs[{where}]; a detection operation reads an image",
                        )
                    )
                    continue
            valid.append((position, record_id))
        return valid, issues

    def _rendition_issues(
        self,
        index: int,
        operation: Operation,
        valid_inputs: list[tuple[int, UUID]],
        locations: dict[UUID, list[tuple[str, int]]],
    ) -> list[dict[str, Any]]:
        """A10: a known image size equals the size of the operation's rendition."""
        if operation.kind is not OperationKind.DETECTION or not valid_inputs:
            return []
        media_index = locations[valid_inputs[0][1]][0][1]
        media_input = self.media_inputs[media_index]
        rendition = operation.renditions[0]
        if (
            not isinstance(media_input, ImageInput)
            or media_input.image_size is None
            or media_input.image_size == rendition.size
        ):
            return []
        return [
            _issue(
                "A10", "operations", index, operation.id, "renditions[0].size",
                {
                    "image_size": media_input.image_size.model_dump(),
                    "rendition_size": rendition.size.model_dump(),
                    "media_index": media_index,
                },
                f"rendition size {_size_text(rendition.size)} differs from image_size "
                f"{_size_text(media_input.image_size)} of media_inputs[{media_index}]",
            )
        ]

    def _producer_issues(
        self,
        outputs: list[list[tuple[int, UUID]]],
        locations: dict[UUID, list[tuple[str, int]]],
    ) -> tuple[dict[UUID, int], set[UUID], list[dict[str, Any]]]:
        """A11: a record is the output of at most one operation.

        Returns the index of the first operation that produced each record,
        the records that more than one operation produced, and an issue for
        every later operation that also lists a record.
        """
        first_producer: dict[UUID, int] = {}
        repeated: set[UUID] = set()
        issues: list[dict[str, Any]] = []
        for index, operation in enumerate(self.operations):
            for position, record_id in outputs[index]:
                earlier = first_producer.get(record_id)
                if earlier is None:
                    first_producer[record_id] = index
                    continue
                repeated.add(record_id)
                collection, where = locations[record_id][0]
                issues.append(
                    _issue(
                        "A11", "operations", index, operation.id, f"output_ids[{position}]",
                        str(record_id),
                        f"record {record_id} ({collection}[{where}]) is already an output "
                        f"of operations[{earlier}]",
                    )
                )
        return first_producer, repeated, issues

    def _detection_target_issues(
        self,
        outputs: list[list[tuple[int, UUID]]],
        first_producer: dict[UUID, int],
        locations: dict[UUID, list[tuple[str, int]]],
    ) -> list[dict[str, Any]]:
        """A11: a detection or a candidate that a detection operation produced
        names a target that the same operation produced.

        A detection whose target does not exist is reported by A8, a candidate
        whose target does not exist by A13, and a target id used by several
        targets by A1, so all three are skipped here. A record that an earlier
        operation also produced is reported once, as a duplicate producer, and
        is not checked again for the later one.
        """
        target_positions = _index_by_id(self.targets)
        issues: list[dict[str, Any]] = []
        for index, operation in enumerate(self.operations):
            if operation.kind is not OperationKind.DETECTION:
                continue
            produced = set(operation.output_ids)
            for position, record_id in outputs[index]:
                if first_producer[record_id] != index:
                    continue
                collection, where = locations[record_id][0]
                if collection == "detections":
                    kind, target_id = "detection", self.detections[where].target_id
                elif collection == "candidates":
                    kind, target_id = "candidate", self.candidates[where].target_id
                else:
                    continue
                found = target_positions.get(target_id)
                if found is None or len(found) != 1 or target_id in produced:
                    continue
                issues.append(
                    _issue(
                        "A11", "operations", index, operation.id, f"output_ids[{position}]",
                        str(target_id),
                        f"{kind} {record_id} ({collection}[{where}]) names target "
                        f"{target_id} (targets[{found[0]}]), which this operation did not produce",
                    )
                )
        return issues

    def _cycle_issues(
        self,
        inputs: list[list[tuple[int, UUID]]],
        outputs: list[list[tuple[int, UUID]]],
        first_producer: dict[UUID, int],
        locations: dict[UUID, list[tuple[str, int]]],
    ) -> list[dict[str, Any]]:
        """A12: a record never depends on itself through operation links.

        A record depends on the operation that produced it, and an operation
        depends on its inputs, so the graph has one edge per link and is
        searched once. A candidate also depends on each of its evidence
        detections. A cycle is reported on the operation that produced its
        first record, in the order the operations list them, or on the first
        operation of the cycle when that record has no producer.
        """
        dependencies: dict[tuple[str, Any], list[tuple[str, Any]]] = {}
        order: list[tuple[str, Any]] = []
        queued: set[tuple[str, Any]] = set()

        def queue(node: tuple[str, Any]) -> None:
            if node not in queued:
                queued.add(node)
                order.append(node)

        for index in range(len(self.operations)):
            for _, record_id in outputs[index]:
                if first_producer[record_id] == index:
                    queue(("record", record_id))
                    dependencies[("record", record_id)] = [("operation", index)]
            queue(("operation", index))
            dependencies[("operation", index)] = [("record", record_id) for _, record_id in inputs[index]]
            for _, record_id in inputs[index]:
                queue(("record", record_id))

        for candidate in self.candidates:
            if len(locations[candidate.id]) != 1:
                continue
            linked = [
                ("record", evidence_id)
                for evidence_id in candidate.evidence_ids
                if len(locations.get(evidence_id, ())) == 1 and locations[evidence_id][0][0] == "detections"
            ]
            if linked:
                dependencies.setdefault(("record", candidate.id), []).extend(linked)
                queue(("record", candidate.id))
                for node in linked:
                    queue(node)

        rank = {node: position for position, node in enumerate(order)}
        issues: list[dict[str, Any]] = []
        for cycle in _find_cycles(dependencies, order):
            members = [node[1] for node in cycle if node[0] == "record"]
            start = min(range(len(members)), key=lambda number: rank[("record", members[number])])
            members = members[start:] + members[:start]
            labels = [f"{collection}[{where}]" for collection, where in (locations[member][0] for member in members)]
            producer_index = first_producer.get(members[0])
            if producer_index is None:
                producer_index = min((node[1] for node in cycle if node[0] == "operation"), default=0)
            issues.append(
                _issue(
                    "A12", "operations", producer_index, self.operations[producer_index].id,
                    "input_ids", [str(member) for member in members],
                    f"provenance forms a cycle of {len(members)} records: "
                    + " -> ".join([*labels, labels[0]]),
                )
            )
        return issues

    def _unproduced_issues(
        self,
        first_producer: dict[UUID, int],
        locations: dict[UUID, list[tuple[str, int]]],
    ) -> list[dict[str, Any]]:
        """A11: a candidate, a review request and a review each have a producer.

        More than one producer is reported by the single-producer check. None
        is reported here. A record whose id is used by several records is
        ambiguous: A1 reports it and it is skipped.
        """
        issues: list[dict[str, Any]] = []
        for collection, name in (
            ("candidates", "candidate"),
            ("review_requests", "review request"),
            ("reviews", "review"),
        ):
            for index, record in enumerate(self._collection(collection)):
                if len(locations[record.id]) == 1 and record.id not in first_producer:
                    issues.append(
                        _issue(
                            "A11", collection, index, record.id, "id", str(record.id),
                            f"{name} {record.id} is not an output of any operation; a "
                            f"{name} needs exactly one producing operation",
                        )
                    )
        return issues

    def _candidate_issues(
        self,
        first_producer: dict[UUID, int],
        repeated: set[UUID],
        locations: dict[UUID, list[tuple[str, int]]],
    ) -> list[dict[str, Any]]:
        """A13: candidates name a target and evidence, and follow their producer's rules.

        The operation that produced a candidate decides its kind: a detection
        operation makes a machine candidate and a review operation a human
        one. A candidate with no producer cannot be classified and is reported
        by A11. An ambiguous target is reported by A1, so only the checks that
        need the target are skipped for it.
        """
        target_positions = _index_by_id(self.targets)
        issues: list[dict[str, Any]] = []
        groups: dict[tuple[UUID, int], list[tuple[int, int]]] = {}
        for index, candidate in enumerate(self.candidates):
            if len(locations[candidate.id]) != 1 or candidate.id in repeated:
                continue
            if candidate.target_id not in target_positions:
                issues.append(
                    _issue(
                        "A13", "candidates", index, candidate.id, "target_id",
                        str(candidate.target_id),
                        f"target_id {candidate.target_id} does not name a target in this result",
                    )
                )
            issues.extend(self._evidence_issues(index, candidate, locations))
            producer = first_producer.get(candidate.id)
            if producer is None:
                continue
            kind = self.operations[producer].kind
            if kind is OperationKind.DETECTION:
                issues.extend(self._machine_candidate_issues(index, candidate))
                if candidate.rank is not None:
                    groups.setdefault((candidate.target_id, producer), []).append((index, candidate.rank))
            elif kind is OperationKind.REVIEW:
                issues.extend(self._human_candidate_issues(index, candidate))
        issues.extend(self._rank_issues(groups, target_positions))
        return issues

    def _evidence_issues(
        self,
        index: int,
        candidate: Candidate,
        locations: dict[UUID, list[tuple[str, int]]],
    ) -> list[dict[str, Any]]:
        """A13: each evidence id names a detection of the candidate's target."""
        issues: list[dict[str, Any]] = []
        for position, evidence_id in enumerate(candidate.evidence_ids):
            field = f"evidence_ids[{position}]"
            found = locations.get(evidence_id)
            if found is None:
                issues.append(
                    _issue(
                        "A13", "candidates", index, candidate.id, field, str(evidence_id),
                        f"evidence id {evidence_id} does not name a record in this result",
                    )
                )
                continue
            if len(found) > 1:
                continue
            collection, where = found[0]
            if collection != "detections":
                issues.append(
                    _issue(
                        "A13", "candidates", index, candidate.id, field, str(evidence_id),
                        f"evidence id {evidence_id} names {collection}[{where}]; "
                        "evidence must be a detection",
                    )
                )
                continue
            evidence_target = self.detections[where].target_id
            if evidence_target != candidate.target_id:
                issues.append(
                    _issue(
                        "A13", "candidates", index, candidate.id, field, str(evidence_id),
                        f"evidence detections[{where}] belongs to target {evidence_target}, "
                        f"not to the candidate's target {candidate.target_id}",
                    )
                )
        return issues

    def _machine_candidate_issues(self, index: int, candidate: Candidate) -> list[dict[str, Any]]:
        """A13: a candidate produced by a detection operation has a rank and evidence."""
        issues: list[dict[str, Any]] = []
        if candidate.rank is None:
            issues.append(
                _issue(
                    "A13", "candidates", index, candidate.id, "rank", None,
                    "rank is required for a candidate produced by a detection operation",
                )
            )
        if not candidate.evidence_ids:
            issues.append(
                _issue(
                    "A13", "candidates", index, candidate.id, "evidence_ids", [],
                    "at least one evidence id is required for a candidate produced by "
                    "a detection operation",
                )
            )
        return issues

    def _human_candidate_issues(self, index: int, candidate: Candidate) -> list[dict[str, Any]]:
        """A13: a candidate produced by a review operation has no rank or confidence."""
        issues: list[dict[str, Any]] = []
        if candidate.rank is not None:
            issues.append(
                _issue(
                    "A13", "candidates", index, candidate.id, "rank", candidate.rank,
                    "rank must be None for a candidate produced by a review operation",
                )
            )
        if candidate.confidence is not None:
            issues.append(
                _issue(
                    "A13", "candidates", index, candidate.id, "confidence", candidate.confidence,
                    "confidence must be None for a candidate produced by a review operation",
                )
            )
        return issues

    def _rank_issues(
        self,
        groups: dict[tuple[UUID, int], list[tuple[int, int]]],
        target_positions: dict[UUID, list[int]],
    ) -> list[dict[str, Any]]:
        """A13: within one target and one operation, ranks are unique and run
        from 1 without gaps, and the rank-1 label equals the target's label.

        Each group lists the (candidate index, rank) pairs in candidate order.
        Ranks are compared as numbers and never against confidence. A rank that
        a candidate repeats is reported once, at the later candidate, and the
        label is checked on the first candidate with rank 1.
        """
        issues: list[dict[str, Any]] = []
        for (target_id, producer), members in groups.items():
            first_with_rank: dict[int, int] = {}
            for index, rank in members:
                earlier = first_with_rank.get(rank)
                if earlier is None:
                    first_with_rank[rank] = index
                    continue
                issues.append(
                    _issue(
                        "A13", "candidates", index, self.candidates[index].id, "rank", rank,
                        f"rank {rank} is already used by candidates[{earlier}] for target "
                        f"{target_id} from operations[{producer}]",
                    )
                )
            ranks = sorted(first_with_rank)
            if ranks != list(range(1, len(ranks) + 1)):
                first = members[0][0]
                issues.append(
                    _issue(
                        "A13", "candidates", first, self.candidates[first].id, "rank", ranks,
                        f"ranks {ranks} for target {target_id} from operations[{producer}] "
                        "must run from 1 without gaps",
                    )
                )
            top = first_with_rank.get(1)
            found = target_positions.get(target_id)
            if top is not None and found is not None and len(found) == 1:
                label = self.targets[found[0]].label
                candidate = self.candidates[top]
                if candidate.label != label:
                    issues.append(
                        _issue(
                            "A13", "candidates", top, candidate.id, "label", candidate.label,
                            f"the rank-1 label {candidate.label!r} differs from the label "
                            f"{label!r} of targets[{found[0]}]",
                        )
                    )
        return issues

    def _record_at(self, location: tuple[str, int]) -> Any:
        collection, where = location
        return self._collection(collection)[where]

    def _review_operation_issues(
        self,
        inputs: list[list[tuple[int, UUID]]],
        outputs: list[list[tuple[int, UUID]]],
        locations: dict[UUID, list[tuple[str, int]]],
    ) -> list[dict[str, Any]]:
        """A10: a review operation's inputs and replacement outputs are exact.

        The inputs are the subjects of the reviews the operation produced and
        the requests those reviews cite. An input that no review cites is
        reported where it is listed. A subject or request that is missing from
        the inputs is reported when it names a record; one that names nothing
        is reported by A14. Every candidate and detection the operation
        produced must be the replacement of exactly one of its reviews, and every
        replacement its reviews name must be one of its outputs.
        """
        issues: list[dict[str, Any]] = []
        for index, operation in enumerate(self.operations):
            if operation.kind is not OperationKind.REVIEW:
                continue
            reviews: list[tuple[int, Review]] = []
            for position, record_id in outputs[index]:
                location = locations[record_id][0]
                if location[0] == "reviews":
                    reviews.append((position, self.reviews[location[1]]))

            cited: dict[UUID, tuple[str, Review]] = {}
            for _, review in reviews:
                cited.setdefault(review.subject_id, ("subject", review))
                if review.request_id is not None:
                    cited.setdefault(review.request_id, ("request", review))
            for position, record_id in inputs[index]:
                if record_id not in cited:
                    collection, where = locations[record_id][0]
                    issues.append(
                        _issue(
                            "A10", "operations", index, operation.id, f"input_ids[{position}]",
                            str(record_id),
                            f"input {record_id} ({collection}[{where}]) is not the subject "
                            "or the request of any review this operation produced",
                        )
                    )
            listed = set(operation.input_ids)
            for record_id, (role, review) in cited.items():
                if record_id in listed or len(locations.get(record_id, ())) != 1:
                    continue
                issues.append(
                    _issue(
                        "A10", "operations", index, operation.id, "input_ids", str(record_id),
                        f"review {review.id} cites {record_id} as its {role}, but it is not "
                        "an input of this operation",
                    )
                )

            named: dict[UUID, int] = {}
            produced = set(operation.output_ids)
            for position, review in reviews:
                if review.replacement_id is None:
                    continue
                named[review.replacement_id] = named.get(review.replacement_id, 0) + 1
                if review.replacement_id not in produced:
                    issues.append(
                        _issue(
                            "A10", "operations", index, operation.id, f"output_ids[{position}]",
                            str(review.replacement_id),
                            f"review {review.id} names replacement {review.replacement_id}, "
                            "which is not an output of this operation",
                        )
                    )
            for position, record_id in outputs[index]:
                collection, where = locations[record_id][0]
                if collection not in _REVIEW_SUBJECT_COLLECTIONS:
                    continue
                count = named.get(record_id, 0)
                if count == 1:
                    continue
                detail = (
                    "is not the replacement_id of any review this operation produced"
                    if count == 0
                    else f"is the replacement_id of {count} reviews of this operation; "
                    "exactly one is required"
                )
                issues.append(
                    _issue(
                        "A10", "operations", index, operation.id, f"output_ids[{position}]",
                        str(record_id), f"output {record_id} ({collection}[{where}]) {detail}",
                    )
                )
        return issues

    def _review_request_issues(
        self, locations: dict[UUID, list[tuple[str, int]]]
    ) -> list[dict[str, Any]]:
        """A14: a review request names a target and subjects of one type that fit it.

        Each subject is a candidate or a detection of the request's target, all
        subjects have one record type, and every reason fits that type. When the
        target names nothing, the subjects are not compared with it.
        """
        target_positions = _index_by_id(self.targets)
        issues: list[dict[str, Any]] = []
        for index, request in enumerate(self.review_requests):
            if len(locations[request.id]) != 1:
                continue
            target_known = request.target_id in target_positions
            if not target_known:
                issues.append(
                    _issue(
                        "A14", "review_requests", index, request.id, "target_id",
                        str(request.target_id),
                        f"target_id {request.target_id} does not name a target in this result",
                    )
                )
            kinds: dict[str, int] = {}
            for position, subject_id in enumerate(request.subject_ids):
                field = f"subject_ids[{position}]"
                found = locations.get(subject_id)
                if found is None:
                    issues.append(
                        _issue(
                            "A14", "review_requests", index, request.id, field, str(subject_id),
                            f"subject {subject_id} does not name a record in this result",
                        )
                    )
                    continue
                if len(found) > 1:
                    continue
                collection, where = found[0]
                if collection not in _REVIEW_SUBJECT_COLLECTIONS:
                    issues.append(
                        _issue(
                            "A14", "review_requests", index, request.id, field, str(subject_id),
                            f"subject {subject_id} names {collection}[{where}]; a subject must "
                            "be a candidate or a detection",
                        )
                    )
                    continue
                kinds.setdefault(collection, position)
                subject_target = self._record_at(found[0]).target_id
                if target_known and subject_target != request.target_id:
                    issues.append(
                        _issue(
                            "A14", "review_requests", index, request.id, field, str(subject_id),
                            f"subject {collection}[{where}] belongs to target {subject_target}, "
                            f"not to the request's target {request.target_id}",
                        )
                    )
            if len(kinds) > 1:
                issues.append(
                    _issue(
                        "A14", "review_requests", index, request.id, "subject_ids",
                        [str(subject_id) for subject_id in request.subject_ids],
                        "subjects mix candidates and detections; all subjects of a request "
                        "must have one record type",
                    )
                )
            elif kinds:
                collection = next(iter(kinds))
                allowed = _REASONS_BY_SUBJECT[collection]
                for position, reason in enumerate(request.reasons):
                    if reason not in allowed:
                        issues.append(
                            _issue(
                                "A14", "review_requests", index, request.id,
                                f"reasons[{position}]", reason.value,
                                f"reason {reason.value!r} does not apply to {collection}; "
                                f"allowed: {', '.join(sorted(item.value for item in allowed))}",
                            )
                        )
        return issues

    def _review_issues(self, locations: dict[UUID, list[tuple[str, int]]]) -> list[dict[str, Any]]:
        """A14: each review names a subject, a request that lists it, and an
        allowed decision and replacement, and respects the subject's history.

        Reviews are read in collection order, which is the order of their
        history. A later review of a subject that an earlier review replaced is
        reported, as is a second answer to the same (request, subject) pair and
        a second confirmed candidate within one ``ambiguous_candidates``
        request. The origin of a subject is read with ``record_origin``.
        """
        issues: list[dict[str, Any]] = []
        target_ids = {target.id for target in self.targets}
        replaced_by: dict[UUID, int] = {}
        answered: dict[tuple[UUID, UUID], int] = {}
        confirmed_in: dict[UUID, int] = {}
        for index, review in enumerate(self.reviews):
            if len(locations[review.id]) != 1:
                continue
            subject = self._review_subject(index, review, locations, issues)

            earlier = replaced_by.get(review.subject_id)
            if earlier is not None:
                issues.append(
                    _issue(
                        "A14", "reviews", index, review.id, "subject_id", str(review.subject_id),
                        f"subject {review.subject_id} was already replaced by reviews[{earlier}]; "
                        "a replaced record is not reviewed again",
                    )
                )

            if review.request_id is not None:
                self._request_answer_issues(
                    index, review, subject, locations, answered, confirmed_in, issues
                )

            if review.decision is ReviewDecision.CONFIRMED:
                if review.replacement_id is not None:
                    issues.append(
                        _issue(
                            "A14", "reviews", index, review.id, "replacement_id",
                            str(review.replacement_id),
                            "replacement_id is allowed only with a rejected decision",
                        )
                    )
                if subject is not None:
                    origin = record_origin(self, review.subject_id)
                    if origin is not RecordOrigin.MACHINE:
                        reason = (
                            "a review operation produced it, so it can only be rejected"
                            if origin is RecordOrigin.HUMAN
                            else "no operation produced it, so it has no recorded origin and "
                            "can only be rejected"
                        )
                        issues.append(
                            _issue(
                                "A14", "reviews", index, review.id, "decision",
                                review.decision.value,
                                f"subject {subject[0]}[{subject[1]}] cannot be confirmed: {reason}",
                            )
                        )
            elif review.replacement_id is not None:
                replaced_by.setdefault(review.subject_id, index)
                if subject is not None:
                    issues.extend(
                        self._replacement_issues(index, review, subject, locations, target_ids)
                    )
        return issues

    def _review_subject(
        self,
        index: int,
        review: Review,
        locations: dict[UUID, list[tuple[str, int]]],
        issues: list[dict[str, Any]],
    ) -> tuple[str, int] | None:
        """A14: return the location of a review's subject, or report why it has none."""
        found = locations.get(review.subject_id)
        if found is None:
            issues.append(
                _issue(
                    "A14", "reviews", index, review.id, "subject_id", str(review.subject_id),
                    f"subject_id {review.subject_id} does not name a record in this result",
                )
            )
            return None
        if len(found) > 1:
            return None
        collection, where = found[0]
        if collection not in _REVIEW_SUBJECT_COLLECTIONS:
            issues.append(
                _issue(
                    "A14", "reviews", index, review.id, "subject_id", str(review.subject_id),
                    f"subject_id {review.subject_id} names {collection}[{where}]; a review's "
                    "subject must be a candidate or a detection",
                )
            )
            return None
        return found[0]

    def _request_answer_issues(
        self,
        index: int,
        review: Review,
        subject: tuple[str, int] | None,
        locations: dict[UUID, list[tuple[str, int]]],
        answered: dict[tuple[UUID, UUID], int],
        confirmed_in: dict[UUID, int],
        issues: list[dict[str, Any]],
    ) -> None:
        """A14: a cited request lists the subject, is answered once per subject,
        and an ambiguity request confirms at most one candidate."""
        request_id = review.request_id
        assert request_id is not None
        found = locations.get(request_id)
        if found is None:
            issues.append(
                _issue(
                    "A14", "reviews", index, review.id, "request_id", str(request_id),
                    f"request_id {request_id} does not name a record in this result",
                )
            )
            return
        if len(found) > 1:
            return
        collection, where = found[0]
        if collection != "review_requests":
            issues.append(
                _issue(
                    "A14", "reviews", index, review.id, "request_id", str(request_id),
                    f"request_id {request_id} names {collection}[{where}]; it must name a "
                    "review request",
                )
            )
            return
        request = self.review_requests[where]
        if review.subject_id not in request.subject_ids:
            issues.append(
                _issue(
                    "A14", "reviews", index, review.id, "request_id", str(request_id),
                    f"review_requests[{where}] does not list subject {review.subject_id}",
                )
            )
            return
        pair = (request_id, review.subject_id)
        earlier = answered.get(pair)
        if earlier is not None:
            issues.append(
                _issue(
                    "A14", "reviews", index, review.id, "request_id", str(request_id),
                    f"subject {review.subject_id} of review_requests[{where}] was already "
                    f"answered by reviews[{earlier}]",
                )
            )
            return
        answered[pair] = index
        if (
            review.decision is ReviewDecision.CONFIRMED
            and ReviewReason.AMBIGUOUS_CANDIDATES in request.reasons
            and subject is not None
            and subject[0] == "candidates"
        ):
            first = confirmed_in.get(request_id)
            if first is None:
                confirmed_in[request_id] = index
            else:
                issues.append(
                    _issue(
                        "A14", "reviews", index, review.id, "decision", review.decision.value,
                        f"review_requests[{where}] asks to choose between ambiguous candidates "
                        f"and reviews[{first}] already confirmed one; at most one may be confirmed",
                    )
                )

    def _replacement_issues(
        self,
        index: int,
        review: Review,
        subject: tuple[str, int],
        locations: dict[UUID, list[tuple[str, int]]],
        target_ids: set[UUID],
    ) -> list[dict[str, Any]]:
        """A14: a replacement is another record of the subject's type, target and,
        for a detection, media.

        Whether the replacement exists and is an output of the review's own
        operation, named by exactly one of its reviews, is checked by A10. A
        replacement whose target names nothing is reported by A8 or A13, so its
        target is not compared again here.
        """
        replacement_id = review.replacement_id
        assert replacement_id is not None
        field = "replacement_id"
        if replacement_id == review.subject_id:
            return [
                _issue(
                    "A14", "reviews", index, review.id, field, str(replacement_id),
                    "a record cannot replace itself",
                )
            ]
        found = locations.get(replacement_id)
        if found is None or len(found) > 1:
            return []
        collection, where = found[0]
        if collection != subject[0]:
            return [
                _issue(
                    "A14", "reviews", index, review.id, field, str(replacement_id),
                    f"replacement {collection}[{where}] is not of the same record type as the "
                    f"subject {subject[0]}[{subject[1]}]",
                )
            ]
        original = self._record_at(subject)
        replacement = self._record_at(found[0])
        issues: list[dict[str, Any]] = []
        if replacement.target_id in target_ids and replacement.target_id != original.target_id:
            issues.append(
                _issue(
                    "A14", "reviews", index, review.id, field, str(replacement_id),
                    f"replacement {collection}[{where}] belongs to target "
                    f"{replacement.target_id}, not to the subject's target {original.target_id}",
                )
            )
        if collection == "detections" and replacement.media != original.media:
            issues.append(
                _issue(
                    "A14", "reviews", index, review.id, field, str(replacement_id),
                    f"replacement detections[{where}] is on media {replacement.media.input_id} "
                    f"frame {replacement.media.frame_index}, not on the subject's media "
                    f"{original.media.input_id} frame {original.media.frame_index}",
                )
            )
        return issues

    def _selection_issues(
        self, repeated: set[UUID], locations: dict[UUID, list[tuple[str, int]]]
    ) -> list[dict[str, Any]]:
        """A14: each target has at most one selected candidate.

        A candidate is selected when a review operation produced it and its
        latest review is not rejected, or when a detection operation produced it
        and its latest review is confirmed. The latest review is the last one in
        collection order. The second and later selected candidates of a target
        are reported. A candidate whose id is ambiguous or that has several
        producers is skipped, as is one without a producer.
        """
        latest: dict[UUID, Review] = {}
        for review in self.reviews:
            latest[review.subject_id] = review
        first_selected: dict[UUID, int] = {}
        issues: list[dict[str, Any]] = []
        for index, candidate in enumerate(self.candidates):
            if len(locations[candidate.id]) != 1 or candidate.id in repeated:
                continue
            origin = record_origin(self, candidate.id)
            review = latest.get(candidate.id)
            if origin is RecordOrigin.HUMAN:
                selected = review is None or review.decision is not ReviewDecision.REJECTED
            elif origin is RecordOrigin.MACHINE:
                selected = review is not None and review.decision is ReviewDecision.CONFIRMED
            else:
                selected = False
            if not selected:
                continue
            earlier = first_selected.get(candidate.target_id)
            if earlier is None:
                first_selected[candidate.target_id] = index
                continue
            issues.append(
                _issue(
                    "A14", "candidates", index, candidate.id, "target_id",
                    str(candidate.target_id),
                    f"target {candidate.target_id} already has a selected candidate, "
                    f"candidates[{earlier}]; a target has at most one selected candidate",
                )
            )
        return issues
