"""Export CadQuery scripts to reusable CAD artifacts."""

from __future__ import annotations

import json
import logging
import os
import subprocess
import sys
import textwrap
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from .config import Settings
from .generate_png_views import generate_png_views_blender

logger = logging.getLogger(__name__)

PROJECT_ROOT = Path(__file__).resolve().parent.parent
SUPPORTED_FORMATS = {"stl", "step", "stp"}


class ExportResult(BaseModel):
    """Structured result returned by the CadQuery export flow."""

    status: str
    message: str
    source_file: str
    output_dir: str | None = None
    exported_files: dict[str, str] = Field(default_factory=dict)
    preview_files: dict[str, str] | None = None
    bounding_box_mm: tuple[float, float, float] | None = None


def _failure(
    message: str,
    source_file: Path | str,
    output_dir: Path | None = None,
) -> ExportResult:
    return ExportResult(
        status="ERROR",
        message=message,
        source_file=str(source_file),
        output_dir=str(output_dir) if output_dir else None,
    )


def _resolve_file_path(file_path: str) -> Path:
    path = Path(file_path)
    if not path.is_absolute():
        path = Path.cwd() / path
    return path.resolve()


def _resolve_output_dir(output_dir: str | None, script_path: Path) -> Path:
    if output_dir:
        path = Path(output_dir)
        if not path.is_absolute():
            path = Path.cwd() / path
        return path.resolve()

    return (script_path.parent / "exports" / script_path.stem).resolve()


def _parse_formats(formats: str | None, generate_preview: bool) -> list[str]:
    if formats:
        raw_formats = formats.replace(";", ",").replace(" ", ",").split(",")
        requested = [item.lower().lstrip(".") for item in raw_formats if item.strip()]
    else:
        requested = ["stl", "step"]

    normalized = []
    for item in requested:
        fmt = "step" if item == "stp" else item
        if item not in SUPPORTED_FORMATS:
            raise ValueError(f"Unsupported export format: {item}")
        if fmt not in normalized:
            normalized.append(fmt)

    if generate_preview and "stl" not in normalized:
        normalized.append("stl")

    return normalized


def _extract_json_line(stdout: str) -> dict[str, Any]:
    for line in reversed(stdout.splitlines()):
        try:
            return json.loads(line)
        except json.JSONDecodeError:
            continue

    raise ValueError("CadQuery export subprocess did not return JSON output.")


def _run_export_subprocess(
    script_path: Path,
    output_dir: Path,
    formats: list[str],
    timeout_seconds: int,
) -> dict[str, Any]:
    child_code = textwrap.dedent(
        """
        import ctypes
        import json
        import os
        from pathlib import Path
        import sys

        if sys.platform == "win32":
            error_mode = 0x0001 | 0x0002 | 0x8000
            ctypes.windll.kernel32.SetErrorMode(error_mode)

        import cadquery as cq

        from src.render_cad import get_bounding_box_dimensions, load_cadquery_result

        script_path = Path(sys.argv[1])
        output_dir = Path(sys.argv[2])
        formats = [item for item in sys.argv[3].split(",") if item]

        output_dir.mkdir(parents=True, exist_ok=True)
        model = load_cadquery_result(script_path)
        bbox = get_bounding_box_dimensions(model)

        exported_files = {}
        for fmt in formats:
            extension = "step" if fmt == "step" else fmt
            target = output_dir / f"{script_path.stem}.{extension}"
            cq.exporters.export(model, str(target))
            exported_files[fmt] = str(target.resolve())

        print(
            json.dumps(
                {
                    "bounding_box_mm": bbox,
                    "exported_files": exported_files,
                },
                sort_keys=True,
            )
        )
        sys.stdout.flush()

        # Avoid Windows CadQuery/OpenCascade access violations during interpreter
        # shutdown after exports have already been written.
        os._exit(0)
        """
    )

    env = os.environ.copy()
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUTF8"] = "1"

    result = subprocess.run(
        [
            sys.executable,
            "-X",
            "utf8",
            "-c",
            child_code,
            str(script_path),
            str(output_dir),
            ",".join(formats),
        ],
        cwd=PROJECT_ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=timeout_seconds,
    )

    if result.returncode != 0:
        raise RuntimeError(
            "CadQuery export subprocess failed.\n"
            f"returncode: {result.returncode}\n"
            f"stdout:\n{result.stdout}\n"
            f"stderr:\n{result.stderr}"
        )

    return _extract_json_line(result.stdout)


def export_model(
    file_path: str,
    output_dir: str | None = None,
    formats: str = "stl,step",
    generate_preview: bool = False,
    image_size: int = 512,
    timeout_seconds: int | None = None,
) -> ExportResult:
    """Export a CadQuery script to CAD files and optional rendered PNG previews."""
    settings = Settings.from_env()
    timeout_seconds = timeout_seconds or settings.execution_timeout_seconds
    script_path = _resolve_file_path(file_path)
    resolved_output_dir = _resolve_output_dir(output_dir, script_path)

    if not script_path.exists():
        return _failure(f"Input file does not exist: {script_path}", script_path)

    if script_path.suffix.lower() != ".py":
        return _failure(f"File must be a Python (.py) file: {script_path}", script_path)

    try:
        export_formats = _parse_formats(formats, generate_preview)
    except ValueError as exc:
        return _failure(str(exc), script_path, resolved_output_dir)

    try:
        export_data = _run_export_subprocess(
            script_path,
            resolved_output_dir,
            export_formats,
            timeout_seconds,
        )
    except Exception as exc:
        logger.error("CadQuery export failed: %s", exc, exc_info=True)
        return _failure(str(exc), script_path, resolved_output_dir)

    preview_files = None
    if generate_preview:
        try:
            stl_path = Path(export_data["exported_files"]["stl"])
            preview_dir = resolved_output_dir / "preview"
            previews = generate_png_views_blender(
                stl_path,
                preview_dir,
                script_path.stem,
                blender_executable=settings.blender_executable,
                image_size=image_size,
                render_engine=settings.render_engine,
                timeout_seconds=settings.render_timeout_seconds,
            )
            preview_files = {
                name: str(path.resolve())
                for name, path in previews.model_dump().items()
            }
        except Exception as exc:
            logger.error("Preview generation failed: %s", exc, exc_info=True)
            return ExportResult(
                status="ERROR",
                message=f"Export succeeded, but preview generation failed: {exc}",
                source_file=str(script_path),
                output_dir=str(resolved_output_dir),
                exported_files=export_data.get("exported_files", {}),
                bounding_box_mm=tuple(export_data["bounding_box_mm"]),
            )

    return ExportResult(
        status="SUCCESS",
        message="CAD model exported successfully.",
        source_file=str(script_path),
        output_dir=str(resolved_output_dir),
        exported_files=export_data["exported_files"],
        preview_files=preview_files,
        bounding_box_mm=tuple(export_data["bounding_box_mm"]),
    )
