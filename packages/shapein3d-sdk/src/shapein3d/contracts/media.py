"""Media input contracts: the images, videos and documents an analysis uses.

A media input records what ingestion established about one piece of media:
its kind, where its content came from and, optionally, its media type, size
and SHA-256 digest. Contracts never hold file bytes, storage paths or
storage-provider details, and they never fetch URLs. Other contracts refer
to a media input by its ``id``, for example through ``MediaRef``.

Sources
-------
``UploadSource`` describes content sent directly to ShapeIn3D.
``original_filename`` is the name the client reported, stored exactly as
reported: it is never trimmed, normalized or otherwise rewritten. It is
untrusted display text: it must never be used as a storage path, and it
does not establish the media type. It must not be blank, and it must not
contain:

- a slash or a backslash;
- a control character (Unicode category Cc, which includes NUL, tab, line
  feed, carriage return, DEL and the C1 controls);
- a bidirectional formatting character, that is one of the twelve
  characters with the Unicode Bidi_Control property, such as U+202E
  RIGHT-TO-LEFT OVERRIDE, which can make ``gpj.exe`` display as ``exe.jpg``;
- U+2028 LINE SEPARATOR or U+2029 PARAGRAPH SEPARATOR.

Other Unicode text, including emoji sequences joined with U+200D ZERO
WIDTH JOINER and surrounding or repeated spaces, is kept as reported.

``UrlSource`` describes content available at an absolute http or https URL.
The URL is stored exactly as supplied, never normalized. Validation rejects:

- empty strings, whitespace and control characters anywhere;
- backslashes, which some parsers treat as slashes;
- a ``%`` that is not followed by two hexadecimal digits, such as ``%zz``,
  ``%4`` or a trailing ``%``;
- anything that does not start with ``http://`` or ``https://`` (the scheme
  is case-insensitive), so relative and scheme-relative URLs are rejected;
- an empty host part, such as ``http:///example.com``;
- user information, that is any ``@`` before the end of the host part,
  even with an empty user name;
- after the host, any of the ASCII characters ``"``, ``<``, ``>``, ``[``,
  ``]``, ``^``, `````, ``{``, ``|`` and ``}``, and a second ``#``. RFC 3986
  does not allow them there; they must be percent-encoded, for example
  ``%22`` for ``"``. The characters RFC 3986 does allow, such as
  ``'()*!~$&+,;=:@``, and non-ASCII characters (RFC 3987) are accepted;
- anything Pydantic's ``AnyHttpUrl`` parser rejects, such as an invalid
  internationalized domain name, an invalid IPv6 address or a port above
  65535;
- an invalid host, as described below.

A host must be one of:

- an IPv6 address in brackets, such as ``[fd00::1]``;
- an IPv4 address written as four decimal numbers without leading zeros,
  such as ``192.168.1.20``. Shorthand, hexadecimal, octal and single-number
  forms such as ``127.1``, ``0x7f.0.0.1``, ``010.0.0.1`` and
  ``2130706433`` are rejected, because parsers disagree about them;
- a domain name, written in Unicode, in its ASCII ``xn--`` form, or as a
  mix of both, in any letter case. Percent-encoding is not allowed in it.
  Domain names are validated with the ``idna`` package under the policy
  below.

``AnyHttpUrl`` follows the WHATWG URL standard. It normalizes URLs, for
example by lowercasing the host and adding a trailing slash, and it
silently repairs some malformed input. It is therefore used only as a
check, after the stricter checks on the original text above; its
normalized result is discarded. No length limit is applied to the URL.

Private, loopback and link-local addresses are accepted. Protection
against server-side request forgery belongs to ingestion, which must parse
the URL itself and check every address it connects to, including after
redirects. Validation never resolves host names or opens connections.

``retrieved_at`` accepts a timezone-aware ``datetime`` object, which keeps
its own time zone and is not converted to UTC, or a string in ISO 8601
extended format with a time-zone designator::

    YYYY-MM-DDThh:mm[:ss[.fraction]]Z
    YYYY-MM-DDThh:mm[:ss[.fraction]]+hh:mm   (or -hh:mm)

for example ``2024-05-01T12:00:00Z`` or ``2024-05-01T17:30:00+05:30``.
Fractions finer than a microsecond are truncated. Strings must start with
the ``YYYY-MM-DD`` calendar date and are then parsed by Pydantic, which
also tolerates a few RFC 3339 variants (a space or lowercase ``t`` as the
separator, a lowercase ``z``, a comma before the fraction and ``+hhmm``
offsets); these are not part of the documented format. Rejected: naive
datetimes and strings without a time-zone designator, Unix timestamps as
numbers or numeric strings, booleans, dates without a time, and the ISO
8601 basic (``20240501T120000Z``), week-date (``2024-W18-3``) and
ordinal-date (``2024-122``) formats.

IDNA policy for domain names
----------------------------
1. Mapping. The host is mapped with UTS #46 nontransitional processing
   (``idna.uts46_remap`` with STD3 rules), which lowercases letters.
   Nontransitional processing keeps U+00DF ß and U+03C2 ς, as IDNA2008
   does. Since Unicode 16 it is the only UTS #46 mode. STD3 rules limit
   ASCII to letters, digits, hyphens and dots, so underscores and other
   punctuation are rejected.
2. Only letter case may change. Letter case does not change which host a
   name refers to, so ``MÜNCHEN.de``, ``München.de`` and ``münchen.de``
   are all accepted and stored as written. Cherokee is handled by the same
   mapping, which, unlike other scripts, maps lowercase Cherokee letters to
   their uppercase forms. Any other change made by the mapping rejects the
   host. Such changes include full-width and other compatibility forms such
   as U+212A KELVIN SIGN, decomposed accents, alternative full stops such as
   U+3002, and invisible characters such as U+00AD SOFT HYPHEN or U+200B
   ZERO WIDTH SPACE. The check is that the host is in Unicode normalization
   form NFKC and has the same Unicode case folding as its mapping. It uses
   Python's ``unicodedata`` tables.
3. IDNA2008. The mapped name must be valid under IDNA2008 (RFC 5891 to
   5893), checked by ``idna.encode`` with ``strict=True``, so labels are
   separated by U+002E FULL STOP only. This rejects:

   - code points IDNA2008 disallows, including symbols and emoji such as
     ``☃.net``, and labels in an ``xn--`` form that decode to them;
   - ``xn--`` labels that are not the canonical Punycode encoding of a
     valid label;
   - hyphens at the start or end of a label, or in both the third and
     fourth positions (``ab--cd``, ``mü--x``), in ASCII and Unicode labels;
   - context-dependent characters (CONTEXTO and CONTEXTJ, RFC 5892
     appendix A) outside their allowed contexts. For example, U+00B7
     MIDDLE DOT is allowed only between two ``l``, and U+200C ZERO WIDTH
     NON-JOINER and U+200D ZERO WIDTH JOINER only where scripts such as
     Persian or Devanagari need them;
   - labels that break the bidirectional rule (RFC 5893);
   - empty labels, labels over 63 characters and names over 253
     characters in ASCII form, not counting one optional trailing dot.
4. Agreement. The ASCII form from ``idna`` must equal the host the WHATWG
   parser derives, so both parsers resolve the stored URL to the same
   host. A host that only one of them accepts is rejected, for example a
   Bidi domain name that the WHATWG parser's domain-wide bidirectional
   check rejects.

The library and Python carry their own Unicode versions; see
``idna.unicode_version`` and ``unicodedata.unidata_version``. Capital
letters added in Unicode versions newer than Python's tables are not
recognized as capitals, so their uppercase forms are rejected.

Media types
-----------
``media_type`` is the type established by ingestion, for example by
inspecting the content bytes. It is not a type declared by the client. It
is written in canonical form: lowercase ``type/subtype`` following the
restricted-name syntax of RFC 6838 section 4.2, without parameters such as
``charset``. Its top-level type must match the input kind: ``image`` for
images, ``video`` for videos, and ``application`` or ``text`` for
documents. Whether a particular format is supported is decided by
ingestion, not by contracts.

Video metadata
--------------
``frame_count``, ``duration_seconds`` and ``frame_rate`` are reported
independently and are not checked against one another. Variable-frame-rate
video has no single exact frame rate, and containers can report values
that disagree.
"""

