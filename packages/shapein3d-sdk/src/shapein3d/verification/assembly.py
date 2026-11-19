"""``verify_assembly``: exact interference checks between the named components of an assembly.

Each requested pair of components is analysed with ``shapein3d.geometry.analyze_interference`` (exact, on
the stored coordinates, no tolerance) and becomes one ``CheckResult`` with code ``assembly_interference``:

| Interference | Status | Failure class |
|---|---|---|
| ``separate`` | ``passed`` | |
| ``touching`` | ``warning`` (``failed`` when ``touching_is_failure``) | ``execution_error`` when failed |
| ``intersecting``, ``contains``, ``contained`` | ``failed`` | ``execution_error`` |
| ``indeterminate`` | ``not_run``, reason ``interference_indeterminate`` | ``kernel_limit`` for a work, memory, face or numeric limit |
| not analysed (more pairs than ``max_pairs``) | ``not_run``, reason ``pair_limit`` | ``kernel_limit`` |

A confirmed intersection found before a limit is reached is still ``failed``. The report is ``verified``
only when every requested pair was analysed, nothing failed and nothing is ``not_run``, the same rule as
``VerificationReport``. A ``warning`` (touching) does not prevent ``verified``.

Pairs
-----
By default every unordered pair of distinct components is checked. ``AssemblySpec.pairs`` restricts the
check to the listed pairs. Pairs are written as ``(first, second)`` with ``first < second`` and analysed in
that order (``contains`` means the first component contains the second), sorted, so the order of the input
never matters. All analyses of one call share the work budget of ``InterferenceLimits``.

Units are never converted: two components in different units give ``indeterminate`` with reason
``unit_mismatch``.

Clearance (M014-T02, ADR-006)
-----------------------------
With ``AssemblySpec.clearance`` (a ``ClearanceRequirement``), each pair also gets a ``ClearanceMeasurement`` and a
separate check with code ``assembly_clearance`` (see ``shapein3d.verification.clearance`` for the decision rules):

| Clearance outcome | Status | Failure class / reason |
|---|---|---|
| ``satisfied`` | ``passed`` | |
| ``violated`` | ``failed`` | ``execution_error`` |
| ``undetermined`` | ``not_run`` | ``clearance_undetermined`` (``pair_limit`` for a pair not analysed); ``kernel_limit`` when a limit or ``numeric_range`` caused it |

The interference check is unchanged, and ``touching_is_failure`` applies to it only. All distance measurements of one
call share one ``ClearanceSession`` (its counted budgets, and each component's hierarchy). The report's ``outcome``
covers both checks of every pair: ``failed`` if any failed, else ``incomplete`` if any is ``not_run`` or there is no
pair, else ``verified``. An override must name existing components and, with explicit ``pairs``, a listed pair
(``ValueError`` otherwise). Without a clearance requirement nothing of this exists, and every result and its
serialization are those of M014-T01: the new fields are left out when they are None.
"""

from collections.abc import Mapping, Sequence
from typing import Any, Self

from pydantic import Field, SerializerFunctionWrapHandler, field_validator, model_serializer, model_validator

from shapein3d.contracts import ContractModel
from shapein3d.geometry import (
    ClearanceSession,
    InterferenceAnalysis,
    InterferenceKind,
    InterferenceLimits,
    InterferenceReason,
    InterferenceSession,
    IntegrityLimits,
    Mesh3D,
)
from shapein3d.verification.clearance import (
    ClearanceMeasurement,
    ClearanceOutcome,
    ClearanceRequirement,
    decide,
    required_squared,
)
from shapein3d.verification.report import (
    CheckCode,
    CheckResult,
    CheckStatus,
    FailureClass,
    NotRunReason,
    VerificationOutcome,
    check_result,
)

