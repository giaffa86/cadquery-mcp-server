"""Child-process entry point for CadQuery execution and geometry extraction."""

from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path


def _count(shape, method: str) -> int:
    value = getattr(shape, method)()
    return len(value)


def main() -> None:
    if sys.platform == "win32":
        import ctypes

        ctypes.windll.kernel32.SetErrorMode(0x0001 | 0x0002 | 0x8000)

    import cadquery as cq

    from src.render_cad import load_cadquery_result

    script_path = Path(sys.argv[1]).resolve()
    artifact_dir = Path(sys.argv[2]).resolve()
    artifact_dir.mkdir(parents=True, exist_ok=True)

    compile_started = time.perf_counter()
    model = load_cadquery_result(script_path)
    compilation_ms = (time.perf_counter() - compile_started) * 1000

    analysis_started = time.perf_counter()
    if hasattr(model, "vals"):
        candidate_shapes = model.vals()
    else:
        candidate_shapes = [model]
    solids = []
    for candidate in candidate_shapes:
        if hasattr(candidate, "Solids"):
            candidate_solids = candidate.Solids()
            solids.extend(candidate_solids if candidate_solids else [candidate])
    if not solids:
        raise ValueError("CadQuery result contains no solids.")
    shape = solids[0] if len(solids) == 1 else cq.Compound.makeCompound(solids)
    bbox = shape.BoundingBox()
    center = shape.Center()
    properties = {
        "bounding_box_mm": [float(bbox.xlen), float(bbox.ylen), float(bbox.zlen)],
        "volume_mm3": float(shape.Volume()),
        "area_mm2": float(shape.Area()),
        "center_of_mass_mm": [float(center.x), float(center.y), float(center.z)],
        "solids": _count(shape, "Solids"),
        "shells": _count(shape, "Shells"),
        "faces": _count(shape, "Faces"),
        "edges": _count(shape, "Edges"),
        "vertices": _count(shape, "Vertices"),
        "valid": bool(shape.isValid()),
        "disconnected_bodies": _count(shape, "Solids") > 1,
        "cadquery_version": getattr(cq, "__version__", None),
    }
    geometry_analysis_ms = (time.perf_counter() - analysis_started) * 1000

    export_started = time.perf_counter()
    step_path = artifact_dir / "model.step"
    cq.exporters.export(model, str(step_path))
    export_ms = (time.perf_counter() - export_started) * 1000

    payload = {
        "geometry": properties,
        "artifacts": {"step": str(step_path)},
        "timings": {
            "compilation_ms": compilation_ms,
            "geometry_analysis_ms": geometry_analysis_ms,
            "export_ms": export_ms,
        },
    }
    print("CADQUERY_MCP_RESULT=" + json.dumps(payload, sort_keys=True))
    sys.stdout.flush()
    os._exit(0)


if __name__ == "__main__":
    main()
