"""Tests for the CAD verification MCP server entry points."""

import asyncio
import logging
import shutil
import textwrap
import unittest
from pathlib import Path
from unittest.mock import patch

import server
from src.export_helper import ExportResult
from src.models import GeometryExecution, GeometryProperties

logging.disable(logging.CRITICAL)
PROJECT_ROOT = Path(__file__).resolve().parent.parent
TEST_TMP_ROOT = PROJECT_ROOT / ".test-tmp"


def tearDownModule() -> None:
    shutil.rmtree(TEST_TMP_ROOT, ignore_errors=True)


class ServerToolTests(unittest.TestCase):
    def setUp(self) -> None:
        TEST_TMP_ROOT.mkdir(exist_ok=True)
        test_name = self.id().rsplit(".", 1)[-1]
        self.temp_dir = TEST_TMP_ROOT / f"cadquery-mcp-{test_name}"
        shutil.rmtree(self.temp_dir, ignore_errors=True)
        self.temp_dir.mkdir(parents=True)

    def tearDown(self) -> None:
        shutil.rmtree(self.temp_dir, ignore_errors=True)

    def write_model(self, source: str, name: str = "model.py") -> Path:
        model_path = self.temp_dir / name
        model_path.write_text(textwrap.dedent(source).strip() + "\n", encoding="utf-8")
        return model_path

    def test_entry_point_and_mcp_output_schemas_are_concrete(self) -> None:
        self.assertTrue(callable(server.main))
        tools = {tool.name: tool for tool in asyncio.run(server.mcp.list_tools())}
        verify_schema = tools["verify_cad_query"].outputSchema
        self.assertIn("criterion_results", verify_schema["properties"])
        self.assertIn("timings", verify_schema["properties"])
        self.assertNotIn("additionalProperties", verify_schema)
        self.assertIn(
            "exported_files", tools["export_cad_query"].outputSchema["properties"]
        )

    def verify(self, file_path: Path | str, criteria: str) -> dict[str, str]:
        return asyncio.run(
            server.verify_cad_query(str(file_path), criteria)
        ).model_dump()

    def test_verify_reports_missing_file_as_error(self) -> None:
        result = self.verify(self.temp_dir / "missing.py", "simple box")

        self.assertEqual(result["status"], "ERROR")
        self.assertIn("Input file does not exist", result["reasoning"])
        self.assertEqual(result["criteria"], "simple box")

    def test_verify_rejects_non_python_files(self) -> None:
        model_path = self.write_model("not python", name="model.txt")

        result = self.verify(model_path, "simple box")

        self.assertEqual(result["status"], "ERROR")
        self.assertIn("File must be a Python", result["reasoning"])

    def test_verify_fast_geometry_passes_matching_box_dimensions(self) -> None:
        model_path = self.write_model(
            """
            result = object()
            show_object(result)
            """
        )

        with patch(
            "src.verify_helper.execute_geometry", return_value=self.geometry_execution()
        ):
            result = self.verify(model_path, "rectangular box, 10x20x30 mm")

        self.assertEqual(result["status"], "PASS")
        self.assertEqual(result["adherence_score"], 1.0)
        self.assertEqual(
            result["criterion_results"][0]["method"], "cadquery_bounding_box"
        )

    def test_verify_fast_geometry_fails_mismatched_box_dimensions(self) -> None:
        model_path = self.write_model(
            """
            result = object()
            show_object(result)
            """
        )

        with patch(
            "src.verify_helper.execute_geometry", return_value=self.geometry_execution()
        ):
            result = self.verify(model_path, "rectangular box, 10x20x31 mm")

        self.assertEqual(result["status"], "FAIL")
        self.assertEqual(result["adherence_score"], 0.0)
        self.assertEqual(result["failed_criteria"], ["bounding_box"])

    def test_verify_can_match_dimensions_independent_of_orientation(self) -> None:
        model_path = self.write_model(
            """
            result = object()
            show_object(result)
            """
        )

        with patch(
            "src.verify_helper.execute_geometry", return_value=self.geometry_execution()
        ):
            result = self.verify(model_path, "rectangular box, 30x10x20 mm")

        self.assertEqual(result["status"], "PASS")
        self.assertIn(
            "orientation independent", result["criterion_results"][0]["evidence"]
        )

    def geometry_execution(self) -> GeometryExecution:
        return GeometryExecution(
            success=True,
            geometry=GeometryProperties(
                bounding_box_mm=(10.0, 20.0, 30.0),
                volume_mm3=6000.0,
                area_mm2=2200.0,
                center_of_mass_mm=(0.0, 0.0, 0.0),
                solids=1,
                shells=1,
                faces=6,
                edges=12,
                vertices=8,
                valid=True,
                disconnected_bodies=False,
            ),
        )

    def test_unverified_hard_feature_never_becomes_pass(self) -> None:
        model_path = self.write_model("result = object()")
        with patch(
            "src.verify_helper.execute_geometry", return_value=self.geometry_execution()
        ):
            result = self.verify(model_path, "box 10x20x30 mm with a handle")
        self.assertEqual(result["status"], "INCONCLUSIVE")
        self.assertEqual(result["inconclusive_criteria"], ["feature_handle"])
        self.assertEqual(result["adherence_score"], 0.5)

    def test_contradictory_prompt_is_inconclusive_without_execution(self) -> None:
        model_path = self.write_model("result = object()")
        with patch("src.verify_helper.execute_geometry") as execute:
            result = self.verify(
                model_path, "simultaneously solid and hollow body 10x20x30 mm"
            )
        self.assertEqual(result["status"], "INCONCLUSIVE")
        self.assertTrue(result["normalized_prompt"]["contradictions"])
        execute.assert_not_called()

    def test_generate_cad_query_reports_model_load_failure(self) -> None:
        with (
            patch.object(server, "model", None),
            patch.object(server, "tokenizer", None),
            patch.object(server, "load_model", return_value=False),
        ):
            result = server.generate_cad_query("simple box", "10x10x10 mm").model_dump()

        self.assertEqual(result["status"], "ERROR")
        self.assertIn("Failed to load optional generation model", result["message"])
        self.assertIsNone(result["generated_code"])

    def test_export_cad_query_returns_export_result(self) -> None:
        export_result = ExportResult(
            status="SUCCESS",
            message="CAD model exported successfully.",
            source_file=str(self.temp_dir / "model.py"),
            output_dir=str(self.temp_dir / "exports"),
            exported_files={"stl": str(self.temp_dir / "exports" / "model.stl")},
            bounding_box_mm=(10.0, 20.0, 30.0),
        )

        with patch.object(server, "export_model", return_value=export_result):
            result = server.export_cad_query(
                str(self.temp_dir / "model.py"),
                output_dir=str(self.temp_dir / "exports"),
                formats="stl",
            ).model_dump()

        self.assertEqual(result["status"], "SUCCESS")
        self.assertEqual(
            result["exported_files"]["stl"],
            str(self.temp_dir / "exports" / "model.stl"),
        )
        self.assertEqual(result["bounding_box_mm"], (10.0, 20.0, 30.0))


if __name__ == "__main__":
    unittest.main()
