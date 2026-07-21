"""OpenAI-based CAD verification using o3-mini model with structured outputs."""

import base64
import logging
import os
from pathlib import Path

import openai
from pydantic import BaseModel

from .generate_png_views import PNGPaths, VerificationResult
from .models import CriterionResult, CriterionSpec, CriterionStatus

logger = logging.getLogger(__name__)


class StructuredVerificationResult(BaseModel):
    """Simple structured output for CAD verification."""

    result: str  # "PASS" or "FAIL"
    analysis: str  # Detailed reasoning


class VisualCriterionAssessment(BaseModel):
    id: str
    status: str
    evidence: str
    confidence: float


class StructuredVisualReview(BaseModel):
    assessments: list[VisualCriterionAssessment]


def encode_image_to_base64(image_path: Path) -> str:
    """Convert PNG image to base64 string for OpenAI API."""
    with open(image_path, "rb") as image_file:
        return base64.b64encode(image_file.read()).decode("utf-8")


def verify_cad_with_vllm(png_files: PNGPaths, criteria: str) -> VerificationResult:
    """
    Verify CAD model using OpenAI o3-mini with structured outputs.

    Args:
        png_files: Dictionary mapping view names to file paths
        criteria: Verification criteria string

    Returns:
        Dictionary containing verification result and analysis
    """
    client = openai.OpenAI(
        api_key=os.getenv("OPENAI_API_KEY"),
        timeout=float(os.getenv("CADQUERY_MCP_OPENAI_TIMEOUT", "60")),
        max_retries=1,
    )

    # Prepare image content for the API
    image_content = []
    # Iterate through PNGPaths model attributes
    for view, file_path in png_files.model_dump().items():
        if file_path and Path(file_path).exists():
            base64_image = encode_image_to_base64(Path(file_path))
            image_content.append({"type": "text", "text": f"View: {view}"})
            image_content.append(
                {
                    "type": "image_url",
                    "image_url": {"url": f"data:image/png;base64,{base64_image}"},
                }
            )

    # Create the prompt
    prompt = f"""
    Analyze these 3D CAD model images and verify if they meet the following criteria:

    Criteria: {criteria}

    The images show different views of the same 3D model. Please:
    1. Examine each view carefully
    2. Check if the model matches the specified criteria
    3. Provide detailed analysis of what is correct and what is incorrect
    4. Give a final PASS or FAIL result

    Be thorough in explaining your reasoning, including specific measurements, shapes, features, and any discrepancies you notice.
    """

    # Prepare messages
    messages = [
        {"role": "user", "content": [{"type": "text", "text": prompt}, *image_content]}
    ]

    # Call OpenAI API with structured output
    response = client.beta.chat.completions.parse(
        model=os.getenv("CADQUERY_MCP_OPENAI_MODEL", "o4-mini"),
        messages=messages,
        response_format=StructuredVerificationResult,
    )

    # Extract the structured result
    verification_result = response.choices[0].message.parsed

    return VerificationResult(
        status=verification_result.result,
        reasoning=verification_result.analysis,
        criteria=criteria,
    )


def verify_visual_criteria(
    png_files: PNGPaths,
    criteria: list[CriterionSpec],
    model: str,
    timeout_seconds: int = 60,
) -> tuple[list[CriterionResult], dict[str, int | float]]:
    """Review all unresolved visual criteria in one bounded API request."""
    client = openai.OpenAI(
        api_key=os.getenv("OPENAI_API_KEY"), timeout=timeout_seconds, max_retries=1
    )
    image_content = []
    image_count = 0
    image_bytes = 0
    for view, file_path in png_files.model_dump().items():
        if file_path and Path(file_path).exists():
            path = Path(file_path)
            encoded = encode_image_to_base64(path)
            image_count += 1
            image_bytes += path.stat().st_size
            image_content.extend(
                [
                    {"type": "text", "text": f"View: {view}"},
                    {
                        "type": "image_url",
                        "image_url": {
                            "url": f"data:image/png;base64,{encoded}",
                            "detail": "low",
                        },
                    },
                ]
            )
    requested = [
        {"id": item.id, "description": item.description, "expected": item.expected}
        for item in criteria
    ]
    prompt = (
        "Assess only the listed visual CAD criteria. Return one assessment per id. "
        "Use INCONCLUSIVE when the views do not prove a feature. Never claim that a "
        "dimension, tolerance, depth, or clearance was measured from an image. "
        f"Criteria: {requested}"
    )
    response = client.beta.chat.completions.parse(
        model=model,
        messages=[
            {
                "role": "user",
                "content": [{"type": "text", "text": prompt}, *image_content],
            }
        ],
        response_format=StructuredVisualReview,
    )
    parsed = response.choices[0].message.parsed
    by_id = {item.id: item for item in parsed.assessments}
    results = []
    for criterion in criteria:
        assessment = by_id.get(criterion.id)
        raw_status = assessment.status.upper() if assessment else "INCONCLUSIVE"
        status = (
            CriterionStatus(raw_status)
            if raw_status in {"PASS", "FAIL", "INCONCLUSIVE"}
            else CriterionStatus.INCONCLUSIVE
        )
        results.append(
            CriterionResult(
                id=criterion.id,
                description=criterion.description,
                kind=criterion.kind,
                hard=criterion.hard,
                status=status,
                expected=criterion.expected,
                method="openai_vision",
                evidence=(
                    assessment.evidence
                    if assessment
                    else "Vision response omitted this criterion."
                ),
                confidence=min(max(assessment.confidence, 0.0), 1.0)
                if assessment
                else 0.0,
            )
        )
    usage = getattr(response, "usage", None)
    metrics = {
        "image_count": image_count,
        "image_bytes": image_bytes,
        "input_tokens": int(getattr(usage, "prompt_tokens", 0) or 0),
        "output_tokens": int(getattr(usage, "completion_tokens", 0) or 0),
        "api_calls": 1,
    }
    return results, metrics
