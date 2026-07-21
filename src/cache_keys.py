"""Independent hashes for reusable verification pipeline layers."""

from __future__ import annotations

import hashlib
import json
from typing import Any

from .models import NormalizedPrompt


def _hash(payload: Any) -> str:
    encoded = json.dumps(
        payload, sort_keys=True, separators=(",", ":"), default=str
    ).encode()
    return hashlib.sha256(encoded).hexdigest()


def criteria_key(prompt: NormalizedPrompt) -> str:
    return _hash(prompt.model_dump(mode="json"))


def render_key(
    geometry_key: str, engine: str, resolution: int, views: tuple[str, ...]
) -> str:
    return _hash(
        {
            "geometry": geometry_key,
            "engine": engine,
            "resolution": resolution,
            "views": views,
        }
    )


def vision_key(render_hash: str, criteria_hash: str, model: str) -> str:
    return _hash({"render": render_hash, "criteria": criteria_hash, "model": model})
