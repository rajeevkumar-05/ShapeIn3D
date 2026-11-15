"""Provider-neutral request types.

A provider is asked one question: which objects are in this image, given this
task? ``DetectionRequest`` carries exactly what a provider needs to answer it
and nothing else.

What a provider receives
------------------------
``ProviderImage`` is the prepared image the model sees: its bytes and its size
in pixels. ``DetectionRequest`` pairs it with the task text. That is all.

A provider never receives the original media identifier, file name, source URL,
file path, media digest, EXIF or other source metadata, or any application or
database object. The request models have no field for them, and they reject
unknown fields, so they cannot be added by accident. The models also have no
field for credentials or provider settings. An adapter holds those itself,
outside the request.

The image bytes are kept out of everything that might be logged. ``repr``,
the text of a validation error and serialized output (``model_dump``,
``model_dump_json``) never contain them, so a request that is printed or logged
shows the image size and task text only. ``ValidationError.errors()`` still
lists each rejected input unless it is called with ``include_input=False``. A consequence is that a
``ProviderImage`` cannot be rebuilt from its serialized form: it is a value for
one call, not a storage format.

The SDK sets no upper limit on the image size or on the length of the task
text. Limits belong to the code that prepares the image and to the adapter
that talks to a particular provider.
"""

from typing import Annotated, Any

from pydantic import Field, StringConstraints, field_validator

from shapein3d.providers._base import _ProviderModel

_Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, strict=True)]
"""Text with surrounding whitespace removed, at least one character long."""


class ProviderImage(_ProviderModel):
    """The prepared image a provider's model is given.

    ``data`` is the encoded image exactly as the model should receive it. The
    SDK does not decode it, so it does not check that the bytes are an image or
    that they match the given size. The size is the image's size in pixels,
    which a provider may need to relate normalized coordinates to pixels.

    ``data`` accepts ``bytes`` or ``bytearray``. A ``bytearray`` is copied into
    immutable ``bytes``, so changing the original afterwards does not change
    the stored image. Text and other types are rejected rather than encoded.
    """

    data: bytes = Field(
        min_length=1,
        repr=False,
        exclude=True,
        description=(
            "The encoded image bytes, at least one byte. Never shown in repr, "
            "error text or serialized output."
        ),
    )
    width_px: int = Field(strict=True, gt=0, description="Image width in pixels.")
    height_px: int = Field(strict=True, gt=0, description="Image height in pixels.")

    @field_validator("data", mode="before")
    @classmethod
    def _require_bytes(cls, value: Any) -> Any:
        # bytes() copies a bytearray into immutable bytes. Pydantic would
        # otherwise encode text, so anything else is rejected here.
        if isinstance(value, bytes):
            return value
        if isinstance(value, bytearray):
            return bytes(value)
        raise ValueError("data must be bytes or bytearray")


class DetectionRequest(_ProviderModel):
    """One request to detect objects in one prepared image.

    ``task_text`` is the instruction for the model. The request has no other
    field: the closed label list and the detection limit of the analysis task
    are checked against the response by ``validate_detection_response``, and a
    caller that wants the model to know about them includes them in the text.
    """

    image: ProviderImage = Field(description="The prepared image the model is given.")
    task_text: _Text = Field(
        description=(
            "What the model is asked to do, at least one character. Must not "
            "contain secrets."
        )
    )
