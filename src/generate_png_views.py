"""Selective, configurable Blender rendering for visual-only criteria."""

from __future__ import annotations

import logging
import os
import subprocess
import textwrap
import uuid
from pathlib import Path

from pydantic import BaseModel

from .models import VerificationResult

__all__ = ["PNGPaths", "VerificationResult", "generate_png_views_blender"]

logger = logging.getLogger(__name__)

VIEW_DEFINITIONS = {
    "front": (0, 15, 3.0),
    "right": (90, 15, 3.0),
    "top": (0, 85, 3.0),
    "iso": (45, 35, 3.5),
    "back_left": (135, 25, 3.2),
    "bottom_right": (315, -45, 3.0),
}
DEFAULT_VIEWS = ("iso", "front", "right", "top")


class PNGPaths(BaseModel):
    front: Path | None = None
    right: Path | None = None
    top: Path | None = None
    iso: Path | None = None
    back_left: Path | None = None
    bottom_right: Path | None = None


def generate_png_views_blender(
    stl_path: Path,
    output_dir: Path,
    base_name: str,
    blender_executable: str | None = None,
    image_size: int = 512,
    render_engine: str = "BLENDER_EEVEE_NEXT",
    timeout_seconds: int = 60,
    views: tuple[str, ...] = DEFAULT_VIEWS,
) -> PNGPaths:
    """Render only requested informative views with a fast raster engine."""
    blender_executable = blender_executable or os.getenv(
        "BLENDER_EXECUTABLE", "blender"
    )
    unknown = set(views) - VIEW_DEFINITIONS.keys()
    if unknown:
        raise ValueError(f"Unknown render views: {sorted(unknown)}")
    if image_size <= 0:
        raise ValueError("image_size must be greater than zero")
    output_dir.mkdir(parents=True, exist_ok=True)
    selected = {name: VIEW_DEFINITIONS[name] for name in views}
    blender_script = textwrap.dedent(
        f"""
        import bpy
        import math
        from mathutils import Vector

        stl_path = {str(stl_path.resolve())!r}
        out_dir = {str(output_dir.resolve())!r}
        base_name = {base_name!r}
        selected_views = {selected!r}

        bpy.ops.wm.read_factory_settings(use_empty=True)
        scene = bpy.context.scene
        try:
            bpy.ops.wm.stl_import(filepath=stl_path)
        except (AttributeError, TypeError):
            bpy.ops.import_mesh.stl(filepath=stl_path)
        if not scene.objects:
            raise RuntimeError("STL import produced no objects")
        obj = scene.objects[-1]

        material = bpy.data.materials.new(name="CADMaterial")
        material.diffuse_color = (0.22, 0.35, 0.72, 1.0)
        obj.data.materials.append(material)

        camera_data = bpy.data.cameras.new("Camera")
        camera = bpy.data.objects.new("Camera", camera_data)
        scene.collection.objects.link(camera)
        scene.camera = camera
        camera.data.type = "ORTHO"
        dimensions = obj.dimensions
        camera.data.ortho_scale = max(dimensions) * 1.45

        light_data = bpy.data.lights.new("Key", type="AREA")
        light_data.energy = 1000
        light_data.size = max(dimensions) * 2
        light = bpy.data.objects.new("Key", light_data)
        scene.collection.objects.link(light)
        light.location = (4, -4, 6)

        try:
            scene.render.engine = {render_engine!r}
        except TypeError:
            scene.render.engine = "BLENDER_EEVEE"
        scene.render.resolution_x = {image_size}
        scene.render.resolution_y = {image_size}
        scene.render.resolution_percentage = 100
        scene.render.image_settings.file_format = "PNG"
        scene.render.image_settings.color_mode = "RGB"
        scene.render.film_transparent = False

        for name, (theta, phi, radius) in selected_views.items():
            theta_r = math.radians(theta)
            phi_r = math.radians(90 - phi)
            distance = max(dimensions) * radius
            camera.location = (
                distance * math.sin(phi_r) * math.cos(theta_r),
                distance * math.sin(phi_r) * math.sin(theta_r),
                distance * math.cos(phi_r),
            )
            camera.rotation_euler = (Vector((0, 0, 0)) - camera.location).to_track_quat("-Z", "Y").to_euler()
            scene.render.filepath = str(out_dir + "/" + base_name + "_" + name + ".png")
            bpy.ops.render.render(write_still=True)
        """
    )
    script_path = output_dir / f".render-{uuid.uuid4().hex}.py"
    script_path.write_text(blender_script, encoding="utf-8")
    try:
        completed = subprocess.run(
            [blender_executable, "-b", "-P", str(script_path)],
            check=False,
            capture_output=True,
            text=True,
            timeout=timeout_seconds,
        )
    except subprocess.TimeoutExpired as exc:
        raise TimeoutError(
            f"Blender rendering timed out after {timeout_seconds} seconds."
        ) from exc
    finally:
        script_path.unlink(missing_ok=True)
    if completed.returncode != 0:
        raise RuntimeError(
            f"Blender exited with code {completed.returncode}: {completed.stderr[-2000:]}"
        )
    paths: dict[str, Path] = {}
    for name in views:
        path = output_dir / f"{base_name}_{name}.png"
        if not path.exists():
            raise FileNotFoundError(f"Blender did not create expected PNG: {path}")
        paths[name] = path.resolve()
    return PNGPaths(**paths)
