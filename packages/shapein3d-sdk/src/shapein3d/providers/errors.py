"""Errors raised at the provider boundary.

Every failure of a provider call raises ``ProviderCallError``, which carries a
stable, machine-readable ``code`` from ``ProviderErrorCode``. Applications
should branch on ``code``, not on the message text.

``provider_failed``
    The call itself failed: the adapter raised an exception, for example
    because of a network problem, a timeout or a rejected request.

``invalid_provider_response``
    The call returned, but what came back is not a valid ``DetectionResponse``
    for the task: a field is malformed, a label is outside the task's
    vocabulary, or there are more detections than the task allows.

Messages are fixed text chosen by the code. They never include provider
output, labels, image data, credentials or Pydantic validation input. Details
that are safe to keep are available through exception chaining instead: when
an unexpected exception is wrapped as ``provider_failed``, the original is
kept as ``__cause__``. That original comes from the application's own adapter
and can contain sensitive text, so applications must take care when they log
it. A rejected response is raised with neither a cause nor a context, because the validation
error would carry the provider's payload.

There are no retries. A failed call is reported once and the caller decides
what to do next.
"""

from enum import StrEnum
from types import MappingProxyType

from shapein3d.core.exceptions import ProviderError


class ProviderErrorCode(StrEnum):
    """Why a provider call failed. The values are stable identifiers."""

    PROVIDER_FAILED = "provider_failed"
    """The provider call raised an exception."""

    INVALID_PROVIDER_RESPONSE = "invalid_provider_response"
    """The provider returned a response that is not valid for the task."""


_MESSAGES = MappingProxyType(
    {
        ProviderErrorCode.PROVIDER_FAILED: "The provider call failed.",
        ProviderErrorCode.INVALID_PROVIDER_RESPONSE: (
            "The provider returned a response that is not valid."
        ),
    }
)
"""Fixed message for each code. None of them contains provider output."""


class ProviderCallError(ProviderError):
    """A provider call failed for the reason given by ``code``.

    It derives from ``shapein3d.core.exceptions.ProviderError``, so code that
    catches ``ProviderError`` also catches it.

    Attributes:
        code: Why the call failed.

    The message is fixed by the code and contains no provider output; see the
    module documentation. An adapter may raise it directly when it knows which
    of the two failures occurred.
    """

    def __init__(self, code: ProviderErrorCode) -> None:
        """Create an error for code.

        Args:
            code: A ``ProviderErrorCode`` member or its string value.

        Raises:
            ValueError: If code is not a provider error code.
        """
        self.code = ProviderErrorCode(code)
        super().__init__(_MESSAGES[self.code])

    def __reduce__(self) -> tuple[type["ProviderCallError"], tuple[ProviderErrorCode]]:
        # Rebuild from the code, so pickled errors keep their code.
        return (type(self), (self.code,))
