"""Errors raised by the assets layer.

Every failure of the assets layer that is reported on purpose raises
``AssetError``, which carries a stable, machine-readable ``code`` from
``AssetErrorCode``. Applications should branch on ``code``, not on the message
text.

Messages are fixed text chosen by the code. They never include identifiers,
sizes, digests or any other value from the asset or the reader. Errors are raised
without a cause and without a context.
"""

from enum import StrEnum
from types import MappingProxyType

from shapein3d.core.exceptions import ShapeIn3DError


class AssetErrorCode(StrEnum):
    """Why an assets operation failed. The values are stable identifiers."""

    ASSET_TOO_LARGE = "asset_too_large"
    """The asset's declared size is above the limit the caller set, so it was not read."""

    ASSET_INTEGRITY_MISMATCH = "asset_integrity_mismatch"
    """The bytes the reader returned do not match the asset's declared size or digest."""


_MESSAGES = MappingProxyType(
    {
        AssetErrorCode.ASSET_TOO_LARGE: "The asset is larger than the allowed limit.",
        AssetErrorCode.ASSET_INTEGRITY_MISMATCH: "The asset bytes do not match its metadata.",
    }
)
"""Fixed message for each code. None of them contains input values."""


class AssetError(ShapeIn3DError):
    """An assets operation failed for the reason given by ``code``.

    Attributes:
        code: Why the operation failed.

    The message is fixed by the code and contains no input values; see the
    module documentation.
    """

    def __init__(self, code: AssetErrorCode) -> None:
        """Create an error for code.

        Args:
            code: An ``AssetErrorCode`` member or its string value.

        Raises:
            ValueError: If code is not an assets error code.
        """
        self.code = AssetErrorCode(code)
        super().__init__(_MESSAGES[self.code])

    def __reduce__(self) -> tuple[type["AssetError"], tuple[AssetErrorCode]]:
        # Rebuild from the code, so pickled errors keep their code.
        return (type(self), (self.code,))
