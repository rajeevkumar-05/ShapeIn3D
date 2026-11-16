"""Versioning: appending immutable revisions to an asset's history.

- ``append_revisions``: append a batch of ``AssetRevision`` records to an
  ``AssetHistory``, all or nothing, and return the next history. History is
  append-only, a replay of recorded revisions is skipped, and a stale writer or
  a sequence conflict is reported with a stable code.
- ``VersioningError`` and ``VersioningErrorCode``: the safe failures.

The data contracts (``AssetRevision``, ``AssetHistory``, ``AssetRef``,
``compute_revision_sha256``) are in ``shapein3d.contracts``. The SDK does not
store, load or lock histories. Applications keep them and should compare
``AssetHistory.sequence`` when they save one. See ``shapein3d.versioning.history``.
"""

from shapein3d.versioning.errors import VersioningError, VersioningErrorCode
from shapein3d.versioning.history import append_revisions

__all__ = [
    "VersioningError",
    "VersioningErrorCode",
    "append_revisions",
]