_NAME_MAX = 200
_KERNEL_LIMIT_REASONS = frozenset(
    {InterferenceReason.WORK_BUDGET, InterferenceReason.MEMORY_BUDGET, InterferenceReason.FACE_LIMIT,
     InterferenceReason.NUMERIC_RANGE, InterferenceReason.PAIR_LIMIT, InterferenceReason.SOLID_UNVERIFIED}
)  # fmt: skip
_DISTANCE_LIMIT_REASONS = frozenset(
    {InterferenceReason.WORK_BUDGET, InterferenceReason.MEMORY_BUDGET, InterferenceReason.FACE_LIMIT, InterferenceReason.NUMERIC_RANGE}
)
_MEASURED_KINDS = frozenset({InterferenceKind.SEPARATE, InterferenceKind.CONTAINS, InterferenceKind.CONTAINED, InterferenceKind.INDETERMINATE})
"""Kinds whose clearance needs (or, for containment, reports) a distance measurement."""


def _without_none(data: Any, keys: tuple[str, ...]) -> Any:
    """``data`` without the M014-T02 ``keys`` whose value is None, so M014-T01 output stays byte-identical.

    The wrap serializers that call it have no return annotation on purpose: Pydantic takes a serializer's return
    annotation as the serialization JSON schema, so ``-> Any`` would replace the model's schema with ``{}``. Without
    one, the serialization schema stays the model's own. (``Field(exclude_if=...)`` would also work but needs
    Pydantic 2.12, above the declared minimum.)
    """
    if isinstance(data, dict):
        for key in keys:
            if key in data and data[key] is None:
                del data[key]
    return data


def _check_name(name: object) -> str:
    if not isinstance(name, str) or not name or len(name) > _NAME_MAX:
        raise ValueError(f"a component name is a non-empty string of at most {_NAME_MAX} characters")
    return name


class AssemblySpec(ContractModel):
    """What ``verify_assembly`` checks and how strictly."""

    pairs: tuple[tuple[str, str], ...] | None = Field(
        default=None, description="The pairs to check, by component name. None: every pair of distinct components."
    )
    touching_is_failure: bool = Field(default=False, strict=True, description="Whether touching components fail. Default: a warning.")
    limits: InterferenceLimits = Field(default_factory=InterferenceLimits, description="Bounds of the analyses; the work budgets are shared.")
    clearance: ClearanceRequirement | None = Field(
        default=None, description="The required clearance between surfaces. None: clearance is not checked (M014-T01 behaviour)."
    )

    @model_serializer(mode="wrap")
    def _compatible(self, handler: SerializerFunctionWrapHandler):  # type: ignore[no-untyped-def]  # see _without_none
        return _without_none(handler(self), ("clearance",))

    @field_validator("pairs")
    @classmethod
    def _normalised_pairs(cls, pairs: tuple[tuple[str, str], ...] | None) -> tuple[tuple[str, str], ...] | None:
        if pairs is None:
            return None
        seen: set[tuple[str, str]] = set()
        normalised: list[tuple[str, str]] = []
        for pair in pairs:
            first, second = (_check_name(n) for n in pair)
            if first == second:
                raise ValueError(f"a component cannot be paired with itself: {first!r}")
            key = (first, second) if first < second else (second, first)
            if key in seen:
                raise ValueError(f"the pair {key!r} is listed twice")
            seen.add(key)
            normalised.append(key)
        return tuple(sorted(normalised))


