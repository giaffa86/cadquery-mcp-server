"""Layered CAD verification with deterministic evidence before vision."""

from __future__ import annotations

import logging
import os
import shutil
import time
from pathlib import Path

from .cache_keys import criteria_key, render_key, vision_key
from .config import Settings
from .geometry_executor import execute_geometry
from .models import (
    CriterionResult,
    CriterionSpec,
    CriterionStatus,
    GeometryExecution,
    GeometryProperties,
    NormalizedPrompt,
    PhaseTimings,
    VerificationResult,
    VerificationStatus,
)
from .prompt_normalizer import normalize_prompt
from .static_validation import validate_script

logger = logging.getLogger(__name__)


def _resolve_input(file_path: str) -> Path:
    path = Path(file_path)
    if not path.is_absolute():
        path = Path.cwd() / path
    return path.resolve()


def _tolerance(criterion: CriterionSpec) -> float:
    if criterion.tolerance_mm is not None:
        return criterion.tolerance_mm
    expected = tuple(float(item) for item in criterion.expected)
    return max(0.1, max(expected) * 0.005)


def _evaluate_criterion(
    criterion: CriterionSpec, geometry: GeometryProperties
) -> CriterionResult:
    if criterion.kind == "bounding_box":
        expected = tuple(float(value) for value in criterion.expected)
        actual = geometry.bounding_box_mm
        tolerance = _tolerance(criterion)
        compared_actual = (
            actual if criterion.orientation_sensitive else tuple(sorted(actual))
        )
        compared_expected = (
            expected if criterion.orientation_sensitive else tuple(sorted(expected))
        )
        matches = all(
            abs(a - e) <= tolerance
            for a, e in zip(compared_actual, compared_expected, strict=True)
        )
        orientation_note = (
            "axis ordered"
            if criterion.orientation_sensitive
            else "orientation independent"
        )
        return CriterionResult(
            id=criterion.id,
            description=criterion.description,
            kind=criterion.kind,
            hard=criterion.hard,
            status=CriterionStatus.PASS if matches else CriterionStatus.FAIL,
            expected=expected,
            detected=actual,
            tolerance_mm=tolerance,
            orientation_sensitive=criterion.orientation_sensitive,
            method="cadquery_bounding_box",
            evidence=(
                f"Expected {expected} mm; detected {actual} mm; tolerance ±{tolerance:g} mm; "
                f"comparison is {orientation_note}."
            ),
            confidence=1.0,
        )
    if criterion.kind == "solid_count":
        expected = int(criterion.expected)
        matches = geometry.solids == expected
        return CriterionResult(
            id=criterion.id,
            description=criterion.description,
            kind=criterion.kind,
            hard=criterion.hard,
            status=CriterionStatus.PASS if matches else CriterionStatus.FAIL,
            expected=expected,
            detected=geometry.solids,
            method="opencascade_topology",
            evidence=f"OpenCascade detected {geometry.solids} solid(s); expected {expected}.",
            confidence=1.0,
        )
    if criterion.kind == "validity":
        matches = geometry.valid is bool(criterion.expected)
        return CriterionResult(
            id=criterion.id,
            description=criterion.description,
            kind=criterion.kind,
            hard=criterion.hard,
            status=CriterionStatus.PASS if matches else CriterionStatus.FAIL,
            expected=bool(criterion.expected),
            detected=geometry.valid,
            method="opencascade_is_valid",
            evidence=f"OpenCascade shape validity is {geometry.valid}.",
            confidence=1.0,
        )
    return CriterionResult(
        id=criterion.id,
        description=criterion.description,
        kind=criterion.kind,
        hard=criterion.hard,
        status=CriterionStatus.INCONCLUSIVE,
        expected=criterion.expected,
        method="not_available",
        evidence=(
            "No deterministic detector is available and visual verification was not "
            "used; the criterion is intentionally not treated as passed."
        ),
        confidence=0.0,
    )


