"""Tests for generic CadQuery export helpers."""

import json
import shutil
import subprocess
import textwrap
import unittest
from pathlib import Path
from unittest.mock import patch

from src import export_helper
from src.generate_png_views import PNGPaths

PROJECT_ROOT = Path(__file__).resolve().parent.parent
TEST_TMP_ROOT = PROJECT_ROOT / ".test-tmp"


def tearDownModule() -> None:
    shutil.rmtree(TEST_TMP_ROOT, ignore_errors=True)


class ExportHelperTests(unittest.TestCase):
    def setUp(self) -> None:
        TEST_TMP_ROOT.mkdir(exist_ok=True)
        test_name = self.id().rsplit(".", 1)[-1]
        self.temp_dir = TEST_TMP_ROOT / f"cadquery-export-{test_name}"
        shutil.rmtree(self.temp_dir, ignore_errors=True)
        self.temp_dir.mkdir(parents=True)

    def tearDown(self) -> None:
        shutil.rmtree(self.temp_dir, ignore_errors=True)

    def write_model(self, source: str, name: str = "model.py") -> Path:
        model_path = self.temp_dir / name
        model_path.write_text(textwrap.dedent(source).strip() + "\n", encoding="utf-8")
        return model_path

    def completed_export(
        self, exported_files: dict[str, str]
    ) -> subprocess.CompletedProcess[str]:
        payload = {
            "bounding_box_mm": [58.0, 62.0, 10.0],
            "exported_files": exported_files,
        }
        return subprocess.CompletedProcess(
            args=[],
            returncode=0,
            stdout=f"debug line\n{json.dumps(payload)}\n",
            stderr="",
        )

    def test_export_model_rejects_missing_file(self) -> None:
        result = export_helper.export_model(str(self.temp_dir / "missing.py"))

        self.assertEqual(result.status, "ERROR")
        self.assertIn("Input file does not exist", result.message)

    def test_export_model_rejects_unsupported_format(self) -> None:
        model_path = self.write_model(
            """
            result = object()
            show_object(result)
            """
        )

        with patch("src.export_helper.subprocess.run") as subprocess_run:
            result = export_helper.export_model(str(model_path), formats="obj")

        self.assertEqual(result.status, "ERROR")
        self.assertIn("Unsupported export format", result.message)
        subprocess_run.assert_not_called()

    def test_export_model_returns_subprocess_outputs(self) -> None:
        model_path = self.write_model(
            """
            result = object()
            show_object(result)
            """
        )
        output_dir = self.temp_dir / "out"
        stl_path = output_dir / "model.stl"
        step_path = output_dir / "model.step"

        with patch(
            "src.export_helper.subprocess.run",
            return_value=self.completed_export(
                {
                    "stl": str(stl_path),
                    "step": str(step_path),
                }
            ),
        ) as subprocess_run:
            result = export_helper.export_model(
                str(model_path),
                output_dir=str(output_dir),
                formats="stl,step",
            )

        self.assertEqual(result.status, "SUCCESS")
        self.assertEqual(result.bounding_box_mm, (58.0, 62.0, 10.0))
        self.assertEqual(result.exported_files["stl"], str(stl_path))
        self.assertEqual(result.exported_files["step"], str(step_path))
        command = subprocess_run.call_args.args[0]
        self.assertEqual(command[-1], "stl,step")

    def test_export_model_adds_stl_when_preview_is_requested(self) -> None:
        model_path = self.write_model(
            """
            result = object()
            show_object(result)
            """
        )
        output_dir = self.temp_dir / "out"
        stl_path = output_dir / "model.stl"
        step_path = output_dir / "model.step"
        preview_dir = output_dir / "preview"
        preview_paths = PNGPaths(
            front=preview_dir / "model_front.png",
            right=preview_dir / "model_right.png",
            top=preview_dir / "model_top.png",
            iso=preview_dir / "model_iso.png",
            back_left=preview_dir / "model_back_left.png",
            bottom_right=preview_dir / "model_bottom_right.png",
        )

        with (
            patch(
                "src.export_helper.subprocess.run",
                return_value=self.completed_export(
                    {
                        "step": str(step_path),
                        "stl": str(stl_path),
                    }
                ),
            ) as subprocess_run,
            patch(
                "src.export_helper.generate_png_views_blender",
                return_value=preview_paths,
            ) as render_previews,
        ):
            result = export_helper.export_model(
                str(model_path),
                output_dir=str(output_dir),
                formats="step",
                generate_preview=True,
            )

        self.assertEqual(result.status, "SUCCESS")
        self.assertEqual(subprocess_run.call_args.args[0][-1], "step,stl")
        render_previews.assert_called_once()
        self.assertEqual(
            result.preview_files["iso"], str((preview_dir / "model_iso.png").resolve())
        )


if __name__ == "__main__":
    unittest.main()
