#!/usr/bin/env python3
"""
MCP Server for CAD Verification

This server provides a verification tool for CAD-Query generated models.
It integrates with Claude to validate 3D models before presenting results to users.
"""

import logging
import os
import sys
from pathlib import Path

from mcp.server.fastmcp import FastMCP

from src.export_helper import ExportResult, export_model
from src.generate_png_views import VerificationResult
from src.models import GenerationResult
from src.verify_helper import verify_model

# Keep protocol stdout clean and avoid writing inside an installed site-packages.
log_file = Path(os.getenv("CADQUERY_MCP_LOG_FILE", Path.cwd() / "mcp_server.log"))
log_handlers: list[logging.Handler] = [logging.StreamHandler(sys.stderr)]
try:
    log_handlers.append(logging.FileHandler(log_file, mode="a"))
except OSError:
    pass
logging.basicConfig(
    level=getattr(
        logging, os.getenv("CADQUERY_MCP_LOG_LEVEL", "INFO").upper(), logging.INFO
    ),
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    handlers=log_handlers,
)
logger = logging.getLogger(__name__)

# Create FastMCP server
mcp = FastMCP("CAD Verification Server")

# Initialize model and tokenizer globally
model = None
tokenizer = None


def load_model():
    """Load the HuggingFace model for code generation"""
    global model, tokenizer
    try:
        from transformers import AutoModelForCausalLM, AutoTokenizer

        logger.info("Loading HuggingFace model: ricemonster/codegpt-small-sft")

        # Load tokenizer with original inference settings
        tokenizer = AutoTokenizer.from_pretrained(
            "ricemonster/codegpt-small-sft",
            trust_remote_code=True,
            use_fast=False,
            model_max_length=1024,
        )
        tokenizer.pad_token = tokenizer.eos_token
        tokenizer.padding_side = "left"

        # Load model with original inference settings
        model = AutoModelForCausalLM.from_pretrained(
            "ricemonster/codegpt-small-sft", trust_remote_code=True
        )
        model.eval()

        logger.info("Model loaded successfully")
        return True
    except Exception as e:
        logger.error(f"Failed to load model: {e}")
        return False


# Model will be loaded lazily when first needed


@mcp.tool(structured_output=True)
async def verify_cad_query(
    file_path: str, verification_criteria: str
) -> VerificationResult:
    """
    Verify a CadQuery Python model with criterion-level evidence.

    Use this after creating or editing a script. It performs static checks,
    controlled execution, STEP export, and deterministic geometry/topology checks.
    Vision is used only for unresolved visual criteria when configured. Explicit
    dimensions must include units. Returns PASS, FAIL, INCONCLUSIVE, or ERROR;
    an unverified hard constraint never becomes PASS.

    Args:
        file_path: Absolute path or path relative to the server working directory.
        verification_criteria: Original user constraints, with explicit units and
            tolerances when dimensions matter.

    Returns:
        Per-criterion expected/detected values, evidence, confidence, geometry,
        artifacts, timings, cache use, and minimal correction suggestions.
    """
    logger.info("MCP tool called: verify_cad_query")
    logger.info("File path: %s", file_path)
    logger.info("Verification criteria: %s", verification_criteria)

    try:
        # Use the actual verification implementation with criteria
        result = await verify_model(file_path, criteria=verification_criteria)

        logger.info("Verification result: %s", result.status)

        return result

    except Exception as e:
        logger.error("Verification failed with exception: %s", e, exc_info=True)
        return VerificationResult(
            status="ERROR",
            reasoning=f"Verification failed due to unexpected error: {e}",
            criteria=verification_criteria,
        )


@mcp.tool(structured_output=True)
def export_cad_query(
    file_path: str,
    output_dir: str = "",
    formats: str = "stl,step",
    generate_preview: bool = False,
    image_size: int = 512,
    timeout_seconds: int = 0,
) -> ExportResult:
    """
    Export a CadQuery Python script to reusable 3D files.

    The export runs in a subprocess so Windows CadQuery/OpenCascade shutdown
    crashes do not block the MCP server after the files have been written.

    Args:
        file_path: Path to the CadQuery Python file to export.
        output_dir: Optional output directory. Defaults to exports/<model name>
                    beside the script.
        formats: Comma-separated formats. Supported values: stl, step.
        generate_preview: When true, also render PNG views from the STL.
        image_size: Square PNG size in pixels when generate_preview is true.
        timeout_seconds: Execution timeout; zero uses CADQUERY_MCP_EXECUTION_TIMEOUT.

    Returns:
        Structured export status, artifact paths, and bounding-box dimensions.
    """
    logger.info("MCP Tool Called: export_cad_query")
    logger.info("File path: %s", file_path)
    logger.info("Formats: %s", formats)

    result = export_model(
        file_path=file_path,
        output_dir=output_dir or None,
        formats=formats,
        generate_preview=generate_preview,
        image_size=image_size,
        timeout_seconds=timeout_seconds or None,
    )
    return result


@mcp.tool(structured_output=True)
def generate_cad_query(description: str, parameters: str = "") -> GenerationResult:
    """
    Experimentally generate CadQuery code with an optional local model.

    Use only when the `generation` extra is installed and the client cannot generate
    code itself. The result is not validated and must be passed to verify_cad_query.
    Host-model generation is preferred until a separate benchmark proves a local
    quality advantage.

    Args:
        description: Natural-language shape and feature description.
        parameters: Explicit dimensions, units, tolerances, and constraints.

    Returns:
        Generated code or an actionable optional-extra error.
    """
    logger.info("MCP tool called: generate_cad_query")
    logger.info("Description: %s", description)

    # Load model if not already loaded
    if model is None or tokenizer is None:
        logger.info("Loading model on first use...")
        if not load_model():
            logger.error("Failed to load model")
            return GenerationResult(
                status="ERROR",
                message=(
                    "Failed to load optional generation model. Install it with "
                    "`uv sync --extra generation`; verification does not require it."
                ),
                description=description,
                parameters=parameters,
            )

    try:
        import torch

        # Combine description and parameters for input
        full_prompt = f"{description} {parameters}".strip()

        # Tokenize input directly from description
        inputs = tokenizer(
            full_prompt, return_tensors="pt", padding=True, truncation=True
        )

        # Calculate max_new_tokens dynamically like original inference
        input_lengths = inputs["input_ids"].shape[1]
        max_new_tokens = max(1, 1024 - input_lengths)

        # Generate code with original inference settings
        with torch.no_grad():
            outputs = model.generate(
                **inputs,
                max_new_tokens=max_new_tokens,
                eos_token_id=tokenizer.eos_token_id,
                pad_token_id=tokenizer.eos_token_id,
                do_sample=False,
            )

        # Decode generated text
        generated_code = tokenizer.decode(outputs[0], skip_special_tokens=True).strip()

        result = GenerationResult(
            status="SUCCESS",
            message="CAD code generated successfully",
            description=description,
            parameters=parameters,
            generated_code=generated_code,
        )

        logger.info("Generation result: %s", result.status)
        return result

    except Exception as e:
        logger.error(f"Error generating CAD code: {e}")
        return GenerationResult(
            status="ERROR",
            message=f"Error generating CAD code: {e}",
            description=description,
            parameters=parameters,
        )


def main() -> None:
    """Run the MCP server over stdio; diagnostics remain on stderr/log file."""
    mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
