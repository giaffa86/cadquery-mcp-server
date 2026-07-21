"""Controlled CadQuery subprocess execution with content-addressed caching."""

from __future__ import annotations

import hashlib
import importlib.metadata
import json
import os
import shutil
import subprocess
import sys
import time
import uuid
from pathlib import Path

from .config import PROJECT_ROOT, Settings
from .models import GeometryExecution, GeometryProperties, PhaseTimings

CACHE_SCHEMA = "geometry-v1"
RESULT_PREFIX = "CADQUERY_MCP_RESULT="


def _cadquery_version() -> str:
    try:
        return importlib.metadata.version("cadquery")
    except importlib.metadata.PackageNotFoundError:
        return "unknown"


def geometry_cache_key(script_path: Path) -> str:
    digest = hashlib.sha256()
    digest.update(CACHE_SCHEMA.encode())
    digest.update(script_path.read_bytes())
    digest.update(_cadquery_version().encode())
    digest.update(f"{sys.version_info.major}.{sys.version_info.minor}".encode())
    return digest.hexdigest()


def _payload_from_stdout(stdout: str) -> dict:
    for line in reversed(stdout.splitlines()):
        if line.startswith(RESULT_PREFIX):
            return json.loads(line.removeprefix(RESULT_PREFIX))
    raise ValueError("CadQuery worker did not emit a structured result marker.")


def _load_cache(cache_json: Path) -> GeometryExecution | None:
    try:
        execution = GeometryExecution.model_validate_json(
            cache_json.read_text(encoding="utf-8")
        )
        if not all(Path(path).exists() for path in execution.artifacts.values()):
            return None
        execution.cache_used = True
        execution.stdout = ""
        execution.stderr = ""
        return execution
    except (OSError, ValueError):
        return None


def execute_geometry(
    script_path: Path, settings: Settings | None = None
) -> GeometryExecution:
    started = time.perf_counter()
    settings = settings or Settings.from_env()
    key = geometry_cache_key(script_path)
    cache_entry = settings.cache_dir / key
    cache_json = cache_entry / "result.json"
    cached = _load_cache(cache_json)
    if cached is not None:
        cached.timings = PhaseTimings(total_ms=(time.perf_counter() - started) * 1000)
        return cached

    cache_entry.mkdir(parents=True, exist_ok=True)
    temporary_root = settings.cache_dir / "tmp"
    temporary_root.mkdir(parents=True, exist_ok=True)
    temp_dir = temporary_root / f"cadquery-mcp-{uuid.uuid4().hex}"
    temp_dir.mkdir()
    try:
        isolated_script = temp_dir / script_path.name
        shutil.copy2(script_path, isolated_script)
        env = os.environ.copy()
        env["PYTHONIOENCODING"] = "utf-8"
        env["PYTHONUTF8"] = "1"
        env["PYTHONPATH"] = os.pathsep.join(
            [str(PROJECT_ROOT), env.get("PYTHONPATH", "")]
        ).rstrip(os.pathsep)
        command = [
            sys.executable,
            "-X",
            "utf8",
            "-m",
            "src.geometry_worker",
            str(isolated_script),
            str(cache_entry),
        ]
        creationflags = (
            subprocess.CREATE_NEW_PROCESS_GROUP if sys.platform == "win32" else 0
        )
        process = subprocess.Popen(
            command,
            cwd=temp_dir,
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            creationflags=creationflags,
        )
        try:
            stdout, stderr = process.communicate(
                timeout=settings.execution_timeout_seconds
            )
        except subprocess.TimeoutExpired:
            process.kill()
            stdout, stderr = process.communicate()
            return GeometryExecution(
                success=False,
                error=f"CadQuery execution timed out after {settings.execution_timeout_seconds} seconds.",
                stdout=stdout,
                stderr=stderr,
                exit_code=process.returncode,
                timings=PhaseTimings(total_ms=(time.perf_counter() - started) * 1000),
            )
    finally:
        shutil.rmtree(temp_dir, ignore_errors=True)

    if process.returncode != 0:
        return GeometryExecution(
            success=False,
            error=f"CadQuery worker exited with code {process.returncode}.",
            stdout=stdout,
            stderr=stderr,
            exit_code=process.returncode,
            timings=PhaseTimings(total_ms=(time.perf_counter() - started) * 1000),
        )
    try:
        payload = _payload_from_stdout(stdout)
        timings = PhaseTimings(**payload["timings"])
        timings.total_ms = (time.perf_counter() - started) * 1000
        execution = GeometryExecution(
            success=True,
            geometry=GeometryProperties(**payload["geometry"]),
            artifacts=payload["artifacts"],
            timings=timings,
            stdout=stdout,
            stderr=stderr,
            exit_code=process.returncode,
        )
        cache_json.write_text(execution.model_dump_json(indent=2), encoding="utf-8")
        return execution
    except (KeyError, TypeError, ValueError) as exc:
        return GeometryExecution(
            success=False,
            error=f"Invalid CadQuery worker output: {exc}",
            stdout=stdout,
            stderr=stderr,
            exit_code=process.returncode,
            timings=PhaseTimings(total_ms=(time.perf_counter() - started) * 1000),
        )


def ensure_stl(
    step_path: Path, settings: Settings | None = None
) -> tuple[Path, float, bool]:
    """Create STL lazily from cached STEP; return path, duration and cache flag."""
    settings = settings or Settings.from_env()
    stl_path = step_path.with_suffix(".stl")
    if stl_path.exists():
        return stl_path, 0.0, True
    started = time.perf_counter()
    code = (
        "import cadquery as cq, sys; "
        "shape=cq.importers.importStep(sys.argv[1]); "
        "cq.exporters.export(shape, sys.argv[2])"
    )
    try:
        completed = subprocess.run(
            [sys.executable, "-X", "utf8", "-c", code, str(step_path), str(stl_path)],
            cwd=PROJECT_ROOT,
            capture_output=True,
            text=True,
            timeout=settings.execution_timeout_seconds,
        )
    except subprocess.TimeoutExpired as exc:
        raise TimeoutError("STEP-to-STL conversion timed out.") from exc
    if completed.returncode != 0 or not stl_path.exists():
        raise RuntimeError(f"STEP-to-STL conversion failed: {completed.stderr[-2000:]}")
    return stl_path, (time.perf_counter() - started) * 1000, False
