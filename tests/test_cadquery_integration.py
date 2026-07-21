"""Opt-in integration tests for the real CadQuery execution path."""

import json
import os
import shutil
import subprocess
import sys
import textwrap
import unittest
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
TEST_TMP_ROOT = PROJECT_ROOT / ".test-tmp"
RUN_ENV_VAR = "CADQUERY_MCP_RUN_INTEGRATION"
WINDOWS_ACCESS_VIOLATION = 0xC0000005


def tearDownModule() -> None:
    shutil.rmtree(TEST_TMP_ROOT, ignore_errors=True)


def subprocess_failure_message(result: subprocess.CompletedProcess[str]) -> str:
    unsigned_returncode = result.returncode & 0xFFFFFFFF
    message = (
        "Real CadQuery verification subprocess failed.\n"
        f"returncode: {result.returncode} (0x{unsigned_returncode:08X})\n"
        f"stdout:\n{result.stdout}\n"
        f"stderr:\n{result.stderr}"
    )

    if unsigned_returncode == WINDOWS_ACCESS_VIOLATION:
        message += (
            "\nThe child process exited with a Windows access violation. If stdout "
            "contains a PASS result, CadQuery verification completed and the native "
            "CadQuery/OpenCascade stack likely crashed during interpreter shutdown."
        )

    return message


@unittest.skipUnless(
    os.getenv(RUN_ENV_VAR) == "1",
    f"set {RUN_ENV_VAR}=1 to run real CadQuery integration tests",
)
class CadQueryIntegrationTests(unittest.TestCase):
    def setUp(self) -> None:
        TEST_TMP_ROOT.mkdir(exist_ok=True)
        self.temp_dir = TEST_TMP_ROOT / "cadquery-integration-fast-geometry"
        shutil.rmtree(self.temp_dir, ignore_errors=True)
        self.temp_dir.mkdir(parents=True)

    def tearDown(self) -> None:
        shutil.rmtree(self.temp_dir, ignore_errors=True)

    def test_real_cadquery_fast_geometry_verification(self) -> None:
        model_path = self.temp_dir / "box.py"
        model_path.write_text(
            textwrap.dedent(
                """
                import cadquery as cq

                result = cq.Workplane("XY").box(10, 20, 30)
                show_object(result)
                """
            ).strip()
            + "\n",
            encoding="utf-8",
        )

        child_code = textwrap.dedent(
            """
            import asyncio
            import ctypes
            import json
            import logging
            import sys

            if sys.platform == "win32":
                error_mode = 0x0001 | 0x0002 | 0x8000
                ctypes.windll.kernel32.SetErrorMode(error_mode)

            logging.disable(logging.CRITICAL)

            from src.verify_helper import verify_model

            async def main():
                result = await verify_model(
                    sys.argv[1], "rectangular box, 10x20x30 mm"
                )
                print(json.dumps(result.model_dump(), sort_keys=True))

            asyncio.run(main())
            """
        )

        env = os.environ.copy()
        env["PYTHONIOENCODING"] = "utf-8"
        env["PYTHONUTF8"] = "1"

        result = subprocess.run(
            [sys.executable, "-c", child_code, str(model_path)],
            cwd=PROJECT_ROOT,
            env=env,
            capture_output=True,
            text=True,
            timeout=30,
        )

        self.assertEqual(
            result.returncode,
            0,
            subprocess_failure_message(result),
        )

        verification = json.loads(result.stdout.strip().splitlines()[-1])
        self.assertEqual(verification["status"], "PASS")
        self.assertIn("deterministic evidence", verification["reasoning"])
        self.assertEqual(
            verification["criterion_results"][0]["method"],
            "cadquery_bounding_box",
        )
        self.assertEqual(verification["criteria"], "rectangular box, 10x20x30 mm")

    def test_real_isolated_geometry_worker_and_cache(self) -> None:
        from src.config import Settings
        from src.geometry_executor import execute_geometry

        model_path = self.temp_dir / "isolated_box.py"
        model_path.write_text(
            "import cadquery as cq\nresult = cq.Workplane('XY').box(10, 20, 30)\n",
            encoding="utf-8",
        )
        settings = Settings(
            execution_timeout_seconds=30,
            render_timeout_seconds=60,
            render_resolution=256,
            render_engine="BLENDER_EEVEE_NEXT",
            blender_executable="blender",
            openai_model="o4-mini",
            vision_mode="off",
            cache_dir=self.temp_dir / "cache",
        )

        cold = execute_geometry(model_path, settings)
        warm = execute_geometry(model_path, settings)

        self.assertTrue(cold.success, cold.model_dump())
        self.assertEqual(cold.geometry.bounding_box_mm, (10.0, 20.0, 30.0))
        self.assertAlmostEqual(cold.geometry.volume_mm3, 6000.0, places=3)
        self.assertTrue(cold.geometry.valid)
        self.assertEqual(cold.geometry.solids, 1)
        self.assertTrue(Path(cold.artifacts["step"]).exists())
        self.assertFalse(cold.cache_used)
        self.assertTrue(warm.cache_used)
        self.assertEqual(warm.timings.compilation_ms, 0.0)
        self.assertEqual(warm.timings.export_ms, 0.0)
        self.assertEqual(warm.timings.geometry_analysis_ms, 0.0)


if __name__ == "__main__":
    unittest.main()
