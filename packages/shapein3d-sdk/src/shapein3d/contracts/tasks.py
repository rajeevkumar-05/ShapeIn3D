"""Analysis task and confidence policy contracts.

An AnalysisTask is what an application asks an analysis to do: free-text
instructions, an optional closed list of labels and a cap on the number of
detections. It holds no provider settings, so it cannot carry API keys.
Instructions are sent to providers and stored with the results, so an
application must never put secrets in them.

A ConfidencePolicy decides when a person is asked to review a result. It
holds one ConfidenceRule per exact provider, model name and model version.
Rules are thresholds chosen by the application from its own evaluation data
for that one model. They are not probabilities, and they are never compared
across models or providers. Scores themselves are never changed here.

Confidence rule matching
------------------------
``ConfidencePolicy.match`` returns the rule whose ``provider``,
``model_name`` and ``model_version`` all equal the given values, or None.
Equality is exact: case-sensitive, with no trimming and no Unicode
normalization, no wildcards, no version ranges or prefixes, and no fallback
to another version or to a rule for another model. ``model_version=None`` is
a value like any other: a rule with ``model_version=None`` matches only a
lookup with None, and a lookup with None matches only such a rule. The
stored values of a rule have surrounding whitespace removed, as every
NonEmptyStr does; ``match`` compares the arguments exactly as given.

Task digest
-----------
``compute_task_sha256`` identifies what was asked of a provider. It is the
SHA-256 of one canonical byte string, so equivalent tasks give the same
digest and any change to a hashed value gives a different one.

The canonical document has exactly these members::

    digest_version     1
    workflow           {"name": ..., "version": ...}
    rendition_policy   the policy identifier
    instructions       the instructions
    label_vocabulary   a sorted array, or null
    max_detections     an integer

Canonicalization:

- Instructions are normalized to Unicode NFC, then CRLF and lone CR line
  endings become LF. Letter case and all other whitespace are kept.
- Vocabulary entries are normalized to NFC and sorted by Unicode code point.
  Line endings inside entries are not changed. The task contract rejects
  entries that are duplicates after NFC, so sorting never merges entries.
- The document is serialized as JSON with sorted keys, the separators ``,``
  and ``:``, non-ASCII characters written as themselves, and NaN and
  infinity disallowed. The UTF-8 bytes of that text are hashed. The result
  is 64 lowercase hexadecimal characters.

The digest does not include the provider or model identity, the confidence
policy, media identity or digest, image limits, record identifiers,
timestamps, reviewer identity or any secret. A cache key for "same media,
same question, same model" combines the digest with those values.

The form is specific to ShapeIn3D and makes no claim to match RFC 8785. The
golden vectors in the tests pin its exact bytes, and ``digest_version`` makes
any future change to the form deliberate.

Limits: normalization uses Python's ``unicodedata`` tables, so text with
characters assigned in a newer Unicode version than the interpreter knows
may normalize differently on different Python versions. The digest cannot
see settings that are private to a provider adapter, such as its internal
prompt or temperature; adapters must reflect behavior changes in the model
name or version they report.
"""

import hashlib
import json
import unicodedata
from typing import Annotated

from pydantic import Field, field_validator

from shapein3d.contracts._base import Confidence, ContractModel, NonEmptyStr

_MAX_INSTRUCTIONS_LENGTH = 4000
_MAX_VOCABULARY_ENTRIES = 200
_MAX_DETECTIONS = 100

_DIGEST_VERSION = 1
"""Version of the canonical document form; part of the hashed document."""

_Vocabulary = Annotated[
    tuple[NonEmptyStr, ...],
    Field(min_length=1, max_length=_MAX_VOCABULARY_ENTRIES),
]

_THRESHOLD_NOTE = (
    "This is an operating point chosen by the application from its own "
    "evaluation data for this one provider and model. It is not a "
    "probability, it is not comparable across models or providers, and it "
    "never changes or rescales a reported score."
)


