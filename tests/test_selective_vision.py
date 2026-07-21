"""Regression tests for bounded rendering and criterion-level vision."""

import shutil
import subprocess
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from src.generate_png_views import DEFAULT_VIEWS, generate_png_views_blender
from src.models import CriterionSpec
from src.openai_verifier import verify_visual_criteria


class SelectiveVisionTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = (
            Path(__file__).resolve().parent.parent / ".test-tmp" / "selective-vision"
        )
        shutil.rmtree(self.root, ignore_errors=True)
        self.root.mkdir(parents=True)
        self.stl = self.root / "model.stl"
        self.stl.write_text("solid empty\nendsolid empty\n", encoding="ascii")

    def tearDown(self) -> None:
        shutil.rmtree(self.root, ignore_errors=True)

    def test_renderer_uses_four_default_views_and_timeout(self) -> None:
        def create_outputs(*args, **kwargs):
            self.script_text = Path(args[0][-1]).read_text(encoding="utf-8")
            for view in DEFAULT_VIEWS:
                (self.root / f"model_{view}.png").write_bytes(b"png")
            return subprocess.CompletedProcess(args[0], 0, "", "")

        with patch(
            "src.generate_png_views.subprocess.run", side_effect=create_outputs
        ) as run:
            result = generate_png_views_blender(
                self.stl, self.root, "model", image_size=256, timeout_seconds=17
            )
        self.assertEqual(
            sum(path is not None for path in result.model_dump().values()), 4
        )
        self.assertIsNone(result.back_left)
        self.assertEqual(run.call_args.kwargs["timeout"], 17)
        self.assertNotIn("CYCLES", self.script_text)
        self.assertIn("BLENDER_EEVEE_NEXT", self.script_text)

    def test_visual_review_sends_only_existing_images_once(self) -> None:
        iso = self.root / "model_iso.png"
        front = self.root / "model_front.png"
        iso.write_bytes(b"iso")
        front.write_bytes(b"front")
        parsed = Mock()
        parsed.assessments = [
            Mock(
                id="feature_handle",
                status="FAIL",
                evidence="No handle visible",
                confidence=0.9,
            )
        ]
        response = Mock()
        response.choices = [Mock()]
        response.choices[0].message.parsed = parsed
        response.usage.prompt_tokens = 100
        response.usage.completion_tokens = 20
        client = Mock()
        client.beta.chat.completions.parse.return_value = response
        from src.generate_png_views import PNGPaths

        with patch("src.openai_verifier.openai.OpenAI", return_value=client):
            results, metrics = verify_visual_criteria(
                PNGPaths(iso=iso, front=front),
                [
                    CriterionSpec(
                        id="feature_handle",
                        description="required feature: handle",
                        kind="feature",
                        expected=True,
                    )
                ],
                model="test-model",
            )
        self.assertEqual(results[0].status, "FAIL")
        self.assertEqual(metrics["image_count"], 2)
        self.assertEqual(metrics["api_calls"], 1)
        call = client.beta.chat.completions.parse.call_args.kwargs
        image_items = [
            item
            for item in call["messages"][0]["content"]
            if item["type"] == "image_url"
        ]
        self.assertEqual(len(image_items), 2)
        self.assertTrue(
            all(item["image_url"]["detail"] == "low" for item in image_items)
        )


if __name__ == "__main__":
    unittest.main()
