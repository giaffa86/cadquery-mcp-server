"""Tests for isolated geometry execution and criteria-independent caching."""

import shutil
import unittest
from pathlib import Path
from unittest.mock import patch

from src.cache_keys import criteria_key, render_key, vision_key
from src.config import Settings
from src.geometry_executor import execute_geometry, geometry_cache_key
from src.prompt_normalizer import normalize_prompt


class GeometryExecutorTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = (
            Path(__file__).resolve().parent.parent
            / ".test-tmp"
            / "geometry-executor-v2"
            / self.id().rsplit(".", 1)[-1]
        )
        shutil.rmtree(self.root, ignore_errors=True)
        self.root.mkdir(parents=True)

    def tearDown(self) -> None:
        shutil.rmtree(self.root, ignore_errors=True)

    def test_cache_key_changes_with_script_content(self) -> None:
        path = self.root / "model.py"
        path.write_text("result = 1", encoding="utf-8")
        first = geometry_cache_key(path)
        path.write_text("result = 2", encoding="utf-8")
        self.assertNotEqual(first, geometry_cache_key(path))

    def test_pipeline_layer_hashes_invalidate_independently(self) -> None:
        first_criteria = criteria_key(normalize_prompt("box 10x20x30 mm"))
        second_criteria = criteria_key(normalize_prompt("box 10x20x31 mm"))
        self.assertNotEqual(first_criteria, second_criteria)
        first_render = render_key("geometry", "EEVEE", 256, ("iso",))
        second_render = render_key("geometry", "EEVEE", 512, ("iso",))
        self.assertNotEqual(first_render, second_render)
        self.assertNotEqual(
            vision_key(first_render, first_criteria, "model-a"),
            vision_key(first_render, first_criteria, "model-b"),
        )

    def test_timeout_is_reported_without_raising(self) -> None:
        path = self.root / "model.py"
        path.write_text("result = 1", encoding="utf-8")
        settings = Settings(
            1,
            1,
            128,
            "BLENDER_EEVEE_NEXT",
            "blender",
            "test",
            "off",
            self.root / "cache",
        )
        process = unittest.mock.Mock()
        process.communicate.side_effect = [
            __import__("subprocess").TimeoutExpired(["python"], 1),
            ("partial", "timed out"),
        ]
        process.returncode = -9
        with patch("src.geometry_executor.subprocess.Popen", return_value=process):
            result = execute_geometry(path, settings)
        self.assertFalse(result.success)
        self.assertIn("timed out", result.error)
        process.kill.assert_called_once()


if __name__ == "__main__":
    unittest.main()
