"""Media-type detection from the leading bytes of uploaded content.

``detect_media_type`` compares the first bytes of the content with a small
allowlist of file signatures and returns the matching media type. It is the
only source of ``media_type`` for ingested uploads: the type a client
declares, such as an HTTP Content-Type header or a file extension, is never
used.

Security boundary
-----------------
A matching signature identifies a likely media type. It does not prove that
the rest of the file is present, well formed, or safe to decode: a file that
starts with a JPEG signature may be truncated, corrupt, deliberately
malformed or a polyglot that is also valid in another format. This module
never decodes content. Full decoding, structural validation, protection
against decompression bombs and malware scanning are not provided here, and
an accepted upload must not be handed to a decoder without them.

Signatures
----------
Each signature is checked only when enough bytes are available for it, so
short content can still be identified:

==================  =====  ===============================================
Media type          Bytes  Signature
==================  =====  ===============================================
image/jpeg              3  ``FF D8 FF`` at offset 0
image/png               8  ``89 50 4E 47 0D 0A 1A 0A`` at offset 0
application/pdf         5  ``%PDF-`` at offset 0
image/webp             12  ``RIFF`` at offset 0 and ``WEBP`` at offset 8
video/mp4              12  ``ftyp`` at offset 4 and major brand ``isom``,
                           ``iso2``, ``mp41``, ``mp42`` or ``avc1`` at 8
video/quicktime        12  ``ftyp`` at offset 4 and major brand ``qt  ``
                           (``qt`` and two spaces) at offset 8
==================  =====  ===============================================

The signatures cannot match the same bytes, so the order in which they are
checked does not matter. Everything else is unsupported, including SVG,
HEIC, AVIF, WebM, M4A, 3GP, HTML and plain text. An MP4 major brand does not
prove that the file contains a video track.
"""

SNIFF_BYTES = 12
"""Number of leading bytes needed to check every signature.

Content shorter than this can still be identified when its signature is
shorter; see ``detect_media_type``.
"""

SUPPORTED_MEDIA_TYPES: frozenset[str] = frozenset(
    {
        "image/jpeg",
        "image/png",
        "image/webp",
        "video/mp4",
        "video/quicktime",
        "application/pdf",
    }
)
"""Every media type ``detect_media_type`` can return."""

_JPEG = b"\xff\xd8\xff"
_PNG = b"\x89PNG\r\n\x1a\n"
_PDF = b"%PDF-"
_MP4_BRANDS = frozenset({b"isom", b"iso2", b"mp41", b"mp42", b"avc1"})
_QUICKTIME_BRAND = b"qt  "


def detect_media_type(head: bytes) -> str | None:
    """Return the likely media type of content that starts with head.

    Only fixed offsets within the first ``SNIFF_BYTES`` bytes are examined,
    and nothing is decoded. A signature is matched only when head is at
    least as long as that signature needs, so a 3-byte head can be
    identified as JPEG, but a PNG needs 8 bytes and WebP, MP4 and QuickTime
    need 12. Bytes after the signature are ignored.

    The result identifies a likely type, not a valid or safe file; see the
    module documentation.

    Args:
        head: The first bytes of the content. Must be ``bytes``.

    Returns:
        A media type from ``SUPPORTED_MEDIA_TYPES``, or None when head is
        too short for any matching signature or matches none.

    Raises:
        TypeError: If head is not exactly ``bytes``, for example a ``bytearray``,
            a ``memoryview`` or a subclass of ``bytes``.
    """
    if type(head) is not bytes:
        raise TypeError(f"head must be bytes, got {type(head).__name__}")
    if head.startswith(_JPEG):
        return "image/jpeg"
    if head.startswith(_PNG):
        return "image/png"
    if head.startswith(_PDF):
        return "application/pdf"
    if len(head) < SNIFF_BYTES:
        return None
    if head[0:4] == b"RIFF" and head[8:12] == b"WEBP":
        return "image/webp"
    if head[4:8] == b"ftyp":
        brand = head[8:12]
        if brand in _MP4_BRANDS:
            return "video/mp4"
        if brand == _QUICKTIME_BRAND:
            return "video/quicktime"
    return None