import ipaddress
import re
import unicodedata
from datetime import datetime
from typing import Annotated, Any, ClassVar, Literal

import idna
from pydantic import (
    AnyHttpUrl,
    AwareDatetime,
    Field,
    StringConstraints,
    TypeAdapter,
    ValidationError,
    field_validator,
    model_validator,
)

from shapein3d.contracts._base import ContractModel, Identifier
from shapein3d.contracts.common import ImageSize
from shapein3d.contracts.units import MediaKind, MediaSourceKind

_FILENAME_SEPARATORS = (("/", "a slash"), ("\\", "a backslash"))
"""Path separators rejected in an original filename, with names for error messages."""

_FILENAME_FORBIDDEN_FORMATTING = frozenset(
    "\u061c\u200e\u200f\u202a\u202b\u202c\u202d\u202e\u2066\u2067\u2068\u2069"
    "\u2028\u2029"
)
"""Characters rejected in an original filename because they change how the
surrounding text is displayed: the twelve characters with the Unicode
Bidi_Control property (PropList.txt), such as U+202E RIGHT-TO-LEFT OVERRIDE,
and U+2028 LINE SEPARATOR and U+2029 PARAGRAPH SEPARATOR."""

_Filename = Annotated[str, StringConstraints(strict=True, min_length=1)]
"""A filename kept exactly as supplied: strict, not stripped, not empty."""