def _aggregate(
    prompt: NormalizedPrompt,
    results: list[CriterionResult],
    execution: GeometryExecution,
    timings: PhaseTimings,
    extra_diagnostics: dict | None = None,
) -> VerificationResult:
    if execution.geometry is not None and not execution.geometry.valid:
        results.append(
            CriterionResult(
                id="system_shape_validity",
                description="result must be a valid shape",
                kind="validity",
                hard=True,
                status=CriterionStatus.FAIL,
                expected=True,
                detected=False,
                method="opencascade_is_valid",
                evidence="OpenCascade reported an invalid shape.",
                confidence=1.0,
            )
        )
    failed = [item for item in results if item.status == CriterionStatus.FAIL]
    inconclusive = [
        item for item in results if item.status == CriterionStatus.INCONCLUSIVE
    ]
    passed = [item for item in results if item.status == CriterionStatus.PASS]
    hard_failed = [item for item in failed if item.hard]
    hard_inconclusive = [item for item in inconclusive if item.hard]
    scored = [item for item in results if not item.id.startswith("system_")]
    adherence = (
        len([item for item in scored if item.status == CriterionStatus.PASS])
        / len(scored)
        if scored
        else 0.0
    )

    if hard_failed:
        status = VerificationStatus.FAIL
        reasoning = f"{len(hard_failed)} hard criterion/criteria failed."
    elif hard_inconclusive or prompt.contradictions or not scored:
        status = VerificationStatus.INCONCLUSIVE
        reasoning = "One or more hard criteria could not be verified conclusively."
    else:
        status = VerificationStatus.PASS
        reasoning = "All recognized hard criteria passed with deterministic evidence."

    suggestions = []
    for item in failed:
        if item.kind == "bounding_box":
            suggestions.append(
                f"Adjust only the overall dimensions from {item.detected} mm to {item.expected} mm."
            )
    return VerificationResult(
        status=status,
        reasoning=reasoning,
        criteria=prompt.original,
        adherence_score=adherence,
        criterion_results=results,
        verified_criteria=[item.id for item in passed],
        failed_criteria=[item.id for item in failed],
        inconclusive_criteria=[item.id for item in inconclusive],
        normalized_prompt=prompt,
        geometry=execution.geometry,
        artifacts=execution.artifacts,
        timings=timings,
        cache_used=execution.cache_used,
        correction_suggestions=suggestions,
        diagnostics={
            "worker_exit_code": execution.exit_code,
            "ambiguities": prompt.ambiguities,
            "assumptions": prompt.assumptions,
            "contradictions": prompt.contradictions,
            **(extra_diagnostics or {}),
        },
    )


