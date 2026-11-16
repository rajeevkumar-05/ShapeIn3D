"""Assets: identifying stored content and verifying it when it is read back.

- ``compute_content_digest``: the SHA-256 ``ContentDigest`` of some bytes.
- ``AssetReader``: the synchronous protocol for an application's own reader of
  stored content. The application owns storage.
- ``read_verified_asset``: read an asset's bytes through an ``AssetReader`` and
  verify their size and SHA-256 against the asset's ``AssetMetadata``.
- ``AssetError`` and ``AssetErrorCode``: the safe failures.

The data contracts (``AssetMetadata``, ``AssetRef``, ``ContentDigest``) are in
``shapein3d.contracts``. This package stores nothing, opens no files and uses no
network. See ``shapein3d.assets.content``.
"""

from shapein3d.assets.content import AssetReader, compute_content_digest, read_verified_asset
from shapein3d.assets.errors import AssetError, AssetErrorCode

__all__ = [
    "AssetError",
    "AssetErrorCode",
    "AssetReader",
    "compute_content_digest",
    "read_verified_asset",
]
