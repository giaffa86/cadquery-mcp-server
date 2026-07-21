"""Regression tests for prompt normalization and level-1 validation."""

import shutil
import unittest
from pathlib import Path

from src.prompt_normalizer import normalize_prompt
from src.static_validation import validate_script


class PromptNormalizerTests(unittest.TestCase):
    def test_normalizes_centimeters_and_tolerance_to_millimeters(self) -> None:
        result = normalize_prompt("box 1x2x3 cm, tolerance ±0.02 cm")
        criterion = result.criteria[0]
        self.assertEqual(criterion.expected, (10.0, 20.0, 30.0))
        self.assertAlmostEqual(criterion.tolerance_mm, 0.2)

    def test_does_not_invent_units(self) -> None:
        result = normalize_prompt("box 10x20x30")
        self.assertEqual(result.criteria, [])
        self.assertIn("without an explicit unit", result.ambiguities[0])

    def test_marks_visual_only_feature_as_unverified(self) -> None:
        result = normalize_prompt("box 10x20x30 mm with a handle")
        self.assertEqual(
            [item.kind for item in result.criteria], ["bounding_box", "feature"]
        )
        self.assertFalse(result.criteria[1].automatically_verifiable)


class StaticValidationTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = (
            Path(__file__).resolve().parent.parent
            / ".test-tmp"
            / self.id().rsplit(".", 1)[-1]
        )
        shutil.rmtree(self.temp_dir, ignore_errors=True)
        self.temp_dir.mkdir(parents=True)

    def tearDown(self) -> None:
        shutil.rmtree(self.temp_dir, ignore_errors=True)

    def validate(self, source: str):
        path = self.temp_dir / "model.py"
        path.write_text(source, encoding="utf-8")
        return validate_script(path)

    def test_accepts_normal_cadquery_script(self) -> None:
        result = self.validate(
            "import cadquery as cq\nresult = cq.Workplane('XY').box(1, 2, 3)\n"
        )
        self.assertTrue(result.valid)

    def test_rejects_syntax_error_before_execution(self) -> None:
        result = self.validate("result = (\n")
        self.assertFalse(result.valid)
        self.assertIn("syntax", result.errors[0].lower())

    def test_rejects_dangerous_import_and_call(self) -> None:
        result = self.validate("import os\nresult = os.system('whoami')\n")
        self.assertFalse(result.valid)
        self.assertTrue(
            any("Import is not allowed" in error for error in result.errors)
        )
        self.assertTrue(any("forbidden module" in error for error in result.errors))

    def test_requires_result_object(self) -> None:
        result = self.validate("import cadquery as cq\nx = cq.Workplane('XY')\n")
        self.assertFalse(result.valid)
        self.assertTrue(any("result" in error for error in result.errors))


if __name__ == "__main__":
    unittest.main()
