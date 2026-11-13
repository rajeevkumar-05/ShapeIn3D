import pickle
import unittest

from shapein3d.core import (
    ConfigurationError,
    ExportError,
    GeometryError,
    ProviderError,
    ShapeIn3DError,
    ValidationError,
)

SDK_ERRORS = (
    ConfigurationError,
    ValidationError,
    ProviderError,
    GeometryError,
    ExportError,
)


class ExceptionHierarchyTests(unittest.TestCase):
    def test_base_is_a_standard_exception(self) -> None:
        self.assertTrue(issubclass(ShapeIn3DError, Exception))

    def test_every_error_inherits_from_base(self) -> None:
        for error_type in SDK_ERRORS:
            with self.subTest(error=error_type.__name__):
                self.assertTrue(issubclass(error_type, ShapeIn3DError))

    def test_base_catches_every_error(self) -> None:
        for error_type in SDK_ERRORS:
            with self.subTest(error=error_type.__name__):
                with self.assertRaises(ShapeIn3DError):
                    raise error_type("failed")

    def test_sibling_errors_do_not_catch_each_other(self) -> None:
        with self.assertRaises(GeometryError):
            try:
                raise GeometryError("bad mesh")
            except ExportError:
                self.fail("ExportError must not catch GeometryError")


class ExceptionBehaviorTests(unittest.TestCase):
    def test_message_and_args(self) -> None:
        error = ValidationError("width must be positive")
        self.assertEqual(str(error), "width must be positive")
        self.assertEqual(error.args, ("width must be positive",))

    def test_chaining_preserves_original_exception(self) -> None:
        original = OSError("connection reset")
        with self.assertRaises(ProviderError) as ctx:
            try:
                raise original
            except OSError as exc:
                raise ProviderError("provider request failed") from exc
        self.assertIs(ctx.exception.__cause__, original)

    def test_errors_can_be_pickled(self) -> None:
        for error_type in (ShapeIn3DError, *SDK_ERRORS):
            with self.subTest(error=error_type.__name__):
                restored = pickle.loads(pickle.dumps(error_type("message")))
                self.assertIs(type(restored), error_type)
                self.assertEqual(restored.args, ("message",))


if __name__ == "__main__":
    unittest.main()