_URL_PREFIX = re.compile(r"(?i:https?)://")
"""Scheme and the two slashes that must start the original URL text."""

_URL_HOST_PART_END = re.compile(r"[/?#]")
"""Characters that end the host part (authority) of an http or https URL."""

_BAD_PERCENT_ESCAPE = re.compile(r"%(?![0-9A-Fa-f]{2})")
"""A percent sign that does not start a two-digit hexadecimal escape."""

_URL_INVALID_CHARACTERS = frozenset('"<>[]^`{|}')
"""ASCII characters RFC 3986 does not allow after the host, where brackets
are not part of an IPv6 address. Space and backslash are rejected separately."""

_HTTP_URL = TypeAdapter(AnyHttpUrl)
"""Parser used to check URLs. Its normalized result is never stored."""

_ISO_DATE_PREFIX = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
"""Start of an ISO 8601 extended-format calendar date, YYYY-MM-DD. Numeric
Unix timestamps and the basic, week-date and ordinal-date formats never match."""

_RESTRICTED_NAME = r"[a-z0-9][a-z0-9!#$&^_.+-]{0,126}"
"""Lowercase RFC 6838 restricted-name: a media type or subtype name."""

_MEDIA_TYPE = re.compile(rf"{_RESTRICTED_NAME}/{_RESTRICTED_NAME}")
"""Canonical media type: lowercase type/subtype without parameters."""

_Sha256 = Annotated[str, StringConstraints(strict=True, pattern=r"^[0-9a-f]{64}$")]
_PositiveInt = Annotated[int, Field(strict=True, gt=0)]
_PositiveFloat = Annotated[float, Field(strict=True, gt=0.0)]


def _is_control_character(character: str) -> bool:
    """Return whether character is a control character (Unicode category Cc)."""
    return unicodedata.category(character) == "Cc"


def _is_ipv4_address(text: str) -> bool:
    try:
        ipaddress.IPv4Address(text)
    except ValueError:
        return False
    return True


def _idna_error_code(error: idna.IDNAError) -> str:
    """Return the rule identifier of an idna error, such as ``hyphen_3_4``.

    idna documents ``code`` as a short, stable identifier; its message text
    may change between releases.
    """
    return str(getattr(error, "code", None) or "idna_error")


