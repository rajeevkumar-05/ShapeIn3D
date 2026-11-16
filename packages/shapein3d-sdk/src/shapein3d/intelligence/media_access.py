"""Media access: obtaining the uploaded bytes of an image and verifying them.

The application owns storage. It stores the bytes when ingestion produces an
``ImageInput`` and supplies a ``MediaReader`` that can fetch them again. This
module defines that protocol and ``read_verified_media``, the SDK's step that
calls the reader and checks what it returned, so that nothing is decoded before
the bytes are known to be the ones the media input describes. The SDK never
opens or closes a stream, has no storage implementation, and keeps no state.

Verification
------------
``read_verified_media(media, reader)`` works in this order and stops at the
first problem. The code of each ``IntelligenceError`` is given in brackets:

1. Arguments of the wrong type raise ``TypeError``: they are programming
   errors, not media problems. ``media`` must be a valid ``ImageInput`` (an
   instance changed without validation is a ``TypeError``), ``reader`` must
   have a callable ``read`` attribute and ``limits`` must be None or an
   ``ImageLimits``. ``isinstance(reader, MediaReader)`` is not used for this:
   it sees only attributes defined statically, so it would reject a ``Mock``
   and a reader that provides ``read`` through ``__getattr__``.
2. ``media`` must give ``byte_size`` and ``sha256``
   [``image_unverified``]. This is checked before the reader is called, so
   storage is not touched for media that cannot be verified.
3. The reader is called once, as ``reader.read(media, limits.max_bytes)``.
   ``media`` is the revalidated ``ImageInput``: equal to the input, but not
   necessarily the same object, so a reader must not rely on object identity
   (use ``media.id``). Anything the reader raises propagates unchanged.
4. The result must be exactly ``bytes``; anything else is a ``TypeError``.
5. The result must not be longer than ``limits.max_bytes``
   [``image_too_large``]. This is checked before the bytes are hashed.
6. The result must have exactly ``media.byte_size`` bytes
   [``image_integrity_mismatch``].
7. The SHA-256 of the result must equal ``media.sha256``
   [``image_integrity_mismatch``]. This is the digest of the original upload,
   unrelated to ``ImageRendition.sha256``, which is the digest of a rendition.

The verified original bytes are returned unchanged. Errors are raised with
fixed messages, without a cause and without a context.

Architecture requirements (Revision 3)
--------------------------------------
- ``MediaReader`` is a synchronous ``Protocol`` with
  ``read(self, media: ImageInput, max_bytes: int, /) -> bytes``; both
  arguments are positional-only.
- ``read`` returns at most ``max_bytes + 1`` bytes. The SDK rejects longer
  results and never opens or closes a stream.
- The bytes must have ``len == media.byte_size`` and a SHA-256 equal to
  ``media.sha256``. A media input missing either value is unverifiable.
- Nothing is decoded before verification passes.
- A reader shared across worker threads must be thread-safe.
- Storage is application-owned; the SDK has none.

Current implementation decisions (not Revision 3 requirements)
--------------------------------------------------------------
Revision 3 does not say the following; these are choices of this
implementation.

- The function is named ``read_verified_media`` and has the signature above.
  Revision 3 names no function for this step.
- The SDK passes ``limits.max_bytes`` as the ``max_bytes`` argument. The
  ``+ 1`` is left to the application's reader, which reads one byte more than
  that limit, so an over-limit stored object is seen as longer than the limit.
- The SDK rejects every result longer than ``limits.max_bytes``, which includes
  the ``max_bytes + 1`` result of a reader that follows the architecture.
- The existing codes ``image_unverified``, ``image_too_large`` and
  ``image_integrity_mismatch`` and their fixed messages are reused. No code was
  added.
- The reader is validated by looking up a callable ``read`` attribute, not with
  ``isinstance(reader, MediaReader)``, so test doubles and dynamic readers are
  accepted.
- Exceptions raised by the reader are not wrapped or translated.
- A result that is not ``bytes`` is a ``TypeError``. It is not read, closed or
  otherwise touched.
- Media that is unverifiable is rejected before the reader is called.
- An over-limit result is rejected here before it is hashed. ``prepare_image``
  is unchanged and still repeats its own checks.
- ``media_type`` and ``image_size`` are not checked here; ``prepare_image``
  checks them.
"""

import hashlib
from typing import Protocol, runtime_checkable