class AssemblyPairResult(ContractModel):
    """One checked pair."""

    first: str = Field(description="The first component (the smaller name). 'contains' means it contains the second.")
    second: str = Field(description="The second component.")
    analysis: InterferenceAnalysis | None = Field(default=None, description="The interference analysis; None if the pair was not analysed.")
    check: CheckResult = Field(description="The pair's result, code 'assembly_interference'.")
    clearance: ClearanceMeasurement | None = Field(default=None, description="The clearance measurement; None without a clearance requirement.")
    clearance_check: CheckResult | None = Field(
        default=None, description="The pair's clearance result, code 'assembly_clearance'; None without a clearance requirement."
    )

    @model_serializer(mode="wrap")
    def _compatible(self, handler: SerializerFunctionWrapHandler):  # type: ignore[no-untyped-def]  # see _without_none
        return _without_none(handler(self), ("clearance", "clearance_check"))

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        if (self.clearance is None) != (self.clearance_check is None):
            raise ValueError("clearance and clearance_check are given together")
        if self.clearance_check is not None and self.clearance_check.code is not CheckCode.ASSEMBLY_CLEARANCE:
            raise ValueError("clearance_check must have the code 'assembly_clearance'")
        return self

    @property
    def kind(self) -> InterferenceKind:
        """The interference kind, ``indeterminate`` for a pair that was not analysed."""
        return self.analysis.kind if self.analysis is not None else InterferenceKind.INDETERMINATE

    @property
    def reason(self) -> InterferenceReason | None:
        """Why the pair is indeterminate, when it is."""
        if self.analysis is None:
            return InterferenceReason.PAIR_LIMIT
        return self.analysis.reason


class AssemblyVerificationReport(ContractModel):
    """The result of ``verify_assembly``. See the module documentation."""

    components: tuple[str, ...] = Field(description="The component names, sorted.")
    touching_is_failure: bool = Field(description="The touching policy the pairs were checked with.")
    pairs: tuple[AssemblyPairResult, ...] = Field(description="One result per requested pair, sorted by (first, second).")
    analysed_pair_count: int = Field(strict=True, ge=0, description="Pairs that were analysed (including indeterminate analyses).")
    unanalysed_pair_count: int = Field(strict=True, ge=0, description="Pairs that were not analysed because of max_pairs.")
    clearance: ClearanceRequirement | None = Field(default=None, description="The clearance requirement the pairs were checked against, if any.")

    @model_serializer(mode="wrap")
    def _compatible(self, handler: SerializerFunctionWrapHandler):  # type: ignore[no-untyped-def]  # see _without_none
        return _without_none(handler(self), ("clearance",))

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        if any((p.clearance_check is None) != (self.clearance is None) for p in self.pairs):
            raise ValueError("every pair has a clearance check exactly when the report has a clearance requirement")
        return self

    def pair(self, first: str, second: str) -> AssemblyPairResult | None:
        """The result for the two components, in either order, or None."""
        key = (first, second) if first < second else (second, first)
        return next((p for p in self.pairs if (p.first, p.second) == key), None)

    def with_status(self, status: CheckStatus) -> tuple[AssemblyPairResult, ...]:
        """The pairs whose check has ``status``."""
        return tuple(p for p in self.pairs if p.check.status is status)

    @property
    def failed(self) -> tuple[AssemblyPairResult, ...]:
        """Interfering pairs (and touching ones under the strict policy)."""
        return self.with_status(CheckStatus.FAILED)

    @property
    def not_run(self) -> tuple[AssemblyPairResult, ...]:
        """Pairs that are indeterminate or were not analysed."""
        return self.with_status(CheckStatus.NOT_RUN)

    @property
    def touching(self) -> tuple[AssemblyPairResult, ...]:
        """Pairs that touch, under either policy."""
        return tuple(p for p in self.pairs if p.kind is InterferenceKind.TOUCHING)

    @property
    def clearance_failed(self) -> tuple[AssemblyPairResult, ...]:
        """Pairs whose clearance check failed (a proven violation)."""
        return tuple(p for p in self.pairs if p.clearance_check is not None and p.clearance_check.status is CheckStatus.FAILED)

    @property
    def clearance_not_run(self) -> tuple[AssemblyPairResult, ...]:
        """Pairs whose clearance could not be decided."""
        return tuple(p for p in self.pairs if p.clearance_check is not None and p.clearance_check.status is CheckStatus.NOT_RUN)

    @property
    def outcome(self) -> VerificationOutcome:
        """Over both checks of every pair: 'failed' if any failed, 'incomplete' if any is not_run (or there are no
        pairs), else 'verified'. Without a clearance requirement only the interference checks exist."""
        if self.failed or self.clearance_failed:
            return VerificationOutcome.FAILED
        if not self.pairs or self.not_run or self.clearance_not_run:
            return VerificationOutcome.INCOMPLETE
        return VerificationOutcome.VERIFIED

    @property
    def verified(self) -> bool:
        """Whether ``outcome`` is 'verified'."""
        return self.outcome is VerificationOutcome.VERIFIED


