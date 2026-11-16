"""Asset contracts: how the SDK refers to stored content without storing it.

An asset is a piece of content that has an identity of its own: an uploaded
file, or a file or model that an operation generated. These contracts describe
an asset and point at it. They never hold the content, a file name, a path or a
URL, because the application owns storage and decides where the bytes live.

Three identities
----------------
Keep these apart. Each answers a different question.

``asset_id``
    The logical identity of the asset: "the bracket model". It stays the same
    when the content changes. It is a random UUID chosen by whoever creates the
    asset. It is never a file name or a storage path, which can change without
    the asset changing.
``AssetRevision.id`` (see ``shapein3d.contracts.versioning``)
    The identity of one revision of the asset: "the bracket model as it was
    after the second change".
``ContentDigest``
    The identity of the content instance: the bytes themselves. Two revisions
    with the same digest hold identical bytes.

ContentDigest
-------------
A digest has an ``algorithm`` and a ``value``. SHA-256 is the only algorithm,
and the value is 64 lowercase hexadecimal characters, the same form as
``ImageInput.sha256`` and ``compute_task_sha256``. The algorithm is a field so
that a future algorithm is a deliberate, visible change.
``shapein3d.assets.compute_content_digest`` computes a digest from bytes.

AssetMetadata
-------------
Describes one content instance of an asset independently of where it is stored:
the logical asset, what kind of asset it is, the media type, the size in bytes
and the content digest. It carries no creation time or producer, because those
describe a revision, not the content. It does not duplicate ``MediaInput``:
a media input describes an upload as ingestion saw it, while asset metadata is
the smaller, storage-neutral description that any stored content can have.

AssetRef
--------
A pinned reference to one revision of one asset. It is used to say that a
revision was derived from another asset's revision.

What these contracts do not do
------------------------------
They do not store, read, write or delete anything, and they do not check that a
reference names something that exists. Only the application knows what it has
stored. Checks that need several records, such as revision ordering, are in
``shapein3d.contracts.versioning``.
"""

from typing import Annotated, Literal
from uuid import UUID

from pydantic import Field, StringConstraints, field_validator

from shapein3d.contracts._base import ContractModel
from shapein3d.contracts.media import _MEDIA_TYPE
from shapein3d.contracts.units import AssetKind

_DigestValue = Annotated[str, StringConstraints(strict=True, pattern=r"^[0-9a-f]{64}$")]
"""64 lowercase hexadecimal characters."""


class ContentDigest(ContractModel):
    """The digest of an asset's content, with the algorithm that made it.

    ``algorithm`` is ``sha256``, the only algorithm. ``value`` is 64 lowercase
    hexadecimal characters. Uppercase digits, surrounding whitespace and other
    lengths are rejected, so every digest has exactly one spelling.
    """

    algorithm: Literal["sha256"] = Field(
        description="Digest algorithm. 'sha256' is the only one accepted."
    )
    value: _DigestValue = Field(
        description="The digest as 64 lowercase hexadecimal characters."
    )


class AssetRef(ContractModel):
    """A pinned reference to one revision of one asset.

    Both identifiers are required, so a reference always names an exact
    revision and never "whatever the asset is now". Whether the revision
    exists is not checked here.
    """

    asset_id: UUID = Field(description="Logical identity of the referenced asset.")
    revision_id: UUID = Field(description="Identity of the referenced revision of that asset.")


class AssetMetadata(ContractModel):
    """Storage-neutral description of one content instance of an asset.

    See the module documentation. ``media_type`` is a canonical lowercase
    ``type/subtype`` without parameters, such as ``image/png``; it describes
    the format of the content and does not need to name an image or a video.
    ``byte_size`` is the exact length of the content, and may be 0 for an
    empty file.
    """

    asset_id: UUID = Field(
        description=(
            "Logical identity of the asset. A random UUID chosen when the asset "
            "is created, never a file name or a path."
        )
    )
    kind: AssetKind = Field(
        description="'source' for content that came from outside, 'generated' for content an operation produced."
    )
    media_type: str = Field(
        strict=True,
        description=(
            "Format of the content as lowercase type/subtype without "
            "parameters, such as image/png or application/octet-stream."
        ),
    )
    byte_size: int = Field(
        strict=True,
        ge=0,
        description="Exact length of the content in bytes. 0 is allowed.",
    )
    digest: ContentDigest = Field(description="Digest of the content bytes.")

    @field_validator("media_type")
    @classmethod
    def _check_media_type(cls, value: str) -> str:
        if ";" in value:
            raise ValueError("media_type must not include parameters such as charset; give only type/subtype")
        if _MEDIA_TYPE.fullmatch(value) is None:
            if _MEDIA_TYPE.fullmatch(value.lower()) is not None:
                raise ValueError(f"media_type must be lowercase, got {value!r}")
            raise ValueError(f"media_type must be a type/subtype media type such as 'image/png', got {value!r}")
        return value