def _nfc(text: str) -> str:
    return unicodedata.normalize("NFC", text)


class AnalysisTask(ContractModel):
    """What an application asks an analysis to do.

    Text is kept exactly as given, apart from the removal of surrounding
    whitespace that every NonEmptyStr applies. Instructions keep their
    internal whitespace, line endings and letter case. The length limit
    counts the stored characters. Unicode normalization is applied only for
    the duplicate check and the digest, never to the stored values.
    """

    instructions: NonEmptyStr = Field(
        max_length=_MAX_INSTRUCTIONS_LENGTH,
        description=(
            "Free-text instructions for the analysis, 1 to 4000 characters. "
            "Sent to the provider and stored with the results. Must not "
            "contain secrets."
        ),
    )
    label_vocabulary: _Vocabulary | None = Field(
        default=None,
        description=(
            "Closed list of labels the provider may use, 1 to 200 entries "
            "without duplicates after Unicode NFC normalization. None means "
            "an open vocabulary."
        ),
    )
    max_detections: int = Field(
        strict=True,
        ge=1,
        le=_MAX_DETECTIONS,
        description="Largest number of detections accepted from the provider, 1 to 100.",
    )

    @field_validator("label_vocabulary")
    @classmethod
    def _reject_duplicates_after_nfc(
        cls, entries: tuple[str, ...] | None
    ) -> tuple[str, ...] | None:
        if entries is None:
            return entries
        first_seen: dict[str, int] = {}
        for index, entry in enumerate(entries):
            normalized = _nfc(entry)
            if normalized in first_seen:
                raise ValueError(
                    f"label_vocabulary[{index}] duplicates "
                    f"label_vocabulary[{first_seen[normalized]}] after Unicode "
                    "NFC normalization"
                )
            first_seen[normalized] = index
        return entries


class ConfidenceRule(ContractModel):
    """Review thresholds for one exact provider, model name and model version.

    ``model_version`` is required but may be None. None is an exact value
    that matches only an unversioned model, never a wildcard. The numbers
    are thresholds, not scores; see the module documentation.
    """

    provider: NonEmptyStr = Field(description="Provider name, matched exactly.")
    model_name: NonEmptyStr = Field(description="Model name, matched exactly.")
    model_version: NonEmptyStr | None = Field(
        description=(
            "Model version, matched exactly. Required. None matches only a "
            "model that reports no version; it is not a wildcard."
        )
    )
    min_detection_confidence: Confidence = Field(
        description=(
            "A detection whose reported confidence is below this value is "
            "sent for human review. A missing score is always sent for "
            "review. From 0 to 1. " + _THRESHOLD_NOTE
        )
    )
    min_identity_confidence: Confidence = Field(
        description=(
            "An identity hypothesis whose reported confidence is below this "
            "value is sent for human review. A missing score is always sent "
            "for review. From 0 to 1. " + _THRESHOLD_NOTE
        )
    )
    ambiguity_margin: Confidence = Field(
        description=(
            "Two leading identity hypotheses whose reported confidences "
            "differ by less than this value are presented together for "
            "human review. From 0 to 1. " + _THRESHOLD_NOTE
        )
    )


