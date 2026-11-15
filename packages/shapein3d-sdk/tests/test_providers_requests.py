"""Tests for ProviderImage and DetectionRequest."""

import json
import unittest
from typing import Any

from pydantic import ValidationError as PydanticValidationError

from shapein3d.contracts import ContractModel
from shapein3d.providers import DetectionRequest, ProviderImage

SECRET_BYTES = b"\x89PNG-top-secret-pixels"


def error_locations(error: PydanticValidationError) -> list[tuple[Any, ...]]:
    return [item["loc"] for item in error.errors()]


class ProviderImageTests(unittest.TestCase):
    def test_a_valid_image(self) -> None:
        image = ProviderImage(data=SECRET_BYTES, width_px=640, height_px=480)
        self.assertEqual(image.data, SECRET_BYTES)
        self.assertEqual((image.width_px, image.height_px), (640, 480))
        self.assertIs(type(image.data), bytes)

    def test_it_is_a_frozen_contract(self) -> None:
        self.assertTrue(issubclass(ProviderImage, ContractModel))
        config = ProviderImage.model_config
        self.assertIs(config["frozen"], True)
        self.assertEqual(config["extra"], "forbid")
        self.assertEqual(config["revalidate_instances"], "always")

    def test_the_fields_are_exactly_data_width_and_height(self) -> None:
        self.assertEqual(list(ProviderImage.model_fields), ["data", "width_px", "height_px"])

    def test_empty_bytes_are_rejected(self) -> None:
        for value in (b"", bytearray()):
            with self.subTest(value=value):
                with self.assertRaises(PydanticValidationError) as ctx:
                    ProviderImage(data=value, width_px=1, height_px=1)
                self.assertEqual(error_locations(ctx.exception), [("data",)])

    def test_data_must_be_bytes_or_bytearray(self) -> None:
        for value in ("text", "", 5, 1.5, None, True, [1, 2], (1, 2), memoryview(b"x"), {"a": 1}):
            with self.subTest(value=type(value).__name__):
                with self.assertRaises(PydanticValidationError) as ctx:
                    ProviderImage(data=value, width_px=1, height_px=1)
                self.assertEqual(error_locations(ctx.exception), [("data",)])

    def test_data_is_required(self) -> None:
        with self.assertRaises(PydanticValidationError) as ctx:
            ProviderImage(width_px=1, height_px=1)  # type: ignore[call-arg]
        self.assertEqual(ctx.exception.errors()[0]["type"], "missing")

    def test_invalid_dimensions_are_rejected(self) -> None:
        for field in ("width_px", "height_px"):
            for value in (0, -1, -640, 1.5, 0.0, "640", None, [640]):
                with self.subTest(field=field, value=value):
                    options = {"width_px": 1, "height_px": 1, field: value}
                    with self.assertRaises(PydanticValidationError) as ctx:
                        ProviderImage(data=b"x", **options)
                    self.assertEqual(error_locations(ctx.exception), [(field,)])

    def test_float_dimensions_that_look_whole_are_rejected(self) -> None:
        for value in (640.0, 1.0):
            with self.subTest(value=value):
                with self.assertRaises(PydanticValidationError):
                    ProviderImage(data=b"x", width_px=value, height_px=1)

    def test_boolean_dimensions_are_rejected(self) -> None:
        for field in ("width_px", "height_px"):
            for value in (True, False):
                with self.subTest(field=field, value=value):
                    options = {"width_px": 5, "height_px": 5, field: value}
                    with self.assertRaises(PydanticValidationError):
                        ProviderImage(data=b"x", **options)

    def test_dimensions_are_required(self) -> None:
        for field in ("width_px", "height_px"):
            with self.subTest(field=field):
                options = {"width_px": 1, "height_px": 1}
                del options[field]
                with self.assertRaises(PydanticValidationError) as ctx:
                    ProviderImage(data=b"x", **options)
                self.assertEqual(ctx.exception.errors()[0]["type"], "missing")

    def test_a_mutable_input_is_copied_into_immutable_bytes(self) -> None:
        source = bytearray(b"abcdef")
        image = ProviderImage(data=source, width_px=2, height_px=3)
        source[0] = 0
        source.extend(b"more")
        self.assertIs(type(image.data), bytes)
        self.assertEqual(image.data, b"abcdef")

    def test_bytes_are_kept_as_given(self) -> None:
        data = bytes(range(256))
        self.assertEqual(ProviderImage(data=data, width_px=16, height_px=16).data, data)

    def test_unexpected_fields_are_rejected(self) -> None:
        names = ("media_id", "filename", "source_url", "path", "sha256", "exif", "metadata", "api_key", "mime_type")
        for name in names:
            with self.subTest(field=name):
                with self.assertRaises(PydanticValidationError) as ctx:
                    ProviderImage(data=b"x", width_px=1, height_px=1, **{name: "x"})
                self.assertEqual(ctx.exception.errors()[0]["type"], "extra_forbidden")

    def test_the_image_is_immutable(self) -> None:
        image = ProviderImage(data=b"abc", width_px=1, height_px=1)
        for name, value in (("data", b"zzz"), ("width_px", 2), ("height_px", 2)):
            with self.subTest(field=name):
                with self.assertRaises(PydanticValidationError):
                    setattr(image, name, value)
        self.assertEqual(image.data, b"abc")

    def test_equal_images_are_equal_and_hashable(self) -> None:
        first = ProviderImage(data=b"abc", width_px=1, height_px=2)
        second = ProviderImage(data=bytearray(b"abc"), width_px=1, height_px=2)
        self.assertEqual(first, second)
        self.assertEqual(hash(first), hash(second))
        self.assertNotEqual(first, ProviderImage(data=b"abd", width_px=1, height_px=2))

    def test_copies_that_skip_validation_are_caught_when_used_again(self) -> None:
        image = ProviderImage(data=b"abc", width_px=1, height_px=1)
        broken = image.model_copy(update={"width_px": 0})
        with self.assertRaises(PydanticValidationError):
            ProviderImage.model_validate(broken)

    # What must never leak

    def test_the_bytes_are_not_in_repr_or_str(self) -> None:
        image = ProviderImage(data=SECRET_BYTES, width_px=3, height_px=2)
        for text in (repr(image), str(image)):
            self.assertNotIn("secret", text)
            self.assertNotIn("PNG", text)
            self.assertIn("width_px=3", text)

    def test_the_bytes_are_not_in_serialized_output(self) -> None:
        image = ProviderImage(data=SECRET_BYTES, width_px=3, height_px=2)
        self.assertEqual(image.model_dump(), {"width_px": 3, "height_px": 2})
        self.assertEqual(image.model_dump(mode="json"), {"width_px": 3, "height_px": 2})
        self.assertEqual(json.loads(image.model_dump_json()), {"width_px": 3, "height_px": 2})

    def test_the_serialized_form_cannot_rebuild_an_image(self) -> None:
        image = ProviderImage(data=SECRET_BYTES, width_px=3, height_px=2)
        with self.assertRaises(PydanticValidationError) as ctx:
            ProviderImage.model_validate_json(image.model_dump_json())
        self.assertEqual(ctx.exception.errors()[0]["type"], "missing")

    def test_the_bytes_are_not_in_validation_error_text(self) -> None:
        with self.assertRaises(PydanticValidationError) as ctx:
            ProviderImage(data=SECRET_BYTES, width_px=0, height_px=1)
        text = str(ctx.exception)
        self.assertNotIn("secret", text)
        self.assertNotIn("PNG", text)
        for item in ctx.exception.errors(include_input=False):
            self.assertNotIn("input", item)
        with self.assertRaises(PydanticValidationError) as ctx:
            ProviderImage(data="secret-text", width_px=1, height_px=1)
        self.assertNotIn("secret-text", str(ctx.exception))

    def test_an_invalid_request_does_not_print_the_image_bytes(self) -> None:
        with self.assertRaises(PydanticValidationError) as ctx:
            DetectionRequest(image={"data": SECRET_BYTES, "width_px": 0, "height_px": 0}, task_text="")  # type: ignore[arg-type]
        for text in (str(ctx.exception), repr(ctx.exception)):
            self.assertNotIn("secret", text)
            self.assertNotIn("PNG", text)
        with self.assertRaises(PydanticValidationError) as ctx:
            DetectionRequest(image={"data": "secret-text", "width_px": 1, "height_px": 1}, task_text="x")  # type: ignore[arg-type]
        self.assertNotIn("secret-text", str(ctx.exception))

    def test_the_json_schema_describes_every_field_for_validation(self) -> None:
        schema = ProviderImage.model_json_schema(mode="validation")
        self.assertEqual(set(schema["properties"]), {"data", "width_px", "height_px"})
        self.assertIs(schema["additionalProperties"], False)
        for name, field in schema["properties"].items():
            self.assertTrue(field.get("description"), name)