def _check_domain_name(host: str, parsed_host: str) -> None:
    """Raise ValueError unless host is a valid domain name under the IDNA policy.

    host is the original host text and parsed_host the WHATWG parser's ASCII
    form of it. See the module documentation for the policy.
    """
    try:
        # UTS #46 nontransitional mapping, the only mode since Unicode 16.
        # STD3 rules limit ASCII to letters, digits and hyphens.
        mapped = idna.uts46_remap(host, std3_rules=True)
    except idna.IDNAError as error:
        raise ValueError(
            f"url host is not a valid domain name ({_idna_error_code(error)}): {error}"
        ) from None
    # The mapping may only change letter case. Case folding is compared
    # rather than str.lower(), which would turn a Σ at the end of the host
    # into final ς. NFKC excludes compatibility characters, such as U+212A
    # KELVIN SIGN, whose case folding matches.
    if not unicodedata.is_normalized("NFKC", host) or host.casefold() != mapped.casefold():
        raise ValueError(
            "url host contains characters that IDNA mapping changes in ways "
            "other than letter case, such as full-width or other compatibility "
            "forms, decomposed accents, alternative full stops or invisible "
            f"characters; its IDNA mapping is {mapped!r}"
        )
    try:
        # IDNA2008 (RFC 5891 to 5893) validation of the mapped name. strict
        # splits labels at U+002E FULL STOP only.
        ascii_host = idna.encode(mapped, strict=True).decode("ascii")
    except idna.IDNAError as error:
        raise ValueError(
            "url host is not a valid domain name under IDNA2008 "
            f"({_idna_error_code(error)}): {error}"
        ) from None
    if ascii_host != parsed_host:
        raise ValueError(
            f"url host {host!r} is interpreted differently by IDNA2008 "
            f"({ascii_host!r}) and by the WHATWG URL parser ({parsed_host!r})"
        )


def _check_host(host: str, parsed_host: str) -> None:
    """Raise ValueError unless host, the original host text, has valid syntax.

    parsed_host is the WHATWG parser's ASCII serialization of the same host,
    in which internationalized labels are lowercase ``xn--`` labels.
    """
    if host.startswith("["):
        # An IPv6 literal. The WHATWG parser has already validated it.
        return
    if "%" in host:
        raise ValueError("url host must not contain percent-encoding")
    if _is_ipv4_address(parsed_host):
        if host != parsed_host:
            raise ValueError(
                "url IPv4 host must be written as four decimal numbers without "
                f"leading zeros, such as {parsed_host}"
            )
        return
    _check_domain_name(host, parsed_host)


def _check_http_url(url: str) -> None:
    """Raise ValueError unless url is an acceptable absolute http or https URL."""
    if not url:
        raise ValueError("url must not be empty")
    if any(c.isspace() or _is_control_character(c) for c in url):
        raise ValueError("url must not contain whitespace or control characters")
    if "\\" in url:
        raise ValueError("url must not contain backslashes")
    if _BAD_PERCENT_ESCAPE.search(url):
        raise ValueError(
            "url must not contain a '%' that is not followed by two hexadecimal digits"
        )
    prefix = _URL_PREFIX.match(url)
    if prefix is None:
        raise ValueError("url must be an absolute URL starting with http:// or https://")
    rest = url[prefix.end() :]
    end = _URL_HOST_PART_END.search(rest)
    host_part = rest if end is None else rest[: end.start()]
    if not host_part:
        raise ValueError("url must name a host directly after '://'")
    if "@" in host_part:
        raise ValueError(
            "url must not contain credentials or other user information before '@'"
        )
    after_host = "" if end is None else rest[end.start() :]
    invalid = next((c for c in after_host if c in _URL_INVALID_CHARACTERS), None)
    if invalid is not None:
        raise ValueError(
            f"url must not contain a raw {invalid!r} after the host; percent-encode "
            f"it as %{ord(invalid):02X}"
        )
    if after_host.count("#") > 1:
        raise ValueError(
            "url must not contain more than one '#'; percent-encode '#' inside "
            "the fragment as %23"
        )
    if host_part.startswith("["):
        closing = host_part.find("]")
        host = host_part if closing < 0 else host_part[: closing + 1]
    else:
        host = host_part.partition(":")[0]
    if not host:
        raise ValueError("url must name a host directly after '://'")
    try:
        parsed = _HTTP_URL.validate_python(url)
    except ValidationError as error:
        reason = error.errors()[0]["msg"]
        raise ValueError(f"url is not a valid http or https URL: {reason}") from None
    _check_host(host, parsed.host or "")