def _pair_check(analysis: InterferenceAnalysis | None, touching_is_failure: bool) -> CheckResult:
    code = CheckCode.ASSEMBLY_INTERFERENCE
    if analysis is None:
        return check_result(code, CheckStatus.NOT_RUN, reason=NotRunReason.PAIR_LIMIT, failure_class=FailureClass.KERNEL_LIMIT)
    kind = analysis.kind
    contacts = analysis.crossing_count + analysis.overlapping_count
    if kind is InterferenceKind.SEPARATE:
        return check_result(code, CheckStatus.PASSED)
    if kind is InterferenceKind.TOUCHING:
        count = analysis.touching_count + analysis.face_contact_count
        if touching_is_failure:
            return check_result(code, CheckStatus.FAILED, count=count, failure_class=FailureClass.EXECUTION_ERROR)
        return check_result(code, CheckStatus.WARNING, count=count)
    if kind is InterferenceKind.INDETERMINATE:
        failure_class = FailureClass.KERNEL_LIMIT if analysis.reason in _KERNEL_LIMIT_REASONS else None
        return check_result(code, CheckStatus.NOT_RUN, reason=NotRunReason.INTERFERENCE_INDETERMINATE, failure_class=failure_class)
    return check_result(code, CheckStatus.FAILED, count=max(contacts, 1), failure_class=FailureClass.EXECUTION_ERROR)


def _clearance(
    requirement: ClearanceRequirement,
    names: tuple[str, str],
    meshes: tuple[Mesh3D, Mesh3D],
    analysis: InterferenceAnalysis | None,
    session: ClearanceSession,
) -> tuple[ClearanceMeasurement, CheckResult]:
    """The clearance measurement and check of one pair (decision rules in ``shapein3d.verification.clearance``)."""
    minimum, overridden = requirement.minimum_for(*names)
    a, b = meshes
    required = required_squared(minimum, requirement.unit, a.unit) if a.unit == b.unit else None
    kind = analysis.kind if analysis is not None else InterferenceKind.INDETERMINATE
    distance = None
    if analysis is not None and required is not None and kind in _MEASURED_KINDS:
        distance = session.measure(a, b)
    outcome = decide(kind, distance, required)
    measurement = ClearanceMeasurement(
        required=minimum,
        unit=requirement.unit,
        overridden=overridden,
        required_squared=required,
        basis=kind,
        distance=distance,
        outcome=outcome,
    )
    code = CheckCode.ASSEMBLY_CLEARANCE
    if outcome is ClearanceOutcome.SATISFIED:
        return measurement, check_result(code, CheckStatus.PASSED)
    if outcome is ClearanceOutcome.VIOLATED:
        return measurement, check_result(code, CheckStatus.FAILED, count=1, failure_class=FailureClass.EXECUTION_ERROR)
    if analysis is None:
        check = check_result(code, CheckStatus.NOT_RUN, reason=NotRunReason.PAIR_LIMIT, failure_class=FailureClass.KERNEL_LIMIT)
        return measurement, check
    limited = (kind is InterferenceKind.INDETERMINATE and analysis.reason in _KERNEL_LIMIT_REASONS) or (
        distance is not None and distance.reason in _DISTANCE_LIMIT_REASONS
    )
    failure_class = FailureClass.KERNEL_LIMIT if limited else None
    return measurement, check_result(code, CheckStatus.NOT_RUN, reason=NotRunReason.CLEARANCE_UNDETERMINED, failure_class=failure_class)


