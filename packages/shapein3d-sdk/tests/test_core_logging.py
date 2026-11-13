import logging
import subprocess
import sys
import unittest

from shapein3d.core import SDK_LOGGER_NAME, ValidationError, get_logger


class GetLoggerTests(unittest.TestCase):
    def test_default_returns_sdk_logger(self) -> None:
        logger = get_logger()
        self.assertIsInstance(logger, logging.Logger)
        self.assertEqual(logger.name, SDK_LOGGER_NAME)

    def test_short_name_is_placed_under_sdk_logger(self) -> None:
        self.assertEqual(get_logger("geometry").name, "shapein3d.geometry")

    def test_full_module_name_is_used_unchanged(self) -> None:
        name = "shapein3d.geometry.mesh"
        self.assertEqual(get_logger(name).name, name)

    def test_same_name_returns_same_logger(self) -> None:
        self.assertIs(get_logger("workflows"), get_logger("workflows"))
        self.assertIs(get_logger(), get_logger(SDK_LOGGER_NAME))

    def test_invalid_name_is_rejected(self) -> None:
        for name in ("", "   ", 123):
            with self.subTest(name=repr(name)):
                with self.assertRaises(ValidationError):
                    get_logger(name)  # type: ignore[arg-type]

    def test_records_propagate_to_application_handlers(self) -> None:
        logger = get_logger("tests")
        with self.assertLogs(SDK_LOGGER_NAME, level="INFO") as captured:
            logger.info("hello")
        self.assertEqual(captured.records[0].getMessage(), "hello")
        self.assertEqual(captured.records[0].name, "shapein3d.tests")


class HandlerTests(unittest.TestCase):
    def test_sdk_logger_has_exactly_one_null_handler(self) -> None:
        handlers = get_logger().handlers
        self.assertEqual(len(handlers), 1)
        self.assertIsInstance(handlers[0], logging.NullHandler)

    def test_repeated_retrieval_does_not_add_handlers(self) -> None:
        sdk_before = list(get_logger().handlers)
        child_before = list(get_logger("repeat").handlers)
        for _ in range(5):
            get_logger()
            get_logger("repeat")
        self.assertEqual(get_logger().handlers, sdk_before)
        self.assertEqual(get_logger("repeat").handlers, child_before)
        self.assertEqual(child_before, [])

    def test_sdk_does_not_set_level_or_disable_propagation(self) -> None:
        logger = get_logger()
        self.assertEqual(logger.level, logging.NOTSET)
        self.assertTrue(logger.propagate)


class RootLoggerTests(unittest.TestCase):
    def test_get_logger_leaves_root_logger_unchanged(self) -> None:
        root = logging.getLogger()
        handlers_before = list(root.handlers)
        level_before = root.level
        get_logger()
        get_logger("root-check")
        self.assertEqual(root.handlers, handlers_before)
        self.assertEqual(root.level, level_before)

    def test_import_leaves_root_logger_unchanged(self) -> None:
        # A fresh interpreter shows the effect of importing the SDK itself.
        script = (
            "import logging\n"
            "root = logging.getLogger()\n"
            "before = (list(root.handlers), root.level)\n"
            "import shapein3d.core\n"
            "shapein3d.core.get_logger('x')\n"
            "assert (list(root.handlers), root.level) == before\n"
        )
        result = subprocess.run(
            [sys.executable, "-c", script],
            capture_output=True,
            text=True,
            timeout=60,
        )
        self.assertEqual(result.returncode, 0, result.stderr)


if __name__ == "__main__":
    unittest.main()