from shapein3d.contracts import ImageInput
from shapein3d.intelligence.errors import IntelligenceError, IntelligenceErrorCode
from shapein3d.intelligence.images import ImageLimits, _revalidated


@runtime_checkable
class MediaReader(Protocol):
    """Anything that returns the stored bytes of an uploaded image.

    The application implements it and owns the storage behind it. ``read``
    takes the ``ImageInput`` that describes an upload and the SDK's configured
    byte limit, both by position, and returns the stored bytes. It is
    synchronous and has no other methods.

    ``max_bytes`` is the limit of ``ImageLimits``. The reader should return at
    most ``max_bytes + 1`` bytes, so that an object longer than the limit shows
    up as longer than the limit without being read in full. The SDK rejects any
    result longer than ``max_bytes``. For example::

        class StoredMedia:
            def read(self, media, max_bytes, /):
                return storage.read(media.id, limit=max_bytes + 1)

    The reader receives a revalidated ``ImageInput``: equal to the input but not
    necessarily the same object, so it must not rely on object identity (use
    ``media.id``).

    The SDK never opens or closes a stream and provides no storage
    implementation. A reader shared across worker threads must be thread-safe;
    the SDK keeps no state. ``isinstance(x, MediaReader)`` sees only attributes
    defined statically on the class or instance, not attributes provided
    through ``__getattr__``, and a ``Mock`` does not satisfy it; it cannot check
    the signature either. ``read_verified_media`` therefore does not use
    ``isinstance``: it accepts any object whose ``read`` attribute is callable,
    including ``Mock``, ``MagicMock`` and readers that provide ``read`` through
    ``__getattr__``.
    """

    def read(self, media: ImageInput, max_bytes: int, /) -> bytes:
        """Return the stored bytes of ``media``, at most ``max_bytes + 1`` of them."""
        ...


def read_verified_media(
    media: ImageInput, reader: MediaReader, /, *, limits: ImageLimits | None = None
) -> bytes:
    """Read the original bytes of ``media`` through ``reader`` and verify them.

    See the module documentation for every step and the error codes.

    Args:
        media: The image's media input, with ``byte_size`` and ``sha256`` set
            by ingestion.
        reader: The application's reader for the stored bytes.
        limits: The limits to enforce, or None for the defaults. Only
            ``max_bytes`` is used here.

    Returns:
        The original bytes, unchanged, whose length and SHA-256 match ``media``.

    Raises:
        IntelligenceError: ``image_unverified`` if ``byte_size`` or ``sha256``
            is missing, ``image_too_large`` if the reader returned more than
            ``limits.max_bytes`` bytes, ``image_integrity_mismatch`` if the
            length or the SHA-256 differs. The error has a fixed message and
            neither a cause nor a context.
        TypeError: If an argument has the wrong type, or the reader returned
            something other than ``bytes``.

    Exceptions raised by ``reader`` propagate unchanged.
    """
    if not isinstance(media, ImageInput):
        raise TypeError(f"media must be an ImageInput, got {type(media).__name__}")
    media = _revalidated(media)
    # Not isinstance(reader, MediaReader): a runtime-checkable Protocol looks
    # attributes up statically, so Mock, MagicMock and readers that provide
    # ``read`` through __getattr__ would be rejected although ``read`` is callable.
    if not callable(getattr(reader, "read", None)):
        raise TypeError("reader must have a callable read method")
    if limits is None:
        limits = ImageLimits()
    elif not isinstance(limits, ImageLimits):
        raise TypeError(f"limits must be an ImageLimits, got {type(limits).__name__}")

    if media.byte_size is None or media.sha256 is None:
        raise IntelligenceError(IntelligenceErrorCode.IMAGE_UNVERIFIED)

    data = reader.read(media, limits.max_bytes)

    if type(data) is not bytes:
        raise TypeError(f"reader must return bytes, got {type(data).__name__}")
    if len(data) > limits.max_bytes:
        raise IntelligenceError(IntelligenceErrorCode.IMAGE_TOO_LARGE)
    if len(data) != media.byte_size:
        raise IntelligenceError(IntelligenceErrorCode.IMAGE_INTEGRITY_MISMATCH)
    if hashlib.sha256(data).hexdigest() != media.sha256:
        raise IntelligenceError(IntelligenceErrorCode.IMAGE_INTEGRITY_MISMATCH)
    return data