def _check_overrides(requirement: ClearanceRequirement, names: set[str], pairs: tuple[tuple[str, str], ...] | None) -> None:
    unknown = sorted({n for o in requirement.overrides for n in o.pair} - names)
    if unknown:
        raise ValueError(f"the clearance overrides name components that do not exist: {unknown}")
    if pairs is not None:
        excluded = [o.pair for o in requirement.overrides if o.pair not in set(pairs)]
        if excluded:
            raise ValueError(f"the clearance overrides name pairs that are not checked: {excluded}")


def verify_assembly(
    components: Mapping[str, Mesh3D] | Sequence[tuple[str, Mesh3D]],
    spec: AssemblySpec | None = None,
    *,
    integrity_limits: IntegrityLimits | None = None,
) -> AssemblyVerificationReport:
    """Check the components of an assembly for interference. See the module documentation.

    Args:
        components: The components by name: a mapping, or a sequence of ``(name, mesh)`` pairs.
        spec: Which pairs to check and how. Default ``AssemblySpec()``: every pair, touching is a warning.
        integrity_limits: Limits of the self-intersection check that decides whether a component is a valid
            solid (run at most once per component).

    Raises:
        TypeError: If an argument has the wrong type.
        ValueError: If a name is invalid or repeated, or ``spec.pairs`` names a component that does not exist.
    """
    spec = AssemblySpec() if spec is None else spec
    if not isinstance(spec, AssemblySpec):
        raise TypeError(f"spec must be an AssemblySpec, not {type(spec).__name__}")
    items = list(components.items()) if isinstance(components, Mapping) else list(components)
    meshes: dict[str, Mesh3D] = {}
    for item in items:
        if not isinstance(item, tuple) or len(item) != 2:
            raise TypeError("components must be a mapping or a sequence of (name, mesh) pairs")
        name, mesh = _check_name(item[0]), item[1]
        if not isinstance(mesh, Mesh3D):
            raise TypeError(f"component {name!r} must be a Mesh3D, not {type(mesh).__name__}")
        if name in meshes:
            raise ValueError(f"the component name {name!r} is used twice")
        meshes[name] = mesh
    names = sorted(meshes)
    if spec.pairs is None:
        requested = [(first, second) for k, first in enumerate(names) for second in names[k + 1 :]]
    else:
        unknown = sorted({n for pair in spec.pairs for n in pair} - set(meshes))
        if unknown:
            raise ValueError(f"the pairs name components that do not exist: {unknown}")
        requested = list(spec.pairs)
    requirement = spec.clearance
    clearance_session: ClearanceSession | None = None
    if requirement is not None:
        _check_overrides(requirement, set(meshes), spec.pairs)
        clearance_session = ClearanceSession(requirement.limits)
    session = InterferenceSession(spec.limits, integrity_limits=integrity_limits)
    results: list[AssemblyPairResult] = []
    analysed = 0
    for first, second in requested:
        analysis: InterferenceAnalysis | None = None
        if analysed < spec.limits.max_pairs:
            analysis = session.analyze(meshes[first], meshes[second])
            analysed += 1
        check = _pair_check(analysis, spec.touching_is_failure)
        if requirement is None or clearance_session is None:
            results.append(AssemblyPairResult(first=first, second=second, analysis=analysis, check=check))
            continue
        measurement, clearance_check = _clearance(requirement, (first, second), (meshes[first], meshes[second]), analysis, clearance_session)
        results.append(
            AssemblyPairResult(first=first, second=second, analysis=analysis, check=check, clearance=measurement, clearance_check=clearance_check)
        )
    return AssemblyVerificationReport(
        components=tuple(names),
        touching_is_failure=spec.touching_is_failure,
        pairs=tuple(results),
        analysed_pair_count=analysed,
        unanalysed_pair_count=len(requested) - analysed,
        clearance=requirement,
    )