class DetectionRequestTests(unittest.TestCase):
    def image(self) -> ProviderImage:
        return ProviderImage(data=SECRET_BYTES, width_px=640, height_px=480)

    def test_a_valid_request(self) -> None:
        request = DetectionRequest(image=self.image(), task_text="Find the brackets.")
        self.assertEqual(request.task_text, "Find the brackets.")
        self.assertEqual(request.image.width_px, 640)
        self.assertEqual(request.image.data, SECRET_BYTES)

    def test_the_fields_are_exactly_image_and_task_text(self) -> None:
        self.assertEqual(list(DetectionRequest.model_fields), ["image", "task_text"])

    def test_a_request_is_built_from_plain_data(self) -> None:
        request = DetectionRequest(image={"data": b"abc", "width_px": 2, "height_px": 2}, task_text="x")  # type: ignore[arg-type]
        self.assertIsInstance(request.image, ProviderImage)

    def test_task_text_is_required(self) -> None:
        with self.assertRaises(PydanticValidationError) as ctx:
            DetectionRequest(image=self.image())  # type: ignore[call-arg]
        self.assertEqual([(item["type"], item["loc"]) for item in ctx.exception.errors()], [("missing", ("task_text",))])

    def test_the_image_is_required(self) -> None:
        with self.assertRaises(PydanticValidationError) as ctx:
            DetectionRequest(task_text="x")  # type: ignore[call-arg]
        self.assertEqual([(item["type"], item["loc"]) for item in ctx.exception.errors()], [("missing", ("image",))])

    def test_empty_or_blank_task_text_is_rejected(self) -> None:
        for value in ("", " ", "   ", "\t\n"):
            with self.subTest(value=value):
                with self.assertRaises(PydanticValidationError) as ctx:
                    DetectionRequest(image=self.image(), task_text=value)
                self.assertEqual(error_locations(ctx.exception), [("task_text",)])

    def test_task_text_must_be_a_string(self) -> None:
        for value in (None, 5, 1.5, True, b"find", ["find"], {"text": "find"}):
            with self.subTest(value=repr(value)):
                with self.assertRaises(PydanticValidationError):
                    DetectionRequest(image=self.image(), task_text=value)

    def test_task_text_is_stored_without_surrounding_whitespace(self) -> None:
        request = DetectionRequest(image=self.image(), task_text="  Find\nthe brackets.\n")
        self.assertEqual(request.task_text, "Find\nthe brackets.")

    def test_the_image_must_be_a_provider_image(self) -> None:
        for value in (None, "image", b"bytes", 5, [1], {"data": b"x"}):
            with self.subTest(value=repr(value)):
                with self.assertRaises(PydanticValidationError):
                    DetectionRequest(image=value, task_text="x")

    def test_an_invalid_nested_image_is_rejected(self) -> None:
        with self.assertRaises(PydanticValidationError) as ctx:
            DetectionRequest(image={"data": b"", "width_px": 0, "height_px": 1}, task_text="x")  # type: ignore[arg-type]
        self.assertEqual({loc[:2] for loc in error_locations(ctx.exception)}, {("image", "data"), ("image", "width_px")})

    def test_secrets_and_unrelated_fields_are_rejected(self) -> None:
        names = (
            "api_key", "token", "credentials", "password", "headers", "config", "options",
            "media_id", "filename", "source_url", "path", "sha256", "metadata", "label_vocabulary",
            "max_detections", "model", "provider", "timeout",
        )
        for name in names:
            with self.subTest(field=name):
                with self.assertRaises(PydanticValidationError) as ctx:
                    DetectionRequest(image=self.image(), task_text="x", **{name: "x"})
                self.assertEqual(ctx.exception.errors()[0]["type"], "extra_forbidden")

    def test_the_request_is_immutable(self) -> None:
        request = DetectionRequest(image=self.image(), task_text="x")
        with self.assertRaises(PydanticValidationError):
            request.task_text = "y"  # type: ignore[misc]
        with self.assertRaises(PydanticValidationError):
            request.image = self.image()  # type: ignore[misc]

    def test_copies_that_skip_validation_are_caught_when_used_again(self) -> None:
        request = DetectionRequest(image=self.image(), task_text="x")
        broken = request.model_copy(update={"task_text": ""})
        with self.assertRaises(PydanticValidationError):
            DetectionRequest.model_validate(broken)

    def test_an_image_changed_without_validation_is_caught_in_a_request(self) -> None:
        broken = self.image().model_copy(update={"height_px": -1})
        with self.assertRaises(PydanticValidationError):
            DetectionRequest(image=broken, task_text="x")

    def test_the_request_never_shows_the_image_bytes(self) -> None:
        request = DetectionRequest(image=self.image(), task_text="Find the brackets.")
        self.assertNotIn("secret", repr(request))
        self.assertNotIn("PNG", repr(request))
        text = request.model_dump_json()
        self.assertNotIn("secret", text)
        self.assertEqual(
            json.loads(text), {"image": {"width_px": 640, "height_px": 480}, "task_text": "Find the brackets."}
        )

    def test_a_request_with_the_same_content_is_equal(self) -> None:
        self.assertEqual(
            DetectionRequest(image=self.image(), task_text="x"),
            DetectionRequest(image=self.image(), task_text="x"),
        )
        self.assertNotEqual(
            DetectionRequest(image=self.image(), task_text="x"),
            DetectionRequest(image=self.image(), task_text="y"),
        )

    def test_the_json_schema_forbids_extra_fields(self) -> None:
        schema = DetectionRequest.model_json_schema()
        self.assertIs(schema["additionalProperties"], False)
        self.assertEqual(set(schema["required"]), {"image", "task_text"})
        for name, field in schema["properties"].items():
            self.assertTrue(field.get("description") or "$ref" in field or "allOf" in field, name)


if __name__ == "__main__":
    unittest.main()
