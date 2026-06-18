"""Main verification helper function for CAD models."""

import logging
from pathlib import Path
import re

from .render_cad import generate_stl, get_bounding_box_dimensions, load_cadquery_result
from .openai_verifier import verify_cad_with_vllm
from .generate_png_views import generate_png_views_blender, VerificationResult 

logger = logging.getLogger(__name__)

DIMENSIONS_PATTERN = re.compile(
    r"(\d+(?:\.\d+)?)\s*(?:mm|millimeters?)?\s*(?:x|×|by)\s*"
    r"(\d+(?:\.\d+)?)\s*(?:mm|millimeters?)?\s*(?:x|×|by)\s*"
    r"(\d+(?:\.\d+)?)\s*(?:mm|millimeters?)?",
    re.IGNORECASE,
)


def _expected_dimensions(criteria: str | None) -> tuple[float, float, float] | None:
    if not criteria:
        return None

    match = DIMENSIONS_PATTERN.search(criteria)
    if not match:
        return None

    return tuple(float(value) for value in match.groups())


def _script_ends_with_show_object(script_path: Path) -> bool:
    lines = script_path.read_text(encoding="utf-8").splitlines()
    meaningful_lines = [line.strip() for line in lines if line.strip()]
    if not meaningful_lines:
        return False

    return re.fullmatch(r"show_object\s*\(\s*result\s*\)", meaningful_lines[-1]) is not None


def _within_tolerance(actual: tuple[float, float, float], expected: tuple[float, float, float]) -> bool:
    tolerance = max(0.1, max(expected) * 0.005)
    return all(abs(a - e) <= tolerance for a, e in zip(actual, expected))


def _fast_geometry_verify(script_path: Path, criteria: str | None) -> VerificationResult | None:
    expected = _expected_dimensions(criteria)
    if expected is None:
        return None

    if criteria and "show_object" in criteria and not _script_ends_with_show_object(script_path):
        return VerificationResult(
            status="FAIL",
            reasoning="Fast geometry verification failed: script does not end with show_object(result).",
            criteria=criteria,
        )

    try:
        model = load_cadquery_result(script_path)
        actual = get_bounding_box_dimensions(model)
    except Exception as e:
        return VerificationResult(
            status="FAIL",
            reasoning=f"Fast geometry verification failed while executing CadQuery script: {e}",
            criteria=criteria,
        )

    ordered_match = _within_tolerance(actual, expected)
    orientation_independent_match = _within_tolerance(tuple(sorted(actual)), tuple(sorted(expected)))
    actual_text = f"{actual[0]:.3f} x {actual[1]:.3f} x {actual[2]:.3f} mm"
    expected_text = f"{expected[0]:.3f} x {expected[1]:.3f} x {expected[2]:.3f} mm"

    if ordered_match or orientation_independent_match:
        note = "ordered dimensions match" if ordered_match else "dimensions match independent of orientation"
        return VerificationResult(
            status="PASS",
            reasoning=(
                "Fast geometry verification passed without Blender/OpenAI: "
                f"bounding box is {actual_text}; expected {expected_text}; {note}."
            ),
            criteria=criteria,
        )

    return VerificationResult(
        status="FAIL",
        reasoning=(
            "Fast geometry verification failed without Blender/OpenAI: "
            f"bounding box is {actual_text}; expected {expected_text}."
        ),
        criteria=criteria,
    )


async def verify_model(
    file_path: str, criteria: str = None, output_path: str = None
) -> VerificationResult:
    """
    Verify a CAD-Query model by generating STL and PNG outputs, then analyze with OpenAI.

    Args:
        file_path: Path to the CAD-Query Python file
        criteria: Verification criteria for OpenAI analysis
        output_path: Optional custom output directory. If not provided, uses default location.

    Returns:
        Dictionary containing verification results and output file paths
    """
    # Validate input file
    script_path = Path(file_path)
    if not script_path.exists():
        raise FileNotFoundError(f"Input file does not exist: {file_path}")

    if not script_path.suffix.lower() == ".py":
        raise ValueError(f"File must be a Python (.py) file: {file_path}")

    fast_result = _fast_geometry_verify(script_path, criteria)
    if fast_result is not None:
        return fast_result

    # Create output directory
    file_name = script_path.stem
    if output_path:
        outputs_dir = Path(output_path) / file_name
    else:
        outputs_dir = script_path.parent.parent / "outputs" / file_name
    outputs_dir.mkdir(parents=True, exist_ok=True)

    # Generate STL file directly from script
    try:
        stl_path = outputs_dir / f"{file_name}.stl"
        success, error_msg = generate_stl(script_path, stl_path)
        if not success:
            return VerificationResult(
                status="FAIL",
                reasoning=f"CadQuery compilation failed: {error_msg}" if error_msg else "Failed to generate STL file from CAD script",
                criteria=criteria,
            )
        logger.info(f"STL file generated: {stl_path}")
    except Exception as e:
        logger.error(f"Failed to verify CAD model: {e}", exc_info=True)
        return VerificationResult(
            status="FAIL",
            reasoning=f"Failed to generate STL file: {e}",
            criteria=criteria,
        )

    # Generate PNG views
    try:
        png_results = generate_png_views_blender(stl_path, outputs_dir, file_name)
        logger.info(f"PNG views generated: {png_results.model_dump()}")

    except Exception as e:
        logger.error(f"Failed to verify CAD model: {e}", exc_info=True)
        return VerificationResult(
            status="FAIL",
            reasoning=f"Failed to generate PNG views: {e}",
            criteria=criteria,
        )

    # Verify with OpenAI
    try:
        logger.info("Starting OpenAI verification...")
        openai_result = verify_cad_with_vllm(png_results, criteria)
        logger.info(f"OpenAI verification completed with status: {openai_result.status}")
        return openai_result
    except Exception as e:
        logger.error(f"Failed to verify CAD model with OpenAI: {e}", exc_info=True)
        return VerificationResult(
            status="FAIL",
            reasoning=f"Failed to verify with OpenAI: {e}",
            criteria=criteria,
        )
