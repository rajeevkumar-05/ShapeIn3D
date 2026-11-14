"""Measurement set: reference definitions, observations, calibrations and
measurements, validated together.

Each contract validates itself. A MeasurementSet additionally checks that
the identifiers linking its entities resolve and that each plane homography
is consistent with the observation it was fitted from. Nested contract
instances are validated again when they are placed in a set (ContractModel
uses ``revalidate_instances="always"``), so an instance changed without
validation, for example with ``model_copy(update=...)``, is rejected.

Cross-contract rules
--------------------
R1  Every ``id`` is unique across all four collections.
R2  Every ``observation.reference_id`` names a reference definition.
R3  Every ``calibration.observation_id`` names an observation.
R4  For each calibration, homogeneous w is nonzero at all four of its
    observation's image corners.
R5  For each calibration, w has the same sign at all four corners.
R6  For each calibration, sign(det(H)) * sign(w) * image turn direction is
    +1: the mapped corners run counterclockwise in the reference plane
    frame, as every reference definition lists its corners. A homography
    fitted with the wrong corner order fails this rule.
R7  Every calibration ID cited by planar-reference provenance names a
    calibration.
R8  Observations of the same media (same input_id and frame_index) report
    the same image size.

All checks are exact and use the helpers in ``shapein3d.contracts._exact``;
no numerical tolerance is involved. R4 to R6 are skipped for a calibration
whose observation is missing or ambiguous, R5 when R4 fails and R6 when R4
or R5 fails, so one underlying problem is not reported several times.

Problems are collected and reported together as a single error of type
``measurement_set_integrity``. Its context holds ``count`` and ``issues``, a
list sorted by rule, collection and index. Each issue has ``rule``,
``collection``, ``index``, ``id``, ``field``, ``value`` (the referenced ID or
conflicting value) and ``detail``.

Not validated here
------------------
- ``Measurement.target_id`` and ``MediaRef.input_id`` values: the set holds
  no targets or media inputs. The contract that holds them checks these.
- Whether a frame index suits its input, or an image size matches the media.
- Numerical accuracy of a homography: conditioning and residuals belong to
  calibration code.
- Whether a measured feature lies on the reference plane, measurement
  plausibility and comparisons between sources: verification code.
- Measurement status semantics are unchanged: a calibration never makes a
  measurement verified.

Several observations of one reference, several calibrations of one
observation, several references, and measurements citing calibrations from
different references or frames are all valid. Entities that nothing refers
to are valid. Collection order is significant for equality.
"""

from typing import Any, Self
from uuid import UUID

from pydantic import Field, model_validator
from pydantic_core import PydanticCustomError

from shapein3d.contracts._base import ContractModel
from shapein3d.contracts._exact import (
    determinant_3x3,
    homogeneous_w_sign,
    quadrilateral_turn_direction,
)
from shapein3d.contracts.calibration import PlaneHomography
from shapein3d.contracts.measurements import Measurement, PlanarReferenceProvenance
from shapein3d.contracts.observations import ReferenceObservation
from shapein3d.contracts.references import ReferenceDefinition

_COLLECTION_ORDER = ("reference_definitions", "observations", "calibrations", "measurements")


def _issue(
    rule: str,
    collection: str,
    index: int,
    entity_id: UUID,
    field: str,
    value: Any,
    detail: str,
) -> dict[str, Any]:
    """Return one JSON-serializable integrity issue."""
    return {
        "rule": rule,
        "collection": collection,
        "index": index,
        "id": str(entity_id),
        "field": field,
        "value": value,
        "detail": detail,
    }


def _index_by_id(entities: tuple[Any, ...]) -> dict[UUID, list[int]]:
    """Map each identifier to the positions where it occurs."""
    positions: dict[UUID, list[int]] = {}
    for position, entity in enumerate(entities):
        positions.setdefault(entity.id, []).append(position)
    return positions


