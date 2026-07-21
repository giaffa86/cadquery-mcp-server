"""CAD rendering utilities for generating STL files and PNG views."""

import logging
import os
from pathlib import Path

logger = logging.getLogger(__name__)


def _prepare_cache() -> None:
    cache_dir = Path(__file__).resolve().parent.parent / ".cache"
    cache_dir.mkdir(parents=True, exist_ok=True)
    os.environ.setdefault("XDG_CACHE_HOME", str(cache_dir))


def load_cadquery_result(script_path: Path):
    """Execute a CadQuery script and return its result object."""
    _prepare_cache()

    captured_objects = []

    def show_object(obj, *args, **kwargs):
        captured_objects.append(obj)

    namespace = {
        "__file__": str(script_path.resolve()),
        "__name__": "__cadquery_script__",
        "show_object": show_object,
    }
    source = script_path.read_text(encoding="utf-8")
    exec(compile(source, str(script_path), "exec"), namespace)

    result = captured_objects[-1] if captured_objects else namespace.get("result")
    if result is None:
        raise ValueError(
            "CadQuery script did not define result or call show_object(result)."
        )

    return result


def get_bounding_box_dimensions(model) -> tuple[float, float, float]:
    """Return x/y/z bounding-box dimensions for a CadQuery model."""
    shape = model.val() if hasattr(model, "val") else model
    if not hasattr(shape, "BoundingBox"):
        raise ValueError("CadQuery result does not expose a BoundingBox().")

    bbox = shape.BoundingBox()
    return float(bbox.xlen), float(bbox.ylen), float(bbox.zlen)


def generate_stl(script_path: Path, output_path: Path) -> tuple[bool, str]:
    """
    Generate STL file from CAD-Query script.

    Args:
        script_path: Path to the CAD-Query Python script
        output_path: Path where STL file should be saved

    Returns:
        tuple: (success: bool, error_message: str)
    """
    try:
        # Ensure output directory exists
        output_path.parent.mkdir(parents=True, exist_ok=True)

        import cadquery as cq

        result = load_cadquery_result(script_path)
        cq.exporters.export(result, str(output_path))
        logger.info(f"STL generated successfully: {output_path}")
        return True, ""

    except Exception as e:
        error_msg = f"Failed to generate STL: {e}. If the error is a timeout, most likely the geometry is invalid."
        logger.error(error_msg)
        return False, error_msg
