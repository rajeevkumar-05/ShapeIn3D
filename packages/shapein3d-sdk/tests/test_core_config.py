import dataclasses
import unittest
from pathlib import Path

from shapein3d.core import ConfigurationError, ShapeIn3DConfig, ShapeIn3DError


class DefaultConfigTests(unittest.TestCase):
    def test_defaults(self) -> None:
        config = ShapeIn3DConfig()
        self.assertEqual(config.app_name, "ShapeIn3D")
        self.assertEqual(config.environment, "development")
        self.assertIs(config.debug, False)
        self.assertIsNone(config.storage_dir)

    def test_config_is_immutable(self) -> None:
        config = ShapeIn3DConfig()
        with self.assertRaises(dataclasses.FrozenInstanceError):
            config.debug = True  # type: ignore[misc]


class CustomConfigTests(unittest.TestCase):
    def test_valid_custom_values(self) -> None:
        config = ShapeIn3DConfig(
            app_name="PartScout",
            environment="production",
            debug=True,
            storage_dir=Path("data") / "models",
        )
        self.assertEqual(config.app_name, "PartScout")
        self.assertEqual(config.environment, "production")
        self.assertIs(config.debug, True)
        self.assertEqual(config.storage_dir, Path("data") / "models")

    def test_storage_dir_string_is_converted_to_path(self) -> None:
        config = ShapeIn3DConfig(storage_dir="data/models")  # type: ignore[arg-type]
        self.assertIsInstance(config.storage_dir, Path)
        self.assertEqual(config.storage_dir, Path("data/models"))

    def test_replace_creates_validated_copy(self) -> None:
        config = ShapeIn3DConfig()
        updated = dataclasses.replace(config, debug=True)
        self.assertIs(updated.debug, True)
        self.assertIs(config.debug, False)


class InvalidConfigTests(unittest.TestCase):
    INVALID_VALUES = [
        {"app_name": ""},
        {"app_name": "   "},
        {"app_name": 123},
        {"environment": ""},
        {"environment": None},
        {"debug": "true"},
        {"debug": 1},
        {"storage_dir": ""},
        {"storage_dir": "  "},
        {"storage_dir": 42},
    ]

    def test_invalid_values_raise_configuration_error(self) -> None:
        for kwargs in self.INVALID_VALUES:
            with self.subTest(**kwargs):
                with self.assertRaises(ConfigurationError):
                    ShapeIn3DConfig(**kwargs)

    def test_configuration_error_is_an_sdk_error(self) -> None:
        with self.assertRaises(ShapeIn3DError):
            ShapeIn3DConfig(app_name="")

    def test_wrong_storage_dir_type_chains_original_error(self) -> None:
        with self.assertRaises(ConfigurationError) as ctx:
            ShapeIn3DConfig(storage_dir=42)  # type: ignore[arg-type]
        self.assertIsInstance(ctx.exception.__cause__, TypeError)

    def test_replace_with_invalid_value_raises(self) -> None:
        with self.assertRaises(ConfigurationError):
            dataclasses.replace(ShapeIn3DConfig(), environment="")


if __name__ == "__main__":
    unittest.main()