class ConfidencePolicy(ContractModel):
    """The confidence rules an application has configured.

    An empty policy means that no rule is configured. At most one rule may
    exist for each exact (provider, model_name, model_version) combination.
    There are no wildcards and no fallbacks; see the module documentation.
    """

    rules: tuple[ConfidenceRule, ...] = Field(
        default=(),
        description=(
            "Rules for exact provider, model name and model version "
            "combinations, without duplicates. Empty means no rule is configured."
        ),
    )

    @field_validator("rules")
    @classmethod
    def _reject_duplicate_matches(
        cls, rules: tuple[ConfidenceRule, ...]
    ) -> tuple[ConfidenceRule, ...]:
        first_seen: dict[tuple[str, str, str | None], int] = {}
        for index, rule in enumerate(rules):
            key = (rule.provider, rule.model_name, rule.model_version)
            if key in first_seen:
                raise ValueError(
                    f"rules[{index}] duplicates rules[{first_seen[key]}]: "
                    f"provider={key[0]!r}, model_name={key[1]!r}, "
                    f"model_version={key[2]!r}"
                )
            first_seen[key] = index
        return rules

    def match(
        self, provider: str, model_name: str, model_version: str | None
    ) -> ConfidenceRule | None:
        """Return the rule for exactly this provider, model name and version.

        Returns None when no rule has all three values. ``model_version``
        must be given; None matches only a rule whose ``model_version`` is
        None. Raises TypeError for a ``provider`` or ``model_name`` that is
        not a string, or a ``model_version`` that is neither a string nor None.
        """
        if not isinstance(provider, str) or not isinstance(model_name, str):
            raise TypeError("provider and model_name must be str")
        if model_version is not None and not isinstance(model_version, str):
            raise TypeError("model_version must be a str or None")
        for rule in self.rules:
            if (
                rule.provider == provider
                and rule.model_name == model_name
                and rule.model_version == model_version
            ):
                return rule
        return None


def _require_text(name: str, value: object) -> str:
    if not isinstance(value, str):
        raise TypeError(f"{name} must be a str, got {type(value).__name__}")
    if not value.strip():
        raise ValueError(f"{name} must not be blank")
    try:
        value.encode("utf-8")
    except UnicodeEncodeError:
        raise ValueError(f"{name} must be valid Unicode text") from None
    return value


def _canonical_task_json(
    task: AnalysisTask,
    workflow_name: str,
    workflow_version: int,
    rendition_policy: str,
) -> bytes:
    """Return the canonical UTF-8 bytes whose SHA-256 is the task digest."""
    if not isinstance(task, AnalysisTask):
        raise TypeError(f"task must be an AnalysisTask, got {type(task).__name__}")
    # Contract instances can be changed without validation, for example with
    # model_copy(update=...). Validate again so an invalid task has no digest.
    task = AnalysisTask.model_validate(task)
    name = _require_text("workflow_name", workflow_name)
    policy = _require_text("rendition_policy", rendition_policy)
    if type(workflow_version) is not int:
        raise TypeError(
            f"workflow_version must be an int, got {type(workflow_version).__name__}"
        )
    if workflow_version < 1:
        raise ValueError("workflow_version must be at least 1")

    instructions = _nfc(task.instructions).replace("\r\n", "\n").replace("\r", "\n")
    vocabulary = (
        None
        if task.label_vocabulary is None
        else sorted(_nfc(entry) for entry in task.label_vocabulary)
    )
    document = {
        "digest_version": _DIGEST_VERSION,
        "workflow": {"name": name, "version": workflow_version},
        "rendition_policy": policy,
        "instructions": instructions,
        "label_vocabulary": vocabulary,
        "max_detections": task.max_detections,
    }
    return json.dumps(
        document,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    ).encode("utf-8")


def compute_task_sha256(
    task: AnalysisTask,
    *,
    workflow_name: str,
    workflow_version: int,
    rendition_policy: str,
) -> str:
    """Return the task digest: 64 lowercase hexadecimal characters.

    The digest is the SHA-256 of the canonical document described in the
    module documentation. The task is not changed.

    Args:
        task: The task to identify.
        workflow_name: Name of the workflow that sends the task, not blank.
        workflow_version: Version of that workflow, an int of at least 1.
        rendition_policy: Identifier of the image rendition policy, not blank.

    Raises:
        TypeError: If an argument has the wrong type; ``workflow_version`` must
            be a plain int, not a bool.
        ValueError: If a text argument is blank or not valid Unicode text, or
            ``workflow_version`` is below 1.
        pydantic.ValidationError: If ``task`` was changed after validation so
            that it no longer satisfies the AnalysisTask contract.
    """
    canonical = _canonical_task_json(
        task, workflow_name, workflow_version, rendition_policy
    )
    return hashlib.sha256(canonical).hexdigest()
