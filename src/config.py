"""Environment-driven server configuration without machine-specific paths."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent


def _positive_int(name: str, default: int) -> int:
    raw = os.getenv(name, str(default))
    try:
        value = int(raw)
    except ValueError as exc:
        raise ValueError(f"{name} must be an integer, got {raw!r}") from exc
    if value <= 0:
        raise ValueError(f"{name} must be greater than zero")
    return value


def _nonnegative_float(name: str, default: float = 0.0) -> float:
    raw = os.getenv(name, str(default))
    try:
        value = float(raw)
    except ValueError as exc:
        raise ValueError(f"{name} must be numeric, got {raw!r}") from exc
    if value < 0:
        raise ValueError(f"{name} cannot be negative")
    return value


@dataclass(frozen=True)
class Settings:
    execution_timeout_seconds: int
    render_timeout_seconds: int
    render_resolution: int
    render_engine: str
    blender_executable: str
    openai_model: str
    vision_mode: str
    cache_dir: Path
    openai_input_cost_per_million: float = 0.0
    openai_output_cost_per_million: float = 0.0

    @classmethod
    def from_env(cls) -> Settings:
        vision_mode = os.getenv("CADQUERY_MCP_VISION_MODE", "auto").lower()
        if vision_mode not in {"auto", "off", "always"}:
            raise ValueError("CADQUERY_MCP_VISION_MODE must be auto, off, or always")
        render_engine = os.getenv("CADQUERY_MCP_RENDER_ENGINE", "BLENDER_EEVEE_NEXT")
        cache_dir = Path(
            os.getenv(
                "CADQUERY_MCP_CACHE_DIR", str(Path.cwd() / ".cache" / "verification")
            )
        ).expanduser()
        return cls(
            execution_timeout_seconds=_positive_int(
                "CADQUERY_MCP_EXECUTION_TIMEOUT", 30
            ),
            render_timeout_seconds=_positive_int("CADQUERY_MCP_RENDER_TIMEOUT", 60),
            render_resolution=_positive_int("CADQUERY_MCP_RENDER_RESOLUTION", 512),
            render_engine=render_engine,
            blender_executable=os.getenv("BLENDER_EXECUTABLE", "blender"),
            openai_model=os.getenv("CADQUERY_MCP_OPENAI_MODEL", "o4-mini"),
            vision_mode=vision_mode,
            cache_dir=cache_dir.resolve(),
            openai_input_cost_per_million=_nonnegative_float(
                "CADQUERY_MCP_OPENAI_INPUT_COST_PER_MILLION"
            ),
            openai_output_cost_per_million=_nonnegative_float(
                "CADQUERY_MCP_OPENAI_OUTPUT_COST_PER_MILLION"
            ),
        )
