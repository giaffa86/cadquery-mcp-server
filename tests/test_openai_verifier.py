"""Tests for OpenAI-based CAD image verification."""

import base64
import logging
import shutil
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from src.generate_png_views import PNGPaths
from src.openai_verifier import encode_image_to_base64, verify_cad_with_vllm

logging.disable(logging.CRITICAL)
PROJECT_ROOT = Path(__file__).resolve().parent.parent
TEST_TMP_ROOT = PROJECT_ROOT / ".test-tmp"


PNG_BYTES = (
    b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01"
    b"\x00\x00\x00\x01\x08\x06\x00\x00\x00\x1f\x15\xc4\x89"
    b"\x00\x00\x00\rIDATx\x9cc\x00\x01\x00\x00\x05\x00\x01"
    b"\r\n-\xdb\x00\x00\x00\x00IEND\xaeB`\x82"
)


def tearDownModule() -> None:
    shutil.rmtree(TEST_TMP_ROOT, ignore_errors=True)


class OpenAIVerifierTests(unittest.TestCase):
    def setUp(self) -> None:
        TEST_TMP_ROOT.mkdir(exist_ok=True)
        test_name = self.id().rsplit(".", 1)[-1]
        self.temp_dir = TEST_TMP_ROOT / f"cadquery-openai-{test_name}"
        shutil.rmtree(self.temp_dir, ignore_errors=True)
        self.temp_dir.mkdir(parents=True)

    def tearDown(self) -> None:
        shutil.rmtree(self.temp_dir, ignore_errors=True)

    def make_png_paths(self) -> PNGPaths:
        paths = {}
        for view in ("front", "right", "top", "iso", "back_left", "bottom_right"):
            path = self.temp_dir / f"{view}.png"
            path.write_bytes(PNG_BYTES)
            paths[view] = path
        return PNGPaths(**paths)

    def test_image_encoding_returns_base64_png_data(self) -> None:
        image_path = self.temp_dir / "image.png"
        image_path.write_bytes(PNG_BYTES)

        encoded = encode_image_to_base64(image_path)

        self.assertEqual(base64.b64decode(encoded), PNG_BYTES)

    def test_verify_cad_with_vllm_calls_openai_with_structured_output(self) -> None:
        mock_response = Mock()
        mock_response.choices = [Mock()]
        mock_response.choices[0].message.parsed.result = "PASS"
        mock_response.choices[
            0
        ].message.parsed.analysis = "The rendered views match the requested dimensions."

        mock_client = Mock()
        mock_client.beta.chat.completions.parse.return_value = mock_response

        with patch("src.openai_verifier.openai.OpenAI", return_value=mock_client):
            result = verify_cad_with_vllm(
                self.make_png_paths(), "rectangular box, 10x20x30 mm"
            )

        self.assertEqual(result.status, "PASS")
        self.assertEqual(
            result.reasoning, "The rendered views match the requested dimensions."
        )
        self.assertEqual(result.criteria, "rectangular box, 10x20x30 mm")

        mock_client.beta.chat.completions.parse.assert_called_once()
        call_kwargs = mock_client.beta.chat.completions.parse.call_args.kwargs
        self.assertEqual(call_kwargs["model"], "o4-mini")
        self.assertEqual(len(call_kwargs["messages"]), 1)
        self.assertEqual(
            call_kwargs["response_format"].__name__, "StructuredVerificationResult"
        )

    def test_verify_cad_with_vllm_sends_existing_views_as_images(self) -> None:
        png_paths = self.make_png_paths()

        mock_response = Mock()
        mock_response.choices = [Mock()]
        mock_response.choices[0].message.parsed.result = "FAIL"
        mock_response.choices[0].message.parsed.analysis = "Missing handle."

        mock_client = Mock()
        mock_client.beta.chat.completions.parse.return_value = mock_response

        with patch("src.openai_verifier.openai.OpenAI", return_value=mock_client):
            verify_cad_with_vllm(png_paths, "coffee mug with handle")

        content = mock_client.beta.chat.completions.parse.call_args.kwargs["messages"][
            0
        ]["content"]
        image_items = [item for item in content if item["type"] == "image_url"]
        view_labels = [
            item["text"].removeprefix("View: ")
            for item in content
            if item["type"] == "text" and item["text"].startswith("View: ")
        ]

        self.assertEqual(len(image_items), 6)
        self.assertEqual(
            view_labels, ["front", "right", "top", "iso", "back_left", "bottom_right"]
        )
        self.assertTrue(
            all(
                item["image_url"]["url"].startswith("data:image/png;base64,")
                for item in image_items
            )
        )


if __name__ == "__main__":
    unittest.main()