class UploadSource(ContractModel):
    """Media content sent directly to ShapeIn3D, for example as an uploaded file.

    ``original_filename`` is the name the client reported, stored exactly as
    reported. It is untrusted display text: it must never be used as a
    storage path, and it does not establish the media type.
    """

    kind: Literal[MediaSourceKind.UPLOAD] = Field(
        description="Source kind. Selects this source class."
    )
    original_filename: _Filename | None = Field(
        default=None,
        description=(
            "File name reported by the client, for display only, stored exactly "
            "as reported without trimming or normalization. Untrusted: never "
            "used as a storage path and does not establish the media type. Must "
            "not be blank or contain a slash, a backslash, a control character, "
            "a bidirectional formatting character such as U+202E, or U+2028 or "
            "U+2029."
        ),
    )

    @field_validator("original_filename")
    @classmethod
    def _check_filename(cls, value: str | None) -> str | None:
        if value is None:
            return value
        for character, name in _FILENAME_SEPARATORS:
            if character in value:
                raise ValueError(
                    f"original_filename must not contain {name}; it is a file "
                    "name, not a path"
                )
        control = next((c for c in value if _is_control_character(c)), None)
        if control is not None:
            raise ValueError(
                "original_filename must not contain control characters, found "
                f"U+{ord(control):04X}"
            )
        formatting = next((c for c in value if c in _FILENAME_FORBIDDEN_FORMATTING), None)
        if formatting is not None:
            raise ValueError(
                "original_filename must not contain bidirectional formatting "
                "characters or line and paragraph separators, found "
                f"U+{ord(formatting):04X} {unicodedata.name(formatting)}"
            )
        if not value.strip():
            raise ValueError("original_filename must not be blank")
        return value


class UrlSource(ContractModel):
    """Media content available at an absolute http or https URL.

    The URL is stored exactly as supplied, never normalized; see the module
    documentation for the validation rules. Contracts never fetch the URL,
    and private or loopback addresses are not rejected here: protection
    against server-side request forgery belongs to ingestion.
    """

    kind: Literal[MediaSourceKind.URL] = Field(
        description="Source kind. Selects this source class."
    )
    url: str = Field(
        strict=True,
        description=(
            "Absolute http or https URL of the content, stored exactly as "
            "supplied and never normalized. Must have a valid host and "
            "well-formed percent escapes, and must not contain user credentials, "
            "whitespace, control characters, backslashes, or characters that "
            "RFC 3986 requires to be percent-encoded, such as \", < and >. "
            "Private and loopback addresses are accepted here; ingestion must "
            "apply server-side request forgery protection before fetching."
        ),
    )
    retrieved_at: AwareDatetime | None = Field(
        default=None,
        description=(
            "When ingestion retrieved the content from url: a timezone-aware "
            "datetime, or an ISO 8601 extended-format date-time string with a "
            "time-zone designator, YYYY-MM-DDThh:mm[:ss[.fraction]] followed by "
            "Z or +hh:mm / -hh:mm, such as 2024-05-01T12:00:00Z. Naive times, "
            "Unix timestamps, booleans and the basic, week-date and ordinal-date "
            "formats are rejected. None when the content has not been retrieved "
            "or the time is unknown."
        ),
    )

    @field_validator("url")
    @classmethod
    def _check_url(cls, value: str) -> str:
        _check_http_url(value)
        return value

    @field_validator("retrieved_at", mode="before")
    @classmethod
    def _require_datetime_or_iso_string(cls, value: Any) -> Any:
        # Pydantic would otherwise read numbers and numeric strings as Unix
        # timestamps. Strings are parsed and checked for a time zone by
        # AwareDatetime after this validator.
        if value is None or isinstance(value, datetime):
            return value
        if isinstance(value, str) and _ISO_DATE_PREFIX.match(value):
            return value
        raise ValueError(
            "retrieved_at must be a timezone-aware datetime or an ISO 8601 "
            "extended-format date-time string with a time zone, such as "
            "'2024-05-01T12:00:00Z'; Unix timestamps, booleans and other values "
            "are not accepted"
        )


MediaSource = Annotated[UploadSource | UrlSource, Field(discriminator="kind")]
"""Where a media input's content came from. The ``kind`` field selects the class."""