async def verify_model(
    file_path: str,
    criteria: str | None = None,
    output_path: str | None = None,
    settings: Settings | None = None,
) -> VerificationResult:
    """Run static validation, isolated execution and deterministic checks."""
    del output_path  # retained for API compatibility; artifacts are content-addressed
    started = time.perf_counter()
    criteria = criteria or ""
    script_path = _resolve_input(file_path)
    if not script_path.exists():
        return VerificationResult(
            status=VerificationStatus.ERROR,
            reasoning=f"Input file does not exist: {script_path}",
            criteria=criteria,
            compilation_errors=[f"Input file does not exist: {script_path}"],
        )
    if script_path.suffix.lower() != ".py":
        return VerificationResult(
            status=VerificationStatus.ERROR,
            reasoning=f"File must be a Python (.py) file: {script_path}",
            criteria=criteria,
            compilation_errors=[f"Unsupported file suffix: {script_path.suffix}"],
        )

    static_started = time.perf_counter()
    static = validate_script(script_path)
    static_ms = (time.perf_counter() - static_started) * 1000
    normalize_started = time.perf_counter()
    prompt = normalize_prompt(criteria)
    normalize_ms = (time.perf_counter() - normalize_started) * 1000
    if not static.valid:
        timings = PhaseTimings(
            total_ms=(time.perf_counter() - started) * 1000,
            static_validation_ms=static_ms,
            prompt_normalization_ms=normalize_ms,
        )
        return VerificationResult(
            status=VerificationStatus.ERROR,
            reasoning="Static validation rejected the CadQuery script.",
            criteria=criteria,
            normalized_prompt=prompt,
            compilation_errors=static.errors,
            timings=timings,
            diagnostics={"static_warnings": static.warnings},
        )
    if prompt.contradictions:
        timings = PhaseTimings(
            total_ms=(time.perf_counter() - started) * 1000,
            static_validation_ms=static_ms,
            prompt_normalization_ms=normalize_ms,
        )
        return VerificationResult(
            status=VerificationStatus.INCONCLUSIVE,
            reasoning="The verification prompt contains contradictory hard requirements.",
            criteria=criteria,
            normalized_prompt=prompt,
            inconclusive_criteria=["prompt_contradiction"],
            timings=timings,
            diagnostics={"contradictions": prompt.contradictions},
        )

    settings = settings or Settings.from_env()
    execution = execute_geometry(script_path, settings)
    timings = execution.timings.model_copy(deep=True)
    timings.static_validation_ms = static_ms
    timings.prompt_normalization_ms = normalize_ms
    timings.total_ms = (time.perf_counter() - started) * 1000
    if not execution.success or execution.geometry is None:
        error = execution.error or "CadQuery execution failed without an error message."
        return VerificationResult(
            status=VerificationStatus.ERROR,
            reasoning=error,
            criteria=criteria,
            normalized_prompt=prompt,
            compilation_errors=[error, execution.stderr]
            if execution.stderr
            else [error],
            timings=timings,
            diagnostics={
                "worker_exit_code": execution.exit_code,
                "worker_stdout": execution.stdout,
            },
        )

    results = [
        _evaluate_criterion(item, execution.geometry) for item in prompt.criteria
    ]
    diagnostics: dict = {
        "vision_used": False,
        "image_count": 0,
        "image_bytes": 0,
        "input_tokens": 0,
        "output_tokens": 0,
        "api_calls": 0,
        "estimated_cost_usd": 0.0,
        "criteria_hash": criteria_key(prompt),
    }
    unresolved_specs = [
        spec
        for spec, result in zip(prompt.criteria, results, strict=True)
        if result.status == CriterionStatus.INCONCLUSIVE
    ]
    vision_requested = settings.vision_mode == "always" or (
        settings.vision_mode == "auto" and bool(unresolved_specs)
    )
    blender_available = bool(
        shutil.which(settings.blender_executable)
        or Path(settings.blender_executable).exists()
    )
    if (
        vision_requested
        and unresolved_specs
        and os.getenv("OPENAI_API_KEY")
        and blender_available
    ):
        try:
            from .generate_png_views import generate_png_views_blender
            from .geometry_executor import ensure_stl
            from .openai_verifier import verify_visual_criteria

            stl_path, stl_ms, _ = ensure_stl(
                Path(execution.artifacts["step"]), settings
            )
            timings.export_ms += stl_ms
            render_started = time.perf_counter()
            render_hash = render_key(
                Path(execution.artifacts["step"]).parent.name,
                settings.render_engine,
                settings.render_resolution,
                ("iso", "front", "right", "top"),
            )
            render_dir = (
                Path(execution.artifacts["step"]).parent / f"renders-{render_hash[:16]}"
            )
            pngs = generate_png_views_blender(
                stl_path,
                render_dir,
                "model",
                blender_executable=settings.blender_executable,
                image_size=settings.render_resolution,
                render_engine=settings.render_engine,
                timeout_seconds=settings.render_timeout_seconds,
            )
            timings.rendering_ms = (time.perf_counter() - render_started) * 1000
            api_started = time.perf_counter()
            visual_results, visual_metrics = verify_visual_criteria(
                pngs,
                unresolved_specs,
                model=settings.openai_model,
                timeout_seconds=settings.render_timeout_seconds,
            )
            timings.api_ms = (time.perf_counter() - api_started) * 1000
            replacements = {item.id: item for item in visual_results}
            results = [replacements.get(item.id, item) for item in results]
            execution.artifacts["stl"] = str(stl_path)
            for view, path in pngs.model_dump().items():
                if path:
                    execution.artifacts[f"png_{view}"] = str(path)
            diagnostics.update(visual_metrics)
            diagnostics["render_hash"] = render_hash
            diagnostics["vision_hash"] = vision_key(
                render_hash, diagnostics["criteria_hash"], settings.openai_model
            )
            diagnostics["estimated_cost_usd"] = (
                diagnostics["input_tokens"] * settings.openai_input_cost_per_million
                + diagnostics["output_tokens"] * settings.openai_output_cost_per_million
            ) / 1_000_000
            diagnostics["vision_used"] = True
        except Exception as exc:
            logger.warning(
                "Selective vision verification failed: %s", exc, exc_info=True
            )
            diagnostics["vision_error"] = str(exc)
    elif vision_requested and unresolved_specs:
        missing = []
        if not os.getenv("OPENAI_API_KEY"):
            missing.append("OPENAI_API_KEY")
        if not blender_available:
            missing.append("Blender executable")
        diagnostics["vision_skipped_reason"] = "Missing " + " and ".join(missing)
    timings.total_ms = (time.perf_counter() - started) * 1000
    return _aggregate(prompt, results, execution, timings, diagnostics)