class MeasurementSet(ContractModel):
    """Reference definitions, observations, calibrations and measurements
    whose links are validated together.

    See the module documentation for the cross-contract rules and for what
    is deliberately not validated here.
    """

    reference_definitions: tuple[ReferenceDefinition, ...] = Field(
        default=(), description="Physical references that observations point to."
    )
    observations: tuple[ReferenceObservation, ...] = Field(
        default=(), description="Image observations of the reference definitions."
    )
    calibrations: tuple[PlaneHomography, ...] = Field(
        default=(),
        description="Plane homographies fitted from the observations, cited by measurements.",
    )
    measurements: tuple[Measurement, ...] = Field(
        default=(), description="Measurements with their provenance."
    )

    @model_validator(mode="after")
    def _check_integrity(self) -> Self:
        issues: list[dict[str, Any]] = []
        issues.extend(self._duplicate_id_issues())

        definitions = _index_by_id(self.reference_definitions)
        observations = _index_by_id(self.observations)
        calibrations = _index_by_id(self.calibrations)

        for index, observation in enumerate(self.observations):
            if observation.reference_id not in definitions:
                issues.append(
                    _issue(
                        "R2", "observations", index, observation.id, "reference_id",
                        str(observation.reference_id),
                        f"reference_id {observation.reference_id} does not name a "
                        "reference definition in this set",
                    )
                )

        for index, calibration in enumerate(self.calibrations):
            positions = observations.get(calibration.observation_id)
            if positions is None:
                issues.append(
                    _issue(
                        "R3", "calibrations", index, calibration.id, "observation_id",
                        str(calibration.observation_id),
                        f"observation_id {calibration.observation_id} does not name an "
                        "observation in this set",
                    )
                )
            elif len(positions) == 1:
                issues.extend(
                    self._homography_issues(index, calibration, self.observations[positions[0]])
                )
            # An observation_id shared by several observations is already
            # reported by R1; the geometry checks are skipped as ambiguous.

        for index, measurement in enumerate(self.measurements):
            provenance = measurement.provenance
            if isinstance(provenance, PlanarReferenceProvenance):
                for calibration_id in provenance.calibration_ids:
                    if calibration_id not in calibrations:
                        issues.append(
                            _issue(
                                "R7", "measurements", index, measurement.id,
                                "provenance.calibration_ids", str(calibration_id),
                                f"calibration_id {calibration_id} does not name a "
                                "calibration in this set",
                            )
                        )

        issues.extend(self._image_size_issues())

        if issues:
            issues.sort(
                key=lambda issue: (
                    int(issue["rule"][1:]),
                    _COLLECTION_ORDER.index(issue["collection"]),
                    issue["index"],
                )
            )
            raise PydanticCustomError(
                "measurement_set_integrity",
                "MeasurementSet has {count} integrity issue(s): {summary}",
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

    def _duplicate_id_issues(self) -> list[dict[str, Any]]:
        """R1: report every later use of an identifier already used in the set."""
        issues: list[dict[str, Any]] = []
        first_use: dict[UUID, tuple[str, int]] = {}
        for collection in _COLLECTION_ORDER:
            for index, entity in enumerate(getattr(self, collection)):
                previous = first_use.get(entity.id)
                if previous is None:
                    first_use[entity.id] = (collection, index)
                    continue
                issues.append(
                    _issue(
                        "R1", collection, index, entity.id, "id", str(entity.id),
                        f"id {entity.id} is already used by {previous[0]}[{previous[1]}]",
                    )
                )
        return issues

    @staticmethod
    def _homography_issues(
        index: int, calibration: PlaneHomography, observation: ReferenceObservation
    ) -> list[dict[str, Any]]:
        """R4 to R6 for one calibration and its observation."""
        matrix = calibration.image_to_plane
        corners = [(corner.x, corner.y) for corner in observation.image_corners]
        signs = [homogeneous_w_sign(matrix, corner) for corner in corners]

        at_infinity = [position for position, sign in enumerate(signs) if sign == 0]
        if at_infinity:
            return [
                _issue(
                    "R4", "calibrations", index, calibration.id, "image_to_plane",
                    at_infinity,
                    f"w is zero at corner(s) {at_infinity} of observation "
                    f"{observation.id}, which map to infinity",
                )
            ]
        if len(set(signs)) != 1:
            return [
                _issue(
                    "R5", "calibrations", index, calibration.id, "image_to_plane",
                    signs,
                    f"w changes sign across the corners of observation {observation.id} "
                    f"(signs {signs}); the plane's horizon line crosses the reference",
                )
            ]

        # Neither is zero: PlaneHomography rejects singular matrices and
        # ReferenceObservation requires a strictly convex quadrilateral.
        det_sign = 1 if determinant_3x3(matrix) > 0 else -1
        turn = quadrilateral_turn_direction(corners)
        if det_sign * signs[0] * turn != 1:
            return [
                _issue(
                    "R6", "calibrations", index, calibration.id, "image_to_plane",
                    {"det_sign": det_sign, "w_sign": signs[0], "image_turn": turn},
                    f"the mapped corners of observation {observation.id} run clockwise "
                    "in the reference plane frame; the homography does not match the "
                    "observation's corner order",
                )
            ]
        return []

    def _image_size_issues(self) -> list[dict[str, Any]]:
        """R8: one image or frame must not be reported with two sizes."""
        issues: list[dict[str, Any]] = []
        first: dict[tuple[UUID, int | None], tuple[int, ReferenceObservation]] = {}
        for index, observation in enumerate(self.observations):
            key = (observation.media.input_id, observation.media.frame_index)
            previous = first.get(key)
            if previous is None:
                first[key] = (index, observation)
                continue
            first_index, first_observation = previous
            if observation.image_size != first_observation.image_size:
                issues.append(
                    _issue(
                        "R8", "observations", index, observation.id, "image_size",
                        {
                            "image_size": observation.image_size.model_dump(),
                            "conflicts_with": first_observation.image_size.model_dump(),
                            "first_index": first_index,
                        },
                        f"image_size differs from observations[{first_index}] for the "
                        "same media input and frame",
                    )
                )
        return issues