class _MediaInputBase(ContractModel):
    """Fields and rules shared by every media input class.

    Each subclass handles exactly one MediaKind through its required
    ``kind`` field, which also selects the subclass when the MediaInput
    union is parsed. ``kind`` has no default, so it is always present in
    serialized output.

    ``allowed_media_type_families`` lists the top-level media types that
    ``media_type`` may use for the subclass. It is class-level data, not a
    field.
    """

    allowed_media_type_families: ClassVar[frozenset[str]] = frozenset()

    id: Identifier
    source: MediaSource = Field(description="Where the content came from.")
    media_type: Annotated[str, Field(strict=True)] | None = Field(
        default=None,
        description=(
            "Media type of the content as established by ingestion, for example "
            "by inspecting its bytes, not as declared by the client. Lowercase "
            "type/subtype without parameters, such as image/png. The type must "
            "match the input kind: image/* for images, video/* for videos, and "
            "application/* or text/* for documents. None when not established."
        ),
    )
    byte_size: _PositiveInt | None = Field(
        default=None,
        description="Size of the content in bytes, as established by ingestion.",
    )
    sha256: _Sha256 | None = Field(
        default=None,
        description=(
            "SHA-256 digest of the content bytes, computed by ingestion, as 64 "
            "lowercase hexadecimal characters."
        ),
    )

    @model_validator(mode="before")
    @classmethod
    def _reject_direct_construction(cls, data: Any) -> Any:
        if cls is _MediaInputBase:
            raise ValueError(
                "_MediaInputBase cannot be constructed directly; use a concrete "
                "media input class such as ImageInput, VideoInput or DocumentInput"
            )
        return data

    @field_validator("media_type")
    @classmethod
    def _check_media_type(cls, value: str | None) -> str | None:
        if value is None:
            return value
        if ";" in value:
            raise ValueError(
                "media_type must not include parameters such as charset; give "
                "only type/subtype"
            )
        if _MEDIA_TYPE.fullmatch(value) is None:
            if _MEDIA_TYPE.fullmatch(value.lower()) is not None:
                raise ValueError(f"media_type must be lowercase, got {value!r}")
            raise ValueError(
                f"media_type must be a type/subtype media type such as "
                f"'image/png', got {value!r}"
            )
        family = value.split("/", 1)[0]
        if family not in cls.allowed_media_type_families:
            expected = " or ".join(
                f"{name}/*" for name in sorted(cls.allowed_media_type_families)
            )
            raise ValueError(
                f"media_type {value!r} does not match {cls.__name__}; expected {expected}"
            )
        return value


class ImageInput(_MediaInputBase):
    """A still image, such as a photo or a scan."""

    allowed_media_type_families: ClassVar[frozenset[str]] = frozenset({"image"})

    kind: Literal[MediaKind.IMAGE] = Field(
        description="Media kind. Selects this input class."
    )
    image_size: ImageSize | None = Field(
        default=None,
        description=(
            "Size of the image in pixels after orientation metadata, such as "
            "EXIF orientation, is applied. SDK image coordinates refer to this "
            "orientation. None when not established."
        ),
    )


class VideoInput(_MediaInputBase):
    """A video recording, made of a sequence of frames.

    ``frame_count``, ``duration_seconds`` and ``frame_rate`` are not checked
    against one another, because variable-frame-rate video has no single
    exact rate and containers can report values that disagree.
    """

    allowed_media_type_families: ClassVar[frozenset[str]] = frozenset({"video"})

    kind: Literal[MediaKind.VIDEO] = Field(
        description="Media kind. Selects this input class."
    )
    frame_size: ImageSize | None = Field(
        default=None,
        description=(
            "Size of each frame in pixels after orientation metadata, such as a "
            "rotation flag, is applied. SDK image coordinates for frames refer "
            "to this orientation. None when not established."
        ),
    )
    frame_count: _PositiveInt | None = Field(
        default=None,
        description="Number of frames in the video. None when not established.",
    )
    duration_seconds: _PositiveFloat | None = Field(
        default=None,
        description="Duration of the video in seconds. None when not established.",
    )
    frame_rate: _PositiveFloat | None = Field(
        default=None,
        description=(
            "Nominal or average frame rate in frames per second. Not checked "
            "against frame_count and duration_seconds, because variable-frame-"
            "rate video has no single exact rate. None when not established."
        ),
    )


class DocumentInput(_MediaInputBase):
    """A document, such as a technical drawing or a datasheet.

    Documents have no image or video metadata. Their media type, when
    established, is application/*, for example application/pdf, or text/*,
    for example text/html or text/plain.
    """

    allowed_media_type_families: ClassVar[frozenset[str]] = frozenset(
        {"application", "text"}
    )

    kind: Literal[MediaKind.DOCUMENT] = Field(
        description="Media kind. Selects this input class."
    )


MediaInput = Annotated[
    ImageInput | VideoInput | DocumentInput,
    Field(discriminator="kind"),
]
"""A media input: an image, a video or a document. The ``kind`` field selects the class."""
